"""D083: Testimony v1 (D037 v1) — second-hand BeliefRecord propagation.

Authoritative spec: ``D083_SPEC_DRAFT.md`` v3 (Codex GREEN-LIGHT v3, thread
``019dfc07-6af9-7dd0-b351-6af72e2ec386``).

Witness = first-hand perception (D035 / D081 substrate).
Belief = first-hand interpretation (D082 / D036 substrate).
Testimony = second-hand belief from speaker -> listener (D083 / D037).

Hard constraints (locked):
  * Output: BeliefRecord on listener with source_class="second_hand".
    NEVER first-hand record. NEVER ledger event.
  * Intra-site by Position-only Chebyshev gate. NO site-membership query.
    NO perception-component cap (D083 v3 blocker-5 — pure radius).
  * One-hop only (hop_count <= 1). Multi-hop = future Rumor v1.
  * No INTENT reads. No behavior reads. No RNG. No ledger deref.
  * No participation in D076/D078/D079/D080 causal walks.
  * Player-not-privileged.
  * Singleton system: at most one TestimonySystem instance per world.

Two-tick lag from perception:
  Tick T:   first-hand perception layer commits its records.
  Tick T+1: BeliefFormationSystem writes first-hand BeliefRecord.
  Tick T+2: TestimonySystem propagates first-hand belief to listeners
            within TESTIMONY_RADIUS Chebyshev.
"""

from typing import Iterable, Optional

from hadar.command import AddComponent, Command, UpdateComponent
from hadar.entity import EntityHandle
from hadar.errors import SystemContractError
from hadar.phase import Phase
from hadar.system import System, SystemContext

from .belief import (
    BELIEF_MAX_RECORDS_PER_OBSERVER,
    BeliefIndex,
    BeliefRecord,
    SOURCE_CLASS_FIRST_HAND,
    SOURCE_CLASS_SECOND_HAND,
    TESTIMONY_SECOND_HAND_QUOTA,
    prune_belief_index,
)
from .components import Position, Vitality, WitnessLog
from .perception_system import (
    D081_FAMILY_BY_KIND,
    D081_FAMILY_QUOTAS,
    PHASE_4_D081_WITNESSED_KINDS,
)


# ---------------------------------------------------------------------------
# Constants (locked v1)
# ---------------------------------------------------------------------------

#: Local-contact Chebyshev radius for testimony propagation. Strictly tighter
#: than SITE_PROXIMITY_RADIUS=4 (D081). Pure positional cap; no per-observer
#: perception radius modulation (D083 v3 blocker-5).
TESTIMONY_RADIUS: int = 2

#: Floor for second-hand confidence. Records below this are dropped at
#: insert time, never inserted, never pruned.
TESTIMONY_CONFIDENCE_FLOOR: int = 1500   # 0..10000

#: Multiplicative integer decay numerator (denominator 10000).
#: listener_conf = floor(speaker_conf * NUM // DEN).
TESTIMONY_CONFIDENCE_DECAY_NUM: int = 7000
TESTIMONY_CONFIDENCE_DECAY_DEN: int = 10000

#: Per-tick speaker insertion budget. Cascade explosion prevented at listener
#: side by per-(listener, event) de-dupe; speaker side bounds per-speaker fan.
TESTIMONY_MAX_INSERTIONS_PER_SPEAKER_PER_TICK: int = 4

#: Hop-count cap. v1 is strict one-hop. Raising re-opens D083 + requires
#: lineage redesign (re-open trigger D083-A).
TESTIMONY_MAX_HOPS_V1: int = 1


# ---------------------------------------------------------------------------
# Singleton enforcement helper (D083 v3 amendment-3 — isinstance, not type())
# ---------------------------------------------------------------------------


