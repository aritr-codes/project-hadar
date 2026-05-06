"""Pack hunt damage aggregation (D031).

This is the regression test for the architectural bug Codex caught: multiple
same-phase writes to the same Vitality component would last-write-wins,
silently dropping pack damage. AttackSystem must aggregate damage per prey
into a single mutation.
"""

from hadar import TickScheduler, World
from hadar.sim import (
    AttackSystem,
    DEATH_KIND,
    DeathSystem,
    Position,
    PredatorSystem,
    PursuitMovementSystem,
    Vitality,
    spawn_creature,
)
from hadar.terrain import Tile, TerrainGrid


def _flat_grid(w: int, h: int) -> TerrainGrid:
    tiles = [Tile(
        humidity=5000, temperature=0, fertility=5000,
        terrain_hazard=0, elevation=0, traversable=True,
    ) for _ in range(w * h)]
    return TerrainGrid(w, h, tiles)


def _build_world():
    world = World(master_seed=1)
    world.set_resource(_flat_grid(10, 10))
    sched = TickScheduler(world)
    sched.register(PredatorSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(DeathSystem())
    return world, sched


def test_three_wolves_one_deer_damage_stacks():
    """3 wolves on same tile as 1 deer: total damage 13500 → deer dies same tick.

    With damage stacking working, 3×4500 brings the deer from 10000 → -3500 (clamped 0),
    DeathSystem in RESOLUTION same tick destroys the deer entity. Without stacking,
    last-write-wins would leave deer at 5500, alive.
    """
    world, sched = _build_world()
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))

    sched.step()

    assert not world.entities.is_alive(deer), (
        "pack damage failed to stack: deer survived 3×4500 damage in one tick"
    )
    wounded = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded) == 1
    assert dict(wounded[0].payload)["total_damage"] == 13500


def test_two_wolves_one_deer_partial_damage():
    """2 wolves: 9000 damage, deer survives at 1000 vitality (one tick)."""
    world, sched = _build_world()
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))

    sched.step()

    final = world.get_component(deer, Vitality).value
    assert final == 1000, f"expected 10000 - 2×4500 = 1000, got {final}"


def test_pack_kill_emits_one_wounded_event_with_contributors():
    """Per D031: one aggregated event per prey, not one per attacker."""
    world, sched = _build_world()
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "deer", Position(5, 5))

    sched.step()

    wounded = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded) == 1, (
        f"expected exactly one aggregated wounded event, got {len(wounded)}"
    )
    payload = dict(wounded[0].payload)
    assert payload["contributor_count"] == 3
    assert payload["total_damage"] == 13500
    assert payload["killing_blow_id"] is not None


def test_killing_blow_attribution_is_deterministic():
    """Sorted contributors → deterministic killing-blow assignment for ledger."""
    a, sa = _build_world()
    b, sb = _build_world()
    for w in (a, b):
        spawn_creature(w, "wolf", Position(5, 5))
        spawn_creature(w, "wolf", Position(5, 5))
        spawn_creature(w, "wolf", Position(5, 5))
        spawn_creature(w, "deer", Position(5, 5))
    sa.step()
    sb.step()
    a_payload = dict(a.ledger.by_kind("wounded")[0].payload)
    b_payload = dict(b.ledger.by_kind("wounded")[0].payload)
    assert a_payload["killing_blow_id"] == b_payload["killing_blow_id"]


def test_only_one_vitality_mutation_per_prey_per_tick():
    """Mutation log must reflect one Vitality write per prey, not three."""
    world, sched = _build_world()
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))

    sched.step()

    deer_vitality_writes = [
        m for m in world.mutations
        if m.entity == deer and m.component_type == "Vitality" and m.op == "update"
    ]
    assert len(deer_vitality_writes) == 1, (
        f"expected one aggregated Vitality write, got {len(deer_vitality_writes)}: "
        f"{[m.new_repr for m in deer_vitality_writes]}"
    )


def test_pack_damage_kill_chain_completes():
    """Pack hunt should produce a single death event with cause inference."""
    world, sched = _build_world()
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "deer", Position(5, 5))

    sched.step()  # all 3 attacks aggregate, deer at 0
    sched.step()  # DeathSystem creates corpse

    deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
    assert len(deaths) == 1
