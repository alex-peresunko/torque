"""Storm clouds, lightning bolts and bursting balloons on screen.

Clouds are drawn from the physics (where they are and how charged they are); bolts from the
strikes the session reports. Flicker and bolt shapes come from their own random generator,
so they never touch the simulation.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pygame

from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.ui import theme
from torque.physics.storms import StormCloud, Storms, Strike, TargetKind
from torque.physics.vehicle import Vehicle

BOLT_S = 0.35
"""How long a bolt stays on screen."""
FLASH_S = 0.22
POP_S = 0.45

_BODY = (74, 80, 98)
_TOP = (112, 118, 138)
_BELLY = (50, 54, 68)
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
        for dx, dy, r in puffs:
            canvas.circle(camera.world_to_screen(cx + dx, cloud.base + dy), r * scale, _BELLY)
        for dx, dy, r in puffs:
            center = camera.world_to_screen(cx + dx, cloud.base + dy + r * 0.18)
            canvas.circle(center, r * 0.92 * scale, _BODY)
        for dx, dy, r in puffs:
            center = camera.world_to_screen(cx + dx - r * 0.12, cloud.base + dy + r * 0.42)
            canvas.circle(center, r * 0.55 * scale, _TOP)
        if charge > 0.0:
            # flickers inside the cloud, quicker and brighter as it is about to strike
            beat = math.sin(self._flicker * (22.0 + 30.0 * charge) + cloud.x)
            if beat > 0.2:
                dx, dy, r = puffs[round(cloud.x * 7 + self._flicker * 9) % len(puffs)]
                center = camera.world_to_screen(cx + dx, cloud.base + dy)
                alpha = round(min(255, 90 + 150 * charge * beat) / 8) * 8
                canvas.glow(center, max(8, round(r * scale * 1.6 / 4) * 4), _SPARK, alpha)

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
