"""The GPU canvas (ADR 0008).

Every call becomes triangles in one vertex buffer, drawn by one shader. Circles, lines,
ellipses, rounded rects, glows and the vignette are single quads whose edge the fragment
shader computes exactly (signed distance), antialiased to one device pixel. Polygons are
triangulated and smoothed by 4x multisampling. Images and text sample the atlas. The batch is
flushed only when the bound texture, the clip or the render target changes, so a frame is a
handful of draw calls.

Coordinates are logical pixels; the framebuffer has ``scale`` device pixels per logical
pixel, so drawing is crisp on high-DPI screens and positions are never snapped to pixels.
"""

from __future__ import annotations

import itertools
import math
from array import array
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field

import moderngl
import numpy as np
import pygame

from torque.game.render import textures
from torque.game.render.canvas import (
    MAX_LAMPS,
    WHITE,
    Anchor,
    AnyColor,
    Canvas,
    Frozen,
    Lamp,
    Point,
    RectLike,
    anchored,
)
from torque.game.render.gl.geometry import is_convex, triangle_indices
from torque.game.render.gl.post import PostProcess
from torque.game.render.gl.sky import SkyPainter
from torque.game.render.gl.textures import Region, TextureStore
from torque.game.render.moods import Mood
from torque.game.ui import theme

SAMPLES = 4
_FLOATS = 14  # pos 2, uv 2, colour 4, local 2, shape 4
(_PLAIN, _DISC, _SEGMENT, _ELLIPSE, _RBOX, _RBORDER, _GLOW, _VIGNETTE, _DETAIL, _SPHERE, _TUBE,
 _MIRROR, _PEAK, _SHADOW) = range(14)  # fmt: skip

_VERTEX = """
#version 330
uniform vec4 u_view;  // left, top, width, height of the target, logical px
in vec2 in_pos;
in vec2 in_uv;
in vec4 in_color;
in vec2 in_local;
in vec4 in_shape;
out vec2 v_uv;
out vec4 v_color;
out vec2 v_local;
flat out vec4 v_shape;
out vec2 v_pos;
void main() {
    v_pos = in_pos;
    vec2 p = (in_pos - u_view.xy) / u_view.zw;
    gl_Position = vec4(p.x * 2.0 - 1.0, 1.0 - p.y * 2.0, 0.0, 1.0);
    v_uv = in_uv;
    v_color = in_color;
    v_local = in_local;
    v_shape = in_shape;
}
"""

