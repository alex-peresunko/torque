"""The sky, painted by shaders (ADR 0009).

Two passes. Clouds and aurora are soft, so they are computed at half resolution into their own
buffer; the sky pass then draws gradient, sun or moon, stars and those clouds at full
resolution, with a little noise so the gradients never band.
"""

from __future__ import annotations

import moderngl
import numpy as np

from torque.game.render.moods import Mood
from torque.game.render.textures import sky_noise

_VERTEX = """
#version 330
in vec2 in_pos;
out vec2 v_uv;  // 0..1, y down
void main() {
    v_uv = vec2(in_pos.x * 0.5 + 0.5, 0.5 - in_pos.y * 0.5);
    gl_Position = vec4(in_pos, 0.0, 1.0);
}
"""

_CLOUDS = """
#version 330
uniform sampler2D u_noise;   // r smooth fbm, g billows, b fine, a broad
uniform vec2 u_size;         // logical px
uniform vec2 u_sun;          // logical px
uniform float u_horizon;     // logical px
uniform float u_time;
uniform float u_scroll;      // camera travel, px
uniform float u_cover;
uniform float u_aurora;
uniform vec3 u_cloud;
uniform vec3 u_shade;
uniform vec3 u_sun_color;
uniform vec3 u_fog;
in vec2 v_uv;
out vec4 f_color;

// how far inside a cumulus bank p is: positive inside. A bank has a flat base and
// billowing tops whose height follows a broad cover map.
float bank(vec2 p, float base, float tall, float size, float seed) {
    vec2 q = p / size;
    float cover = texture(u_noise, vec2(q.x * 0.21 + seed, seed * 1.7)).a;
    cover += (texture(u_noise, q * vec2(0.4, 0.3) + seed * 1.9).r - 0.5) * 0.3;
    float room = smoothstep(0.7 - u_cover * 0.62, 1.22 - u_cover * 0.4, cover);
    base += (texture(u_noise, vec2(q.x * 0.05 + seed * 3.1, seed)).a - 0.5) * tall * 0.45;
    float h = (base - p.y) / tall;
    float puff = texture(u_noise, q * vec2(0.55, 0.62) + seed).g;
    float fine = texture(u_noise, q * vec2(1.7, 1.8) + seed * 2.0).g;
    float s = room * 1.25 - h * 1.05
            + (puff - 0.5) * 0.85 + (fine - 0.5) * 0.2 - 0.46;
    float floor_ = smoothstep(-0.04, 0.16, h + (puff - 0.5) * 0.06);
    return min(s, floor_ * 2.0 - 1.0);
}

vec4 over(vec4 top, vec4 under) { return top + under * (1.0 - top.a); }

void main() {
    vec2 p = v_uv * u_size;
    vec4 sum = vec4(0.0);
    vec2 to_sun = (u_sun - p) / (length(u_sun - p) + 60.0);
    float sun_d = length(u_sun - p) / u_size.y;

    // aurora: curtains whose hem follows slow noise, streaked upward
    if (u_aurora > 0.01) {
        vec3 light = vec3(0.0);
        for (int i = 0; i < 3; i++) {
            float fi = float(i);
            float x = p.x / u_size.x * (0.55 + fi * 0.16) + u_scroll * 0.00002 + fi * 0.37;
            float wave = texture(u_noise, vec2(x * 0.55 + u_time * 0.004, 0.13 + fi * 0.29)).r;
            float hem = u_size.y * (0.16 + fi * 0.09 + (wave - 0.5) * 0.62);
            float up = (hem - p.y) / (u_size.y * (0.34 - fi * 0.05));
            vec2 comb = vec2(x * 3.2 + wave * 0.8 + u_time * 0.007, 0.4 + fi * 0.2 + up * 0.02);
            float ray = texture(u_noise, comb).b;
            ray = 0.35 + 1.1 * ray * ray;
            float body = smoothstep(-0.07, 0.03, up) * exp(-max(up, 0.0) * 2.6);
            vec3 tone = mix(vec3(0.16, 1.0, 0.62), vec3(0.58, 0.28, 1.0), smoothstep(0.1, 0.9, up));
            tone = mix(tone, vec3(0.1, 0.8, 0.95), fi * 0.28);
            float patches = texture(u_noise, vec2(x * 0.8 + 0.5, 0.77 + fi * 0.1)).a;
            float gate = smoothstep(0.32, 0.62, patches);
            light += tone * body * ray * (0.3 + 0.7 * gate) * (0.85 - fi * 0.2);
        }
        light *= u_aurora;
        sum = vec4(light, clamp(max(light.g, light.b) * 0.25, 0.0, 1.0));
    }

    // high ice cloud, combed out by the wind
    vec2 c = vec2(p.x + u_scroll * 0.015 + u_time * 2.0, p.y) / vec2(1500.0, 330.0);
    float comb = texture(u_noise, c + vec2(0.0, texture(u_noise, c * 0.4).r * 0.35)).r;
    float wisps = texture(u_noise, c * vec2(2.2, 4.0) + 0.3).b;
    float veil = smoothstep(0.52, 0.95, comb * 0.75 + wisps * 0.35)
               * smoothstep(1.0, 0.25, p.y / u_horizon);
    vec3 veil_color = mix(u_cloud, u_sun_color, exp(-sun_d * 2.5) * 0.6);
    sum = over(vec4(veil_color, 1.0) * veil * (0.25 + 0.4 * u_cover), sum);

    // three cumulus banks, far to near
    for (int i = 0; i < 3; i++) {
        float fi = float(i);
        float near = fi / 2.0;
        float size = mix(210.0, 520.0, near);
        float tall = mix(95.0, 215.0, near);
        float base = u_horizon * mix(0.86, 0.43, near);
        vec2 q = vec2(p.x + u_scroll * mix(0.02, 0.06, near) + u_time * mix(2.0, 6.0, near), p.y);
        float seed = 0.17 + fi * 0.31;
        float d = bank(q, base, tall, size, seed);
        float a = smoothstep(0.0, 0.14, d);
        if (a > 0.002) {
            // light falls off through the cloud on the way to the sun
            float thick = 0.0;
            for (int k = 1; k <= 3; k++) {
                vec2 at = q + to_sun * tall * 0.13 * float(k);
                thick += max(0.0, bank(at, base, tall, size, seed));
            }
            float light = exp(-thick * 1.35);
            float h = clamp((base - p.y) / tall, 0.0, 1.0);
            float body = texture(u_noise, q / size * vec2(0.9, 1.0) + seed * 1.3 - to_sun * 0.02).g;
            light = clamp(light * 0.7 + h * 0.32 + (body - 0.5) * 0.95 + 0.04, 0.0, 1.0);
            vec3 col = mix(u_shade, u_cloud, light);
            // silver lining: thin edges near the sun glow
            float rim = (1.0 - smoothstep(0.0, 0.42, d)) * exp(-sun_d * 2.6);
            col = mix(col, u_sun_color, clamp(rim * 1.1, 0.0, 0.9));
            col = mix(col, u_fog, mix(0.5, 0.06, near) * (0.6 + 0.4 * (1.0 - h)));
            sum = over(vec4(col, 1.0) * a * mix(0.75, 0.96, near), sum);
        }
    }
    f_color = sum;
}
"""

