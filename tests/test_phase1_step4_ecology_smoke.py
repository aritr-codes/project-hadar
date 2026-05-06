"""Phase-1 step-4 closed ecology smoke test.

Restructure note: each seed is run ONCE via a module-scoped pytest fixture and
all assertions inspect the cached state. Pre-restructure ran 15 cold-start
builds across the file (3+3+1+1+2+2+3 = ~6500 ticks total); the restructure
runs 3 long builds (800 ticks each) plus 1 short fresh build (150 ticks for
the determinism contract) — 4 total. Mirrors the phase-2 / phase-3 smoke
pattern. Saves ~50s off the suite at audit-time baseline.

Per user constraints:
- 80 deer + 12 wolves + forage on 40x40 terrain.
- 3 RNG seeds.
- Target: wolves eating themselves to local extinction (NOT balanced equilibrium).
- Failure modes MUST DIFFER between seeds. Identical collapse across all 3 is
  the synchronized-die-off problem (D023) in a new coat.

Collapse signature (per Codex consult):
  (last_wolf_alive_tick_bucket, deer_remaining_bucket, first_wolf_starvation_bucket,
   last_wolf_death_quadrant, predation_death_count_bucket)

Tick windows preserved across restructure:
  - test 2 (`wolves_starve_eventually`)            → reads final 800-tick state
  - test 3 (`three_seeds_produce_diverging...`)    → filters to tick <= 600
  - test 7 (`wolves_can_overhunt`)                 → filters to tick <= 600
  - test 5 (`deterministic_per_seed`)              → 150-tick hash
  - test 6 (`seeds_diverge_in_hash`)               → 150-tick hash
The fixture runs to tick 800 (test 2's cap) and snapshots state at tick 600
(via an extra log entry) and tick 150 (via a captured world_hash).
"""

import pytest

from hadar import TickScheduler, World, generate_terrain, keyed_rng, world_hash
from hadar.sim import (
    DEATH_KIND,
    AttackSystem,
    DecaySystem,
    DeathSystem,
    EatingSystem,
    ForageGrowthSystem,
    MetabolismSystem,
    Position,
    PredatorSystem,
    PursuitMovementSystem,
    SpeciesId,
    WanderSystem,
    spawn_creature,
    spawn_forage_patches,
)


# SLOW-TIER MARKER (CLAUDE.md "Slow-Tier Smoke Tests" rule).
#
# This module gates the **phase-1 step-4 closed-ecology contract**: wolves
# overhunt-then-starve and the three seeds produce DIFFERING collapse
# signatures (Codex contract — synchronized die-off across all 3 seeds is
# D023 in a new coat). The fixture runs three 800-tick predation+ecology
# sims plus a 150-tick determinism hash per session (observed 95s setup
# on 2026-05-03). Default suite excludes it to keep per-push runtime stable.
#
# Run `pytest -m slow` before claiming phase-1 closed-ecology behavior holds,
# before merging any predation/ecology rebalance, and any time the
# determinism hash changes. Do NOT strip this marker without re-running the
# suite ceiling check and re-reading the rule in CLAUDE.md.
pytestmark = pytest.mark.slow


