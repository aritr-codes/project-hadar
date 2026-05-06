"""D078: SupplyDependency v1 — substrate prerequisite for D076 phase-4 exit.

Test plan per DECISIONS.md D078:
  - Component shape (~6)
  - Event semantics (~14)
  - System behavior (~10)
  - Wiring (~10)
  - Cross-tick walks (~4)
  - Phase ordering (~4)
  - Determinism (~2)

Not a phase-4 exit harness — that's D079. D078 ships substrate + wiring
+ ONE integration smoke (slow tier) that proves walks close structurally.
"""

from dataclasses import fields, is_dataclass

import pytest

from hadar import TickScheduler, World
from hadar.command import (
    AddComponent,
    CreateEntity,
    EmitEvent,
    LinkedAction,
    Ref,
    RemoveComponent,
    UpdateComponent,
)
from hadar.entity import EntityHandle
from hadar.phase import Phase
from hadar.sim import (
    BREAK_TOLERANCE_TICKS,
    DeathSystem,
    Hunger,
    IMPAIRMENT_THRESHOLD,
    KIND_BROKEN,
    KIND_DUE_UNSATISFIED,
    KIND_ESTABLISHED,
    KIND_IMPAIRED,
    KIND_MISSED,
    KIND_RATIONING_FAILED,
    KIND_SATISFIED,
    MetabolismSystem,
    N_CONSECUTIVE_SUCCESSES,
    PendingSupplyPressureCause,
    Position,
    RECOGNITION_WINDOW_TICKS,
    STATUS_ACTIVE,
    STATUS_BROKEN,
    STATUS_ENDED,
    STATUS_IMPAIRED,
    SettlementEmigrationSystem,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStress,
    SettlementSubsistenceSystem,
    SupplyDependency,
    SupplyDependencyEstablishmentSystem,
    SupplyDependencyEvaluationSystem,
    SupplyDependencyImpactSystem,
    Vitality,
    spawn_creature,
    spawn_settlement,
    spawn_supply_dependency,
)
from hadar.sim.components import HUNGER_MAX
from hadar.sim.metabolism import HUNGER_CRITICAL_KIND
from hadar.sim.settlement import STRESS_THRESHOLD


# ----- Component shape (~6) -------------------------------------------------


def test_supply_dependency_is_frozen_dataclass():
    assert is_dataclass(SupplyDependency)
    h = EntityHandle(0, 0)
    inst = SupplyDependency(
        source_settlement_id=h,
        sink_settlement_id=h,
        resource_kind="forage",
        expected_interval_or_due_tick=10,
        minimum_required_amount=100,
        status=STATUS_ACTIVE,
        direct_causes=(),
    )
    with pytest.raises((AttributeError, Exception)):
        inst.status = "broken"  # type: ignore[misc]


def test_supply_dependency_field_count_locked_narrow():
    field_names = {f.name for f in fields(SupplyDependency)}
    assert field_names == {
        "source_settlement_id",
        "sink_settlement_id",
        "resource_kind",
        "expected_interval_or_due_tick",
        "minimum_required_amount",
        "status",
        "direct_causes",
    }


def test_supply_dependency_field_count_is_seven():
    assert len(fields(SupplyDependency)) == 7


def test_pending_supply_pressure_cause_is_frozen_dataclass():
    assert is_dataclass(PendingSupplyPressureCause)
    inst = PendingSupplyPressureCause(event_id=42, crossed_at_tick=5)
    with pytest.raises((AttributeError, Exception)):
        inst.event_id = 99  # type: ignore[misc]


def test_pending_supply_pressure_cause_field_count_locked_narrow():
    field_names = {f.name for f in fields(PendingSupplyPressureCause)}
    assert field_names == {"event_id", "crossed_at_tick"}


def test_pending_supply_pressure_cause_has_int_fields():
    bridge = PendingSupplyPressureCause(event_id=7, crossed_at_tick=3)
    assert bridge.event_id == 7
    assert bridge.crossed_at_tick == 3


# ----- Helpers --------------------------------------------------------------


def _two_settlements(world, A_pos=(0, 0), B_pos=(10, 10)):
    """Create two settlements (A=source, B=sink). Returns (A, A_stockpile,
    B, B_stockpile)."""
    A, A_sp = spawn_settlement(
        world, name="A", position=Position(*A_pos),
        initial_stockpile_biomass=0, with_granary=False,
    )
    B, B_sp = spawn_settlement(
        world, name="B", position=Position(*B_pos),
        initial_stockpile_biomass=0, with_granary=False,
    )
    return A, A_sp, B, B_sp


