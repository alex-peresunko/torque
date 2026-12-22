"""Storm clouds, lightning bolts and bursting balloons on screen.

Clouds are drawn from the physics (where they are and how charged they are); bolts from the
strikes the session reports. Flicker and bolt shapes come from their own random generator,
so they never touch the simulation.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pygame

from torque.game.render import textures
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.ui import theme
from torque.physics.storms import StormCloud, Storms, Strike, TargetKind
from torque.physics.vehicle import Vehicle

BOLT_S = 0.35
"""How long a bolt stays on screen."""
FLASH_S = 0.22
POP_S = 0.45

_CLOUD = (160, 166, 194)
_SPARK = (214, 230, 255)
_BOLT = (246, 250, 255)
_HALO = (150, 186, 255)
_PUFFS = 9
_RAIN = (170, 184, 210)
_RAIN_COLUMNS = 16
_RAIN_SPEED = 9.0
_RAIN_DEPTH_M = 9.0
"""How far below the cloud the rain is drawn (it disappears behind the ground)."""


@dataclass
class _Bolt:
    strike: Strike
    path: list[tuple[float, float]]
    """World points from the cloud to the hit, jagged."""
    branches: list[list[tuple[float, float]]]
    age: float = 0.0


@dataclass
class _Pop:
    x: float
    y: float
    color: theme.Color
    shreds: list[tuple[float, float, float]]
    """Direction (rad), speed (m/s) and spin of each shred."""
    age: float = 0.0


def _puffs(cloud: StormCloud) -> list[tuple[float, float, float]]:
    """The cloud's lumps as ``(dx, dy, radius)`` from its underside centre, in metres."""
    rng = random.Random(round(cloud.x * 100))
    w = cloud.half_width
    out: list[tuple[float, float, float]] = []
    for k in range(_PUFFS):
        t = (k + 0.5) / _PUFFS * 2.0 - 1.0  # -1..1 across the cloud
        r = (1.0 - 0.45 * t * t) * w * rng.uniform(0.32, 0.42)
        out.append((t * w * 0.85, r * rng.uniform(0.9, 1.5), r))
    return out


_SPRITE = (512, 288)
_SPRITE_REACH = 1.42
"""Half the sprite's width, in half-widths of the cloud."""


@lru_cache(maxsize=12)
def _cloud_sprite(seed: int) -> pygame.Surface:
    """A thunderhead in greys: billowing and lit on top, dark and flat below."""
    w, h = _SPRITE
    noise = textures.sky_noise().astype(float) / 255.0
    ys, xs = np.mgrid[0:h, 0:w]
    ox, oy = seed * 131 % 512, seed * 71 % 512

    def billows(scale: float, dx: float = 0.0, dy: float = 0.0) -> np.ndarray:
        u = (((xs + dx) * scale).astype(int) + ox) % 512
        v = (((ys + dy) * scale).astype(int) + oy) % 512
        found: np.ndarray = noise[v, u, 1]
        return found

    def inside(dx: float = 0.0, dy: float = 0.0) -> np.ndarray:
        x = ((xs + dx) / w * 2 - 1) * 1.12
        up = 1.0 - (ys + dy) / h
        dome = 0.62 * np.sqrt(np.clip(1.0 - x * x, 0.0, 1.0))
        lumps = (billows(1.0, dx, dy) - 0.5) * 0.42 + (billows(2.0, dx, dy) - 0.5) * 0.14
        top = 0.2 + dome + lumps * np.clip(1.25 - np.abs(x), 0.0, 1.0) - up
        flat = (up - 0.17 + (billows(1.0, dx, 0) - 0.5) * 0.09) * 1.6
        body: np.ndarray = np.minimum(np.minimum(top, flat), (1.0 - np.abs(x)) * 1.5)
        return body

    d = inside()
    toward_sun = np.clip(inside(9.0, -14.0), 0.0, None)
    light = np.exp(-toward_sun * 6.0) * 0.8 + 0.3 * np.clip(1.0 - ys / h - 0.25, 0.0, 1.0)
    light += (billows(1.6) - 0.5) * 0.22
    grey = np.clip(70 + 185 * light, 0, 255)
    alpha = np.clip(d / 0.07, 0.0, 1.0) ** 1.2 * 250
    image = pygame.Surface(_SPRITE, pygame.SRCALPHA)
    pygame.surfarray.pixels3d(image)[:] = np.repeat(grey.T[:, :, None], 3, axis=2).astype(np.uint8)
    pygame.surfarray.pixels_alpha(image)[:] = alpha.T.astype(np.uint8)
    return image


