"""D074 trade-as-shipment: components, constants, helpers, systems.

Phase ordering (v3 lock, derived from the 2026-05-03 phase-boundary
serialization rule):

    INTENT  — TradeOpportunitySystem matches surplus A → deficit B;
              dispatches a Shipment via single LinkedAction
              (Stockpile debit + CreateEntity(Shipment+Position) +
              EmitEvent("shipment_dispatched")).

    ACTION  — existing SettlementSubsistenceSystem rations against the
              already-debited source stockpile. Source-reserve formula
              protects same-tick rationing.

    RESOLUTION — ShipmentTransitSystem advances Position one tile per
              tick along the Chebyshev path. On arrival fires arrival
              OR stranding via LinkedAction. Active-transit filter
              (`Shipment AND NOT StrandedCargo`) gates iteration AND
              eligibility.

    REACTION — combat (D072) unchanged; no D074 wiring.

    BOOKKEEPING — existing StockpileDecaySystem reads phase-start
              state, which already reflects this tick's arrival credit.
              Phase-boundary serialization rule satisfied: only one
              EXISTING-Stockpile UPDATER per phase
              (TradeOpportunitySystem in INTENT,
               SettlementSubsistenceSystem in ACTION,
               ShipmentTransitSystem in RESOLUTION,
               StockpileDecaySystem in BOOKKEEPING).
              FoundingSystem's CreateEntity(Stockpile) in RESOLUTION is
              structurally exempt under the CreateEntity carve-out.

Generalizable rule locked under D074: **"Cross-settlement state lives
on dedicated entities, not on residents."** Shipment is the first
formal user; D072 RaidParticipant cohort is precedent. Future supply
lines / caravans / trade routes inherit. Answers the porter question
structurally: porters would be a CAPABILITY of the cargo entity, NOT
a `ResidentOf` exception.

Cross-tick causal chain (mirror of D072 PendingFatalWound):
    `Shipment.dispatch_event_id` captured via `EventRef()` resolution
    in component-field at dispatch. Read as raw int at arrival /
    stranding, passed into `direct_causes` so the ledger walks
    `shipment_arrived → shipment_dispatched` (and
    `shipment_stranded → shipment_dispatched`).

Module placement note (DECISIONS.md import-graph rule, 2026-05-04
D074-impl finding): trade-policy helpers (`settlement_surplus`,
`shipment_dispatch_qty`, `ration_biomass_per_mouth`) live HERE, not in
`settlement_query.py`, to break a `settlement_query.py ↔ trade.py`
cycle. `site_stockpile_handle` (a pure settlement-axis query that
does NOT need trade-policy thresholds) stays in `settlement_query.py`
under the D062 named-helper rule.
"""

from dataclasses import replace
from typing import Iterable

from ..command import (
    AddComponent,
    Command,
    CreateEntity,
    DestroyEntity,
    EmitEvent,
    EventRef,
    LinkedAction,
    Ref,
    UpdateComponent,
)
from ..entity import EntityHandle
from ..phase import Phase
from ..system import System, SystemContext
from .components import Hunger, Position, Shipment, StrandedCargo
from .raid import SettlementFaction, is_hostile
from .settlement import (
    DEFAULT_RATION_NUTRITION,
    NUTRITION_PER_BIOMASS,
    PartOfSettlement,
    ResidentOf,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    Stockpile,
)
from .settlement_query import (
    REGIME_MARGINAL,
    REGIME_STRAINED,
    mouths_to_feed,
    settlement_regime,
    site_stockpile_handle,
    site_stockpile_quantity,
)


# ----- Reason strings for StrandedCargo (D074 v1 lock) ----------------------

STRANDED_REASON_DESTROYED: str = "destination_destroyed"
STRANDED_REASON_ABANDONED: str = "destination_abandoned"
STRANDED_REASON_MISSING_STOCKPILE: str = "destination_missing_stockpile"

# Future v2 may add e.g. "in_flight_intercepted" (raid-on-shipment).


# ----- Trade-policy constants ----------------------------------------------