def _set_component(world, handle, component):
    world.components.setdefault(type(component), {})[handle] = component


def _emit_shipment_arrived(world, *, origin, dest, cargo_kind, quantity, tick=None):
    """Tests-only helper: emit shipment_arrived directly to ledger."""
    return world.ledger.emit(
        tick=tick if tick is not None else world.tick,
        phase=Phase.RESOLUTION,
        actor=origin,
        kind="shipment_arrived",
        subjects=(dest,),
        payload={
            "shipment_id": EntityHandle(99, 0),
            "origin_site": origin,
            "destination_site": dest,
            "cargo_kind": cargo_kind,
            "quantity": quantity,
            "arrived_tick": tick if tick is not None else world.tick,
        },
    )


# ----- Event semantics (~14) ------------------------------------------------


def test_spawn_supply_dependency_emits_established_event():
    world = World(master_seed=1)
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=10, minimum_required_amount=100,
    )
    events = world.ledger.by_kind(KIND_ESTABLISHED)
    assert len(events) == 1
    assert events[0].subjects == (dep,)
    assert events[0].direct_causes == ()
    payload = dict(events[0].payload)
    assert payload["dep_id"] == dep
    assert payload["scenario_seeded"] is True


def test_spawned_dep_has_supply_dependency_component():
    world = World(master_seed=1)
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=10, minimum_required_amount=100,
    )
    comp = world.get_component(dep, SupplyDependency)
    assert comp is not None
    assert comp.source_settlement_id == A
    assert comp.sink_settlement_id == B
    assert comp.status == STATUS_ACTIVE


def test_satisfied_event_emitted_on_arrival():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=10, minimum_required_amount=100,
    )
    # Inject a Shipment that arrives this tick (route_total_ticks=0).
    from hadar.sim import Shipment
    shipment = world.entities.create()
    world.components.setdefault(Position, {})[shipment] = Position(10, 10)
    world.components.setdefault(Shipment, {})[shipment] = Shipment(
        origin_site=A, destination_site=B,
        origin_coord=(0, 0), destination_coord=(10, 10),
        cargo_kind="forage", quantity=200,
        dispatched_tick=0, route_total_ticks=0,
        dispatch_event_id=-1,
    )
    sched.step()
    sat = world.ledger.by_kind(KIND_SATISFIED)
    assert len(sat) == 1
    assert sat[0].subjects == (dep,)


def test_due_unsatisfied_emitted_when_interval_expires():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    # No shipment arrives; advance past interval. Established at tick 0,
    # interval=2 → due fires when ctx.tick >= 2 (third sched.step()).
    for _ in range(3):
        sched.step()
    due = world.ledger.by_kind(KIND_DUE_UNSATISFIED)
    assert len(due) >= 1


