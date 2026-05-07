"""D082: Belief v1 (D036 v0) — observer-relative interpretation index.
D083: Testimony v1 (D037 v1) extension — provenance fields + shared pruning.

Authoritative spec: ``D082_SPEC_DRAFT.md`` v3 (Codex GREEN-LIGHT v3, thread
``019df8b4-ab35-7202-9dc0-ee19cac5d150``) for D082 base. ``D083_SPEC_DRAFT.md``
v3 (Codex GREEN-LIGHT v3, thread ``019dfc07-6af9-7dd0-b351-6af72e2ec386``) for
the controlled D082 amendment + D083 testimony module.

Witness = perception (mask-gated facts).
Belief = interpretation (may diverge from objective truth).
Testimony = second-hand belief from speaker (D083).

D082 v1 produces ONE class of structural divergence — attribution under partial
observation — through ONE locked deterministic rule (``MOST_RECENT_SAME_KIND``).
D083 v1 propagates first-hand belief to listeners via second-hand BeliefRecord.

Hard constraints (locked):
  * Input ONLY from D081 ``WitnessRecord``s, ONLY through ``read_belief_inputs``.
  * Source kinds = the 6 D081 kinds.
  * NO D080/D078 events. NO rumor (multi-hop reserved for D08X). NO cross-site spread.
  * NO INTENT reads. NO behavior reads. Belief is index-only.
  * NO Belief data in D076/D078/D079/D080 causal walks.
  * Gate 1 untouched.
  * Belief NEVER becomes objective truth, NEVER mirrors event payload, NEVER
    leaks mask-hidden aspects.

D083 amendment summary:
  * BeliefRecord 7 → 11 fields (source_class, source_observer, hop_count, about_event_kind).
  * Pruning extracted to module-level ``prune_belief_index`` function (shared with
    TestimonySystem).
  * Source-class-aware drop ordering: malformed → second-hand → first-hand. Within
    a rank, ``_drop_key`` order applies.
  * BeliefFormationSystem upgrades existing second-hand record with same BeliefKey
    on first-hand formation (cleanly replaces; no audit metadata preserved).
"""

from dataclasses import dataclass
from typing import Iterable, Optional

from hadar.command import AddComponent, Command, UpdateComponent
from hadar.entity import EntityHandle
from hadar.phase import Phase
from hadar.system import System, SystemContext

from .components import (
    ASPECT_ACTOR_ID,
    ASPECT_ACTOR_KIND,
    ASPECT_EVENT_KIND,
    ASPECT_LOCATION,
    ASPECT_SUBJECT,
    Position,
    SpeciesId,
    Vitality,
    WitnessLog,
    WitnessRecord,
)
from .perception_system import (
    D081_FAMILY_BY_KIND,
    D081_FAMILY_QUOTAS,
    PHASE_4_D081_WITNESSED_KINDS,
)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Cap on BeliefRecords retained per observer. Matches D081 witness cap.
BELIEF_MAX_RECORDS_PER_OBSERVER: int = 64

#: Locked v1 attribution rule id, written into every BeliefRecord.
#: Adding a second rule reopens D082 (re-open trigger F).
ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND: str = "MOST_RECENT_SAME_KIND"

#: Locked v1 source_class values (D083 amendment).
SOURCE_CLASS_FIRST_HAND: str = "first_hand"
SOURCE_CLASS_SECOND_HAND: str = "second_hand"

#: D083: at most this many second-hand BeliefRecords per observer.
TESTIMONY_SECOND_HAND_QUOTA: int = 16


# ---------------------------------------------------------------------------
# Mask-safe accessor (Codex amendment #3 — domain-separated from narration)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BeliefInputs:
    """Mask-gated structural read of a WitnessRecord for belief formation.

    Distinct from ``narrate_witnessed_event`` by domain: narrate produces a
    dict for narration/tests; ``BeliefInputs`` is a typed structural input to
    the interpretation system. Field-by-field gating is identical to D035 mask
    rules — None for any aspect not in ``record.observed_aspects``.

    Mask-gating contract (per-aspect, all-or-None):

      * ``kind``       set iff ``ASPECT_EVENT_KIND`` in observed_aspects
      * ``subjects``   set iff ``ASPECT_SUBJECT``    in observed_aspects
      * ``actor_id``   set iff ``ASPECT_ACTOR_ID``   in observed_aspects
      * ``actor_kind`` set iff ``ASPECT_ACTOR_KIND`` in observed_aspects
      * ``location``   set iff ``ASPECT_LOCATION``   in observed_aspects
      * ``event_id``     ALWAYS set (back-reference id, not an aspect)
      * ``tick_observed`` ALWAYS set (record metadata, not event payload)
    """

    event_id: int
    tick_observed: int
    kind: Optional[str]
    subjects: Optional[tuple[EntityHandle, ...]]
    actor_id: Optional[EntityHandle]
    actor_kind: Optional[str]
    location: Optional[tuple[int, int]]


