# D082 SPEC DRAFT — Belief v1 (D036 v0)

**Status**: APPROVED v3 — Codex GREEN-LIGHT v3 received (thread `019df8b4-ab35-7202-9dc0-ee19cac5d150`, "no remaining implementability blocker within the D082 boundary"); human approval of v3 spec recorded 2026-05-05. Implementation begins next, pinned to this v3 contract.

**Source / sequence**: D082 ships AFTER D081 SHIPPED + CLOSED (witness substrate). Lifts `D036 (reserved)` — the Belief layer first reserved 2026-04-30 — into a v1 implementation. v0 vs full D036: scope-trimmed per Codex scope-pass thread `019df7d4-991d-7411-8c04-5e8861f32ca9` to "observer-local interpretation index, intra-site, no propagation, no behavior reads." Codex spec-pass v1 returned AMEND with 5 required amendments (folded into v2). Codex spec-pass v2 returned GREEN-LIGHT after a pruning-tuple correction. Human implementability review on v2 returned NO-GO with 5 spec blockers (this v3 corrects).

**Phase context**: Phase 4 next milestone after D080 (faction reputation v1) and D081 (witness expansion v1). Phase-4 exit criterion D076 already MET via D079 (2/3 EMERGENT). D082 is consumer-only over D081's substrate; does NOT alter the phase-4 exit criterion or its harness.

---

## Decision

Ship `BeliefIndex` v1 — a per-observer structural index of interpretations of witnessed events. Belief differs from Witness: Witness is "what I perceived" (mask-gated facts); Belief is "what I think happened" (interpretations that may diverge from objective truth). v1 produces ONE class of structural divergence — attribution under partial observation — through ONE locked deterministic rule, demonstrably reproducible across two co-observers of the same event with different sighting histories.

---

## Hard constraints (non-negotiable, locked from approval brief)

1. Input ONLY from D081 `WitnessRecord`s, ONLY through a mask-safe accessor.
2. Source kinds = the 6 D081 kinds: `died`, `wounded`, `structure_destroyed`, `raid_initiated`, `settlement_founded`, `settlement_abandoned`. No more, no fewer.
3. **No D080 faction events. No D078 supply events. No new event-emit kinds.**
4. **No testimony.** No rumor propagation. No cross-site spread. No cross-observer copy.
5. **No player UI. No INTENT reads. No behavior reads.** Belief is index-only.
6. **No Belief data in `D076` / `D078` / `D079` / `D080` causal walks.** Belief is never a causal ancestor.
7. **Gate 1 untouched.** D082 has ZERO dependency on `present_population(site)` or any other settlement-locality query. The originating witness is gated by D035/D081 mask geometry alone — Chebyshev distance from observer's `Position` to `event.location`, against observer's `Senses.sight_radius`. WitnessLog IS the proximity gate (no record exists for an out-of-range observer; no record means no belief). D082 does not import from `settlement_query.py`, does not call `present_population`, and does not require the observer to have `ResidentOf` or any settlement relation. An observer with no settlement affiliation forms beliefs from their own WitnessLog like any other observer.
8. Witness = perception, Belief = interpretation. Belief MUST NEVER:
    - become objective truth
    - become a second event ledger
    - mirror-copy event payload
    - leak mask-hidden aspects from the underlying objective event

---

## Verified API surfaces (paste-rule per CLAUDE.md API surface paste rule)

```python
# hadar/ledger.py
@dataclass(frozen=True, slots=True)
class Event:
    id: int; tick: int; phase: Phase
    actor: Optional[EntityHandle]
    subjects: tuple[EntityHandle, ...]
    kind: str
    location: Optional[tuple[int, int]]
    direct_causes: tuple[int, ...]; enabling_causes: tuple[int, ...]
    intent_ref: Optional[int]
    outcome_kind: str
    payload: tuple[tuple[str, object], ...]
    mutation_refs: tuple[int, ...]

class Ledger:
    def emit(*, tick, phase, actor, kind, ...) -> Event
    def get(event_id) -> Event
    def by_kind(kind) -> list[Event]
    def causal_ancestors(event_id) -> set[int]
```

```python
# hadar/sim/components.py
ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID, ASPECT_ACTOR_KIND, ASPECT_LOCATION  # frozen vocab

@dataclass(frozen=True, slots=True)
class WitnessRecord:
    event_id: int
    observed_at_tick: int
    confidence: int  # 0..10000
    observed_aspects: tuple[str, ...]

@dataclass(frozen=True, slots=True)
class WitnessLog:
    records: tuple[WitnessRecord, ...]
```

```python
# hadar/sim/perception_system.py
PHASE_4_D081_WITNESSED_KINDS = frozenset({
    "died", "wounded", "structure_destroyed", "raid_initiated",
    "settlement_founded", "settlement_abandoned"})
SITE_ACTOR_KINDS = frozenset({"settlement_abandoned"})
SITE_PROXIMITY_RADIUS = 4
D081_FAMILY_QUOTAS = {"combat": 24, "raid_staging": 8, "structure": 16, "settlement": 16}

class PerceptionSystem(System):
    phase = Phase.BOOKKEEPING
    consumes = PHASE_4_D081_WITNESSED_KINDS
    emits = frozenset()

def narrate_witnessed_event(world, record: WitnessRecord) -> dict:
    """Aspect-gated read for narration purposes. Returns dict subset of
    {event_id, tick_observed, kind, subjects, actor_id, actor_kind, location}
    per record.observed_aspects. Domain: narration / tests."""
```

```python
# hadar/sim/settlement_query.py — NOT IMPORTED by D082 (Gate-1 isolation)
# D082 does NOT call present_population, resident_population, or was_resident_of.
# Belief locality is gated by WitnessLog mask geometry only (Chebyshev distance
# observer.Position → event.location vs observer.Senses.sight_radius). Listed
# here only to make the non-dependency explicit for future reviewers.
```

D036 reserved (verbatim 2026-04-30):
> `Belief(observer, event_id, attribution_override: EntityHandle | None, confidence)` — observer's interpretation that can DIVERGE from objective truth. Putting `attributed_actor` directly in WitnessOf would confuse perception with interpretation; Belief is where conclusions live.

D037 reserved (verbatim 2026-04-30):
> `Testimony(...)` → Belief on listener. Witness reserved for first-hand. Hearsay/gossip flow through Belief. **Out of scope for D082 v1.**

