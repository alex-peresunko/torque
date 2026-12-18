"""The Gauntlet's moving obstacles: seesaws, rope bridges, wrecking balls and crushers.

Drawn from their live bodies (inside the pose blend, so they move smoothly between steps),
plus the scenery that holds them up: a seesaw's trestle, a bridge's posts and ropes, a
wrecking ball's gantry and chain, a crusher's shaft and warning lamp. Only the bodies
collide; the rest is paint.
"""

from __future__ import annotations

import math

from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.ui import theme
from torque.physics.obstacles import (
    BALL_RADIUS_M,
    BLOCK_M,
    PLANK_THICK_M,
    Live,
    Obstacles,
)
from torque.physics.terrain.gauntlet import CHASM_DEPTH_M, ObstacleKind, warning

Point = tuple[float, float]

_WOOD: theme.Color = (156, 108, 64)
_WOOD_DARK: theme.Color = (98, 66, 42)
_IRON: theme.Color = (66, 70, 80)
_IRON_LIGHT: theme.Color = (128, 134, 146)
_STONE: theme.Color = (132, 126, 118)
_HAZARD: theme.Color = (236, 186, 40)
_ROPE: theme.Color = (196, 170, 120)
_LAMP: theme.Color = (255, 70, 50)
_SPIKES = 8


def draw_obstacles(canvas: Canvas, camera: Camera, obstacles: Obstacles, t: float) -> None:
    """Every built obstacle in view."""
    x0, x1 = camera.visible_x_range(margin_m=8.0)
    for live in obstacles.live.values():
        plan = live.plan
        if plan.end < x0 or plan.start > x1:
            continue
        match plan.kind:
            case ObstacleKind.SEESAW:
                _seesaw(canvas, camera, live)
            case ObstacleKind.BRIDGE:
                _bridge(canvas, camera, live)
            case ObstacleKind.PENDULUM:
                _pendulum(canvas, camera, live)
            case ObstacleKind.CRUSHER:
                _crusher(canvas, camera, live, t)


def _px(camera: Camera, metres: float, least: float = 1.0) -> float:
    return max(least, camera.scale(metres))


def _plank(canvas: Canvas, camera: Camera, a: Point, b: Point, thick: float) -> None:
    """A wooden board from ``a`` to ``b`` (world), with grain and dark ends."""
    sa, sb = camera.world_to_screen(*a), camera.world_to_screen(*b)
    width = _px(camera, thick * 2, 3.0)
    canvas.line(sa, sb, width, _WOOD_DARK, round_caps=False)
    canvas.line(sa, sb, width * 0.72, _WOOD, round_caps=False)
    canvas.line(sa, sb, max(1.0, width * 0.12), theme.shade(_WOOD, 1.25), round_caps=False)
    canvas.shade_tube(sa, sb, width, gloss=0.15, strength=0.6, round_caps=False)


def _seesaw(canvas: Canvas, camera: Camera, live: Live) -> None:
    body = live.bodies[0]
    px, py = live.pivot
    # the trestle under the pivot
    foot = live.ground - 0.05
    spread = max(0.6, (py - foot) * 0.7)
    legs = [(px - spread, foot), (px, py), (px + spread, foot)]
    leg_w = _px(camera, 0.12, 2.0)
    pts = [camera.world_to_screen(*p) for p in legs]
    canvas.line(pts[0], pts[1], leg_w, _IRON)
    canvas.line(pts[2], pts[1], leg_w, _IRON)
    brace = [
        camera.world_to_screen(px - spread * 0.5, (foot + py) / 2),
        camera.world_to_screen(px + spread * 0.5, (foot + py) / 2),
    ]
    canvas.line(brace[0], brace[1], leg_w * 0.7, _IRON)
    half = live.plan.size / 2
    a = body.local_to_world((-half, 0.0))
    b = body.local_to_world((half, 0.0))
    _plank(canvas, camera, (a.x, a.y), (b.x, b.y), 0.1)
    hub = camera.world_to_screen(px, py)
    canvas.circle(hub, _px(camera, 0.13, 3.0), _IRON_LIGHT, outline=_IRON, outline_width=2)