_FRAGMENT = """
#version 330
uniform sampler2D u_tex;
uniform sampler2DArray u_patterns;
in vec2 v_uv;
in vec4 v_color;
in vec2 v_local;
flat in vec4 v_shape;
in vec2 v_pos;
out vec4 f_color;

const int MAX_LAMPS = 12;
uniform vec3 u_light;                  // daylight on everything drawn
uniform int u_lamps;
uniform vec4 u_lamp_at[MAX_LAMPS];     // x, y, radius, cosine of the beam's half-angle
uniform vec4 u_lamp_color[MAX_LAMPS];  // r, g, b, beam direction
uniform vec4 u_view;
uniform vec3 u_peak_shade;
uniform vec4 u_peak_snow;              // r, g, b, height of the snow line above the base

vec3 light_here() {
    vec3 sum = u_light;
    for (int i = 0; i < u_lamps; i++) {
        vec2 d = v_pos - u_lamp_at[i].xy;
        float r = length(d);
        float fall = max(0.0, 1.0 - r / u_lamp_at[i].z);
        if (fall <= 0.0) continue;
        float beam = 1.0;
        if (u_lamp_at[i].w > -0.99) {
            float a = u_lamp_color[i].w;
            float c = dot(d / max(r, 1e-3), vec2(cos(a), sin(a)));
            float edge = u_lamp_at[i].w;
            beam = smoothstep(edge, mix(edge, 1.0, 0.7), c);
        }
        sum += u_lamp_color[i].rgb * fall * fall * beam;
    }
    // bright lamps saturate softly instead of burning everything white
    float peak = max(sum.r, max(sum.g, sum.b));
    return sum / (1.0 + max(0.0, peak - 1.0) * 0.65);
}

float cover(float d) {
    return clamp(0.5 - d / max(fwidth(d), 1e-5), 0.0, 1.0);
}

// sun light on a surface of normal n (x right, y up, z toward the viewer): the colour
// to add and how much to darken what is below, as premultiplied (spec, shadow)
vec4 sunlit(vec3 n, float gloss, float strength) {
    const vec3 L = normalize(vec3(0.55, 0.83, 0.8));
    float diffuse = max(dot(n, L), 0.0);
    float shadow = (1.0 - diffuse) * 0.62;
    vec3 h = normalize(L + vec3(0.0, 0.0, 1.0));
    float spec = pow(max(dot(n, h), 0.0), mix(6.0, 70.0, gloss)) * mix(0.15, 0.85, gloss);
    // light bounced up from the ground brightens the lower rim a little
    float bounce = pow(1.0 - n.z, 3.0) * max(-n.y, 0.0) * 0.25;
    return vec4(vec3(spec + bounce * 0.5), max(shadow - bounce, 0.0)) * strength;
}

float round_box(vec2 p, vec2 half_size, float r) {
    vec2 q = abs(p) - half_size + r;
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

void paint() {
    int mode = int(v_shape.x + 0.5);
    float a = 1.0;
    vec4 tex = vec4(1.0);
    if (mode == 0) {
        tex = texture(u_tex, v_uv);
    } else if (mode == 1) {  // disc, or annulus when z > 0
        float r = length(v_local);
        a = cover(r - v_shape.y);
        if (v_shape.z > 0.0) a *= 1.0 - cover(r - v_shape.z);
    } else if (mode == 2) {  // segment: x along [0, y], half width z, round caps if w
        float d;
        if (v_shape.w > 0.5) {
            float t = clamp(v_local.x, 0.0, v_shape.y);
            d = length(vec2(v_local.x - t, v_local.y)) - v_shape.z;
        } else {
            vec2 q = vec2(abs(v_local.x - v_shape.y * 0.5) - v_shape.y * 0.5,
                          abs(v_local.y) - v_shape.z);
            d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0);
        }
        a = cover(d);
    } else if (mode == 3) {  // ellipse, local scaled to the unit circle, y = smaller radius
        a = cover((length(v_local) - 1.0) * v_shape.y);
    } else if (mode == 4) {  // rounded box: half size yz, corner radius w
        a = cover(round_box(v_local, v_shape.yz, v_shape.w));
    } else if (mode == 5) {  // rounded box border, width uv.x
        float d = round_box(v_local, v_shape.yz, v_shape.w);
        a = cover(d) * (1.0 - cover(d + v_uv.x));
    } else if (mode == 6) {  // radial glow of radius y
        float t = clamp(length(v_local) / v_shape.y, 0.0, 1.0);
        a = (1.0 - t) * (1.0 - t);
    } else if (mode == 7) {  // vignette, local in [-1, 1]
        float d = length(v_local) / sqrt(2.0);
        a = pow(max(0.0, (d - 0.45) / 0.55), 1.6);
    } else if (mode == 9) {  // sphere light over a disc of radius y; gloss, strength in rg
        vec2 p = v_local / v_shape.y;
        float cov = cover(length(v_local) - v_shape.y);
        vec3 n = vec3(p.x, -p.y, sqrt(max(0.0, 1.0 - dot(p, p))));
        f_color = sunlit(n, v_color.r, v_color.g) * cov;
        return;
    } else if (mode == 10) {  // tube light over a segment as mode 2; uv: unit normal
        float s = v_local.x;
        float along = s - clamp(s, 0.0, v_shape.y);
        float d;
        if (v_shape.w > 0.5) {
            d = length(vec2(along, v_local.y)) - v_shape.z;
        } else {
            vec2 q = vec2(abs(s - v_shape.y * 0.5) - v_shape.y * 0.5, abs(v_local.y) - v_shape.z);
            d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0);
            along = 0.0;
        }
        vec2 nrm = v_uv;
        vec2 dir = vec2(nrm.y, -nrm.x);
        vec2 off = (dir * along + nrm * v_local.y) / v_shape.z;  // screen px, y down
        off /= max(1.0, length(off));
        vec3 n = vec3(off.x, -off.y, sqrt(max(0.0, 1.0 - dot(off, off))));
        f_color = sunlit(n, v_color.r, v_color.g) * cover(d);
        return;
    } else if (mode == 8) {  // colour scaled by a repeating grey detail texture
        vec3 detail = texture(u_patterns, vec3(v_uv, v_shape.y)).rgb;
        vec3 lit = min(v_color.rgb * detail * 2.0, vec3(1.0));
        f_color = vec4(lit * v_color.a, v_color.a);
        return;
    } else if (mode == 13) {  // soft shadow of a rounded box; uv.x: blur
        float d = round_box(v_local, v_shape.yz, v_shape.w);
        float t = clamp(0.5 - d / (2.0 * v_uv.x), 0.0, 1.0);
        a = t * t * (3.0 - 2.0 * t);
    } else if (mode == 11) {  // the frame above a waterline, upside down
        // local: the waterline here, fade length; shape: time, ripple
        float depth = v_pos.y - v_local.x;
        float t = v_shape.y;
        float wob = sin(depth * 0.42 - t * 3.1 + sin(v_pos.x * 0.021 + t) * 1.7)
                  + 0.6 * sin(depth * 0.17 + v_pos.x * 0.035 + t * 1.9);
        vec2 at = vec2(v_pos.x + wob * v_shape.z * min(1.0, depth * 0.08),
                       v_local.x - depth * 1.1 - 1.0);
        vec2 uv = vec2(at.x, u_view.w - at.y) / u_view.zw;
        float keep = exp(-depth / v_local.y) * smoothstep(0.0, 0.06, at.y / u_view.w);
        a = v_color.a * keep;
        f_color = vec4(texture(u_tex, uv).rgb * v_color.rgb * a, a);
        return;
    } else if (mode == 12) {  // a mountain face; uv: rock folds, local: depth, height
        vec2 e = vec2(0.0105, -0.012);
        float layer = v_shape.y;
        float here = texture(u_patterns, vec3(v_uv, layer)).r;
        float up = texture(u_patterns, vec3(v_uv + e, layer)).r;
        float fine = texture(u_patterns, vec3(v_uv * 2.7 + 0.3, layer)).r
                   - texture(u_patterns, vec3(v_uv * 2.7 + 0.3 + e, layer)).r;
        float crest = exp(-v_local.x / 70.0);
        float relief = (here - up) * 4.0 + fine * 0.5 + (v_color.a - 0.5) * (0.35 + 1.5 * crest);
        float light = smoothstep(-0.3, 0.3, relief);
        vec3 col = mix(u_peak_shade, v_color.rgb, light);
        float line = u_peak_snow.a + (here - 0.5) * 95.0 + (fine * 60.0);
        float snow = smoothstep(line - 3.0, line + 3.0, v_local.y);
        vec3 white = mix(mix(u_peak_shade, u_peak_snow.rgb, 0.5), u_peak_snow.rgb, light);
        col = mix(col, white, snow);
        // the ridge itself catches the light
        col += v_color.rgb * 0.16 * exp(-v_local.x * 0.35) * light;
        f_color = vec4(min(col, 1.0), 1.0);
        return;
    }
    f_color = tex * vec4(v_color.rgb * v_color.a, v_color.a) * a;
}

void main() {
    paint();
    f_color.rgb = min(f_color.rgb * light_here(), vec3(1.0));
}
"""