SHIPMENT_RESERVE_TICKS: int = 30
"""Number of rationing ticks A retains after dispatching a shipment.

Reserve (biomass units) = mouths_count * ration_biomass_per_mouth() *
SHIPMENT_RESERVE_TICKS. Protects same-tick ACTION rationing because
INTENT debit commits before ACTION reads.

NON-PROTECTION (documented):
- Same-tick REACTION fire-loss (D072 raid-burn): NOT protected.
  Acceptable because dispatching A while A is being raided same-tick is
  low-probability; if a smoke surfaces material starvation, follow-on
  D-decision tightens.
- Same-tick BOOKKEEPING decay: NOT protected. Per-tick decay is small
  (1‰ protected, 5‰ exposed); reserve absorbs this implicitly.
- Future-tick mouth growth: reserve is computed from CURRENT mouths_count
  at dispatch. If new mouths arrive (founding, absorption, reproduction)
  during the reserve window, the per-mouth share is smaller than nominal.
  v1 calibration assumes mouth count is stable enough across the window.
"""

SHIPMENT_DISPATCH_FLOOR: int = 100
"""Minimum surplus above the reserve before A is eligible to dispatch."""

SHIPMENT_QUANTITY_CAP: int = 5000
"""Per-shipment payload cap. Prevents one rich settlement from instantly
equalizing the world."""


# ----- Trade-policy helpers (live in trade.py to break import cycle) -------