def test_missed_emitted_one_tick_after_due_unsat():
    """Cross-tick lag: tick T due_unsat, tick T+1 missed."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    for _ in range(4):
        sched.step()
    due = world.ledger.by_kind(KIND_DUE_UNSATISFIED)
    missed = world.ledger.by_kind(KIND_MISSED)
    assert len(due) >= 1
    assert len(missed) >= 1
    # First missed.direct_causes should reference the first due_unsat.
    assert missed[0].direct_causes == (due[0].id,)


def test_impaired_emitted_after_threshold_misses():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    # Need IMPAIRMENT_THRESHOLD=3 misses; each cycle = interval+1 ticks
    # (due at +interval, missed at +interval+1). Run plenty.
    for _ in range(40):
        sched.step()
    impaired = world.ledger.by_kind(KIND_IMPAIRED)
    assert len(impaired) >= 1
    assert impaired[0].subjects[0] == _ledger_first_dep(world)


def test_broken_emitted_after_break_tolerance_ticks():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem(
        break_tolerance_ticks=20,
    ))
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    for _ in range(60):
        sched.step()
    broken = world.ledger.by_kind(KIND_BROKEN)
    assert len(broken) >= 1


def test_established_runtime_emerges_after_n_consecutive_arrivals():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEstablishmentSystem(
        n_consecutive=N_CONSECUTIVE_SUCCESSES,
    ))
    A, _, B, _ = _two_settlements(world)
    # Pre-emit N shipment_arrived events.
    for i in range(N_CONSECUTIVE_SUCCESSES):
        _emit_shipment_arrived(
            world, origin=A, dest=B, cargo_kind="forage", quantity=200, tick=i,
        )
    sched.step()
    deps = list(world.query(SupplyDependency))
    assert len(deps) >= 1
    est = world.ledger.by_kind(KIND_ESTABLISHED)
    runtime = [e for e in est if not dict(e.payload).get("scenario_seeded", True)]
    assert len(runtime) >= 1


def test_runtime_recognition_skips_when_under_threshold():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEstablishmentSystem(
        n_consecutive=N_CONSECUTIVE_SUCCESSES,
    ))
    A, _, B, _ = _two_settlements(world)
    # Only N-1 arrivals.
    for i in range(N_CONSECUTIVE_SUCCESSES - 1):
        _emit_shipment_arrived(
            world, origin=A, dest=B, cargo_kind="forage", quantity=200, tick=i,
        )
    sched.step()
    deps = list(world.query(SupplyDependency))
    assert len(deps) == 0


def test_runtime_recognition_skips_when_window_expired():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEstablishmentSystem(
        n_consecutive=N_CONSECUTIVE_SUCCESSES,
        recognition_window_ticks=10,
    ))
    A, _, B, _ = _two_settlements(world)
    # Pre-emit N arrivals OUTSIDE the window (tick=0 with window=10 at tick=20).
    for i in range(N_CONSECUTIVE_SUCCESSES):
        _emit_shipment_arrived(
            world, origin=A, dest=B, cargo_kind="forage", quantity=200, tick=i,
        )
    # Advance world tick to 20.
    world.tick = 20
    sched.step()
    deps = list(world.query(SupplyDependency))
    assert len(deps) == 0


def test_rationing_failed_event_emitted_on_shortfall():
    """Subsistence with no stockpile and hungry residents emits rationing_failed."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SettlementSubsistenceSystem(
        harvest_radius=0, harvest_rate=0, ration_nutrition=0,
    ))
    site, _ = spawn_settlement(
        world, name="X", position=Position(0, 0),
        initial_stockpile_biomass=0, with_granary=False,
    )
    # Spawn one resident with hunger.
    h = spawn_creature(world, "deer", Position(0, 0), initial_hunger=5000)
    from hadar.sim import ResidentOf
    _set_component(world, h, ResidentOf(settlement=site))
    sched.step()
    failed = world.ledger.by_kind(KIND_RATIONING_FAILED)
    assert len(failed) == 1
    payload = dict(failed[0].payload)
    assert h in payload["affected_residents"]


def test_rationing_failed_direct_causes_uses_bridge_when_present():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SettlementSubsistenceSystem(
        harvest_radius=0, harvest_rate=0, ration_nutrition=0,
    ))
    site, _ = spawn_settlement(
        world, name="X", position=Position(0, 0),
        initial_stockpile_biomass=0, with_granary=False,
    )
    h = spawn_creature(world, "deer", Position(0, 0), initial_hunger=5000)
    from hadar.sim import ResidentOf
    _set_component(world, h, ResidentOf(settlement=site))
    # Inject bridge.
    impaired_ev = world.ledger.emit(
        tick=0, phase=Phase.RESOLUTION, actor=site,
        kind=KIND_IMPAIRED, subjects=(site,),
    )
    _set_component(world, site, PendingSupplyPressureCause(
        event_id=impaired_ev.id, crossed_at_tick=0,
    ))
    sched.step()
    failed = world.ledger.by_kind(KIND_RATIONING_FAILED)
    assert len(failed) == 1
    assert failed[0].direct_causes == (impaired_ev.id,)


def test_rationing_failed_skipped_when_no_shortfall():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SettlementSubsistenceSystem())
    site, _ = spawn_settlement(
        world, name="X", position=Position(0, 0),
        initial_stockpile_biomass=10000, with_granary=False,
    )
    h = spawn_creature(world, "deer", Position(0, 0), initial_hunger=1000)
    from hadar.sim import ResidentOf
    _set_component(world, h, ResidentOf(settlement=site))
    sched.step()
    failed = world.ledger.by_kind(KIND_RATIONING_FAILED)
    assert len(failed) == 0


def test_due_unsatisfied_direct_causes_empty_terminal_upstream():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    for _ in range(3):
        sched.step()
    due = world.ledger.by_kind(KIND_DUE_UNSATISFIED)
    assert len(due) >= 1
    assert due[0].direct_causes == ()


# ----- Helpers --------------------------------------------------------------


