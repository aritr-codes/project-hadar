"""D070 spatial firewall test (gating control before D070 absorption build).

Per Codex consult 2026-05-01: before adding any cross-settlement mechanic,
prove the shared-world substrate doesn't already couple supposedly-
independent settlements through global state (RNG drift, entity iteration
order, systems that scan all sites / all predators / all patches).

Contract:

> Before the first cross-settlement event, local state around settlement
> A in world A+B (with B isolated by distance + no inter-settlement flows)
> must match settlement A in world A-only, modulo entity handle ids.

If this test fails, the coupling source must be fixed BEFORE D070
absorption proceeds. The mechanic itself is not the issue — the substrate
is. Distance-based isolation alone is insufficient if global state leaks.

Test seed (2028) and tick budget (200) are deliberately short: enough for
predation (D069), forage damage (D067), rationing (D062), and at least one
emigration cycle (D065) to fire on settlement A. Long enough to shake out
substrate coupling; short enough to keep suite cost bounded (~10s expected).

The state captured for comparison is intentionally numeric scalars — counts
and aggregates — that cannot vary by entity handle id. If two runs produce
identical scalars, the firewall holds. If not, the failure message names
which scalar diverged so the coupling source can be located.
"""

from hadar import TickScheduler, World, generate_terrain, keyed_rng
from hadar.sim import (
    AttackSystem,
    DecaySystem,
    DeathSystem,
    EatingSystem,
    Edible,
    Forage,
    ForageDamage,
    ForageGrowthSystem,
    ForagePressureSystem,
    MetabolismSystem,
    Position,
    PredatorSystem,
    PursuitMovementSystem,
    SettlementEmigrationSystem,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStressAccumulatorSystem,
    SettlementSubsistenceSystem,
    SiteMarkDecaySystem,
    StockpileDecaySystem,
    Vitality,
    WanderSystem,
    resident_population,
    site_stockpile_quantity,
    spawn_creature,
    spawn_forage_patches,
    spawn_settlement,
)


SEED = 2028
TICKS = 200
A_COORD = (10, 10)   # fixed (not the phase-3 picked coord) — firewall test
                     # is about substrate, not regime emergence.
B_COORD = (30, 30)   # 20 Chebyshev tiles from A — well beyond
                     # 2 × DEFAULT_SETTLEMENT_HARVEST_RADIUS = 8.
A_WOLF_COORD = (11, 10)  # adjacent to A; same in both worlds.
RESIDENTS_PER_SETTLEMENT = 8  # smaller than phase-3 smoke (16) to keep
                              # the firewall test cheap; emergence still
                              # fires.
WORLD_W = 40
WORLD_H = 40


def _register_phase3_systems(sched):
    """All phase-3 systems registered in the same order as the production
    smoke. Predator pipeline included so D069 fires."""
    sched.register(SettlementSubsistenceSystem())          # ACTION
    sched.register(EatingSystem())                         # ACTION
    sched.register(WanderSystem())                         # ACTION
    sched.register(PredatorSystem())                       # ACTION
    sched.register(PursuitMovementSystem())                # ACTION
    sched.register(AttackSystem())                         # ACTION
    sched.register(DeathSystem())                          # RESOLUTION
    sched.register(SettlementEmigrationSystem())           # RESOLUTION
    sched.register(ForagePressureSystem())                 # RESOLUTION
    sched.register(MetabolismSystem())                     # BOOKKEEPING
    sched.register(ForageGrowthSystem())                   # BOOKKEEPING
    sched.register(DecaySystem())                          # BOOKKEEPING
    sched.register(SiteMarkDecaySystem())                  # BOOKKEEPING
    sched.register(StockpileDecaySystem())                 # BOOKKEEPING
    sched.register(SettlementStressAccumulatorSystem())    # BOOKKEEPING (late)


def _spawn_residents(world, *, name_key: str, coord, n: int, seed: int):
    handles = []
    for i in range(n):
        rng = keyed_rng(seed, f"firewall.{name_key}.resident", 0, i)
        handles.append(spawn_creature(
            world, "human",
            Position(x=coord[0], y=coord[1]),
            initial_hunger=rng.randint(500, 2000),
            initial_vitality=rng.randint(8000, 10000),
            initial_age=rng.randint(3000, 5000),
            as_predator=False,
        ))
    return handles


def _build_world(*, with_b: bool):
    """Build the firewall test world. Spawn order is invariant up to A's
    wolf — guaranteeing identical entity ids for everything in A's region
    across both runs. Settlement B (if with_b=True) is created AFTER A's
    wolf, so B's entity ids are higher than A's region in the A+B world,
    and entirely absent in the A-only world."""
    world = World(master_seed=SEED)
    world.set_resource(generate_terrain(seed=SEED, width=WORLD_W, height=WORLD_H))
    spawn_forage_patches(world, seed=SEED)

    sched = TickScheduler(world)
    _register_phase3_systems(sched)

    # A's residents.
    a_residents = _spawn_residents(
        world, name_key="A", coord=A_COORD, n=RESIDENTS_PER_SETTLEMENT, seed=SEED,
    )
    site_a, _ = spawn_settlement(
        world, name="firewall_A",
        position=Position(x=A_COORD[0], y=A_COORD[1]),
        residents=a_residents,
        initial_stockpile_biomass=200,
    )

    # A's wolf — adjacent, fires D069 predation.
    rng_w = keyed_rng(SEED, "firewall.A.wolf", 0, 0)
    spawn_creature(
        world, "wolf",
        Position(x=A_WOLF_COORD[0], y=A_WOLF_COORD[1]),
        initial_hunger=rng_w.randint(3000, 5000),
        initial_vitality=rng_w.randint(8000, 10000),
        initial_age=rng_w.randint(3000, 5000),
        as_predator=True,
    )

    site_b = None
    if with_b:
        b_residents = _spawn_residents(
            world, name_key="B", coord=B_COORD, n=RESIDENTS_PER_SETTLEMENT, seed=SEED,
        )
        site_b, _ = spawn_settlement(
            world, name="firewall_B",
            position=Position(x=B_COORD[0], y=B_COORD[1]),
            residents=b_residents,
            initial_stockpile_biomass=200,
        )

    return world, sched, site_a, site_b


