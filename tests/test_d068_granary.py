"""D068 unit tests + smoke proof: granary as entity, protected-capacity decay,
shape-(iv) burn atomicity (event handler shape only — burn trigger deferred).

Pinned in this file:
- Component shapes (`Structure` marker + `GranaryStorage` capability).
- `spawn_settlement(..., with_granary=True)` attaches a Granary entity.
- Named structure-query helpers (`granaries_for_settlement`,
  `total_granary_capacity`, `effective_storage_protection`).
- `StockpileDecaySystem` reads protected/exposed split via the helper and
  applies differential decay rates.
- Smoke proof: paired comparison at seed 2028 — granary settlement
  sustains ≥ 1.25× the no-granary settlement's stockpile at tick 1500
  OR remains OCCUPIED while no-granary becomes ABANDONED.

Burn trigger / fire mechanic deferred to phase-4. The burn event handler
seam exists (`structure_destroyed` event shape locked) but no system in
phase-3 first lock emits it.
"""

import pytest

from hadar import TickScheduler, World, generate_terrain, keyed_rng
from hadar.sim import (
    DEFAULT_GRANARY_CAPACITY,
    DEFAULT_PROTECTED_DECAY_PER_THOUSAND,
    DEFAULT_EXPOSED_DECAY_PER_THOUSAND,
    DEFAULT_SETTLEMENT_HARVEST_RADIUS,
    DEFAULT_STOCKPILE_DECAY_PER_THOUSAND,
    DecaySystem,
    DeathSystem,
    EatingSystem,
    Edible,
    Forage,
    ForageGrowthSystem,
    ForagePressureSystem,
    GranaryStorage,
    MetabolismSystem,
    PartOfSettlement,
    Position,
    SettlementEmigrationSystem,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStressAccumulatorSystem,
    SettlementSubsistenceSystem,
    SiteMarkDecaySystem,
    Stockpile,
    StockpileDecaySystem,
    Structure,
    Vitality,
    WanderSystem,
    effective_storage_protection,
    granaries_for_settlement,
    site_stockpile_quantity,
    spawn_creature,
    spawn_forage_patches,
    spawn_settlement,
    structures_for_settlement,
    total_granary_capacity,
)


# ----- Component + spawn shape ----------------------------------------------


def test_d068_structure_and_granary_shapes():
    """Structure marker and GranaryStorage capability are frozen dataclasses
    with the locked field shapes."""
    s = Structure(kind="granary", integrity=10000, status="intact")
    g = GranaryStorage(
        capacity=30000,
        protected_decay_per_thousand=1,
        exposed_decay_per_thousand=5,
        fire_loss_fraction=5000,
    )
    assert s.kind == "granary"
    assert s.integrity == 10000
    assert s.status == "intact"
    assert g.capacity == 30000
    assert g.protected_decay_per_thousand == 1
    assert g.exposed_decay_per_thousand == 5
    assert g.fire_loss_fraction == 5000
    # Frozen — direct mutation rejected.
    raised = False
    try:
        s.integrity = 0
    except Exception:
        raised = True
    assert raised, "Structure should be frozen"


def test_d068_spawn_settlement_attaches_granary_by_default():
    """spawn_settlement default: granary entity created with PartOfSettlement."""
    world = World(master_seed=1)
    world.set_resource(generate_terrain(seed=1, width=20, height=20))
    handles = [
        spawn_creature(world, "human", Position(10, 10),
            initial_hunger=0, initial_vitality=10000, initial_age=3000,
            as_predator=False)
    ]
    site, _stockpile = spawn_settlement(
        world, name="t1", position=Position(10, 10),
        residents=handles, initial_stockpile_biomass=0,
    )
    granaries = granaries_for_settlement(world, site)
    assert len(granaries) == 1
    g_handle = granaries[0]
    s = world.get_component(g_handle, Structure)
    g = world.get_component(g_handle, GranaryStorage)
    part = world.get_component(g_handle, PartOfSettlement)
    pos = world.get_component(g_handle, Position)
    assert s is not None and s.kind == "granary"
    assert s.status == "intact"
    assert g is not None and g.capacity == DEFAULT_GRANARY_CAPACITY
    assert part is not None and part.settlement == site
    assert pos is not None  # spawned at site coords


