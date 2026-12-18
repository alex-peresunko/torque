"""Thin wrapper around a pymunk Space with the project's conventions (ADR 0003/0004)."""

from __future__ import annotations

from enum import IntEnum

import pymunk

from torque.config import PhysicsConfig

VEHICLE_GROUP = 1
"""Shape-filter group shared by all vehicle shapes: a vehicle never collides with itself."""


class CollisionType(IntEnum):
    TERRAIN = 1
    VEHICLE = 2
    CORE = 3
    OBSTACLE = 4


class PhysicsWorld:
    def __init__(self, config: PhysicsConfig) -> None:
        self.config = config
        self.space = pymunk.Space()
        self.space.gravity = (0.0, config.gravity)
        self.space.iterations = config.iterations
        self._time = 0.0

    @property
    def dt(self) -> float:
        return self.config.dt

    @property
    def time(self) -> float:
        return self._time

    def step(self) -> None:
        self.space.step(self.config.dt)
        self._time += self.config.dt
