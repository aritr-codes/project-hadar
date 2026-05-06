"""D078 SupplyDependency v1: cross-settlement standing economic dependency.

The substrate prerequisite from D076 for the phase-4 exit criterion. v1 ships:

- `SupplyDependency` standing entity (source/sink settlement pair + resource kind
  + interval + min_required + status + direct_causes).
- `PendingSupplyPressureCause` bridge component on `SettlementSite` (sink) — fourth
  formal user of the bridge-pattern lock (D072/D075/D077/D078).
- 7 new events: `supply_dependency_established`, `supply_delivery_satisfied`,
  `supply_delivery_missed_or_insufficient`, `supply_dependency_impaired`,
  `supply_dependency_broken_or_ended`, `supply_dependency_due_unsatisfied`,
  `rationing_failed` (the last is emitted from `SettlementSubsistenceSystem`,
  not here).
- 3 new systems:
  - `SupplyDependencyEvaluationSystem` (RESOLUTION, after `ShipmentTransitSystem`)
    — owns the obligation clock per dep; fires the lifecycle events.
  - `SupplyDependencyImpactSystem` (INTENT, next-tick reader of impairment
    state) — owns the bridge end-to-end (attach/refresh/remove cleanup
    discipline).
  - `SupplyDependencyEstablishmentSystem` (RESOLUTION, after Evaluation) —
    runtime recognition: N=3 consecutive successful shipments on same
    (source, sink, resource_kind) tuple within RECOGNITION_WINDOW_TICKS
    creates a new dep + emits established.

Phase placement & no-Stockpile-write contention (D074 rule preserved):
  INTENT: TradeOpportunitySystem (existing Stockpile updater) +
          SupplyDependencyImpactSystem (does NOT write Stockpile).
  ACTION: SettlementSubsistenceSystem (existing Stockpile updater; D078
          modification reads PendingSupplyPressureCause).
  RESOLUTION: ShipmentTransitSystem (existing Stockpile updater) +
          SupplyDependencyEvaluationSystem +
          SupplyDependencyEstablishmentSystem (neither writes Stockpile;
          new SupplyDependency entities satisfy CreateEntity carve-out).
  BOOKKEEPING: StockpileDecaySystem (existing) + MetabolismSystem (D078
          modification reads ledger walker for hunger_critical wiring).

Cross-tick missed_or_insufficient lag (impl finding):
  The spec calls for due_unsatisfied and missed_or_insufficient in "the same
  LinkedAction via EventRef() seam". The current LinkedAction API supports
  exactly one event per LinkedAction; EventRef() resolves only to that one
  event's id. There is no in-batch sibling-event-id sentinel and same-phase
  systems read phase-start state, so a sibling event id cannot be read from
  the ledger at run() time. The pragmatic faithful-walk implementation:
  emit `supply_dependency_due_unsatisfied` at tick T (standalone), then emit
  `supply_delivery_missed_or_insufficient` at tick T+1 with
  `direct_causes=(due_unsatisfied_event_id,)` (cross-tick read). Walk depth-4
  is preserved structurally; the only consequence is the consecutive-miss
  counter ticks one tick after the due tick, and `IMPAIRMENT_THRESHOLD=3`
  thus latches at T + (3 * interval) + 1 instead of T + (3 * interval).
  Acceptable under D078 calibration; revisit only if D079 smokes show
  pathological pacing.

Cleanup discipline (PendingSupplyPressureCause lifecycle):
  Owned by `SupplyDependencyImpactSystem` end-to-end. Each tick for each
  OCCUPIED sink site:
    - attach if no bridge AND impairment exists,
    - refresh (overwrite) if bridge AND impairment exists (latest impaired_id),
    - remove if bridge AND no current impairment.
  Prevents stale-bridge false-positive walks. Generalizable rule (4):
  CURRENT-pressure bridges require per-tick cleanup (vs HISTORICAL-capture
  bridges like D077's PendingEmigrationCause which never need cleanup).
"""

from dataclasses import dataclass, replace
from typing import Iterable, Optional

from ..command import (
    AddComponent,
    Command,
    CreateEntity,
    EmitEvent,
    LinkedAction,
    Ref,
    RemoveComponent,
    UpdateComponent,
)
from ..entity import EntityHandle
from ..phase import Phase
from ..system import System, SystemContext
from .components import Shipment, StrandedCargo
from .settlement import (
    SettlementLifecycle,
    SettlementStatus,
)


