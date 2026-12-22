"""Every light in the world: the headlight, rocket flames, lightning, fuel boxes, crystals.

They matter as much as the mood is dark (:attr:`Mood.night`); flames and lightning always do.
"""

from __future__ import annotations

import math

import numpy as np
import pygame

from torque.game.render.backdrop import hash01
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas, Lamp
from torque.game.render.cave_fx import crystal_lamps
from torque.game.render.moods import Mood
from torque.game.render.storm_fx import StormFx
from torque.game.ui import theme
from torque.physics.session import RunSession
from torque.physics.vehicle import Vehicle

_BEAM: theme.Color = (255, 232, 190)
_BEAM_M = 11.0
_BEAM_SPREAD = 0.36
_FLAME: theme.Color = (255, 150, 70)


def _nose(vehicle: Vehicle) -> tuple[float, float, float]:
    """Where the driver's headlight sits, and which way it points."""
    body = vehicle.core.body
    a = body.angle
    r = vehicle.core.shape.radius
    return body.position.x + math.cos(a) * r, body.position.y + math.sin(a) * r, a - 0.12


def world_lamps(session: RunSession, camera: Camera, mood: Mood, storm: StormFx) -> list[Lamp]:
    """The lamps in view, most important first."""
    vehicle = session.vehicle
    px = camera.scale
    lamps: list[Lamp] = []
    for bolt in storm.bolts:
        fade = max(0.0, 1.0 - bolt.age / 0.3)
        at = camera.world_to_screen(*bolt.strike.hit)
        lamps.append(Lamp(at, px(14.0), (190, 214, 255), 2.2 * fade))
    flicker = 0.85 + 0.3 * hash01(pygame.time.get_ticks() // 40, 7)
    for t in vehicle.thrusters.values():
        body = vehicle.links[t.link_id].body
        if t.firing and body is not None:
            at = camera.world_to_screen(body.position.x, body.position.y)
            lamps.append(Lamp(at, px(6.0), _FLAME, (0.6 + 0.55 * mood.night) * flicker))
    if mood.night > 0.05:
        x, y, a = _nose(vehicle)
        at = camera.world_to_screen(x, y)
        charge = min(1.0, vehicle.energy_fraction * 6.0)
        power = mood.night * (0.25 + 0.75 * charge)
        lamps.append(Lamp(at, px(_BEAM_M), _BEAM, 1.9 * power, -a, _BEAM_SPREAD * 1.5))
        lamps.append(Lamp(at, px(3.4), _BEAM, 0.6 * power))
        lo, hi = camera.visible_x_range(margin_m=3.0)
        lamps += [
            Lamp(camera.world_to_screen(box.x, box.y + 0.3), px(3.2), theme.OK, 0.9 * mood.night)
            for box in session.fuel.between(lo, hi)
            if not box.collected
        ]
        lamps += crystal_lamps(camera, session.terrain, mood.night)
    return lamps


def draw_headlight(canvas: Canvas, camera: Camera, vehicle: Vehicle, mood: Mood) -> None:
    """The headlight's beam hanging in the misty air."""
    if mood.night < 0.05 or not canvas.rich:
        return
    x, y, a = _nose(vehicle)
    charge = min(1.0, vehicle.energy_fraction * 6.0)
    alpha = 135 * mood.night * charge
    # a fan of slices, brightest along its axis, dying out with distance and to the sides
    slices = 48
    sx, sy = camera.world_to_screen(x, y)
    turn = np.linspace(-1.0, 1.0, slices + 1)
    b = a + _BEAM_SPREAD * 1.25 * turn
    reach = camera.scale(_BEAM_M * 0.78)
    rim = np.stack((sx + np.cos(b) * reach, sy - np.sin(b) * reach), axis=1)
    strength = alpha * np.cos(turn * math.pi / 2) ** 1.5
    corners = np.empty((slices, 3, 2))
    corners[:, 0] = (sx, sy)
    corners[:, 1], corners[:, 2] = rim[:-1], rim[1:]
    colors = np.zeros((slices, 3, 4))
    colors[:, :, :3] = _BEAM
    colors[:, 0, 3] = (strength[:-1] + strength[1:]) / 2
    with canvas.unlit():
        canvas.mesh(corners, colors)
        canvas.glow((sx, sy), round(camera.scale(0.55)), _BEAM, round(210 * mood.night * charge))