def _capture_a_state(world, site, *, harvest_radius: int = 4):
    """Numeric-scalar state for settlement A. No entity-handle-id-dependent
    fields. If two runs produce identical dicts, the firewall holds for
    that state slice."""
    site_pos = world.get_component(site, Position)
    living = sum(
        1 for h in resident_population(world, site)
        if (v := world.get_component(h, Vitality)) is not None and v.value > 0
    )
    damaged_patches_in_radius = 0
    severity_sum_in_radius = 0
    for ph, _f in world.query(Forage):
        p = world.get_component(ph, Position)
        if p is None:
            continue
        if max(abs(p.x - site_pos.x), abs(p.y - site_pos.y)) > harvest_radius:
            continue
        d = world.get_component(ph, ForageDamage)
        if d is None:
            continue
        if d.severity > 0:
            damaged_patches_in_radius += 1
        severity_sum_in_radius += d.severity

    a_deaths_total = 0
    a_predation_deaths = 0
    a_starvation_deaths = 0
    for e in world.ledger:
        if e.kind != "died":
            continue
        payload = dict(e.payload)
        if payload.get("was_resident_of") != site:
            continue
        a_deaths_total += 1
        if e.outcome_kind == "predation":
            a_predation_deaths += 1
        elif e.outcome_kind == "starved":
            a_starvation_deaths += 1

    a_emigrations = sum(
        1 for e in world.ledger
        if e.kind == "settlement_emigrant_departed" and e.actor == site
    )

    life = world.get_component(site, SettlementLifecycle)
    return {
        "stockpile": site_stockpile_quantity(world, site),
        "living": living,
        "status": life.status if life is not None else None,
        "damaged_patches_in_radius": damaged_patches_in_radius,
        "severity_sum_in_radius": severity_sum_in_radius,
        "a_resident_deaths_total": a_deaths_total,
        "a_resident_predation_deaths": a_predation_deaths,
        "a_resident_starvation_deaths": a_starvation_deaths,
        "a_emigrations": a_emigrations,
    }


def test_d070_spatial_firewall_a_only_matches_a_plus_b():
    """Adding an isolated far-away settlement B to the world MUST NOT change
    settlement A's local trajectory. If this fails, the shared-world
    substrate is coupling A and B through global state — distance alone
    cannot save a multi-settlement mechanic. Coupling sources to investigate
    (in order of likelihood):
      1. Global RNG stream drift — adding B's spawns consumes RNG calls
         that would otherwise produce different values for A.
      2. Entity iteration order — systems sorting by handle see different
         orders when B's entities exist.
      3. Ledger-event-driven systems whose behavior changes with total
         event count (e.g., a system that limits processing to the first
         N events of a tick).
      4. A system that scans 'all sites' or 'all predators' or 'all
         patches' and produces output proportional to the count.

    Test seed 2028 + 200 ticks is enough for D067 / D069 / D062 / D065 to
    have meaningfully fired on A. Comparison is by numeric scalars only,
    so entity handle id divergence between worlds doesn't trigger a
    false positive."""
    world_a_only, sched_a_only, site_a_only, _ = _build_world(with_b=False)
    for _ in range(TICKS):
        sched_a_only.step()
    state_a_only = _capture_a_state(world_a_only, site_a_only)

    world_ab, sched_ab, site_a_ab, site_b = _build_world(with_b=True)
    assert site_b is not None, "with_b=True must spawn settlement B"
    for _ in range(TICKS):
        sched_ab.step()
    state_ab = _capture_a_state(world_ab, site_a_ab)

    # Diff each key — failure message names the diverging field.
    if state_a_only != state_ab:
        diffs = []
        for k in state_a_only:
            if state_a_only[k] != state_ab[k]:
                diffs.append(f"  {k}: A_only={state_a_only[k]} vs A+B={state_ab[k]}")
        diff_text = "\n".join(diffs)
        raise AssertionError(
            "D070 spatial firewall FAILED — adding far-away settlement B "
            "changed A's local trajectory. Substrate coupling exists.\n"
            f"Diverging fields:\n{diff_text}\n"
            f"Full A-only state: {state_a_only}\n"
            f"Full A+B state:    {state_ab}\n"
            "Investigate (in order): RNG drift, entity iteration order, "
            "ledger-driven systems, all-X scanners. Distance alone cannot "
            "fix this — the coupling is in the substrate. Do NOT proceed "
            "to D070 absorption build until the firewall passes."
        )
