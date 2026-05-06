"""Phase-2 ecology smoke (D039 exit criterion).

Restructure note: each seed is run ONCE via a module-scoped pytest fixture and
all four assertions inspect the cached final state. Pre-restructure ran the
1500-tick simulation 7 times across the file (3+3+1 + 600-tick fifth) — the
restructure runs it 3 times total. Suite stays under the 4-min audit even
when iterating on structural changes.


Adds reproduction (D043–D046), nonlethal escape (D052), and kill-site memory
(D040, D048–D051) on top of phase-1 closed ecology. Founders are spawned at
breeding age so reproduction effects show within the test budget.

D039 exit criterion (verbatim):
> ≥2 of 3 seeds must produce **distinct** ecological outcomes — at least one
> with recovery/stabilization and at least one with failed recovery/collapse.

User constraint: if all 3 seeds still collapse with only surface variation,
that is a DESIGN signal — escalate to human, do not tune parameters silently.
The exit-criterion test asserts the behavioral split; if it fails, the
failure message names what to bring to the human.

Run length: 1500 ticks per seed (~62 days at 1 tick/hour). Spans spring
(day 0–89) so deer have one full breeding window. Long enough for wolves
to overhunt-and-starve in the failure mode AND for surviving deer pockets
to begin replenishing in the recovery mode.
"""

import pytest

from hadar import TickScheduler, World, generate_terrain, keyed_rng
from hadar.clock import HOURS_PER_DAY
from hadar.sim import (
    DEATH_KIND,
    AttackSystem,
    DecaySystem,
    DeathSystem,
    EatingSystem,
    FleeReactionSystem,
    ForageGrowthSystem,
    KillSiteMemoryWriterSystem,
    MemorySearchMovementSystem,
    MetabolismSystem,
    PerceptionSystem,
    Position,
    PredatorSystem,
    PursuitMovementSystem,
    SiteMarkDecaySystem,
    SpawnSystem,
    SpeciesId,
    SpeciesTraits,
    WanderSystem,
    spawn_creature,
    spawn_forage_patches,
)


# SLOW-TIER MARKER (CLAUDE.md "Slow-Tier Smoke Tests" rule).
#
# This module gates the **D039 phase-2 exit criterion**: ≥2 of 3 seeds must
# produce DISTINCT ecological outcomes (recovery vs collapse). The fixture
# runs three 1500-tick predation+ecology sims per session and dominated
# default-suite cost (observed 408s setup on 2026-05-03). Excluding it
# from the default `pytest tests/` keeps per-push runtime stable.
#
# Run `pytest -m slow` before claiming phase 2 passes, before merging any
# phase-2 follow-on work, and before declaring a phase CLOSED. Do NOT
# strip this marker without re-running the suite ceiling check and
# re-reading the rule in CLAUDE.md.
pytestmark = pytest.mark.slow


