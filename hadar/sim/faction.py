"""D080 Faction reputation v1: runtime hostility shifts via decaying grievances.

First runtime-mutable state on the D072 faction primitive. v1 ships:

- `FactionGrievance` relation entity (one per directed (source, target) pair).
  Source of truth for runtime faction hostility.
- `SettlementFaction.hostility_set` becomes a projected cache, rebuilt each
  tick by `FactionMemorySystem` from active grievance entities.
- `FactionMemorySystem` (RESOLUTION) — single writer for both component
  families. Reads prior-tick `raid_concluded` events from the ledger
  window (no private system state, ledger-window contract).
- 5 new event kinds (narrative/diagnostic only, NOT wired into D076/D078/
  D079 walks): `faction_grievance_added`, `faction_grievance_refreshed`,
  `faction_grievance_decayed`, `faction_grievance_resolved`,
  `faction_hostility_changed`.

Per-tick algorithm (locked Pass-3 amended ordering — see D080 generalizable
rule (1)):
  Step 1 — DECAY SWEEP on phase-start grievances. Decrement severity by
           GRIEVANCE_DECAY_PER_TICK; destroy at zero or non-OCCUPIED source.
  Step 2 — Process prior-tick `raid_concluded` events. Refresh existing
           grievance severity to GRIEVANCE_INITIAL_SEVERITY (overrides
           step 1's decay), or create new grievance. Planned-pair-map
           covers BOTH phase-start AND in-flight creates (locked
           amendment — see D080 generalizable rule (2)).
  Step 3 — PROJECT hostility_set per affected settlement from local plan
           (locked amendment — see D080 generalizable rule (3): no
           read-your-own-writes).
  Step 4 — Emit LinkedActions: creates, updates, destroys, hostility_set
           changes. Single batch.

Phase-lag contract (locked, two-tick observability across two phase
boundaries):
  T   BOOKKEEPING:  RaidReturnSystem emits raid_concluded
  T+1 RESOLUTION:   FactionMemorySystem reads ledger.by_tick(T)
                    Commits FactionGrievance + SettlementFaction updates
  T+2 INTENT:       TradeOpportunitySystem observes new hostility_set

Calibration (locked, Trigger C re-opens):
  GRIEVANCE_INITIAL_SEVERITY = 1000   (production default)
  GRIEVANCE_DECAY_PER_TICK   = 1      (production default)
  Lifetime without refresh: ~1000 ticks (~42 days at 1 tick/hour)

Constructor overrides for `initial_severity` and `decay_per_tick` are
permitted for tests/smokes only. Production default change re-opens
D080 Trigger C.

Out-of-scope (D080 v1):
  - No trade-as-positive-signal trigger.
  - No structure_destroyed / died(cause="raid") triggers (raid_concluded
    is the SOLE trigger; one raid = one political event, not N).
  - No permanent / immutable hostility (deferred to future D-decision).
  - No absorption / founding hostility inheritance (destination-dominant
    follows naturally from existing settlement_faction_for_creature).
  - faction_* events NOT wired into D076/D078/D079 causal walks.
"""

from dataclasses import dataclass, replace
from typing import Iterable, Optional

from ..command import (
    Command,
    CreateEntity,
    DestroyEntity,
    EmitEvent,
    LinkedAction,
    UpdateComponent,
)
from ..entity import EntityHandle
from ..phase import Phase
from ..system import System, SystemContext
from .raid import RaidCohort, SettlementFaction
from .settlement import SettlementLifecycle, SettlementStatus


# ----- Event-kind constants -------------------------------------------------

KIND_GRIEVANCE_ADDED: str = "faction_grievance_added"
KIND_GRIEVANCE_REFRESHED: str = "faction_grievance_refreshed"
KIND_GRIEVANCE_DECAYED: str = "faction_grievance_decayed"
KIND_GRIEVANCE_RESOLVED: str = "faction_grievance_resolved"
KIND_HOSTILITY_CHANGED: str = "faction_hostility_changed"


# ----- Calibration parameters (locked production defaults) ------------------

GRIEVANCE_INITIAL_SEVERITY: int = 1000
GRIEVANCE_DECAY_PER_TICK: int = 1

# Sentinel for init-time grievances (no source raid_concluded event id).
INIT_TIME_SOURCE_EVENT_ID: int = -1