_BLUR_VERTEX = """
#version 330
in vec2 in_pos;
out vec2 v_uv;
void main() {
    v_uv = in_pos * 0.5 + 0.5;
    gl_Position = vec4(in_pos, 0.0, 1.0);
}
"""

_COPY_FRAGMENT = """
#version 330
uniform sampler2D u_tex;
in vec2 v_uv;
out vec4 f_color;
void main() {
    f_color = texture(u_tex, v_uv);
}
"""

_BLUR_FRAGMENT = """
#version 330
uniform sampler2D u_tex;
uniform vec2 u_step;
in vec2 v_uv;
out vec4 f_color;
void main() {
    // 9-tap gaussian along u_step
    float w[5] = float[](0.227, 0.195, 0.122, 0.054, 0.016);
    vec4 c = texture(u_tex, v_uv) * w[0];
    for (int i = 1; i < 5; i++) {
        c += texture(u_tex, v_uv + u_step * float(i)) * w[i];
        c += texture(u_tex, v_uv - u_step * float(i)) * w[i];
    }
    f_color = c;
}
"""


_PEAK_TILE_PX = 430.0
_STRIP_LOWER = np.array([2, 4, 5])
"""Which of a strip quad's six corners lie on the lower line."""


def _strip(top: np.ndarray, bottom: np.ndarray) -> np.ndarray:
    """Vertices of the quads between two lines, positions filled in: each quad is the
    triangles top-left, top-right, bottom-right and top-left, bottom-right, bottom-left."""
    block = np.zeros((len(top) - 1, 6, _FLOATS), dtype=np.float32)
    block[:, 0, 0:2] = block[:, 3, 0:2] = top[:-1]
    block[:, 1, 0:2] = top[1:]
    block[:, 2, 0:2] = block[:, 4, 0:2] = bottom[1:]
    block[:, 5, 0:2] = bottom[:-1]
    return block.reshape(-1, _FLOATS)


def _rgba(color: AnyColor) -> tuple[float, float, float, float]:
    a = color[3] if len(color) == 4 else 255
    return (color[0] / 255, color[1] / 255, color[2] / 255, a / 255)


@dataclass
class _Target:
    """A render target: a multisampled framebuffer with a texture it resolves into."""

    size: tuple[int, int]  # logical px
    msaa: moderngl.Framebuffer
    resolved: moderngl.Framebuffer
    texture: moderngl.Texture
    clip: pygame.Rect | None = None
    _released: bool = field(default=False, repr=False)

    def release(self) -> None:
        if not self._released:
            for obj in (self.msaa, self.resolved, self.texture):
                obj.release()
            self._released = True


class _FrozenTexture(Frozen):
    def __init__(self, owner: Canvas, texture: moderngl.Texture, shade: theme.RGBA) -> None:
        super().__init__(owner)
        self.texture = texture
        self.shade = shade