def test_d068_spawn_settlement_skips_granary_when_opted_out():
    """`with_granary=False` produces a settlement WITHOUT a granary entity."""
    world = World(master_seed=2)
    world.set_resource(generate_terrain(seed=2, width=20, height=20))
    handles = [
        spawn_creature(world, "human", Position(10, 10),
            initial_hunger=0, initial_vitality=10000, initial_age=3000,
            as_predator=False)
    ]
    site, _stockpile = spawn_settlement(
        world, name="t2", position=Position(10, 10),
        residents=handles, initial_stockpile_biomass=0,
        with_granary=False,
    )
    granaries = granaries_for_settlement(world, site)
    assert granaries == []
    assert total_granary_capacity(world, site) == 0


# ----- Structure-query helpers ----------------------------------------------


def test_d068_total_granary_capacity_with_granary():
    """total_granary_capacity returns DEFAULT_GRANARY_CAPACITY for a default
    spawn; 0 for a no-granary spawn."""
    world = World(master_seed=3)
    world.set_resource(generate_terrain(seed=3, width=20, height=20))
    handles_a = [spawn_creature(world, "human", Position(5, 5),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False)]
    site_a, _ = spawn_settlement(world, name="a", position=Position(5, 5),
        residents=handles_a, initial_stockpile_biomass=0)
    handles_b = [spawn_creature(world, "human", Position(15, 15),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False)]
    site_b, _ = spawn_settlement(world, name="b", position=Position(15, 15),
        residents=handles_b, initial_stockpile_biomass=0,
        with_granary=False)
    assert total_granary_capacity(world, site_a) == DEFAULT_GRANARY_CAPACITY
    assert total_granary_capacity(world, site_b) == 0


def test_d068_effective_storage_protection_split():
    """Protected portion = min(quantity, capacity); exposed = remainder.
    Quantity below capacity → all protected, zero exposed.
    Quantity above capacity → capacity protected, overflow exposed.
    No-granary site → 0 protected, all exposed."""
    world = World(master_seed=4)
    world.set_resource(generate_terrain(seed=4, width=20, height=20))
    handles = [spawn_creature(world, "human", Position(10, 10),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False)]
    site, sp = spawn_settlement(world, name="c", position=Position(10, 10),
        residents=handles, initial_stockpile_biomass=10000)
    # quantity 10000 <= capacity 30000 → protected=10000, exposed=0.
    p, e = effective_storage_protection(world, site)
    assert (p, e) == (10000, 0)
    # Bump quantity above capacity.
    world.components[Stockpile][sp] = Stockpile(
        resource_kind="forage", quantity=50000,
    )
    p, e = effective_storage_protection(world, site)
    assert (p, e) == (DEFAULT_GRANARY_CAPACITY, 50000 - DEFAULT_GRANARY_CAPACITY)
    # No-granary site.
    handles2 = [spawn_creature(world, "human", Position(2, 2),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False)]
    site2, _sp2 = spawn_settlement(world, name="d", position=Position(2, 2),
        residents=handles2, initial_stockpile_biomass=20000,
        with_granary=False)
    p, e = effective_storage_protection(world, site2)
    assert (p, e) == (0, 20000)


def test_d068_structures_for_settlement_query():
    """structures_for_settlement returns granary handles (and any future
    structures) for the named site only — not other sites' structures."""
    world = World(master_seed=5)
    world.set_resource(generate_terrain(seed=5, width=20, height=20))
    h1 = [spawn_creature(world, "human", Position(5, 5),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False)]
    site1, _ = spawn_settlement(world, name="s1", position=Position(5, 5),
        residents=h1, initial_stockpile_biomass=0)
    h2 = [spawn_creature(world, "human", Position(15, 15),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False)]
    site2, _ = spawn_settlement(world, name="s2", position=Position(15, 15),
        residents=h2, initial_stockpile_biomass=0)
    s1_structures = structures_for_settlement(world, site1)
    s2_structures = structures_for_settlement(world, site2)
    assert len(s1_structures) == 1
    assert len(s2_structures) == 1
    assert set(s1_structures).isdisjoint(set(s2_structures))


# ----- Differential decay math ---------------------------------------------


def test_d068_decay_protected_below_capacity():
    """Stockpile entirely below granary capacity decays at protected rate."""
    world = World(master_seed=6)
    world.set_resource(generate_terrain(seed=6, width=20, height=20))
    handles = [spawn_creature(world, "human", Position(10, 10),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False)]
    site, sp = spawn_settlement(world, name="prot", position=Position(10, 10),
        residents=handles, initial_stockpile_biomass=10000)
    sched = TickScheduler(world)
    sched.register(StockpileDecaySystem())
    sched.step()
    qty = world.get_component(sp, Stockpile).quantity
    expected_loss = (10000 * DEFAULT_PROTECTED_DECAY_PER_THOUSAND) // 1000
    assert qty == 10000 - expected_loss


