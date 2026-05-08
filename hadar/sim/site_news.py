"""D085 v1 + D086 v1: Site-news with faction-axis observer.

Site-anchored OBJECTIVE record/index of physical-history events at
settlements. Intra-site only. Bounded source-kind allowlist. NEVER enters
D076 / D078 / D079 / D080 causal walks.

Authoritative specs:
  * D085 — ``D085_SPEC_DRAFT.md`` v1.1 (Codex thread
    ``019e0351-2cb5-7291-aee6-6b919dc3f561``).
  * D086 — ``D086_SPEC_DRAFT.md`` v1.2 (Codex thread
    ``019e05f9-ba41-78f3-911b-d95531da3aad``). Adds the single source-kind
    ``faction_hostility_changed`` and ``ANCHOR_FACTION`` to the v0
    surface; everything else unchanged. HFM3: faction event-kind string
    is INLINED (no ``from .faction import …``).

Key design boundaries (locked):

  * Place-axis (settlement) memory. Distinct axis from creature-relative
    perception (D081), interpretation (D082), and second-hand
    propagation (D083). D085 reads only objective ledger events.
  * ``emits = frozenset()``. Zero new ledger event kinds.
  * Records are bounded INDEX entries: dereference via
    ``world.ledger.get(event_id)``. Never payload snapshots.
  * Heterogeneous lag (BLOCKER 1):
      - ACTION / RESOLUTION / REACTION events recorded same-tick.
      - BOOKKEEPING events recorded T+1 (raid_concluded is the only one
        in v1's allowlist).
    Discharged by a global ``SiteNewsCursor`` advanced monotonically
    each BOOKKEEPING phase.
  * Cursor lives as a Component on a dedicated singleton entity, NOT a
    World resource. ``UpdateComponent`` write keeps the phase-commit
    invariant honest.
  * Singleton ``SiteNewsSystem`` enforced via ``validate_registration``
    + ``isinstance()`` (mirrors D083 / D084).
  * Per-kind site-resolution dispatch table. NEVER coordinate proximity.
    All payload handles route through ``_coerce_handle`` for tuple-form
    vs raw-EntityHandle unification.
  * No INTENT / behavior / RNG reads.
  * No D080 grievance events. No D078 supply events. No ``wounded`` in
    v1 (B3 — payload lacks ``was_resident_of``; deferred under trigger
    D085-U). The single D080 admission ``faction_hostility_changed``
    lands under D086 v1; the four ``faction_grievance_*`` kinds remain
    permanently excluded under trigger D086-E.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from ..command import AddComponent, Command, UpdateComponent
from ..entity import EntityHandle
from ..errors import SystemContractError
from ..ledger import Event
from ..phase import Phase
from ..system import System, SystemContext

from .raid import RaidCohort
from .settlement import (
    PartOfSettlement,
    SettlementIdentity,
    SettlementLifecycle,
)


# ---------------------------------------------------------------------------
# Anchor enum-strings (spec §4)
# ---------------------------------------------------------------------------

ANCHOR_STRUCTURE: str = "structure"        # structure_destroyed / repair_started / repaired
ANCHOR_RAID_LOCAL: str = "raid_local"      # raid_initiated / raid_concluded; both origin and target
ANCHOR_MEMBERSHIP: str = "membership"      # absorbed (origin and destination)
ANCHOR_LIFECYCLE: str = "lifecycle"        # settlement_founded, settlement_abandoned
ANCHOR_MORTALITY: str = "mortality"        # died with was_resident_of
ANCHOR_FACTION: str = "faction"            # D086: faction_hostility_changed (actor=site)

SITE_NEWS_ANCHORS: frozenset[str] = frozenset({
    ANCHOR_STRUCTURE,
    ANCHOR_RAID_LOCAL,
    ANCHOR_MEMBERSHIP,
    ANCHOR_LIFECYCLE,
    ANCHOR_MORTALITY,
    ANCHOR_FACTION,
})


# ---------------------------------------------------------------------------
# Source-kind allowlist (spec §5.1; locked v1)
# ---------------------------------------------------------------------------

SITE_NEWS_SOURCE_KINDS: frozenset[str] = frozenset({
    "structure_destroyed",        # D068/D072 burn
    "structure_repair_started",   # D084
    "structure_repaired",         # D084
    "raid_initiated",             # D072 ACTION
    "raid_concluded",             # D072 BOOKKEEPING (T+1 lag)
    "absorbed",                   # D070 RESOLUTION
    "settlement_founded",         # D071 RESOLUTION
    "settlement_abandoned",       # D062 ACTION (SettlementSubsistenceSystem)
    "died",                       # residency-gated via payload was_resident_of
    "faction_hostility_changed",  # D086 RESOLUTION; D080 KIND_HOSTILITY_CHANGED
                                  # (literal string per HFM3 — do NOT import
                                  # from hadar.sim.faction)
})


# ---------------------------------------------------------------------------
# Pruning constant (spec §8)
# ---------------------------------------------------------------------------

#: Cap on SiteNewsRecords retained per site. Mirrors D081 PerceptionSystem cap.
MAX_RECORDS_PER_SITE: int = 64


# ---------------------------------------------------------------------------
# Components (spec §4)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SiteNewsRecord:
    """One physical-history event recorded at a settlement.

    Index entry, NOT a payload snapshot. Dereference via
    ``world.ledger.get(event_id)`` for full event detail. Mirrors D082's
    deref-by-id discipline.

    Field set is locked at v1 — D085-P trigger fires on extension.
    """
    event_id: int
    event_kind: str
    recorded_at_tick: int
    anchor: str  # one of SITE_NEWS_ANCHORS


@dataclass(frozen=True, slots=True)
class SiteNewsLog:
    """Place-axis index on a settlement site entity.

    Hosted only on entities carrying both ``SettlementIdentity`` and
    ``SettlementLifecycle``. Persists through ``SettlementLifecycle.status
    == ABANDONED`` (the site entity is not destroyed; only status flips).

    Records sorted oldest-first by ``(recorded_at_tick, event_id)``.
    Pruning drops oldest first.
    """
    records: tuple[SiteNewsRecord, ...]


@dataclass(frozen=True, slots=True)
class SiteNewsCursor:
    """Singleton component on a dedicated cursor host entity.

    Tracks the highest ledger event id D085 has examined. Monotone
    non-decreasing by construction. Initial value -1 (no events ingested).
    """
    last_event_id_seen: int


# ---------------------------------------------------------------------------
# Singleton helpers (spec §11)
# ---------------------------------------------------------------------------


def assert_singleton_site_news_system(systems: Iterable["System"]) -> None:
    """Mirrors D083 ``assert_singleton_testimony_system`` / D084
    ``assert_singleton_repair_system``. ``isinstance()`` catches subclasses.
    """
    count = sum(1 for s in systems if isinstance(s, SiteNewsSystem))
    if count > 1:
        raise SystemContractError(
            f"At most one SiteNewsSystem (or subclass) permitted; found {count}. "
            f"D085 singleton invariant: whole-component UpdateComponent(SiteNewsLog) "
            f"writes would clobber if multiple instances ran in the same phase."
        )


def bootstrap_site_news(world) -> EntityHandle:
    """Create the cursor host entity and seed ``SiteNewsCursor``.

    MUST be called once at world setup BEFORE the first tick that runs
    ``SiteNewsSystem``.

    Idempotency: if a ``SiteNewsCursor`` already exists in the world,
    raises ``SystemContractError`` (catches accidental double-bootstrap
    from fixture composition).

    Returns the cursor host ``EntityHandle`` for caller introspection.
    """
    existing = list(world.query(SiteNewsCursor))
    if existing:
        raise SystemContractError(
            "bootstrap_site_news: SiteNewsCursor already present; "
            "double-bootstrap is a contract violation (D085 §11.4)."
        )
    handle = world.entities.create()
    world.components.setdefault(SiteNewsCursor, {})[handle] = SiteNewsCursor(
        last_event_id_seen=-1
    )
    return handle


# ---------------------------------------------------------------------------
# Handle coercion (spec §6 B2 amendment)
# ---------------------------------------------------------------------------


def _coerce_handle(world, value) -> "EntityHandle | None":
    """Accept tuple-form ``(id, generation)`` or raw ``EntityHandle``.

    Returns a live ``EntityHandle`` if the entity exists with matching
    generation, else ``None``. Defensive against destroyed entities and
    stale generation slots.

    All resolvers MUST route payload handles through this function. Direct
    payload-handle access without coercion reopens D085-Z.
    """
    if value is None:
        return None
    if isinstance(value, EntityHandle):
        return value if world.entities.is_alive(value) else None
    if isinstance(value, tuple) and len(value) == 2:
        eid, gen = value
        try:
            handle = EntityHandle(int(eid), int(gen))
        except (TypeError, ValueError):
            return None
        return handle if world.entities.is_alive(handle) else None
    return None


# ---------------------------------------------------------------------------
# Per-kind site resolvers (spec §6)
# ---------------------------------------------------------------------------


def _resolve_structure(world, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Subject is the structure entity. Read PartOfSettlement(settlement).

    Used for ``structure_destroyed`` (D068/D072) AND
    ``structure_repair_started`` / ``structure_repaired`` (D084) — repair
    events do NOT carry ``site`` in payload, so PartOfSettlement is the
    canonical path for all three.
    """
    if not ev.subjects:
        return []
    structure = ev.subjects[0]
    pos = world.get_component(structure, PartOfSettlement)
    if pos is None:
        return []
    return [(pos.settlement, ANCHOR_STRUCTURE)]


