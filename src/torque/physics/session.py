"""One run of a vehicle over terrain: fixed stepping, throttle modes and end-of-run rules."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import pymunk

from torque.config import Config
from torque.domain.design import VehicleDesign
from torque.domain.inputs import InputEvent, InputKind
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.domain.validation import has_errors, validate
from torque.physics.birds import Birds, Peck
from torque.physics.factory import VehicleFactory
from torque.physics.obstacles import Clatter, Obstacles
from torque.physics.pickups import FuelBox, FuelBoxes
from torque.physics.storms import Storms, Strike
from torque.physics.terrain import TerrainGenerator, TerrainStream
from torque.physics.vehicle import Vehicle
from torque.physics.wind import AirFlow, Wind
from torque.physics.world import CollisionType, PhysicsWorld

_ROOF_HIT_ABOVE_M = 1.5
"""A core touching terrain this far above the ground below it hit a roof or a cliff."""
_MAX_IMPACTS = 64
"""Cap on queued impacts, in case nobody drains them (headless runs)."""
_WATER_REACH_M = 12.0
"""Pools this close to the core reach the vehicle (it is never longer than this)."""


class ThrottleMode(StrEnum):
    AUTO = "auto"
    MANUAL = "manual"


class EndReason(StrEnum):
    CORE_HIT_GROUND = "core_hit_ground"
    CORE_HIT_ROOF = "core_hit_roof"
    CORE_HIT_OBSTACLE = "core_hit_obstacle"
    STUCK = "stuck"
    OUT_OF_ENERGY = "out_of_energy"
    FELL_APART = "fell_apart"
    DROWNED = "drowned"
    USER_ABORT = "user_abort"

    @property
    def description(self) -> str:
        return _DESCRIPTIONS[self]

    @property
    def is_crash(self) -> bool:
        """The driver hit the terrain."""
        return self in (
            EndReason.CORE_HIT_GROUND,
            EndReason.CORE_HIT_ROOF,
            EndReason.CORE_HIT_OBSTACLE,
        )


_DESCRIPTIONS = {
    EndReason.CORE_HIT_GROUND: "The driver hit the ground.",
    EndReason.CORE_HIT_ROOF: "The driver hit the cave roof.",
    EndReason.CORE_HIT_OBSTACLE: "The driver was hit by an obstacle.",
    EndReason.STUCK: "Stuck: no forward progress.",
    EndReason.OUT_OF_ENERGY: "Out of energy.",
    EndReason.FELL_APART: "The vehicle fell apart.",
    EndReason.DROWNED: "The driver went under for too long.",
    EndReason.USER_ABORT: "Run aborted.",
}


@dataclass(frozen=True, slots=True)
class RunResult:
    distance_m: float
    time_s: float
    reason: EndReason


class InvalidDesignError(ValueError):
    """Raised when trying to run a design that has validation errors."""


class FixedStepper:
    """Converts variable frame time into a whole number of fixed physics steps (ADR 0004)."""

    def __init__(self, dt: float, max_substeps: int) -> None:
        self.dt = dt
        self.max_substeps = max_substeps
        self._acc = 0.0

    def consume(self, frame_dt: float, speed: int = 1) -> int:
        """Steps for ``frame_dt`` of wall time; ``speed`` > 1 fast-forwards the same physics."""
        speed = max(1, speed)
        self._acc += max(0.0, frame_dt) * speed
        steps = min(self.max_substeps * speed, math.floor(self._acc / self.dt))
        self._acc -= steps * self.dt
        # drop time we could not simulate, so we never spiral
        self._acc = min(self._acc, self.dt)
        return steps

    @property
    def alpha(self) -> float:
        """How far the wall clock is past the last step, as a fraction of a step."""
        return max(0.0, min(1.0, self._acc / self.dt))


class RunSession:
    def __init__(
        self,
        design: VehicleDesign,
        seed: int,
        config: Config,
        catalog: Catalog = DEFAULT_CATALOG,
    ) -> None:
        if has_errors(validate(design, config.rules, catalog)):
            raise InvalidDesignError(f"design {design.name!r} has validation errors")
        self.design = design
        self.seed = seed
        self.config = config
        self.rules = config.rules
        self.world = PhysicsWorld(config.physics)
        self.terrain = TerrainStream(TerrainGenerator(seed, config.terrain), self.world.space)
        self.terrain.update(0.0)
        self.fuel = FuelBoxes(self.terrain.generator, config.rules)
        self._set_hazards()
        self.vehicle: Vehicle = VehicleFactory(catalog).build(
            design,
            self.world.space,
            config.rules.battery_capacity_j,
            spawn=(0.0, config.physics.spawn_clearance_m),
            rolling_resistance=config.physics.rolling_resistance,
            gravity=config.physics.gravity,
        )
        self._watch_collisions()
        self.impacts: list[float] = []
        """Impulses (N·s) of new vehicle-terrain contacts since the last :meth:`take_impacts`."""
        self.refuels: list[FuelBox] = []
        """Fuel boxes taken since the last :meth:`take_refuels`."""
        self.last_refuel_time: float | None = None
        self.throttle_mode = ThrottleMode.AUTO
        self.manual_throttle = 0.0
        self.result: RunResult | None = None
        self.steps = 0
        """Physics steps taken so far."""
        self.inputs: list[InputEvent] = []
        """Every input that changed something, in order: replaying them reproduces the run."""
        self._start_x = self.vehicle.position[0]
        self._max_x = self._start_x
        self._core_hit = False
        self._core_hit_roof = False
        self._core_hit_obstacle = False
        self._had_drive = self.vehicle.core_has_drive()
        self._progress_x = self._start_x
        self._progress_t = 0.0
        self._stopped_since: float | None = None
        self._round_parts = self.vehicle.round_parts()
        self.under_s = 0.0
        """How long the core has been fully under water, without coming up for air."""
        self.splashes: list[tuple[float, float, float, bool]] = []
        """Parts that broke the water (or mud) surface since the last :meth:`take_splashes`:
        (x, level, speed, mud)."""
        self._wet: set[int] = set()
        self.tunnel_fixes = 0
        """Times a part that went through the ground in one step was put back on top."""

    def _set_hazards(self) -> None:
        """The track's hazards besides the ground: wind, storms, birds and obstacles."""
        gen = self.terrain.generator
        self.wind = Wind(self.seed, gen.plan)
        self.storms = Storms(gen)
        self.strikes: list[Strike] = []
        """Lightning strikes since the last :meth:`take_strikes`."""
        self.birds = Birds(gen)
        self.pecks: list[Peck] = []
        """Balloons burst by birds since the last :meth:`take_pecks`."""
        self.obstacles = Obstacles(gen, self.world.space)
        self.obstacles.update(0.0, 0.0)
        self.clatters: list[Clatter] = []
        """Crushers landing and bridge planks dropping since the last :meth:`take_clatters`."""

    def _watch_collisions(self) -> None:
        self.world.space.on_collision(
            CollisionType.CORE, CollisionType.TERRAIN, begin=self._on_core_contact
        )
        self.world.space.on_collision(
            CollisionType.VEHICLE, CollisionType.TERRAIN, post_solve=self._on_vehicle_contact
        )
        self.world.space.on_collision(
            CollisionType.CORE, CollisionType.OBSTACLE, begin=self._on_core_obstacle
        )
        self.world.space.on_collision(
            CollisionType.VEHICLE, CollisionType.OBSTACLE, post_solve=self._on_vehicle_contact
        )

    # ---- read-only state -----------------------------------------------------------------

    @property
    def time(self) -> float:
        return self.world.time

    @property
    def distance(self) -> float:
        return self._max_x - self._start_x

    @property
    def speed(self) -> float:
        vx, vy = self.vehicle.velocity
        return math.hypot(vx, vy)

    @property
    def breath(self) -> float:
        """Air the driver has left, 1 (full) to 0 (drowned)."""
        return max(0.0, 1.0 - self.under_s / self.vehicle.water.breath_s)

    @property
    def is_over(self) -> bool:
        return self.result is not None

    # ---- control -------------------------------------------------------------------------

    def toggle_throttle_mode(self) -> ThrottleMode:
        if self.is_over:
            return self.throttle_mode
        self._record(InputKind.THROTTLE_MODE)
        self.throttle_mode = (
            ThrottleMode.MANUAL if self.throttle_mode is ThrottleMode.AUTO else ThrottleMode.AUTO
        )
        return self.throttle_mode

    def set_manual_throttle(self, value: float) -> None:
        value = max(-1.0, min(1.0, value))
        if value != self.manual_throttle and not self.is_over:
            self._record(InputKind.THROTTLE, value)
            self.manual_throttle = value

    def ignite(self) -> bool:
        """Light the next unused rocket (the thrust key was pressed). Returns whether one
        was lit."""
        if self.is_over or not self.vehicle.rockets_ready():
            return False
        self._record(InputKind.IGNITE)
        self.vehicle.ignite_next()
        return True

    def toggle_actuators(self) -> bool:
        """Extend/retract every piston and swing every hinge. Returns the new state."""
        if self.is_over:
            return self.vehicle.actuators_on
        self._record(InputKind.ACTUATORS)
        return self.vehicle.toggle_actuators()

    def abort(self) -> None:
        if not self.is_over:
            self._record(InputKind.ABORT)
        self._end(EndReason.USER_ABORT)

    def apply(self, event: InputEvent) -> None:
        """Give a recorded input again (replays)."""
        match event.kind:
            case InputKind.THROTTLE_MODE:
                self.toggle_throttle_mode()
            case InputKind.THROTTLE:
                self.set_manual_throttle(event.value)
            case InputKind.IGNITE:
                self.ignite()
            case InputKind.THRUST:
                if event.value > 0.5:  # runs from before one-shot rockets
                    self.ignite()
            case InputKind.ACTUATORS:
                self.toggle_actuators()
            case InputKind.ABORT:
                self.abort()

    def _record(self, kind: InputKind, value: float = 0.0) -> None:
        self.inputs.append(InputEvent(step=self.steps, kind=kind, value=value))

    # ---- simulation ----------------------------------------------------------------------

    def step(self) -> None:
        """Advance one fixed physics step and evaluate end conditions."""
        if self.is_over:
            return
        throttle = 1.0 if self.throttle_mode is ThrottleMode.AUTO else self.manual_throttle
        self.vehicle.set_throttle(throttle)
        self._feel_wind()
        self._feel_water()
        self._move_obstacles()
        self.vehicle.before_step(self.world.dt)
        before = [(b.position.x, b.position.y) for b, _ in self._round_parts]
        self.world.step()
        self._undo_tunnelling(before)
        self.vehicle.after_step(self.world.dt)
        self.steps += 1
        x = self.vehicle.position[0]
        self._use_range(x)
        self._max_x = max(self._max_x, x)
        self._collect_fuel()
        self._weather_sky()
        self._hold_breath()
        self.terrain.update(x)
        self.obstacles.update(x, self.world.time)
        self._evaluate_end()

    def aftermath_step(self) -> None:
        """After the run has ended, keep the world moving for the show: parts still fall,
        joints still snap. The result is already fixed and nothing here can change it."""
        if not self.is_over:
            return
        self._feel_wind()
        self._feel_water()
        self._move_obstacles()
        self.vehicle.before_step(self.world.dt)
        before = [(b.position.x, b.position.y) for b, _ in self._round_parts]
        self.world.step()
        self._undo_tunnelling(before)
        self.vehicle.after_step(self.world.dt)
        x = self.vehicle.position[0]
        self.terrain.update(x)
        self.obstacles.update(x, self.world.time)

    def _feel_wind(self) -> None:
        x = self.vehicle.position[0]
        gen = self.terrain.generator
        if not self.config.terrain.wind or gen.roof(x) is not None:
            # still air, or sheltered in a cave; the air still thins with height
            self.vehicle.air = AirFlow(ground=gen.height(x))
        else:
            self.vehicle.air = self.wind.flow(x, gen.height(x), self.world.time)

    def _move_obstacles(self) -> None:
        clatters = self.obstacles.step(self.world.time, self.world.dt)
        if clatters and len(self.clatters) < _MAX_IMPACTS:
            self.clatters.extend(clatters)

    def take_clatters(self) -> list[Clatter]:
        """Return and clear what the obstacles did since the last call (for sound)."""
        clatters, self.clatters = self.clatters, []
        return clatters

    def _feel_water(self) -> None:
        x = self.vehicle.position[0]
        pools = self.terrain.generator.pools_between(x - _WATER_REACH_M, x + _WATER_REACH_M)
        self.vehicle.pools = pools
        if pools:
            self._watch_splashes()
        else:
            self._wet.clear()

    def _watch_splashes(self) -> None:
        """Note every round part that just went into the water or came out of it."""
        for body, radius in self._round_parts:
            x, y = body.position
            pool = self.terrain.generator.pool_at(x)
            key = id(body)
            wet = pool is not None and y - radius < pool.level
            if wet == (key in self._wet):
                continue
            if wet:
                self._wet.add(key)
            else:
                self._wet.discard(key)
            speed = abs(body.velocity.y)
            if pool is not None and speed > 1.0 and len(self.splashes) < _MAX_IMPACTS:
                self.splashes.append((x, pool.level, speed, pool.mud))

    def _hold_breath(self) -> None:
        core = self.vehicle.core
        x, y = core.body.position
        level = self.terrain.generator.water_level(x)
        if level is not None and y + core.shape.radius < level:
            self.under_s += self.world.dt
        else:
            self.under_s = 0.0

    def take_splashes(self) -> list[tuple[float, float, float, bool]]:
        """Return and clear the splashes since the last call (for sound, effects)."""
        splashes, self.splashes = self.splashes, []
        return splashes

    def run_for(self, seconds: float) -> None:
        for _ in range(round(seconds / self.world.dt)):
            if self.is_over:
                break
            self.step()

    def _undo_tunnelling(self, before: list[tuple[float, float]]) -> None:
        """Put back any node or wheel that passed through the ground line in one step.

        The ground is a chain of thin segments and pymunk has no continuous collision: a part
        moving more than its radius per step can skip the surface and fall out of the world.
        A part's centre is never below the ground line in normal contact, so this only fires
        on a miss: the part goes back to where its path crossed the surface and loses the
        velocity into the ground, as if it had landed. The core landing that way ends the run.
        """
        terrain = self.terrain
        for (body, radius), start in zip(self._round_parts, before, strict=True):
            x, y = body.position
            if self._undo_roof_tunnelling(body, radius, start):
                continue
            ground = terrain.surface_y(x)
            if ground is None or y >= ground:
                continue
            hit = terrain.crossing(start, (x, y))
            point, normal = hit if hit is not None else ((x, ground), terrain.normal_at(x))
            body.position = (point[0] + normal[0] * radius, point[1] + normal[1] * radius)
            vx, vy = body.velocity
            into = vx * normal[0] + vy * normal[1]
            if into < 0.0:
                body.velocity = (vx - into * normal[0], vy - into * normal[1])
            self.tunnel_fixes += 1
            if body is self.vehicle.core.body:
                self._core_hit = True

    def _undo_roof_tunnelling(
        self, body: pymunk.Body, radius: float, start: tuple[float, float]
    ) -> bool:
        """Put back a part that went up through a cave roof or into its cliff in one step."""
        gen = self.terrain.generator
        x, y = body.position
        roof = gen.roof(x)
        if roof is None or y <= roof:
            return False
        vx, vy = body.velocity
        cave = next(c for c in gen.caves_between(x, x) if c.contains(x))
        if start[0] < cave.start:  # came in through the cliff over the mouth
            body.position = (cave.start - radius, y)
            body.velocity = (min(vx, 0.0), vy)
        elif start[0] > cave.end:  # backwards through the cliff over the exit
            body.position = (cave.end + radius, y)
            body.velocity = (max(vx, 0.0), vy)
        else:
            body.position = (x, roof - radius)
            body.velocity = (vx, min(vy, 0.0))
        self.tunnel_fixes += 1
        if body is self.vehicle.core.body:
            self._core_hit = True
            self._core_hit_roof = True
        return True

    def _weather_sky(self) -> None:
        """Storms and birds: whatever in the sky can hurt the vehicle this step."""
        t1 = self.world.time
        strikes = self.storms.step(t1 - self.world.dt, t1, self.vehicle)
        if strikes and len(self.strikes) < _MAX_IMPACTS:
            self.strikes.extend(strikes)
        self._burst_balloons()
        pecks = self.birds.step(t1, self.vehicle)
        if pecks and len(self.pecks) < _MAX_IMPACTS:
            self.pecks.extend(pecks)

    def _burst_balloons(self) -> None:
        """A balloon that touches a cave roof (or a stalactite, or the cliff) or an obstacle
        bursts."""
        vehicle = self.vehicle
        if not vehicle.balloons:
            return
        gen = self.terrain.generator
        tops = vehicle.balloon_tops()
        for balloon_id, balloon in list(vehicle.balloons.items()):
            x, y = tops[balloon_id]
            roof = gen.roof(x)
            if (roof is not None and y + balloon.radius >= roof) or self.obstacles.hits(
                (x, y), balloon.radius
            ):
                vehicle.pop_balloon(balloon_id)

    def take_pecks(self) -> list[Peck]:
        """Return and clear the balloons birds burst since the last call (for sound)."""
        pecks, self.pecks = self.pecks, []
        return pecks

    def take_strikes(self) -> list[Strike]:
        """Return and clear the lightning strikes since the last call (for sound, effects)."""
        strikes, self.strikes = self.strikes, []
        return strikes

    def _use_range(self, x: float) -> None:
        """New forward distance costs charge on top of motor work: the built-in battery lasts
        ``battery_range_m``, battery packs stretch it.

        Charged by the core's forward speed, so faster progress drains faster; capped by the
        new ground actually gained, so rolling back and forth costs nothing extra.
        """
        if x <= self._max_x or self.rules.battery_range_m <= 0.0:
            return
        gained = min(x - self._max_x, max(0.0, self.vehicle.velocity[0]) * self.world.dt)
        if gained > 0.0:
            per_m = self.rules.battery_capacity_j / self.rules.battery_range_m
            self.vehicle.spend(gained * per_m)

    def _collect_fuel(self) -> None:
        taken = self.fuel.collect(self.vehicle.part_positions())
        if not taken:
            return
        for _ in taken:
            self.vehicle.refuel(self.rules.fuel_refill_fraction)
        self.last_refuel_time = self.world.time
        self._stopped_since = None
        if len(self.refuels) < _MAX_IMPACTS:
            self.refuels.extend(taken)

    def _evaluate_end(self) -> None:
        now = self.world.time
        if self._core_hit:
            if self._core_hit_obstacle:
                self._end(EndReason.CORE_HIT_OBSTACLE)
            elif self._core_hit_roof:
                self._end(EndReason.CORE_HIT_ROOF)
            else:
                self._end(EndReason.CORE_HIT_GROUND)
            return
        if self.under_s >= self.vehicle.water.breath_s:
            self._end(EndReason.DROWNED)
            return

        if self._max_x >= self._progress_x + self.rules.stuck_min_progress_m:
            self._progress_x = self._max_x
            self._progress_t = now

        powerless_reason = None
        if not self.vehicle.has_energy:
            powerless_reason = EndReason.OUT_OF_ENERGY
        elif self._had_drive and not self.vehicle.core_has_drive():
            powerless_reason = EndReason.FELL_APART

        if powerless_reason is not None and self.speed < self.rules.stopped_speed_mps:
            if self._stopped_since is None:
                self._stopped_since = now
            elif now - self._stopped_since >= self.rules.stopped_grace_s:
                self._end(powerless_reason)
                return
        else:
            self._stopped_since = None

        if now - self._progress_t >= self.rules.stuck_window_s:
            # a powerless vehicle that stopped making progress failed for that reason
            self._end(powerless_reason or EndReason.STUCK)

    def _end(self, reason: EndReason) -> None:
        if self.result is None:
            self.vehicle.set_throttle(0.0)
            self.result = RunResult(self.distance, self.world.time, reason)

    def take_refuels(self) -> list[FuelBox]:
        """Return and clear the fuel boxes taken since the last call (for sound, effects)."""
        refuels, self.refuels = self.refuels, []
        return refuels

    def take_impacts(self) -> list[float]:
        """Return and clear the impacts recorded since the last call (for sound, effects)."""
        impacts, self.impacts = self.impacts, []
        return impacts

    def _on_vehicle_contact(
        self, arbiter: pymunk.Arbiter, _space: pymunk.Space, _data: Any
    ) -> None:
        if arbiter.is_first_contact and len(self.impacts) < _MAX_IMPACTS:
            self.impacts.append(arbiter.total_impulse.length)

    def _on_core_obstacle(self, _arbiter: pymunk.Arbiter, _space: pymunk.Space, _data: Any) -> None:
        if not self._core_hit:
            self._core_hit_obstacle = True
        self._core_hit = True

    def _on_core_contact(self, arbiter: pymunk.Arbiter, _space: pymunk.Space, _data: Any) -> None:
        if not self._core_hit:
            x, y = self.vehicle.core.body.position
            ground = self.terrain.surface_y(x)
            high = ground is not None and y > ground + _ROOF_HIT_ABOVE_M
            # high up, but only a cave makes it a roof: elsewhere it's the wall of a gap
            self._core_hit_roof = high and bool(self.terrain.generator.caves_between(x - 1, x + 1))
        self._core_hit = True