def test_d068_decay_exposed_above_capacity():
    """Stockpile above granary capacity decays at protected rate for the
    capacity portion + exposed rate for the overflow."""
    world = World(master_seed=7)
    world.set_resource(generate_terrain(seed=7, width=20, height=20))
    handles = [spawn_creature(world, "human", Position(10, 10),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False)]
    site, sp = spawn_settlement(world, name="exp", position=Position(10, 10),
        residents=handles, initial_stockpile_biomass=50000)
    sched = TickScheduler(world)
    sched.register(StockpileDecaySystem())
    sched.step()
    qty = world.get_component(sp, Stockpile).quantity
    protected = DEFAULT_GRANARY_CAPACITY
    exposed = 50000 - DEFAULT_GRANARY_CAPACITY
    expected_loss = (
        (protected * DEFAULT_PROTECTED_DECAY_PER_THOUSAND) // 1000
        + (exposed * DEFAULT_EXPOSED_DECAY_PER_THOUSAND) // 1000
    )
    assert qty == 50000 - expected_loss


def test_d068_decay_no_granary_uses_full_exposed_rate():
    """Without a granary, ALL stockpile is exposed — backward-compatible
    with pre-D068 StockpileDecaySystem behavior."""
    world = World(master_seed=8)
    world.set_resource(generate_terrain(seed=8, width=20, height=20))
    handles = [spawn_creature(world, "human", Position(10, 10),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False)]
    site, sp = spawn_settlement(world, name="bare", position=Position(10, 10),
        residents=handles, initial_stockpile_biomass=10000,
        with_granary=False)
    sched = TickScheduler(world)
    sched.register(StockpileDecaySystem())
    sched.step()
    qty = world.get_component(sp, Stockpile).quantity
    expected_loss = (10000 * DEFAULT_STOCKPILE_DECAY_PER_THOUSAND) // 1000
    assert qty == 10000 - expected_loss


# ----- Smoke proof (paired comparison) --------------------------------------


def _local_biomass_within(world, cx, cy, radius):
    total = 0
    for _h, pos, _f, edible in world.query(Position, Forage, Edible):
        if abs(pos.x - cx) <= radius and abs(pos.y - cy) <= radius:
            total += edible.biomass
    return total


def _grid_local_biomass_median(world, w, h, m, r):
    samples = []
    for x in range(m, w - m):
        for y in range(m, h - m):
            samples.append(_local_biomass_within(world, x, y, r))
    samples.sort()
    return samples[len(samples) // 2] if samples else 0


def _pick_settlement_coord(world, seed, w, h, r=DEFAULT_SETTLEMENT_HARVEST_RADIUS,
                           m=4, max_resamples=5):
    median_local = _grid_local_biomass_median(world, w, h, m, r)
    threshold = (median_local * 80) // 100
    rng = keyed_rng(seed, "phase3.settlement.coord", 0)
    last = (w // 2, h // 2)
    for _ in range(max_resamples):
        x = rng.randint(m, w - m - 1)
        y = rng.randint(m, h - m - 1)
        last = (x, y)
        if _local_biomass_within(world, x, y, r) < threshold:
            return last
    return last


def _build_paired(seed: int, *, with_granary: bool, ticks: int = 600,
                  residents_n: int = 16, w: int = 40, h: int = 40):
    """One phase-3 world. with_granary toggles the new D068 mechanic."""
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=w, height=h))
    spawn_forage_patches(world, seed=seed)
    sched = TickScheduler(world)
    sched.register(SettlementSubsistenceSystem())
    sched.register(EatingSystem())
    sched.register(WanderSystem())
    # D069 predator systems intentionally NOT registered here — D068's
    # claim is about decay protection (granary vs no-granary stockpile
    # divergence). No wolves are spawned in this paired smoke; registering
    # the predator pipeline would be pure per-tick query overhead with no
    # behavioral effect, and tightens the suite's audit headroom. The main
    # phase-3 smoke (test_phase3_subsistence_smoke.py) registers them.
    sched.register(DeathSystem())
    sched.register(SettlementEmigrationSystem())
    sched.register(ForagePressureSystem())
    sched.register(MetabolismSystem())
    sched.register(ForageGrowthSystem())
    sched.register(DecaySystem())
    sched.register(SiteMarkDecaySystem())
    sched.register(StockpileDecaySystem())
    sched.register(SettlementStressAccumulatorSystem())
    sx, sy = _pick_settlement_coord(world, seed, w=w, h=h)
    handles = []
    for i in range(residents_n):
        rng = keyed_rng(seed, "phase3.subsistence.resident", 0, i)
        handles.append(spawn_creature(world, "human", Position(sx, sy),
            initial_hunger=rng.randint(500, 2000),
            initial_vitality=rng.randint(8000, 10000),
            initial_age=rng.randint(3000, 5000),
            as_predator=False))
    from hadar.invariants import assert_no_undetached_resident_off_site
    site, _sp = spawn_settlement(world, name=f"v{seed}", position=Position(sx, sy),
        residents=handles, initial_stockpile_biomass=200,
        with_granary=with_granary)
    for _ in range(ticks):
        sched.step()
        # Gate-1 invariant (2026-05-03): residents stay near home in
        # phase-3 (no off-site mechanic ships before D074). Per-tick
        # POST-tick guard catches any STRONGHOLD-class regression.
        assert_no_undetached_resident_off_site(world)
    life = world.get_component(site, SettlementLifecycle)
    return {
        "stockpile_final": site_stockpile_quantity(world, site),
        "status_final": life.status,
    }


