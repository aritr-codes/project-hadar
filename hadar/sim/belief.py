"""D082: Belief v1 (D036 v0) — observer-relative interpretation index.

Authoritative spec: ``D082_SPEC_DRAFT.md`` v3 (Codex GREEN-LIGHT v3, thread
``019df8b4-ab35-7202-9dc0-ee19cac5d150``).

Witness = perception (mask-gated facts).
Belief = interpretation (may diverge from objective truth).

v1 produces ONE class of structural divergence — attribution under partial
observation — through ONE locked deterministic rule
(``MOST_RECENT_SAME_KIND``).

Hard constraints (locked):
  * Input ONLY from D081 ``WitnessRecord``s, ONLY through ``read_belief_inputs``.
  * Source kinds = the 6 D081 kinds.
  * NO D080/D078 events. NO testimony. NO rumor. NO cross-site spread.
  * NO INTENT reads. NO behavior reads. Belief is index-only.
  * NO Belief data in D076/D078/D079/D080 causal walks.
  * Gate 1 untouched. Belief locality is gated by WitnessLog mask geometry
    alone (Chebyshev distance vs ``Senses.sight_radius``). No
    ``settlement_query`` import.
  * Belief NEVER becomes objective truth, NEVER mirrors event payload, NEVER
    leaks mask-hidden aspects.

One-tick lag: per ``hadar/tick.py:_run_phase`` snapshot semantics, all systems
in a phase run on phase-start state and commits apply afterward in declared
order. ``BeliefFormationSystem`` at tick T cannot see ``PerceptionSystem``'s
tick-T witness writes; belief lags witness by exactly one tick.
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

#: Cap on BeliefRecords retained per observer. Matches D081 witness cap; the
#: two caps are independent (one observer can hold 64 witness records AND 64
#: belief records).
BELIEF_MAX_RECORDS_PER_OBSERVER: int = 64

#: Locked v1 attribution rule id, written into every BeliefRecord.
#: Adding a second rule reopens D082 (re-open trigger F).
ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND: str = "MOST_RECENT_SAME_KIND"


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
        # Resolve species via SpeciesId, not specific identity. Mirrors
        # narrate logic. SpeciesId is declared in BeliefFormationSystem.reads
        # for honest contract reflection of this transitive component access.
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
# Identity (Codex amendments #1 + spec-pass #2 — typed, non-int)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BeliefKey:
    """Typed identity of a BeliefRecord.

    Structurally non-int — cannot be silently inserted into a
    ``tuple[int, ...]`` ledger cause field. The type system rejects assignment
    of ``BeliefKey`` to ``int`` / ``Optional[int]`` / ``tuple[int, ...]``,
    enforcing the witness-vs-belief id-space separation at the type boundary
    rather than by convention.
    """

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
# Components
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BeliefRecord:
    """One observer's interpretation of one witnessed event.

    Identity is ``BeliefKey(observer, about_event_id, interpretation_version)``
    — a typed value DISTINCT from ``event_id: int``. Causal walkers cannot
    confuse a BeliefRecord with the underlying ledger Event because
    ``BeliefKey`` is not assignment-compatible with ``int``.

    Naming discipline: the field is ``about_event_id`` (with the ``about_``
    prefix), NEVER plain ``event_id``, to prevent grep/refactor-time collapse
    with ledger event_ids (re-open trigger V).
    """

    about_event_id: int                         # back-reference, NOT a causal link
    formed_at_tick: int
    confidence: int                             # 0..10000, derived from witness confidence
    known_aspects: tuple[str, ...]              # observer-visible aspects at formation
    attribution_override: Optional[EntityHandle]  # belief's interpretation, may diverge
    attribution_rule: str                       # locked rule id; v1: MOST_RECENT_SAME_KIND
    interpretation_version: int                 # 0 in v1; reserved for re-interpretation


@dataclass(frozen=True, slots=True)
class BeliefIndex:
    """Per-observer index of beliefs. Stored as a component on the observer.

    NEVER stored as ledger events. Walks distinguish 'objective ledger event'
    from 'belief about an event' STRUCTURALLY:
      * BeliefRecords live in components; ledger Events live in the Ledger.
      * BeliefKey is a frozen dataclass; event_id is ``int``. The two id
        spaces cannot collide because BeliefKey is not assignment-compatible
        with ``int``.
    """

    records: tuple[BeliefRecord, ...]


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

    Trigger condition: ``actor_kind`` visible AND ``actor_id`` hidden on the
    current witness. Site_actor masks deliberately omit ``actor_kind``, so
    site_actor records never satisfy the trigger.

    Deterministic prior ordering: strict
    ``(prior.observed_at_tick, prior.event_id) <
      (current.observed_at_tick, current.event_id)``.

    Iterate strictly-prior records DESC by ``(observed_at_tick, event_id)``.
    First prior with same ``actor_kind`` AND visible ``actor_id`` AND
    ``actor_id != observer`` wins; ``attribution_override`` is set to that
    prior's ``actor_id``.

    Self-attribution exclusion: prior records whose ``actor_id`` equals the
    observer are skipped (re-open trigger Q for v2 admission).

    No-fallback rule: when no prior matches, ``attribution_override = None``.
    The rule MUST NEVER fall back to ``event.actor`` (re-open trigger P).
    """
    if current_inputs.actor_kind is None:
        return None
    if current_inputs.actor_id is not None:
        # Full identity already known; rule does not fire.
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
            # Self-attribution exclusion (v1).
            continue
        return prior_inputs.actor_id
    return None


