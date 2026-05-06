"""Determinism: same master_seed + same systems + same N ticks -> same world hash.

This is the load-bearing test of D004 (keyed RNG) and D010 (canonical
serialization). If this ever flakes, stop adding features and fix it first.
"""

from dataclasses import dataclass, replace
from typing import Iterable

from hadar import (
    EmitEvent,
    LinkedAction,
    Phase,
    System,
    SystemContext,
    TickScheduler,
    UpdateComponent,
    World,
    world_hash,
)
from hadar.command import Command, CreateEntity


@dataclass(frozen=True, slots=True)
class Position:
    x: int
    y: int


@dataclass(frozen=True, slots=True)
class Energy:
    value: int


class Spawner(System):
    """Bookkeeping system: every 7th tick, spawn a new wanderer.

    Tests that entity creation participates in the deterministic stream.
    """
    phase = Phase.BOOKKEEPING
    reads = frozenset({Position, Energy})
    writes = frozenset({Position, Energy})
    emits = frozenset({"spawn"})

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        if ctx.tick % 7 != 0:
            return ()
        rng = ctx.rng("spawner", "tick")
        x = rng.randint(-10, 10)
        y = rng.randint(-10, 10)
        return [
            LinkedAction(
                event=EmitEvent(kind="spawn", payload={"x": x, "y": y}),
                mutations=(CreateEntity(components=(Position(x, y), Energy(100))),),
            )
        ]


class Wanderer(System):
    """Action phase: each entity with Position+Energy moves, loses energy."""
    phase = Phase.ACTION
    reads = frozenset({Position, Energy})
    writes = frozenset({Position, Energy})
    emits = frozenset({"moved"})

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []
        for handle, pos, energy in ctx.world.query(Position, Energy):
            if energy.value <= 0:
                continue
            rng = ctx.rng("wander", "step", handle)
            dx = rng.choice((-1, 0, 1))
            dy = rng.choice((-1, 0, 1))
            new_pos = replace(pos, x=pos.x + dx, y=pos.y + dy)
            new_energy = replace(energy, value=energy.value - 1)
            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="moved",
                        actor=handle,
                        payload={"dx": dx, "dy": dy},
                    ),
                    mutations=(
                        UpdateComponent(handle, new_pos),
                        UpdateComponent(handle, new_energy),
                    ),
                )
            )
        return out


def build_world(seed: int) -> World:
    world = World(master_seed=seed)
    sched = TickScheduler(world)
    sched.register(Spawner())
    sched.register(Wanderer())
    return world


def run(seed: int, ticks: int) -> tuple[World, TickScheduler]:
    world = World(master_seed=seed)
    sched = TickScheduler(world)
    sched.register(Spawner())
    sched.register(Wanderer())
    for _ in range(ticks):
        sched.step()
    return world, sched


def test_same_seed_same_hash():
    a, _ = run(seed=12345, ticks=50)
    b, _ = run(seed=12345, ticks=50)
    assert world_hash(a) == world_hash(b)


def test_different_seed_different_hash():
    a, _ = run(seed=12345, ticks=50)
    b, _ = run(seed=99999, ticks=50)
    assert world_hash(a) != world_hash(b)


def test_same_seed_same_mutation_sequence():
    a, _ = run(seed=12345, ticks=20)
    b, _ = run(seed=12345, ticks=20)
    a_log = [(m.tick, m.phase, m.entity, m.component_type, m.op, m.new_repr) for m in a.mutations]
    b_log = [(m.tick, m.phase, m.entity, m.component_type, m.op, m.new_repr) for m in b.mutations]
    assert a_log == b_log


def test_same_seed_same_ledger():
    a, _ = run(seed=12345, ticks=20)
    b, _ = run(seed=12345, ticks=20)
    a_events = [(e.tick, e.phase, e.kind, e.payload) for e in a.ledger]
    b_events = [(e.tick, e.phase, e.kind, e.payload) for e in b.ledger]
    assert a_events == b_events


def test_hash_changes_each_tick():
    """Hash must shift as the world evolves; trivial sanity check."""
    world = build_world(seed=42)
    sched = TickScheduler(world)
    sched.register(Spawner())
    sched.register(Wanderer())
    seen = set()
    for _ in range(10):
        sched.step()
        seen.add(world_hash(world))
    assert len(seen) >= 5  # most ticks should produce a new hash