# ----- Status enum strings --------------------------------------------------

STATUS_ACTIVE: str = "active"
STATUS_IMPAIRED: str = "impaired"
STATUS_BROKEN: str = "broken"
STATUS_ENDED: str = "ended"


# ----- Event kind constants -------------------------------------------------

KIND_ESTABLISHED: str = "supply_dependency_established"
KIND_SATISFIED: str = "supply_delivery_satisfied"
KIND_MISSED: str = "supply_delivery_missed_or_insufficient"
KIND_IMPAIRED: str = "supply_dependency_impaired"
KIND_BROKEN: str = "supply_dependency_broken_or_ended"
KIND_DUE_UNSATISFIED: str = "supply_dependency_due_unsatisfied"
KIND_RATIONING_FAILED: str = "rationing_failed"


# ----- Calibration parameters (Codex-locked v1 picks; see D078 Trigger C) ----

N_CONSECUTIVE_SUCCESSES: int = 3
RECOGNITION_WINDOW_TICKS: int = 200
IMPAIRMENT_THRESHOLD: int = 3
BREAK_TOLERANCE_TICKS: int = 100


# ----- Components -----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SupplyDependency:
    """A standing cross-settlement economic dependency (D078 v1).

    Fields locked at 7 per Pass B Q1 — re-opens D078 if extended (Trigger A).
    Field name `expected_interval_or_due_tick` carries INTERVAL semantics in
    v1: ticks between expected satisfactions. The next-due tick is computed
    at runtime from ledger walks (last satisfied OR due_unsatisfied tick +
    interval).

    `status` lifecycle: active → impaired → broken | ended (terminal). Reset
    `impaired → active` on satisfaction. `direct_causes` is the standard
    ledger field on the standing entity (mirror of how a Shipment carries
    `dispatch_event_id`); v1 leaves it empty since runtime recognition is
    ground truth (no pre-existing cause to point at) and scenario-seeded
    spawns are pre-tick-0 (no causal chain in scope yet).
    """
    source_settlement_id: EntityHandle
    sink_settlement_id: EntityHandle
    resource_kind: str
    expected_interval_or_due_tick: int
    minimum_required_amount: int
    status: str
    direct_causes: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class PendingSupplyPressureCause:
    """Bridge component on a SettlementSite (sink) carrying the most recent
    `supply_dependency_impaired` event id while the sink is under impairment
    pressure (D078).

    Two fields — narrow per D075's bridge-component-narrowness rule (fourth
    confirmation, after D072/D075/D077/D078). Distinct name from
    PendingFatalWound/PendingStarvationDeath/PendingEmigrationCause per D075's
    pattern-reuse-distinct-name rule.

    Lifecycle owner: `SupplyDependencyImpactSystem`. CURRENT-pressure
    semantics — refreshed each tick to the latest impaired event id;
    removed when impairment heals. Generalizable rule (4): cleanup
    discipline distinguishes CURRENT-pressure bridges from D077's
    HISTORICAL-capture bridges.

    Read by `SettlementSubsistenceSystem` (rationing_failed wiring) and
    `SettlementEmigrationSystem` (settlement_emigrant_departed wiring).
    """
    event_id: int           # most recent supply_dependency_impaired event id
    crossed_at_tick: int


# ----- Helpers --------------------------------------------------------------


def _most_recent_rationing_failed_event_id_affecting_resident_since(
    world, resident: EntityHandle, since_tick: int,
) -> Optional[int]:
    """Walk ledger for `rationing_failed` events whose payload's
    `affected_residents` tuple contains the resident handle, since `since_tick`.
    Returns the most recent event id, or None.

    Used by `MetabolismSystem` to wire `hunger_critical.direct_causes` per
    D078's wiring set. Walker pattern (second formal use after D072's
    `_resident_died_event_ids_since` and D077's
    `_emigrant_departed_event_ids_since`).
    """
    most_recent: Optional[int] = None
    for ev in world.ledger.by_kind(KIND_RATIONING_FAILED):
        if ev.tick < since_tick:
            continue
        for k, v in ev.payload:
            if k == "affected_residents":
                if resident in v:
                    if most_recent is None or ev.id > most_recent:
                        most_recent = ev.id
                break
    return most_recent