def assert_singleton_testimony_system(systems: Iterable["System"]) -> None:
    """Raise SystemContractError if more than one TestimonySystem instance
    (or subclass thereof) is in ``systems``.

    Uses isinstance() so subclasses cannot bypass via ``type(s) is ...``
    equality. A future ``ResidentTestimonySystem(TestimonySystem)`` would
    still trip the guard.
    """
    count = sum(1 for s in systems if isinstance(s, TestimonySystem))
    if count > 1:
        raise SystemContractError(
            f"At most one TestimonySystem (or subclass) permitted; found {count}. "
            f"D083 singleton invariant: whole-component UpdateComponent(BeliefIndex) "
            f"writes would clobber if multiple instances ran in the same phase."
        )


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------


def _chebyshev(a: Position, b: Position) -> int:
    return max(abs(a.x - b.x), abs(a.y - b.y))


def _contact(
    speaker: EntityHandle,
    speaker_pos: Position,
    speaker_vit: Vitality,
    listener: EntityHandle,
    listener_pos: Position,
    listener_vit: Vitality,
) -> bool:
    """Pure Chebyshev local-contact predicate."""
    if speaker == listener:
        return False
    if speaker_vit.value <= 0 or listener_vit.value <= 0:
        return False
    return _chebyshev(speaker_pos, listener_pos) <= TESTIMONY_RADIUS


# ---------------------------------------------------------------------------
# System: TestimonySystem
# ---------------------------------------------------------------------------