def read_belief_inputs(world, record: WitnessRecord) -> BeliefInputs:
    """Pure function. Reads ``world.ledger.get(record.event_id)`` and returns
    ``BeliefInputs`` with each field set ONLY if the corresponding aspect is
    in ``record.observed_aspects``. Mask is the gate (D035 principle); the
    returned struct exposes only mask-visible fields.

    THE ONLY production code path that may dereference a ledger Event for
    belief purposes. Any other ``ledger.get(...)`` access in belief-domain
    code reopens D082 (re-open trigger O).

    NOT called by narration helpers. NOT called by behavior systems.
    """
    event = world.ledger.get(record.event_id)
    aspects = set(record.observed_aspects)

    kind = event.kind if ASPECT_EVENT_KIND in aspects else None
    subjects = event.subjects if ASPECT_SUBJECT in aspects else None
    actor_id = event.actor if ASPECT_ACTOR_ID in aspects else None

    actor_kind: Optional[str] = None
    if ASPECT_ACTOR_KIND in aspects:
        if event.actor is not None:
            sid = world.get_component(event.actor, SpeciesId)
            actor_kind = sid.name if sid else "unknown"
        else:
            actor_kind = None

    location = event.location if ASPECT_LOCATION in aspects else None

    return BeliefInputs(
        event_id=record.event_id,
        tick_observed=record.observed_at_tick,
        kind=kind,
        subjects=subjects,
        actor_id=actor_id,
        actor_kind=actor_kind,
        location=location,
    )


# ---------------------------------------------------------------------------
# Identity (typed, structurally non-int)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BeliefKey:
    """Typed identity of a BeliefRecord. Structurally non-int."""

    observer: EntityHandle
    about_event_id: int
    interpretation_version: int


def belief_key(record: "BeliefRecord", observer: EntityHandle) -> BeliefKey:
    """Construct a deterministic BeliefKey for a record. Pure function."""
    return BeliefKey(
        observer=observer,
        about_event_id=record.about_event_id,
        interpretation_version=record.interpretation_version,
    )


# ---------------------------------------------------------------------------
# Components — BeliefRecord (D083 v3: 11 fields)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BeliefRecord:
    """One observer's interpretation of one witnessed event.

    Identity: ``BeliefKey(observer, about_event_id, interpretation_version)``.

    D082 fields (7): about_event_id, formed_at_tick, confidence, known_aspects,
                     attribution_override, attribution_rule, interpretation_version.
    D083 fields (4): source_class, source_observer, hop_count, about_event_kind.

    Naming discipline:
      ``about_event_id`` (NEVER plain ``event_id``) — re-open trigger V.
      ``about_event_kind`` (NEVER plain ``event_kind``) — re-open trigger V extended.
    """

    # D082 fields
    about_event_id: int                          # back-reference, NOT a causal link
    formed_at_tick: int
    confidence: int                              # 0..10000
    known_aspects: tuple[str, ...]               # observer-visible aspects at formation
    attribution_override: Optional[EntityHandle]  # interpretation; may diverge from truth
    attribution_rule: str                        # locked v1: MOST_RECENT_SAME_KIND
    interpretation_version: int                  # 0 in v1; reserved for re-interpretation

    # D083 provenance fields (amendment v3)
    source_class: str                            # locked v1: "first_hand" | "second_hand"
    source_observer: Optional[EntityHandle]      # speaker if second_hand else None
    hop_count: int                               # 0 first_hand, 1 second_hand; >1 banned in v1
    about_event_kind: str                        # mask-visible kind at formation


@dataclass(frozen=True, slots=True)
class BeliefIndex:
    """Per-observer index of beliefs. Stored as a component on the observer."""

    records: tuple[BeliefRecord, ...]


# ---------------------------------------------------------------------------
# Validation (D083 v3 amendment-1 — debug helper, not production)
# ---------------------------------------------------------------------------


