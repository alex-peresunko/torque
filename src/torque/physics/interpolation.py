"""Draw frames between physics steps (ADR 0004).

Physics steps at 120 Hz but the screen refreshes at its own rate, so a frame consumes one,
two or three steps depending on timing. Drawing the raw state makes the vehicle stutter
against the smoothly scrolling world. Instead, the pose of every body before the last
step is remembered and frames are drawn ``alpha`` of the way from it to the current pose.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pymunk

_Pose = tuple[pymunk.Vec2d, float]


class PoseHistory:
    def __init__(self, space: pymunk.Space) -> None:
        self.space = space
        self._previous: dict[pymunk.Body, _Pose] = {}

    def snapshot(self) -> None:
        """Remember every body's pose; call it just before the last step of a frame."""
        self._previous = {b: (b.position, b.angle) for b in self.space.bodies}

    def position(self, body: pymunk.Body, alpha: float) -> tuple[float, float]:
        """``body``'s position ``alpha`` of the way from its previous pose to its current."""
        p = body.position
        prev = self._previous.get(body)
        if prev is None:
            return (p.x, p.y)
        q = prev[0]
        return (q.x + (p.x - q.x) * alpha, q.y + (p.y - q.y) * alpha)

    @contextmanager
    def blended(self, alpha: float) -> Iterator[None]:
        """Temporarily move every body to its in-between pose, e.g. while drawing.

        The exact current poses are put back afterwards, so the simulation (and therefore
        replays) are unaffected.
        """
        alpha = max(0.0, min(1.0, alpha))
        saved: list[tuple[pymunk.Body, _Pose]] = []
        for body, (q, qa) in self._previous.items():
            if body.space is not self.space:
                continue  # removed since the snapshot
            p, a = body.position, body.angle
            saved.append((body, (p, a)))
            body.position = (q.x + (p.x - q.x) * alpha, q.y + (p.y - q.y) * alpha)
            body.angle = qa + (a - qa) * alpha
        try:
            yield
        finally:
            for body, (p, a) in saved:
                body.position = p
                body.angle = a