# ----- Component ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FactionGrievance:
    """D080 — pair-keyed grievance entity. Source of truth for runtime
    faction hostility.

    Pair-keyed: one entity per directed (source_site, target_site) pair.
    Faction-level hostility (`SettlementFaction.hostility_set`) is the
    PROJECTION of `against_faction_id` values across all active grievances
    of source_site, computed each tick by `FactionMemorySystem`.

    All grievances decay (no permanent sentinel in v1). Init-time hostility
    migrates as decaying grievance with severity=GRIEVANCE_INITIAL_SEVERITY
    and last_source_event_id=INIT_TIME_SOURCE_EVENT_ID. Raid-driven
    grievances refresh severity back to INITIAL on each raid_concluded.

    Lifecycle:
      - Created at world init via spawn_settlement_faction or
        migrate_init_time_hostility_to_grievances.
      - Created at runtime by FactionMemorySystem on raid_concluded.
      - Refreshed by FactionMemorySystem when raid_concluded fires for
        the same directed pair.
      - Decayed by FactionMemorySystem each tick (severity -=
        GRIEVANCE_DECAY_PER_TICK).
      - Destroyed at severity <= 0 or when source_site is non-OCCUPIED.
        target_site non-OCCUPIED does NOT destroy (narrative memory:
        hatred for fallen-target's people persists; normal decay only).
    """
    source_site: EntityHandle
    target_site: EntityHandle
    against_faction_id: int
    severity: int
    last_source_event_id: int
    last_event_tick: int


# ----- Init-time helpers ----------------------------------------------------


def spawn_settlement_faction(
    world,
    site: EntityHandle,
    faction_id: int,
    hostility_set: frozenset[int],
    *,
    target_sites_by_faction_id: Optional[dict[int, list[EntityHandle]]] = None,
) -> None:
    """Init-time spawn: writes SettlementFaction component AND matching
    decaying FactionGrievance entities for each hostility_set entry.

    Bypasses the mutation log (mirrors spawn_settlement / spawn_creature /
    spawn_supply_dependency). Must be called BEFORE tick 0.

    For each faction_id in hostility_set, spawns one grievance per target
    settlement listed in target_sites_by_faction_id[faction_id]. If
    target_sites_by_faction_id is None or omits a faction_id, callers
    are expected to follow up with migrate_init_time_hostility_to_grievances
    after all settlements exist.

    Grievances spawned with:
      severity = GRIEVANCE_INITIAL_SEVERITY
      last_source_event_id = INIT_TIME_SOURCE_EVENT_ID (-1)
      last_event_tick = world.tick (typically 0)
    """
    world.components.setdefault(SettlementFaction, {})[site] = SettlementFaction(
        faction_id=faction_id,
        hostility_set=hostility_set,
    )
    if target_sites_by_faction_id is None:
        return
    for tgt_faction_id in hostility_set:
        for target_site in target_sites_by_faction_id.get(tgt_faction_id, []):
            if target_site == site:
                continue
            handle = world.entities.create()
            grievance = FactionGrievance(
                source_site=site,
                target_site=target_site,
                against_faction_id=tgt_faction_id,
                severity=GRIEVANCE_INITIAL_SEVERITY,
                last_source_event_id=INIT_TIME_SOURCE_EVENT_ID,
                last_event_tick=world.tick,
            )
            world.components.setdefault(FactionGrievance, {})[handle] = grievance


