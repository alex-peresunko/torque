"""Camera-like finishing of the world picture on the GPU (ADR 0008).

From the resolved frame, at a quarter of its resolution: the bright parts, softly
thresholded, blurred at two radii into bloom; and the same bright parts smeared toward the
sun into light shafts. Both are added back to the frame, which then gets a gentle filmic
contrast curve, a touch more saturation and a warm-highlights/cool-shadows tone.
"""

from __future__ import annotations

from dataclasses import dataclass

import moderngl

from torque.game.render.moods import Mood

_QUAD_VERTEX = """
#version 330
in vec2 in_pos;
out vec2 v_uv;
void main() {
    v_uv = in_pos * 0.5 + 0.5;
    gl_Position = vec4(in_pos, 0.0, 1.0);
}
"""

_BRIGHT = """
#version 330
uniform sampler2D u_scene;
in vec2 v_uv;
out vec4 f_color;
void main() {
    vec3 c = textureLod(u_scene, v_uv, 2.0).rgb;
    float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
    // soft knee: only the brightest parts (the sun and its halo, glints)
    float k = smoothstep(0.93, 1.0, l);
    // and things that glow in a colour: one channel full, others well below it
    float top = max(c.r, max(c.g, c.b));
    float low = min(c.r, min(c.g, c.b));
    k = max(k, 0.75 * smoothstep(0.94, 1.0, top) * smoothstep(0.35, 0.6, top - low));
    f_color = vec4(c * k, 1.0);
}
"""

_BLUR = """
#version 330
uniform sampler2D u_tex;
uniform vec2 u_step;
in vec2 v_uv;
out vec4 f_color;
void main() {
    float w[5] = float[](0.227, 0.195, 0.122, 0.054, 0.016);
    vec4 c = texture(u_tex, v_uv) * w[0];
    for (int i = 1; i < 5; i++) {
        c += texture(u_tex, v_uv + u_step * float(i)) * w[i];
        c += texture(u_tex, v_uv - u_step * float(i)) * w[i];
    }
    f_color = c;
}
"""

_SHAFTS = """
#version 330
uniform sampler2D u_bright;
uniform vec2 u_sun;      // texture coordinates (may lie outside the frame)
uniform float u_aspect;  // width / height
in vec2 v_uv;
out vec4 f_color;
const int N = 48;
void main() {
    vec2 to_sun = u_sun - v_uv;
    vec2 step = to_sun / float(N) * 0.85;
    vec2 uv = v_uv;
    float decay = 1.0;
    vec3 sum = vec3(0.0);
    for (int i = 0; i < N; i++) {
        uv += step;
        vec2 d = (uv - u_sun) * vec2(u_aspect, 1.0);
        // only light near the sun casts shafts
        float near = exp(-dot(d, d) * 60.0);
        sum += texture(u_bright, uv).rgb * near * decay;
        decay *= 0.965;
    }
    f_color = vec4(sum / float(N) * 5.0, 1.0);
}
"""

_COMPOSITE = """
#version 330
uniform sampler2D u_scene;
uniform sampler2D u_bloom_near;
uniform sampler2D u_bloom_far;
uniform sampler2D u_shafts;
uniform vec3 u_warm;    // tint of the highlights
uniform vec3 u_cool;    // tint of the shadows
uniform float u_glow;
in vec2 v_uv;
out vec4 f_color;
void main() {
    vec3 c = texture(u_scene, v_uv).rgb;
    vec3 bloom = texture(u_bloom_near, v_uv).rgb * 0.2 + texture(u_bloom_far, v_uv).rgb * 0.3;
    vec3 shafts = texture(u_shafts, v_uv).rgb * u_warm * u_glow;
    // light adds like light: screen it in, so whites do not clip harshly
    c = 1.0 - (1.0 - c) * (1.0 - bloom) * (1.0 - shafts * 0.55);
    // gentle filmic contrast around the middle greys
    c = mix(c, c * c * (3.0 - 2.0 * c), 0.22);
    float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
    c = mix(vec3(l), c, 1.1);
    // warm highlights, cool shadows
    c += (u_warm - dot(u_warm, vec3(0.333))) * 0.1 * smoothstep(0.4, 1.0, l);
    c += (u_cool - dot(u_cool, vec3(0.333))) * 0.09 * (1.0 - smoothstep(0.0, 0.5, l));
    vec2 q = fract(gl_FragCoord.xy * vec2(0.0671, 0.0583));
    float grain = fract(52.98 * fract(dot(q, vec2(1.0, 1.7)))) - 0.5;
    f_color = vec4(clamp(c + grain / 200.0, 0.0, 1.0), 1.0);
}
"""