def _build(seed: int, deer_n: int = 80, wolf_n: int = 12, w: int = 40, h: int = 40):
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=w, height=h))
    spawn_forage_patches(world, seed=seed)
    sched = TickScheduler(world)
    # D032 — INTENT first, then ACTION (eating → attack → pursuit → wander),
    # then RESOLUTION (death), then BOOKKEEPING (metabolism, growth, decay).
    sched.register(PredatorSystem())
    sched.register(EatingSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    sched.register(MetabolismSystem())
    sched.register(ForageGrowthSystem())
    sched.register(DecaySystem())

    # Per D023: per-individual variation via keyed RNG.
    for i in range(deer_n):
        rng = keyed_rng(seed, "smoke4.deer", 0, i)
        x = rng.randint(2, w - 3)
        y = rng.randint(2, h - 3)
        spawn_creature(
            world, "deer", Position(x, y),
            initial_hunger=rng.randint(1500, 4000),
            initial_vitality=rng.randint(8000, 10000),
        )
    for i in range(wolf_n):
        rng = keyed_rng(seed, "smoke4.wolf", 0, i)
        x = rng.randint(2, w - 3)
        y = rng.randint(2, h - 3)
        spawn_creature(
            world, "wolf", Position(x, y),
            initial_hunger=rng.randint(2000, 5000),
            initial_vitality=rng.randint(8000, 10000),
        )
    return world, sched


def _count_by_species(world: World) -> dict[str, int]:
    counts: dict[str, int] = {}
    for _h, sid in world.query(SpeciesId):
        counts[sid.name] = counts.get(sid.name, 0) + 1
    return counts


SMOKE_SEEDS = (2026, 2027, 2028)
SMOKE_TICKS = 800           # test 2's window (longest)
SMOKE_SIG_TICK = 600        # tests 3 + 7 observation point
SMOKE_HASH_STEP = 150       # tests 5 + 6 determinism checkpoint
INITIAL_DEER = 80
INITIAL_WOLVES = 12


def _run_with_checkpoints(world: World, sched: TickScheduler, ticks: int):
    """Run `ticks` steps. Log every 25 + final + `world.tick == SMOKE_SIG_TICK`.
    Capture world_hash after the SMOKE_HASH_STEP-th step (regardless of starting
    tick) so the determinism tests can compare against a stored hash.
    """
    log: list[tuple[int, dict[str, int]]] = []
    hash_at_step: int | None = None
    for step_idx in range(ticks):
        sched.step()
        if step_idx + 1 == SMOKE_HASH_STEP:
            hash_at_step = world_hash(world)
        if (
            step_idx % 25 == 0
            or step_idx == ticks - 1
            or world.tick == SMOKE_SIG_TICK
        ):
            log.append((world.tick, _count_by_species(world)))
    assert hash_at_step is not None, (
        f"hash checkpoint never fired (ticks={ticks}, hash_step={SMOKE_HASH_STEP})"
    )
    return log, hash_at_step


def _collapse_signature(
    world: World,
    log: list[tuple[int, dict[str, int]]],
    *,
    tick_window: int,
) -> tuple:
    """Bucketed signature of collapse mode at `tick_window`. Filters ledger and
    log to entries with tick <= tick_window so a fixture that runs longer than
    the original test's window still produces the original signature."""
    first_wolf_starve = -1
    last_wolf_died_event = None
    predation_deaths = 0

    for e in world.ledger:
        if e.tick > tick_window:
            continue
        if e.kind != DEATH_KIND:
            continue
        payload = dict(e.payload)
        species = payload.get("species")
        cause = payload.get("cause")
        if species == "wolf" and cause == "starved" and first_wolf_starve == -1:
            first_wolf_starve = e.tick
        if species == "wolf":
            last_wolf_died_event = e
        if species == "deer" and cause == "wound":
            predation_deaths += 1

    log_filtered = [(t, c) for t, c in log if t <= tick_window]
    last_wolf_alive_tick = -1
    for tick, counts in log_filtered:
        if counts.get("wolf", 0) > 0:
            last_wolf_alive_tick = tick

    final_counts = log_filtered[-1][1] if log_filtered else {}
    deer_remaining = final_counts.get("deer", 0)

    quadrant = "none"
    if last_wolf_died_event and last_wolf_died_event.location:
        x, y = last_wolf_died_event.location
        quadrant = f"{'N' if y < 16 else 'S'}{'W' if x < 16 else 'E'}"

    return (
        last_wolf_alive_tick // 100,
        deer_remaining // 5,
        first_wolf_starve // 100,
        quadrant,
        predation_deaths // 5,
    )


@pytest.fixture(scope="module")
def ecology_runs():
    """Each seed runs ONCE for SMOKE_TICKS; all assertions read the cache.

    Captures `hash_t150` mid-run so the determinism tests can read a stored
    hash instead of rebuilding. Adds an extra log entry at world.tick ==
    SMOKE_SIG_TICK so tests 3 + 7 see exactly the same observation point as
    the pre-restructure 600-tick runs."""
    runs: dict[int, dict] = {}
    for seed in SMOKE_SEEDS:
        world, sched = _build(seed=seed)
        log, hash_t150 = _run_with_checkpoints(world, sched, ticks=SMOKE_TICKS)
        runs[seed] = {
            "world": world,
            "log": log,
            "hash_t150": hash_t150,
        }
    return runs


def test_smoke4_predation_kills_deer(ecology_runs):
    """Sanity: seed 2026 produces predation. Reads cached final state."""
    world = ecology_runs[2026]["world"]
    predation_deaths = sum(
        1 for e in world.ledger
        if e.kind == DEATH_KIND and dict(e.payload).get("cause") == "predation"
    )
    assert predation_deaths > 0, (
        "predation produced zero deer kills — predator AI not firing or not reaching prey"
    )


def test_smoke4_wolves_starve_eventually(ecology_runs):
    """Without prey reproduction, wolves overhunting → starvation. Phase-1 expected.

    Reads seed-2026 final 800-tick state (matches original test window)."""
    world = ecology_runs[2026]["world"]
    final = _count_by_species(world)
    wolves_remaining = final.get("wolf", 0)
    assert wolves_remaining < INITIAL_WOLVES - 2, (
        f"only {INITIAL_WOLVES - wolves_remaining} of {INITIAL_WOLVES} wolves "
        f"died after 800 ticks — predation pressure too soft or starvation not biting"
    )


def test_smoke4_three_seeds_produce_diverging_collapse_modes(ecology_runs):
    """User constraint: failure modes MUST DIFFER across seeds.

    Identical collapses across all 3 seeds = synchronized die-off in new clothing.

    Tick window: signature computed against state filtered to
    `world.tick <= SMOKE_SIG_TICK (600)`, preserving the pre-restructure
    observation point. The fixture itself runs to tick 800 for test 2's window.
    """
    sigs = []
    for seed in SMOKE_SEEDS:
        r = ecology_runs[seed]
        sigs.append(
            _collapse_signature(r["world"], r["log"], tick_window=SMOKE_SIG_TICK)
        )
    distinct = set(sigs)
    assert len(distinct) >= 2, (
        f"all 3 seeds produced identical collapse signatures: {sigs}\n"
        f"this is the synchronized die-off problem in new clothing (D023)"
    )


def test_smoke4_three_seeds_each_show_predation(ecology_runs):
    """Sanity: every seed must produce *some* predation, otherwise the collapse
    isn't ecological — it's just everyone starving in parallel."""
    for seed in SMOKE_SEEDS:
        world = ecology_runs[seed]["world"]
        predation = sum(
            1 for e in world.ledger
            if e.kind == DEATH_KIND and dict(e.payload).get("cause") == "predation"
        )
        assert predation > 0, f"seed={seed} produced no predation events"


def test_smoke4_deterministic_per_seed(ecology_runs):
    """Determinism contract: a SECOND fresh build at the same seed produces the
    same world hash at step 150 as the fixture's first build did. The fixture
    is the first leg; this test is the second leg."""
    a, sa = _build(seed=2026)
    for _ in range(SMOKE_HASH_STEP):
        sa.step()
    assert world_hash(a) == ecology_runs[2026]["hash_t150"]


def test_smoke4_seeds_diverge_in_hash(ecology_runs):
    """Two different seeds produce different world hashes at step 150.
    Reads stored hashes from the fixture (no fresh builds needed)."""
    assert ecology_runs[2026]["hash_t150"] != ecology_runs[2027]["hash_t150"]


def test_smoke4_wolves_can_overhunt(ecology_runs):
    """Per user constraint: collapse should be earnable.

    With dense deer + tuned predation, at least one of the three seeds should
    show wolves overhunting: ≥20 predation deaths AND deer crashed below 50%
    of initial population by tick SMOKE_SIG_TICK. If none of the seeds reaches
    this, the system is stuck at "wolves can't catch enough" — the failure
    mode the user explicitly rejected.

    Tick window: filtered to `world.tick <= SMOKE_SIG_TICK` to preserve the
    original 600-tick observation semantics.
    """
    overhunt_seeds = []
    for seed in SMOKE_SEEDS:
        r = ecology_runs[seed]
        world = r["world"]
        log = r["log"]
        predation = sum(
            1 for e in world.ledger
            if e.kind == DEATH_KIND
            and e.tick <= SMOKE_SIG_TICK
            and dict(e.payload).get("cause") == "predation"
        )
        log_filtered = [c for t, c in log if t <= SMOKE_SIG_TICK]
        deer_remaining = log_filtered[-1].get("deer", 0) if log_filtered else 0
        if predation >= 20 and deer_remaining < INITIAL_DEER // 2:
            overhunt_seeds.append(seed)
    assert len(overhunt_seeds) >= 1, (
        "no seed produced overhunting (predation≥20 AND deer<40); "
        "tuning is stuck at 'wolves can't catch enough'"
    )
