"""Causal chain integrity (D034).

A predation kill must produce a `died` event whose `direct_causes` includes
the same-tick `wounded` event ids targeting the prey, and whose `actor` is the
killer (predator), not the dying creature itself. This is the contract the
phase-2 witness layer will index into; without it, walking from "this corpse"
to "who killed it" requires reconstruction.
"""

from hadar import TickScheduler, World
from hadar.sim import (
    DEATH_KIND,
    AttackSystem,
    Corpse,
    DeathSystem,
    EatingSystem,
    MetabolismSystem,
    Position,
    PredatorSystem,
    PursuitMovementSystem,
    Vitality,
    WanderSystem,
    spawn_creature,
)
from hadar.terrain import Tile, TerrainGrid


def _flat_grid(w: int, h: int) -> TerrainGrid:
    return TerrainGrid(w, h, [Tile(
        humidity=5000, temperature=0, fertility=5000,
        terrain_hazard=0, elevation=0, traversable=True,
    ) for _ in range(w * h)])


def _build():
    world = World(master_seed=1)
    world.set_resource(_flat_grid(20, 20))
    sched = TickScheduler(world)
    sched.register(PredatorSystem())
    sched.register(EatingSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    return world, sched


def test_predation_death_links_wounded_via_direct_causes():
    """The died event's direct_causes contains the lethal wounded event id."""
    world, sched = _build()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "deer", Position(5, 5))

    # Drive to kill (3 same-tile bites at 4500 each → tick 3 final blow).
    for _ in range(5):
        sched.step()

    died_events = [e for e in world.ledger if e.kind == DEATH_KIND]
    wounded_events = [e for e in world.ledger if e.kind == "wounded"]
    assert len(died_events) == 1
    assert len(wounded_events) >= 1

    died = died_events[0]
    assert len(died.direct_causes) >= 1, "predation died event must link wounded"
    # The wounded event id linked must exist in the ledger.
    for cause_id in died.direct_causes:
        cause_ev = world.ledger.get(cause_id)
        assert cause_ev.kind == "wounded"
        # And the wounded event's subject should be the dying creature.
        died_subject = died.subjects[0]
        assert died_subject in cause_ev.subjects


def test_predation_death_actor_is_the_killer():
    """The died event's actor field is the wolf, not the deer."""
    world, sched = _build()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))

    for _ in range(5):
        sched.step()

    died_events = [e for e in world.ledger if e.kind == DEATH_KIND]
    assert len(died_events) == 1
    died = died_events[0]
    assert died.actor == wolf, (
        f"predation death actor should be the killer (wolf={wolf}), "
        f"got {died.actor}"
    )
    assert died.subjects == (deer,)


def test_predation_death_cause_is_predation():
    """Cause defaults to 'predation' when wounded events target this prey."""
    world, sched = _build()
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "deer", Position(5, 5))

    for _ in range(5):
        sched.step()

    died = [e for e in world.ledger if e.kind == DEATH_KIND][0]
    assert died.outcome_kind == "predation"
    assert dict(died.payload)["cause"] == "predation"


def test_starvation_death_has_empty_direct_causes():
    """A starvation death (no wounded events) has actor=self and direct_causes=()."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())  # no AttackSystem — no wounded events
    deer = spawn_creature(
        world, "deer", Position(0, 0),
        initial_vitality=0,
        initial_hunger=10000,  # at HUNGER_MAX
    )

    sched.step()

    died = [e for e in world.ledger if e.kind == DEATH_KIND][0]
    assert died.outcome_kind == "starved"
    assert died.direct_causes == ()
    assert died.actor == deer


def test_corpse_is_walkable_from_death_to_killer():
    """Future witness layer pattern: corpse -> died event -> wounded -> killer.

    This test simulates that walk explicitly. If it ever breaks, the witness
    layer will need to fall back to ledger reconstruction (which D034 was
    designed to avoid).
    """
    world, sched = _build()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))

    for _ in range(5):
        sched.step()

    # Step 1: find the corpse; it's the entity with Corpse.former_entity == deer.
    corpse_handle = None
    for h, corpse in world.query(Corpse):
        if corpse.former_entity == deer:
            corpse_handle = h
            break
    assert corpse_handle is not None

    # Step 2: find the death event that mentions the deer as subject.
    died_event = None
    for ev in world.ledger.by_kind(DEATH_KIND):
        if deer in ev.subjects:
            died_event = ev
            break
    assert died_event is not None

    # Step 3: walk direct_causes to find the wounded event, then the killer.
    assert died_event.direct_causes
    wounded_id = died_event.direct_causes[-1]
    wounded_ev = world.ledger.get(wounded_id)
    assert wounded_ev.kind == "wounded"
    assert wounded_ev.actor == wolf

    # Cross-check: died.actor (per D034) should match the wounded actor.
    assert died_event.actor == wolf == wounded_ev.actor