class GLCanvas(Canvas):
    """Draws with OpenGL into an offscreen multisampled frame; :meth:`present` shows it."""

    def __init__(
        self, ctx: moderngl.Context, size: tuple[int, int], scale: float, *, effects: bool = True
    ) -> None:
        """``effects=False`` draws detail textures as flat colour and skips post-processing,
        as the software canvas does (to compare the two)."""
        self.ctx = ctx
        self.effects = effects
        self.program = ctx.program(vertex_shader=_VERTEX, fragment_shader=_FRAGMENT)
        self.blur_program = ctx.program(vertex_shader=_BLUR_VERTEX, fragment_shader=_BLUR_FRAGMENT)
        self.vbo = ctx.buffer(reserve=1 << 20, dynamic=True)
        self.vao = ctx.vertex_array(
            self.program,
            [(self.vbo, "2f 2f 4f 2f 4f", "in_pos", "in_uv", "in_color", "in_local", "in_shape")],
        )
        quad = ctx.buffer(array("f", [-1, -1, 1, -1, -1, 1, 1, 1]).tobytes())
        self.blur_vao = ctx.vertex_array(self.blur_program, [(quad, "2f", "in_pos")])
        self.copy_program = ctx.program(vertex_shader=_BLUR_VERTEX, fragment_shader=_COPY_FRAGMENT)
        self.copy_vao = ctx.vertex_array(self.copy_program, [(quad, "2f", "in_pos")])
        self.program["u_tex"] = 0
        self.program["u_patterns"] = 1
        self.post = PostProcess(ctx, quad)
        self.sky_painter = SkyPainter(ctx, quad) if effects else None
        self.store = TextureStore(ctx, before_reset=self._flush)
        self._data = array("f")
        self._texture: moderngl.Texture = self.store.atlas.texture
        self._stack: list[_Target] = []
        self._pool: dict[tuple[int, int], list[_Target]] = {}
        self._size = size
        self._scale = scale
        self.main = self._new_target(size)
        self.set_light()
        if effects:
            # build and upload every detail texture now, not when a zone first needs one
            for make in textures.ALL:
                self.store.pattern(make())

    # ---- frame ---------------------------------------------------------------------------

    def resize(self, size: tuple[int, int], scale: float) -> None:
        if (size, scale) == (self._size, self._scale):
            return
        self.main.release()
        self.post.release()
        if self.sky_painter is not None:
            self.sky_painter.release()
        for targets in self._pool.values():
            for t in targets:
                t.release()
        self._pool.clear()
        self._size, self._scale = size, scale
        self.main = self._new_target(size)

    def begin_frame(self) -> None:
        self.store.release_unused()
        self._stack = [self.main]
        self._bind(self.main)
        self.ctx.enable_only(moderngl.BLEND)
        self.ctx.blend_func = (moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA)
        self.main.msaa.clear(0.0, 0.0, 0.0, 1.0)
        self.set_light()

    def shade_sphere(
        self, center: Point, radius: float, *, gloss: float = 0.5, strength: float = 1.0
    ) -> None:
        if not self.effects or radius < 2.0:
            return
        cx, cy = center
        m = radius + 1.0
        self._sdf_quad(
            (cx - m, cy - m, cx + m, cy + m),
            (-m, -m, m, m),
            (round(gloss * 255), round(strength * 255), 0, 255),
            (_SPHERE, radius, 0.0, 0.0),
        )

    def shade_tube(
        self,
        a: Point,
        b: Point,
        width: float,
        *,
        gloss: float = 0.5,
        strength: float = 1.0,
        round_caps: bool = True,
    ) -> None:
        if not self.effects or width < 2.0:
            return
        params = (round(gloss * 255), round(strength * 255), 0, 255)
        self._segment(a, b, width, params, round_caps=round_caps, mode=_TUBE)

    @property
    def rich(self) -> bool:
        return self.effects

    def set_light(self, color: theme.Color = WHITE, lamps: Sequence[Lamp] = ()) -> None:
        used: tuple[Lamp, ...] = tuple(lamps[:MAX_LAMPS]) if self.effects else ()
        light = (color, used)
        if light == self._light and self._light_set:
            return
        self._flush()
        self._light, self._light_set = light, True
        self.program["u_light"] = (color[0] / 255, color[1] / 255, color[2] / 255)
        self.program["u_lamps"] = len(light[1])
        if not light[1]:
            return
        at = np.zeros((MAX_LAMPS, 4), dtype="f4")
        tone = np.zeros((MAX_LAMPS, 4), dtype="f4")
        for i, lamp in enumerate(light[1]):
            at[i] = (*lamp.pos, lamp.radius, math.cos(lamp.spread))
            r, g, b = (c / 255 * lamp.power for c in lamp.color)
            tone[i] = (r, g, b, lamp.direction)
        self.program["u_lamp_at"].write(at.tobytes())  # type: ignore[union-attr]
        self.program["u_lamp_color"].write(tone.tobytes())  # type: ignore[union-attr]

    _light_set = False

    def sky(self, mood: Mood, *, horizon: float, scroll: float, time: float) -> None:
        target = self._stack[-1]
        if self.sky_painter is None or (target.clip is not None and len(self._stack) > 1):
            super().sky(mood, horizon=horizon, scroll=scroll, time=time)
            return
        self._flush()
        self.sky_painter.paint(
            target.msaa, target.size, mood, horizon=horizon, scroll=scroll, time=time
        )
        self._bind(target)

    def gradient_strip(
        self,
        top: Sequence[Point],
        bottom: Sequence[Point],
        top_color: AnyColor,
        bottom_color: AnyColor,
    ) -> None:
        if len(top) < 2:
            return
        self._use_texture(self.store.atlas.texture)
        a, b = np.asarray(top, dtype=np.float32), np.asarray(bottom, dtype=np.float32)
        block = _strip(a, b)
        block[:, 2:4] = self.store.white
        lower = _STRIP_LOWER
        block = block.reshape(-1, 6, _FLOATS)
        block[:, :, 4:8] = _rgba(top_color)
        block[:, lower, 4:8] = _rgba(bottom_color)
        self._data.frombytes(block.tobytes())

    def mesh(self, corners: np.ndarray, colors: np.ndarray) -> None:
        if not self.effects or len(corners) == 0:
            return
        self._use_texture(self.store.atlas.texture)
        block = np.zeros((len(corners) * 3, _FLOATS), dtype=np.float32)
        block[:, 0:2] = corners.reshape(-1, 2)
        block[:, 2:4] = self.store.white
        block[:, 4:8] = colors.reshape(-1, 4) / 255.0
        self._data.frombytes(block.tobytes())

    def peaks(
        self,
        ridge: Sequence[Point],
        base: float,
        *,
        color: theme.Color,
        shade: theme.Color,
        snow: theme.Color,
        snow_px: float,
        offset: float,
    ) -> None:
        bottom = self.get_height() + 2.0
        if not self.effects:
            self.polygon([(ridge[0][0], bottom), *ridge, (ridge[-1][0], bottom)], color)
            return
        self._flush()
        self.program["u_peak_shade"] = _rgba(shade)[:3]
        self.program["u_peak_snow"] = (*_rgba(snow)[:3], snow_px)
        top = np.asarray(ridge, dtype=np.float32)
        floor = np.column_stack((top[:, 0], np.full(len(top), bottom, dtype=np.float32)))
        block = _strip(top, floor)
        ridge_y = np.interp(block[:, 0], top[:, 0], top[:, 1])
        depth = block[:, 1] - ridge_y
        # folds run down from the ridge, so they are laid out from it
        tile = _PEAK_TILE_PX
        slope = np.gradient(top[:, 1], top[:, 0])
        slope = np.convolve(np.pad(slope, 2, mode="edge"), np.full(5, 1 / 5), mode="valid")
        facing = np.interp(block[:, 0], top[:, 0], slope)
        # ... and lean outward from each peak, along its flanks
        broad = np.convolve(np.pad(slope, 20, mode="edge"), np.full(41, 1 / 41), mode="valid")
        lean = np.clip(np.interp(block[:, 0], top[:, 0], broad) * 0.7, -0.45, 0.45) * depth
        block[:, 2] = (block[:, 0] + offset % (tile * 64) - lean) / tile
        block[:, 3] = depth / tile * 0.8
        block[:, 4:7] = _rgba(color)[:3]
        block[:, 7] = np.clip(0.5 + facing * 0.55, 0.0, 1.0)
        block[:, 8] = depth
        block[:, 9] = base - block[:, 1]
        block[:, 10] = _PEAK
        block[:, 11] = self.store.pattern(textures.ridges())
        self._data.frombytes(block.tobytes())
        self._flush()

    def mirror(
        self,
        top: Sequence[Point],
        bottom: Sequence[Point],
        *,
        alpha: int,
        fade: float,
        ripple: float,
        time: float,
    ) -> None:
        if not self.effects or len(self._stack) != 1 or len(top) < 2:
            return
        self._flush()
        main = self.main
        main.msaa.scissor = (0, 0, *main.msaa.size)  # resolving honours the scissor box
        self.ctx.copy_framebuffer(main.resolved, main.msaa)
        self._bind(main)
        self._use_texture(main.texture)
        a, b = np.asarray(top, dtype=np.float32), np.asarray(bottom, dtype=np.float32)
        block = _strip(a, b)
        block[:, 4:8] = (1.0, 1.0, 1.0, alpha / 255)
        block[:, 8] = np.interp(block[:, 0], a[:, 0], a[:, 1])
        block[:, 9] = fade
        block[:, 10] = _MIRROR
        block[:, 11] = time % 1000.0
        block[:, 12] = ripple
        self._data.frombytes(block.tobytes())
        self._flush()

    def post_process(self, sun: Point, mood: Mood | None = None) -> None:
        if not self.effects or len(self._stack) != 1:
            return  # only the whole frame is finished, never a group
        self._flush()
        main = self.main
        self.ctx.copy_framebuffer(main.resolved, main.msaa)
        w, h = main.size
        self.post.apply(main.texture, main.msaa, (sun[0] / w, 1.0 - sun[1] / h), mood)
        self._bind(main)

    def present_to_screen(self, screen: moderngl.Framebuffer, size: tuple[int, int]) -> None:
        """Resolve the frame and draw it over ``screen``, the window's ``size`` px framebuffer."""
        self._flush()
        self.ctx.copy_framebuffer(self.main.resolved, self.main.msaa)
        screen.use()
        self.ctx.viewport = (0, 0, *size)
        self.ctx.disable(moderngl.BLEND)
        self.main.texture.use(0)
        self.copy_vao.render(moderngl.TRIANGLE_STRIP)
        self.ctx.enable(moderngl.BLEND)

    def read_pixels(self) -> pygame.Surface:
        """The frame so far at device resolution (for tests and screenshots)."""
        self._flush()
        self.ctx.copy_framebuffer(self.main.resolved, self.main.msaa)
        w, h = self.main.texture.size
        data = self.main.resolved.read(components=4)
        return pygame.transform.flip(pygame.image.frombytes(data, (w, h), "RGBA"), False, True)

    # ---- geometry ------------------------------------------------------------------------

    @property
    def scale(self) -> float:
        return self._scale

    def get_size(self) -> tuple[int, int]:
        return self._stack[-1].size if self._stack else self._size

    # ---- shapes --------------------------------------------------------------------------

    def circle(
        self,
        center: Point,
        radius: float,
        color: AnyColor,
        *,
        outline: AnyColor | None = None,
        outline_width: int = 1,
    ) -> None:
        r = max(1.0, radius)
        if outline is not None and outline_width > 1:
            self._disc(center, r, outline)
            self._disc(center, max(1.0, r - outline_width), color)
            return
        self._disc(center, r, color)
        if outline is not None:
            self._disc(center, r, outline, inner=r - 1.0)

    def ring(self, center: Point, radius: float, color: AnyColor) -> None:
        r = max(1.0, radius)
        self._disc(center, r + 0.5, color, inner=r - 0.5)

    def polygon(self, points: Sequence[Point], color: AnyColor) -> None:
        n = len(points)
        if n < 3:
            return
        self._use_texture(self.store.atlas.texture)
        u, v = self.store.white
        tail = (u, v, *_rgba(color), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        if n <= 6 and is_convex(points):
            # small convex shapes: a fan, appended in one go
            first = (*points[0], *tail)
            fan: list[float] = []
            for i in range(1, n - 1):
                fan += (*first, *points[i], *tail, *points[i + 1], *tail)
            self._data.extend(fan)
            return
        corners = np.asarray(points, dtype=np.float64)
        indices = triangle_indices(corners)
        if len(indices) == 0:
            return
        block = np.empty((len(indices), _FLOATS), dtype=np.float32)
        block[:, 0:2] = corners[indices]
        block[:, 2:] = tail
        self._data.frombytes(block.tobytes())

    def pattern(
        self,
        points: Sequence[Point],
        texture: pygame.Surface,
        color: AnyColor,
        *,
        origin: Point,
        tile: float,
    ) -> None:
        if not self.effects:
            self.polygon(points, color)
            return
        if len(points) < 3:
            return
        corners = np.asarray(points, dtype=np.float64)
        indices = triangle_indices(corners)
        if len(indices) == 0:
            return
        layer = self.store.pattern(texture)
        # keep texture coordinates small (precise) however far the world has scrolled
        ox = origin[0] % tile
        oy = origin[1] % tile
        block = np.zeros((len(indices), _FLOATS), dtype=np.float32)
        pos = corners[indices]
        block[:, 0:2] = pos
        block[:, 2] = (pos[:, 0] - ox) / tile
        block[:, 3] = (pos[:, 1] - oy) / tile
        block[:, 4:8] = _rgba(color)
        block[:, 10] = _DETAIL
        block[:, 11] = layer
        self._data.frombytes(block.tobytes())

    def line(
        self, a: Point, b: Point, width: float, color: AnyColor, *, round_caps: bool = True
    ) -> None:
        self._segment(a, b, max(1.0, width), color, round_caps=round_caps and width > 1.5)

    def polyline(self, points: Sequence[Point], width: float, color: AnyColor) -> None:
        """Every segment as its own capsule, built for the whole line at once."""
        if len(points) < 2:
            return
        p = np.asarray(points, dtype=np.float64)
        a, d = p[:-1], p[1:] - p[:-1]
        length = np.hypot(d[:, 0], d[:, 1])
        u = d / np.where(length > 1e-6, length, 1.0)[:, None]
        u[length <= 1e-6] = (1.0, 0.0)
        n = np.stack((-u[:, 1], u[:, 0]), axis=1)
        width = max(1.0, width)
        caps = width > 1.5
        half = width / 2
        along = half + 1.0 if caps else 1.0
        across = half + 1.0
        s0, s1 = np.full_like(length, -along), length + along
        # corners (along, across) of each segment, as two triangles 0-1-2 and 0-2-3
        local_s = np.stack((s0, s1, s1, s0, s1, s0), axis=1)
        local_t = np.tile([-across, -across, across, -across, across, across], (len(a), 1))
        pos = a[:, None, :] + u[:, None, :] * local_s[..., None]
        pos += n[:, None, :] * local_t[..., None]
        block = np.zeros((len(a), 6, _FLOATS), dtype=np.float32)
        block[..., 0:2] = pos
        block[..., 4:8] = _rgba(color)
        block[..., 8] = local_s
        block[..., 9] = local_t
        block[..., 10] = _SEGMENT
        block[..., 11] = length[:, None]
        block[..., 12] = half
        block[..., 13] = 1.0 if caps else 0.0
        self._data.frombytes(block.tobytes())

    def hairline(self, a: Point, b: Point, color: AnyColor, width: int = 1) -> None:
        # pygame lines cover whole pixels: centre on the pixels and include the end one
        ax, ay, bx, by = a[0] + 0.5, a[1] + 0.5, b[0] + 0.5, b[1] + 0.5
        length = math.hypot(bx - ax, by - ay)
        if length > 0:
            ux, uy = (bx - ax) / length * 0.5, (by - ay) / length * 0.5
            ax, ay, bx, by = ax - ux, ay - uy, bx + ux, by + uy
        self._segment((ax, ay), (bx, by), float(width), color, round_caps=False)

    def ellipse(self, rect: RectLike, color: AnyColor) -> None:
        rx, ry = rect.width / 2, rect.height / 2
        if rx <= 0 or ry <= 0:
            return
        cx, cy = rect.x + rx, rect.y + ry
        mx, my = (rx + 1) / rx, (ry + 1) / ry
        self._sdf_quad(
            (cx - rx - 1, cy - ry - 1, cx + rx + 1, cy + ry + 1),
            (-mx, -my, mx, my),
            color,
            (_ELLIPSE, min(rx, ry), 0.0, 0.0),
        )

    def fill_rect(self, rect: RectLike, color: AnyColor) -> None:
        x0, y0, x1, y1 = rect.left, rect.top, rect.right, rect.bottom
        self.polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], color)

    def rect_outline(
        self, rect: RectLike, color: AnyColor, width: int = 1, radius: int = 0
    ) -> None:
        self._round_box(rect, color, radius, border=width)

    # ---- decoration -----------------------------------------------------------------------

    def rounded_rect(
        self,
        rect: RectLike,
        fill: AnyColor,
        radius: int = 8,
        *,
        border: AnyColor | None = None,
        border_width: int = 1,
    ) -> None:
        if border is None:
            self._round_box(rect, fill, radius)
            return
        inner = rect.inflate(-2 * border_width, -2 * border_width)
        self._round_box(inner, fill, max(0, radius - border_width))
        self._round_box(rect, border, radius, border=border_width)

    def rounded_gradient(
        self, rect: pygame.Rect, top: theme.Color, bottom: theme.Color, radius: int = 8
    ) -> None:
        if not self.effects:
            self._round_box(rect, theme.lerp_color(top, bottom, 0.5), radius)
            return
        self._round_box(rect, top, radius)
        # the quad just added: corners 0, 1, 3 are its top, 2, 4, 5 its bottom
        for corner in (2, 4, 5):
            at = len(self._data) - (6 - corner) * _FLOATS + 4
            self._data[at : at + 4] = array("f", _rgba(bottom))

    def drop_shadow(
        self,
        rect: RectLike,
        radius: int = 8,
        *,
        blur: int = 12,
        offset: tuple[int, int] = (0, 4),
        alpha: int = 110,
    ) -> None:
        hw, hh = rect.width / 2, rect.height / 2
        cx, cy = rect.x + hw + offset[0], rect.y + hh + offset[1]
        mx, my = hw + blur, hh + blur
        self._sdf_quad(
            (cx - mx, cy - my, cx + mx, cy + my),
            (-mx, -my, mx, my),
            (0, 0, 0, alpha),
            (float(_SHADOW), hw, hh, min(float(radius), hw, hh)),
            uv=(float(blur), 0.0),
        )

    def vertical_gradient(
        self, rect: pygame.Rect, stops: tuple[tuple[float, theme.Color], ...]
    ) -> None:
        self._use_texture(self.store.atlas.texture)
        u, v = self.store.white
        x0, x1 = float(rect.left), float(rect.right)
        data = self._data
        for (p0, c0), (p1, c1) in itertools.pairwise(stops):
            y0, y1 = rect.top + rect.height * p0, rect.top + rect.height * p1
            top = (*_rgba(c0), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
            bottom = (*_rgba(c1), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
            data.extend((x0, y0, u, v, *top, x1, y0, u, v, *top, x1, y1, u, v, *bottom))
            data.extend((x0, y0, u, v, *top, x1, y1, u, v, *bottom, x0, y1, u, v, *bottom))

    def glow(self, center: Point, radius: int, color: theme.Color, alpha: int) -> None:
        cx, cy = center
        r = float(radius)
        self._sdf_quad(
            (cx - r, cy - r, cx + r, cy + r), (-r, -r, r, r), (*color, alpha), (_GLOW, r, 0, 0)
        )

    def vignette(self, strength: int = 70) -> None:
        w, h = self.get_size()
        self._sdf_quad(
            (0.0, 0.0, float(w), float(h)),
            (-1.0, -1.0, 1.0, 1.0),
            (8, 12, 24, strength),
            (_VIGNETTE, 0.0, 0.0, 0.0),
        )

    # ---- images and text -----------------------------------------------------------------

    def image(
        self,
        image: pygame.Surface,
        pos: Point,
        *,
        anchor: Anchor = "topleft",
        size: tuple[float, float] | None = None,
        alpha: int | None = None,
        tint: theme.Color | None = None,
    ) -> None:
        if alpha is None:
            own = image.get_alpha()
            alpha = 255 if own is None else own
        dest = size if size is not None else image.get_size()
        x, y = anchored(dest, pos, anchor)
        r, g, b = tint or (255, 255, 255)
        self._textured(self.store.image(image), (x, y, x + dest[0], y + dest[1]), (r, g, b, alpha))

    def text(
        self,
        font: pygame.font.Font,
        text: str,
        pos: Point,
        color: theme.Color,
        *,
        anchor: Anchor = "topleft",
    ) -> pygame.Rect:
        size = font.size(text)
        rect = pygame.Rect((0, 0), size)
        setattr(rect, anchor, (round(pos[0]), round(pos[1])))  # layout, as in software
        if text and rect.width > 1:
            scaled = theme.scaled_font(font, self._scale)
            k = self._scale
            # drawn where asked, on the nearest device pixel: smooth when moving, still crisp
            x, y = anchored(size, pos, anchor)
            x, y = round(x * k) / k, round(y * k) / k
            for char, edge in zip(text, self.store.layout(scaled, text), strict=True):
                if char.isspace():
                    continue
                region, w, h = self.store.glyph(scaled, char)
                left = x + edge / k
                self._textured(region, (left, y, left + w / k, y + h / k), color)
        return rect

    # ---- state ---------------------------------------------------------------------------

    def set_clip(self, rect: pygame.Rect | None) -> None:
        self._flush()
        target = self._stack[-1]
        target.clip = rect.copy() if rect is not None else None
        self._apply_clip(target)

    @contextmanager
    def _group(self, alpha: int, rect: pygame.Rect | None) -> Iterator[Canvas]:
        self._flush()
        area = rect if rect is not None else pygame.Rect((0, 0), self.get_size())
        target = self._take_target(area.size)
        self._stack.append(target)
        self._bind(target)
        target.msaa.clear(0.0, 0.0, 0.0, 0.0)
        try:
            yield self
        finally:
            self._flush()
            self.ctx.copy_framebuffer(target.resolved, target.msaa)
            self._stack.pop()
            self._bind(self._stack[-1])
            # framebuffer textures are bottom-up: flip v
            region = Region(target.texture, 0.0, 1.0, 1.0, 0.0)
            self._textured(
                region, (area.left, area.top, area.right, area.bottom), (255, 255, 255, alpha)
            )
            self._flush()
            self._pool.setdefault(target.size, []).append(target)

    def group(self, alpha: int, rect: pygame.Rect | None = None) -> AbstractContextManager[Canvas]:
        return self._group(alpha, rect)

    def freeze(self, blur: int, shade: theme.RGBA) -> Frozen:
        self._flush()
        source = self._stack[-1]
        self.ctx.copy_framebuffer(source.resolved, source.msaa)
        source.texture.build_mipmaps()
        source.texture.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
        w, h = source.size
        small = (max(1, w // blur), max(1, h // blur))
        passes = [self.ctx.texture(small, 4) for _ in range(2)]
        fbos = [self.ctx.framebuffer(color_attachments=[t]) for t in passes]
        for t in passes:
            t.filter = (moderngl.LINEAR, moderngl.LINEAR)
            t.repeat_x = t.repeat_y = False
        self.ctx.disable(moderngl.BLEND)
        source.texture.use(0)
        fbos[1].use()
        self.blur_program["u_step"] = (0.0, 0.0)  # plain downsample (mipmapped)
        self.blur_vao.render(moderngl.TRIANGLE_STRIP)
        for i, step in enumerate(((1.0 / small[0], 0.0), (0.0, 1.0 / small[1]))):
            passes[(i + 1) % 2].use(0)
            fbos[i % 2].use()
            self.blur_program["u_step"] = step
            self.blur_vao.render(moderngl.TRIANGLE_STRIP)
        self.ctx.enable(moderngl.BLEND)
        source.texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
        fbos[0].release()
        fbos[1].release()
        passes[0].release()
        self._bind(source)
        return _FrozenTexture(self, passes[1], shade)

    def draw_frozen(self, frozen: Frozen) -> None:
        assert isinstance(frozen, _FrozenTexture), "frozen by another canvas"
        w, h = self.get_size()
        region = Region(frozen.texture, 0.0, 1.0, 1.0, 0.0)
        self._textured(region, (0.0, 0.0, float(w), float(h)), (255, 255, 255, 255))
        self.fill_rect(pygame.Rect(0, 0, w, h), frozen.shade)

    # ---- internals -----------------------------------------------------------------------

    def _new_target(self, size: tuple[int, int]) -> _Target:
        device = (max(1, round(size[0] * self._scale)), max(1, round(size[1] * self._scale)))
        msaa = self.ctx.framebuffer(
            color_attachments=[self.ctx.renderbuffer(device, 4, samples=SAMPLES)]
        )
        texture = self.ctx.texture(device, 4)
        texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
        texture.repeat_x = texture.repeat_y = False
        resolved = self.ctx.framebuffer(color_attachments=[texture])
        return _Target(size, msaa, resolved, texture)

    def _take_target(self, size: tuple[int, int]) -> _Target:
        free = self._pool.get(size)
        return free.pop() if free else self._new_target(size)

    def _bind(self, target: _Target) -> None:
        target.msaa.use()
        w, h = target.size
        self.program["u_view"] = (0.0, 0.0, float(w), float(h))
        self._apply_clip(target)

    def _apply_clip(self, target: _Target) -> None:
        k = self._scale
        w, h = target.size
        clip = target.clip if target.clip is not None else pygame.Rect(0, 0, w, h)
        target.msaa.scissor = (
            round(clip.x * k),
            round((h - clip.bottom) * k),
            round(clip.width * k),
            round(clip.height * k),
        )

    def _use_texture(self, texture: moderngl.Texture) -> None:
        if texture is not self._texture:
            self._flush()
            self._texture = texture

    def _flush(self) -> None:
        data = self._data
        if not data:
            return
        nbytes = len(data) * data.itemsize
        # fresh storage every time: writing into a buffer the GPU may still be reading from
        # would make the driver wait for it
        self.vbo.orphan(max(nbytes, self.vbo.size))
        self.vbo.write(data)
        self._texture.use(0)
        self.store.patterns.use(1)
        self.vao.render(moderngl.TRIANGLES, vertices=len(data) // _FLOATS)
        del data[:]

    def _textured(
        self,
        region: Region,
        box: tuple[float, float, float, float],
        color: AnyColor,
    ) -> None:
        self._use_texture(region.texture)
        x0, y0, x1, y1 = box
        u0, v0, u1, v1 = region.u0, region.v0, region.u1, region.v1
        c = _rgba(color)
        tail = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self._data.extend((
            x0, y0, u0, v0, *c, *tail, x1, y0, u1, v0, *c, *tail, x1, y1, u1, v1, *c, *tail,
            x0, y0, u0, v0, *c, *tail, x1, y1, u1, v1, *c, *tail, x0, y1, u0, v1, *c, *tail,
        ))  # fmt: skip

    def _sdf_quad(
        self,
        box: tuple[float, float, float, float],
        local: tuple[float, float, float, float],
        color: AnyColor,
        shape: tuple[float, float, float, float],
        uv: tuple[float, float] = (0.0, 0.0),
    ) -> None:
        """An axis-aligned quad whose ``local`` coordinates run from corner to corner."""
        x0, y0, x1, y1 = box
        l0, m0, l1, m1 = local
        c = _rgba(color)
        u, v = uv
        self._data.extend((
            x0, y0, u, v, *c, l0, m0, *shape, x1, y0, u, v, *c, l1, m0, *shape,
            x1, y1, u, v, *c, l1, m1, *shape, x0, y0, u, v, *c, l0, m0, *shape,
            x1, y1, u, v, *c, l1, m1, *shape, x0, y1, u, v, *c, l0, m1, *shape,
        ))  # fmt: skip

    def _disc(self, center: Point, radius: float, color: AnyColor, *, inner: float = -1.0) -> None:
        cx, cy = center
        m = radius + 1.0
        self._sdf_quad(
            (cx - m, cy - m, cx + m, cy + m), (-m, -m, m, m), color, (_DISC, radius, inner, 0.0)
        )

    def _segment(
        self,
        a: Point,
        b: Point,
        width: float,
        color: AnyColor,
        *,
        round_caps: bool,
        mode: int = _SEGMENT,
    ) -> None:
        ax, ay = a
        dx, dy = b[0] - ax, b[1] - ay
        length = math.hypot(dx, dy)
        half = width / 2
        if length < 1e-6:
            if round_caps and mode == _SEGMENT:
                self._disc(a, half, color)
            return
        ux, uy = dx / length, dy / length
        nx, ny = -uy, ux
        along = half + 1.0 if round_caps else 1.0
        across = half + 1.0
        s0, s1 = -along, length + along
        corners = (
            (ax + ux * s0 - nx * across, ay + uy * s0 - ny * across, s0, -across),
            (ax + ux * s1 - nx * across, ay + uy * s1 - ny * across, s1, -across),
            (ax + ux * s1 + nx * across, ay + uy * s1 + ny * across, s1, across),
            (ax + ux * s0 + nx * across, ay + uy * s0 + ny * across, s0, across),
        )
        c = _rgba(color)
        shape = (float(mode), length, half, 1.0 if round_caps else 0.0)
        data = self._data
        for i in (0, 1, 2, 0, 2, 3):
            x, y, lx, ly = corners[i]
            data.extend((x, y, nx, ny, *c, lx, ly, *shape))

    def _round_box(
        self, rect: RectLike, color: AnyColor, radius: float, *, border: float = 0.0
    ) -> None:
        if rect.width <= 0 or rect.height <= 0:
            return
        hw, hh = rect.width / 2, rect.height / 2
        cx, cy = rect.x + hw, rect.y + hh
        r = max(0.0, min(float(radius), hw, hh))
        mode = _RBORDER if border > 0 else _RBOX
        self._sdf_quad(
            (cx - hw - 1, cy - hh - 1, cx + hw + 1, cy + hh + 1),
            (-hw - 1, -hh - 1, hw + 1, hh + 1),
            color,
            (float(mode), hw, hh, r),
            uv=(border, 0.0),
        )