_SKY = """
#version 330
uniform sampler2D u_clouds;
uniform sampler2D u_noise;
uniform vec2 u_size;
uniform vec2 u_sun;
uniform float u_sun_size;
uniform float u_horizon;
uniform float u_time;
uniform float u_scroll;
uniform float u_stars;
uniform float u_moon;
uniform float u_glow;
uniform vec3 u_stops[4];
uniform vec3 u_sun_color;
in vec2 v_uv;
out vec4 f_color;

float hash(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float stars(vec2 p, float cell, float keep) {
    vec2 id = floor(p / cell);
    float r = hash(id);
    if (r > keep) return 0.0;
    vec2 at = (id + 0.2 + 0.6 * vec2(hash(id + 7.1), hash(id + 3.7))) * cell;
    float size = mix(0.45, 1.25, pow(hash(id + 11.3), 4.0));
    float twinkle = 0.7 + 0.3 * sin(u_time * (1.0 + 3.0 * hash(id + 5.0)) + r * 90.0);
    float d = length(p - at);
    return (smoothstep(size + 0.6, size * 0.3, d)
            + 0.14 * exp(-d * 0.7) * step(0.95, size)) * twinkle;
}

void main() {
    vec2 p = v_uv * u_size;
    float t = p.y / u_horizon;
    vec3 col = mix(u_stops[0], u_stops[1], smoothstep(0.0, 0.42, t));
    col = mix(col, u_stops[2], smoothstep(0.3, 0.84, t));
    col = mix(col, u_stops[3], smoothstep(0.7, 1.05, t));

    if (u_stars > 0.01) {
        vec2 q = p + vec2(u_scroll * 0.004, 0.0);
        float s = stars(q, 26.0, 0.42) + stars(q + 311.0, 57.0, 0.5) * 1.2;
        // a faint band of the galaxy
        float along = (p.x * 0.5 + p.y - u_size.y * 0.55) / u_size.y;
        float dust = texture(u_noise, q / 900.0).r * texture(u_noise, q / 420.0 + 0.4).b;
        float band = exp(-along * along * 16.0) * dust;
        float up = smoothstep(1.0, 0.35, t);
        col += (vec3(0.9, 0.95, 1.0) * s + vec3(0.32, 0.3, 0.5) * band) * u_stars * up;
    }

    // halo: a tight core, a broad bloom and a band of warmth along the horizon
    vec2 d = (p - u_sun) / u_size.y;
    float r = length(d);
    float halo = exp(-r * 9.0) * 0.55 + exp(-r * 3.0) * 0.34;
    float band = exp(-abs(p.y - u_horizon) / u_size.y * 7.0) * exp(-abs(d.x) * 1.7) * 0.4;
    col = 1.0 - (1.0 - col) * (1.0 - u_sun_color * min(0.95, (halo + band) * u_glow));

    float edge = length(p - u_sun) - u_sun_size;
    float disc = clamp(0.5 - edge / fwidth(edge), 0.0, 1.0);
    float core = smoothstep(1.0, 0.0, length(p - u_sun) / u_sun_size);
    vec3 face = mix(u_sun_color, vec3(1.0), 0.72 * core + 0.1);
    vec2 m = (p - u_sun) / u_sun_size;
    float seas = texture(u_noise, m * 0.17 + 0.31).r;
    float dents = texture(u_noise, m * 0.5 + 0.1).g;
    float ball = 0.72 + 0.34 * sqrt(max(0.0, 1.0 - dot(m, m)));
    vec3 moon = u_sun_color * (0.72 + 0.4 * smoothstep(0.35, 0.65, seas))
              * (0.88 + 0.2 * dents) * ball;
    col = mix(col, mix(face, moon, u_moon), disc);

    vec4 cloud = texture(u_clouds, vec2(v_uv.x, 1.0 - v_uv.y));
    col = col * (1.0 - cloud.a) + cloud.rgb;

    float grain = hash(gl_FragCoord.xy * 0.013) - 0.5;
    f_color = vec4(clamp(col + grain / 160.0, 0.0, 1.0), 1.0);
}
"""