@dataclass
class _Buffer:
    texture: moderngl.Texture
    fbo: moderngl.Framebuffer

    def release(self) -> None:
        self.fbo.release()
        self.texture.release()


class PostProcess:
    """The finishing passes, with quarter-resolution buffers sized to the frame."""

    def __init__(self, ctx: moderngl.Context, quad: moderngl.Buffer) -> None:
        self.ctx = ctx

        def program(fragment: str) -> tuple[moderngl.Program, moderngl.VertexArray]:
            prog = ctx.program(vertex_shader=_QUAD_VERTEX, fragment_shader=fragment)
            return prog, ctx.vertex_array(prog, [(quad, "2f", "in_pos")])

        self.bright, self.bright_vao = program(_BRIGHT)
        self.blur, self.blur_vao = program(_BLUR)
        self.shafts, self.shafts_vao = program(_SHAFTS)
        self.composite, self.composite_vao = program(_COMPOSITE)
        self.composite["u_scene"] = 0
        self.composite["u_bloom_near"] = 1
        self.composite["u_bloom_far"] = 2
        self.composite["u_shafts"] = 3
        self._size: tuple[int, int] | None = None
        self._buffers: list[_Buffer] = []

    def release(self) -> None:
        for b in self._buffers:
            b.release()
        self._buffers = []
        self._size = None

    def apply(
        self,
        scene: moderngl.Texture,
        out: moderngl.Framebuffer,
        sun: tuple[float, float],
        mood: Mood | None = None,
    ) -> None:
        """Draw the finished ``scene`` into ``out`` (same size), graded in the light of
        ``mood``; ``sun`` in 0..1 texture space."""
        ctx = self.ctx
        w, h = scene.size
        self._ensure((w, h))
        near, far, far2, ray = self._buffers
        scene.build_mipmaps()
        scene.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
        ctx.disable(moderngl.BLEND)

        # bright parts at a quarter size, then blurred at two radii
        near.fbo.use()
        scene.use(0)
        self.bright_vao.render(moderngl.TRIANGLE_STRIP)
        bright = near
        qw, qh = near.texture.size
        self._blur_into(bright, far, (1.0 / qw, 0.0))
        self._blur_into(far, near, (0.0, 1.0 / qh))  # near: small bloom
        self._blur_into(near, far2, (3.0 / qw, 0.0))
        self._blur_into(far2, far, (0.0, 3.0 / qh))  # far: wide bloom

        # shafts from the small bloom (cleaner than the raw threshold)
        ray.fbo.use()
        near.texture.use(0)
        self.shafts["u_sun"] = sun
        self.shafts["u_aspect"] = w / h
        self.shafts_vao.render(moderngl.TRIANGLE_STRIP)

        warm, cool = ((255, 235, 194), (100, 120, 160)) if mood is None else (mood.sun, mood.high)
        self.composite["u_warm"] = tuple(c / 255 for c in warm)
        self.composite["u_cool"] = tuple(c / 255 for c in cool)
        self.composite["u_glow"] = 1.0 if mood is None else mood.glow
        scene.filter = (moderngl.LINEAR, moderngl.LINEAR)
        out.use()
        ctx.viewport = (0, 0, w, h)
        scene.use(0)
        near.texture.use(1)
        far.texture.use(2)
        ray.texture.use(3)
        self.composite_vao.render(moderngl.TRIANGLE_STRIP)
        ctx.enable(moderngl.BLEND)

    def _blur_into(self, src: _Buffer, dst: _Buffer, step: tuple[float, float]) -> None:
        dst.fbo.use()
        src.texture.use(0)
        self.blur["u_step"] = step
        self.blur_vao.render(moderngl.TRIANGLE_STRIP)

    def _ensure(self, size: tuple[int, int]) -> None:
        if size == self._size:
            return
        self.release()
        quarter = (max(1, size[0] // 4), max(1, size[1] // 4))
        for _ in range(4):
            texture = self.ctx.texture(quarter, 4)
            texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
            texture.repeat_x = texture.repeat_y = False
            self._buffers.append(
                _Buffer(texture, self.ctx.framebuffer(color_attachments=[texture]))
            )
        self._size = size