def _bridge(canvas: Canvas, camera: Camera, live: Live) -> None:
    plan = live.plan
    gen_left = (plan.start, live.ground)
    planks = live.planks
    if not planks:
        return
    right_plank = planks[-1].body
    right = (plan.end, right_plank.position.y + PLANK_THICK_M) if not planks[-1].falling else None
    # the chasm's depths, darkening toward the bottom
    top_y = max(live.ground, planks[-1].body.position.y)
    for depth, alpha in ((CHASM_DEPTH_M, 120), (CHASM_DEPTH_M * 0.6, 90)):
        pit = [
            camera.world_to_screen(plan.start + 0.08, top_y - CHASM_DEPTH_M),
            camera.world_to_screen(plan.end - 0.08, top_y - CHASM_DEPTH_M),
            camera.world_to_screen(plan.end - 0.08, top_y - CHASM_DEPTH_M + depth),
            camera.world_to_screen(plan.start + 0.08, top_y - CHASM_DEPTH_M + depth),
        ]
        canvas.polygon(pit, (14, 12, 16, alpha))
    post_h = 1.1
    post_w = _px(camera, 0.12, 2.0)
    tops = []
    for x, y in [gen_left, right or (plan.end, live.ground)]:
        base = camera.world_to_screen(x, y - 0.3)
        top = camera.world_to_screen(x, y + post_h)
        canvas.line(base, top, post_w, _WOOD_DARK)
        tops.append((x, y + post_h))
    # the hand ropes sag between the posts; they snap as the planks under them fall
    standing = [p for p in planks if not p.falling]
    if len(standing) == len(planks):
        (ax, ay), (bx, by) = tops
        rope = []
        for k in range(17):
            u = k / 16
            sag = 0.55 * math.sin(math.pi * u)
            rope.append(camera.world_to_screen(ax + (bx - ax) * u, ay + (by - ay) * u - sag))
        canvas.polyline(rope, _px(camera, 0.035, 1.5), _ROPE)
    for plank in planks:
        body, shape = plank.body, plank.shape
        a = body.local_to_world(shape.a)
        b = body.local_to_world(shape.b)
        _plank(canvas, camera, (a.x, a.y), (b.x, b.y), PLANK_THICK_M)
        if plank.touched_at is not None and not plank.falling:
            # a crack opens in a plank that is about to go
            mid = camera.world_to_screen((a.x + b.x) / 2, (a.y + b.y) / 2)
            crack = _px(camera, PLANK_THICK_M * 1.6, 3.0)
            canvas.line(
                (mid[0] - crack * 0.2, mid[1] - crack * 0.5),
                (mid[0] + crack * 0.25, mid[1] + crack * 0.5),
                max(1.0, crack * 0.18),
                (40, 26, 16),
            )


def _pendulum(canvas: Canvas, camera: Camera, live: Live) -> None:
    plan = live.plan
    ax, ay = live.pivot
    ball = live.bodies[0].position
    # the gantry: two legs and a beam, behind the track
    span = 1.6
    leg_w = _px(camera, 0.18, 3.0)
    beam_y = ay + 0.25
    for side in (-1.0, 1.0):
        foot = camera.world_to_screen(ax + side * span * 1.4, live.ground - 0.2)
        head = camera.world_to_screen(ax + side * span, beam_y)
        canvas.line(foot, head, leg_w, theme.shade(_HAZARD, 0.8))
        canvas.line(foot, head, leg_w * 0.35, theme.shade(_HAZARD, 1.1))
    beam_a = camera.world_to_screen(ax - span - 0.3, beam_y)
    beam_b = camera.world_to_screen(ax + span + 0.3, beam_y)
    canvas.line(beam_a, beam_b, leg_w * 1.2, _IRON, round_caps=False)
    _hazard_stripes(canvas, camera, (ax - span - 0.3, beam_y), (ax + span + 0.3, beam_y), 0.2)
    # the chain, as links
    links = max(6, round(plan.size / 0.35))
    for k in range(links):
        u0, u1 = k / links, (k + 0.8) / links
        a = camera.world_to_screen(ax + (ball.x - ax) * u0, ay + (ball.y - ay) * u0)
        b = camera.world_to_screen(ax + (ball.x - ax) * u1, ay + (ball.y - ay) * u1)
        canvas.line(a, b, _px(camera, 0.06, 2.0), _IRON_LIGHT if k % 2 else _IRON)
    # the spiked ball
    centre = camera.world_to_screen(ball.x, ball.y)
    r = _px(camera, BALL_RADIUS_M, 4.0)
    spin = math.atan2(ball.x - ax, ay - ball.y)
    for k in range(_SPIKES):
        angle = spin + math.tau * k / _SPIKES
        dx, dy = math.cos(angle), math.sin(angle)
        base_w = r * 0.32
        tip = (centre[0] + dx * r * 1.32, centre[1] + dy * r * 1.32)
        left = (centre[0] + dx * r * 0.8 - dy * base_w, centre[1] + dy * r * 0.8 + dx * base_w)
        right = (centre[0] + dx * r * 0.8 + dy * base_w, centre[1] + dy * r * 0.8 - dx * base_w)
        canvas.polygon([left, tip, right], _IRON_LIGHT)
    canvas.circle(centre, r, _IRON, outline=(30, 32, 38), outline_width=2)
    canvas.shade_sphere(centre, r, gloss=0.7)


