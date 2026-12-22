"""Loose pieces: whatever broke off the vehicle becomes solid to it.

A vehicle's own shapes share a filter group and pass through each other, because its beams
cross. A piece that came off starts out overlapping the rest, so it gets a group of its own
only once it is clear of every other part; from then on the vehicle can run it over.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

import pymunk

if TYPE_CHECKING:
    from torque.physics.vehicle import Vehicle

_FIRST_GROUP = 1000


class Debris:
    """Keeps track of the pieces of one vehicle that are still tangled with the rest."""

    def __init__(self) -> None:
        self._seen_breaks = 0
        self._tangled: list[list[pymunk.Shape]] = []
        self._shapes: list[pymunk.Shape] = []
        self._next_group = _FIRST_GROUP

    def update(self, vehicle: Vehicle) -> None:
        if vehicle.broken_count != self._seen_breaks:
            self._seen_breaks = vehicle.broken_count
            pieces = vehicle.pieces()
            self._shapes = [s for piece in pieces for s in piece]
            self._tangled = pieces[1:]
        self._tangled = [piece for piece in self._tangled if not self._free(piece)]

    def _free(self, piece: Sequence[pymunk.Shape]) -> bool:
        """Give ``piece`` a group of its own if it touches nothing else of the vehicle."""
        own = set(piece)
        others = [s.bb for s in self._shapes if s not in own]
        if any(shape.bb.intersects(bb) for shape in piece for bb in others):
            return False
        for shape in piece:
            shape.filter = pymunk.ShapeFilter(group=self._next_group)
        self._next_group += 1
        return True