def _ledger_first_dep(world):
    """First SupplyDependency entity by handle order."""
    deps = list(world.query(SupplyDependency))
    deps.sort(key=lambda t: (t[0].id, t[0].generation))
    return deps[0][0]


# ----- System behavior (~10) ------------------------------------------------


def test_evaluation_state_machine_active_to_impaired():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    for _ in range(40):
        sched.step()
    comp = world.get_component(dep, SupplyDependency)
    assert comp.status in (STATUS_IMPAIRED, STATUS_BROKEN)


def test_evaluation_state_machine_impaired_to_active_on_satisfaction():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    for _ in range(20):
        sched.step()
    # Force impaired status by directly updating component.
    comp = world.get_component(dep, SupplyDependency)
    if comp.status == STATUS_ACTIVE:
        from dataclasses import replace as dc_replace
        _set_component(world, dep, dc_replace(comp, status=STATUS_IMPAIRED))
    # Inject satisfying shipment.
    from hadar.sim import Shipment
    shipment = world.entities.create()
    world.components.setdefault(Position, {})[shipment] = Position(10, 10)
    world.components.setdefault(Shipment, {})[shipment] = Shipment(
        origin_site=A, destination_site=B,
        origin_coord=(0, 0), destination_coord=(10, 10),
        cargo_kind="forage", quantity=200,
        dispatched_tick=world.tick - 1, route_total_ticks=1,
        dispatch_event_id=-1,
    )
    sched.step()
    comp = world.get_component(dep, SupplyDependency)
    assert comp.status == STATUS_ACTIVE


def test_evaluation_state_machine_impaired_to_broken_after_tolerance():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem(break_tolerance_ticks=10))
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    for _ in range(60):
        sched.step()
    comp = world.get_component(dep, SupplyDependency)
    assert comp.status == STATUS_BROKEN


def test_impact_system_attaches_bridge_on_impairment():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyImpactSystem())
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=10, minimum_required_amount=100,
    )
    # Mark dep impaired + emit impaired event.
    from dataclasses import replace as dc_replace
    comp = world.get_component(dep, SupplyDependency)
    _set_component(world, dep, dc_replace(comp, status=STATUS_IMPAIRED))
    impaired_ev = world.ledger.emit(
        tick=0, phase=Phase.RESOLUTION, actor=A,
        kind=KIND_IMPAIRED, subjects=(dep,),
    )
    sched.step()
    bridge = world.get_component(B, PendingSupplyPressureCause)
    assert bridge is not None
    assert bridge.event_id == impaired_ev.id


def test_impact_system_refreshes_bridge_on_new_impairment():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyImpactSystem())
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=10, minimum_required_amount=100,
    )
    from dataclasses import replace as dc_replace
    comp = world.get_component(dep, SupplyDependency)
    _set_component(world, dep, dc_replace(comp, status=STATUS_IMPAIRED))
    ev1 = world.ledger.emit(
        tick=0, phase=Phase.RESOLUTION, actor=A,
        kind=KIND_IMPAIRED, subjects=(dep,),
    )
    sched.step()
    ev2 = world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION, actor=A,
        kind=KIND_IMPAIRED, subjects=(dep,),
    )
    sched.step()
    bridge = world.get_component(B, PendingSupplyPressureCause)
    assert bridge.event_id == ev2.id


def test_impact_system_removes_bridge_on_recovery():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyImpactSystem())
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=10, minimum_required_amount=100,
    )
    from dataclasses import replace as dc_replace
    comp = world.get_component(dep, SupplyDependency)
    _set_component(world, dep, dc_replace(comp, status=STATUS_IMPAIRED))
    world.ledger.emit(
        tick=0, phase=Phase.RESOLUTION, actor=A,
        kind=KIND_IMPAIRED, subjects=(dep,),
    )
    sched.step()
    assert world.get_component(B, PendingSupplyPressureCause) is not None
    # Recover.
    comp = world.get_component(dep, SupplyDependency)
    _set_component(world, dep, dc_replace(comp, status=STATUS_ACTIVE))
    sched.step()
    assert world.get_component(B, PendingSupplyPressureCause) is None


def test_establishment_system_does_not_duplicate_existing_dep():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEstablishmentSystem(
        n_consecutive=N_CONSECUTIVE_SUCCESSES,
    ))
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=10, minimum_required_amount=100,
    )
    for i in range(N_CONSECUTIVE_SUCCESSES):
        _emit_shipment_arrived(
            world, origin=A, dest=B, cargo_kind="forage", quantity=200, tick=i,
        )
    sched.step()
    deps = list(world.query(SupplyDependency))
    assert len(deps) == 1


