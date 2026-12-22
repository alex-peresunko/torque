# ADR 0010 — Motors, tyres, air and wreckage behave like the real thing

**Status:** accepted. Physics version 2.

**Context.** Measured on physics version 1:
- a wheel spinning in the air was braked as if it carried weight, and stopped within 2 s;
- full throttle down a 15° slope was slower than coasting (6.3 against 9.0 m/s) and used 30 kJ;
- wind and drag were separate forces, so a craft adrift ended up at twice the wind's speed,
  and parts already lost still counted toward the vehicle's drag;
- joints spun freely, so a frame lying on the ground rolled on them like little wheels;
- parts that broke off passed through the vehicle, and balloons had no ceiling.

**Decision.**
- **Motors** have full torque up to 60% of their top spin rate, fading to none at the top. A
  wheel turned faster than its motor is told to is braked with at most 30% of full torque, and
  half of that work charges the battery.
- **Rolling resistance** follows each wheel's measured ground load.
- **Tyres** lose up to 20% of their grip as the tread slides (0.5 to 3 m/s).
- **Air** acts on each connected piece by its speed *through the air*, wind included, with one
  coefficient. It is still shared out by mass, so it neither damps spins nor cushions landings;
  putting it on each part separately did both.
- **Balloons** lose lift in thin air as wings do.
- **Nodes** are geared to one of their rigid links, and to another when it breaks. A node held
  only by ropes or springs still spins freely.
- **Broken-off pieces** get a collision group of their own once they are clear of the rest.

**Consequences.** Old challenge codes are marked as driven under other physics. Over 12 seeds the
starters' median distances moved by less than 3%, and a step costs about the same.

**Left as they are, on purpose:** a gyro pushes against the world, distance itself costs
charge, a rocket dies with its beam, and long beams are as strong under compression as short
ones (no buckling; changed by ADR 0011).
