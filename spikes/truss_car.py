"""Throwaway physics spike: validate the node/beam truss model (ADR 0003).

Run headless: ``uv run python spikes/truss_car.py``
Checks truss rigidity, motor drive direction, joint impulse readout and step cost.
Not shipped; not part of the package.
"""

from __future__ import annotations

import itertools
import math
import time

import pymunk

DT = 1 / 120
GROUP = 1


def make_node(space: pymunk.Space, pos: tuple[float, float], mass: float = 0.5) -> pymunk.Body:
    body = pymunk.Body(mass, pymunk.moment_for_circle(mass, 0, 0.1))
    body.position = pos
    shape = pymunk.Circle(body, 0.1)
    shape.filter = pymunk.ShapeFilter(group=GROUP)
    shape.friction = 0.8
    space.add(body, shape)
    return body


def make_beam(
    space: pymunk.Space, a: pymunk.Body, b: pymunk.Body
) -> tuple[pymunk.Body, list[pymunk.PivotJoint]]:
    pa, pb = a.position, b.position
    length = (pb - pa).length
    mass = 2.0 * length
    body = pymunk.Body(
        mass, pymunk.moment_for_segment(mass, (-length / 2, 0), (length / 2, 0), 0.05)
    )
    body.position = (pa + pb) / 2
    body.angle = (pb - pa).angle
    shape = pymunk.Segment(body, (-length / 2, 0), (length / 2, 0), 0.05)
    shape.filter = pymunk.ShapeFilter(group=GROUP)
    shape.friction = 0.8
    ja = pymunk.PivotJoint(body, a, pa)
    jb = pymunk.PivotJoint(body, b, pb)
    space.add(body, shape, ja, jb)
    return body, [ja, jb]


def make_wheel(
    space: pymunk.Space, node: pymunk.Body, ref: pymunk.Body | None, radius: float = 0.5
) -> tuple[pymunk.Body, pymunk.SimpleMotor | None]:
    mass = 4.0
    body = pymunk.Body(mass, pymunk.moment_for_circle(mass, 0, radius))
    body.position = node.position
    shape = pymunk.Circle(body, radius)
    shape.filter = pymunk.ShapeFilter(group=GROUP)
    shape.friction = 1.0
    space.add(body, shape, pymunk.PivotJoint(body, node, node.position))
    motor = None
    if ref is not None:
        motor = pymunk.SimpleMotor(ref, body, 0.0)
        motor.max_force = 400.0
        space.add(motor)
    return body, motor


def main() -> None:
    space = pymunk.Space()
    space.gravity = (0, -9.81)
    space.iterations = 30

    # sine terrain, static segments
    pts = [
        (x * 0.5, 0.3 * math.sin(x * 0.5 * 0.4) + 0.2 * math.sin(x * 0.5 * 1.3))
        for x in range(-40, 600)
    ]
    for p, q in itertools.pairwise(pts):
        seg = pymunk.Segment(space.static_body, p, q, 0.05)
        seg.friction = 0.9
        space.add(seg)

    n0 = make_node(space, (0, 1.2))
    n1 = make_node(space, (2.4, 1.2))
    n2 = make_node(space, (1.2, 2.0), mass=3.0)  # "core"
    b01, j01 = make_beam(space, n0, n1)
    _, j02 = make_beam(space, n0, n2)
    _, j12 = make_beam(space, n1, n2)
    _, m0 = make_wheel(space, n0, b01)
    _, m1 = make_wheel(space, n1, b01)
    motors = [m for m in (m0, m1) if m is not None]

    rest = (n1.position - n0.position).length
    max_strain = 0.0
    max_force = 0.0
    t0 = time.perf_counter()
    steps = int(20 / DT)
    for i in range(steps):
        for m in motors:
            m.rate = 12.0 if i * DT > 0.5 else 0.0
        space.step(DT)
        strain = abs((n1.position - n0.position).length - rest) / rest
        max_strain = max(max_strain, strain)
        for j in (*j01, *j02, *j12):
            max_force = max(max_force, j.impulse / DT)
    wall = time.perf_counter() - t0

    print(f"distance travelled: {n2.position.x - 1.2:.1f} m (sign tells motor direction)")
    print(f"max truss strain:   {max_strain * 100:.2f} %")
    print(f"max joint force:    {max_force:.0f} N")
    print(f"step cost:          {wall / steps * 1e6:.0f} us/step ({steps} steps)")
    print(f"core height:        {n2.position.y:.2f} m")


if __name__ == "__main__":
    main()