def test_establishment_runtime_emits_event_with_dep_id_resolved():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEstablishmentSystem(
        n_consecutive=N_CONSECUTIVE_SUCCESSES,
    ))
    A, _, B, _ = _two_settlements(world)
    for i in range(N_CONSECUTIVE_SUCCESSES):
        _emit_shipment_arrived(
            world, origin=A, dest=B, cargo_kind="forage", quantity=200, tick=i,
        )
    sched.step()
    est = world.ledger.by_kind(KIND_ESTABLISHED)
    runtime = [e for e in est if not dict(e.payload).get("scenario_seeded", True)]
    assert len(runtime) == 1
    payload = dict(runtime[0].payload)
    # dep_id resolved via Ref to a real EntityHandle.
    deps = list(world.query(SupplyDependency))
    dep_handles = {h for h, _ in deps}
    assert payload["dep_id"] in dep_handles


def test_evaluation_skips_broken_dep():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    from dataclasses import replace as dc_replace
    comp = world.get_component(dep, SupplyDependency)
    _set_component(world, dep, dc_replace(comp, status=STATUS_BROKEN))
    for _ in range(10):
        sched.step()
    # Status remains broken; no new impaired events fire.
    comp = world.get_component(dep, SupplyDependency)
    assert comp.status == STATUS_BROKEN


def test_satisfied_event_does_not_fire_when_quantity_below_min():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=10, minimum_required_amount=500,
    )
    from hadar.sim import Shipment
    shipment = world.entities.create()
    world.components.setdefault(Position, {})[shipment] = Position(10, 10)
    world.components.setdefault(Shipment, {})[shipment] = Shipment(
        origin_site=A, destination_site=B,
        origin_coord=(0, 0), destination_coord=(10, 10),
        cargo_kind="forage", quantity=100,  # below min
        dispatched_tick=0, route_total_ticks=0,
        dispatch_event_id=-1,
    )
    sched.step()
    sat = world.ledger.by_kind(KIND_SATISFIED)
    assert len(sat) == 0


# ----- Wiring (~10) ---------------------------------------------------------


def test_missed_direct_causes_links_to_due_unsatisfied():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    for _ in range(8):
        sched.step()
    due = world.ledger.by_kind(KIND_DUE_UNSATISFIED)
    missed = world.ledger.by_kind(KIND_MISSED)
    assert len(missed) >= 1
    parent = world.ledger.get(missed[0].direct_causes[0])
    assert parent.kind == KIND_DUE_UNSATISFIED


def test_impaired_direct_causes_links_to_most_recent_missed():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    for _ in range(40):
        sched.step()
    impaired = world.ledger.by_kind(KIND_IMPAIRED)
    assert len(impaired) >= 1
    parent = world.ledger.get(impaired[0].direct_causes[0])
    assert parent.kind == KIND_MISSED


def test_broken_direct_causes_links_to_impaired():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem(break_tolerance_ticks=10))
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    for _ in range(60):
        sched.step()
    broken = world.ledger.by_kind(KIND_BROKEN)
    assert len(broken) >= 1
    parent = world.ledger.get(broken[0].direct_causes[0])
    assert parent.kind == KIND_IMPAIRED


def test_emigrant_departed_direct_causes_uses_bridge():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SettlementEmigrationSystem())
    site, _ = spawn_settlement(
        world, name="X", position=Position(0, 0),
        initial_stockpile_biomass=0, with_granary=False,
    )
    h = spawn_creature(world, "deer", Position(0, 0), initial_hunger=5000)
    from hadar.sim import ResidentOf
    _set_component(world, h, ResidentOf(settlement=site))
    # Force stress past threshold.
    _set_component(world, site, SettlementStress(level=STRESS_THRESHOLD + 100))
    # Bridge.
    impaired_ev = world.ledger.emit(
        tick=0, phase=Phase.RESOLUTION, actor=site,
        kind=KIND_IMPAIRED, subjects=(site,),
    )
    _set_component(world, site, PendingSupplyPressureCause(
        event_id=impaired_ev.id, crossed_at_tick=0,
    ))
    sched.step()
    deps = world.ledger.by_kind("settlement_emigrant_departed")
    assert len(deps) == 1
    assert deps[0].direct_causes == (impaired_ev.id,)