---

## New module: `hadar/sim/belief.py`

### Mask-safe accessor (Codex amendment #3 — domain-separated from narration)

```python
@dataclass(frozen=True, slots=True)
class BeliefInputs:
    """Mask-gated structural read of a WitnessRecord for belief formation.

    Distinct from narrate_witnessed_event by domain: narrate produces a dict
    for narration/tests; BeliefInputs is a typed structural input to the
    interpretation system. Field-by-field gating identical to D035 mask
    rules — None for any aspect not in record.observed_aspects.
    """
    event_id: int
    tick_observed: int
    kind: Optional[str]
    subjects: Optional[tuple[EntityHandle, ...]]
    actor_id: Optional[EntityHandle]
    actor_kind: Optional[str]
    location: Optional[tuple[int, int]]


def read_belief_inputs(world, record: WitnessRecord) -> BeliefInputs:
    """Pure function. Reads world.ledger.get(record.event_id) and returns
    BeliefInputs with each field set ONLY if the corresponding aspect is in
    record.observed_aspects. Mask is the gate (D035 principle); dereferencing
    the event_id is legal here, but the returned struct only exposes
    mask-visible fields. No side effects.

    Mask-gating contract (per-aspect, all-or-None):
      - kind         set iff ASPECT_EVENT_KIND in record.observed_aspects
      - subjects     set iff ASPECT_SUBJECT    in record.observed_aspects
      - actor_id     set iff ASPECT_ACTOR_ID   in record.observed_aspects
      - actor_kind   set iff ASPECT_ACTOR_KIND in record.observed_aspects
      - location     set iff ASPECT_LOCATION   in record.observed_aspects
      - event_id     ALWAYS set (it is the back-reference id, not an aspect)
      - tick_observed ALWAYS set (record metadata, not event payload)

    `read_belief_inputs` is THE ONLY production code path that may call
    `world.ledger.get(record.event_id)` for belief purposes. Any other
    direct `ledger.get(...)` access in the belief domain reopens D082
    (re-open trigger O).

    NOT CALLED by narration helpers. NOT CALLED by behavior systems. Domain:
    BeliefFormationSystem only.
    """
```

**Why a new accessor instead of reusing `narrate_witnessed_event`**: Codex spec amendment #3 makes the mask-safe-access requirement explicit, but does NOT mandate that the narration helper become the domain API. Domain separation: `narrate` evolves with narration concerns (string formatting, UI fields, future actor-kind localization); `read_belief_inputs` evolves with interpretation concerns (typed struct, structural fields, future divergence rules). Future drift in one must not pollute the other. Cost is one new function with the same mask-gating logic; gain is durable boundary.

**No-fallback rule (Codex spec-pass)**: when a divergence rule yields no candidate, `attribution_override = None` is the answer. The rule MUST NEVER fall back to `event.actor` (or any other ledger-side field) "to avoid an empty result." A None override is itself observer-relative information ("I have no idea who"); a fallback to objective truth would silently destroy D036's epistemology.

### New components (frozen dataclasses)

```python
@dataclass(frozen=True, slots=True)
class BeliefKey:
    """Typed identity of a BeliefRecord. STRUCTURALLY non-int — cannot be
    silently inserted into a `tuple[int, ...]` ledger cause field.

    Per Codex spec-pass amendment #2: belief identity must be structurally
    non-ledger-typed, not merely tuple-by-convention. A frozen dataclass
    wrapper enforces this at the type system: `BeliefKey` is not assignable
    to `int`, not iterable as `int`, not a member of `tuple[int, ...]`.
    Any future causal walker that accepts `tuple[int, ...]` for direct_causes
    will reject a BeliefKey at the type boundary.
    """
    observer: EntityHandle
    about_event_id: int               # the back-reference (still int — that's fine)
    interpretation_version: int       # 0 in v1


def belief_key(record: "BeliefRecord", observer: EntityHandle) -> BeliefKey:
    """Construct a BeliefKey for a record. Pure function."""
    return BeliefKey(
        observer=observer,
        about_event_id=record.about_event_id,
        interpretation_version=record.interpretation_version,
    )


@dataclass(frozen=True, slots=True)
class BeliefRecord:
    """One observer's interpretation of one witnessed event.

    Identity is `BeliefKey(observer, about_event_id, interpretation_version)`
    — a typed value DISTINCT from `event_id: int`. Causal walkers cannot
    confuse a BeliefRecord with the underlying ledger Event because the
    type system rejects the assignment.
    """
    about_event_id: int               # back-reference, NOT a causal link
    formed_at_tick: int
    confidence: int                   # 0..10000, derived from witness confidence
    known_aspects: tuple[str, ...]    # snapshot of aspects observable at formation
    attribution_override: Optional[EntityHandle]   # belief's interpretation, may diverge
    attribution_rule: str             # locked rule id — v1: "MOST_RECENT_SAME_KIND"
    interpretation_version: int       # 0 in v1; reserved for re-interpretation


@dataclass(frozen=True, slots=True)
class BeliefIndex:
    """Per-observer index of beliefs. Stored as a component on the observer.

    NEVER stored as ledger events. Walks distinguish 'objective ledger event'
    from 'belief about an event' STRUCTURALLY:
      - BeliefRecords live in components; ledger Events live in the Ledger.
      - BeliefKey is a frozen dataclass; event_id is `int`. The two id spaces
        cannot collide because BeliefKey is not assignment-compatible with int.
    """
    records: tuple[BeliefRecord, ...]
```

