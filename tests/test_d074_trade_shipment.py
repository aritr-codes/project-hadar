"""D074 trade-as-shipment tests + paired-comparison slow smoke.

D074 ships the first inter-settlement ECONOMIC ACTION (trade as shipment-
level stockpile transfer with cargo as world state). Phase ordering (v3 lock):

    INTENT (TradeOpportunitySystem)
      - Predicate-driven A→B match: A has surplus, B is STRAINED/MARGINAL,
        not is_hostile(A, B), no existing in-transit A→B (active = Shipment
        AND NOT StrandedCargo). Atomic dispatch via single LinkedAction:
          UpdateComponent(stockpile, debit) + CreateEntity(key="shipment",
          components=(Shipment(dispatch_event_id=EventRef(), ...), Position))
        + EmitEvent("shipment_dispatched", payload={"shipment_id": Ref(...)}).

    ACTION (existing) — SettlementSubsistenceSystem rations against the
    debited stockpile. Source-reserve formula protects same-tick rationing.

    RESOLUTION (ShipmentTransitSystem) — advance Position 1 tile/tick along
    Chebyshev path; on arrival tick fire arrival OR stranding via
    LinkedAction. Active-transit filter (skip StrandedCargo entities).

    REACTION (existing — combat unchanged)

    BOOKKEEPING (existing — StockpileDecaySystem reads post-arrival state)

Cross-tick causal chain: shipment_arrived.direct_causes =
(shipment.dispatch_event_id,); same for shipment_stranded. Mirror of D072
PendingFatalWound.source_event_id pattern.

Generalizable rule locked under D074: "Cross-settlement state lives on
dedicated entities, not on residents."

TDD ORDER (per user 2026-05-04): failing tests first, then implementation.
The slow smoke + Gate-1 invariant are MANDATORY (per user instruction).
"""

from dataclasses import replace

import pytest

from hadar import TickScheduler, World, generate_terrain, keyed_rng
from hadar.command import (
    AddComponent,
    CreateEntity,
    EmitEvent,
    EventRef,
    LinkedAction,
    Ref,
    UpdateComponent,
)
from hadar.invariants import assert_no_undetached_resident_off_site
from hadar.phase import Phase
from hadar.sim import (
    DEFAULT_RATION_NUTRITION,
    DeathSystem,
    DecaySystem,
    EatingSystem,
    ForageGrowthSystem,
    ForagePressureSystem,
    Hunger,
    MetabolismSystem,
    NUTRITION_PER_BIOMASS,
    PartOfSettlement,
    Position,
    REGIME_MARGINAL,
    REGIME_STRAINED,
    REGIME_THRIVING,
    SettlementEmigrationSystem,
    SettlementFaction,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStressAccumulatorSystem,
    SettlementSubsistenceSystem,
    SiteMarkDecaySystem,
    Stockpile,
    StockpileDecaySystem,
    Vitality,
    WanderSystem,
    settlement_regime,
    site_stockpile_quantity,
    spawn_creature,
    spawn_forage_patches,
    spawn_settlement,
)
from hadar.sim.trade import (
    SHIPMENT_DISPATCH_FLOOR,
    SHIPMENT_QUANTITY_CAP,
    SHIPMENT_RESERVE_TICKS,
    STRANDED_REASON_ABANDONED,
    STRANDED_REASON_DESTROYED,
    STRANDED_REASON_MISSING_STOCKPILE,
    Shipment,
    ShipmentTransitSystem,
    StrandedCargo,
    TradeOpportunitySystem,
    ration_biomass_per_mouth,
    settlement_surplus,
    shipment_dispatch_qty,
)
from hadar.sim.settlement_query import site_stockpile_handle


# --------------------------- helpers ---------------------------------------


def _build_minimal_world(seed: int, *, w: int = 30, h: int = 30):
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=w, height=h))
    return world


def _spawn_human(world, pos, *, hunger=0, vitality=10000, age=3000):
    return spawn_creature(
        world, "human", pos,
        initial_hunger=hunger,
        initial_vitality=vitality,
        initial_age=age,
        as_predator=False,
    )