def _resolve_raid_initiated(world, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Payload ``origin_settlement`` and ``target_settlement`` are
    ``(id, generation)`` tuples (raid_system.py:223-224). Both record.
    Same-site degenerate case filtered via seen-set.
    """
    pl = dict(ev.payload or ())
    out: list[tuple[EntityHandle, str]] = []
    seen: set[EntityHandle] = set()
    for key in ("origin_settlement", "target_settlement"):
        site = _coerce_handle(world, pl.get(key))
        if site is not None and site not in seen:
            seen.add(site)
            out.append((site, ANCHOR_RAID_LOCAL))
    return out


def _resolve_raid_concluded(world, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Actor is the cohort handle. Read RaidCohort.origin_settlement and
    .target_settlement (raid.py:99-135).

    Cohort persistence verified at raid_system.py:541-544 — RaidReturnSystem
    UpdateComponents the cohort to ``stage="concluded"`` but does NOT call
    DestroyEntity. Defensive None-check kept against future destruction
    policy change.

    RaidCohort fields are RAW EntityHandle (raid.py:132-133); ``_coerce_handle``
    accepts both shapes for forward-compat.
    """
    cohort_handle = ev.actor
    if cohort_handle is None:
        return []
    cohort = world.get_component(cohort_handle, RaidCohort)
    if cohort is None:
        return []
    out: list[tuple[EntityHandle, str]] = []
    seen: set[EntityHandle] = set()
    for handle in (cohort.origin_settlement, cohort.target_settlement):
        site = _coerce_handle(world, handle)
        if site is not None and site not in seen:
            seen.add(site)
            out.append((site, ANCHOR_RAID_LOCAL))
    return out


def _resolve_absorbed(world, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Payload ``origin_site_id`` and ``destination_site_id`` are
    ``(id, generation)`` tuples (settlement_system.py:644-647). Both
    record (deduped if same)."""
    pl = dict(ev.payload or ())
    out: list[tuple[EntityHandle, str]] = []
    seen: set[EntityHandle] = set()
    for key in ("origin_site_id", "destination_site_id"):
        site = _coerce_handle(world, pl.get(key))
        if site is not None and site not in seen:
            seen.add(site)
            out.append((site, ANCHOR_MEMBERSHIP))
    return out


def _resolve_founded(world, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Payload ``site_id`` is the new settlement handle
    (settlement_system.py:984). Was ``Ref('site')`` at emit; resolved by
    mutation API at commit (tick.py:476) to a RAW ``EntityHandle``,
    NOT tuple-form. ``_coerce_handle`` accepts both for safety."""
    pl = dict(ev.payload or ())
    site = _coerce_handle(world, pl.get("site_id"))
    if site is None:
        return []
    return [(site, ANCHOR_LIFECYCLE)]


def _resolve_abandoned(world, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Actor IS the site entity (settlement_system.py:349).
    ``SettlementLifecycle`` has flipped to ABANDONED; ``SettlementIdentity``
    persists, so the entity remains in EntityRegistry."""
    site = ev.actor
    if site is None or not world.entities.is_alive(site):
        return []
    if world.get_component(site, SettlementIdentity) is None:
        return []
    return [(site, ANCHOR_LIFECYCLE)]


def _resolve_died(world, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Residency-gated. ``payload['was_resident_of']`` (D069 snapshot-
    before-destroy contract, death.py:167-173) is a RAW ``EntityHandle``
    of the site if the victim was a resident at death, or ``None``
    otherwise. Wilderness deaths produce zero records."""
    pl = dict(ev.payload or ())
    site = _coerce_handle(world, pl.get("was_resident_of"))
    if site is None:
        return []
    return [(site, ANCHOR_MORTALITY)]


def _resolve_faction_hostility_changed(world, ev: Event) -> list[tuple[EntityHandle, str]]:
    """D086: site-anchored faction hostility shift.

    Actor IS the site (verified at faction.py:513). Per Codex B1, the
    resolver MUST validate the host invariant: live entity AND
    ``SettlementIdentity`` AND ``SettlementLifecycle``. Catches dishonest
    fixture/helper paths where ``SettlementFaction`` is attached to a
    non-settlement entity (D086-C trigger covers writer-side enforcement).

    Reads ``ev.actor`` rather than ``payload['site']`` because actor is
    the canonical event-emitter handle in the ledger DAG; the payload
    duplicate is a future-drift risk. Both equal at emit time per
    faction.py:513-515.
    """
    site = _coerce_handle(world, ev.actor)
    if site is None:
        return []
    if world.get_component(site, SettlementIdentity) is None:
        return []
    if world.get_component(site, SettlementLifecycle) is None:
        return []
    return [(site, ANCHOR_FACTION)]


# Locked dispatch table (D085 v1 + D086 v1).
SITE_RESOLVER: dict[str, Callable[[object, Event], list[tuple[EntityHandle, str]]]] = {
    "structure_destroyed":       _resolve_structure,
    "structure_repair_started":  _resolve_structure,
    "structure_repaired":        _resolve_structure,
    "raid_initiated":            _resolve_raid_initiated,
    "raid_concluded":            _resolve_raid_concluded,
    "absorbed":                  _resolve_absorbed,
    "settlement_founded":        _resolve_founded,
    "settlement_abandoned":      _resolve_abandoned,
    "died":                      _resolve_died,
    "faction_hostility_changed": _resolve_faction_hostility_changed,
}


# ---------------------------------------------------------------------------
# Pruning (spec §8)
# ---------------------------------------------------------------------------


def _prune(records: list[SiteNewsRecord], cap: int) -> list[SiteNewsRecord]:
    """Drop oldest-first by ``(recorded_at_tick, event_id)``. Caller must
    pass a list already sorted by that key."""
    if len(records) <= cap:
        return records
    return records[-cap:]


# ---------------------------------------------------------------------------
# System (spec §5)
# ---------------------------------------------------------------------------


class SiteNewsSystem(System):
    """Place-axis ingestion of physical-history events into per-site
    SiteNewsLog. ``Phase.BOOKKEEPING``. Singleton via
    ``validate_registration`` + ``isinstance()`` (mirrors D083 / D084).

    Reads ledger via global cursor; emits zero events; writes only
    SiteNewsLog and SiteNewsCursor.
    """

    phase = Phase.BOOKKEEPING

    reads = frozenset({
        # Site identity / lifecycle
        SettlementIdentity,
        SettlementLifecycle,
        SiteNewsLog,
        SiteNewsCursor,
        # Per-kind site-resolution helpers
        PartOfSettlement,
        RaidCohort,
    })
    writes = frozenset({SiteNewsLog, SiteNewsCursor})
    emits = frozenset()
    consumes = SITE_NEWS_SOURCE_KINDS

    def validate_registration(self, existing_systems) -> None:
        """D085 §11: enforce singleton invariant at TickScheduler
        registration time. Mirrors D083 / D084 patterns. Uses
        ``isinstance()`` so subclasses cannot bypass via ``type(s) is …``
        equality.
        """
        assert_singleton_site_news_system([*existing_systems, self])

    def __init__(self, max_records_per_site: int = MAX_RECORDS_PER_SITE) -> None:
        self.max_records_per_site = max_records_per_site

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        world = ctx.world

        # Locate the cursor host entity. Bootstrap is mandatory — see
        # bootstrap_site_news().
        cursor_entries = list(world.query(SiteNewsCursor))
        if len(cursor_entries) == 0:
            raise SystemContractError(
                "SiteNewsSystem.run: no SiteNewsCursor found. "
                "Call bootstrap_site_news(world) before the first tick."
            )
        if len(cursor_entries) > 1:
            raise SystemContractError(
                f"SiteNewsSystem.run: multiple SiteNewsCursor instances "
                f"({len(cursor_entries)}); singleton invariant violated."
            )
        cursor_handle, cursor = cursor_entries[0]
        last_seen = cursor.last_event_id_seen

        visible_max_id = len(world.ledger) - 1

        if visible_max_id <= last_seen:
            return []

        # Iterate event-id range deterministically.
        new_records_by_site: dict[EntityHandle, list[SiteNewsRecord]] = {}
        for eid in range(last_seen + 1, visible_max_id + 1):
            ev = world.ledger.get(eid)
            if ev.kind not in SITE_NEWS_SOURCE_KINDS:
                continue
            resolver = SITE_RESOLVER.get(ev.kind)
            if resolver is None:
                # Defensive: kind in allowlist but no resolver registered.
                # Should be unreachable; SITE_NEWS_SOURCE_KINDS and
                # SITE_RESOLVER share the same key set by construction.
                continue
            for site, anchor in resolver(world, ev):
                new_records_by_site.setdefault(site, []).append(
                    SiteNewsRecord(
                        event_id=eid,
                        event_kind=ev.kind,
                        recorded_at_tick=ctx.tick,
                        anchor=anchor,
                    )
                )

        # Build commands: per-site UpdateComponent / AddComponent; cursor
        # advance LAST.
        out: list[Command] = []
        for site in sorted(
            new_records_by_site.keys(),
            key=lambda h: (h.id, h.generation),
        ):
            new_records = new_records_by_site[site]
            existing = world.get_component(site, SiteNewsLog)
            existing_records = list(existing.records) if existing else []
            merged = existing_records + new_records
            merged.sort(key=lambda r: (r.recorded_at_tick, r.event_id))
            pruned = _prune(merged, self.max_records_per_site)
            new_log = SiteNewsLog(records=tuple(pruned))
            if existing is None:
                out.append(AddComponent(site, new_log))
            else:
                out.append(UpdateComponent(site, new_log))

        out.append(UpdateComponent(
            cursor_handle,
            SiteNewsCursor(last_event_id_seen=visible_max_id),
        ))
        return out
