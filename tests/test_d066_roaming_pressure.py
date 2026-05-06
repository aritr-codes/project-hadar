"""D066 unit tests: roaming pressure via residence-aware ecology.

D066 closes the cross-system feedback seam by removing inhibitions, not by
adding mechanisms. Two systems gain a `ResidentOf` skip-condition:

- `WanderSystem`: skip residents (settlement subsistence rations to them
  in place; emigrants and non-residents wander normally).
- `EatingSystem`: skip residents (subsistence rations them; without the
  skip, residents on a forage patch would be double-fed).

These tests pin both skips in isolation so a regression flips one
specifically rather than only manifesting via smoke trajectory drift.

Also lightly exercises `AbsorbedFrom` (reserved for D066's deferred
multi-settlement absorption mechanic) — verifies the dataclass shape so
provenance writers can rely on it once absorption ships.
"""

from dataclasses import replace

from hadar import TickScheduler, World, generate_terrain, keyed_rng
from hadar.entity import EntityHandle
from hadar.sim import (
    AbsorbedFrom,
    EatingSystem,
    Edible,
    Forage,
    Hunger,
    MetabolismSystem,
    Position,
    ResidentOf,
    Vitality,
    WanderSystem,
    spawn_creature,
)


# ----- WanderSystem ResidentOf skip ------------------------------------------


def _make_wander_world(seed: int = 9999):
    """Bare world with a flat-traversable grid + one mobile human at (5,5).

    No forage, no settlement — minimal setup so WanderSystem is the only
    movement signal. Human is hungry but with no food on tile or in radius
    so the food-on-tile skip cannot fire.
    """
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=10, height=10))
    sched = TickScheduler(world)
    sched.register(WanderSystem())
    return world, sched


def test_d066_wander_skips_residents():
    """A creature with ResidentOf does not move under WanderSystem."""
    world, sched = _make_wander_world()
    site = world.entities.create()  # synthetic site — only the relation matters
    handle = spawn_creature(
        world, "human", Position(5, 5),
        initial_hunger=100, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    world.components.setdefault(ResidentOf, {})[handle] = ResidentOf(settlement=site)
    start_pos = world.get_component(handle, Position)
    for _ in range(50):
        sched.step()
    end_pos = world.get_component(handle, Position)
    assert (start_pos.x, start_pos.y) == (end_pos.x, end_pos.y), (
        f"resident moved from {(start_pos.x, start_pos.y)} to "
        f"{(end_pos.x, end_pos.y)} — D066 ResidentOf skip in WanderSystem broken"
    )


def test_d066_wander_runs_for_non_residents():
    """A creature WITHOUT ResidentOf moves at least once in 50 ticks.

    Cross-check: the skip only triggers on ResidentOf, not on all humans."""
    world, sched = _make_wander_world(seed=7777)
    handle = spawn_creature(
        world, "human", Position(5, 5),
        initial_hunger=100, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    start_pos = world.get_component(handle, Position)
    moved = False
    for _ in range(50):
        sched.step()
        cur = world.get_component(handle, Position)
        if (cur.x, cur.y) != (start_pos.x, start_pos.y):
            moved = True
            break
    assert moved, (
        "non-resident human did not move in 50 wander ticks — wander broken "
        "or fatigue/RNG combination produced an all-stay trajectory (very unlikely)"
    )


# ----- EatingSystem ResidentOf skip ------------------------------------------


def _make_eating_world(seed: int = 4242):
    """World with one human at (5,5) and a forage patch on the same tile.

    EatingSystem is the only ACTION-phase system. A hungry human standing on
    edible forage normally eats it; we use this setup to verify the
    ResidentOf skip prevents that.
    """
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=10, height=10))
    sched = TickScheduler(world)
    sched.register(EatingSystem())
    sched.register(MetabolismSystem())
    # Spawn a forage patch directly at (5,5).
    patch = world.entities.create()
    world.components.setdefault(Position, {})[patch] = Position(5, 5)
    world.components.setdefault(Forage, {})[patch] = Forage(
        max_biomass=2000, regrow_rate=0, season_modifier_winter=100,
    )
    world.components.setdefault(Edible, {})[patch] = Edible(
        biomass=2000, nutrition_per_biomass=10, edible_by=("herbivore", "omnivore"),
    )
    return world, sched, patch


def test_d066_eating_skips_residents():
    """A hungry resident on a forage patch does NOT eat from it."""
    world, sched, patch = _make_eating_world()
    site = world.entities.create()
    handle = spawn_creature(
        world, "human", Position(5, 5),
        initial_hunger=4000, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    world.components.setdefault(ResidentOf, {})[handle] = ResidentOf(settlement=site)
    start_biomass = world.get_component(patch, Edible).biomass
    start_hunger = world.get_component(handle, Hunger).value
    for _ in range(20):
        sched.step()
    end_biomass = world.get_component(patch, Edible).biomass
    end_hunger = world.get_component(handle, Hunger).value
    assert end_biomass == start_biomass, (
        f"resident ate from forage on tile (biomass {start_biomass} -> "
        f"{end_biomass}) — D066 ResidentOf skip in EatingSystem broken"
    )
    # Hunger should keep climbing (metabolism) since they're not being fed.
    assert end_hunger > start_hunger, (
        f"resident hunger did not climb under metabolism ({start_hunger} -> "
        f"{end_hunger}) — metabolism may not be wired"
    )


def test_d066_eating_runs_for_non_residents():
    """A hungry non-resident on a forage patch eats it down."""
    world, sched, patch = _make_eating_world(seed=8181)
    handle = spawn_creature(
        world, "human", Position(5, 5),
        initial_hunger=4000, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    start_biomass = world.get_component(patch, Edible).biomass
    for _ in range(20):
        sched.step()
    end_biomass = world.get_component(patch, Edible).biomass
    assert end_biomass < start_biomass, (
        f"non-resident did not eat from forage on tile (biomass "
        f"{start_biomass} -> {end_biomass}) — eating broken"
    )


# ----- AbsorbedFrom component shape ------------------------------------------


def test_d066_absorbed_from_shape():
    """AbsorbedFrom is a frozen dataclass with origin_site + absorbed_tick.

    Reserved for D066's deferred multi-settlement absorption mechanic.
    Component shape needs to be stable so future absorption code can write
    it without reopening the lock."""
    fake = AbsorbedFrom(origin_site=EntityHandle(id=42, generation=1), absorbed_tick=99)
    assert fake.origin_site.id == 42
    assert fake.origin_site.generation == 1
    assert fake.absorbed_tick == 99
    # Frozen — mutation should fail.
    try:
        replace(fake, absorbed_tick=100)
    except Exception:
        raise AssertionError("AbsorbedFrom replace() should succeed (frozen dataclass)")
    # Direct mutation rejected.
    raised = False
    try:
        fake.absorbed_tick = 100
    except Exception:
        raised = True
    assert raised, "AbsorbedFrom should be frozen (no direct attribute mutation)"
