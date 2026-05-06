"""D079 diagnostic: observe what the D078 substrate produces on a
representative two-settlement world. Reports actual tick numbers for
dependency formation, first miss, impairment, abandonment.

Used to inform seed design BEFORE writing the harness classifier — same
discipline as smoke-trajectory tools before D079 design.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hadar import TickScheduler, World, generate_terrain
from hadar.sim import (
    AbsorptionSystem,
    DeathSystem,
    EatingSystem,
    Forage,
    FoundingSystem,
    ForageGrowthSystem,
    ForagePressureSystem,
    KIND_BROKEN,
    KIND_DUE_UNSATISFIED,
    KIND_ESTABLISHED,
    KIND_IMPAIRED,
    KIND_MISSED,
    KIND_RATIONING_FAILED,
    KIND_SATISFIED,
    MetabolismSystem,
    PartOfSettlement,
    Position,
    ResidentOf,
    SettlementEmigrationSystem,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStressAccumulatorSystem,
    SettlementSubsistenceSystem,
    ShipmentTransitSystem,
    SiteMarkDecaySystem,
    Stockpile,
    StockpileDecaySystem,
    SupplyDependency,
    SupplyDependencyEstablishmentSystem,
    SupplyDependencyEvaluationSystem,
    SupplyDependencyImpactSystem,
    TradeOpportunitySystem,
    spawn_creature,
    spawn_forage_patches,
    spawn_settlement,
    spawn_supply_dependency,
)


def _spawn_human(world, pos):
    return spawn_creature(
        world, "human", pos,
        initial_hunger=2000, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )


def _strip_forage_near(world, center: Position, radius: int) -> int:
    """Remove Forage component from any patch within Chebyshev radius
    of center. Returns count stripped."""
    to_strip = []
    for handle, _f, pos in world.query(Forage, Position):
        cx, cy = pos.x - center.x, pos.y - center.y
        if max(abs(cx), abs(cy)) <= radius:
            to_strip.append(handle)
    for h in to_strip:
        del world.components[Forage][h]
    return len(to_strip)


def register_phase4_economic_systems(sched):
    """Phase-3 cast minus predation/raid plus D074 trade and D078
    SupplyDependency."""
    # INTENT
    sched.register(TradeOpportunitySystem())
    sched.register(SupplyDependencyImpactSystem())
    # ACTION
    sched.register(SettlementSubsistenceSystem())
    sched.register(EatingSystem())
    # RESOLUTION
    sched.register(DeathSystem())
    sched.register(SettlementEmigrationSystem())
    sched.register(AbsorptionSystem())
    sched.register(FoundingSystem())
    sched.register(ForagePressureSystem())
    sched.register(ShipmentTransitSystem())
    sched.register(SupplyDependencyEvaluationSystem())
    sched.register(SupplyDependencyEstablishmentSystem())
    # BOOKKEEPING
    sched.register(MetabolismSystem())
    sched.register(ForageGrowthSystem())
    sched.register(SiteMarkDecaySystem())
    sched.register(StockpileDecaySystem())
    sched.register(SettlementStressAccumulatorSystem())


def build_dryup(seed: int, *, a_stockpile=12000, scenario_seed_dep=True,
                interval=30, min_required=500):
    """A=finite-stockpile source that DRAINS naturally. After 1-2
    dispatches A is dry; subsequent intervals go unsatisfied."""
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=30, height=30))
    spawn_forage_patches(world, seed=seed)

    a_pos = Position(5, 5)
    a_residents = [
        _spawn_human(world, Position(5 + dx, 5 + dy))
        for dx, dy in [(0, 0), (1, 0), (-1, 0)]
    ]
    site_a, _ = spawn_settlement(
        world, name="DEPOT", position=a_pos, residents=a_residents,
        initial_stockpile_biomass=a_stockpile, with_granary=True,
    )
    b_pos = Position(20, 20)
    b_residents = [
        _spawn_human(world, Position(20 + dx, 20 + dy))
        for dx, dy in [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)]
    ]
    site_b, _ = spawn_settlement(
        world, name="HAMLET", position=b_pos, residents=b_residents,
        initial_stockpile_biomass=200, with_granary=True,
    )
    a_strip = _strip_forage_near(world, a_pos, radius=6)
    b_strip = _strip_forage_near(world, b_pos, radius=6)
    print(f"Stripped forage: A={a_strip} B={b_strip}")

    if scenario_seed_dep:
        spawn_supply_dependency(
            world, source=site_a, sink=site_b,
            resource_kind="forage", interval=interval,
            minimum_required_amount=min_required,
        )
    return world, site_a, site_b


def build_hungry_hamlet(seed: int):
    """A=finite-stockpile source, B=sink with barren surroundings.
    Scenario-seed dep at tick 0. A drains via dispatch + ration → dep
    impairs → bridge attaches → B emigrates."""
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=30, height=30))
    spawn_forage_patches(world, seed=seed)

    # A: 3 residents, large stockpile, but local forage stripped so A
    # cannot replenish (drains via ration + dispatch).
    a_pos = Position(5, 5)
    a_residents = [
        _spawn_human(world, Position(5 + dx, 5 + dy))
        for dx, dy in [(0, 0), (1, 0), (-1, 0)]
    ]
    site_a, _ = spawn_settlement(
        world, name="DEPOT", position=a_pos,
        residents=a_residents,
        initial_stockpile_biomass=30000,
        with_granary=True,
    )

    # B: 5 residents, low stockpile, barren surroundings (no forage).
    b_pos = Position(20, 20)
    b_residents = [
        _spawn_human(world, Position(20 + dx, 20 + dy))
        for dx, dy in [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)]
    ]
    site_b, _ = spawn_settlement(
        world, name="HAMLET", position=b_pos,
        residents=b_residents,
        initial_stockpile_biomass=200,
        with_granary=True,
    )
    # Strip forage near both — A so it drains, B so it must depend.
    a_stripped = _strip_forage_near(world, a_pos, radius=6)
    b_stripped = _strip_forage_near(world, b_pos, radius=6)
    print(f"Stripped forage: A={a_stripped} patches, B={b_stripped} patches")

    # Scenario-seed dep with min_required ABOVE shipment cap (5000) so
    # every arrival registers as INSUFFICIENT — economic story: B's mouths
    # need more than A can spare per cycle. Dep impairs from sustained
    # under-delivery, NOT from absent shipments.
    spawn_supply_dependency(
        world, source=site_a, sink=site_b,
        resource_kind="forage", interval=30, minimum_required_amount=8000,
    )

    return world, site_a, site_b


def run_diagnostic(builder=build_hungry_hamlet, seed=4001, max_ticks=1500):
    world, A, B = builder(seed)
    sched = TickScheduler(world)
    register_phase4_economic_systems(sched)

    print(f"=== Diagnostic: builder={builder.__name__} seed={seed} max_ticks={max_ticks} ===")
    print(f"A=DEPOT handle={A}, B=HAMLET handle={B}")

    t = {
        "first_arrival": None, "runtime_dep": None,
        "first_due_unsat": None, "first_miss": None,
        "first_impaired": None, "first_broken": None,
        "first_emigration": None, "b_abandoned": None,
        "first_rationing_failed": None, "first_died": None,
    }
    counts = {"arrivals": 0, "misses": 0, "due_unsat": 0,
              "dispatched": 0, "rationing_failed": 0, "emigrations": 0}

    last_ledger_size = 0
    miss_ticks = []
    for step in range(max_ticks):
        sched.step()
        # Walk new events emitted this step
        all_events = world.ledger.all()
        for ev in all_events[last_ledger_size:]:
            if ev.kind == KIND_MISSED:
                miss_ticks.append(ev.tick)
            if ev.kind == "shipment_dispatched":
                counts["dispatched"] += 1
            elif ev.kind == "shipment_arrived":
                counts["arrivals"] += 1
                if t["first_arrival"] is None:
                    t["first_arrival"] = ev.tick
            elif ev.kind == KIND_ESTABLISHED:
                payload = dict(ev.payload or ())
                if not payload.get("scenario_seeded", False) and t["runtime_dep"] is None:
                    t["runtime_dep"] = ev.tick
            elif ev.kind == KIND_DUE_UNSATISFIED:
                counts["due_unsat"] += 1
                if t["first_due_unsat"] is None:
                    t["first_due_unsat"] = ev.tick
            elif ev.kind == KIND_MISSED:
                counts["misses"] += 1
                if t["first_miss"] is None:
                    t["first_miss"] = ev.tick
            elif ev.kind == KIND_IMPAIRED and t["first_impaired"] is None:
                t["first_impaired"] = ev.tick
            elif ev.kind == KIND_BROKEN and t["first_broken"] is None:
                t["first_broken"] = ev.tick
            elif ev.kind == "settlement_emigrant_departed":
                counts["emigrations"] += 1
                if t["first_emigration"] is None:
                    t["first_emigration"] = ev.tick
            elif ev.kind == KIND_RATIONING_FAILED:
                counts["rationing_failed"] += 1
                if t["first_rationing_failed"] is None:
                    t["first_rationing_failed"] = ev.tick
            elif ev.kind == "died" and t["first_died"] is None:
                t["first_died"] = ev.tick
            elif ev.kind == "settlement_abandoned":
                if ev.actor == B and t["b_abandoned"] is None:
                    t["b_abandoned"] = ev.tick
        last_ledger_size = len(all_events)

        # Trace dep state every 25 ticks
        if world.tick % 25 == 0 and world.tick > 0:
            for dh, dc in world.query(SupplyDependency):
                print(f"  [tick={world.tick}] dep status={dc.status} "
                      f"misses_so_far={len(miss_ticks)}")
                break

        life_b = world.get_component(B, SettlementLifecycle)
        if life_b is not None and life_b.status != SettlementStatus.OCCUPIED:
            break

    life_a = world.get_component(A, SettlementLifecycle)
    life_b = world.get_component(B, SettlementLifecycle)

    def stockpile_of(site):
        for h, part, sp in world.query(PartOfSettlement, Stockpile):
            if part.settlement == site:
                return sp.quantity
        return 0

    pop = lambda site: sum(1 for _h, r in world.query(ResidentOf) if r.settlement == site)

    print(f"\nFinal tick: {world.tick}")
    print(f"A.status={life_a.status.name if life_a else '?'} pop={pop(A)} stockpile={stockpile_of(A)}")
    print(f"B.status={life_b.status.name if life_b else '?'} pop={pop(B)} stockpile={stockpile_of(B)}")
    print()
    print("Tick timeline:")
    for k, v in t.items():
        print(f"  {k:<26}: {v}")
    print()
    print("Counts:", counts)

    deps = list(world.query(SupplyDependency))
    print(f"\nSupplyDependency entities: {len(deps)}")
    for h, dep in deps:
        print(f"  dep {h}: src={dep.source_settlement_id} sink={dep.sink_settlement_id} "
              f"status={dep.status} interval={dep.expected_interval_or_due_tick} "
              f"min={dep.minimum_required_amount}")

    # Dump all dep-related events
    for kind in (KIND_ESTABLISHED, KIND_SATISFIED, KIND_DUE_UNSATISFIED, KIND_MISSED, KIND_IMPAIRED, KIND_BROKEN):
        evs = world.ledger.by_kind(kind)
        print(f"  {kind}: {len(evs)} events at ticks={[e.tick for e in evs[:20]]}")

    # Walk: settlement_abandoned → emigrant_departed → impaired → missed → due_unsat
    if t["b_abandoned"] is not None:
        for ev in world.ledger.by_kind("settlement_abandoned"):
            if ev.actor == B:
                print(f"\nWalking from settlement_abandoned id={ev.id} tick={ev.tick}:")
                print(f"  direct_causes: {ev.direct_causes}")
                seen = set()
                def walk(eid, depth):
                    if depth > 8 or eid in seen:
                        return
                    seen.add(eid)
                    cev = world.ledger.get(eid)
                    print(f"    {' ' * (depth*2)}id={cev.id} kind={cev.kind} tick={cev.tick} dc={cev.direct_causes}")
                    for cid in cev.direct_causes:
                        walk(cid, depth + 1)
                for cid in ev.direct_causes:
                    walk(cid, 1)
                break

    return t, counts


if __name__ == "__main__":
    print("\n=== TEST 1: build_dryup seed=4002, A=12000, scenario dep min=500 interval=20 ===")
    run_diagnostic(builder=lambda s: build_dryup(s, a_stockpile=12000, interval=20, min_required=500),
                   seed=4002, max_ticks=1500)
    print("\n=== TEST 2: build_dryup seed=4003, A=28000, NO scenario dep (runtime) ===")
    run_diagnostic(builder=lambda s: build_dryup(s, a_stockpile=28000, scenario_seed_dep=False),
                   seed=4003, max_ticks=1500)