def _vec(color: tuple[int, int, int]) -> tuple[float, float, float]:
    return (color[0] / 255, color[1] / 255, color[2] / 255)


class SkyPainter:
    """Owns the sky's shaders, its noise and the half-resolution cloud buffer."""

    def __init__(self, ctx: moderngl.Context, quad: moderngl.Buffer) -> None:
        self.ctx = ctx
        self.clouds = ctx.program(vertex_shader=_VERTEX, fragment_shader=_CLOUDS)
        self.clouds_vao = ctx.vertex_array(self.clouds, [(quad, "2f", "in_pos")])
        self.sky = ctx.program(vertex_shader=_VERTEX, fragment_shader=_SKY)
        self.sky_vao = ctx.vertex_array(self.sky, [(quad, "2f", "in_pos")])
        noise = sky_noise()
        self.noise = ctx.texture((noise.shape[1], noise.shape[0]), 4, noise.tobytes())
        self.noise.repeat_x = self.noise.repeat_y = True
        self.noise.build_mipmaps()
        self.noise.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
        self.clouds["u_noise"] = 0
        self.sky["u_clouds"] = 0
        self.sky["u_noise"] = 1
        self._size: tuple[int, int] | None = None
        self._texture: moderngl.Texture | None = None
        self._fbo: moderngl.Framebuffer | None = None

    def release(self) -> None:
        for obj in (self._fbo, self._texture):
            if obj is not None:
                obj.release()
        self._fbo = self._texture = self._size = None

    def paint(
        self,
        target: moderngl.Framebuffer,
        size: tuple[int, int],
        mood: Mood,
        *,
        horizon: float,
        scroll: float,
        time: float,
    ) -> None:
        """Fill ``target`` (``size`` logical px) with the sky of ``mood``."""
        ctx = self.ctx
        device = target.size
        self._ensure((max(1, device[0] // 2), max(1, device[1] // 2)))
        assert self._fbo is not None and self._texture is not None
        sun = (mood.sun_x * size[0], mood.sun_y * size[1])
        shared = {
            "u_size": (float(size[0]), float(size[1])),
            "u_sun": sun,
            "u_horizon": horizon,
            "u_time": time,
            "u_scroll": scroll,
            "u_sun_color": _vec(mood.sun),
        }
        ctx.disable(moderngl.BLEND)
        for name, value in shared.items():
            self.clouds[name] = value
            self.sky[name] = value
        self.clouds["u_cover"] = mood.cover
        self.clouds["u_aurora"] = mood.aurora
        self.clouds["u_cloud"] = _vec(mood.cloud)
        self.clouds["u_shade"] = _vec(mood.cloud_shade)
        self.clouds["u_fog"] = _vec(mood.fog)
        self._fbo.use()
        self.noise.use(0)
        self.clouds_vao.render(moderngl.TRIANGLE_STRIP)

        self.sky["u_sun_size"] = float(mood.sun_size)
        self.sky["u_stars"] = mood.stars
        self.sky["u_moon"] = mood.moon
        self.sky["u_glow"] = mood.glow
        self.sky["u_stops"].write(  # type: ignore[union-attr]
            np.array([_vec(c) for _, c in mood.stops], dtype="f4").tobytes()
        )
        target.use()
        self._texture.use(0)
        self.noise.use(1)
        self.sky_vao.render(moderngl.TRIANGLE_STRIP)
        ctx.enable(moderngl.BLEND)

    def _ensure(self, size: tuple[int, int]) -> None:
        if size == self._size:
            return
        self.release()
        self._texture = self.ctx.texture(size, 4)
        self._texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self._texture.repeat_x = self._texture.repeat_y = False
        self._fbo = self.ctx.framebuffer(color_attachments=[self._texture])
        self._size = size