class TestimonySystem(System):
    """Cross-observer second-hand belief propagation. One-hop, intra-site.

    Output: BeliefRecord on listener with source_class="second_hand". Never
    first-hand record. Never ledger event. Never modifies speaker.

    Phase ordering: BOOKKEEPING after BeliefFormationSystem. Reads phase-start
    BeliefIndex snapshots (engine semantics). Two-tick lag from perception.
    """

    # Pytest collection guard: class name starts with "Testi" — pytest treats
    # any class starting with "Test" as a potential test container. This
    # marker prevents that.
    __test__ = False

    phase = Phase.BOOKKEEPING

    def validate_registration(self, existing_systems) -> None:
        """D083 amendment v3-3: enforce singleton invariant at TickScheduler
        registration time. Production-real, not helper-only — without this
        override, the scheduler would accept TestimonySystem + subclass
        pairs and clobber whole-component UpdateComponent(BeliefIndex)
        writes.

        Uses ``isinstance()`` so subclasses cannot bypass the guard via
        ``type(s) is TestimonySystem`` equality. Raises SystemContractError
        if any prior registered system is also a TestimonySystem (or
        subclass).
        """
        # +1 for self being registered after this call returns; reject if
        # any prior system is already a TestimonySystem (or subclass).
        assert_singleton_testimony_system([*existing_systems, self])

    # Listener perception cap deliberately NOT included in reads (D083 v3
    # blocker-5 — pure Chebyshev predicate, no per-observer radius).
    # WitnessLog added by D083 closeout-fix-2: listener-busy gate reads
    # WitnessLog to detect pending first-hand formation (no ledger deref).
    reads = frozenset({Position, Vitality, BeliefIndex, WitnessLog})
    writes = frozenset({BeliefIndex})
    emits = frozenset()
    # No ledger deref. Copies BeliefRecord fields from speaker.
    consumes = frozenset()

    def __init__(
        self,
        radius: int = TESTIMONY_RADIUS,
        confidence_floor: int = TESTIMONY_CONFIDENCE_FLOOR,
        decay_num: int = TESTIMONY_CONFIDENCE_DECAY_NUM,
        decay_den: int = TESTIMONY_CONFIDENCE_DECAY_DEN,
        max_insertions_per_speaker_per_tick: int = TESTIMONY_MAX_INSERTIONS_PER_SPEAKER_PER_TICK,
        max_records_per_observer: int = BELIEF_MAX_RECORDS_PER_OBSERVER,
        second_hand_quota: int = TESTIMONY_SECOND_HAND_QUOTA,
        family_by_kind: dict[str, str] | None = None,
        family_quotas: dict[str, int] | None = None,
    ) -> None:
        self.radius = radius
        self.confidence_floor = confidence_floor
        self.decay_num = decay_num
        self.decay_den = decay_den
        self.max_insertions = max_insertions_per_speaker_per_tick
        self.max_records = max_records_per_observer
        self.second_hand_quota = second_hand_quota
        self.family_by_kind = (
            dict(family_by_kind) if family_by_kind is not None
            else dict(D081_FAMILY_BY_KIND)
        )
        self.family_quotas = (
            dict(family_quotas) if family_quotas is not None
            else dict(D081_FAMILY_QUOTAS)
        )

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        # Snapshot speakers + listeners from phase-start state.
        # Speakers: alive entities with at least one transmittable belief.
        # Listeners: alive entities (any).
        agents: list[tuple[EntityHandle, Position, Vitality]] = []
        for handle, pos, vit in ctx.world.query(Position, Vitality):
            if vit.value <= 0:
                continue
            agents.append((handle, pos, vit))

        # Sort agents by handle.id for deterministic iteration.
        agents.sort(key=lambda t: (t[0].id, t[0].generation))

        # D083 closeout-fix-2: listener-busy gate. Skip any listener whose
        # WitnessLog has at least one record whose first-hand BeliefKey
        # (about_event_id, interpretation_version=0) is NOT already present
        # in the listener's first-hand BeliefIndex slice — that listener
        # has pending first-hand formation queued in BeliefFormationSystem
        # this same BOOKKEEPING phase. Both systems would otherwise emit
        # whole-component UpdateComponent / AddComponent on BeliefIndex
        # against the same phase-start snapshot; the later commit
        # (TestimonySystem, registered after BFS) clobbers BFS's new
        # first-hand record (or raises ComponentAlreadyPresentError when
        # the listener has no prior BeliefIndex). Predicate mirrors the
        # KEY-PRESENCE portion of BFS's firing condition without ledger
        # access — preserves `consumes = frozenset()` and the AST guard.
        # BFS additionally filters on `inputs.kind` (ledger deref) to
        # drop hidden-kind / non-D081 records; this gate cannot replicate
        # that without ledger access. Under the current PerceptionSystem
        # contract (consumes = PHASE_4_D081_WITNESSED_KINDS, always
        # includes ASPECT_EVENT_KIND in observed_aspects) every
        # WitnessRecord that reaches a listener IS belief-formable, so
        # the gate is exact in production today. Listener-busy resolves
        # the next tick once BFS's first-hand record commits (key now
        # present, predicate clears, testimony resumes).
        # Documented over-skip risk (Trigger D083-M): a WitnessLog record
        # whose ledger event kind falls outside
        # PHASE_4_D081_WITNESSED_KINDS would never become first-hand and
        # would block testimony for that listener indefinitely. Risk is
        # theoretical for v1 under current PerceptionSystem; if its
        # consumes is ever widened, revisit this predicate.
        busy_listeners: set[EntityHandle] = set()
        for handle, _pos, _vit in agents:
            wlog = ctx.world.get_component(handle, WitnessLog)
            if wlog is None or not wlog.records:
                continue
            bidx = ctx.world.get_component(handle, BeliefIndex)
            first_hand_keys: set[tuple[int, int]] = set()
            if bidx is not None:
                for br in bidx.records:
                    if br.source_class == SOURCE_CLASS_FIRST_HAND:
                        first_hand_keys.add(
                            (br.about_event_id, br.interpretation_version)
                        )
            for r in wlog.records:
                if (r.event_id, 0) not in first_hand_keys:
                    busy_listeners.add(handle)
                    break

        # Build per-listener pending insertions (de-dupe across speakers
        # at insertion time) and per-listener current index snapshot.
        # Pending key: (about_event_id, interpretation_version). Lowest-handle
        # speaker wins ties.
        pending: dict[EntityHandle, dict[tuple[int, int], BeliefRecord]] = {}
        pending_speaker: dict[EntityHandle, dict[tuple[int, int], int]] = {}

        for speaker, sp_pos, sp_vit in agents:
            speaker_idx = ctx.world.get_component(speaker, BeliefIndex)
            if speaker_idx is None:
                continue
            transmittable = [
                b for b in speaker_idx.records
                if self._is_transmittable(b)
            ]
            if not transmittable:
                continue

            insertions_this_speaker = 0
            # Iterate listeners in deterministic order.
            for listener, ls_pos, ls_vit in agents:
                if insertions_this_speaker >= self.max_insertions:
                    break
                if listener in busy_listeners:
                    continue
                if not _contact(
                    speaker, sp_pos, sp_vit,
                    listener, ls_pos, ls_vit,
                ):
                    continue

                listener_existing = ctx.world.get_component(listener, BeliefIndex)
                listener_existing_keys = set()
                if listener_existing is not None:
                    for br in listener_existing.records:
                        listener_existing_keys.add(
                            (br.about_event_id, br.interpretation_version)
                        )

                # Iterate transmittable beliefs in deterministic order
                # (about_event_id ASC); pick beliefs eligible for this
                # listener.
                for B in sorted(transmittable, key=lambda b: b.about_event_id):
                    if insertions_this_speaker >= self.max_insertions:
                        break
                    key = (B.about_event_id, B.interpretation_version)
                    if key in listener_existing_keys:
                        continue
                    decayed = self._decay(B.confidence)
                    if decayed < self.confidence_floor:
                        continue
                    # Tied-tick de-dupe: lowest-speaker-handle wins.
                    prior_speaker_id = pending_speaker.get(listener, {}).get(key)
                    if prior_speaker_id is not None and prior_speaker_id <= speaker.id:
                        # Already claimed by lower-or-equal speaker id.
                        continue
                    new_record = BeliefRecord(
                        about_event_id=B.about_event_id,
                        formed_at_tick=ctx.tick,
                        confidence=decayed,
                        known_aspects=B.known_aspects,
                        attribution_override=B.attribution_override,
                        attribution_rule=B.attribution_rule,
                        interpretation_version=B.interpretation_version,
                        source_class=SOURCE_CLASS_SECOND_HAND,
                        source_observer=speaker,
                        hop_count=1,
                        about_event_kind=B.about_event_kind,
                    )
                    pending.setdefault(listener, {})[key] = new_record
                    pending_speaker.setdefault(listener, {})[key] = speaker.id
                    insertions_this_speaker += 1

        # Build commands: one per listener with at least one new record.
        out: list[Command] = []
        for listener, new_records_by_key in pending.items():
            if not new_records_by_key:
                continue
            existing = ctx.world.get_component(listener, BeliefIndex)
            existing_records = list(existing.records) if existing else []
            new_records = list(new_records_by_key.values())
            merged = existing_records + new_records
            pruned = prune_belief_index(
                merged,
                family_by_kind=self.family_by_kind,
                family_quotas=self.family_quotas,
                second_hand_quota=self.second_hand_quota,
                max_records=self.max_records,
            )
            if existing is None:
                out.append(AddComponent(listener, BeliefIndex(records=pruned)))
            else:
                out.append(UpdateComponent(listener, BeliefIndex(records=pruned)))
        return out

    def _is_transmittable(self, b: BeliefRecord) -> bool:
        """Structural eligibility (D083 v3 amendment-1):
          source_class == "first_hand"
          source_observer is None
          hop_count == 0
          about_event_kind in PHASE_4_D081_WITNESSED_KINDS

        Three of these are defense-in-depth on first-hand records (which
        always have None / 0 if well-formed) — catches malformed records.
        """
        if b.source_class != SOURCE_CLASS_FIRST_HAND:
            return False
        if b.source_observer is not None:
            return False
        if b.hop_count != 0:
            return False
        if b.about_event_kind not in PHASE_4_D081_WITNESSED_KINDS:
            return False
        return True

    def _decay(self, speaker_conf: int) -> int:
        """Multiplicative integer decay. floor(c * NUM // DEN)."""
        return (speaker_conf * self.decay_num) // self.decay_den
