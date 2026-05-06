"""Phase-1 integration: actor entity placed on terrain grid, traits queryable.

Verifies the seam: Position(x,y) component on actors + TerrainGrid as a world
resource + clock_at(world.tick) for time. This is what every phase-1 system
will rest on.
"""

from dataclasses import dataclass
from typing import Iterable

from hadar import (
    AddComponent,
    Command,
    EmitEvent,
    LinkedAction,
    Phase,
    System,
    SystemContext,
    TerrainGrid,
    TickScheduler,
    UpdateComponent,
    World,
    biome,
    clock_at,
    generate_terrain,
)
from hadar.sim import Position


@dataclass(frozen=True, slots=True)
class Memory:
    last_biome_label: str
    last_temperature: int


class TerrainObserver(System):
    """Bookkeeping system that records the biome label of each actor's tile."""
    phase = Phase.BOOKKEEPING
    reads = frozenset({Position})
    writes = frozenset({Memory})
    emits = frozenset({"observed"})

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        terrain: TerrainGrid = ctx.world.get_resource(TerrainGrid)
        if terrain is None:
            return ()
        out: list[Command] = []
        for handle, pos in ctx.world.query(Position):
            if not terrain.in_bounds(pos.x, pos.y):
                continue
            tile = terrain.tile_at(pos.x, pos.y)
            mem = Memory(
                last_biome_label=biome.biome_label(tile),
                last_temperature=tile.temperature,
            )
            existing = ctx.world.get_component(handle, Memory)
            if existing is None:
                out.append(
                    LinkedAction(
                        event=EmitEvent(
                            kind="observed",
                            actor=handle,
                            location=(pos.x, pos.y),
                            payload={"label": mem.last_biome_label},
                        ),
                        mutations=(AddComponent(handle, mem),),
                    )
                )
            elif existing != mem:
                out.append(
                    LinkedAction(
                        event=EmitEvent(
                            kind="observed",
                            actor=handle,
                            location=(pos.x, pos.y),
                            payload={"label": mem.last_biome_label},
                        ),
                        mutations=(UpdateComponent(handle, mem),),
                    )
                )
        return out


def test_terrain_resource_round_trip():
    world = World(master_seed=7)
    terrain = generate_terrain(seed=7, width=16, height=16)
    world.set_resource(terrain)
    fetched = world.get_resource(TerrainGrid)
    assert fetched is terrain
    assert fetched.tile_at(5, 5) == terrain.tile_at(5, 5)


def test_actor_observes_its_tile():
    world = World(master_seed=7)
    terrain = generate_terrain(seed=7, width=16, height=16)
    world.set_resource(terrain)

    sched = TickScheduler(world)
    sched.register(TerrainObserver())

    handle = world.entities.create()
    world.components.setdefault(Position, {})[handle] = Position(8, 8)

    sched.step()

    mem = world.get_component(handle, Memory)
    assert mem is not None
    assert mem.last_temperature == terrain.tile_at(8, 8).temperature
    assert mem.last_biome_label == biome.biome_label(terrain.tile_at(8, 8))


def test_observer_does_not_re_emit_unchanged_observation():
    """Same position + same tile = same Memory; system should not re-emit."""
    world = World(master_seed=7)
    terrain = generate_terrain(seed=7, width=16, height=16)
    world.set_resource(terrain)

    sched = TickScheduler(world)
    sched.register(TerrainObserver())

    handle = world.entities.create()
    world.components.setdefault(Position, {})[handle] = Position(8, 8)

    sched.step()  # emits one observed event
    initial_events = len(world.ledger)

    sched.step()  # actor hasn't moved; nothing should change
    assert len(world.ledger) == initial_events


def test_clock_advances_with_tick():
    world = World(master_seed=7)
    sched = TickScheduler(world)

    assert clock_at(world.tick).hour == 0
    sched.step()
    assert clock_at(world.tick).hour == 1
    for _ in range(23):
        sched.step()
    c = clock_at(world.tick)
    assert c.hour == 0
    assert c.day == 1


def test_actor_outside_grid_is_skipped_not_crashed():
    world = World(master_seed=7)
    terrain = generate_terrain(seed=7, width=8, height=8)
    world.set_resource(terrain)

    sched = TickScheduler(world)
    sched.register(TerrainObserver())

    handle = world.entities.create()
    world.components.setdefault(Position, {})[handle] = Position(99, 99)  # off-grid

    sched.step()  # must not raise

    assert world.get_component(handle, Memory) is None
    assert all(e.kind != "observed" for e in world.ledger)


def test_phase1_world_is_deterministic_end_to_end():
    """Same seed -> same final world hash, including terrain + observations."""
    from hadar import world_hash

    def run(seed: int) -> str:
        world = World(master_seed=seed)
        terrain = generate_terrain(seed=seed, width=16, height=16)
        world.set_resource(terrain)
        sched = TickScheduler(world)
        sched.register(TerrainObserver())
        for i in range(5):
            handle = world.entities.create()
            world.components.setdefault(Position, {})[handle] = Position(i * 2, i * 2)
        for _ in range(20):
            sched.step()
        return world_hash(world)

    assert run(seed=2026) == run(seed=2026)
    assert run(seed=2026) != run(seed=2027)
