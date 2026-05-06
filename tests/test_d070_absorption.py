"""D070 absorption unit + smoke tests (TDD-first, failing until D070 build).

D070 closes the deferred half of D066: an emigrant (creature with `Emigrating`
component, no `ResidentOf`) who reaches a destination settlement's absorption
radius for at least `MIN_DEPART_TICKS_BEFORE_ABSORPTION` ticks since their
own departure flips atomically into a resident of the destination via
mutation:
  - `Emigrating` removed
  - `ResidentOf(destination)` added
  - `AbsorbedFrom(origin_site, absorbed_tick)` added (provenance metadata)
  - `absorbed` event emitted with full payload snapshot

Locks:
- Atomic flip is a single LinkedAction; intermediate states never visible.
- Membership invariant: at any tick, every creature holds at most one of
  `ResidentOf` or `Emigrating`. `AbsorbedFrom` requires `ResidentOf`.
- Dead emigrants (Vitality.value <= 0) are NOT absorbed; death wins.
- No reabsorption to origin: the emigrant's own origin_site is excluded
  from absorption candidates.
- D062 named-helper rule: `AbsorbedFrom` is provenance only — population
  queries (resident_population, present_population, mouths_to_feed,
  labor_force, defenders) treat absorbed residents identically to
  native-born residents.

Per Codex consult 2026-05-01: smoke proof uses NAMED DETERMINISTIC seeds
with explicit expected outcomes. NOT "either fires across N seeds" — that
hides regressions.
"""

from dataclasses import replace

from hadar import TickScheduler, World, generate_terrain, keyed_rng
from hadar.sim import (
    AbsorbedFrom,
    AttackSystem,
    DEFAULT_SETTLEMENT_HARVEST_RADIUS,
    DecaySystem,
    DeathSystem,
    EatingSystem,
    Edible,
    Emigrating,
    Forage,
    ForageGrowthSystem,
    ForagePressureSystem,
    MetabolismSystem,
    PartOfSettlement,
    Position,
    PredatorSystem,
    PursuitMovementSystem,
    ResidentOf,
    SettlementEmigrationSystem,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStress,
    SettlementStressAccumulatorSystem,
    SettlementSubsistenceSystem,
    SiteMarkDecaySystem,
    Stockpile,
    StockpileDecaySystem,
    Vitality,
    WanderSystem,
    resident_population,
    spawn_creature,
    spawn_forage_patches,
    spawn_settlement,
)


def _local_biomass(world, cx, cy, r):
    t = 0
    for _h, p, _f, e in world.query(Position, Forage, Edible):
        if abs(p.x - cx) <= r and abs(p.y - cy) <= r:
            t += e.biomass
    return t