def _crusher(canvas: Canvas, camera: Camera, live: Live, t: float) -> None:
    plan = live.plan
    body = live.bodies[0]
    half = plan.size / 2
    bottom = body.position.y
    x = body.position.x
    view_top = camera.screen_to_world(0.0, -20.0)[1]
    # the shaft: a steel column up out of view
    shaft = [
        camera.world_to_screen(x - half * 0.45, bottom + BLOCK_M),
        camera.world_to_screen(x + half * 0.45, bottom + BLOCK_M),
        camera.world_to_screen(x + half * 0.45, max(view_top, bottom + BLOCK_M)),
        camera.world_to_screen(x - half * 0.45, max(view_top, bottom + BLOCK_M)),
    ]
    canvas.polygon(shaft, _IRON)
    canvas.shade_tube(
        camera.world_to_screen(x, bottom + BLOCK_M),
        camera.world_to_screen(x, max(view_top, bottom + BLOCK_M)),
        _px(camera, half * 0.9, 3.0),
        gloss=0.5,
        round_caps=False,
    )
    # the block
    block = [
        camera.world_to_screen(x - half, bottom),
        camera.world_to_screen(x + half, bottom),
        camera.world_to_screen(x + half, bottom + BLOCK_M),
        camera.world_to_screen(x - half, bottom + BLOCK_M),
    ]
    canvas.polygon(block, _STONE)
    inset = [
        camera.world_to_screen(x - half + 0.12, bottom + 0.4),
        camera.world_to_screen(x + half - 0.12, bottom + 0.4),
        camera.world_to_screen(x + half - 0.12, bottom + BLOCK_M - 0.12),
        camera.world_to_screen(x - half + 0.12, bottom + BLOCK_M - 0.12),
    ]
    canvas.polygon(inset, theme.shade(_STONE, 1.12))
    _hazard_stripes(canvas, camera, (x - half, bottom + 0.2), (x + half, bottom + 0.2), 0.2)
    # the lamp flashes red before it drops
    lamp = camera.world_to_screen(x, bottom + BLOCK_M - 0.35)
    lit = warning(plan, t) and (t * 8.0) % 1.0 < 0.6
    canvas.circle(lamp, _px(camera, 0.16, 3.0), _LAMP if lit else (90, 40, 36))
    if lit:
        canvas.glow(lamp, round(_px(camera, 0.9, 8.0)), _LAMP, 150)


def _hazard_stripes(canvas: Canvas, camera: Camera, a: Point, b: Point, half_h: float) -> None:
    """Yellow and black warning stripes along a - b (world, horizontal)."""
    x0, x1 = min(a[0], b[0]), max(a[0], b[0])
    y = a[1]
    band = [
        camera.world_to_screen(x0, y - half_h),
        camera.world_to_screen(x1, y - half_h),
        camera.world_to_screen(x1, y + half_h),
        camera.world_to_screen(x0, y + half_h),
    ]
    canvas.polygon(band, _HAZARD)
    step = half_h * 2.0
    x = x0 - step
    while x < x1:
        lo, hi = max(x0, x), min(x1, x + step * 0.5)
        if hi > lo:
            stripe = [
                camera.world_to_screen(lo, y - half_h),
                camera.world_to_screen(hi, y - half_h),
                camera.world_to_screen(min(x1, hi + step * 0.5), y + half_h),
                camera.world_to_screen(min(x1, lo + step * 0.5), y + half_h),
            ]
            canvas.polygon(stripe, (30, 30, 34))
        x += step