def migrate_init_time_hostility_to_grievances(world) -> int:
    """Idempotent init-time migration. Walks all SettlementFaction components,
    spawns decaying grievances for any hostility_set entry that lacks a
    backing grievance entity.

    Bypasses the mutation log. Must be called BEFORE first sched.step().
    Required for legacy fixtures that wrote SettlementFaction directly via
    `world.components[SettlementFaction][site] = SettlementFaction(...)`.

    Idempotent: re-running on a fully-migrated world spawns zero grievances.

    Returns count of grievances spawned.
    """
    factions: list[tuple[EntityHandle, SettlementFaction]] = list(
        world.query(SettlementFaction)
    )
    # Build faction_id → [sites] index for target lookup.
    sites_by_faction_id: dict[int, list[EntityHandle]] = {}
    for site, f in factions:
        sites_by_faction_id.setdefault(f.faction_id, []).append(site)
    # Build existing grievance pair index for idempotence.
    existing_pairs: set[tuple[EntityHandle, EntityHandle]] = set()
    for _h, g in world.query(FactionGrievance):
        existing_pairs.add((g.source_site, g.target_site))
    # Walk hostility_set entries; spawn for each missing pair.
    spawned = 0
    for site, f in factions:
        for tgt_faction_id in f.hostility_set:
            for target_site in sites_by_faction_id.get(tgt_faction_id, []):
                if target_site == site:
                    continue
                if (site, target_site) in existing_pairs:
                    continue
                handle = world.entities.create()
                grievance = FactionGrievance(
                    source_site=site,
                    target_site=target_site,
                    against_faction_id=tgt_faction_id,
                    severity=GRIEVANCE_INITIAL_SEVERITY,
                    last_source_event_id=INIT_TIME_SOURCE_EVENT_ID,
                    last_event_tick=world.tick,
                )
                world.components.setdefault(FactionGrievance, {})[handle] = grievance
                existing_pairs.add((site, target_site))
                spawned += 1
    return spawned


# ----- System ---------------------------------------------------------------