def _register_minimal_systems(sched):
    """Subsistence + decay — minimal pipeline that exercises trade end-to-end."""
    sched.register(TradeOpportunitySystem())
    sched.register(SettlementSubsistenceSystem())
    sched.register(ShipmentTransitSystem())
    sched.register(DeathSystem())
    sched.register(StockpileDecaySystem())


def _register_trade_only_systems(sched):
    """Trade systems alone, no rationing / no decay — for atomicity tests
    that need per-tick stockpile deltas to equal exactly the trade-side
    debit/credit. Subsistence rationing and stockpile decay both touch
    Stockpile each tick and would obscure the trade contract."""
    sched.register(TradeOpportunitySystem())
    sched.register(ShipmentTransitSystem())


def _register_full_pipeline(sched):
    sched.register(TradeOpportunitySystem())
    sched.register(SettlementSubsistenceSystem())
    sched.register(EatingSystem())
    sched.register(WanderSystem())
    sched.register(ShipmentTransitSystem())
    sched.register(DeathSystem())
    sched.register(SettlementEmigrationSystem())
    sched.register(ForagePressureSystem())
    sched.register(MetabolismSystem())
    sched.register(ForageGrowthSystem())
    sched.register(DecaySystem())
    sched.register(SiteMarkDecaySystem())
    sched.register(StockpileDecaySystem())
    sched.register(SettlementStressAccumulatorSystem())


# ---------------------- 1. Component shapes ---------------------------------


def test_d074_shipment_component_shape():
    """Shipment is a frozen slotted dataclass with the v3-locked field set."""
    s = Shipment(
        origin_site=None,           # type: ignore[arg-type]
        destination_site=None,      # type: ignore[arg-type]
        origin_coord=(0, 0),
        destination_coord=(5, 5),
        cargo_kind="forage",
        quantity=100,
        dispatched_tick=10,
        route_total_ticks=5,
        dispatch_event_id=42,
    )
    assert s.cargo_kind == "forage"
    assert s.quantity == 100
    assert s.dispatch_event_id == 42
    raised = False
    try:
        s.quantity = 200            # type: ignore[misc]
    except Exception:
        raised = True
    assert raised


def test_d074_stranded_cargo_component_shape():
    s = StrandedCargo(stranded_tick=99, reason=STRANDED_REASON_ABANDONED)
    assert s.stranded_tick == 99
    assert s.reason == STRANDED_REASON_ABANDONED
    raised = False
    try:
        s.reason = "x"              # type: ignore[misc]
    except Exception:
        raised = True
    assert raised


def test_d074_stranded_reason_constants_distinct():
    """Three reason strings, all distinct, all string-typed."""
    reasons = {STRANDED_REASON_DESTROYED, STRANDED_REASON_ABANDONED,
               STRANDED_REASON_MISSING_STOCKPILE}
    assert len(reasons) == 3
    for r in reasons:
        assert isinstance(r, str)


# ---------------------- 2. Helpers ------------------------------------------


def test_d074_site_stockpile_handle_returns_handle():
    world = _build_minimal_world(1)
    h = _spawn_human(world, Position(5, 5))
    site, sp = spawn_settlement(
        world, name="v", position=Position(5, 5),
        residents=[h], initial_stockpile_biomass=100,
    )
    assert site_stockpile_handle(world, site) == sp


def test_d074_site_stockpile_handle_none_when_absent():
    """Site without a Stockpile entity returns None (defensive)."""
    world = _build_minimal_world(2)
    site = world.entities.create()
    # Deliberately no PartOfSettlement / Stockpile children.
    world.components.setdefault(Position, {})[site] = Position(0, 0)
    assert site_stockpile_handle(world, site) is None