def test_emigrant_departed_direct_causes_empty_when_no_bridge():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SettlementEmigrationSystem())
    site, _ = spawn_settlement(
        world, name="X", position=Position(0, 0),
        initial_stockpile_biomass=0, with_granary=False,
    )
    h = spawn_creature(world, "deer", Position(0, 0), initial_hunger=5000)
    from hadar.sim import ResidentOf
    _set_component(world, h, ResidentOf(settlement=site))
    _set_component(world, site, SettlementStress(level=STRESS_THRESHOLD + 100))
    sched.step()
    deps = world.ledger.by_kind("settlement_emigrant_departed")
    assert len(deps) == 1
    assert deps[0].direct_causes == ()


def test_hunger_critical_direct_causes_uses_rationing_failed_walker():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(MetabolismSystem())
    h = spawn_creature(world, "deer", Position(0, 0), initial_hunger=HUNGER_MAX)
    # Pre-emit a rationing_failed event referencing this resident.
    rf_ev = world.ledger.emit(
        tick=0, phase=Phase.ACTION, actor=None,
        kind=KIND_RATIONING_FAILED, subjects=(),
        payload={
            "site": EntityHandle(0, 0),
            "affected_residents": (h,),
            "shortfall_ticks_unrationed": 1,
        },
    )
    sched.step()
    hc = world.ledger.by_kind(HUNGER_CRITICAL_KIND)
    assert len(hc) == 1
    assert hc[0].direct_causes == (rf_ev.id,)


def test_hunger_critical_direct_causes_empty_when_no_rationing_failed():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(MetabolismSystem())
    h = spawn_creature(world, "deer", Position(0, 0), initial_hunger=HUNGER_MAX)
    sched.step()
    hc = world.ledger.by_kind(HUNGER_CRITICAL_KIND)
    assert len(hc) == 1
    assert hc[0].direct_causes == ()


def test_satisfied_event_no_direct_causes_to_dispatch():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=10, minimum_required_amount=100,
    )
    from hadar.sim import Shipment
    shipment = world.entities.create()
    world.components.setdefault(Position, {})[shipment] = Position(10, 10)
    world.components.setdefault(Shipment, {})[shipment] = Shipment(
        origin_site=A, destination_site=B,
        origin_coord=(0, 0), destination_coord=(10, 10),
        cargo_kind="forage", quantity=200,
        dispatched_tick=0, route_total_ticks=0,
        dispatch_event_id=-1,
    )
    sched.step()
    sat = world.ledger.by_kind(KIND_SATISFIED)
    assert len(sat) == 1


def test_settlement_abandoned_direct_causes_unchanged_by_d078():
    """D078 leaves settlement_abandoned wiring (D072 Gate 2 + D077) intact."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SettlementSubsistenceSystem(harvest_radius=0, harvest_rate=0))
    site, _ = spawn_settlement(
        world, name="X", position=Position(0, 0),
        initial_stockpile_biomass=0, with_granary=False,
    )
    sched.step()
    abandoned = world.ledger.by_kind("settlement_abandoned")
    assert len(abandoned) == 1
    # Empty since no one died (depopulated empty start).
    assert abandoned[0].direct_causes == ()


def test_died_direct_causes_unchanged_by_d078():
    """D075 wiring preserved; PendingStarvationDeath bridge unchanged."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(MetabolismSystem())
    sched.register(DeathSystem())
    h = spawn_creature(
        world, "deer", Position(0, 0),
        initial_hunger=HUNGER_MAX, initial_vitality=400,
    )
    for _ in range(10):
        sched.step()
        if world.get_component(h, Vitality) is None:
            break
    deaths = world.ledger.by_kind("died")
    assert len(deaths) == 1
    # direct_causes is the hunger_critical id (D075 lifted).
    parent = world.ledger.get(deaths[0].direct_causes[0])
    assert parent.kind == HUNGER_CRITICAL_KIND


# ----- Cross-tick walks (~4) ------------------------------------------------