class FactionMemorySystem(System):
    """D080 — single writer for FactionGrievance and SettlementFaction.

    Phase: RESOLUTION. Reads prior-tick `raid_concluded` events from
    `world.ledger.by_tick(ctx.tick - 1)` filtered by kind. No private
    system state (ledger-window contract + per-grievance idempotence
    guard via last_source_event_id).

    Per-tick algorithm:
      Step 1 (DECAY SWEEP): decrement severity on phase-start grievances;
        destroy at zero or non-OCCUPIED source.
      Step 2 (RAID PROCESSING): refresh existing grievances or create
        new ones per prior-tick raid_concluded events. Refresh OVERRIDES
        decay (severity restored to INITIAL). Planned-pair-map covers
        phase-start grievances AND in-flight creates (deduplication for
        multiple raid_concluded events affecting the same pair in the
        same prior-tick window — latest event id wins).
      Step 3 (PROJECTION): rebuild SettlementFaction.hostility_set per
        affected site from LOCAL PLAN (no read-your-own-writes).
      Step 4 (EMIT): single batch of LinkedActions.
    """

    phase = Phase.RESOLUTION
    reads = frozenset({
        SettlementFaction,
        FactionGrievance,
        RaidCohort,
        SettlementLifecycle,
    })
    writes = frozenset({SettlementFaction, FactionGrievance})
    emits = frozenset({
        KIND_GRIEVANCE_ADDED,
        KIND_GRIEVANCE_REFRESHED,
        KIND_GRIEVANCE_DECAYED,
        KIND_GRIEVANCE_RESOLVED,
        KIND_HOSTILITY_CHANGED,
    })
    consumes = frozenset({"raid_concluded"})

    def __init__(
        self,
        initial_severity: int = GRIEVANCE_INITIAL_SEVERITY,
        decay_per_tick: int = GRIEVANCE_DECAY_PER_TICK,
    ) -> None:
        # Constructor overrides permitted for tests/smokes only.
        # Production default change re-opens D080 Trigger C.
        self.initial_severity = initial_severity
        self.decay_per_tick = decay_per_tick

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        world = ctx.world
        out: list[Command] = []

        # ---------- phase-start single read pass ------------------------
        phase_start: list[tuple[EntityHandle, FactionGrievance]] = sorted(
            world.query(FactionGrievance),
            key=lambda t: (t[0].id, t[0].generation),
        )
        # Phase-start state, indexed for fast lookup.
        g_by_handle: dict[EntityHandle, FactionGrievance] = {h: g for h, g in phase_start}
        # Pair-map: covers phase-start. Updated as creates appear in step 2.
        # Maps (source_site, target_site) → ("existing", handle) | ("created", index)
        # We track creates separately to handle the "latest event id wins" rule
        # for multiple raid_concluded events in the same prior-tick window.
        pair_to_handle: dict[tuple[EntityHandle, EntityHandle], EntityHandle] = {
            (g.source_site, g.target_site): h for h, g in phase_start
        }
        creates_by_pair: dict[tuple[EntityHandle, EntityHandle], FactionGrievance] = {}

        # Local plan
        updates: dict[EntityHandle, FactionGrievance] = {}
        destroys: set[EntityHandle] = set()

        # ---------- Step 1: decay sweep ---------------------------------
        for handle, g in phase_start:
            # Site cleanup: source non-OCCUPIED → destroy immediately.
            src_life = world.get_component(g.source_site, SettlementLifecycle)
            if src_life is None or src_life.status != SettlementStatus.OCCUPIED:
                destroys.add(handle)
                continue
            new_severity = g.severity - self.decay_per_tick
            if new_severity <= 0:
                destroys.add(handle)
            else:
                updates[handle] = replace(g, severity=new_severity)

        # ---------- Step 2: raid_concluded processing -------------------
        # Read prior-tick events. ctx.tick advances at end of each tick;
        # ctx.tick value during run() is the CURRENT tick being processed,
        # so prior-tick events live at ctx.tick - 1.
        prior_tick = ctx.tick - 1
        if prior_tick >= 0:
            raid_events = sorted(
                (
                    ev for ev in world.ledger.by_tick(prior_tick)
                    if ev.kind == "raid_concluded"
                ),
                key=lambda ev: ev.id,
            )
            for event in raid_events:
                cohort = world.get_component(event.actor, RaidCohort)
                if cohort is None:
                    continue
                origin = cohort.origin_settlement
                target = cohort.target_settlement
                # Skip if either side has no SettlementFaction (no faction =
                # no grievance — there's no faction_id to record).
                origin_faction = world.get_component(origin, SettlementFaction)
                target_faction = world.get_component(target, SettlementFaction)
                if origin_faction is None or target_faction is None:
                    continue
                # Process both directions.
                for src, tgt, src_faction, tgt_faction in (
                    (origin, target, origin_faction, target_faction),
                    (target, origin, target_faction, origin_faction),
                ):
                    # Lifecycle-edge gate: a non-OCCUPIED source cannot
                    # hold or refresh a grudge. Step 1 already destroyed
                    # any existing grievance whose source was non-OCCUPIED;
                    # Step 2 must not resurrect it OR create a new one.
                    # tgt non-OCCUPIED is intentionally permitted —
                    # source's memory of fallen-target's faction persists
                    # via target_faction, decaying naturally.
                    src_life = world.get_component(src, SettlementLifecycle)
                    if (
                        src_life is None
                        or src_life.status != SettlementStatus.OCCUPIED
                    ):
                        continue
                    pair = (src, tgt)
                    handle = pair_to_handle.get(pair)
                    if handle is not None:
                        # Existing grievance — refresh.
                        # Read state through the local plan (post-decay).
                        current = updates.get(handle, g_by_handle[handle])
                        if current.last_source_event_id == event.id:
                            continue  # idempotence guard
                        # Refresh: overrides decay; severity restored to INITIAL.
                        updates[handle] = replace(
                            current,
                            severity=self.initial_severity,
                            last_source_event_id=event.id,
                            last_event_tick=ctx.tick,
                        )
                        # If decay had marked for destroy (severity-zero,
                        # not source-non-OCCUPIED — that path is gated
                        # above), refresh wins.
                        destroys.discard(handle)
                        continue
                    # No existing grievance — check planned creates for this pair.
                    existing_create = creates_by_pair.get(pair)
                    if existing_create is not None:
                        # Latest event wins per locked amendment 2.
                        if existing_create.last_source_event_id < event.id:
                            creates_by_pair[pair] = replace(
                                existing_create,
                                last_source_event_id=event.id,
                                last_event_tick=ctx.tick,
                            )
                        continue
                    # Genuine new pair — create.
                    creates_by_pair[pair] = FactionGrievance(
                        source_site=src,
                        target_site=tgt,
                        against_faction_id=tgt_faction.faction_id,
                        severity=self.initial_severity,
                        last_source_event_id=event.id,
                        last_event_tick=ctx.tick,
                    )

        # ---------- Step 3: project hostility_set per source from local plan
        projected: dict[EntityHandle, set[int]] = {}
        for handle, g in phase_start:
            if handle in destroys:
                continue
            current = updates.get(handle, g)
            projected.setdefault(current.source_site, set()).add(
                current.against_faction_id
            )
        for new_g in creates_by_pair.values():
            projected.setdefault(new_g.source_site, set()).add(
                new_g.against_faction_id
            )

        # ---------- Step 4: emit LinkedActions --------------------------
        # Order: creates → updates (refresh OR decay) → destroys → hostility changes.
        # Sort each batch deterministically.

        # Creates — sorted by (source_site, target_site).
        sorted_creates = sorted(
            creates_by_pair.values(),
            key=lambda g: (
                g.source_site.id, g.source_site.generation,
                g.target_site.id, g.target_site.generation,
            ),
        )
        for new_g in sorted_creates:
            out.append(LinkedAction(
                event=EmitEvent(
                    kind=KIND_GRIEVANCE_ADDED,
                    actor=new_g.source_site,
                    subjects=(new_g.target_site,),
                    payload={
                        "source_site": new_g.source_site,
                        "target_site": new_g.target_site,
                        "against_faction_id": new_g.against_faction_id,
                        "severity": new_g.severity,
                        "source_event_id": new_g.last_source_event_id,
                        "tick": ctx.tick,
                    },
                ),
                mutations=(CreateEntity(components=(new_g,)),),
            ))

        # Updates — sorted by handle. Distinguish refresh from decay.
        sorted_updates = sorted(
            updates.items(),
            key=lambda kv: (kv[0].id, kv[0].generation),
        )
        for handle, new_g in sorted_updates:
            old_g = g_by_handle[handle]
            # Refresh: severity rose (was less, now INITIAL) AND last_event_tick advanced.
            is_refresh = (
                new_g.severity == self.initial_severity
                and new_g.last_event_tick == ctx.tick
                and new_g.last_source_event_id != old_g.last_source_event_id
            )
            kind = KIND_GRIEVANCE_REFRESHED if is_refresh else KIND_GRIEVANCE_DECAYED
            out.append(LinkedAction(
                event=EmitEvent(
                    kind=kind,
                    actor=new_g.source_site,
                    subjects=(new_g.target_site,),
                    payload={
                        "source_site": new_g.source_site,
                        "target_site": new_g.target_site,
                        "against_faction_id": new_g.against_faction_id,
                        "severity": new_g.severity,
                        "previous_severity": old_g.severity,
                        "tick": ctx.tick,
                    },
                ),
                mutations=(UpdateComponent(handle, new_g),),
            ))

        # Destroys — sorted by handle.
        sorted_destroys = sorted(destroys, key=lambda h: (h.id, h.generation))
        for handle in sorted_destroys:
            old_g = g_by_handle[handle]
            out.append(LinkedAction(
                event=EmitEvent(
                    kind=KIND_GRIEVANCE_RESOLVED,
                    actor=old_g.source_site,
                    subjects=(old_g.target_site,),
                    payload={
                        "source_site": old_g.source_site,
                        "target_site": old_g.target_site,
                        "against_faction_id": old_g.against_faction_id,
                        "previous_severity": old_g.severity,
                        "tick": ctx.tick,
                    },
                ),
                mutations=(DestroyEntity(handle),),
            ))

        # Hostility-set projection updates per faction site.
        # Walk all settlements with SettlementFaction; emit if projection differs.
        all_faction_sites: list[tuple[EntityHandle, SettlementFaction]] = sorted(
            world.query(SettlementFaction),
            key=lambda t: (t[0].id, t[0].generation),
        )
        for site, current_faction in all_faction_sites:
            projected_set = frozenset(projected.get(site, set()))
            if projected_set == current_faction.hostility_set:
                continue
            added = projected_set - current_faction.hostility_set
            removed = current_faction.hostility_set - projected_set
            out.append(LinkedAction(
                event=EmitEvent(
                    kind=KIND_HOSTILITY_CHANGED,
                    actor=site,
                    payload={
                        "site": site,
                        "faction_id": current_faction.faction_id,
                        "added": tuple(sorted(added)),
                        "removed": tuple(sorted(removed)),
                        "new_hostility_set": tuple(sorted(projected_set)),
                        "tick": ctx.tick,
                    },
                ),
                mutations=(UpdateComponent(
                    site,
                    replace(current_faction, hostility_set=projected_set),
                ),),
            ))

        return out