def ration_biomass_per_mouth() -> int:
    """Per-mouth biomass cost matching SettlementSubsistenceSystem ration math.

    With defaults: max(1, 250 // 10) = 25 biomass per mouth per tick.
    Centralized so D074's reserve and the subsistence system stay in
    lockstep.
    """
    return max(1, DEFAULT_RATION_NUTRITION // NUTRITION_PER_BIOMASS)


def settlement_surplus(world, site: EntityHandle) -> int:
    """Stockpile quantity above the source-reserve. Returns 0 if below."""
    qty = site_stockpile_quantity(world, site)
    mouths = len(mouths_to_feed(world, site))
    reserve = mouths * ration_biomass_per_mouth() * SHIPMENT_RESERVE_TICKS
    return max(0, qty - reserve)


def shipment_dispatch_qty(world, site: EntityHandle) -> int:
    """How much A would ship if dispatching this tick.

    = min(surplus - SHIPMENT_DISPATCH_FLOOR, SHIPMENT_QUANTITY_CAP)
    Returns 0 if surplus < SHIPMENT_DISPATCH_FLOOR.
    """
    surplus = settlement_surplus(world, site)
    if surplus < SHIPMENT_DISPATCH_FLOOR:
        return 0
    return min(surplus - SHIPMENT_DISPATCH_FLOOR, SHIPMENT_QUANTITY_CAP)


# ----- Private helpers (mirror raid_system.py module-private pattern) -------


def _chebyshev(a: Position, b: Position) -> int:
    return max(abs(a.x - b.x), abs(a.y - b.y))


def _sign(d: int) -> int:
    return -1 if d < 0 else (1 if d > 0 else 0)


def _occupied_sites_with_position(world) -> list[tuple[EntityHandle, Position]]:
    out: list[tuple[EntityHandle, Position]] = []
    for site, lifecycle in world.query(SettlementLifecycle):
        if lifecycle.status != SettlementStatus.OCCUPIED:
            continue
        pos = world.get_component(site, Position)
        if pos is None:
            continue
        out.append((site, pos))
    out.sort(key=lambda t: (t[0].id, t[0].generation))
    return out


def _deficit_severity_rank(regime: str) -> int:
    """Higher rank = more severe deficit ⇒ priority recipient.

    MARGINAL > STRAINED. Other regimes return 0 (not eligible
    recipients; the eligibility filter excludes them upstream).
    """
    if regime == REGIME_MARGINAL:
        return 2
    if regime == REGIME_STRAINED:
        return 1
    return 0


# ----- INTENT: TradeOpportunitySystem ---------------------------------------


class TradeOpportunitySystem(System):
    """Predicate-driven trade opportunity matcher (D074).

    Per-tick scan of (A, B) settlement pairs. One shipment per A per
    tick. Active-transit eligibility filter excludes both in-transit
    AND stranded shipments from the "no existing A→B" check (Codex
    blocker fix: stranded shipments accumulate harmlessly but do NOT
    block future dispatches on the same route).
    """
    phase = Phase.INTENT
    reads = frozenset({
        SettlementIdentity, SettlementLifecycle, SettlementFaction,
        Position, Stockpile, PartOfSettlement,
        Hunger, ResidentOf,
        Shipment, StrandedCargo,
    })
    writes = frozenset({Stockpile})
    emits = frozenset({"shipment_dispatched"})
    consumes = frozenset()

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        world = ctx.world
        sites = _occupied_sites_with_position(world)
        out: list[Command] = []
        used_sources: set[EntityHandle] = set()

        # Active in-transit pairs: Shipment AND NOT StrandedCargo.
        active_pairs: set[tuple[EntityHandle, EntityHandle]] = set()
        for handle, shipment in world.query(Shipment):
            if world.has_component(handle, StrandedCargo):
                continue
            active_pairs.add((shipment.origin_site, shipment.destination_site))

        # Build deterministic candidate list.
        candidates: list[tuple[int, int, EntityHandle, EntityHandle, Position]] = []
        for A_handle, _A_pos in sites:
            qty = shipment_dispatch_qty(world, A_handle)
            if qty <= 0:
                continue
            for B_handle, B_pos in sites:
                if B_handle == A_handle:
                    continue
                if (A_handle, B_handle) in active_pairs:
                    continue
                if is_hostile(world, A_handle, B_handle):
                    continue
                regime = settlement_regime(world, B_handle)
                if regime not in (REGIME_STRAINED, REGIME_MARGINAL):
                    continue
                deficit_rank = _deficit_severity_rank(regime)
                candidates.append(
                    (qty, deficit_rank, A_handle, B_handle, B_pos)
                )

        # Sort: highest qty first, then highest deficit rank, then
        # deterministic tiebreak on handles.
        candidates.sort(
            key=lambda c: (
                -c[0], -c[1],
                c[2].id, c[2].generation,
                c[3].id, c[3].generation,
            )
        )

        for qty, _rank, A_handle, B_handle, B_pos in candidates:
            if A_handle in used_sources:
                continue
            stockpile_handle = site_stockpile_handle(world, A_handle)
            if stockpile_handle is None:
                continue  # defensive: occupied A should have a stockpile
            stockpile = world.get_component(stockpile_handle, Stockpile)
            A_pos = world.get_component(A_handle, Position)
            route_total = max(1, _chebyshev(A_pos, B_pos))

            out.append(LinkedAction(
                event=EmitEvent(
                    kind="shipment_dispatched",
                    actor=A_handle,
                    subjects=(B_handle,),
                    location=(A_pos.x, A_pos.y),
                    payload={
                        "shipment_id": Ref("shipment"),
                        "origin_site": A_handle,
                        "destination_site": B_handle,
                        "cargo_kind": "forage",
                        "quantity": qty,
                        "dispatched_tick": ctx.tick,
                        "route_total_ticks": route_total,
                    },
                ),
                mutations=(
                    UpdateComponent(
                        stockpile_handle,
                        replace(stockpile, quantity=stockpile.quantity - qty),
                    ),
                    CreateEntity(
                        key="shipment",
                        components=(
                            Shipment(
                                origin_site=A_handle,
                                destination_site=B_handle,
                                origin_coord=(A_pos.x, A_pos.y),
                                destination_coord=(B_pos.x, B_pos.y),
                                cargo_kind="forage",
                                quantity=qty,
                                dispatched_tick=ctx.tick,
                                route_total_ticks=route_total,
                                dispatch_event_id=EventRef(),
                            ),
                            Position(A_pos.x, A_pos.y),
                        ),
                    ),
                ),
            ))
            used_sources.add(A_handle)

        return out


# ----- RESOLUTION: ShipmentTransitSystem ------------------------------------


class ShipmentTransitSystem(System):
    """Advances active-transit Shipments (D074). Fires arrival OR
    stranding at endpoint. Active transit = Shipment AND NOT StrandedCargo.

    Phase: RESOLUTION (NOT BOOKKEEPING — see DECISIONS.md 2026-05-03
    "phase-boundary serialization rule"). Placing arrival in RESOLUTION
    means BOOKKEEPING's StockpileDecaySystem reads phase-start state
    that already reflects the arrival credit, so decay applies to the
    post-arrival quantity (no silent overwrite).
    """
    phase = Phase.RESOLUTION
    reads = frozenset({
        Shipment, Position, StrandedCargo,
        SettlementIdentity, SettlementLifecycle, PartOfSettlement, Stockpile,
    })
    writes = frozenset({Position, Stockpile, StrandedCargo})
    emits = frozenset({"shipment_arrived", "shipment_stranded"})
    consumes = frozenset()

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        world = ctx.world
        out: list[Command] = []

        # Iteration order: deterministic on shipment handle (id, generation).
        shipments = []
        for handle, shipment, pos in world.query(Shipment, Position):
            if world.has_component(handle, StrandedCargo):
                continue
            shipments.append((handle, shipment, pos))
        shipments.sort(key=lambda t: (t[0].id, t[0].generation))

        for handle, shipment, pos in shipments:
            ticks_in_transit = ctx.tick - shipment.dispatched_tick
            arrival_due = ticks_in_transit >= shipment.route_total_ticks

            if not arrival_due:
                next_x = pos.x + _sign(shipment.destination_coord[0] - pos.x)
                next_y = pos.y + _sign(shipment.destination_coord[1] - pos.y)
                if (next_x, next_y) != (pos.x, pos.y):
                    out.append(UpdateComponent(handle, Position(next_x, next_y)))
                continue

            destination_handle = shipment.destination_site
            lifecycle = world.get_component(destination_handle, SettlementLifecycle)
            site_alive = lifecycle is not None
            site_occupied = (
                site_alive and lifecycle.status == SettlementStatus.OCCUPIED
            )
            dest_stockpile_handle = (
                site_stockpile_handle(world, destination_handle)
                if site_occupied else None
            )

            if dest_stockpile_handle is None:
                if not site_alive:
                    reason = STRANDED_REASON_DESTROYED
                elif not site_occupied:
                    reason = STRANDED_REASON_ABANDONED
                else:
                    reason = STRANDED_REASON_MISSING_STOCKPILE
                out.append(LinkedAction(
                    event=EmitEvent(
                        kind="shipment_stranded",
                        actor=shipment.origin_site,
                        subjects=(shipment.destination_site,),
                        location=shipment.destination_coord,
                        direct_causes=(shipment.dispatch_event_id,),
                        payload={
                            "shipment_id": handle,
                            "origin_site": shipment.origin_site,
                            "destination_site": shipment.destination_site,
                            "cargo_kind": shipment.cargo_kind,
                            "quantity": shipment.quantity,
                            "stranded_tick": ctx.tick,
                            "reason": reason,
                        },
                    ),
                    mutations=(
                        AddComponent(
                            handle,
                            StrandedCargo(stranded_tick=ctx.tick, reason=reason),
                        ),
                        UpdateComponent(
                            handle, Position(*shipment.destination_coord),
                        ),
                    ),
                ))
                continue

            dest_stockpile = world.get_component(dest_stockpile_handle, Stockpile)
            out.append(LinkedAction(
                event=EmitEvent(
                    kind="shipment_arrived",
                    actor=shipment.origin_site,
                    subjects=(shipment.destination_site,),
                    location=shipment.destination_coord,
                    direct_causes=(shipment.dispatch_event_id,),
                    payload={
                        "shipment_id": handle,
                        "origin_site": shipment.origin_site,
                        "destination_site": shipment.destination_site,
                        "cargo_kind": shipment.cargo_kind,
                        "quantity": shipment.quantity,
                        "arrived_tick": ctx.tick,
                    },
                ),
                mutations=(
                    UpdateComponent(
                        dest_stockpile_handle,
                        replace(
                            dest_stockpile,
                            quantity=dest_stockpile.quantity + shipment.quantity,
                        ),
                    ),
                    DestroyEntity(handle),
                ),
            ))

        return out
