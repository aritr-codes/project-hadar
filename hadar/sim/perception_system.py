"""PerceptionSystem (BOOKKEEPING): write WitnessRecord entries for narratively
meaningful events the observer could have perceived this tick.

Per D035 + D081 (witness layer expansion v1):
- Observer carries a single `WitnessLog` component holding records.
- Each record indexes into the ledger via `event_id` and constrains access via
  `observed_aspects` mask.
- v1 witnessed kinds (D081): `died`, `wounded`, `structure_destroyed`,
  `raid_initiated`, `settlement_founded`, `settlement_abandoned`. Other
  event kinds are intentionally NOT witnessed to keep witness storage
  bounded and the narrative signal clean. Add kinds via D081 re-open.

Two mask geometries:
- `point_actor` (D035 unchanged): `died`, `wounded`, `structure_destroyed`,
  `raid_initiated`, `settlement_founded`. Bands by chebyshev distance to
  `event.location`: full at d=0; sight_radius/2 drops ACTOR_ID; beyond half
  drops everything except EVENT_KIND + LOCATION.
- `site_actor` (D081 new, locked allowlist `SITE_ACTOR_KINDS`):
  `settlement_abandoned`. Bands: full at d <= SITE_PROXIMITY_RADIUS
  (EVENT_KIND, LOCATION, ACTOR_ID); beyond R drops to (EVENT_KIND,
  LOCATION); ACTOR_KIND deliberately omitted (site has no SpeciesId).

Pruning (D081): per-family quotas first, then global cap. Drop order ASC
on (confidence, observed_at_tick, event_id) — keep last `cap` records
under that ordering. D035 pre-D081 behavior kept older records at equal
confidence; D081 keeps newer records (sharper recent memory).
"""

from typing import Iterable

from ..command import AddComponent, Command, UpdateComponent
from ..phase import Phase
from ..system import System, SystemContext
from .components import (
    ASPECT_ACTOR_ID,
    ASPECT_ACTOR_KIND,
    ASPECT_EVENT_KIND,
    ASPECT_LOCATION,
    ASPECT_SUBJECT,
    Position,
    Senses,
    SpeciesId,
    Vitality,
    WitnessLog,
    WitnessRecord,
)

DEFAULT_MAX_RECORDS_PER_OBSERVER: int = 64
SITE_PROXIMITY_RADIUS: int = 4

# Phase-1 witnessed kinds, kept for backward-compat / opt-out testing.
PHASE_1_WITNESSED_KINDS: frozenset[str] = frozenset({"died", "wounded"})

# D081 v1 witnessed kinds (locked).
PHASE_4_D081_WITNESSED_KINDS: frozenset[str] = frozenset({
    "died",
    "wounded",
    "structure_destroyed",
    "raid_initiated",
    "settlement_founded",
    "settlement_abandoned",
})

# D081 site_actor allowlist (locked). Adding any kind reopens D081 (Trigger K).
SITE_ACTOR_KINDS: frozenset[str] = frozenset({"settlement_abandoned"})

# D081 family classification + per-family quotas.
D081_FAMILY_BY_KIND: dict[str, str] = {
    "died": "combat",
    "wounded": "combat",
    "raid_initiated": "raid_staging",
    "structure_destroyed": "structure",
    "settlement_abandoned": "settlement",
    "settlement_founded": "settlement",
}
D081_FAMILY_QUOTAS: dict[str, int] = {
    "combat": 24,
    "raid_staging": 8,
    "structure": 16,
    "settlement": 16,
}