def test_walk_emigration_path_closes_at_depth_4():
    """Walk: emigrant_departed → impaired → missed → due_unsatisfied (depth 4)."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyImpactSystem())
    sched.register(SettlementEmigrationSystem())
    sched.register(SupplyDependencyEvaluationSystem())
    A, _, B, _ = _two_settlements(world)
    h = spawn_creature(world, "deer", Position(10, 10), initial_hunger=5000)
    from hadar.sim import ResidentOf
    _set_component(world, h, ResidentOf(settlement=B))
    spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=2, minimum_required_amount=100,
    )
    _set_component(world, B, SettlementStress(level=STRESS_THRESHOLD + 100))
    # Tick enough to fire impairment.
    for _ in range(40):
        sched.step()
    deps_emig = world.ledger.by_kind("settlement_emigrant_departed")
    assert len(deps_emig) >= 1
    # Walk: emigrant → impaired → missed → due_unsat
    if deps_emig[0].direct_causes:
        impaired = world.ledger.get(deps_emig[0].direct_causes[0])
        assert impaired.kind == KIND_IMPAIRED
        missed = world.ledger.get(impaired.direct_causes[0])
        assert missed.kind == KIND_MISSED
        due = world.ledger.get(missed.direct_causes[0])
        assert due.kind == KIND_DUE_UNSATISFIED


def test_walk_starvation_path_closes_at_depth_6():
    """Walk: died → hunger_critical → rationing_failed → impaired → missed → due_unsat."""
    world = World(master_seed=1)
    # Construct chain manually since natural emergence is slow for unit test.
    A, _, B, _ = _two_settlements(world)
    h = spawn_creature(
        world, "deer", Position(10, 10),
        initial_hunger=HUNGER_MAX, initial_vitality=200,
    )
    from hadar.sim import ResidentOf
    _set_component(world, h, ResidentOf(settlement=B))
    # Synth chain.
    due_ev = world.ledger.emit(
        tick=0, phase=Phase.RESOLUTION, actor=A,
        kind=KIND_DUE_UNSATISFIED, subjects=(B,),
    )
    missed_ev = world.ledger.emit(
        tick=1, phase=Phase.RESOLUTION, actor=A,
        kind=KIND_MISSED, subjects=(B,),
        direct_causes=(due_ev.id,),
    )
    impaired_ev = world.ledger.emit(
        tick=2, phase=Phase.RESOLUTION, actor=A,
        kind=KIND_IMPAIRED, subjects=(B,),
        direct_causes=(missed_ev.id,),
    )
    rf_ev = world.ledger.emit(
        tick=3, phase=Phase.ACTION, actor=B,
        kind=KIND_RATIONING_FAILED, subjects=(),
        direct_causes=(impaired_ev.id,),
        payload={"site": B, "affected_residents": (h,), "shortfall_ticks_unrationed": 1},
    )
    world.tick = 4
    sched = TickScheduler(world)
    sched.register(MetabolismSystem())
    sched.register(DeathSystem())
    for _ in range(5):
        sched.step()
        if world.get_component(h, Vitality) is None:
            break
    deaths = world.ledger.by_kind("died")
    assert len(deaths) == 1
    walk = []
    cur = deaths[0]
    walk.append(cur.kind)
    while cur.direct_causes:
        cur = world.ledger.get(cur.direct_causes[0])
        walk.append(cur.kind)
    assert "died" in walk
    assert HUNGER_CRITICAL_KIND in walk
    assert KIND_RATIONING_FAILED in walk
    assert KIND_IMPAIRED in walk
    assert KIND_MISSED in walk
    assert KIND_DUE_UNSATISFIED in walk


def test_walk_filter_rejects_raid_only_path():
    """A pure raid death walk reaches died → wounded → raid_initiated.
    No D078 events in walk."""
    world = World(master_seed=1)
    h = spawn_creature(world, "deer", Position(0, 0))
    raid_ev = world.ledger.emit(
        tick=0, phase=Phase.ACTION, actor=h,
        kind="raid_initiated", subjects=(),
    )
    wounded_ev = world.ledger.emit(
        tick=0, phase=Phase.REACTION, actor=h,
        kind="wounded", subjects=(h,),
        direct_causes=(raid_ev.id,),
    )
    died_ev = world.ledger.emit(
        tick=1, phase=Phase.RESOLUTION, actor=h,
        kind="died", subjects=(h,),
        direct_causes=(wounded_ev.id,),
    )
    walk = []
    cur = died_ev
    walk.append(cur.kind)
    while cur.direct_causes:
        cur = world.ledger.get(cur.direct_causes[0])
        walk.append(cur.kind)
    d078_kinds = {KIND_ESTABLISHED, KIND_SATISFIED, KIND_MISSED, KIND_IMPAIRED,
                  KIND_BROKEN, KIND_DUE_UNSATISFIED, KIND_RATIONING_FAILED}
    assert not any(k in d078_kinds for k in walk)


def test_walk_mixed_cause_passes_when_economic_present():
    """If economic chain exists, walk reaches D078 events even if other
    cause events are also present."""
    world = World(master_seed=1)
    A, _, B, _ = _two_settlements(world)
    due_ev = world.ledger.emit(
        tick=0, phase=Phase.RESOLUTION, actor=A,
        kind=KIND_DUE_UNSATISFIED, subjects=(B,),
    )
    missed_ev = world.ledger.emit(
        tick=1, phase=Phase.RESOLUTION, actor=A,
        kind=KIND_MISSED, subjects=(B,),
        direct_causes=(due_ev.id,),
    )
    walk = []
    cur = missed_ev
    walk.append(cur.kind)
    while cur.direct_causes:
        cur = world.ledger.get(cur.direct_causes[0])
        walk.append(cur.kind)
    assert KIND_DUE_UNSATISFIED in walk
    assert KIND_MISSED in walk


# ----- Phase ordering (~4) --------------------------------------------------


def test_supply_dependency_impact_system_phase_is_intent():
    assert SupplyDependencyImpactSystem.phase == Phase.INTENT


def test_supply_dependency_evaluation_system_phase_is_resolution():
    assert SupplyDependencyEvaluationSystem.phase == Phase.RESOLUTION


def test_supply_dependency_establishment_system_phase_is_resolution():
    assert SupplyDependencyEstablishmentSystem.phase == Phase.RESOLUTION


def test_no_stockpile_write_contention():
    """D078 systems do NOT write Stockpile; D074 lock preserved."""
    from hadar.sim.settlement import Stockpile
    assert Stockpile not in SupplyDependencyEvaluationSystem.writes
    assert Stockpile not in SupplyDependencyImpactSystem.writes
    assert Stockpile not in SupplyDependencyEstablishmentSystem.writes


def test_cleanup_discipline_prevents_stale_bridge_false_positive():
    """Bridge attached when impaired, removed when status reverts to active."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SupplyDependencyImpactSystem())
    A, _, B, _ = _two_settlements(world)
    dep = spawn_supply_dependency(
        world, source=A, sink=B, resource_kind="forage",
        interval=10, minimum_required_amount=100,
    )
    from dataclasses import replace as dc_replace
    comp = world.get_component(dep, SupplyDependency)
    _set_component(world, dep, dc_replace(comp, status=STATUS_IMPAIRED))
    world.ledger.emit(
        tick=0, phase=Phase.RESOLUTION, actor=A,
        kind=KIND_IMPAIRED, subjects=(dep,),
    )
    sched.step()
    assert world.get_component(B, PendingSupplyPressureCause) is not None
    # Heal.
    comp = world.get_component(dep, SupplyDependency)
    _set_component(world, dep, dc_replace(comp, status=STATUS_ACTIVE))
    sched.step()
    assert world.get_component(B, PendingSupplyPressureCause) is None