**Belief identity (Codex amendments #1 + spec-pass #2)**: deterministic
typed value `BeliefKey(observer: EntityHandle, about_event_id: int,
interpretation_version: int)`. Constructed via `belief_key(record, observer)`.

The key is **NEVER** equal to `event_id` (different types: `BeliefKey`
vs `int`). It **NEVER** appears in any ledger event's `direct_causes`
/ `enabling_causes` / `intent_ref` / `mutation_refs` (those fields
are `tuple[int, ...]` / `Optional[int]` and would reject a `BeliefKey`
at the type boundary). The two id spaces are structurally disjoint —
not by convention, by type.

Naming discipline: ALWAYS `about_event_id` (with the `about_` prefix) on
BeliefRecord, NEVER `event_id`, to prevent grep/refactor-time collapse.

### v1 attribution rule (locked: `MOST_RECENT_SAME_KIND`)

The single locked rule for v1. Produces non-fake observer-relative divergence (Codex amendment #4) using ONLY mask-visible data (Codex amendment #2):

**Trigger condition**: `BeliefInputs.actor_kind is not None AND BeliefInputs.actor_id is None`. (Mid-band observation: kind known, identity hidden — D035 sight_radius//2 < d <= sight_radius for point_actor; site_actor never satisfies the trigger because ACTOR_KIND is deliberately omitted from site_actor masks.)

**Deterministic prior ordering (Codex spec-pass amendment #1)**: define "prior" by strict deterministic key

> `(prior.observed_at_tick, prior.event_id) < (current.observed_at_tick, current.event_id)`

NOT by tuple/list iteration order alone (which can drift across runs if WitnessLog stores records in any order other than this). Records that fail the strict-less-than test are NEVER candidates, even if they appear "earlier" in the records tuple by coincidence.

**Lookup**: enumerate the observer's OWN `WitnessLog.records`, filter to the strict-prior set per the deterministic key above, then iterate in DESCENDING `(observed_at_tick, event_id)` order (most-recent first by deterministic key, never by tuple position). For each prior record `R`:

- Read `prior_inputs = read_belief_inputs(world, R)`. (Mask-safe — same accessor.)
- Skip if `prior_inputs.actor_kind != BeliefInputs.actor_kind`.
- Skip if `prior_inputs.actor_id is None`.
- **Self-attribution exclusion (Codex spec-pass refinement)**: skip if `prior_inputs.actor_id == observer_handle`. v1 does NOT model self-attribution; treat it as no-prior-match. (Re-open trigger if v2 wants self-blame as a separate rule.)
- First match wins: `attribution_override = prior_inputs.actor_id`.

**No prior match**: `attribution_override = None`. Belief is formed without an attribution; confidence and known_aspects still recorded. **No fallback to `event.actor` ever** — see "No-fallback rule" above.

**Why this rule produces divergence**: two observers can witness the SAME event from different distance bands AND/OR have different prior witness histories. Observer A may have a recent close-range witness of Wolf #7; observer B may have only seen Wolf #12. Both observe the kill of Deer #3 from mid-band. Both form the same `BeliefInputs(actor_kind="wolf", actor_id=None)`. A's lookup finds Wolf #7 first; B's lookup finds Wolf #12. They attribute to different individuals, neither necessarily correct. Determinism preserved: same seed → same WitnessLog → same lookup order (per the deterministic key above) → same attribution per observer. Divergence is structural (different observer histories), not stochastic.

**Mask-safety proof**: the rule reads ONLY prior WitnessRecords on the same observer, ONLY through `read_belief_inputs` (which is mask-gated). Never touches `event.actor` directly. If the current witness has ACTOR_KIND hidden, the rule does not fire. If a prior record has ACTOR_ID hidden, that record is skipped. No mask-hidden field ever enters `attribution_override`. The attribution_override, when set, is sourced from a PRIOR mask-visible record — itself a legitimate first-hand observation by the SAME observer.

**Honest weakness (Codex spec-pass note)**: `actor_kind` may be coarse. If most actors share the same `actor_kind` (e.g., all wolves are `"wolf"`), the rule produces noisy attribution — observers will frequently misattribute to the most-recently-seen wolf rather than the one who actually committed the act. This is acceptable for v1; tests assert "bounded wrong interpretation," not "good inference." Refining the rule with finer kind hierarchy is a future D-decision.

### New system: `BeliefFormationSystem`

```python
from hadar.system import System, SystemContext
from hadar.command import Command, AddComponent, UpdateComponent
from hadar.phase import Phase
from typing import Iterable, Optional


class BeliefFormationSystem(System):
    """Form BeliefRecords from PRIOR-TICK-COMMITTED WitnessRecords.

    Phase ordering (v3 corrected): BeliefFormationSystem runs in BOOKKEEPING
    of tick T. Per `hadar/tick.py:_run_phase`, all systems in a phase run
    on the phase-start snapshot, then commits apply in declared order.
    Therefore PerceptionSystem's WitnessLog writes at tick T's BOOKKEEPING
    are NOT visible to BeliefFormationSystem at tick T's BOOKKEEPING —
    they commit at end of tick T and become visible at tick T+1.

    BeliefFormationSystem at tick T reads WitnessLog records committed
    at any tick <= T-1, identifies records whose BeliefKey is not yet in
    BeliefIndex, and forms BeliefRecord at `formed_at_tick = T` for each.
    Belief lags witness by exactly one tick.

    Conceptually consistent: perceptual processing latency. The observer
    "perceives" at tick T (witness write); the observer "interprets" at
    tick T+1 (belief formation). Phase 5+ may revisit if real-time
    interpretation becomes necessary.

    No INTENT consumer. No event emission. No world mutation outside
    returned commands.
    """
    phase = Phase.BOOKKEEPING

    # System contract — five fields per hadar/system.py. Aligned with
    # implementation + DECISIONS.md D082 entry post-closeout 2026-05-05.
    # `SpeciesId` is read transitively via `read_belief_inputs` whenever
    # ASPECT_ACTOR_KIND is in a WitnessRecord's observed_aspects (resolves
    # event.actor's species). `Senses` is intentionally NOT in the reads
    # set — D082 v1 does not consult sight_radius or any Senses field;
    # the witness mask is pre-computed by PerceptionSystem and the rule
    # operates over WitnessRecord.observed_aspects directly.
    reads = frozenset({Position, Vitality, WitnessLog, BeliefIndex, SpeciesId})
    writes = frozenset({BeliefIndex})
    emits = frozenset()                              # NO ledger events emitted.
    consumes = PHASE_4_D081_WITNESSED_KINDS          # 6 D081 kinds; see note below.

    def __init__(
        self,
        *,
        max_records_per_observer: int = BELIEF_MAX_RECORDS_PER_OBSERVER,
        family_by_kind: dict[str, str] | None = None,
        family_quotas: dict[str, int] | None = None,
    ) -> None:
        self.max_records = max_records_per_observer
        self.family_by_kind = (
            dict(family_by_kind) if family_by_kind is not None
            else dict(D081_FAMILY_BY_KIND)           # mirrors D081 table
        )
        self.family_quotas = (
            dict(family_quotas) if family_quotas is not None
            else dict(D081_FAMILY_QUOTAS)
        )

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        """Real HADAR System API: run(ctx) returns commands. NEVER mutate
        ctx.world directly — phase commit applies the returned commands.

        Algorithm:
          For each observer with a WitnessLog:
            For each WitnessRecord whose BeliefKey is not yet in
            existing BeliefIndex:
              inputs = read_belief_inputs(ctx.world, record)
              attribution = _apply_most_recent_same_kind(
                  ctx.world, observer, record, inputs)
              Construct BeliefRecord(
                  about_event_id=record.event_id,
                  formed_at_tick=ctx.tick,
                  confidence=record.confidence,
                  known_aspects=record.observed_aspects,
                  attribution_override=attribution,
                  attribution_rule="MOST_RECENT_SAME_KIND",
                  interpretation_version=0,
              )
            Merge with existing BeliefIndex.records, apply pruning
              (confidence-dominated, override-tie-break per below),
              return AddComponent(observer, BeliefIndex(records=...))
              if no prior BeliefIndex, else UpdateComponent(...).
        """
        out: list[Command] = []
        # Implementation detail outline only — no code here. v3 spec is contract,
        # not implementation. The implementation in `hadar/sim/belief.py` will
        # follow this contract and the test set below.
        return out
```

**`consumes` declaration rationale (Codex amendment + human review)**: `read_belief_inputs(ctx.world, record)` dereferences `ctx.world.ledger.get(record.event_id)` for the 6 D081 kinds. Per HADAR system-contract discipline (`hadar/system.py`: "consumes — event kinds it reads from the ledger this tick"), the contract reflects ledger reads regardless of read path. Indexed/handle-mediated dereferences still count as consumption. Therefore `consumes = PHASE_4_D081_WITNESSED_KINDS`, identical to PerceptionSystem.

**`reads` / `writes` declaration** (post-closeout 2026-05-05): BeliefFormationSystem reads `Position`, `Vitality` (for observer enumeration via `ctx.world.query`), `WitnessLog` (the substrate), `BeliefIndex` (for merge with prior records), and `SpeciesId` (read transitively when `ASPECT_ACTOR_KIND` is in a WitnessRecord's observed_aspects — `read_belief_inputs` resolves event.actor's species). Writes only `BeliefIndex`. **`Senses` is intentionally NOT in the reads set** — D082 v1 does not consult `sight_radius` or any Senses field; the witness mask is pre-computed by PerceptionSystem and the rule operates over `WitnessRecord.observed_aspects` directly. Aligned with implementation in `hadar/sim/belief.py` and DECISIONS.md D082 entry.

**Phase placement**: `BOOKKEEPING`. Same phase as `PerceptionSystem`; registered AFTER it via system-registration order. No INTENT consumer (Codex constraint). No new event emission.

**No direct world mutation**: per `hadar/system.py` rule "Systems do NOT mutate world directly. They return commands; the phase commit applies them." `run` returns `AddComponent(observer, BeliefIndex(...))` or `UpdateComponent(observer, BeliefIndex(...))`. The phase commit applies them.

**Determinism**: BeliefIndex iteration order is `(formed_at_tick, about_event_id)` ascending — stable across runs. Keyed RNG is NOT used in v1 — attribution is fully deterministic per observer + witness history. No use of global `random.random()` or `world.rng` in BeliefFormationSystem.

**No registration-order side effects**: registering BeliefFormationSystem MUST NOT alter the registration order of any pre-existing system. It is appended after PerceptionSystem in BOOKKEEPING. Test #17 asserts this; D079 harness regression (test #28) is the operational verification.

### Pruning (Codex spec-pass amendment #3 — prefer override-bearing beliefs)

- **Per-observer global cap**: `BELIEF_MAX_RECORDS_PER_OBSERVER = 64` (NEW constant). Independent of D081's witness cap (each observer can hold 64 witness records AND 64 belief records).
- **Per-family quotas** (sum to 64; family-classification table mirrors D081's):

  | Family | Kinds | Cap |
  |---|---|---|
  | `combat` | `died`, `wounded` | 24 |
  | `raid_staging` | `raid_initiated` | 8 |
  | `structure` | `structure_destroyed` | 16 |
  | `settlement` | `settlement_abandoned`, `settlement_founded` | 16 |

- **Pruning order (amendment #3, v2 corrected)**: per-family overflow first → global cap fallback. **Drop ASC on `(confidence, has_attribution_override, formed_at_tick, about_event_id)`** where `has_attribution_override: bool` is `attribution_override is not None`. Confidence dominates: lowest confidence drops first regardless of override status. At equal confidence, `False` (bare) drops before `True` (override-bearing). At equal confidence + override status, oldest tick drops first; final tiebreak lowest about_event_id.
- Stable iteration order (post-prune): `(formed_at_tick, about_event_id)`.
- Rationale (per Codex spec-pass + v2 correction): override-bearing records carry interpretive load — they ARE the observer-relative content. Pure "I-know-this-event-occurred" records duplicate witness substrate; preferring overrides on prune **at equal confidence** keeps the belief layer doing what only it can do, without inverting the confidence ordering. Earlier draft put `has_attribution_override` first in the tuple (would have made override flag dominate confidence — a bare high-confidence record would drop before an override-bearing low-confidence one); Codex spec-pass v2 caught this contradiction with Test #30's "confidence wins at within-class level" assertion. Tuple order corrected to `(confidence, has_attribution_override, ...)`.
- **No age/TTL pruning** in v1 (mirrors D081 out-of-scope item).

---

## Tests (target ~30-35 unit tests + harness regression + determinism; ≤ 1.5s call-cost budget)

### Component / identity tests
1. `BeliefRecord` frozen + slots; field-count guard.
2. `BeliefIndex` frozen + slots; field-count guard.
3. `belief_key()` distinct id-space test: `belief_key != event_id` structurally for all valid inputs; key tuple has 3 elements; `interpretation_version=0` in v1.
4. `BeliefRecord.attribution_rule == "MOST_RECENT_SAME_KIND"` on every v1-formed record (locked-rule guard).

### Mask-safe accessor tests
5. `read_belief_inputs` returns None for each aspect NOT in `observed_aspects` — per aspect (5 cases).
6. `read_belief_inputs` returns correct values for each aspect IN `observed_aspects` — per aspect (5 cases).
7. `read_belief_inputs` is a pure function (call twice → same result; no world mutation).

### Attribution rule tests
8. **Strict divergence test (Codex spec-pass amendment #5 — REQUIRED, hardened)**: two observers, **all of the following held CONSTANT across both observers**:
    - same target event (same `event_id`)
    - same target observation tick (`observed_at_tick` equal)
    - same target distance band (Chebyshev distance to `event.location` equal → identical mask aspects on the target witness record)
    - same `BeliefInputs.actor_kind` visible
    - both have `BeliefInputs.actor_id is None` on the target (so the rule fires for both)
    - same Senses parameters (sight_radius, etc.)

    The ONLY difference is each observer's **prior** WitnessLog content — both must have at least one prior record with the same `actor_kind` AND visible `actor_id`, but those prior `actor_id`s are different (e.g., observer A's prior was Wolf #7; observer B's prior was Wolf #12).

    Assertions:
    - both BeliefRecords reference the same `about_event_id`.
    - `belief_A.attribution_override != belief_B.attribution_override`.
    - neither override is read from `event.actor` (negative-grep on the test data path).
    - both overrides ∈ the union of each observer's prior visible-actor_id records (i.e., sourced from prior witness, not invented).

    **Failure of this test → D082 redirect to site-news per Codex amendment #5.**
9. Rule does NOT fire when `BeliefInputs.actor_id is not None` (close-band — full identity already known; no override).
10. Rule does NOT fire when `BeliefInputs.actor_kind is None` (far-band — kind unknown).
11. Rule yields `attribution_override = None` when observer has no prior matching witness.
12. Rule prefers most-recent prior match by **strict deterministic key** `(observed_at_tick, event_id) DESC` — verified with two prior records that DIFFER in tick, two that match in tick but differ in event_id, and (negative case) two with identical key (rejected as duplicates).
13. Rule respects mask on PRIOR records: a prior record with ACTOR_ID hidden is skipped, not used for attribution.
14. **Self-attribution exclusion**: prior records where `prior_inputs.actor_id == observer_handle` are skipped; rule treats this as no-prior-match.
15. **Same-prior-history determinism**: two observers given identical prior WitnessLog content (same records, same masks) produce identical attribution. Divergence comes from history alone.

### Mask-safety / no-leak tests
16. Observer with ACTOR_ID hidden NEVER gets `event.actor` copied into `attribution_override` (asserts `attribution_override` is either None or sourced from a PRIOR mask-visible record).
17. Observer with ACTOR_KIND hidden NEVER gets `event.actor.species` copied.
18. `site_actor` mask events (`settlement_abandoned`) NEVER produce attribution_override (kind absent from mask by site_actor design).
19. **No-fallback test**: when no prior match exists, `attribution_override is None` always. Never `event.actor`. Never any synthesized handle.
20. **Subjects-mask gating**: `read_belief_inputs(world, R).subjects is None` whenever `ASPECT_SUBJECT not in R.observed_aspects`, even if `event.subjects != ()`.

### Phase-ordering / system tests
21. `BeliefFormationSystem` registered AFTER `PerceptionSystem` in BOOKKEEPING (registration-order test, with explicit "before" — i.e., reverse-order registration must FAIL the test).
22. **One-tick lag (v3 corrected)**: PerceptionSystem writes WitnessRecord at tick T (committed end of tick T's BOOKKEEPING); BeliefFormationSystem at tick T+1's BOOKKEEPING reads the committed record and writes BeliefRecord at `formed_at_tick=T+1`. Verifies the engine constraint that all systems within a phase run on phase-start snapshot. Negative case: BeliefFormationSystem at tick T MUST NOT see PerceptionSystem's tick-T witness writes (test asserts `BeliefIndex` at tick T does NOT contain a BeliefRecord for any record whose `observed_at_tick == T`).
23. Idempotency: re-running a tick (deterministic re-execution) produces identical BeliefIndex.
24. **No-RNG test**: `BeliefFormationSystem.run` does NOT call `ctx.rng(...)`, `world.rng`, `random.random()`, or any keyed RNG channel. (Importable-via-mock or static grep guard.)
25. **No-iteration-mutation test**: BeliefIndex writes do not perturb iteration order of any other component-bag traversal in BOOKKEEPING.

### Pruning tests (Codex spec-pass amendment #3)
26. Per-family overflow drops correct kinds (combat → drops combat first; settlement records preserved).
27. Global cap fallback after per-family.
28. **Tie-break amended (v2 corrected, v3 identity-fix)**: drop ASC on `(confidence, has_attribution_override, formed_at_tick, about_event_id)`. Lowest confidence drops first regardless of override status. At equal confidence, False (no override) drops before True (with override). Direct test construction respects `BeliefKey` identity uniqueness (same observer + same about_event_id + same interpretation_version → same key, dedup at index level — two such records cannot coexist): insert two records on the SAME observer with **DIFFERENT `about_event_id` values** but EQUAL `confidence` and EQUAL `formed_at_tick`, one with `attribution_override is not None` and the other with `attribution_override is None`. Force a 1-record prune. Assert the non-override record is the one dropped. The tuple comparison resolves at the `has_attribution_override` step (confidence ties; override differs); `formed_at_tick` and `about_event_id` do not enter the comparison because the tuple resolves earlier.
29. Newer records preserved at equal confidence + override-status (sharper recent memory; mirrors D081).
30. **Confidence-dominates-override test**: an override-bearing record with LOWER confidence is dropped BEFORE a non-override-bearing record with HIGHER confidence. Verifies tuple order `(confidence, has_attribution_override, ...)` — confidence wins; the override flag ONLY breaks ties at equal confidence.

### Causality isolation tests (Codex amendment #1 + spec-pass #2 + Trigger G strict)
31. **Production guard test** (mirrors D081 causality guard): grep + import-alias-aware check that no production code in `hadar/sim/` outside `belief.py` / `components.py` / `__init__.py` reads `BeliefIndex.records` for behavior or causal purposes. Allowed readers: tests, narration helpers (none in v1), explicit observability tools (none in v1).
32. **No-direct-ledger-actor-read guard (Codex spec-pass amendment #4 — REQUIRED)**: grep + import-alias-aware check that NO production code in `hadar/sim/belief.py` (or any belief-domain file) reads `world.ledger.get(...).actor`, `world.ledger.get(...).subjects`, `world.ledger.get(...).kind`, `world.ledger.get(...).location`, `world.ledger.get(...).payload`, or any other ledger Event field — except inside `read_belief_inputs`. The accessor is the ONLY production-code ledger-deref path for belief purposes. Test scans the AST/source for `ledger.get(` / `Ledger.get(` / aliased forms (`from hadar.ledger import Ledger`, `as L`, etc.).
33. `BeliefRecord.about_event_id` is a back-reference, NOT a causal link: walking `event.direct_causes` from any ledger event NEVER traverses into BeliefIndex. Verified by D079 harness regression below.
34. `BeliefKey` instances never appear in any ledger event's `direct_causes: tuple[int, ...]` / `enabling_causes: tuple[int, ...]` / `intent_ref: Optional[int]` / `mutation_refs: tuple[int, ...]`. Type-system-level: `BeliefKey` is not assignment-compatible with `int`. Test asserts at runtime by scanning all ledger events post-D082 harness run.

### Determinism / regression tests
35. Same seed → same `BeliefIndex` records (hash-stable across two runs, per-observer).
36. **D079 harness regression** (verdict UNCHANGED): `tools/run_phase4_exit_criterion.py` registers `BeliefFormationSystem` alongside `PerceptionSystem`; verdicts are
    - SUPPLY_CHOKE EMERGENT depth=6
    - STRUCTURAL_UNDERSUPPLY EMERGENT depth=6
    - DISTANT_HAMLET ENGINEERED depth=3
    - SUITE: 2/3 EMERGENT → MET.
37. **D080 grievance harness regression** (if applicable): no shift in faction_* event behavior post-D082.
38. **Ledger-event count/order regression**: number of ledger events per harness seed is BIT-IDENTICAL pre- vs post-D082 registration. (BeliefFormationSystem emits zero events; this test catches an accidental emission.)
39. Default suite: ≤ 1.5s call-cost added by D082 unit tests; no slow-tier addition (or 1 small slow ≤ 10s if a multi-observer divergence smoke is needed for confidence; defer until unit divergence proves out).
40. **Test-construction guard (Codex spec-pass amendment #5 anti-fake-divergence)**: a meta-test asserts test #8's setup uses identical `Senses.sight_radius` and identical Chebyshev distance for both observers. Test #8 must NOT pass by giving observers different visibility geometry — that would be fake divergence. The meta-test grep-checks the divergence test's fixtures.

---

## Phase budget

- Default suite: currently 1:07. Budget ~1.5s additional → 1:08-1:09. No audit-trigger risk.
- Slow tier: currently ~5:00. D082 v1 adds ZERO slow-tier tests in the default proposal. If a divergence integration smoke is required, budget ≤ 10s and verify against the 8:00 hard ceiling before merge.
- D079 harness: NO runtime increase (BeliefFormationSystem reads PRIOR-TICK-COMMITTED WitnessLog records; per-tick cost ≈ O(observers × new_witness_records_since_last_belief) which is bounded by D081 quotas. Belief lags witness by one tick — no concurrency, no read/write race.)

---

## Re-open triggers

| Trigger | Condition |
|---|---|
| A | Adding any kind to belief input set beyond the 6 D081 kinds |
| B | Belief data appearing in any production causal walker (direct_causes/enabling_causes/harness walks) |
| C | Any system reading `BeliefIndex` as INTENT input (behavior read) |
| D | Cross-observer Belief propagation (= D037 territory) |
| E | Witness→Belief copy of mask-hidden aspects (mask-safety violation) |
| F | New attribution rule beyond `MOST_RECENT_SAME_KIND` (v1 locks to one rule) |
| G | D076/D078/D079 verdict drift caused by D082 |
| H | Splitting `BeliefFormationSystem` phase placement away from BOOKKEEPING |
| I | Adding D080 faction events as belief input (re-opens v2 site-news layer instead) |
| J | Player-facing Belief read/write |
| K | New `interpretation_version` increment policy / re-interpretation system |
| L | Changing `BeliefIndex` pruning order beyond `(confidence, has_attribution_override, formed_at_tick, about_event_id)` |
| M | Promoting `narrate_witnessed_event` to the belief domain API (see Codex amendment #3) |
| N | Belief forming from anything other than the same observer's prior WitnessLog |
| O | Any direct `world.ledger.get(...).<field>` read outside `read_belief_inputs` in belief-domain code (Codex spec-pass amendment #4) |
| P | `event.actor` (or any objective ledger field) used as a fallback when no prior match exists |
| Q | Self-attribution rule introduced (prior records where `prior_inputs.actor_id == observer_handle` admitted as candidates) |
| R | Any divergence test that requires DIFFERENT `Senses.sight_radius` or different observer-target distance for the two observers (fake-divergence — re-open D082 immediately) |
| S | `BeliefKey` becoming int-compatible / assignable to `tuple[int, ...]` (structural identity violation) |
| T | Default suite warm-cache total runtime crossing 3:00, OR slow tier crossing 6:00, post-D082 (threshold raised from 1:30 → 3:00 at closeout per environment-variance observation; see DECISIONS.md D082 Trigger T note) |
| U | BeliefFormationSystem introducing RNG use (any keyed channel or global random) |
| V | BeliefRecord field rename from `about_event_id` to anything containing `event_id` without `about_` prefix (naming-discipline guard against grep-time collapse) |

---

## Out-of-scope (v1)

- D080 `faction_*` events as belief input.
- D078 `supply_*` events as belief input.
- Testimony / cross-observer propagation (D037 reserved — distinct future D-decision).
- Testimony-created belief (any belief from non-first-hand input).
- Rumor / spatial spread / rumor-created belief.
- Belief → INTENT / behavior reads.
- Belief used for behavior, hostility, movement, settlement choices, narration UI, or any reactive subsystem.
- Belief decay over time (only confidence + capacity pruning, mirrors D081).
- Belief writes to ledger events (Belief is index-only).
- Multi-rule attribution; v1 locks to `MOST_RECENT_SAME_KIND`.
- Per-faction default attribution heuristics (future rule).
- Player belief writes / reads / UI.
- Off-site movement / Gate 1 work. **D082 has zero `present_population` / settlement-locality dependency**: belief locality is gated by WitnessLog mask geometry alone (Chebyshev distance via `Senses.sight_radius`). Phase-4 future work that genuinely needs off-site mechanics still triggers Gate 1 — that gate stays untouched here.
- New aspect constants — vocabulary frozen at the 5 D035 aspects.
- Cross-witness-record correlation (e.g., "I saw two wolves; this kill was probably by the second one") — single-record formation only in v1.
- Belief revisions on existing records (`interpretation_version` stays at 0; no `belief_revised` event).
- Belief correction by later, higher-confidence witness (reinterpretation deferred to v2).
- Confidence recalculation from corroboration (multiple beliefs about same event → higher confidence). v1 confidence is one-shot at formation.
- Multi-record correlation (cross-witness inference about the same event, e.g., combining ACTOR_KIND from one witness + LOCATION from another). v1 forms beliefs from a single WitnessRecord at a time.
- Faction-default attribution (e.g., "if I have no specific guess, blame my faction's known enemy"). Out of v1; future rule.
- Observer-self-attribution policy (`prior_inputs.actor_id == observer_handle` admitted). v1 excludes; re-open trigger Q for v2.
- Structure-actor attribution (`structure_destroyed` records have a creature actor in v1, not the structure itself; site_actor masks deliberately omit ACTOR_KIND so the rule doesn't fire). Any future emit-shape that puts a structure as a non-creature actor reopens this discussion.
- Promoting `narrate_witnessed_event` into belief-domain API (re-open trigger M).
- Belief-driven re-attribution events on the ledger.
- `BeliefKey` indexing globally (e.g., world-level `beliefs_by_event_id`); v1 keeps beliefs per-observer only.

---

## Generalizable rules locked under D082 (proposed)

1. **Domain-separated mask-safe accessor**: when a system needs structural mask-gated reads of WitnessRecords for non-narration purposes, it gets its OWN accessor function in its OWN module — not a reuse of `narrate_witnessed_event`. Narration vs interpretation vs (future) testimony each get distinct domain functions over the same mask-gating logic. (Codex scope-pass amendment #3 lifted to permanent rule.)
2. **Interpretation-record identity rule (typed)**: any future D-decision introducing observer-relative interpretation MUST use a structurally distinct id type (frozen dataclass / NewType-equivalent — NEVER `int`, NEVER a `tuple[int, ...]`-compatible value). Interpretation records may reference objective event_ids via a back-reference field, but their OWN identity must be non-ledger-typed and non-causal — type system enforces, tests merely confirm. (Codex scope-pass amendment #1 + spec-pass amendment #2 lifted, hardened to type-level.)
3. **Single-rule v1 discipline**: when introducing an interpretation system with multiple plausible rules, lock ONE rule for v1 with an `attribution_rule` (or equivalent) field on every record. Adding a second rule reopens the D-decision. (Mirrors D081's locked-allowlist pattern.)
4. **Divergence test as v1 admission**: any v1 of an "observer-relative" system MUST include at least one test that demonstrates real divergence between observers using the same objective input AND identical visibility geometry — divergence may come ONLY from each observer's private prior history. Test setups with different sight_radii or different distance bands across observers count as fake divergence and fail admission. (Codex scope-pass amendment #4 + spec-pass amendment #5 lifted.)
5. **No-fallback rule for observer-relative systems**: when an observer-relative rule yields no candidate, the answer is the absence (None / empty / "I don't know"). The rule MUST NEVER fall back to objective truth from the ledger to "avoid an empty result." Empty IS observer-relative information. (Codex spec-pass refinement lifted.)
6. **Override-bearing pruning preference**: when pruning observer-relative records (beliefs, future interpretation classes), records carrying interpretive override survive over plain "I-saw-this-happen" records at equal recency/confidence. Plain records duplicate the substrate layer below them; override-bearing records are the unique value of this layer. (Codex spec-pass amendment #3 lifted.)

---

## Re-open triggers for redirect to site-news aggregation (Codex amendment #5)

If the formal spec **cannot** produce non-fake divergence without violating aspect masks — i.e., the `MOST_RECENT_SAME_KIND` rule fails the divergence test (test #8) without a mask-safety leak — STOP and redirect D082 to **site-news aggregation** (option (1) from the scope consult, Codex's second-best). The redirect is itself a D-decision; do not silently downgrade.

Specifically, if any of the following hold during implementation:
- The divergence test cannot be constructed without violating the locked test contract — i.e., requires UNEQUAL `Senses.sight_radius` across observers, UNEQUAL Chebyshev distance to the target event, or UNEQUAL `actor_kind` visibility on the target witness record. (Note: the rule and Test #8 REQUIRE both observers to have prior records with visible `actor_id` on each side — that's the input substrate the rule uses, not a failure case. The redirect criterion is fake-divergence-via-target-geometry, not absence-of-prior-actor-id-visibility.)
- The rule produces identical attribution for any two observers regardless of history (proves no real divergence).
- The mask-safety guards force `attribution_override = None` in all realistic test cases (proves no real divergence).

→ Redirect: D082 = site-news aggregation, file new spec, this draft archived.

---

## Approval checklist

- [x] Codex scope-pass complete (option (3) Belief v1 selected over site-news; thread `019df7d4-991d-7411-8c04-5e8861f32ca9`)
- [x] Codex spec-pass v1 complete (AMEND verdict; 5 required amendments)
- [x] Codex spec-pass v2 GREEN-LIGHT (after pruning-tuple correction; thread `019df8b4-ab35-7202-9dc0-ee19cac5d150`)
- [x] Human implementability review on v2 (NO-GO; 5 spec blockers caught)
- [x] **v3 spec corrections applied** (this draft):
  - [x] (1) Status / approval checklist refreshed to reflect actual v2 GREEN-LIGHT pass + v3 NO-GO + corrections
  - [x] (2) `BeliefFormationSystem` API corrected to real HADAR contract: `run(self, ctx) -> Iterable[Command]` (not `execute(ctx, world)`); commands returned, never direct world mutation
  - [x] (3) `consumes = PHASE_4_D081_WITNESSED_KINDS` declared (not `frozenset()`); rationale: `read_belief_inputs` dereferences ledger Events for the 6 D081 kinds, contract reflects ledger reads regardless of read path
  - [x] (4) Gate-1 dependency removed: D082 does not import `settlement_query`, does not call `present_population`; WitnessLog mask geometry IS the proximity gate
  - [x] (5) Test #28 BeliefKey-identity collision fixed: two records on same observer with DIFFERENT `about_event_id` values but EQUAL confidence + tick; tuple resolves at `has_attribution_override` step
- [x] **Codex spec-pass v3 re-check** returned AMEND with one new blocker (same-tick formation) + two stale-reference cleanups
- [x] **v3 additional corrections applied**:
  - [x] (6) **One-tick lag for belief formation**: per `hadar/tick.py:_run_phase`, all systems in a phase run on phase-start snapshot before commits apply. BeliefFormationSystem at tick T cannot see PerceptionSystem's tick-T witness writes. Spec rewritten: BeliefFormationSystem at tick T reads WitnessLog records committed at tick ≤ T-1, writes BeliefRecord at `formed_at_tick=T`. Belief lags witness by exactly one tick. Test #22 rewritten to verify the lag (positive: tick T+1 forms belief for tick-T witness; negative: tick T does NOT form belief for tick-T witness). Phase budget rationale + system docstring updated.
  - [x] (7) Test #24 stale reference fixed: `BeliefFormationSystem.execute` → `BeliefFormationSystem.run`; RNG channels enumerated as `ctx.rng(...)`, `world.rng`, `random.random()`.
  - [x] (8) Redirect bullet (amendment #5 fail-criterion) clarified: previously read "divergence test cannot be constructed without forcing two observers to have ACTOR_ID-visible prior records" — but the rule REQUIRES prior visible actor_ids as input substrate (not a failure case). Rewritten to specify the actual fake-divergence cases: unequal sight_radius / unequal target distance / unequal target actor_kind visibility.
- [x] **Final Codex GREEN-LIGHT v3 re-check** complete (thread `019df8b4-ab35-7202-9dc0-ee19cac5d150`, "no remaining implementability blocker within the D082 boundary")
- [x] **Human approval of v3 spec** (2026-05-05)
- [ ] DECISIONS.md D082 entry committed (lifted from this draft + impl note pattern)
- [ ] Implementation begins

## Amendments-applied summary

### Codex spec-pass amendments (v1 → v2)

| # | Amendment | Section(s) updated |
|---|---|---|
| 1 | Deterministic prior ordering `(observed_at_tick, event_id) <` | "v1 attribution rule" → Deterministic prior ordering subsection |
| 2 | Belief identity structurally non-ledger-typed (`BeliefKey` frozen dataclass) | "New components" → BeliefKey + BeliefRecord + BeliefIndex |
| 3 | Pruning prefers override-bearing (v2 corrected: confidence dominates, override breaks ties) | "Pruning" subsection → drop ASC tuple amended per Codex GREEN-LIGHT pass |
| 4 | No-direct-ledger-actor-read trigger + grep test | Re-open trigger O + Test #32 |
| 5 | Strict divergence test (constant visibility geometry) | Test #8 + Test #40 (anti-fake-divergence meta-test) |

Also folded in (Codex):

- Self-attribution exclusion (rule + test #14, re-open trigger Q).
- No-fallback rule (rule + test #19, re-open trigger P).
- `read_belief_inputs` mask-gating contract (per-aspect, all-or-None) made explicit in docstring + test #20 (subjects-mask gating).
- No-RNG / no-iteration-mutation tests (#24, #25).
- Out-of-scope expanded: testimony-created belief, rumor-created belief, observer-self-attribution policy, confidence recalculation, multi-record correlation, faction-default attribution, structure-actor attribution, BeliefKey global indexing.
- Re-open triggers expanded: O, P, Q, R, S, T, U, V (8 new beyond N).
- Generalizable rules expanded: 5 (no-fallback), 6 (override-bearing prune preference).

### Human implementability amendments (v2 → v3)

| # | Blocker | v3 fix |
|---|---|---|
| 1 | Status / checklist stale (claimed pending GREEN-LIGHT after pass already returned GREEN-LIGHT) | Top-of-doc status line + checklist rewritten to reflect actual pass history through v3 |
| 2 | `execute(self, ctx, world)` is fictitious; real API is `run(self, ctx) -> Iterable[Command]` | BeliefFormationSystem block rewritten to real `hadar/system.py` contract: `run` returns `Iterable[Command]`, commands include `AddComponent(observer, BeliefIndex(...))` / `UpdateComponent(...)`, no direct world mutation; `reads`/`writes` declared explicitly |
| 3 | `consumes = frozenset()` misleading because `read_belief_inputs` dereferences ledger events | `consumes = PHASE_4_D081_WITNESSED_KINDS`; rationale paragraph cites `hadar/system.py` line "consumes — event kinds it reads from the ledger this tick" and notes indexed/handle-mediated dereferences still count as consumption |
| 4 | `present_population(site)` requirement accidentally introduced Gate-1 dependency | Hard-constraint #7 + out-of-scope item rewritten: D082 has zero `settlement_query` imports; WitnessLog IS the proximity gate via Chebyshev distance + `Senses.sight_radius`; observers without settlement affiliation form beliefs identically |
| 5 | Test #28 setup violated `BeliefKey` identity (same observer + same about_event_id + same version → same key, dedup) | Test #28 rewritten: two records on same observer with **DIFFERENT `about_event_id`** but EQUAL confidence + tick; tuple comparison resolves at `has_attribution_override` step; `formed_at_tick` / `about_event_id` do not enter the comparison |
| 6 | Same-tick belief formation impossible under engine `_run_phase` semantics — all systems in a phase run on phase-start snapshot, commits apply after | BeliefFormationSystem rewritten as a one-tick-lag reader: at tick T it reads WitnessLog records committed at tick ≤ T-1. System docstring + Test #22 + phase-budget note all updated. Conceptually framed as "perceptual processing latency." |
| 7 | Test #24 stale `BeliefFormationSystem.execute` reference | Renamed to `BeliefFormationSystem.run`; RNG channel enumeration updated to `ctx.rng(...)`, `world.rng`, `random.random()`. |
| 8 | Redirect bullet (amendment #5 fail-criterion) treated ACTOR_ID-visible prior records as a failure, but rule + Test #8 require them as input | Rewritten: redirect criterion now specifies the actual fake-divergence cases — unequal `Senses.sight_radius`, unequal Chebyshev distance to target, unequal target `actor_kind` visibility. Prior `actor_id`-visible records remain required by design. |

---

*End of draft.*
