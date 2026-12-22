"""The force through a pivot joint as a vector, which pymunk itself does not offer.

``Constraint.impulse`` is only a magnitude, and that cannot tell a squeezed beam from a
stretched one. The solver keeps the vector in its ``cpPivotJoint`` struct, so it is read from
there. The layout is the same on every 64-bit platform but private to pymunk: its version is
capped in ``pyproject.toml``, and ``tests/integration/test_buckling.py`` checks the reading
against ``Constraint.impulse`` and against a frame worked out by hand.
"""

from __future__ import annotations

from typing import Any

import pymunk
from pymunk._chipmunk_cffi import ffi as _ffi

_ffi_any: Any = _ffi
_IMPULSE_OFFSET = 200
"""Bytes before ``jAcc`` in ``cpPivotJoint``: the 104-byte ``cpConstraint``, two anchors, two
arms and a 2x2 matrix."""


def pivot_impulse(joint: pymunk.PivotJoint) -> pymunk.Vec2d:
    """The impulse (N·s) ``joint`` gave its second body in the last step; the first body got
    the opposite."""
    raw = _ffi_any.cast("char *", joint._constraint) + _IMPULSE_OFFSET
    x, y = _ffi_any.cast("double *", raw)[0:2]
    return pymunk.Vec2d(x, y)