def _event_for_dep(ev, dep_handle: EntityHandle) -> bool:
    """True if event references this dep via subjects[0] OR payload['dep_id'].

    Scenario-seeded events set both (subjects + payload). Runtime-emergent
    `supply_dependency_established` cannot put dep_handle in subjects (no
    Ref resolution there), so it sets only payload['dep_id'] via Ref('dep').
    """
    if ev.subjects and ev.subjects[0] == dep_handle:
        return True
    for k, v in ev.payload:
        if k == "dep_id" and v == dep_handle:
            return True
    return False


def _last_milestone_tick_for_dep(
    world, dep_handle: EntityHandle, established_tick: int,
) -> int:
    """Tick of the most recent established / satisfied / due_unsatisfied event
    for this dep. Used to schedule the next due-tick check.
    """
    last = established_tick
    for kind in (KIND_ESTABLISHED, KIND_SATISFIED, KIND_DUE_UNSATISFIED):
        for ev in world.ledger.by_kind(kind):
            if _event_for_dep(ev, dep_handle):
                if ev.tick > last:
                    last = ev.tick
    return last


def _dep_established_tick(world, dep_handle: EntityHandle) -> int:
    """Tick the established event for this dep was emitted. Returns 0 if
    no established event found (defensive)."""
    for ev in world.ledger.by_kind(KIND_ESTABLISHED):
        if _event_for_dep(ev, dep_handle):
            return ev.tick
    return 0


def _last_satisfied_tick_for_dep(
    world, dep_handle: EntityHandle,
) -> int:
    """Tick of the most recent satisfied event for this dep, or -1 if never."""
    last = -1
    for ev in world.ledger.by_kind(KIND_SATISFIED):
        if _event_for_dep(ev, dep_handle):
            if ev.tick > last:
                last = ev.tick
    return last


def _consecutive_misses_for_dep_since(
    world, dep_handle: EntityHandle, since_tick: int,
) -> tuple[int, Optional[int]]:
    """Count missed_or_insufficient events for this dep emitted on or after
    since_tick. Returns (count, most_recent_event_id_or_None).
    """
    count = 0
    most_recent: Optional[int] = None
    for ev in world.ledger.by_kind(KIND_MISSED):
        if ev.tick < since_tick:
            continue
        if _event_for_dep(ev, dep_handle):
            count += 1
            if most_recent is None or ev.id > most_recent:
                most_recent = ev.id
    return count, most_recent


def _last_impaired_event_for_dep(
    world, dep_handle: EntityHandle,
) -> Optional[object]:
    last_ev = None
    for ev in world.ledger.by_kind(KIND_IMPAIRED):
        if _event_for_dep(ev, dep_handle):
            if last_ev is None or ev.id > last_ev.id:
                last_ev = ev
    return last_ev


def _last_due_unsat_without_paired_missed(
    world, dep_handle: EntityHandle,
) -> Optional[object]:
    """Most recent due_unsatisfied event for this dep that has NOT yet had a
    paired missed_or_insufficient event emitted (cross-tick lag bridge)."""
    paired_due_ids: set[int] = set()
    for ev in world.ledger.by_kind(KIND_MISSED):
        if _event_for_dep(ev, dep_handle):
            for cid in ev.direct_causes:
                paired_due_ids.add(cid)
    last_unpaired = None
    for ev in world.ledger.by_kind(KIND_DUE_UNSATISFIED):
        if _event_for_dep(ev, dep_handle):
            if ev.id in paired_due_ids:
                continue
            if last_unpaired is None or ev.id > last_unpaired.id:
                last_unpaired = ev
    return last_unpaired


def spawn_supply_dependency(
    world,
    *,
    source: EntityHandle,
    sink: EntityHandle,
    resource_kind: str,
    interval: int,
    minimum_required_amount: int,
) -> EntityHandle:
    """Init-time scenario-seeded supply dependency.

    Bypasses the mutation log (mirrors `spawn_settlement` / `spawn_creature`).
    Emits `supply_dependency_established` directly to the ledger with
    `direct_causes=()` (per Pass B Q2 — runtime recognition is ground truth;
    scenario seeds are pre-tick-0 so no causal chain in scope).

    Returns the dependency entity handle.
    """
    handle = world.entities.create()
    dep = SupplyDependency(
        source_settlement_id=source,
        sink_settlement_id=sink,
        resource_kind=resource_kind,
        expected_interval_or_due_tick=interval,
        minimum_required_amount=minimum_required_amount,
        status=STATUS_ACTIVE,
        direct_causes=(),
    )
    world.components.setdefault(SupplyDependency, {})[handle] = dep
    world.ledger.emit(
        tick=world.tick,
        phase=Phase.RESOLUTION,
        actor=source,
        kind=KIND_ESTABLISHED,
        subjects=(handle,),
        payload={
            "dep_id": handle,
            "source_site_id": source,
            "sink_site_id": sink,
            "resource_kind": resource_kind,
            "interval": interval,
            "minimum_required_amount": minimum_required_amount,
            "established_tick": world.tick,
            "scenario_seeded": True,
        },
    )
    return handle