def validate_belief_record(record: BeliefRecord) -> None:
    """Raise ValueError on malformed provenance. Test/debug helper.

    Production pruning rank-0-demotes malformed records via
    ``source_class_rank``; raise is for fixture / dev-build sanity.
    """
    if record.source_class not in (SOURCE_CLASS_FIRST_HAND, SOURCE_CLASS_SECOND_HAND):
        raise ValueError(f"invalid source_class: {record.source_class!r}")
    if record.hop_count < 0:
        raise ValueError(f"invalid hop_count: {record.hop_count}")
    if record.source_class == SOURCE_CLASS_FIRST_HAND:
        if record.source_observer is not None:
            raise ValueError("first_hand record must have source_observer=None")
        if record.hop_count != 0:
            raise ValueError("first_hand record must have hop_count=0")
    else:  # second_hand
        if record.source_observer is None:
            raise ValueError("second_hand record must have non-None source_observer")
        if record.hop_count != 1:
            raise ValueError("second_hand record must have hop_count=1 in v1")
    if record.about_event_kind not in PHASE_4_D081_WITNESSED_KINDS:
        raise ValueError(f"about_event_kind not in 6 D081 kinds: {record.about_event_kind!r}")


# ---------------------------------------------------------------------------
# Pruning (D083 v3 — shared module-level function, source-class-aware)
# ---------------------------------------------------------------------------


def source_class_rank(record: BeliefRecord) -> int:
    """Pruning priority. Lower rank drops first; higher survives.

    Tier 0: malformed / unknown source_class (drops first).
    Tier 1: second_hand.
    Tier 2: first_hand.

    Maps malformed records to rank 0 so they ALWAYS drop before any valid
    first-hand record. Confidence does not outweigh rank.
    """
    sc = record.source_class
    if sc == SOURCE_CLASS_FIRST_HAND:
        return 2
    if sc == SOURCE_CLASS_SECOND_HAND:
        return 1
    return 0


def _drop_key(b: BeliefRecord) -> tuple[int, int, int, int]:
    """Within-rank drop ordering — drop ASC. Lowest first.

    (confidence ASC, has_attribution_override DESC=1 first,
     formed_at_tick ASC, about_event_id ASC).

    Override-bearing survives ties via the second tuple element: (1 if
    override else 0) — bare records sort lower (drop first).
    """
    return (
        b.confidence,
        1 if b.attribution_override is not None else 0,
        b.formed_at_tick,
        b.about_event_id,
    )


def _rank_aware_drop_key(b: BeliefRecord) -> tuple[int, int, int, int, int]:
    """Combined sort key: rank dominates; within rank, _drop_key order."""
    rk = source_class_rank(b)
    inner = _drop_key(b)
    return (rk, *inner)


def _family_for_record(
    record: BeliefRecord,
    family_by_kind: dict[str, str],
) -> Optional[str]:
    """Family classification via the D083 ``about_event_kind`` field.

    No witness lookup. No ledger deref. Pruning works after the underlying
    witness has been pruned away on the observer side (orphan-belief rescue).
    """
    return family_by_kind.get(record.about_event_kind)