def _build(seed: int, deer_n: int = 80, wolf_n: int = 12, w: int = 40, h: int = 40):
    world = World(master_seed=seed)
    # Start the world clock in early spring (day 5) so founders enter their
    # breeding window early in the run.
    world.tick = 5 * HOURS_PER_DAY
    world.set_resource(generate_terrain(seed=seed, width=w, height=h))
    spawn_forage_patches(world, seed=seed)
    sched = TickScheduler(world)
    # D032 ACTION priority + D048 MemorySearchMovementSystem slot 4
    sched.register(PredatorSystem())
    sched.register(EatingSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(MemorySearchMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    sched.register(SpawnSystem())
    sched.register(FleeReactionSystem())
    sched.register(MetabolismSystem())
    sched.register(ForageGrowthSystem())
    sched.register(DecaySystem())
    sched.register(SiteMarkDecaySystem())
    sched.register(PerceptionSystem())
    sched.register(KillSiteMemoryWriterSystem())

    # Per D023 + D044/D045: founders aged at maturity + per-individual offset
    # so reproduction can fire AND so the cohort isn't synchronized.
    deer_traits: SpeciesTraits = world.components.get(SpeciesTraits, {}).get(
        next(iter(world.entities.alive_handles())), None
    ) if world.entities.alive_handles() else None
    # Pull species traits from templates module directly (no entities yet).
    from hadar.sim.templates import SPECIES_TEMPLATES
    deer_traits = SPECIES_TEMPLATES["deer"]
    wolf_traits = SPECIES_TEMPLATES["wolf"]
    for i in range(deer_n):
        rng = keyed_rng(seed, "smoke2.deer", 0, i)
        x = rng.randint(2, w - 3)
        y = rng.randint(2, h - 3)
        repro_offset = rng.randint(0, deer_traits.repro_recovery_window)
        spawn_creature(
            world, "deer", Position(x, y),
            initial_hunger=rng.randint(1500, 4000),
            initial_vitality=rng.randint(8000, 10000),
            initial_age=deer_traits.maturity_age + rng.randint(0, 500),
            initial_repro_offset=repro_offset,
        )
    for i in range(wolf_n):
        rng = keyed_rng(seed, "smoke2.wolf", 0, i)
        x = rng.randint(2, w - 3)
        y = rng.randint(2, h - 3)
        repro_offset = rng.randint(0, wolf_traits.repro_recovery_window)
        spawn_creature(
            world, "wolf", Position(x, y),
            initial_hunger=rng.randint(2000, 5000),
            initial_vitality=rng.randint(8000, 10000),
            initial_age=wolf_traits.maturity_age + rng.randint(0, 500),
            initial_repro_offset=repro_offset,
        )
    return world, sched


def _count_by_species(world: World) -> dict[str, int]:
    counts: dict[str, int] = {}
    for _h, sid in world.query(SpeciesId):
        counts[sid.name] = counts.get(sid.name, 0) + 1
    return counts


def _run_with_log(world: World, sched: TickScheduler, ticks: int):
    log = []
    for t in range(ticks):
        sched.step()
        if t % 50 == 0 or t == ticks - 1:
            log.append((world.tick, _count_by_species(world)))
    return log


def _outcome_classification(log) -> dict:
    """Classify a seed's run into ecological regime (D039 clarified, D061).

    Regime is read on the predator axis — the deer-only label hides the
    divergence the criterion is meant to detect. Three regimes:

    - COEXISTENCE  final wolves >= 2     predator pressure persists
    - MARGINAL     final wolves == 1     lone-wolf holdout
    - EXTINCTION   final wolves == 0     predator extinction

    Single-axis classifiers are always provisional (D039 clarification rule):
    when a new species axis is added, this classifier must be updated.

    `label` retained as the legacy deer-percent reading for diagnostics; the
    D039 assertion now reads `regime`.
    """
    if not log:
        return {"label": "no_data", "regime": "NO_DATA"}
    initial_deer = log[0][1].get("deer", 0)
    final_deer = log[-1][1].get("deer", 0)
    final_wolves = log[-1][1].get("wolf", 0)
    pct = (final_deer / max(1, initial_deer)) * 100
    if pct >= 50:
        label = "recovered"
    elif pct >= 25:
        label = "partial"
    elif pct >= 10:
        label = "fragile"
    else:
        label = "collapsed"
    if final_wolves >= 2:
        regime = "COEXISTENCE"
    elif final_wolves == 1:
        regime = "MARGINAL"
    else:
        regime = "EXTINCTION"
    return {
        "label": label,
        "regime": regime,
        "initial_deer": initial_deer,
        "final_deer": final_deer,
        "final_wolves": final_wolves,
        "deer_pct": int(pct),
    }


SMOKE_SEEDS = (2026, 2027, 2028)
SMOKE_TICKS = 1500


@pytest.fixture(scope="module")
def smoke_runs():
    """Run each smoke seed exactly once. Module-scoped so all assertions
    share the cached final state. Cuts runtime ~3x vs running per-test."""
    runs: dict[int, dict] = {}
    for seed in SMOKE_SEEDS:
        world, sched = _build(seed=seed)
        log = _run_with_log(world, sched, ticks=SMOKE_TICKS)
        runs[seed] = {
            "world": world,
            "log": log,
            "outcome": _outcome_classification(log),
        }
    return runs


def test_phase2_reproduction_fires_in_smoke(smoke_runs):
    """Smoke sanity: phase-2 SpawnSystem produces ≥1 born event across seeds."""
    total_born = sum(
        sum(1 for e in r["world"].ledger if e.kind == "born")
        for r in smoke_runs.values()
    )
    assert total_born >= 1, (
        "phase-2 smoke produced zero births across 3 seeds — reproduction "
        "is gated too tightly or founders are not eligible"
    )


def test_phase2_kill_site_memory_records_form(smoke_runs):
    """Smoke sanity: at least one wolf accumulates KillSiteMemory across seeds."""
    from hadar.sim import KillSiteMemory
    total_memorized = 0
    for r in smoke_runs.values():
        world = r["world"]
        total_memorized += sum(
            1 for h, _mem in world.query(KillSiteMemory)
            if world.get_component(h, KillSiteMemory).records
        )
    assert total_memorized >= 1, (
        "no wolf accumulated KillSiteMemory across 3 seeds — kill-site writer "
        "may be miswired or no kills are happening"
    )


def test_phase2_distinct_outcomes_across_seeds(smoke_runs):
    """D039 (clarified): ≥2 of 3 seeds produce distinct ecological regimes
    (COEXISTENCE / MARGINAL / EXTINCTION), at least one with surviving predators.

    Phase-2 close (D061): the system produces all three regimes on seeds
    2026/2027/2028. The strict assertion (all 3 distinct) locks the achieved
    state; a future calibration drift that loses one regime is a regression
    signal worth investigating before relaxing the assertion.
    """
    classifications = [(s, smoke_runs[s]["outcome"]) for s in SMOKE_SEEDS]
    regimes = {c[1]["regime"] for c in classifications}
    has_survivors = bool(regimes & {"COEXISTENCE", "MARGINAL"})
    assert len(regimes) == 3 and has_survivors, (
        "phase-2 exit criterion failed: regimes are not all distinct or no "
        "predators survive on any seed.\n"
        f"Per-seed regimes: {classifications}\n"
        "Per session protocol: if all 3 collapse to EXTINCTION, this is a "
        "DESIGN signal. DO NOT tune parameters silently. Bring to human."
    )


def test_phase2_at_least_one_recovery_trajectory(smoke_runs):
    """D039 exit criterion (recovery half): ≥1 of 3 seeds shows recovery.

    Recovery defined liberally: deer extant at end AND >=25% of starting count
    (`partial` or better). Stricter than "any deer alive" — must show actual
    population persistence, not a single-creature lingering."""
    recovery_seeds = [
        (s, smoke_runs[s]["outcome"])
        for s in SMOKE_SEEDS
        if smoke_runs[s]["outcome"]["label"] in ("recovered", "partial")
    ]
    assert len(recovery_seeds) >= 1, (
        "phase-2 exit criterion failed: no seed showed recovery/partial.\n"
        "Per session protocol: this is a DESIGN signal, not a tuning issue.\n"
        "Bring to human before adjusting parameters."
    )