# ----- RESOLUTION: SupplyDependencyEvaluationSystem -------------------------


class SupplyDependencyEvaluationSystem(System):
    """Per-tick obligation clock per dep (D078).

    Phase: RESOLUTION. Registered AFTER `ShipmentTransitSystem` so any
    arrivals it commits this tick are observable as Shipment components at
    phase start (ShipmentTransit destroys them at commit, but my run()
    reads phase-start state — Shipments still alive).

    Per dep (sorted handle order):
      Satisfied: this-tick arrival from source→sink with quantity ≥ min
        AND not stranded → emit satisfied; reset status to active if
        impaired; (no broken/ended reset — those are terminal).
      Due unsatisfied: ctx.tick ≥ last_milestone_tick + interval AND no
        satisfying arrival THIS tick AND no current due_unsat for this
        cycle → emit due_unsatisfied (standalone, direct_causes=()).
      Missed (cross-tick lag): a previous due_unsatisfied event for this
        dep that has not yet had a paired missed event → emit missed
        with direct_causes=(due_unsat.id,).
      Impairment: consecutive missed events since last
        established/satisfied ≥ IMPAIRMENT_THRESHOLD AND status==active →
        emit impaired with direct_causes=(most_recent_missed_id,); set
        status=impaired.
      Broken: status==impaired AND ctx.tick - last_impaired_tick ≥
        BREAK_TOLERANCE_TICKS → emit broken_or_ended; set status=broken.

    Reads `Shipment` components at phase start to detect satisfying
    arrivals — this works because same-phase systems read phase-start
    state, so even though `ShipmentTransitSystem` will destroy arriving
    Shipments at commit time, they are still present when this system's
    run() executes. Mirrors how `SettlementEmigrationSystem` and
    `AbsorptionSystem` coordinate within RESOLUTION via phase-start reads.
    """

    phase = Phase.RESOLUTION
    reads = frozenset({
        SupplyDependency,
        Shipment,
        StrandedCargo,
        SettlementLifecycle,
    })
    writes = frozenset({SupplyDependency})
    emits = frozenset({
        KIND_SATISFIED,
        KIND_MISSED,
        KIND_IMPAIRED,
        KIND_BROKEN,
        KIND_DUE_UNSATISFIED,
    })
    consumes = frozenset({"shipment_arrived"})

    def __init__(
        self,
        impairment_threshold: int = IMPAIRMENT_THRESHOLD,
        break_tolerance_ticks: int = BREAK_TOLERANCE_TICKS,
    ) -> None:
        self.impairment_threshold = impairment_threshold
        self.break_tolerance_ticks = break_tolerance_ticks

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []
        deps = list(ctx.world.query(SupplyDependency))
        deps.sort(key=lambda t: (t[0].id, t[0].generation))

        # Index Shipments by (origin, destination, cargo_kind) — phase-start
        # state, so this-tick-arriving shipments are still present.
        arriving_shipments: dict[
            tuple[EntityHandle, EntityHandle, str],
            list[tuple[EntityHandle, Shipment]],
        ] = {}
        for sh_handle, ship in ctx.world.query(Shipment):
            if ctx.world.has_component(sh_handle, StrandedCargo):
                continue
            ticks_in_transit = ctx.tick - ship.dispatched_tick
            if ticks_in_transit < ship.route_total_ticks:
                continue  # still in flight; doesn't arrive this tick
            key = (ship.origin_site, ship.destination_site, ship.cargo_kind)
            arriving_shipments.setdefault(key, []).append((sh_handle, ship))

        for dep_handle, dep in deps:
            if dep.status in (STATUS_BROKEN, STATUS_ENDED):
                continue

            key = (
                dep.source_settlement_id,
                dep.sink_settlement_id,
                dep.resource_kind,
            )
            arrivals = arriving_shipments.get(key, [])
            satisfying: list[tuple[EntityHandle, Shipment]] = [
                (h, s) for h, s in arrivals
                if s.quantity >= dep.minimum_required_amount
            ]

            est_tick = _dep_established_tick(ctx.world, dep_handle)
            last_milestone = _last_milestone_tick_for_dep(
                ctx.world, dep_handle, est_tick,
            )
            last_satisfied_tick = _last_satisfied_tick_for_dep(
                ctx.world, dep_handle,
            )
            count_floor = max(est_tick, last_satisfied_tick + 1) if last_satisfied_tick >= 0 else est_tick

            # --- Satisfied path ---
            if satisfying:
                _h0, ship0 = satisfying[0]
                new_status = STATUS_ACTIVE
                payload = {
                    "dep_id": dep_handle,
                    "source_site_id": dep.source_settlement_id,
                    "sink_site_id": dep.sink_settlement_id,
                    "resource_kind": dep.resource_kind,
                    "satisfied_tick": ctx.tick,
                    "quantity": ship0.quantity,
                }
                if dep.status != new_status:
                    out.append(LinkedAction(
                        event=EmitEvent(
                            kind=KIND_SATISFIED,
                            actor=dep.source_settlement_id,
                            subjects=(dep_handle,),
                            payload=payload,
                        ),
                        mutations=(
                            UpdateComponent(
                                dep_handle,
                                replace(dep, status=new_status),
                            ),
                        ),
                    ))
                else:
                    out.append(EmitEvent(
                        kind=KIND_SATISFIED,
                        actor=dep.source_settlement_id,
                        subjects=(dep_handle,),
                        payload=payload,
                    ))
                continue

            # --- Cross-tick missed lag ---
            unpaired_due = _last_due_unsat_without_paired_missed(
                ctx.world, dep_handle,
            )
            if unpaired_due is not None and unpaired_due.tick < ctx.tick:
                out.append(EmitEvent(
                    kind=KIND_MISSED,
                    actor=dep.source_settlement_id,
                    subjects=(dep_handle,),
                    direct_causes=(unpaired_due.id,),
                    payload={
                        "dep_id": dep_handle,
                        "source_site_id": dep.source_settlement_id,
                        "sink_site_id": dep.sink_settlement_id,
                        "resource_kind": dep.resource_kind,
                        "missed_tick": ctx.tick,
                        "shortfall_amount": dep.minimum_required_amount,
                    },
                ))
                # Don't continue — impairment / broken paths can still fire
                # this tick reading the just-emitted-here missed (it'll be
                # visible next tick, but consecutive count uses ledger walk
                # which excludes this-tick emits).

            # --- Due unsatisfied check ---
            if ctx.tick >= last_milestone + dep.expected_interval_or_due_tick:
                # No satisfying arrival this tick AND interval expired since
                # the last milestone. Emit due_unsatisfied.
                out.append(EmitEvent(
                    kind=KIND_DUE_UNSATISFIED,
                    actor=dep.source_settlement_id,
                    subjects=(dep_handle,),
                    payload={
                        "dep_id": dep_handle,
                        "source_site_id": dep.source_settlement_id,
                        "sink_site_id": dep.sink_settlement_id,
                        "resource_kind": dep.resource_kind,
                        "due_tick": ctx.tick,
                        "interval": dep.expected_interval_or_due_tick,
                    },
                ))

            # --- Impairment check ---
            count_misses, most_recent_missed = _consecutive_misses_for_dep_since(
                ctx.world, dep_handle, count_floor,
            )
            if (
                dep.status == STATUS_ACTIVE
                and count_misses >= self.impairment_threshold
                and most_recent_missed is not None
            ):
                out.append(LinkedAction(
                    event=EmitEvent(
                        kind=KIND_IMPAIRED,
                        actor=dep.source_settlement_id,
                        subjects=(dep_handle,),
                        direct_causes=(most_recent_missed,),
                        payload={
                            "dep_id": dep_handle,
                            "source_site_id": dep.source_settlement_id,
                            "sink_site_id": dep.sink_settlement_id,
                            "resource_kind": dep.resource_kind,
                            "impaired_tick": ctx.tick,
                            "miss_count": count_misses,
                        },
                    ),
                    mutations=(
                        UpdateComponent(
                            dep_handle,
                            replace(dep, status=STATUS_IMPAIRED),
                        ),
                    ),
                ))
                continue

            # --- Broken check ---
            if dep.status == STATUS_IMPAIRED:
                last_impaired = _last_impaired_event_for_dep(
                    ctx.world, dep_handle,
                )
                if (
                    last_impaired is not None
                    and ctx.tick - last_impaired.tick >= self.break_tolerance_ticks
                ):
                    out.append(LinkedAction(
                        event=EmitEvent(
                            kind=KIND_BROKEN,
                            actor=dep.source_settlement_id,
                            subjects=(dep_handle,),
                            direct_causes=(last_impaired.id,),
                            payload={
                                "dep_id": dep_handle,
                                "source_site_id": dep.source_settlement_id,
                                "sink_site_id": dep.sink_settlement_id,
                                "resource_kind": dep.resource_kind,
                                "ended_tick": ctx.tick,
                            },
                        ),
                        mutations=(
                            UpdateComponent(
                                dep_handle,
                                replace(dep, status=STATUS_BROKEN),
                            ),
                        ),
                    ))

        return out