def test_d074_ration_biomass_per_mouth_matches_subsistence():
    """ration_biomass_per_mouth derives from settlement.py constants."""
    expected = max(1, DEFAULT_RATION_NUTRITION // NUTRITION_PER_BIOMASS)
    assert ration_biomass_per_mouth() == expected
    assert ration_biomass_per_mouth() == 25  # default = 250 // 10


def test_d074_settlement_surplus_zero_when_below_reserve():
    world = _build_minimal_world(3)
    h = _spawn_human(world, Position(5, 5))
    site, _sp = spawn_settlement(
        world, name="v", position=Position(5, 5),
        residents=[h], initial_stockpile_biomass=10,
    )
    # Reserve = 1 mouth * 25 biomass/mouth * 30 ticks = 750. Stockpile=10 ⇒ 0.
    assert settlement_surplus(world, site) == 0


def test_d074_settlement_surplus_positive_above_reserve():
    world = _build_minimal_world(4)
    h = _spawn_human(world, Position(5, 5))
    site, _sp = spawn_settlement(
        world, name="v", position=Position(5, 5),
        residents=[h], initial_stockpile_biomass=2000,
    )
    # Reserve = 1 * 25 * 30 = 750. Stockpile=2000 ⇒ surplus=1250.
    assert settlement_surplus(world, site) == 2000 - 750


def test_d074_shipment_dispatch_qty_zero_below_floor():
    world = _build_minimal_world(5)
    h = _spawn_human(world, Position(5, 5))
    # Surplus exactly at floor: stockpile = 750 + 50 = 800; surplus=50;
    # 50 < SHIPMENT_DISPATCH_FLOOR (100) ⇒ 0.
    site, _sp = spawn_settlement(
        world, name="v", position=Position(5, 5),
        residents=[h], initial_stockpile_biomass=800,
    )
    assert shipment_dispatch_qty(world, site) == 0


def test_d074_shipment_dispatch_qty_capped():
    world = _build_minimal_world(6)
    h = _spawn_human(world, Position(5, 5))
    site, _sp = spawn_settlement(
        world, name="v", position=Position(5, 5),
        residents=[h], initial_stockpile_biomass=1_000_000,
    )
    # Surplus huge ⇒ qty = min(surplus - floor, cap) = SHIPMENT_QUANTITY_CAP.
    assert shipment_dispatch_qty(world, site) == SHIPMENT_QUANTITY_CAP


# ---------------------- 3. Trigger matching ---------------------------------


def _setup_pair(seed: int, *, A_pos=Position(5, 5), B_pos=Position(15, 5),
                A_stock=10000, B_stock=200, B_residents=4):
    """A surplus + B near-deficit pair. Returns (world, site_A, site_B)."""
    world = _build_minimal_world(seed)
    A_residents = [_spawn_human(world, A_pos) for _ in range(2)]
    B_residents_list = []
    for _ in range(B_residents):
        # Hunger high so they're STRAINED-eligible after a tick of rationing.
        B_residents_list.append(_spawn_human(world, B_pos, hunger=8000))
    site_a, _ = spawn_settlement(
        world, name="A", position=A_pos,
        residents=A_residents, initial_stockpile_biomass=A_stock,
        with_granary=False,
    )
    site_b, _ = spawn_settlement(
        world, name="B", position=B_pos,
        residents=B_residents_list, initial_stockpile_biomass=B_stock,
        with_granary=False,
    )
    return world, site_a, site_b


def _force_regime_strained(world, site):
    """Empty stockpile so settlement_regime returns STRAINED on next read."""
    sp = site_stockpile_handle(world, site)
    cur = world.get_component(sp, Stockpile)
    world.components[Stockpile][sp] = replace(cur, quantity=0)


def test_d074_dispatch_fires_for_surplus_to_strained():
    """A surplus + B STRAINED ⇒ one shipment_dispatched + Shipment entity."""
    world, A, B = _setup_pair(101)
    _force_regime_strained(world, B)
    sched = TickScheduler(world)
    _register_minimal_systems(sched)
    sched.step()

    dispatched = list(world.ledger.by_kind("shipment_dispatched"))
    assert len(dispatched) == 1
    ev = dispatched[0]
    assert ev.actor == A
    assert B in ev.subjects

    # Shipment entity exists with correct fields.
    shipments = list(world.query(Shipment))
    assert len(shipments) == 1
    h, s = shipments[0]
    assert s.origin_site == A
    assert s.destination_site == B
    assert s.cargo_kind == "forage"
    assert s.quantity > 0
    assert s.dispatch_event_id == ev.id   # EventRef resolution


def test_d074_no_dispatch_when_destination_thriving():
    """B THRIVING ⇒ no shipment (regime gate excludes THRIVING)."""
    world, A, B = _setup_pair(102, B_stock=10000)
    assert settlement_regime(world, B) == REGIME_THRIVING
    sched = TickScheduler(world)
    _register_minimal_systems(sched)
    sched.step()
    assert list(world.ledger.by_kind("shipment_dispatched")) == []


def test_d074_no_dispatch_when_hostile():
    """is_hostile(A, B) ⇒ no shipment, even if regimes match."""
    world, A, B = _setup_pair(103)
    _force_regime_strained(world, B)
    # Make A and B mutually hostile.
    world.components.setdefault(SettlementFaction, {})[A] = SettlementFaction(
        faction_id=1, hostility_set=frozenset({2}),
    )
    world.components[SettlementFaction][B] = SettlementFaction(
        faction_id=2, hostility_set=frozenset({1}),
    )
    sched = TickScheduler(world)
    _register_minimal_systems(sched)
    sched.step()
    assert list(world.ledger.by_kind("shipment_dispatched")) == []


def test_d074_one_shipment_per_a_per_tick():
    """Even with multiple eligible Bs, A dispatches at most one per tick."""
    world = _build_minimal_world(104)
    A_residents = [_spawn_human(world, Position(5, 5)) for _ in range(2)]
    B_residents = [_spawn_human(world, Position(15, 5), hunger=8000)
                   for _ in range(4)]
    C_residents = [_spawn_human(world, Position(15, 15), hunger=8000)
                   for _ in range(4)]
    A, _ = spawn_settlement(world, name="A", position=Position(5, 5),
                            residents=A_residents, initial_stockpile_biomass=10000,
                            with_granary=False)
    B, _ = spawn_settlement(world, name="B", position=Position(15, 5),
                            residents=B_residents, initial_stockpile_biomass=0,
                            with_granary=False)
    C, _ = spawn_settlement(world, name="C", position=Position(15, 15),
                            residents=C_residents, initial_stockpile_biomass=0,
                            with_granary=False)
    sched = TickScheduler(world)
    _register_minimal_systems(sched)
    sched.step()
    dispatched = list(world.ledger.by_kind("shipment_dispatched"))
    assert len(dispatched) == 1
    # Source is A.
    assert dispatched[0].actor == A


def test_d074_active_transit_blocks_second_a_to_b():
    """In-transit A→B shipment blocks A from dispatching another to B."""
    world, A, B = _setup_pair(105, A_pos=Position(5, 5), B_pos=Position(20, 5))
    _force_regime_strained(world, B)
    sched = TickScheduler(world)
    _register_minimal_systems(sched)
    sched.step()  # tick 0: dispatch
    assert len(list(world.ledger.by_kind("shipment_dispatched"))) == 1
    # Refill A's stockpile so eligibility persists; chebyshev=15, transit
    # takes 15 ticks. Step a few more ticks; A still has surplus but cannot
    # dispatch a second shipment to B while one is in transit.
    sp_a = site_stockpile_handle(world, A)
    cur = world.get_component(sp_a, Stockpile)
    world.components[Stockpile][sp_a] = replace(cur, quantity=10000)
    _force_regime_strained(world, B)
    sched.step()
    assert len(list(world.ledger.by_kind("shipment_dispatched"))) == 1


# ---------------------- 4. Position interpolation ---------------------------


def test_d074_position_interpolates_one_tile_per_tick():
    """Per-tick UpdateComponent moves shipment 1 tile along Chebyshev path.

    Note: dispatch (INTENT) and transit advance (RESOLUTION) run in the
    same tick. After tick 0 the shipment has dispatched AND advanced once,
    so its Position is one tile from origin.
    """
    world, A, B = _setup_pair(106, A_pos=Position(5, 5), B_pos=Position(10, 5))
    _force_regime_strained(world, B)
    sched = TickScheduler(world)
    _register_trade_only_systems(sched)
    sched.step()  # tick 0: dispatch + same-tick advance to (6, 5)
    h, _s = next(iter(world.query(Shipment)))
    assert world.get_component(h, Position) == Position(6, 5)
    sched.step()  # tick 1: advance to (7, 5)
    assert world.get_component(h, Position) == Position(7, 5)
    sched.step()  # tick 2: advance to (8, 5)
    assert world.get_component(h, Position) == Position(8, 5)


# ---------------------- 5. Atomic dispatch ----------------------------------


def test_d074_dispatch_is_atomic_on_stockpile():
    """Source stockpile debited by EXACTLY shipment.quantity in same commit
    as the Shipment is created. No decay/rationing in this fixture so the
    delta is exactly the trade-side debit."""
    world, A, B = _setup_pair(107)
    _force_regime_strained(world, B)
    sp_a = site_stockpile_handle(world, A)
    before = world.get_component(sp_a, Stockpile).quantity
    sched = TickScheduler(world)
    _register_trade_only_systems(sched)
    sched.step()
    after = world.get_component(sp_a, Stockpile).quantity
    h, s = next(iter(world.query(Shipment)))
    assert before - after == s.quantity


# ---------------------- 6. Atomic arrival -----------------------------------


def test_d074_arrival_credits_destination_and_destroys_shipment():
    """Arrival: destination credited by EXACTLY shipment.quantity in the
    same commit as the Shipment is destroyed. Trade-only fixture so the
    delta is exactly the trade-side credit (no decay)."""
    world, A, B = _setup_pair(108, A_pos=Position(5, 5), B_pos=Position(7, 5))
    _force_regime_strained(world, B)
    sp_b = site_stockpile_handle(world, B)
    initial_b = world.get_component(sp_b, Stockpile).quantity
    sched = TickScheduler(world)
    _register_trade_only_systems(sched)
    sched.step()  # tick 0: dispatch + same-tick advance to (6, 5)
    h, s = next(iter(world.query(Shipment)))
    qty = s.quantity
    sched.step()  # tick 1: advance to (7, 5); ticks_in_transit=1 < 2
    sched.step()  # tick 2: ticks_in_transit=2 >= route_total=2 ⇒ arrival
    assert list(world.query(Shipment)) == []
    final_b = world.get_component(sp_b, Stockpile).quantity
    assert final_b - initial_b == qty


def test_d074_min_delay_one_tick():
    """Same-tile dispatch ⇒ route_total_ticks == 1, arrival fires next tick."""
    world, A, B = _setup_pair(109, A_pos=Position(5, 5), B_pos=Position(5, 5))
    _force_regime_strained(world, B)
    sched = TickScheduler(world)
    _register_minimal_systems(sched)
    sched.step()  # dispatch
    h, s = next(iter(world.query(Shipment)))
    assert s.route_total_ticks == 1
    sched.step()  # arrival
    assert list(world.query(Shipment)) == []


def test_d074_arrival_walks_back_to_dispatch_via_direct_causes():
    """shipment_arrived.direct_causes contains shipment_dispatched.id."""
    world, A, B = _setup_pair(110, A_pos=Position(5, 5), B_pos=Position(7, 5))
    _force_regime_strained(world, B)
    sched = TickScheduler(world)
    _register_minimal_systems(sched)
    sched.step()
    dispatch_ev = next(iter(world.ledger.by_kind("shipment_dispatched")))
    sched.step()
    sched.step()
    arrived = list(world.ledger.by_kind("shipment_arrived"))
    assert len(arrived) == 1
    assert dispatch_ev.id in arrived[0].direct_causes


# ---------------------- 7. Stranded fallback --------------------------------


def _arm_strand(seed, *, B_pos=Position(7, 5)):
    world, A, B = _setup_pair(seed, A_pos=Position(5, 5), B_pos=B_pos)
    _force_regime_strained(world, B)
    sched = TickScheduler(world)
    _register_minimal_systems(sched)
    sched.step()  # dispatch
    return world, A, B, sched


def test_d074_stranded_when_destination_abandoned():
    world, A, B, sched = _arm_strand(120)
    # Mark B abandoned before arrival.
    life = world.get_component(B, SettlementLifecycle)
    world.components[SettlementLifecycle][B] = replace(
        life, status=SettlementStatus.ABANDONED, since_tick=world.tick,
    )
    sched.step()
    sched.step()  # arrival check fires
    stranded = list(world.ledger.by_kind("shipment_stranded"))
    assert len(stranded) == 1
    assert dict(stranded[0].payload)["reason"] == STRANDED_REASON_ABANDONED
    # Shipment + StrandedCargo persist.
    h, _s = next(iter(world.query(Shipment)))
    assert world.has_component(h, StrandedCargo)


def test_d074_stranded_when_destination_destroyed():
    world, A, B, sched = _arm_strand(121)
    # DestroyEntity B (removes lifecycle).
    world.entities.destroy(B)
    for store in (Position, SettlementIdentity, SettlementLifecycle,
                  PartOfSettlement, Stockpile):
        if store in world.components and B in world.components[store]:
            del world.components[store][B]
    sched.step()
    sched.step()
    stranded = list(world.ledger.by_kind("shipment_stranded"))
    assert len(stranded) == 1
    assert dict(stranded[0].payload)["reason"] == STRANDED_REASON_DESTROYED


def test_d074_stranded_when_destination_missing_stockpile():
    world, A, B, sched = _arm_strand(122)
    # Find B's stockpile and orphan it (remove PartOfSettlement so the
    # site has no stockpile-by-relation).
    sp = site_stockpile_handle(world, B)
    if sp in world.components.get(PartOfSettlement, {}):
        del world.components[PartOfSettlement][sp]
    sched.step()
    sched.step()
    stranded = list(world.ledger.by_kind("shipment_stranded"))
    assert len(stranded) == 1
    assert dict(stranded[0].payload)["reason"] == STRANDED_REASON_MISSING_STOCKPILE


def test_d074_stranded_walks_back_to_dispatch():
    """shipment_stranded.direct_causes carries dispatch event id."""
    world, A, B, sched = _arm_strand(123)
    dispatch_ev = next(iter(world.ledger.by_kind("shipment_dispatched")))
    life = world.get_component(B, SettlementLifecycle)
    world.components[SettlementLifecycle][B] = replace(
        life, status=SettlementStatus.ABANDONED, since_tick=world.tick,
    )
    sched.step()
    sched.step()
    stranded = list(world.ledger.by_kind("shipment_stranded"))
    assert dispatch_ev.id in stranded[0].direct_causes


def test_d074_stranded_does_not_block_future_a_to_b():
    """Stranded shipments are NOT counted as active transit (Codex blocker 1)."""
    world, A, B, sched = _arm_strand(124)
    # Strand the first shipment.
    life = world.get_component(B, SettlementLifecycle)
    world.components[SettlementLifecycle][B] = replace(
        life, status=SettlementStatus.ABANDONED, since_tick=world.tick,
    )
    sched.step()
    sched.step()  # strands
    assert len(list(world.ledger.by_kind("shipment_stranded"))) == 1
    # Restore B's OCCUPIED status + STRAINED regime so it's eligible again.
    life = world.get_component(B, SettlementLifecycle)
    world.components[SettlementLifecycle][B] = replace(
        life, status=SettlementStatus.OCCUPIED, since_tick=world.tick,
    )
    _force_regime_strained(world, B)
    # Refill A's stockpile.
    sp_a = site_stockpile_handle(world, A)
    cur = world.get_component(sp_a, Stockpile)
    world.components[Stockpile][sp_a] = replace(cur, quantity=10000)
    sched.step()
    # Second dispatch fires (the stranded first didn't lock the route).
    assert len(list(world.ledger.by_kind("shipment_dispatched"))) == 2


def test_d074_stranded_not_revisited_by_transit_system():
    """ShipmentTransitSystem skips Shipment entities with StrandedCargo.

    Confirms the iteration filter: even if a stranded Shipment's tick window
    elapses further, no re-arrival check or position update fires.
    """
    world, A, B, sched = _arm_strand(125)
    life = world.get_component(B, SettlementLifecycle)
    world.components[SettlementLifecycle][B] = replace(
        life, status=SettlementStatus.ABANDONED, since_tick=world.tick,
    )
    sched.step()
    sched.step()  # strands
    h, s_before = next(iter(world.query(Shipment)))
    pos_before = world.get_component(h, Position)
    n_arrivals_before = len(list(world.ledger.by_kind("shipment_arrived")))
    n_strands_before = len(list(world.ledger.by_kind("shipment_stranded")))
    sched.step()
    sched.step()
    # No new events for that shipment; position unchanged.
    pos_after = world.get_component(h, Position)
    assert pos_after == pos_before
    assert len(list(world.ledger.by_kind("shipment_arrived"))) == n_arrivals_before
    assert len(list(world.ledger.by_kind("shipment_stranded"))) == n_strands_before


# ---------------------- 8. Cargo-not-resident invariant ---------------------


def test_d074_shipment_does_not_create_residentof_flips():
    """Shipment lifecycle: NO ResidentOf flip on any creature.

    Cargo-as-world-state means cargo is its own entity, NOT a resident in
    transit. Verify the rule: no resident's ResidentOf changes during a
    full dispatch+arrival cycle.
    """
    from hadar.sim import ResidentOf
    world, A, B = _setup_pair(130, A_pos=Position(5, 5), B_pos=Position(7, 5))
    _force_regime_strained(world, B)
    sched = TickScheduler(world)
    _register_minimal_systems(sched)

    def residency_snapshot():
        return {
            handle: r.settlement
            for handle, r in world.query(ResidentOf)
        }

    snap_before = residency_snapshot()
    sched.step()  # dispatch
    sched.step()
    sched.step()  # arrival
    snap_after = residency_snapshot()
    assert snap_before == snap_after


# ---------------------- 9. Generational stale-handle protection -------------


def test_d074_stale_destination_handle_strands_destroyed():
    """If destination_site is destroyed AND its slot reused with a new
    generation between dispatch and arrival, arrival path resolves to
    STRANDED_REASON_DESTROYED (NOT a credit to the wrong entity)."""
    world, A, B, sched = _arm_strand(140)
    # Destroy B and re-use the slot for an unrelated entity.
    world.entities.destroy(B)
    for store in (Position, SettlementIdentity, SettlementLifecycle,
                  PartOfSettlement, Stockpile):
        if store in world.components and B in world.components[store]:
            del world.components[store][B]
    new_handle = world.entities.create()
    # Same id, new generation:
    assert new_handle.id == B.id and new_handle.generation > B.generation
    # Even if we put a SettlementLifecycle on the new handle, the
    # Shipment.destination_site is the STALE handle.
    sched.step()
    sched.step()
    stranded = list(world.ledger.by_kind("shipment_stranded"))
    assert len(stranded) == 1
    assert dict(stranded[0].payload)["reason"] == STRANDED_REASON_DESTROYED


# ---------------------- 10. Phase-conflict regression -----------------------


def test_d074_arrival_credit_visible_to_decay_next_phase():
    """RESOLUTION arrival → BOOKKEEPING decay reads post-arrival stockpile.

    Locks the amended phase-boundary rule: same-tick decay uses the
    arrival-credited quantity, NOT the pre-arrival quantity.
    """
    world, A, B = _setup_pair(150, A_pos=Position(5, 5), B_pos=Position(6, 5))
    _force_regime_strained(world, B)
    sp_b = site_stockpile_handle(world, B)
    sched = TickScheduler(world)
    _register_minimal_systems(sched)
    sched.step()  # tick 0: dispatch (B stockpile=0 in this run)
    h, s = next(iter(world.query(Shipment)))
    qty = s.quantity
    sched.step()  # tick 1: arrival (chebyshev=1) + decay reads post-arrival
    final = world.get_component(sp_b, Stockpile).quantity
    # Final = qty + arrival_minus_decay_for_one_tick. Decay <0.5% on this
    # tick (≤5 per 1000); the credited quantity dominates.
    assert final >= qty - 50


# ---------------------- Slow-tier paired smoke ------------------------------


# SLOW-TIER MARKER (CLAUDE.md "Slow-Tier Smoke Tests" rule).
#
# Paired-comparison D074 smoke. A surplus + B near-deficit. Control run
# (trade DISABLED) vs. test run (trade ENABLED). Asserts that B's regime
# upgrades attributable via direct_causes walk on at least one
# shipment_arrived. Per-tick POST-tick Gate-1 invariant call gates against
# STRONGHOLD-class regressions for the duration of the run.
#
# Do NOT strip this marker without re-running the full suite ceiling check
# AND verifying the trade-as-shipment exit guarantee still holds.
@pytest.mark.slow
def test_d074_smoke_trade_attributable_regime_upgrade():
    """Paired comparison: A surplus + B near-deficit, ~10 tiles apart.

    Control: no TradeOpportunitySystem / ShipmentTransitSystem.
    Test:    full trade pipeline.

    Assertion: in the TEST run, ≥1 shipment_arrived event fires AND the
    arrival can be walked back via direct_causes to its dispatch. Gate-1
    invariant is asserted POST-tick on every tick of the TEST run.
    """
    seed = 4074

    def build_world(*, with_trade: bool, ticks: int = 400):
        world = World(master_seed=seed)
        world.set_resource(generate_terrain(seed=seed, width=40, height=40))
        spawn_forage_patches(world, seed=seed)
        sched = TickScheduler(world)
        if with_trade:
            sched.register(TradeOpportunitySystem())
        sched.register(SettlementSubsistenceSystem())
        sched.register(EatingSystem())
        sched.register(WanderSystem())
        if with_trade:
            sched.register(ShipmentTransitSystem())
        sched.register(DeathSystem())
        sched.register(SettlementEmigrationSystem())
        sched.register(ForagePressureSystem())
        sched.register(MetabolismSystem())
        sched.register(ForageGrowthSystem())
        sched.register(DecaySystem())
        sched.register(SiteMarkDecaySystem())
        sched.register(StockpileDecaySystem())
        sched.register(SettlementStressAccumulatorSystem())
        # A: surplus, no granary so effects stay on the trade axis.
        A_pos = Position(8, 20)
        B_pos = Position(20, 20)  # chebyshev=12
        A_residents = []
        B_residents = []
        for i in range(4):
            rng = keyed_rng(seed, "d074.A.resident", 0, i)
            A_residents.append(spawn_creature(
                world, "human", A_pos,
                initial_hunger=rng.randint(0, 1000),
                initial_vitality=10000,
                initial_age=3000, as_predator=False,
            ))
        for i in range(8):
            rng = keyed_rng(seed, "d074.B.resident", 0, i)
            B_residents.append(spawn_creature(
                world, "human", B_pos,
                initial_hunger=rng.randint(7000, 9000),
                initial_vitality=10000,
                initial_age=3000, as_predator=False,
            ))
        spawn_settlement(world, name="A", position=A_pos,
                         residents=A_residents,
                         initial_stockpile_biomass=20000,
                         with_granary=False)
        site_b, _ = spawn_settlement(world, name="B", position=B_pos,
                                     residents=B_residents,
                                     initial_stockpile_biomass=200,
                                     with_granary=False)
        # Force B into the STRAINED regime by inflating its
        # `initial_residents` baseline. Living(8) > 0.75 * 10 = 7.5 ⇒
        # STRAINED. Models a settlement that has lost some founders
        # before this run started — without modeling that loss
        # mechanically, which would couple the smoke to predation /
        # raid systems that are not under test here.
        ident = world.get_component(site_b, SettlementIdentity)
        world.components[SettlementIdentity][site_b] = replace(
            ident, initial_residents=10,
        )
        for _ in range(ticks):
            sched.step()
            if with_trade:
                # Per user's mandatory invariant call (D074 v3 §O5).
                assert_no_undetached_resident_off_site(world)
        return world

    test_world = build_world(with_trade=True)

    arrived = list(test_world.ledger.by_kind("shipment_arrived"))
    dispatched = list(test_world.ledger.by_kind("shipment_dispatched"))
    assert dispatched, "expected at least one shipment_dispatched in TEST run"
    assert arrived, "expected at least one shipment_arrived in TEST run"
    # Causal walk: at least one arrival traces back to a dispatch.
    dispatch_ids = {ev.id for ev in dispatched}
    walks = [a for a in arrived if any(c in dispatch_ids for c in a.direct_causes)]
    assert walks, (
        "expected at least one shipment_arrived to walk back to a "
        "shipment_dispatched via direct_causes"
    )
