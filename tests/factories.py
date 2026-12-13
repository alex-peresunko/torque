"""Programmatic test designs, shared by unit and integration tests."""

from __future__ import annotations

from torque.domain.design import LinkKind, VehicleDesign, WheelKind


def make_buggy(*, motors: bool = True, name: str = "buggy") -> VehicleDesign:
    """A braced four-node truss with two wheels and a core on top."""
    d = VehicleDesign(name=name)
    rear = d.add_node(-1.5, 0.45)
    front = d.add_node(1.5, 0.45)
    top_r = d.add_node(-0.8, 1.3)
    top_f = d.add_node(0.8, 1.3)
    core = d.add_node(0.0, 1.7, is_core=True)
    for a, b in [
        (rear, front),
        (rear, top_r),
        (top_r, top_f),
        (top_f, front),
        (top_r, front),
        (top_r, core),
        (top_f, core),
    ]:
        d.connect(a.id, b.id, LinkKind.BEAM)
    kind = WheelKind.MOTOR if motors else WheelKind.FREE
    d.attach_wheel(rear.id, kind)
    d.attach_wheel(front.id, kind)
    return d
