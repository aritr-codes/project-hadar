"""D069 unit tests: resident mortality unrelated to feeding (predation reaches
settlements) — unified `died` pipeline + `was_resident_of` payload snapshot.

Pinned in this file:
- `was_resident_of` helper in `settlement_query.py` returns site handle for
  a resident, None for a wild creature.
- `DeathSystem` snapshots `was_resident_of` into the `died` event payload
  BEFORE the destroy mutation commits. Required because `DestroyEntity`
  removes all components, so post-death consumers cannot read `ResidentOf`
  from the (now-destroyed) subject.
- Predation deaths use the EXISTING `outcome_kind="predation"` (no new
  vocab — D020 unification preserved).

The phase-3 smoke proof (`test_phase3_d069_predation_reaches_residents`)
lives in `tests/test_phase3_subsistence_smoke.py` because it uses the
shared phase-3 fixture (4 wolves + predator pipeline registered for D069).
"""

from dataclasses import replace

from hadar import TickScheduler, World, generate_terrain
from hadar.sim import (
    AttackSystem,
    DeathSystem,
    Hunger,
    Position,
    PredatorSystem,
    PursuitMovementSystem,
    ResidentOf,
    Vitality,
    spawn_creature,
    spawn_settlement,
    was_resident_of,
)


# ----- was_resident_of helper -----------------------------------------------


def test_d069_was_resident_of_returns_site_for_resident():
    """A creature with ResidentOf(site) returns the site handle."""
    world = World(master_seed=1)
    world.set_resource(generate_terrain(seed=1, width=20, height=20))
    handle = spawn_creature(
        world, "human", Position(10, 10),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    site, _sp = spawn_settlement(
        world, name="t1", position=Position(10, 10),
        residents=[handle], initial_stockpile_biomass=0,
    )
    assert was_resident_of(world, handle) == site


def test_d069_was_resident_of_returns_none_for_wild_creature():
    """A creature without ResidentOf returns None."""
    world = World(master_seed=2)
    world.set_resource(generate_terrain(seed=2, width=20, height=20))
    handle = spawn_creature(
        world, "deer", Position(5, 5),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    assert was_resident_of(world, handle) is None


def test_d069_was_resident_of_returns_none_for_emigrant():
    """A D065 emigrant (ResidentOf removed, Emigrating added) returns None."""
    world = World(master_seed=3)
    world.set_resource(generate_terrain(seed=3, width=20, height=20))
    handle = spawn_creature(
        world, "human", Position(10, 10),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    site, _sp = spawn_settlement(
        world, name="t3", position=Position(10, 10),
        residents=[handle], initial_stockpile_biomass=0,
    )
    # Simulate D065 atomic departure: remove ResidentOf manually.
    del world.components[ResidentOf][handle]
    assert was_resident_of(world, handle) is None


# ----- DeathSystem payload snapshot -----------------------------------------


def test_d069_resident_starvation_carries_was_resident_of():
    """A resident dying of hunger emits `died` with payload['was_resident_of']
    = site handle. Snapshot happens BEFORE destroy commits."""
    world = World(master_seed=4)
    world.set_resource(generate_terrain(seed=4, width=20, height=20))
    handle = spawn_creature(
        world, "human", Position(10, 10),
        initial_hunger=50000,  # already over HUNGER_MAX
        initial_vitality=0,    # dead this tick
        initial_age=3000,
        as_predator=False,
    )
    site, _sp = spawn_settlement(
        world, name="t4", position=Position(10, 10),
        residents=[handle], initial_stockpile_biomass=0,
    )
    sched = TickScheduler(world)
    sched.register(DeathSystem())

    sched.step()

    died_events = [e for e in world.ledger if e.kind == "died"]
    assert len(died_events) == 1
    payload = dict(died_events[0].payload)
    assert payload.get("was_resident_of") == site, (
        f"resident died event should carry was_resident_of={site}, "
        f"got {payload.get('was_resident_of')}"
    )
    assert payload.get("cause") == "starved"


def test_d069_wild_creature_death_has_no_residency():
    """A wild deer dying emits `died` with `was_resident_of` = None."""
    world = World(master_seed=5)
    world.set_resource(generate_terrain(seed=5, width=20, height=20))
    handle = spawn_creature(
        world, "deer", Position(5, 5),
        initial_hunger=0, initial_vitality=0, initial_age=3000,
        as_predator=False,
    )
    sched = TickScheduler(world)
    sched.register(DeathSystem())

    sched.step()

    died_events = [e for e in world.ledger if e.kind == "died"]
    assert len(died_events) == 1
    payload = dict(died_events[0].payload)
    assert payload.get("was_resident_of") is None, (
        f"wild creature died event should have was_resident_of=None, "
        f"got {payload.get('was_resident_of')}"
    )