# ---------------------------------------------------------------------------
# System: BeliefFormationSystem
# ---------------------------------------------------------------------------


class BeliefFormationSystem(System):
    """Form BeliefRecords from prior-tick-committed WitnessRecords.

    Phase ordering: registered AFTER PerceptionSystem in BOOKKEEPING. Per
    ``hadar/tick.py:_run_phase`` semantics, all systems in a phase run on the
    phase-start snapshot before commits apply. Therefore PerceptionSystem's
    tick-T witness writes are NOT visible to BeliefFormationSystem at tick
    T's BOOKKEEPING — they commit at end of tick T and become visible at
    tick T+1.

    Belief lags witness by exactly one tick. Conceptually consistent with
    "perceptual processing latency": the observer perceives at tick T (witness
    write), interprets at tick T+1 (belief formation). Phase 5+ may revisit
    if real-time interpretation becomes necessary.

    No INTENT consumer. No event emission. No world mutation outside returned
    commands.
    """

    phase = Phase.BOOKKEEPING

    # System contract — five fields per hadar/system.py. Reads include all
    # components touched directly OR transitively (via read_belief_inputs).
    # `SpeciesId` is read transitively when ASPECT_ACTOR_KIND is in a
    # WitnessRecord's observed_aspects (read_belief_inputs resolves
    # event.actor's species). `Senses` is intentionally NOT in the reads
    # set — D082 v1 does not consult sight_radius or any Senses field;
    # the witness mask is pre-computed by PerceptionSystem and the rule
    # operates over WitnessRecord.observed_aspects directly. Spec narrowing
    # documented in DECISIONS.md D082 SHIPPED note.
    reads = frozenset({Position, Vitality, WitnessLog, BeliefIndex, SpeciesId})
    writes = frozenset({BeliefIndex})
    emits = frozenset()
    # `consumes` declares the 6 D081 kinds because `read_belief_inputs`
    # dereferences ledger Events for them. Per `hadar/system.py` field doc
    # ("consumes — event kinds it reads from the ledger this tick"),
    # indexed/handle-mediated dereferences still count as consumption.
    consumes = PHASE_4_D081_WITNESSED_KINDS

    def __init__(
        self,
        max_records_per_observer: int = BELIEF_MAX_RECORDS_PER_OBSERVER,
        family_by_kind: dict[str, str] | None = None,
        family_quotas: dict[str, int] | None = None,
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

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        """Real HADAR System API: returns Iterable[Command]; never mutates
        ``ctx.world`` directly. Phase commit applies returned commands.
        """
        out: list[Command] = []
        for observer, _obs_pos, vit in ctx.world.query(Position, Vitality):
            if vit.value <= 0:
                continue
            wlog = ctx.world.get_component(observer, WitnessLog)
            if wlog is None or not wlog.records:
                continue

            existing_index = ctx.world.get_component(observer, BeliefIndex)
            existing_keys: set[tuple[EntityHandle, int, int]] = set()
            if existing_index is not None:
                for br in existing_index.records:
                    existing_keys.add(
                        (observer, br.about_event_id, br.interpretation_version)
                    )

            new_beliefs: list[BeliefRecord] = []
            for r in wlog.records:
                key = (observer, r.event_id, 0)
                if key in existing_keys:
                    continue
                inputs = read_belief_inputs(ctx.world, r)
                # Source-kind guard (defense-in-depth): D082 forms beliefs
                # ONLY for the locked 6 D081 kinds. PerceptionSystem default
                # writes only those, but a future PerceptionSystem instance
                # constructed with an extended `witnessed_kinds` set could
                # leak non-D081 records into observer WitnessLogs. This guard
                # is the structural backstop. A WitnessRecord whose kind is
                # hidden by mask (inputs.kind is None) is also skipped —
                # belief formation requires the observer to know what kind
                # of event happened.
                if inputs.kind is None:
                    continue
                if inputs.kind not in PHASE_4_D081_WITNESSED_KINDS:
                    continue
                attribution = _apply_most_recent_same_kind(
                    ctx.world, observer, r, inputs, wlog
                )
                new_beliefs.append(
                    BeliefRecord(
                        about_event_id=r.event_id,
                        formed_at_tick=ctx.tick,
                        confidence=r.confidence,
                        known_aspects=r.observed_aspects,
                        attribution_override=attribution,
                        attribution_rule=ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND,
                        interpretation_version=0,
                    )
                )

            if not new_beliefs:
                continue

            merged = self._merge_and_prune(
                existing_index, new_beliefs, ctx.world, wlog
            )
            if existing_index is None:
                out.append(AddComponent(observer, BeliefIndex(records=merged)))
            else:
                out.append(
                    UpdateComponent(observer, BeliefIndex(records=merged))
                )
        return out

    # ------------------------------------------------------------------
    # Pruning (Codex spec-pass amendment #3, v2-corrected tuple order)
    # ------------------------------------------------------------------

    def _family_for_belief(
        self,
        belief: BeliefRecord,
        witness_by_id: dict[int, WitnessRecord],
        world,
    ) -> Optional[str]:
        """Classify a belief's family via observer's witness record + the
        mask-safe accessor. Falls back to None if the witness was already
        pruned (orphan belief).
        """
        wr = witness_by_id.get(belief.about_event_id)
        if wr is None:
            return None
        kind = read_belief_inputs(world, wr).kind
        if kind is None:
            return None
        return self.family_by_kind.get(kind)

    @staticmethod
    def _drop_key(b: BeliefRecord) -> tuple[int, int, int, int]:
        """Pruning sort key — drop ASC. Lowest first dropped.

        Order: confidence dominates; at equal confidence, override-bearing
        survives (False=0 sorts before True=1 → bare drops first); then
        oldest tick first; final tiebreak lowest about_event_id.
        """
        return (
            b.confidence,
            1 if b.attribution_override is not None else 0,
            b.formed_at_tick,
            b.about_event_id,
        )

    def _merge_and_prune(
        self,
        existing: BeliefIndex | None,
        new_records: list[BeliefRecord],
        world,
        wlog: WitnessLog,
    ) -> tuple[BeliefRecord, ...]:
        merged: list[BeliefRecord] = (
            list(existing.records) if existing else []
        )
        merged.extend(new_records)

        witness_by_id: dict[int, WitnessRecord] = {
            wr.event_id: wr for wr in wlog.records
        }

        if (
            len(merged) <= self.max_records
            and not self._any_family_overflow(merged, witness_by_id, world)
        ):
            merged.sort(key=lambda b: (b.formed_at_tick, b.about_event_id))
            return tuple(merged)

        by_family: dict[Optional[str], list[BeliefRecord]] = {}
        for b in merged:
            fam = self._family_for_belief(b, witness_by_id, world)
            by_family.setdefault(fam, []).append(b)

        survivors: list[BeliefRecord] = []
        for fam in sorted(by_family.keys(), key=lambda x: (x is None, x or "")):
            recs = by_family[fam]
            cap = self.family_quotas.get(fam) if fam is not None else None
            if cap is None or len(recs) <= cap:
                survivors.extend(recs)
                continue
            recs_sorted = sorted(recs, key=self._drop_key)
            survivors.extend(recs_sorted[-cap:])

        if len(survivors) > self.max_records:
            survivors.sort(key=self._drop_key)
            survivors = survivors[-self.max_records:]

        survivors.sort(key=lambda b: (b.formed_at_tick, b.about_event_id))
        return tuple(survivors)

    def _any_family_overflow(
        self,
        merged: list[BeliefRecord],
        witness_by_id: dict[int, WitnessRecord],
        world,
    ) -> bool:
        if not self.family_quotas:
            return False
        counts: dict[str, int] = {}
        for b in merged:
            fam = self._family_for_belief(b, witness_by_id, world)
            if fam is None:
                continue
            counts[fam] = counts.get(fam, 0) + 1
            if counts[fam] > self.family_quotas.get(fam, 1 << 30):
                return True
        return False