# SLOW-TIER MARKER (CLAUDE.md "Slow-Tier Smoke Tests" rule).
#
# Just this paired-comparison smoke is marked slow — the unit tests in
# this file (component shapes, helpers, decay split) are fast and stay
# in the default suite. The smoke runs TWO 600-tick phase-3 sims (granary
# vs no-granary control) and observed 87s call cost on 2026-05-03.
#
# This smoke gates the **D068 storage-protection guarantee**: a granary
# settlement must sustain ≥ 1.25× the no-granary settlement's stockpile
# at tick 600 OR remain OCCUPIED while no-granary becomes ABANDONED. Run
# `pytest -m slow` before merging any change to StockpileDecaySystem,
# `effective_storage_protection`, granary capacity defaults, or anything
# else that could shift the protected/exposed decay split. Do NOT strip
# this marker without re-running the suite ceiling check and re-reading
# the rule in CLAUDE.md.
@pytest.mark.slow
def test_d068_smoke_granary_sustains_higher_stockpile_or_status():
    """Paired phase-3 run at seed 2028 (THRIVING control). Granary settlement
    sustains ≥ 1.25× the no-granary settlement's stockpile at tick 600
    OR remains OCCUPIED while no-granary becomes ABANDONED.

    Single seed, paired comparison — keeps suite cost tight (one extra
    600-tick run ~ 7s). Tick budget reduced from 800 → 600 in the
    D070-prep budget audit (ratio is comfortably > 1.25 by tick 500-600
    and the savings buy headroom for multi-settlement work).
    1.25× is the soft threshold from the D068 lock; if smoke fails,
    granary CAPACITY or DECAY constants are wrong, NOT the structural
    shape (fail loud, don't retune silently).
    """
    seed = 2028
    granary_run = _build_paired(seed, with_granary=True)
    bare_run = _build_paired(seed, with_granary=False)

    g_stock = granary_run["stockpile_final"]
    b_stock = bare_run["stockpile_final"]
    g_status = granary_run["status_final"]
    b_status = bare_run["status_final"]

    status_divergence = (
        g_status == SettlementStatus.OCCUPIED
        and b_status == SettlementStatus.ABANDONED
    )
    if b_stock > 0:
        ratio = g_stock / b_stock
    else:
        ratio = float("inf") if g_stock > 0 else 0.0

    assert status_divergence or ratio >= 1.25, (
        f"D068 smoke proof failed: granary settlement should sustain "
        f"≥ 1.25× the no-granary settlement's stockpile OR diverge in "
        f"status.\n"
        f"  granary run: stockpile={g_stock}, status={g_status}\n"
        f"  bare run:    stockpile={b_stock}, status={b_status}\n"
        f"  ratio={ratio:.2f}, status_divergence={status_divergence}\n"
        f"If this fails, granary CAPACITY ({DEFAULT_GRANARY_CAPACITY}) or "
        f"protected_decay ({DEFAULT_PROTECTED_DECAY_PER_THOUSAND}/1000) "
        f"is miscalibrated. Bring trajectory data to human, do NOT retune "
        f"silently."
    )