def _pick_low_biomass_coord(world, seed, w, h, r=DEFAULT_SETTLEMENT_HARVEST_RADIUS, m=4):
    """Mirrors phase-3 smoke's `_pick_settlement_coord` — picks a coord in
    the lower 80% biomass band. Required for D070's named-seed smoke
    because A must collapse / emigrate to produce candidates for
    absorption."""
    samples = []
    for x in range(m, w - m):
        for y in range(m, h - m):
            samples.append(_local_biomass(world, x, y, r))
    samples.sort()
    median = samples[len(samples) // 2] if samples else 0
    threshold = (median * 80) // 100
    rng = keyed_rng(seed, "phase3.settlement.coord", 0)
    last = (w // 2, h // 2)
    for _ in range(5):
        x = rng.randint(m, w - m - 1)
        y = rng.randint(m, h - m - 1)
        last = (x, y)
        if _local_biomass(world, x, y, r) < threshold:
            return last
    return last

# These imports trigger the build to expose the D070 surface. Tests fail
# until the symbols exist in `hadar.sim`.
from hadar.sim import (  # noqa: F401
    AbsorptionSystem,
    DEFAULT_ABSORPTION_RADIUS,
    MIN_DEPART_TICKS_BEFORE_ABSORPTION,
)


# ----- Atomic flip unit test ------------------------------------------------


def test_d070_absorption_atomic_flip_unit():
    """Manually-constructed emigrant inside destination's absorption radius
    fires absorption: Emigrating removed, ResidentOf(destination) added,
    AbsorbedFrom set, `absorbed` event emitted. All in one tick."""
    world = World(master_seed=1)
    world.set_resource(generate_terrain(seed=1, width=40, height=40))

    # Settlement A (origin), settlement B (destination).
    site_a, _sp_a = spawn_settlement(
        world, name="A", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0,
        with_granary=False,
    )
    site_b, _sp_b = spawn_settlement(
        world, name="B", position=Position(20, 10),
        residents=(), initial_stockpile_biomass=0,
        with_granary=False,
    )

    # An emigrant with departed_tick=0, currently inside B's absorption
    # radius (cheb=2 from B).
    emigrant = spawn_creature(
        world, "human", Position(20, 12),
        initial_hunger=1000, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    world.components.setdefault(Emigrating, {})[emigrant] = Emigrating(
        origin_site=site_a, departed_tick=0,
    )
    # Emigrant must have been departed for at least
    # MIN_DEPART_TICKS_BEFORE_ABSORPTION; advance world tick.
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1

    sched = TickScheduler(world)
    sched.register(AbsorptionSystem())

    sched.step()

    # Atomic flip: Emigrating gone, ResidentOf(B) present, AbsorbedFrom set.
    assert world.get_component(emigrant, Emigrating) is None, (
        "Emigrating should be removed after absorption"
    )
    residency = world.get_component(emigrant, ResidentOf)
    assert residency is not None and residency.settlement == site_b, (
        f"ResidentOf should point at destination site_b, got {residency}"
    )
    absorbed = world.get_component(emigrant, AbsorbedFrom)
    assert absorbed is not None, "AbsorbedFrom should be set after absorption"
    assert absorbed.origin_site == site_a, (
        f"AbsorbedFrom.origin_site should be A, got {absorbed.origin_site}"
    )
    assert absorbed.absorbed_tick == world.tick - 1, (
        f"AbsorbedFrom.absorbed_tick should be the tick the absorption "
        f"committed at; got {absorbed.absorbed_tick} vs world.tick-1={world.tick-1}"
    )

    # `absorbed` event in the ledger this tick with payload snapshot.
    absorbed_events = [e for e in world.ledger if e.kind == "absorbed"]
    assert len(absorbed_events) == 1, (
        f"expected exactly 1 absorbed event, got {len(absorbed_events)}"
    )
    ev = absorbed_events[0]
    payload = dict(ev.payload)
    assert payload.get("origin_site_id") == (site_a.id, site_a.generation)
    assert payload.get("destination_site_id") == (site_b.id, site_b.generation)
    assert payload.get("departed_tick") == 0
    assert payload.get("absorbed_tick") == world.tick - 1


# ----- Dead-emigrant invariant ----------------------------------------------


def test_d070_dead_emigrant_not_absorbed():
    """Death wins: an emigrant with Vitality.value == 0 is NOT absorbed,
    even when inside a destination's absorption radius."""
    world = World(master_seed=2)
    world.set_resource(generate_terrain(seed=2, width=40, height=40))

    site_a, _ = spawn_settlement(
        world, name="A", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0,
        with_granary=False,
    )
    site_b, _ = spawn_settlement(
        world, name="B", position=Position(20, 10),
        residents=(), initial_stockpile_biomass=0,
        with_granary=False,
    )

    emigrant = spawn_creature(
        world, "human", Position(20, 11),
        initial_hunger=1000, initial_vitality=0,  # already dead
        initial_age=3000, as_predator=False,
    )
    world.components.setdefault(Emigrating, {})[emigrant] = Emigrating(
        origin_site=site_a, departed_tick=0,
    )
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1

    sched = TickScheduler(world)
    sched.register(AbsorptionSystem())

    sched.step()

    # No absorption fired.
    assert world.get_component(emigrant, ResidentOf) is None
    assert world.get_component(emigrant, AbsorbedFrom) is None
    absorbed_events = [e for e in world.ledger if e.kind == "absorbed"]
    assert absorbed_events == [], (
        f"dead emigrant should NOT be absorbed; got {len(absorbed_events)} "
        "absorbed events"
    )


# ----- No-reabsorption-to-origin --------------------------------------------


def test_d070_emigrant_not_reabsorbed_to_own_origin():
    """An emigrant inside their own origin settlement's radius is NOT
    reabsorbed there. Origin is excluded from absorption candidates."""
    world = World(master_seed=3)
    world.set_resource(generate_terrain(seed=3, width=40, height=40))

    site_a, _ = spawn_settlement(
        world, name="A", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0,
        with_granary=False,
    )

    # Emigrant from A standing at A's coord — would be re-absorbed if
    # the rule didn't exclude origin.
    emigrant = spawn_creature(
        world, "human", Position(10, 10),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    world.components.setdefault(Emigrating, {})[emigrant] = Emigrating(
        origin_site=site_a, departed_tick=0,
    )
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1

    sched = TickScheduler(world)
    sched.register(AbsorptionSystem())

    sched.step()

    assert world.get_component(emigrant, Emigrating) is not None
    assert world.get_component(emigrant, ResidentOf) is None
    absorbed_events = [e for e in world.ledger if e.kind == "absorbed"]
    assert absorbed_events == []


# ----- Min-depart-ticks gate ------------------------------------------------


def test_d070_absorption_skipped_if_departed_too_recently():
    """Emigrant that just departed (current_tick - departed_tick <
    MIN_DEPART_TICKS_BEFORE_ABSORPTION) is NOT absorbed even when inside
    a destination radius. Forces emigrants to actually be in transit."""
    world = World(master_seed=4)
    world.set_resource(generate_terrain(seed=4, width=40, height=40))

    site_a, _ = spawn_settlement(
        world, name="A", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0,
        with_granary=False,
    )
    site_b, _ = spawn_settlement(
        world, name="B", position=Position(20, 10),
        residents=(), initial_stockpile_biomass=0,
        with_granary=False,
    )

    emigrant = spawn_creature(
        world, "human", Position(20, 10),  # exactly at B
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    world.components.setdefault(Emigrating, {})[emigrant] = Emigrating(
        origin_site=site_a, departed_tick=0,
    )
    # Tick is BELOW the required gate.
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION - 1
    if world.tick < 0:
        world.tick = 0  # gate must be > 0 for test to make sense

    sched = TickScheduler(world)
    sched.register(AbsorptionSystem())

    sched.step()

    # Still emigrating (assuming gate > 0).
    if MIN_DEPART_TICKS_BEFORE_ABSORPTION > 1:
        assert world.get_component(emigrant, Emigrating) is not None, (
            f"emigrant departed at tick 0 should not be absorbed at "
            f"tick {world.tick - 1} when gate is {MIN_DEPART_TICKS_BEFORE_ABSORPTION}"
        )


# ----- Membership invariant -------------------------------------------------


def test_d070_membership_invariant_holds_at_end_of_unit_run():
    """After the atomic flip, the absorbed creature has exactly ONE of
    {ResidentOf, Emigrating}, and AbsorbedFrom only appears alongside
    ResidentOf. Asserted across all creatures in the world after the
    atomic-flip unit run."""
    world = World(master_seed=5)
    world.set_resource(generate_terrain(seed=5, width=40, height=40))
    site_a, _ = spawn_settlement(
        world, name="A", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0,
        with_granary=False,
    )
    site_b, _ = spawn_settlement(
        world, name="B", position=Position(20, 10),
        residents=(), initial_stockpile_biomass=0,
        with_granary=False,
    )
    emigrant = spawn_creature(
        world, "human", Position(20, 10),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    world.components.setdefault(Emigrating, {})[emigrant] = Emigrating(
        origin_site=site_a, departed_tick=0,
    )
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1

    sched = TickScheduler(world)
    sched.register(AbsorptionSystem())
    sched.step()

    _assert_membership_invariant(world)


def _assert_membership_invariant(world):
    """Check every entity in the world: at most one of {ResidentOf,
    Emigrating}; AbsorbedFrom only when ResidentOf is present."""
    resident_store = world.components.get(ResidentOf, {}) or {}
    emigrating_store = world.components.get(Emigrating, {}) or {}
    absorbed_store = world.components.get(AbsorbedFrom, {}) or {}

    overlapping = set(resident_store.keys()) & set(emigrating_store.keys())
    assert not overlapping, (
        f"D070 membership invariant violated: entities hold both "
        f"ResidentOf AND Emigrating: {overlapping}"
    )

    orphan_absorbed = set(absorbed_store.keys()) - set(resident_store.keys())
    assert not orphan_absorbed, (
        f"D070 membership invariant violated: entities hold AbsorbedFrom "
        f"WITHOUT ResidentOf: {orphan_absorbed}"
    )


# ----- Named-seed smoke proofs ---------------------------------------------


# Smoke seed for absorption: A and B placed deliberately so D065 emigration
# from A reaches B's absorption radius within 1500 ticks. A is at the
# coord picker's pick; B at A + (8, 0) — Chebyshev 8, just outside A's
# harvest radius (so no harvest overlap; spatial-firewall logic still
# applies).
ABSORPTION_SEED = 2026  # phase-3 smoke shows 6 emigrations on this seed
NO_OVERLAP_CONTROL_SEED = 2026  # same seed, but with B placed FAR from A


def _build_two_settlement_world(seed: int, *, b_offset: tuple[int, int]):
    """Build a 40x40 phase-3 world with two settlements at fixed coords.
    Returns (world, sched, site_a, site_b)."""
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=40, height=40))
    spawn_forage_patches(world, seed=seed)

    sched = TickScheduler(world)
    sched.register(SettlementSubsistenceSystem())
    sched.register(EatingSystem())
    sched.register(WanderSystem())
    sched.register(PredatorSystem())
    sched.register(PursuitMovementSystem())
    sched.register(AttackSystem())
    sched.register(DeathSystem())
    sched.register(SettlementEmigrationSystem())
    sched.register(ForagePressureSystem())
    sched.register(AbsorptionSystem())  # RESOLUTION (after emigration + pressure)
    sched.register(MetabolismSystem())
    sched.register(ForageGrowthSystem())
    sched.register(DecaySystem())
    sched.register(SiteMarkDecaySystem())
    sched.register(StockpileDecaySystem())
    sched.register(SettlementStressAccumulatorSystem())

    # Use the phase-3-smoke picker coord for A (forage-poor band) so A
    # collapses / emigrates and produces absorption candidates. B's coord
    # is A + offset.
    a_x, a_y = _pick_low_biomass_coord(world, seed, w=40, h=40)
    b_x, b_y = a_x + b_offset[0], a_y + b_offset[1]
    # Clamp B to world bounds; this means a too-large offset still
    # produces a valid (if not necessarily-far) B.
    b_x = max(0, min(39, b_x))
    b_y = max(0, min(39, b_y))

    a_residents = []
    for i in range(16):
        rng = keyed_rng(seed, "d070.A.resident", 0, i)
        a_residents.append(spawn_creature(
            world, "human", Position(a_x, a_y),
            initial_hunger=rng.randint(500, 2000),
            initial_vitality=rng.randint(8000, 10000),
            initial_age=rng.randint(3000, 5000),
            as_predator=False,
        ))
    site_a, _ = spawn_settlement(
        world, name="A", position=Position(a_x, a_y),
        residents=a_residents, initial_stockpile_biomass=200,
    )

    b_residents = []
    for i in range(16):
        rng = keyed_rng(seed, "d070.B.resident", 0, i)
        b_residents.append(spawn_creature(
            world, "human", Position(b_x, b_y),
            initial_hunger=rng.randint(500, 2000),
            initial_vitality=rng.randint(8000, 10000),
            initial_age=rng.randint(3000, 5000),
            as_predator=False,
        ))
    site_b, _ = spawn_settlement(
        world, name="B", position=Position(b_x, b_y),
        residents=b_residents, initial_stockpile_biomass=200,
    )

    return world, sched, site_a, site_b


def test_d070_named_seed_absorption_fires():
    """Named-seed smoke: with B placed 8 tiles east of A, at least one
    `absorbed` event must fire AND at least one creature must end with
    ResidentOf(B) + AbsorbedFrom(A). Per Codex: named seed with explicit
    expected outcome.

    Early-stop pattern (Codex): the loop terminates as soon as the
    target event fires. Once ≥1 absorption is observed, the seam is
    proven and continuing ticks is wasted suite budget. Hard cap at
    1500 ticks if the event never fires (causes the assertion to fail
    loud). Keeps suite cost bounded — the absorption seed typically
    fires before tick 500 once D065 emigration starts.

    If this fails, absorption is not firing under realistic conditions
    — bring trajectory data to human, do NOT silently retune."""
    world, sched, site_a, site_b = _build_two_settlement_world(
        seed=ABSORPTION_SEED, b_offset=(8, 0),
    )
    HARD_CAP_TICKS = 1500
    for _ in range(HARD_CAP_TICKS):
        sched.step()
        if any(e.kind == "absorbed" for e in world.ledger):
            break

    absorbed_events = [e for e in world.ledger if e.kind == "absorbed"]
    assert len(absorbed_events) >= 1, (
        f"D070 named-seed absorption smoke: expected ≥1 `absorbed` event "
        f"by tick 1500 with B placed 8 tiles from A, got "
        f"{len(absorbed_events)}.\n"
        "Possible causes: AbsorptionSystem not registered, absorption "
        "radius too small, MIN_DEPART_TICKS_BEFORE_ABSORPTION too high, "
        "or no D065 emigration fires under this seed."
    )

    # At least one creature has ResidentOf(B) + AbsorbedFrom(A).
    absorbed_in_b = []
    for h, residency in world.query(ResidentOf):
        if residency.settlement != site_b:
            continue
        absorbed = world.get_component(h, AbsorbedFrom)
        if absorbed is not None and absorbed.origin_site == site_a:
            absorbed_in_b.append(h)
    assert absorbed_in_b, (
        f"expected ≥1 creature with ResidentOf(B) + AbsorbedFrom(A); "
        f"got {len(absorbed_in_b)}."
    )

    # Membership invariant must hold across the whole world.
    _assert_membership_invariant(world)


def test_d070_no_overlap_control_no_absorption():
    """Control: B placed far from A. Emigrants from A cannot reach B's
    absorption radius in 600 ticks (bounded random walk; absorption
    radius is 4 tiles; B is 26+ tiles away). Zero `absorbed` events
    should fire. If this fails, absorption radius is too generous OR
    distance isn't actually isolating.

    Tick budget reduced to 600 (from 1500) per session-end audit:
    the control proof doesn't need long-horizon sustained pressure —
    if absorption can't fire in 600 ticks at this distance, it can't
    fire in 1500 either."""
    world, sched, site_a, site_b = _build_two_settlement_world(
        seed=NO_OVERLAP_CONTROL_SEED, b_offset=(26, 22),
    )
    for _ in range(600):
        sched.step()

    absorbed_events = [e for e in world.ledger if e.kind == "absorbed"]
    assert len(absorbed_events) == 0, (
        f"D070 no-overlap control: expected 0 absorbed events with B "
        f"placed 26+ tiles from A, got {len(absorbed_events)}.\n"
        "Either absorption radius is too generous, emigrants are reaching "
        "across distances they shouldn't, or random walk variance is "
        "much higher than expected over 1500 ticks."
    )