def prune_belief_index(
    candidate_records: list[BeliefRecord],
    family_by_kind: dict[str, str],
    family_quotas: dict[str, int],
    second_hand_quota: int = TESTIMONY_SECOND_HAND_QUOTA,
    max_records: int = BELIEF_MAX_RECORDS_PER_OBSERVER,
) -> tuple[BeliefRecord, ...]:
    """Source-class-aware pruning shared by BeliefFormationSystem and
    TestimonySystem. Pure function; same input produces same output.

    Algorithm:
      Step 1 — second-hand global quota: drop second_hand by _drop_key ASC
        until count(second_hand) <= second_hand_quota. First_hand untouched.
      Step 2 — family quotas: per family, drop by (source_class_rank, _drop_key)
        ASC until family count <= quota. Malformed → second_hand → first_hand.
      Step 3 — global cap: drop by (source_class_rank, _drop_key) ASC until
        total count <= max_records.

    Invariants after pruning:
      count(records) <= max_records
      count(second_hand) <= second_hand_quota
      For every family + drop scope: no first_hand dropped while any
      second_hand in same family/scope survives.
    """
    records = list(candidate_records)

    # Step 1: second-hand global quota.
    second = [r for r in records if r.source_class == SOURCE_CLASS_SECOND_HAND]
    if len(second) > second_hand_quota:
        second_sorted = sorted(second, key=_drop_key)
        keep_set = set(id(r) for r in second_sorted[-second_hand_quota:])
        records = [r for r in records
                   if r.source_class != SOURCE_CLASS_SECOND_HAND or id(r) in keep_set]

    # Step 2: family quotas (rank-aware).
    if family_quotas:
        by_family: dict[Optional[str], list[BeliefRecord]] = {}
        unknown: list[BeliefRecord] = []
        for r in records:
            fam = _family_for_record(r, family_by_kind)
            if fam is None:
                unknown.append(r)
            else:
                by_family.setdefault(fam, []).append(r)

        survivors: list[BeliefRecord] = list(unknown)
        for fam in sorted(by_family.keys()):
            recs = by_family[fam]
            cap = family_quotas.get(fam)
            if cap is None or len(recs) <= cap:
                survivors.extend(recs)
                continue
            recs_sorted = sorted(recs, key=_rank_aware_drop_key)
            survivors.extend(recs_sorted[-cap:])
        records = survivors

    # Step 3: global cap (rank-aware).
    if len(records) > max_records:
        records.sort(key=_rank_aware_drop_key)
        records = records[-max_records:]

    # Stable iteration order for deterministic output.
    records.sort(key=lambda b: (b.formed_at_tick, b.about_event_id))
    return tuple(records)


# ---------------------------------------------------------------------------
# Attribution rule (locked v1: MOST_RECENT_SAME_KIND)
# ---------------------------------------------------------------------------


def _apply_most_recent_same_kind(
    world,
    observer: EntityHandle,
    current: WitnessRecord,
    current_inputs: BeliefInputs,
    wlog: WitnessLog,
) -> Optional[EntityHandle]:
    """Locked v1 attribution rule.

    Trigger: actor_kind visible AND actor_id hidden on current witness.
    Deterministic prior ordering: strict (observed_at_tick, event_id) <.
    Self-attribution exclusion. No-fallback rule on no-prior-match.
    """
    if current_inputs.actor_kind is None:
        return None
    if current_inputs.actor_id is not None:
        return None

    target_key = (current.observed_at_tick, current.event_id)
    candidates = [
        r for r in wlog.records
        if (r.observed_at_tick, r.event_id) < target_key
    ]
    candidates.sort(
        key=lambda r: (r.observed_at_tick, r.event_id),
        reverse=True,
    )
    for r in candidates:
        prior_inputs = read_belief_inputs(world, r)
        if prior_inputs.actor_kind is None:
            continue
        if prior_inputs.actor_kind != current_inputs.actor_kind:
            continue
        if prior_inputs.actor_id is None:
            continue
        if prior_inputs.actor_id == observer:
            continue
        return prior_inputs.actor_id
    return None


# ---------------------------------------------------------------------------
# System: BeliefFormationSystem (D082 + D083 amendment)
# ---------------------------------------------------------------------------