class PerceptionSystem(System):
    phase = Phase.BOOKKEEPING
    reads = frozenset({Position, Senses, Vitality, WitnessLog, SpeciesId})
    writes = frozenset({WitnessLog})
    emits = frozenset()
    consumes = PHASE_4_D081_WITNESSED_KINDS

    def __init__(
        self,
        max_records_per_observer: int = DEFAULT_MAX_RECORDS_PER_OBSERVER,
        witnessed_kinds: frozenset[str] = PHASE_4_D081_WITNESSED_KINDS,
        family_by_kind: dict[str, str] | None = None,
        family_quotas: dict[str, int] | None = None,
        site_proximity_radius: int = SITE_PROXIMITY_RADIUS,
    ) -> None:
        self.max_records = max_records_per_observer
        self.witnessed_kinds = witnessed_kinds
        self.family_by_kind = (
            dict(family_by_kind) if family_by_kind is not None
            else dict(D081_FAMILY_BY_KIND)
        )
        self.family_quotas = (
            dict(family_quotas) if family_quotas is not None
            else dict(D081_FAMILY_QUOTAS)
        )
        self.site_proximity_radius = site_proximity_radius

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        narrative_events = [
            e for e in ctx.world.ledger.by_tick(ctx.tick)
            if e.kind in self.witnessed_kinds and e.location is not None
        ]
        if not narrative_events:
            return ()

        out: list[Command] = []
        for observer, obs_pos, senses, vit in ctx.world.query(
            Position, Senses, Vitality
        ):
            if vit.value <= 0:
                continue
            existing_log = ctx.world.get_component(observer, WitnessLog)
            new_records: list[WitnessRecord] = []
            for ev in narrative_events:
                if ev.actor == observer or observer in ev.subjects:
                    # Skip self-events; the dying creature is not a witness to
                    # its own death, the killer is not a witness to their kill.
                    # Phase 2 may revisit (e.g., "I remember the kills I made").
                    continue
                aspects = self._compute_aspects(senses, obs_pos, ev, ctx.world)
                if not aspects:
                    continue
                confidence = self._compute_confidence(senses, obs_pos, ev)
                new_records.append(
                    WitnessRecord(
                        event_id=ev.id,
                        observed_at_tick=ctx.tick,
                        confidence=confidence,
                        observed_aspects=aspects,
                    )
                )
            if not new_records:
                continue
            merged = self._merge_and_prune(existing_log, new_records, ctx.world)
            if existing_log is None:
                out.append(AddComponent(observer, WitnessLog(records=merged)))
            else:
                out.append(UpdateComponent(observer, WitnessLog(records=merged)))
        return out

    def _compute_aspects(
        self,
        senses: Senses,
        obs_pos: Position,
        event,
        world,
    ) -> tuple[str, ...]:
        # D081 site_actor branch — locked allowlist + emit-shape preconditions
        # (belt-and-suspenders). If shape mismatches, falls through to
        # point_actor (still works for any event with `event.location`).
        if event.kind in SITE_ACTOR_KINDS:
            actor_has_position = (
                event.actor is not None
                and world.get_component(event.actor, Position) is not None
            )
            if (
                event.location is not None
                and not actor_has_position
                and event.subjects == ()
            ):
                return self._compute_aspects_site_actor(senses, obs_pos, event)
        return self._compute_aspects_point_actor(senses, obs_pos, event)

    def _compute_aspects_point_actor(
        self,
        senses: Senses,
        obs_pos: Position,
        event,
    ) -> tuple[str, ...]:
        # D035 unchanged. Bands by chebyshev distance to event.location.
        ex, ey = event.location
        d = max(abs(obs_pos.x - ex), abs(obs_pos.y - ey))
        if d > senses.sight_radius:
            return ()
        if d == 0:
            return (
                ASPECT_EVENT_KIND,
                ASPECT_SUBJECT,
                ASPECT_ACTOR_ID,
                ASPECT_ACTOR_KIND,
                ASPECT_LOCATION,
            )
        if d <= senses.sight_radius // 2:
            return (
                ASPECT_EVENT_KIND,
                ASPECT_SUBJECT,
                ASPECT_ACTOR_KIND,
                ASPECT_LOCATION,
            )
        return (ASPECT_EVENT_KIND, ASPECT_LOCATION)

    def _compute_aspects_site_actor(
        self,
        senses: Senses,
        obs_pos: Position,
        event,
    ) -> tuple[str, ...]:
        # D081 site_actor bands. ACTOR_KIND deliberately absent (site has no
        # SpeciesId; including it would yield None via narration, which is
        # misleading-by-mask).
        ex, ey = event.location
        d = max(abs(obs_pos.x - ex), abs(obs_pos.y - ey))
        if d > senses.sight_radius:
            return ()
        if d <= self.site_proximity_radius:
            return (ASPECT_EVENT_KIND, ASPECT_LOCATION, ASPECT_ACTOR_ID)
        return (ASPECT_EVENT_KIND, ASPECT_LOCATION)

    def _compute_confidence(self, senses: Senses, obs_pos: Position, event) -> int:
        ex, ey = event.location
        d = max(abs(obs_pos.x - ex), abs(obs_pos.y - ey))
        if senses.sight_radius <= 0:
            return 0
        # Linear: confidence = 10000 at d=0, drops to ~0 at d=sight_radius.
        return max(0, 10000 - (d * 10000) // max(1, senses.sight_radius))

    def _merge_and_prune(
        self,
        existing: WitnessLog | None,
        new_records: list[WitnessRecord],
        world,
    ) -> tuple[WitnessRecord, ...]:
        merged: list[WitnessRecord] = list(existing.records) if existing else []
        merged.extend(new_records)
        if len(merged) <= self.max_records and not self._any_family_overflow(merged, world):
            # Fast path: no pruning needed.
            merged.sort(key=lambda r: (r.observed_at_tick, r.event_id))
            return tuple(merged)

        # Per-family pass.
        by_family: dict[str | None, list[WitnessRecord]] = {}
        for r in merged:
            fam = self._family_for_record(r, world)
            by_family.setdefault(fam, []).append(r)

        survivors: list[WitnessRecord] = []
        # Iterate families in deterministic name order; None bucket last.
        for fam in sorted(by_family.keys(), key=lambda x: (x is None, x or "")):
            recs = by_family[fam]
            cap = self.family_quotas.get(fam) if fam is not None else None
            if cap is None or len(recs) <= cap:
                survivors.extend(recs)
                continue
            # DROP order ASC: (confidence, observed_at_tick, event_id).
            # KEEP last `cap` items = highest confidence, newest tick,
            # highest event_id.
            recs_sorted = sorted(
                recs,
                key=lambda r: (r.confidence, r.observed_at_tick, r.event_id),
            )
            survivors.extend(recs_sorted[-cap:])

        # Global cap fallback.
        if len(survivors) > self.max_records:
            survivors.sort(
                key=lambda r: (r.confidence, r.observed_at_tick, r.event_id),
            )
            survivors = survivors[-self.max_records:]

        # Stable iteration order: oldest-first by tick, then event_id.
        survivors.sort(key=lambda r: (r.observed_at_tick, r.event_id))
        return tuple(survivors)

    def _family_for_record(self, record: WitnessRecord, world) -> str | None:
        ev = world.ledger.get(record.event_id)
        return self.family_by_kind.get(ev.kind)

    def _any_family_overflow(
        self,
        merged: list[WitnessRecord],
        world,
    ) -> bool:
        if not self.family_quotas:
            return False
        counts: dict[str, int] = {}
        for r in merged:
            fam = self._family_for_record(r, world)
            if fam is None:
                continue
            counts[fam] = counts.get(fam, 0) + 1
            if counts[fam] > self.family_quotas.get(fam, 1 << 30):
                return True
        return False


def narrate_witnessed_event(
    world,
    record: WitnessRecord,
) -> dict:
    """Produce an account dict using ONLY the aspects in record.observed_aspects.

    Helper for tests and future narration systems. Dereferencing event_id is
    legal here — the gate is in the mask, not in access. Caller uses only the
    keys this function returns.
    """
    event = world.ledger.get(record.event_id)
    out: dict = {"event_id": record.event_id, "tick_observed": record.observed_at_tick}
    aspects = set(record.observed_aspects)
    if ASPECT_EVENT_KIND in aspects:
        out["kind"] = event.kind
    if ASPECT_SUBJECT in aspects:
        out["subjects"] = event.subjects
    if ASPECT_ACTOR_ID in aspects:
        out["actor_id"] = event.actor
    elif ASPECT_ACTOR_KIND in aspects:
        # Resolve species, not specific identity.
        if event.actor is not None:
            sid = world.get_component(event.actor, SpeciesId)
            out["actor_kind"] = sid.name if sid else "unknown"
        else:
            out["actor_kind"] = None
    if ASPECT_LOCATION in aspects:
        out["location"] = event.location
    return out
