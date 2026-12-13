"""Headless simulation harness for integration tests."""

from __future__ import annotations

from dataclasses import dataclass

from torque.config import PhysicsConfig, TerrainConfig
from torque.domain.design import VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.physics.factory import VehicleFactory
from torque.physics.terrain import TerrainGenerator, TerrainStream
from torque.physics.vehicle import Vehicle
from torque.physics.world import PhysicsWorld

FLAT = TerrainConfig(amplitude_scale=0.0)


@dataclass
class Sim:
    world: PhysicsWorld
    terrain: TerrainStream
    vehicle: Vehicle

    def run(self, seconds: float) -> None:
        for _ in range(round(seconds / self.world.dt)):
            self.vehicle.before_step(self.world.dt)
            self.world.step()
            self.vehicle.after_step(self.world.dt)
            self.terrain.update(self.vehicle.position[0])


def make_sim(
    design: VehicleDesign,
    *,
    terrain: TerrainConfig = FLAT,
    seed: int = 1,
    catalog: Catalog = DEFAULT_CATALOG,
    battery_j: float = 300_000.0,
    rolling_resistance: float = 0.04,
    drop_height: float = 0.0,
) -> Sim:
    world = PhysicsWorld(PhysicsConfig())
    stream = TerrainStream(TerrainGenerator(seed, terrain), world.space)
    stream.update(0.0)
    vehicle = VehicleFactory(catalog).build(
        design,
        world.space,
        battery_j,
        spawn=(0.0, 0.15 + drop_height),
        rolling_resistance=rolling_resistance,
    )
    return Sim(world, stream, vehicle)