# ----- INTENT: SupplyDependencyImpactSystem ---------------------------------


class SupplyDependencyImpactSystem(System):
    """Bridge owner per Pass B.5 Q4 (D078).

    Phase: INTENT. NEXT-TICK reader of impairment state — the
    SupplyDependencyEvaluationSystem updates dep status in RESOLUTION of
    tick T; this system runs in INTENT of tick T+1 and reflects T's
    impairment state on the sink site via PendingSupplyPressureCause.

    Single read seam for `SettlementSubsistenceSystem` and
    `SettlementEmigrationSystem`. Does NOT write `Stockpile`.

    Cleanup discipline (D078 generalizable rule (4)):
      Each tick for each OCCUPIED sink site:
        - attach if no bridge AND impairment exists,
        - refresh if bridge AND impairment exists (latest impaired_id),
        - remove if bridge AND no current impairment.
      Bridge always reflects CURRENT impairment state — no stale-bridge
      false-positive walks.
    """

    phase = Phase.INTENT
    reads = frozenset({
        SupplyDependency,
        SettlementLifecycle,
        PendingSupplyPressureCause,
    })
    writes = frozenset({PendingSupplyPressureCause})
    emits = frozenset()
    consumes = frozenset({KIND_IMPAIRED})

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []

        # Group impairments by sink: dep_handle -> (status, sink, last_impaired_event)
        impairment_by_sink: dict[EntityHandle, object] = {}
        deps = list(ctx.world.query(SupplyDependency))
        deps.sort(key=lambda t: (t[0].id, t[0].generation))
        for dep_handle, dep in deps:
            if dep.status not in (STATUS_IMPAIRED, STATUS_BROKEN):
                continue
            last_imp_ev = _last_impaired_event_for_dep(ctx.world, dep_handle)
            if last_imp_ev is None:
                continue
            existing = impairment_by_sink.get(dep.sink_settlement_id)
            if existing is None or last_imp_ev.id > existing.id:
                impairment_by_sink[dep.sink_settlement_id] = last_imp_ev

        # Walk all sites with SettlementLifecycle. For each OCCUPIED site,
        # apply attach/refresh/remove discipline.
        for site, life in ctx.world.query(SettlementLifecycle):
            if life.status != SettlementStatus.OCCUPIED:
                continue
            existing_bridge = ctx.world.get_component(
                site, PendingSupplyPressureCause,
            )
            current_impaired = impairment_by_sink.get(site)

            if current_impaired is not None:
                target = PendingSupplyPressureCause(
                    event_id=current_impaired.id,
                    crossed_at_tick=ctx.tick,
                )
                if existing_bridge is None:
                    out.append(AddComponent(site, target))
                elif existing_bridge.event_id != target.event_id:
                    out.append(UpdateComponent(site, target))
            else:
                if existing_bridge is not None:
                    out.append(RemoveComponent(site, PendingSupplyPressureCause))

        return out