class BeliefFormationSystem(System):
    """Form first-hand BeliefRecords from prior-tick-committed WitnessRecords.

    D083 amendment (v3): on first-hand formation at tick T, if observer's
    BeliefIndex contains a record with the same BeliefKey AND
    ``source_class == "second_hand"``, REPLACE it with the new first-hand
    record. First-hand supersedes hearsay; audit metadata is NOT preserved.

    Phase ordering: registered AFTER PerceptionSystem in BOOKKEEPING. Belief
    lags witness by exactly one tick (engine snapshot semantics).
    """

    phase = Phase.BOOKKEEPING

    reads = frozenset({Position, Vitality, WitnessLog, BeliefIndex, SpeciesId})
    writes = frozenset({BeliefIndex})
    emits = frozenset()
    consumes = PHASE_4_D081_WITNESSED_KINDS

    def __init__(
        self,
        max_records_per_observer: int = BELIEF_MAX_RECORDS_PER_OBSERVER,
        family_by_kind: dict[str, str] | None = None,
        family_quotas: dict[str, int] | None = None,
        second_hand_quota: int = TESTIMONY_SECOND_HAND_QUOTA,
    ) -> None:
        self.max_records = max_records_per_observer
        self.family_by_kind = (
            dict(family_by_kind) if family_by_kind is not None
            else dict(D081_FAMILY_BY_KIND)
        )
        self.family_quotas = (
            dict(family_quotas) if family_quotas is not None
            else dict(D081_FAMILY_QUOTAS)
        )
        self.second_hand_quota = second_hand_quota

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []
        for observer, _obs_pos, vit in ctx.world.query(Position, Vitality):
            if vit.value <= 0:
                continue
            wlog = ctx.world.get_component(observer, WitnessLog)
            if wlog is None or not wlog.records:
                continue

            existing_index = ctx.world.get_component(observer, BeliefIndex)
            existing_records: list[BeliefRecord] = (
                list(existing_index.records) if existing_index else []
            )
            existing_by_key: dict[tuple[EntityHandle, int, int], BeliefRecord] = {}
            for br in existing_records:
                existing_by_key[
                    (observer, br.about_event_id, br.interpretation_version)
                ] = br

            new_first_hand: list[BeliefRecord] = []
            replace_keys: set[tuple[EntityHandle, int, int]] = set()
            for r in wlog.records:
                key = (observer, r.event_id, 0)
                existing_at_key = existing_by_key.get(key)
                if existing_at_key is not None and \
                        existing_at_key.source_class == SOURCE_CLASS_FIRST_HAND:
                    # Idempotent re-formation; D082 existing behavior.
                    continue

                inputs = read_belief_inputs(ctx.world, r)
                # Source-kind guard: D082 forms beliefs ONLY for the locked
                # 6 D081 kinds. Defense-in-depth vs future PerceptionSystem
                # configured with extended witnessed_kinds.
                if inputs.kind is None:
                    continue
                if inputs.kind not in PHASE_4_D081_WITNESSED_KINDS:
                    continue

                attribution = _apply_most_recent_same_kind(
                    ctx.world, observer, r, inputs, wlog
                )
                new_record = BeliefRecord(
                    about_event_id=r.event_id,
                    formed_at_tick=ctx.tick,
                    confidence=r.confidence,
                    known_aspects=r.observed_aspects,
                    attribution_override=attribution,
                    attribution_rule=ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND,
                    interpretation_version=0,
                    source_class=SOURCE_CLASS_FIRST_HAND,
                    source_observer=None,
                    hop_count=0,
                    about_event_kind=inputs.kind,
                )
                new_first_hand.append(new_record)
                # D083 v3 blocker-2: first-hand replaces existing second-hand.
                if existing_at_key is not None and \
                        existing_at_key.source_class == SOURCE_CLASS_SECOND_HAND:
                    replace_keys.add(key)

            if not new_first_hand:
                continue

            # Drop any existing record whose key is being replaced by a new
            # first-hand formation. Then merge new + (filtered) existing.
            kept_existing = [
                br for br in existing_records
                if (observer, br.about_event_id, br.interpretation_version)
                not in replace_keys
            ]
            merged = list(kept_existing) + new_first_hand

            pruned = prune_belief_index(
                merged,
                family_by_kind=self.family_by_kind,
                family_quotas=self.family_quotas,
                second_hand_quota=self.second_hand_quota,
                max_records=self.max_records,
            )
            if existing_index is None:
                out.append(AddComponent(observer, BeliefIndex(records=pruned)))
            else:
                out.append(UpdateComponent(observer, BeliefIndex(records=pruned)))
        return out

    # ------------------------------------------------------------------
    # Backward-compat delegates (legacy D082 test API stayed on the system
    # before D083 v3 extracted pruning to a module-level function).
    # ------------------------------------------------------------------

    @staticmethod
    def _drop_key(b: BeliefRecord) -> tuple[int, int, int, int]:
        """Delegate to module-level ``_drop_key`` (within-rank ordering)."""
        return _drop_key(b)

    def _merge_and_prune(
        self,
        existing: BeliefIndex | None,
        new_records: list[BeliefRecord],
        world=None,
        wlog: WitnessLog | None = None,
    ) -> tuple[BeliefRecord, ...]:
        """Delegate to module-level ``prune_belief_index``.

        ``world`` / ``wlog`` are accepted for legacy compatibility but
        unused: D083 v3 reads family classification from
        ``BeliefRecord.about_event_kind`` directly, no witness lookup.
        """
        merged: list[BeliefRecord] = (
            list(existing.records) if existing else []
        )
        merged.extend(new_records)
        return prune_belief_index(
            merged,
            family_by_kind=self.family_by_kind,
            family_quotas=self.family_quotas,
            second_hand_quota=self.second_hand_quota,
            max_records=self.max_records,
        )