class StormFx:
    def __init__(self, seed: int = 0) -> None:
        self._rng = random.Random(seed ^ 0x570A)
        self.bolts: list[_Bolt] = []
        self.pops: list[_Pop] = []
        self.flash = 0.0
        self._popped_seen = 0
        self._flicker = 0.0

    def update(self, dt: float, strikes: list[Strike], vehicle: Vehicle) -> None:
        for bolt in self.bolts:
            bolt.age += dt
        self.bolts = [b for b in self.bolts if b.age < BOLT_S]
        for pop in self.pops:
            pop.age += dt
        self.pops = [p for p in self.pops if p.age < POP_S]
        self.flash = max(0.0, self.flash - dt)
        self._flicker += dt
        for strike in strikes:
            self.bolts.append(self._bolt(strike))
            if strike.target is not TargetKind.GROUND:
                self.flash = FLASH_S
        for balloon_id, (x, y) in vehicle.popped[self._popped_seen :]:
            self.pops.append(self._pop(x, y, theme.BALLOONS[balloon_id % len(theme.BALLOONS)]))
        self._popped_seen = len(vehicle.popped)

    def _bolt(self, strike: Strike) -> _Bolt:
        rng = self._rng
        (x0, y0), (x1, y1) = strike.top, strike.hit
        steps = max(4, round((y0 - y1) / 0.6))
        path = [(x0, y0)]
        for k in range(1, steps):
            t = k / steps
            path.append((x0 + (x1 - x0) * t + rng.uniform(-0.45, 0.45), y0 + (y1 - y0) * t))
        path.append((x1, y1))
        branches: list[list[tuple[float, float]]] = []
        for _ in range(rng.randint(1, 3)):
            i = rng.randrange(1, len(path) - 1)
            bx, by = path[i]
            lean = rng.choice((-1.0, 1.0))
            branch = [(bx, by)]
            for _ in range(rng.randint(2, 3)):
                bx += lean * rng.uniform(0.25, 0.6)
                by -= rng.uniform(0.3, 0.6)
                branch.append((bx, by))
            branches.append(branch)
        return _Bolt(strike, path, branches)

    def _pop(self, x: float, y: float, color: theme.Color) -> _Pop:
        rng = self._rng
        shreds = [
            (rng.uniform(0.0, math.tau), rng.uniform(1.5, 4.0), rng.uniform(-9.0, 9.0))
            for _ in range(7)
        ]
        return _Pop(x, y, color, shreds)

    # ---- drawing -------------------------------------------------------------------------

    def draw_clouds(self, canvas: Canvas, camera: Camera, storms: Storms, t: float) -> None:
        x0, x1 = camera.visible_x_range(margin_m=6.0)
        for cloud in storms.clouds_between(x0, x1):
            self._draw_cloud(canvas, camera, cloud, t)

    def _draw_cloud(self, canvas: Canvas, camera: Camera, cloud: StormCloud, t: float) -> None:
        cx = cloud.center_x(t)
        puffs = _puffs(cloud)
        charge = cloud.charge(t)
        scale = camera.scale(1.0)
        _draw_rain(canvas, camera, cloud, t)
        sprite = _cloud_sprite(round(cloud.x * 10) % 9973)
        width = cloud.half_width * 2 * _SPRITE_REACH * scale
        tall = width * _SPRITE[1] / _SPRITE[0]
        at = camera.world_to_screen(cx, cloud.base)
        canvas.image(
            sprite,
            (at[0], at[1] + tall * 0.17),
            anchor="midbottom",
            size=(width, tall),
            tint=theme.lerp_color(_CLOUD, _SPARK, 0.25 * charge),
        )
        if charge > 0.0:
            # flickers inside the cloud, quicker and brighter as it is about to strike
            beat = math.sin(self._flicker * (22.0 + 30.0 * charge) + cloud.x)
            if beat > 0.2:
                dx, dy, r = puffs[round(cloud.x * 7 + self._flicker * 9) % len(puffs)]
                center = camera.world_to_screen(cx + dx, cloud.base + dy)
                alpha = round(min(255, 90 + 150 * charge * beat) / 8) * 8
                with canvas.unlit():
                    canvas.glow(center, max(8, round(r * scale * 2.0 / 4) * 4), _SPARK, alpha)

    def draw_bolts(self, canvas: Canvas, camera: Camera) -> None:
        for bolt in self.bolts:
            t = bolt.age / BOLT_S
            alpha = round(255 * (1.0 - t) ** 0.7 / 8) * 8
            if alpha <= 0:
                continue
            path = [camera.world_to_screen(x, y) for x, y in bolt.path]
            width = max(2.0, camera.scale(0.07))
            canvas.polyline(path, width * 3.0, (*_HALO, alpha // 3))
            canvas.polyline(path, width, (*_BOLT, alpha))
            for branch in bolt.branches:
                points = [camera.world_to_screen(x, y) for x, y in branch]
                canvas.polyline(points, width * 0.5, (*_BOLT, alpha * 2 // 3))
            radius = max(8, round(camera.scale(0.8) / 4) * 4)
            canvas.glow(path[-1], radius, _HALO, alpha)

    def draw_pops(self, canvas: Canvas, camera: Camera) -> None:
        for pop in self.pops:
            t = pop.age / POP_S
            alpha = round(255 * (1.0 - t) / 8) * 8
            if alpha <= 0:
                continue
            ring = camera.scale(0.3 + 0.9 * t)
            canvas.ring(camera.world_to_screen(pop.x, pop.y), ring, (*_SPARK, alpha))
            for angle, speed, spin in pop.shreds:
                d = speed * pop.age
                x = pop.x + math.cos(angle) * d
                y = pop.y + math.sin(angle) * d - 4.0 * pop.age * pop.age
                a = angle + spin * pop.age
                half = 0.09
                p = camera.world_to_screen(x - math.cos(a) * half, y - math.sin(a) * half)
                q = camera.world_to_screen(x + math.cos(a) * half, y + math.sin(a) * half)
                canvas.line(p, q, max(1.5, camera.scale(0.06)), (*pop.color, alpha))

    def draw_flash(self, canvas: Canvas) -> None:
        if self.flash <= 0.0:
            return
        alpha = round(70 * self.flash / FLASH_S)
        canvas.fill_rect(pygame.Rect((0, 0), canvas.get_size()), (*_BOLT, alpha))


def _draw_rain(canvas: Canvas, camera: Camera, cloud: StormCloud, t: float) -> None:
    """Streaks of rain falling from the cloud to the ground: seen even when the cloud is
    above the view, and lit up as it charges."""
    cx = cloud.center_x(t)
    charge = cloud.charge(t)
    ground = cloud.base - _RAIN_DEPTH_M
    fall = cloud.base - ground
    color = theme.lerp_color(_RAIN, _SPARK, charge)
    alpha = round((90 + 80 * charge) / 8) * 8
    width = max(1.0, camera.scale(0.02))
    for k in range(_RAIN_COLUMNS):
        u = (k + 0.5) / _RAIN_COLUMNS * 2.0 - 1.0
        x = cx + u * cloud.half_width * 0.85
        for drop in range(3):
            phase = ((k * 0.618 + drop / 3.0) % 1.0) * fall
            y = cloud.base - (t * _RAIN_SPEED + phase) % fall
            head = camera.world_to_screen(x - 0.06 * (cloud.base - y), y)
            tail = camera.world_to_screen(x - 0.06 * (cloud.base - y) + 0.05, y + 0.55)
            canvas.line(tail, head, width, (*color, alpha))