# ----- RESOLUTION: SupplyDependencyEstablishmentSystem ----------------------


class SupplyDependencyEstablishmentSystem(System):
    """Runtime recognition (D078, Pass B Q2(c)).

    Phase: RESOLUTION. Registered AFTER `SupplyDependencyEvaluationSystem`.
    Walks `shipment_arrived` events from the last RECOGNITION_WINDOW_TICKS
    ticks (excluding this-tick events because same-phase reads phase-start);
    if N consecutive successful arrivals on same (source, sink, resource_kind)
    tuple AND no existing active dep for that tuple: create new
    SupplyDependency via CreateEntity, emit `supply_dependency_established`
    with direct_causes=() (emergent recognition is ground truth).

    Default constructor params are the locked v1 picks per the D078 calibration
    in DECISIONS.md (Trigger C re-opens on change).
    """

    phase = Phase.RESOLUTION
    reads = frozenset({SupplyDependency})
    writes = frozenset()  # creates new entities; entity-level mutation
    emits = frozenset({KIND_ESTABLISHED})
    consumes = frozenset({"shipment_arrived"})

    def __init__(
        self,
        n_consecutive: int = N_CONSECUTIVE_SUCCESSES,
        recognition_window_ticks: int = RECOGNITION_WINDOW_TICKS,
        default_interval: int = 50,
        default_min_required: int = 1,
    ) -> None:
        self.n_consecutive = n_consecutive
        self.recognition_window_ticks = recognition_window_ticks
        self.default_interval = default_interval
        self.default_min_required = default_min_required

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []

        # Collect existing active deps' (source, sink, kind) tuples.
        existing_tuples: set = set()
        for _h, dep in ctx.world.query(SupplyDependency):
            if dep.status in (STATUS_BROKEN, STATUS_ENDED):
                continue
            existing_tuples.add((
                dep.source_settlement_id,
                dep.sink_settlement_id,
                dep.resource_kind,
            ))

        # Walk recent shipment_arrived events. Group by tuple, sorted by tick.
        window_floor = max(0, ctx.tick - self.recognition_window_ticks)
        arrivals_by_tuple: dict = {}
        for ev in ctx.world.ledger.by_kind("shipment_arrived"):
            if ev.tick < window_floor:
                continue
            payload = dict(ev.payload)
            origin = payload.get("origin_site")
            destination = payload.get("destination_site")
            cargo_kind = payload.get("cargo_kind")
            if origin is None or destination is None or cargo_kind is None:
                continue
            tup = (origin, destination, cargo_kind)
            arrivals_by_tuple.setdefault(tup, []).append(ev)

        # For each tuple, check N consecutive (= N total in window) arrivals.
        # Iterate in deterministic order.
        sorted_tuples = sorted(
            arrivals_by_tuple.keys(),
            key=lambda t: (
                t[0].id, t[0].generation,
                t[1].id, t[1].generation,
                t[2],
            ),
        )
        for tup in sorted_tuples:
            if tup in existing_tuples:
                continue
            evs = arrivals_by_tuple[tup]
            if len(evs) < self.n_consecutive:
                continue
            # Pick the N most recent (highest tick) arrivals.
            evs_sorted = sorted(evs, key=lambda e: e.id)
            recent = evs_sorted[-self.n_consecutive:]
            # Use min quantity in window as the floor for min_required.
            quantities = []
            for ev in recent:
                payload = dict(ev.payload)
                quantities.append(payload.get("quantity", 0))
            min_q = max(self.default_min_required, min(quantities) if quantities else 1)

            origin, destination, cargo_kind = tup
            new_dep = SupplyDependency(
                source_settlement_id=origin,
                sink_settlement_id=destination,
                resource_kind=cargo_kind,
                expected_interval_or_due_tick=self.default_interval,
                minimum_required_amount=min_q,
                status=STATUS_ACTIVE,
                direct_causes=(),
            )
            # Runtime-emergent: subjects can't carry Ref; downstream
            # walks check both subjects[0] AND payload['dep_id'] via
            # `_event_for_dep`. Ref('dep') in payload resolves at commit
            # to the just-created dep handle (D071 mutation-API seam).
            payload_emit = {
                "dep_id": Ref("dep"),
                "source_site_id": origin,
                "sink_site_id": destination,
                "resource_kind": cargo_kind,
                "interval": self.default_interval,
                "minimum_required_amount": min_q,
                "established_tick": ctx.tick,
                "scenario_seeded": False,
            }
            out.append(LinkedAction(
                event=EmitEvent(
                    kind=KIND_ESTABLISHED,
                    actor=origin,
                    subjects=(),
                    payload=payload_emit,
                ),
                mutations=(
                    CreateEntity(key="dep", components=(new_dep,)),
                ),
            ))
            existing_tuples.add(tup)

        return out
