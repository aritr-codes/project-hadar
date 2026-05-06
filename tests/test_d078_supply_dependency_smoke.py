"""D078 integration smoke (slow tier, ≤30s budget).

Two settlements (A=source, B=sink). A runtime-recognized SupplyDependency
forms, then breaks under economic pressure (NOT raid). Confirms the
depth-4 emigration walk closes end-to-end:

    settlement_emigrant_departed
      → supply_dependency_impaired
      → supply_delivery_missed_or_insufficient
      → supply_dependency_due_unsatisfied

Pacing tradeoffs (calibrated for the 30-second budget per D078):
  - Small interval (3) so impairment hits in ~12 ticks after the last
    successful arrival.
  - BREAK_TOLERANCE_TICKS overridden to 30 (vs default 100) so broken
    fires inside the smoke horizon.
  - Stress accumulator forced past STRESS_THRESHOLD via direct write so
    the emigration condition trips deterministically without 100+ ticks
    of stress accumulation.

NOT a phase-4 exit harness — that's D079. This smoke proves the SUBSTRATE
+ WIRING produce a closed depth-4 walk under realistic system layering.
"""

import pytest

from hadar import TickScheduler, World
from hadar.phase import Phase
from hadar.sim import (
    KIND_DUE_UNSATISFIED,
    KIND_ESTABLISHED,
    KIND_IMPAIRED,
    KIND_MISSED,
    MetabolismSystem,
    PendingSupplyPressureCause,
    Position,
    ResidentOf,
    SettlementEmigrationSystem,
    SettlementStress,
    SettlementSubsistenceSystem,
    SupplyDependency,
    SupplyDependencyEstablishmentSystem,
    SupplyDependencyEvaluationSystem,
    SupplyDependencyImpactSystem,
    spawn_creature,
    spawn_settlement,
)
from hadar.sim.settlement import STRESS_THRESHOLD


def _set_component(world, handle, component):
    world.components.setdefault(type(component), {})[handle] = component


def _emit_shipment_arrived(world, *, origin, dest, cargo_kind, quantity, tick):
    return world.ledger.emit(
        tick=tick,
        phase=Phase.RESOLUTION,
        actor=origin,
        kind="shipment_arrived",
        subjects=(dest,),
        payload={
            "origin_site": origin,
            "destination_site": dest,
            "cargo_kind": cargo_kind,
            "quantity": quantity,
            "arrived_tick": tick,
        },
    )


@pytest.mark.slow
def test_d078_runtime_recognition_then_break_emigration_depth_4_walk():
    """End-to-end: runtime-recognized dep forms, breaks, emigration walk
    closes at depth 4."""
    world = World(master_seed=2026)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyImpactSystem())
    sched.register(SettlementSubsistenceSystem(
        harvest_radius=0, harvest_rate=0, ration_nutrition=0,
    ))
    sched.register(SettlementEmigrationSystem())
    sched.register(SupplyDependencyEvaluationSystem(
        break_tolerance_ticks=30,
    ))
    sched.register(SupplyDependencyEstablishmentSystem(
        n_consecutive=3,
        recognition_window_ticks=200,
        default_interval=3,
        default_min_required=100,
    ))

    A, _ = spawn_settlement(
        world, name="A", position=Position(0, 0),
        initial_stockpile_biomass=0, with_granary=False,
    )
    B, _ = spawn_settlement(
        world, name="B", position=Position(10, 10),
        initial_stockpile_biomass=0, with_granary=False,
    )
    # B has hungry residents to drive emigration once stress mounts.
    residents = []
    for i in range(3):
        h = spawn_creature(
            world, "deer", Position(10 + i, 10),
            initial_hunger=8000, initial_vitality=8000,
        )
        _set_component(world, h, ResidentOf(settlement=B))
        residents.append(h)
    # Pre-load 3 successful arrivals so SupplyDependencyEstablishmentSystem
    # recognizes the dep on the first sched.step.
    for i in range(3):
        _emit_shipment_arrived(
            world, origin=A, dest=B,
            cargo_kind="forage", quantity=200, tick=i,
        )
    world.tick = 4

    # Phase 1: tick once to fire runtime recognition.
    sched.step()
    deps = list(world.query(SupplyDependency))
    assert len(deps) == 1, "runtime recognition should create dep"
    dep_handle, dep = deps[0]
    assert dep.source_settlement_id == A
    assert dep.sink_settlement_id == B

    # Phase 2: no shipments arrive. Tick until impaired.
    for _ in range(40):
        sched.step()
        comp = world.get_component(dep_handle, SupplyDependency)
        if comp.status in ("impaired", "broken"):
            break

    impaired_evs = world.ledger.by_kind(KIND_IMPAIRED)
    assert len(impaired_evs) >= 1, "dep should impair under sustained miss"

    # Phase 3: force B's stress past threshold so emigration fires.
    _set_component(world, B, SettlementStress(level=STRESS_THRESHOLD + 100))

    # Tick once for ImpactSystem (INTENT, next tick) to attach bridge,
    # then once more for emigration to read it.
    pre_emigration_tick = world.tick
    for _ in range(5):
        sched.step()
        emigrations = world.ledger.by_kind("settlement_emigrant_departed")
        if emigrations:
            break

    emigrations = world.ledger.by_kind("settlement_emigrant_departed")
    assert len(emigrations) >= 1, "emigration should fire under stress"

    # Walk depth-4: emigrant_departed → impaired → missed → due_unsatisfied.
    emig = emigrations[0]
    assert emig.direct_causes, (
        "emigrant_departed must carry direct_causes via PendingSupplyPressureCause bridge"
    )
    impaired = world.ledger.get(emig.direct_causes[0])
    assert impaired.kind == KIND_IMPAIRED, (
        f"depth-1 hop should be supply_dependency_impaired, got {impaired.kind!r}"
    )
    assert impaired.direct_causes
    missed = world.ledger.get(impaired.direct_causes[0])
    assert missed.kind == KIND_MISSED, (
        f"depth-2 hop should be supply_delivery_missed_or_insufficient, got {missed.kind!r}"
    )
    assert missed.direct_causes
    due = world.ledger.get(missed.direct_causes[0])
    assert due.kind == KIND_DUE_UNSATISFIED, (
        f"depth-3 hop should be supply_dependency_due_unsatisfied, got {due.kind!r}"
    )
    assert due.direct_causes == (), (
        "due_unsatisfied is terminal upstream cause (Pass B.5 Q1)"
    )

    # Bonus: runtime-recognized established event present.
    est_runtime = [
        e for e in world.ledger.by_kind(KIND_ESTABLISHED)
        if not dict(e.payload).get("scenario_seeded", True)
    ]
    assert len(est_runtime) >= 1, "runtime recognition should have emitted established"
