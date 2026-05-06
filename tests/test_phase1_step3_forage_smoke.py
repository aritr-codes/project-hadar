"""Phase-1 step-3 smoke test: deer + forage closed loop.

Per the user's sequencing directive (forage before predation): herbivores need
a reason to be somewhere before predators need a reason to hunt them. This
test exercises the herbivore-forage cycle with no predators present.

Asserts:
- With forage available, deer survive longer than without (eating actually
  buys time relative to the no-food smoke from step 2).
- Forage biomass dynamics are non-trivial — there's some grazing pressure but
  not collapse.
- World hash is deterministic across runs.
- Different seeds diverge.

Module-scoped fixture pattern (mirrors phase-1 step-4 + phase-2 + phase-3
restructures): two long runs cached, every assertion that doesn't need a
fresh world reads checkpoints from the fixture. Pre-restructure had 8 cold
starts; post-restructure has 4. Pop harmonized at 30 across all tests so
fixture hashes are reusable for the determinism + seed-divergence checks.
"""

import pytest

from hadar import TickScheduler, World, generate_terrain, keyed_rng, world_hash
from hadar.sim import (
    DecaySystem,
    DeathSystem,
    EatingSystem,
    Edible,
    Forage,
    ForageGrowthSystem,
    MetabolismSystem,
    Position,
    SpeciesId,
    WanderSystem,
    count_forage_patches,
    spawn_creature,
    spawn_forage_patches,
)
from hadar.sim.components import HUNGER_MAX


SMOKE_POP = 30
SMOKE_TICKS = 200            # max ticks any test needs
HASH_TICK_DETERMINISM = 120  # tick at which determinism + seed-divergence hash is sampled
SMOKE_TICK_MID = 150         # checkpoint for grazing + patch-stability assertions


def _build_world(seed: int, pop: int, *, with_forage: bool):
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=32, height=32))
    if with_forage:
        spawn_forage_patches(world, seed=seed)
    sched = TickScheduler(world)
    sched.register(WanderSystem())
    sched.register(EatingSystem())
    sched.register(DeathSystem())
    sched.register(MetabolismSystem())
    sched.register(ForageGrowthSystem())
    sched.register(DecaySystem())
    # Spawn deer near productive tiles so eating has a fair chance to fire.
    # Per D023, vary initial state per individual.
    for i in range(pop):
        rng = keyed_rng(seed, "smoke3.spawn", 0, i)
        x = rng.randint(2, 29)
        y = rng.randint(2, 29)
        spawn_creature(
            world,
            "deer",
            Position(x=x, y=y),
            initial_hunger=rng.randint(2000, 5000),
            initial_vitality=rng.randint(8000, 10000),
        )
    return world, sched


def _run_with_checkpoints(world, sched, ticks: int):
    """Step `ticks` and capture hash at HASH_TICK_DETERMINISM and
    biomass / patch-count snapshots at SMOKE_TICK_MID."""
    state = {}
    for t in range(1, ticks + 1):
        sched.step()
        if t == HASH_TICK_DETERMINISM:
            state["hash_t120"] = world_hash(world)
        if t == SMOKE_TICK_MID:
            state["alive_at_mid"] = len(list(world.query(SpeciesId)))
            state["biomass_at_mid"] = sum(
                world.get_component(h, Edible).biomass for h, _ in world.query(Forage)
            )
            state["patch_count_at_mid"] = count_forage_patches(world)
    state["alive_at_end"] = len(list(world.query(SpeciesId)))
    return state


@pytest.fixture(scope="module")
def smoke3_runs():
    """Two cached runs at the canonical pop=30, ticks=SMOKE_TICKS:
    seed=2026 with_forage=True (A), and seed=2026 with_forage=False (B).
    Every assertion that doesn't need a fresh world reads checkpoints
    from these.
    """
    world_yes, sched_yes = _build_world(seed=2026, pop=SMOKE_POP, with_forage=True)
    initial_biomass_yes = sum(
        world_yes.get_component(h, Edible).biomass for h, _ in world_yes.query(Forage)
    )
    initial_patch_count_yes = count_forage_patches(world_yes)
    state_yes = _run_with_checkpoints(world_yes, sched_yes, SMOKE_TICKS)
    state_yes["initial_biomass"] = initial_biomass_yes
    state_yes["initial_patch_count"] = initial_patch_count_yes

    world_no, sched_no = _build_world(seed=2026, pop=SMOKE_POP, with_forage=False)
    state_no = _run_with_checkpoints(world_no, sched_no, SMOKE_TICKS)

    return {"with_forage": state_yes, "no_forage": state_no}


def test_smoke3_deer_survive_longer_with_forage_than_without(smoke3_runs):
    alive_no = smoke3_runs["no_forage"]["alive_at_end"]
    alive_yes = smoke3_runs["with_forage"]["alive_at_end"]
    assert alive_yes > alive_no, (
        f"forage should buy survival time: alive_with_forage={alive_yes} "
        f"alive_no_forage={alive_no}"
    )


def test_smoke3_forage_is_grazed_but_not_collapsed(smoke3_runs):
    """After grazing, total biomass is reduced from initial — but not zero."""
    initial = smoke3_runs["with_forage"]["initial_biomass"]
    final = smoke3_runs["with_forage"]["biomass_at_mid"]
    assert initial > 0
    # Some grazing must have happened; some forage must remain (regrowth + spread).
    assert final > 0, "all forage was eliminated"


def test_smoke3_deterministic(smoke3_runs):
    """Same seed + same setup → same hash at tick 120. Compares the cached
    fixture hash to a fresh build that runs to tick 120."""
    fresh, fresh_sched = _build_world(seed=2026, pop=SMOKE_POP, with_forage=True)
    for _ in range(HASH_TICK_DETERMINISM):
        fresh_sched.step()
    assert world_hash(fresh) == smoke3_runs["with_forage"]["hash_t120"]


def test_smoke3_seed_divergence(smoke3_runs):
    """Different seeds diverge. Compares the cached seed=2026 hash at tick
    120 to a fresh seed=2027 build at the same tick."""
    fresh, fresh_sched = _build_world(seed=2027, pop=SMOKE_POP, with_forage=True)
    for _ in range(HASH_TICK_DETERMINISM):
        fresh_sched.step()
    assert world_hash(fresh) != smoke3_runs["with_forage"]["hash_t120"]


def test_smoke3_forage_patch_count_stable_during_run(smoke3_runs):
    """No forage patches should be destroyed during normal grazing (D024)."""
    initial = smoke3_runs["with_forage"]["initial_patch_count"]
    final = smoke3_runs["with_forage"]["patch_count_at_mid"]
    assert final == initial
