"""Fuel boxes: one at the entrance of every zone after the opening Meadow.

A box sits in the zone's calm run-in (no features there), so it never hangs over a gap or
a wall. Driving any part of the vehicle through it refills the battery. Boxes have no
physics shape: they never collide, so they cannot change how a vehicle handles.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from torque.config import GameRules
from torque.physics.terrain import TerrainGenerator

BOX_OFFSET_M = 4.0
"""How far past the zone sign the box sits."""
_SEARCH_M = 5.0
"""Boxes further than this from the vehicle are not checked each step."""


@dataclass(slots=True)
class FuelBox:
    zone_index: int
    x: float
    y: float
    """Ground height under the box."""
    collected: bool = False


class FuelBoxes:
    """The boxes of one run, created lazily as the track is explored."""

    def __init__(self, generator: TerrainGenerator, rules: GameRules) -> None:
        self.generator = generator
        self.radius = rules.fuel_pickup_radius_m
        self._boxes: dict[int, FuelBox] = {}

    def between(self, x0: float, x1: float) -> list[FuelBox]:
        """Boxes whose position lies in ``[x0, x1]``, in track order."""
        start = self.generator.config.start_pad_m
        if x1 < start:
            return []
        zones = self.generator.plan.zones_between(max(x0, start), x1)
        boxes = [self._box(z.index) for z in zones if z.index > 0]
        return [b for b in boxes if x0 <= b.x <= x1]

    def next_after(self, x: float) -> FuelBox:
        """The first box not yet collected that lies ahead of ``x``."""
        index = max(1, self.generator.zone_at(x).index)
        while True:
            box = self._box(index)
            if box.x > x and not box.collected:
                return box
            index += 1

    def collect(self, points: Iterable[tuple[float, float]]) -> list[FuelBox]:
        """Mark and return the boxes that any of ``points`` (part positions) has reached."""
        pts = list(points)
        if not pts:
            return []
        xs = [p[0] for p in pts]
        taken: list[FuelBox] = []
        for box in self.between(min(xs) - _SEARCH_M, max(xs) + _SEARCH_M):
            if box.collected:
                continue
            centre = (box.x, box.y + self.radius / 2)
            if any(math.dist(p, centre) <= self.radius for p in pts):
                box.collected = True
                taken.append(box)
        return taken

    def _box(self, zone_index: int) -> FuelBox:
        box = self._boxes.get(zone_index)
        if box is None:
            x = self.generator.plan.zone(zone_index).start + BOX_OFFSET_M
            box = FuelBox(zone_index, x, self.generator.height(x))
            self._boxes[zone_index] = box
        return box