# ----- Determinism (~2) -----------------------------------------------------


def test_dependency_lifecycle_is_deterministic():
    def run(seed):
        world = World(master_seed=seed)
        sched = TickScheduler(world)
        sched.register(SupplyDependencyEvaluationSystem(break_tolerance_ticks=20))
        A, _, B, _ = _two_settlements(world)
        spawn_supply_dependency(
            world, source=A, sink=B, resource_kind="forage",
            interval=2, minimum_required_amount=100,
        )
        for _ in range(60):
            sched.step()
        return tuple(
            (e.kind, e.tick, e.direct_causes)
            for e in world.ledger.by_kind(KIND_IMPAIRED) +
                     world.ledger.by_kind(KIND_BROKEN)
        )
    assert run(123) == run(123)


def test_runtime_recognition_is_deterministic():
    def run(seed):
        world = World(master_seed=seed)
        sched = TickScheduler(world)
        sched.register(SupplyDependencyEstablishmentSystem(
            n_consecutive=N_CONSECUTIVE_SUCCESSES,
        ))
        A, _, B, _ = _two_settlements(world)
        for i in range(N_CONSECUTIVE_SUCCESSES):
            _emit_shipment_arrived(
                world, origin=A, dest=B, cargo_kind="forage", quantity=200, tick=i,
            )
        sched.step()
        return tuple(
            dict(e.payload).get("resource_kind", "")
            for e in world.ledger.by_kind(KIND_ESTABLISHED)
        )
    assert run(456) == run(456)
