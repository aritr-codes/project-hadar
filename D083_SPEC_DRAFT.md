# D083 SPEC DRAFT v3 — Testimony v1 / D037 v1

> **Status**: DRAFT v3 — post-Codex spec-pass v2 (GREEN-LIGHT with 4
> should-fix amendments folded). NO IMPLEMENTATION YET.
>
> **v3 changes vs v2** (Codex thread `019dfc07-6af9-7dd0-b351-6af72e2ec386`,
> spec-pass v2 reply): Codex GREEN-LIGHT, 0 blockers, 0 open questions.
> 4 should-fix amendments folded:
> - **Amendment v3-1**: explicit invalid-provenance handling rules
>   (section 2c). Malformed records raise in test/debug validation;
>   production pruning drops them before any valid first-hand.
> - **Amendment v3-2**: `source_class_rank` defined to map unknown
>   `source_class` values to the lowest rank (drops first), matching
>   second-hand behavior. Unknown is never higher than first-hand.
> - **Amendment v3-3**: singleton enforcement uses `isinstance()`, not
>   `type()` equality — catches subclasses / wrappers that would
>   otherwise bypass the clobber guard.
> - **Amendment v3-4**: new test 56a — first-hand replacement followed
>   by pruning; upgraded record survives source-class-aware pruning;
>   no duplicate same-key records remain.
>
> **v3 also logs Codex's 5 risks-still-active** in Appendix F as the
> implementation-time watchlist.
>
> **v2 changes vs v1** (Codex thread `019dfc07-6af9-7dd0-b351-6af72e2ec386`):
> - **Blocker 1**: pruning rewritten source-class-aware. Two-tier removed.
>   Pruning logic extracted to a shared module-level function used by both
>   `BeliefFormationSystem` and `TestimonySystem`.
> - **Blocker 2**: first-hand replacement of existing second-hand on the
>   same `BeliefKey` is now explicit. `BeliefFormationSystem` upgrade rule
>   added.
> - **Blocker 3**: second-hand record construction made formal (all 11
>   fields enumerated as a single ordered block, no copy ambiguity).
> - **Blocker 4**: singleton `TestimonySystem` guard added (registration
>   validation + contract test); whole-component `UpdateComponent` shape
>   confirmed as the command form.
> - **Blocker 5**: `Senses` removed from `TestimonySystem.reads` and from
>   `contact()` predicate. Pure Chebyshev cap.
> - **Amendment 1**: speaker eligibility made structural — explicit
>   field-level checks on `source_class`, `source_observer`, `hop_count`,
>   `about_event_kind`.
> - **Amendment 2**: `propagation_chain` not added in v1; D083-A trigger
>   strengthened — any future `hop_count > 1` requires a lineage
>   redesign D-decision before raising the cap.
> - **Amendment 3**: AST allowlist guards added at package level —
>   `WitnessRecord` construction allowlist, `WitnessLog` write allowlist,
>   `world.ledger.get` outside `read_belief_inputs` allowlist.
> - **Amendment 4**: mask edge test added — `ASPECT_ACTOR_KIND` visible
>   while `ASPECT_EVENT_KIND` hidden → no `BeliefRecord` formed.
>
> **Source / sequence**: D083 lifts `D037 (reserved 2026-04-30)` — Testimony
> creates Belief, not Witness — into a v1 implementation, parallel to how
> D082 (2026-05-05) lifted `D036 (reserved)` into Belief v1. D083 ships
> AFTER D082 SHIPPED + CLOSED, AFTER scope-consult-pass-4 GREEN-LIGHT
> (this session 2026-05-06, Codex thread `019dfbeb-fad3-7073-8708-435df06e19a5`).
>
> **Approval shape**: scope GREEN-LIGHT received with one binding condition
> — minimal D082 schema amendment for provenance fields. This spec includes
> the controlled D082 amendment as section 2; the amendment is part of
> D083, not a separate D-decision.

---

## 1. Decision

Ship Testimony v1 as a second-hand belief formation layer over D082.

- **Scope**: intra-site / local-contact only. One-hop. Listener belief
  creation from speaker first-hand belief.
- **Output medium**: `BeliefRecord` on listener — never `WitnessRecord`,
  never new ledger event.
- **Substrate**: D082 `BeliefIndex` substrate, extended with provenance
  fields (section 2). D082 source-kind guard (6 D081 kinds) preserved
  — testimony cannot introduce kinds D082 does not already permit.
- **Phase placement**: `BOOKKEEPING` after `BeliefFormationSystem`. One
  additional tick of lag relative to D082 (so total perceive-tick →
  testify-tick lag is 2 ticks under engine `_run_phase` snapshot
  semantics).
- **Hard ceiling**: `hop_count <= 1`. Multi-hop spread is Rumor v1
  (future D-decision), not D083.
- **Living-world payoff**: divergent attribution propagates as political
  memory between same-site observers. Two observers who saw different
  prior events but talk to the same speaker can end with different
  beliefs about the same target event. Codex GREEN-LIGHT noted that
  D082 alone produces structural divergence but "nothing CHANGES";
  testimony is what makes belief load-bearing as POLITICAL MEMORY
  substrate.

This is a CONSUMER milestone in the D080 → D081 → D082 → D083 chain. No
producer events, no INTENT reads, no behavior reads, no new event-emit
kinds, no participation in D076/D078/D079/D080 causal walks.

---

## 2. D082 amendment details (controlled re-open)

D083 requires a minimal `BeliefRecord` schema amendment to carry
provenance. Without it, second-hand belief is structurally
indistinguishable from first-hand belief and pruning cannot guarantee
first-hand priority. Codex named this failure mode "provenance
collapse" — the strongest argument for the amendment.

### Re-open scope

This amendment is a controlled re-open of D082, not drift:

- D082 re-open trigger A (`adding any kind to belief input set beyond
  the 6 D081 kinds`) — **NOT triggered**. D083 does not add kinds.
- D082 re-open trigger O (`direct ledger.actor read outside
  read_belief_inputs`) — **NOT triggered**. D083 does not dereference
  ledger; testimony copies existing `BeliefRecord` provenance from
  speaker.
- D082 re-open trigger S (`BeliefKey becoming int-compatible`) —
  **NOT triggered**. `BeliefKey` shape unchanged.
- D082 re-open trigger V (`BeliefRecord field rename away from
  about_event_id`) — **NOT triggered**. Field is added, not renamed.

A new D082 amendment-class trigger is introduced in section 8 below.

### `BeliefRecord` field amendment

Existing 7 fields preserved exactly. 4 new fields appended:

```python
@dataclass(frozen=True, slots=True)
class BeliefRecord:
    # ----- existing D082 fields (unchanged) -----
    about_event_id: int                          # back-reference, NOT causal
    formed_at_tick: int
    confidence: int                              # 0..10000
    known_aspects: tuple[str, ...]
    attribution_override: Optional[EntityHandle]
    attribution_rule: str                        # locked: MOST_RECENT_SAME_KIND
    interpretation_version: int                  # 0 in v1

    # ----- D083 provenance fields -----
    source_class: str                            # locked: "first_hand" | "second_hand"
    source_observer: Optional[EntityHandle]      # speaker if second_hand, else None
    hop_count: int                               # 0 first_hand, 1 second_hand, >1 banned in v1
    about_event_kind: str                        # mask-visible kind string at formation
```

### Default values for existing first-hand records

D082-shipped first-hand records default to:

- `source_class = "first_hand"`
- `source_observer = None`
- `hop_count = 0`
- `about_event_kind = read_belief_inputs(world, witness).kind` at
  formation. **Never** sourced by direct ledger dereference outside the
  D082 mask-safe accessor. The kind is already mask-gated by
  `read_belief_inputs`; we capture it at formation rather than re-deref
  on read. If `inputs.kind is None` the witness is skipped (D082
  source-kind guard already does this — first-hand records always have
  visible kind).

### `BeliefFormationSystem` (D082) behavior changes

`BeliefFormationSystem.run` extended to populate the four new fields
when constructing first-hand `BeliefRecord`s. No change to:

- attribution rule (`MOST_RECENT_SAME_KIND`)
- attribution trigger conditions
- mask-safety guards
- `consumes = PHASE_4_D081_WITNESSED_KINDS`
- one-tick lag from witness writes
- `reads = frozenset({Position, Vitality, WitnessLog, BeliefIndex, SpeciesId})`
- pruning order at the global cap

The existing D082 source-kind guard (`inputs.kind in
PHASE_4_D081_WITNESSED_KINDS`) is what supplies `about_event_kind` on
first-hand formation.

### Naming-discipline guard extension

D082 trigger V (`BeliefRecord field rename from about_event_id`) is
extended to cover the new `about_event_kind` field: rename to anything
containing `event_kind` without the `about_` prefix re-opens D082.

### Identity unchanged

`BeliefKey(observer, about_event_id, interpretation_version)` is
unchanged. Two same-event beliefs on the same observer (one first-hand,
one second-hand) collide on `BeliefKey` — section 5 specifies first-hand
priority on collision. Provenance is NOT part of identity.

### 2c. Invalid-provenance handling (v3 amendment-1)

A `BeliefRecord` is **malformed** if any of the following hold:

- `source_class` not in `{"first_hand", "second_hand"}`.
- `hop_count < 0`.
- `source_class == "first_hand"` AND `source_observer is not None`.
- `source_class == "second_hand"` AND `source_observer is None`.
- `source_class == "first_hand"` AND `hop_count != 0`.
- `source_class == "second_hand"` AND `hop_count != 1` (in v1; future
  Rumor v1 may relax to `hop_count >= 1`, gated by D083-A).
- `about_event_kind not in PHASE_4_D081_WITNESSED_KINDS`.

Production behavior:

- **Construction sites** (`BeliefFormationSystem` first-hand path,
  `TestimonySystem` second-hand path): well-formed by construction.
  Any malformed record reaching these construction sites is a code
  bug, not data drift.
- **Pruning** (`prune_belief_index`): malformed records are mapped to
  `source_class_rank = 0` (lowest rank, drops first) — see section 7.
  Pruning never silently preserves malformed records under prune
  pressure.

Test/debug behavior:

- **Test fixtures + debug builds**: a `validate_belief_record(record)`
  helper raises `ValueError` on malformed input. Used in test
  scaffolding to catch fixture bugs.
- **Production builds**: no runtime raise. Pruning rank-0 demotion is
  the production fail-safe; raise is a debug aid only. Rationale:
  raising in production on malformed records would crash on data
  edge cases that pruning can structurally absorb.

This is the explicit answer to Codex spec-pass v2 amendment 1
(invalid provenance handling explicit; pruning drops, not preserves).

---

## 3. New testimony system shape

### File

`hadar/sim/testimony.py` (new). Imports from `hadar.sim.belief`:
`BeliefIndex`, `BeliefRecord`. No imports from `settlement_query`,
`structure_query`, `supply`, `faction`.

### System contract

```python
from hadar.command import AddComponent, Command, UpdateComponent
from hadar.entity import EntityHandle
from hadar.phase import Phase
from hadar.system import System, SystemContext

from .belief import BeliefIndex, BeliefRecord
from .components import Position, Vitality

#: Local-contact radius. Chebyshev distance. See section 4.
TESTIMONY_RADIUS: int = 2

#: Floor for second-hand confidence. Records below this are dropped at
#: insert time, never inserted, never pruned.
TESTIMONY_CONFIDENCE_FLOOR: int = 1500   # 0..10000

#: Multiplicative integer decay numerator (denominator 10000).
#: floor(speaker_confidence * 7000 // 10000).
TESTIMONY_CONFIDENCE_DECAY_NUM: int = 7000
TESTIMONY_CONFIDENCE_DECAY_DEN: int = 10000

#: Per-tick speaker insertion budget. Speaker-rate-limited per Codex.
TESTIMONY_MAX_INSERTIONS_PER_SPEAKER_PER_TICK: int = 4

#: Hop-count cap. v1 is strict one-hop.
TESTIMONY_MAX_HOPS_V1: int = 1

#: Second-hand quota inside global cap (16 of 64).
TESTIMONY_SECOND_HAND_QUOTA: int = 16


class TestimonySystem(System):
    phase    = Phase.BOOKKEEPING                    # AFTER BeliefFormationSystem
    reads    = frozenset({Position, Vitality, BeliefIndex})
    writes   = frozenset({BeliefIndex})
    emits    = frozenset()
    consumes = frozenset()                          # NO ledger deref; copies BeliefRecords

    def run(self, ctx: SystemContext) -> Iterable[Command]: ...
```

### Singleton enforcement (v2 blocker-4 fix; v3 amendment-3 isinstance)

Production may register **at most one** `TestimonySystem` instance OR
subclass thereof. Two instances would each emit whole-component
`UpdateComponent(BeliefIndex)` commands; the later commit would
clobber the earlier one. Determinism by registration order is
preserved, but the result is incorrect (lost testimony insertions).

Enforcement (v3 amendment-3 strengthening):

- Registration helper / contract validation pass asserts:
  `sum(1 for s in system_list if isinstance(s, TestimonySystem)) <= 1`.
- **`isinstance()`, NOT `type(s) is TestimonySystem`** — Codex v2
  amendment 3: a future `ResidentTestimonySystem(TestimonySystem)`
  or `VisitorTestimonySystem(TestimonySystem)` subclass would
  bypass exact-type equality but not isinstance. Subclassing is a
  legitimate extension pattern; the singleton invariant must hold
  across the inheritance graph, not just the exact base class.
- Two or more matching instances raises `SystemContractError` at
  world bootstrap.
- Tests:
  - `test_only_one_testimony_system_in_default_registration` — try
    to register a second `TestimonySystem`, assert raise.
  - `test_singleton_catches_testimony_subclass` — try to register
    one `TestimonySystem` + one `class FooTestimony(TestimonySystem)`,
    assert raise. (v3 amendment-3 specific.)
- The command shape `UpdateComponent(observer,
  BeliefIndex(records=tuple_of_all_records))` is the locked form;
  commands are NOT a per-record commutative merge. This matches
  D082's existing `BeliefIndex` write shape and avoids introducing
  a new merge primitive.

### Phase ordering rationale

Engine `_run_phase` snapshot semantics: all systems in a phase run on
phase-start state; commits apply at end of phase in declared order.

- Tick T: `PerceptionSystem` writes new `WitnessLog` records. Commit at
  end of phase.
- Tick T+1: `BeliefFormationSystem` reads tick-T-committed witness,
  writes new first-hand `BeliefRecord`s. Commit at end of phase.
- Tick T+2: `TestimonySystem` reads tick-(T+1)-committed
  `BeliefIndex`, writes second-hand `BeliefRecord`s on listeners.
  Commit at end of phase.

Same-tick testimony cascade is structurally impossible because
`TestimonySystem` cannot see same-tick `BeliefFormationSystem` writes.
This is a feature, not a bug.

### `consumes = frozenset()`

Testimony does NOT dereference ledger Events. It copies existing
`BeliefRecord` provenance and metadata from speaker to listener. This
is deliberate — testimony has no business touching the ledger; the
speaker's first-hand belief is the input. Per `hadar/system.py`
contract doc, `consumes` declares "event kinds it reads from the ledger
this tick"; testimony reads zero event kinds.

### `reads` set rationale

- `Position` — speaker position + listener position for radius gate.
- `Vitality` — both speaker and listener must be alive
  (`vit.value > 0`). Dead speakers do not testify; dead listeners do
  not receive.
- `BeliefIndex` — speaker's existing first-hand beliefs (input);
  listener's existing index (de-dupe).
- `Senses` is **NOT** in the reads set (v2 blocker-5 fix). Codex spec-pass
  v1 flagged that `Senses` currently has only `sight_radius` (no hearing
  field), so capping testimony by `Senses.sight_radius` did not actually
  buy hearing safety; it only added an indirect coupling risk where a
  future site-fortification system could mutate `sight_radius` and turn
  testimony range site-dependent. v2 removes the dependency entirely.
  Range is purely `TESTIMONY_RADIUS` Chebyshev.

### Writes set rationale

- `BeliefIndex` — sole write target. Adds second-hand records to
  listener's index.

### No event emission

`emits = frozenset()`. v1 ships no `told` event. Reasons:

1. Consumer-only milestone discipline (D080 → D081 → D082 → D083 chain).
2. A `told` event would land in the ledger; if any future causal walk
   touched it, D083 would re-open and risk D076/D078/D079/D080 verdict
   drift.
3. Narrative consumers can read `BeliefIndex` directly. v2 may add
   `told` if a narrative system needs causal provenance for testimony
   propagation specifically.

---

## 4. Local-contact rule

### Geometry (v2: pure Chebyshev, no Senses)

`Position`-only Chebyshev distance gate. NO `settlement_query` import.
NO `present_population`. NO site-anchor lookup. **NO `Senses` cap**
(v2 blocker-5 fix).

```
contact(speaker, listener) ⇔
    speaker.alive
    AND listener.alive
    AND speaker != listener
    AND chebyshev(speaker.pos, listener.pos) <= TESTIMONY_RADIUS
```

That's it. One predicate, one constant, three preconditions. No
indirect couplings.

### Why pure Chebyshev (Codex v1 v2-blocker-5 rationale)

`Senses` currently has only `sight_radius`. Capping testimony with
`min(TESTIMONY_RADIUS, sight_radius)` did NOT add hearing safety
because there is no hearing dimension to cap. It only added a future
coupling risk: any system that mutates `sight_radius` (e.g., a future
site-fortification buff, a "high ground" perception bonus, blindness
status, sleeping state) would silently change testimony range. That is
Gate-1-creep-by-the-side-door.

A pure `TESTIMONY_RADIUS = 2` cap is local-contact-by-construction.
If we ever add a hearing radius to `Senses`, that's the trigger to
re-open D083 with a hearing-aware contact rule, deliberately, with
its own Codex pass.

### Why position-only (architectural)

D082 already gates belief locality via WitnessLog mask geometry alone
(Chebyshev vs `Senses.sight_radius`) without `settlement_query`. D083
inherits this discipline. The "intra-site" framing is enforced by
**radius geometry**, not by site-membership query. A listener and
speaker that happen to be at the same site are intra-site by
proximity; one that wandered out is no longer in contact.

This is Gate-1-clean. No `present_population` dependency. No D079
verdict risk from settlement-membership churn.

### `TESTIMONY_RADIUS = 2` rationale

Strictly tighter than `SITE_PROXIMITY_RADIUS = 4` (D081). This is
"local contact" — face-to-face, adjacent or one-tile separation. Not
"shouting across the settlement." Reading without `Senses` makes the
constant the sole knob; if v1 testimony footprint is wrong, the
re-tune is purely numerical (re-open trigger D083-F unchanged: cap
above 4 reopens D083).

### Player-not-privileged

The geometry rule is uniform. A player creature with `Position` and
`Vitality` participates as speaker AND listener under exactly the same
predicate. No `is_player` branch, no exception path.

---

## 5. Insertion / de-dupe rule

### Eligibility predicate per (speaker, listener, candidate_belief)

Testimony fires when ALL of the following hold (v2 amendment-1: every
condition is structural / field-level, not a prose check):

1. `speaker.vitality.value > 0` AND `listener.vitality.value > 0`.
2. `speaker != listener`.
3. `contact(speaker, listener)` per section 4.
4. Speaker has a `BeliefRecord` `B` in its `BeliefIndex` satisfying
   ALL FOUR structural fields (Codex v2 amendment-1):
   - `B.source_class == "first_hand"` — only first-hand beliefs are
     transmittable in v1; second-hand is the terminal hop.
   - `B.source_observer is None` — first-hand records always have None
     here; this is a defense-in-depth check that catches a malformed
     first-hand record sneaking through.
   - `B.hop_count == 0` — first-hand records always have 0 here; same
     defense-in-depth.
   - `B.about_event_kind in PHASE_4_D081_WITNESSED_KINDS` — D082
     source-kind guard inherited; rejects any record whose event kind
     is outside the locked 6-kind set.
5. Listener does NOT already have a `BeliefRecord` `B'` with:
   `BeliefKey(listener, B.about_event_id, B.interpretation_version)`
   present in `listener.BeliefIndex`.
   - **First-hand priority rule**: if listener already has ANY belief
     about that event (first or second hand at same
     interpretation_version), testimony is NO-OP. No churn from
     repeated speakers.
   - **First-hand replacement**: when listener LATER witnesses the
     event first-hand, `BeliefFormationSystem` upgrades the record
     (section 5b below). Testimony does not overwrite; first-hand
     formation does.
6. Decayed confidence at insertion time meets the floor:
   `floor(B.confidence * 7000 // 10000) >= TESTIMONY_CONFIDENCE_FLOOR`.
7. The (listener, B.about_event_id, B.interpretation_version) tuple
   has not already been added by THIS testimony tick from a different
   speaker. **Tied-tick de-dupe rule**: if multiple eligible speakers
   could testify to the same listener about the same event in one
   tick, lowest `EntityHandle.id` speaker wins (deterministic, applies
   uniformly to player and NPC handles).

### 5b. First-hand replacement of existing second-hand (v2 blocker-2 fix)

When `BeliefFormationSystem` (D082, extended) is forming a first-hand
`BeliefRecord` for an observer at tick T, and the observer's existing
`BeliefIndex` contains a `BeliefRecord` `B_existing` with the same
`BeliefKey(observer, about_event_id, interpretation_version)`:

- If `B_existing.source_class == "second_hand"`: **REPLACE** with the
  newly-forming first-hand record. First-hand supersedes hearsay. The
  previous second-hand record is discarded; no audit metadata is
  preserved (Codex v1 open-question answer: "no for v1; replace
  cleanly; direct perception supersedes hearsay").
- If `B_existing.source_class == "first_hand"`: NO-OP (idempotent
  re-formation; D082 existing behavior).

Without this rule, a listener can hear about an event, later witness
it directly, and remain stuck with second-hand provenance — a
correctness bug Codex flagged as blocker-2.

This rule lives inside `BeliefFormationSystem` (D082, extended in
D083), NOT inside `TestimonySystem`. Testimony never overwrites.
First-hand formation does.

### Speaker rate-limit

Per `TESTIMONY_MAX_INSERTIONS_PER_SPEAKER_PER_TICK = 4`. Each speaker
emits at most 4 testimony insertions per tick across all listeners and
all events combined. Listener selection within a speaker's budget:
deterministic ordering by `(listener.handle.id ASC,
candidate_belief.about_event_id ASC)`, take first 4.

This bound is **per speaker**, not per listener; a listener with N
adjacent speakers receives up to N testimony insertions per tick, each
from a different speaker, capped also by the listener's own per-event
de-dupe (rule 5). Cascade explosion prevented by listener-side dedup,
not by speaker-side budget.

### Constructed second-hand `BeliefRecord` (v2 blocker-3 fix: all 11 fields)

The full record is constructed in one expression with EVERY field
explicit. No defaults. No partial copy. This is the locked construction
form for v1.

```python
BeliefRecord(
    # ----- D082 fields (7) -----
    about_event_id        = B.about_event_id,                          # back-ref
    formed_at_tick        = ctx.tick,                                  # NEW tick, not B.formed_at_tick
    confidence            = floor(B.confidence * 7000 // 10000),       # decayed
    known_aspects         = B.known_aspects,                           # mask copy
    attribution_override  = B.attribution_override,                    # INHERIT speaker
    attribution_rule      = B.attribution_rule,                        # locked v1: MOST_RECENT_SAME_KIND
    interpretation_version = B.interpretation_version,                 # 0 in v1
    # ----- D083 provenance fields (4) -----
    source_class          = "second_hand",                             # locked literal
    source_observer       = speaker.handle,                            # speaker EntityHandle
    hop_count             = 1,                                         # locked v1
    about_event_kind      = B.about_event_kind,                        # copied; never re-deref
)
```

`formed_at_tick = ctx.tick` is the listener's hearing tick, NOT the
speaker's earlier formation tick. `_drop_key` uses `formed_at_tick` for
tiebreaks; the listener's local recency timestamp is the right value
for listener-local pruning.

`confidence` is decayed at construction; not stored as
"speaker_confidence + decay metadata". Once formed, the record is
self-contained.

### Attribution propagation (NOT belief sync)

Listener inherits speaker's `attribution_override` directly. Listener
does NOT re-run `MOST_RECENT_SAME_KIND` against listener's own prior
witness history. Codex GREEN-LIGHT noted: re-running collapses
testimony into "belief sync" and loses D037's reserved intent of
political-memory propagation.

This means:

- Two listeners hearing the same speaker get the SAME
  `attribution_override` regardless of their prior witness histories.
- Two listeners hearing different speakers (with divergent first-hand
  beliefs about the same event) get DIFFERENT
  `attribution_override`s. **This is the test of D083 success**:
  political-memory divergence by listening cohort.

### `interpretation_version` discipline

v1 keeps `interpretation_version = 0` everywhere. Reserved for v2
re-interpretation (e.g., listener later witnesses the event first-hand
and contradicts second-hand belief; out of scope for D083).

---

## 6. Confidence decay and floor

### Decay rule

```python
listener_confidence = floor(speaker.confidence * TESTIMONY_CONFIDENCE_DECAY_NUM // TESTIMONY_CONFIDENCE_DECAY_DEN)
                    = floor(speaker.confidence * 7000 // 10000)
```

Integer-only math. No floats. Same discipline as D008 (sim math is
integer; floats are renderer-only).

### Multiplicative not additive

Codex GREEN-LIGHT noted: additive deduction makes high/low confidence
behave too similarly across hops. Multiplicative preserves the
relative spread — a confident speaker still produces more confident
hearsay than an unsure one.

### Floor

`TESTIMONY_CONFIDENCE_FLOOR = 1500`. Records with decayed confidence
below this are dropped at insert time. Reasons:

- Prevents low-confidence speakers from spawning hearsay junk in
  listener indices.
- Bounds index pollution under `TESTIMONY_SECOND_HAND_QUOTA = 16`.
- A single-hop decay of 0.7 means: speaker confidence below
  ~2143/10000 cannot transmit (2143 * 0.7 = 1500.1). This implicitly
  caps testimony to "moderately confident or better" speakers.

### No re-decay on re-tell

Since v1 is strict one-hop, listener cannot re-testify. A future
Rumor v1 D-decision will define multi-hop decay (likely the same
multiplicative rule, applied per hop, with `hop_count <=
RUMOR_MAX_HOPS`). D083 explicitly forbids `hop_count > 1`.

---

## 7. Pruning / quota rule (v2: source-class-aware, shared module function)

### Codex blocker-1 root cause and fix

v1's two-tier rule had a structural bug: tier-2 family-quota and
global-cap pruning still used the original `_drop_key` (class-blind),
so a 5000-confidence first-hand could be evicted while a 5001-confidence
same-family second-hand survived in the post-tier-1 set. The two-tier
quota cap on second-hand (≤16) does NOT guarantee first-hand priority
within a family-quota drop.

v2 fix: drop ordering is **source-class-aware at every decision point**.
Second-hand always drops before first-hand within the same drop scope
(family or global). The 16-record second-hand quota is preserved as a
hard cap, but the invariant is enforced by ordering, not by tiering.

### Shared module-level pruning function (v1 open-question answer)

Codex v1 open-question: "Is `BeliefFormationSystem._merge_and_prune`
the shared pruning point for both D082 and D083? If yes, source-class-
aware pruning belongs there, not only inside `TestimonySystem`."

**Answer: yes, shared.** v2 extracts pruning into a module-level pure
function in `hadar/sim/belief.py`:

```python
def prune_belief_index(
    candidate_records: list[BeliefRecord],
    family_by_kind: dict[str, str],
    family_quotas: dict[str, int],
    second_hand_quota: int,
    max_records: int,
) -> tuple[BeliefRecord, ...]:
    """Source-class-aware pruning shared by BeliefFormationSystem and
    TestimonySystem. Pure function; same input produces same output.
    """
```

Both systems call this function with their merged candidate list.
`TestimonySystem` does not duplicate logic, does not own its own
pruning rule. Single source of truth.

`prune_belief_index` reads `BeliefRecord.about_event_kind` (the v2
provenance field) directly for family classification — no transitive
witness lookup, no `read_belief_inputs`, no ledger deref. This is one
of the reasons `about_event_kind` is captured at formation time
(orphan-belief rescue): pruning works even after the underlying
witness is gone.

### Pruning algorithm (locked v3)

`source_class_rank` definition (v3 amendment-2):

```python
def source_class_rank(record: BeliefRecord) -> int:
    """Pruning priority. Lower rank drops first. Higher rank survives.

    Maps malformed / unknown source_class to the lowest rank, so
    malformed records ALWAYS drop before any valid first-hand record.
    """
    sc = record.source_class
    if sc == "first_hand":
        return 2
    if sc == "second_hand":
        return 1
    return 0   # unknown / malformed → drops first
```

The three-tier rank (0 unknown, 1 second-hand, 2 first-hand) means:

- Malformed records drop before second-hand records of the same
  family / same drop scope.
- Second-hand records drop before first-hand records of the same
  family / same drop scope.
- Within a rank, `_drop_key` order applies (D082 ordering: confidence
  ASC, has_attribution_override DESC=1 first, formed_at_tick ASC,
  about_event_id ASC).

This is Codex v2 amendment-2: "Pin source_class_rank behavior for
unknown values. Do not let unknown source_class sort after first-hand
by accident. Unknown provenance must fail validation or drop before
valid first-hand."

Step 1 — second-hand global quota:

- If `count(records where source_class == "second_hand") >
  second_hand_quota`, drop second-hand records by `_drop_key` ASC
  until count ≤ quota.
- First-hand records untouched in this step.
- Malformed records ARE NOT dropped in this step (they may survive
  step 1 if not over second-hand quota themselves; step 2 + step 3
  handle them via rank-0).

Step 2 — family quotas:

- For each family `f` in `family_by_kind`:
  - Let `members = [r for r in records if family_of(r) == f]`.
  - If `len(members) <= family_quotas[f]`, keep all.
  - Else: sort by `(source_class_rank(r), _drop_key)` ASC.
    Drop lowest until `len(members) == family_quotas[f]`.
  - **All same-family malformed records drop before second-hand;
    all same-family second-hand records drop before first-hand.**
    Within a rank, `_drop_key` order applies.

Step 3 — global cap:

- If `len(records) > max_records`, sort the union by
  `(source_class_rank(r), _drop_key)` ASC and drop lowest until
  count = max. Same rank-aware ordering: malformed → second-hand →
  first-hand.

### `family_of` helper for second-hand records

Second-hand records carry `about_event_kind` directly, so:

```python
def family_of(record: BeliefRecord, family_by_kind: dict[str, str]) -> Optional[str]:
    return family_by_kind.get(record.about_event_kind)
```

No witness lookup, no `read_belief_inputs`. v2 uses the captured field.
v1 read family from witness; v2 reads from belief itself. This change
is part of D083 because D082 first-hand records now also have
`about_event_kind` (section 2 amendment populates it at formation).

### First-hand-dominates invariant (v2 strengthened)

After pruning, the following must always hold:

```
count(records) <= max_records (= 64)
count(second_hand) <= second_hand_quota (= 16)

For every family f, every drop scope:
    no first_hand record in f is dropped while any second_hand record in f survives.
```

The Codex combat-family corner case (20 first-hand + 8 second-hand,
cap 24) is now resolved: step 2 sorts by `(source_class_rank,
_drop_key)`, all 8 second-hand drop before any first-hand. After
step 2: 20 first-hand + 0 second-hand = 20 records, well under
family cap 24. First-hand untouched.

Tests: `test_first_hand_dominates_under_family_overflow` and
`test_first_hand_dominates_under_global_overflow` cover both paths.

### Confidence-tie protection (v2 mechanism)

`(source_class_rank, confidence ASC, ...)` ordering means
second-hand 5001 STILL drops before first-hand 5000 in any same-family
contention. The class axis dominates the confidence axis.

### What about per-class family sub-quotas?

Codex v2 amendment: "No per-class family sub-quotas. They would add
policy complexity without solving the real bug. Source-class-aware drop
ordering solves it directly." v2 adopts this stance.

---

## 8. Re-open triggers

D083 inherits all D082 re-open triggers (A through V). In addition,
the following D083-specific triggers fire:

| ID | Trigger condition |
|----|---|
| D083-A | Hop cap raised above 1 in v1 (multi-hop is Rumor v1, not D083). **v2 strengthening (Codex amendment 2)**: any future `hop_count > 1` requires a NEW lineage-tracking design D-decision before the cap is raised. `hop_count: int` alone is NOT sufficient for loop prevention or rumor audit — the future system needs at minimum an `origin_observer: EntityHandle` field, possibly a full `propagation_chain: tuple[EntityHandle, ...]`. Raising the cap without that design re-opens D083 AND blocks ship until the lineage design ships. |
| D083-B | `TestimonySystem.consumes` becoming non-empty (would re-open D082 trigger O — testimony does not deref ledger). |
| D083-C | `TestimonySystem.writes` extending beyond `{BeliefIndex}` (any write to `WitnessLog`, ledger, or any other component is a Witness/Testimony fusion violation — D037 reserved discipline). |
| D083-D | `attribution_override` re-derivation on listener instead of inheritance (collapses testimony to belief sync; loses political-memory shape). |
| D083-E | Confidence decay rule changed from multiplicative-7000 (re-tunes the system; needs Codex re-pass). |
| D083-F | `TESTIMONY_RADIUS` raised above `SITE_PROXIMITY_RADIUS = 4` (becomes site-news broadcast, no longer local contact). |
| D083-G | `TESTIMONY_RADIUS` derived from `settlement_query` or any site-membership lookup (Gate 1 creep). |
| D083-H | D076/D078/D079/D080 verdict drift caused by D083 (analog of D082 trigger G — must stay verbatim). |
| D083-I | D082 pruning order changed in a way that allows first-hand records to be dropped while same-family second-hand records exist. |
| D083-J | `TestimonySystem` introducing RNG use (analog of D082 trigger U — testimony is deterministic per tick). |
| D083-K | New `told` ledger event introduced; OR if introduced, it lands in any of D076/D078/D079/D080 causal walks. |
| D083-L | `BeliefRecord.source_class` admitting a third value beyond `"first_hand" | "second_hand"` (would require D083 amendment + Codex re-pass — e.g., "rumor" must come via Rumor v1, not by silent third-class admission). |
| D083-M | `BeliefRecord.about_event_kind` populated by direct ledger dereference outside `read_belief_inputs` (reuses D082 trigger O scope; explicit here for the new field). |
| D083-N | Any `TestimonySystem` read of `settlement_query`, `present_population`, `mouths_to_feed`, `defenders`, `labor_force`, `resident_population` (Gate 1 isolation). |
| D083-O | `TESTIMONY_SECOND_HAND_QUOTA` raised above 32 (half the global cap is the architectural bound for "first-hand dominates"; above that, second-hand can outvote first-hand under family-quota rotations). |
| D083-P | Listener selection eligibility relaxed to `Vitality > 0` only (drops the speaker-must-have-first-hand-belief gate; would allow second-hand-to-second-hand transmission, i.e. multi-hop disguised as eligibility). |
| D083-Q | D080 / D078 events entering testimony either directly (TestimonySystem reading those event kinds) or transitively (a future BeliefFormationSystem extension reading them and second-hand records inheriting `about_event_kind`). |
| D083-R | Player-special predicate added to `contact()` (player-not-privileged violation). |

D082 amendment-class trigger (new):

| ID | Trigger condition |
|----|---|
| D082-W | `BeliefRecord` field set extended beyond the 11 fields locked by D083 (7 D082 + 4 D083 provenance) without a Codex pass + D-decision. |

---

## 9. Out-of-scope (v1)

- **Gate 1 work** of any form. No `present_population`. No
  `settlement_query`. No site-membership query.
- **Multi-hop / rumor cascade**. `hop_count > 1` is structurally
  rejected at insert time. Rumor v1 is a future D-decision.
- **`told` ledger event**. Testimony does not appear in the ledger.
  Future v2 may add if narrative needs causal provenance.
- **Cross-site propagation**. Geometry is `TESTIMONY_RADIUS` Chebyshev
  only; "site" is emergent from proximity.
- **Faction-aligned distortion**. Listener inherits speaker's
  `attribution_override` literally. No distortion by faction
  hostility, no skew, no lying.
- **Lying**. Speakers tell what they believe (their first-hand
  `BeliefRecord` content). Deceit is a future system.
- **Behavior reads / INTENT reads** of `BeliefIndex` from any system
  including `TestimonySystem` itself.
- **WitnessLog writes**. Testimony writes only `BeliefIndex`. The
  Witness-vs-Testimony cliff is the central D037 discipline.
- **Testimony-created `WitnessRecord`**. By definition. Witness =
  first-hand. Always.
- **Belief revision / correction**. If listener already has a belief
  about an event, testimony does NOT overwrite. v2 may revisit when
  contradiction-handling is designed.
- **Multi-rule attribution propagation**. `attribution_rule` is copied
  from speaker; listener does not switch rules.
- **D080 `faction_*` events as testimony input**. Testimony reads
  `BeliefIndex`; D082 source-kind guard already excludes D080 events
  from `BeliefIndex`; transitively D083 inherits the exclusion.
- **D078 `supply_*` events as testimony input**. Same transitive
  exclusion via D082.
- **Player-special listener / speaker rules**. Player-not-privileged.
- **Narrative output / dialogue UI**. Out of scope; v2 narrative may
  read `BeliefIndex` and `source_observer` for "X told Y about Z"
  rendering.
- **Same-tick speaker → listener cascade**. Engine snapshot semantics
  prevent same-tick cascade; we do not invent special same-tick paths.
- **Cross-observer attribution recomputation**. See section 5; not
  D037 v1 intent.
- **Trust networks / source weighting**. All speakers are equal in
  v1; future faction memory may add weighted trust.

---

## 10. Test plan

Target test count: **~71 unit tests in a new `tests/test_d083_testimony.py`**
(v1 sketched 40-60; v2 enumerated 59 sections + 8 v2-amendment = 67;
v3 adds 1 amendment-4 replacement-then-prune test + 3 amendment-1
invalid-provenance tests = 71). Slow-tier: zero new slow tests (D079
baseline must stay verbatim).

### Component / amendment shape (8 tests)

1. `BeliefRecord` is frozen + slots after amendment.
2. `BeliefRecord` has exactly 11 fields (7 D082 + 4 D083); enumerate.
3. Existing first-hand record default values: `source_class`,
   `source_observer`, `hop_count`, `about_event_kind` all
   correctly defaulted by `BeliefFormationSystem`.
4. `source_class` is restricted to `{"first_hand", "second_hand"}` by
   convention; verify via construction tests on every code path.
5. `BeliefKey` shape unchanged (3 fields still).
6. Identity collision: two `BeliefRecord`s with same `BeliefKey` but
   different `source_class` are distinct values but have the same
   identity for de-dupe purposes (rule 5 in section 5).
7. `interpretation_version = 0` everywhere in v1.
8. Naming guard: AST grep test for `BeliefRecord.about_event_kind`
   never aliased to plain `event_kind`.

### Local-contact rule (8 tests, v2: pure Chebyshev)

9. `contact()` returns False at Chebyshev > `TESTIMONY_RADIUS`.
10. `contact()` returns True at Chebyshev ≤ `TESTIMONY_RADIUS` (positive
    case; speaker and listener both alive, distinct entities).
11. Boundary: `contact()` returns True at Chebyshev exactly equal to
    `TESTIMONY_RADIUS = 2`; returns False at Chebyshev = 3.
12. Dead speaker: `contact()` returns False.
13. Dead listener: `contact()` returns False.
14. Same entity (speaker == listener): `contact()` returns False.
15. No `settlement_query` import: AST grep guard test on
    `hadar/sim/testimony.py`.
16. No `Senses` import / no `Senses` reference in `contact()` predicate
    OR `TestimonySystem.reads`: AST grep guard test (v2 blocker-5
    structural enforcement).

### Insertion / de-dupe rule (10 tests)

17. Listener with no existing belief receives second-hand record.
18. Listener with existing first-hand belief on same event: testimony
    is NO-OP (first-hand priority).
19. Listener with existing second-hand belief on same event: testimony
    is NO-OP (no churn from repeated speakers).
20. Tied-tick de-dupe: two speakers eligible for same listener+event,
    lowest-handle-id speaker wins.
21. Speaker rate-limit: speaker with 5 eligible listeners produces
    only 4 insertions per tick (deterministic listener choice).
22. Speaker rate-limit deterministic ordering: re-run same scenario,
    same 4 listeners chosen.
23. `source_observer` correctly set to speaker handle.
24. `hop_count = 1` always on second-hand records.
25. `about_event_kind` correctly copied from speaker `BeliefRecord`.
26. Speaker with only second-hand beliefs: NO testimony fires (only
    first-hand transmittable in v1; rule 4 in section 5).

### Attribution propagation (6 tests)

27. Listener inherits speaker `attribution_override` literally.
28. Listener does NOT re-run `MOST_RECENT_SAME_KIND`: prove by
    constructing speaker with override = E_x, listener with prior
    witness history that would have produced override = E_y;
    listener's belief shows E_x.
29. Two listeners + same speaker → same `attribution_override` (cohort
    consensus).
30. Two listeners + different speakers (with divergent
    `attribution_override`) → different `attribution_override`
    (political-memory divergence; v1 success criterion).
31. `attribution_rule` copied from speaker (locked
    `MOST_RECENT_SAME_KIND` in v1).
32. Speaker with `attribution_override = None` produces listener
    record with `attribution_override = None` (no fabrication).

### Confidence decay (5 tests)

33. Decay formula: speaker conf 10000 → listener conf 7000.
34. Decay formula: speaker conf 5000 → listener conf 3500.
35. Floor enforcement: speaker conf 2000 → decayed 1400 < floor 1500
    → NO insertion.
36. Floor edge: speaker conf 2143 → decayed 1500 = floor → insertion
    happens.
37. Integer truncation: speaker conf 7777 → decayed
    floor(7777*7000//10000) = 5443 (no rounding bug).

### Pruning / quota (8 tests)

38. Second-hand quota cap: 17 second-hand records → prune drops
    lowest-`_drop_key` second-hand to 16.
39. First-hand-dominates: 48 first-hand + 32 second-hand → all 48
    first-hand survive; second-hand reduced to 16.
40. First-hand never evicted at confidence tie with second-hand of
    same family: first-hand confidence 5000, second-hand confidence
    5000, same family, total > 64 → first-hand survives.
41. Family quotas still apply post-second-hand-trim.
42. Pruning is deterministic: same input → same output records.
43. Idempotent re-run: TestimonySystem on same world state two ticks
    in a row produces ZERO new records (de-dupe holds).
44. Orphaned second-hand record (witness pruned away on speaker side):
    listener's record persists per existing D082 orphan-belief
    semantics.
45. Pruning sort key tiebreak: equal confidence + equal
    `attribution_override`-ness → older `formed_at_tick` drops first.

### Phase ordering / engine semantics (4 tests)

46. Two-tick lag: tick T witness → tick T+1 first-hand belief → tick
    T+2 second-hand belief.
47. Same-tick cascade impossible: TestimonySystem at tick T cannot see
    BeliefFormationSystem's tick T writes.
48. Phase order honored: TestimonySystem registered AFTER
    BeliefFormationSystem in BOOKKEEPING; verify via system registry
    inspection.
49. `consumes = frozenset()` honored: AST grep guard for
    `world.ledger.get` in `hadar/sim/testimony.py` returns zero
    matches.

### Causality / Gate-1 / D079 isolation (5 tests)

50. AST grep: `hadar/sim/testimony.py` does NOT import from
    `settlement_query`, `structure_query`, `supply`, `faction`.
51. AST grep: `BeliefRecord` second-hand records are not used as
    `direct_causes` anywhere in production.
52. `BeliefKey` int-incompatibility preserved (D082 trigger S).
53. D079 harness regression: harness output verbatim with
    `TestimonySystem` registered. Net outcome unchanged.
54. D080 / D078 source-kind exclusion preserved transitively:
    construct second-hand record from speaker first-hand belief that
    was constructed from a hypothetical D080 witness — should be
    impossible because D082 source-kind guard already blocks D080
    witness from becoming first-hand belief; testimony has nothing
    to copy.

### v2 additions — package-level allowlist guards (Codex amendment 3) (5 tests)

55a. AST grep at package level: `world.ledger.get` calls in
     `hadar/sim/*.py` are restricted to a known allowlist —
     `read_belief_inputs` in `belief.py` and existing perception
     pipeline. New consumers (testimony, narrative readers) must NOT
     introduce ledger derefs without explicit Codex approval.
55b. AST grep: `WitnessRecord(...)` construction sites in
     `hadar/sim/*.py` are allowlisted to perception code only.
     `testimony.py` and any future cross-observer system MUST NOT
     construct `WitnessRecord`. (Witness=first-hand cliff guard.)
55c. AST grep: production writes of `WitnessLog` (commands or direct
     assignment) are allowlisted to first-hand perception systems
     only. Testimony cannot write `WitnessLog`.
55d. Singleton enforcement test: register two `TestimonySystem`
     instances in the same world; expect `SystemContractError`.
55e. Contract test: `TestimonySystem.consumes == frozenset()`,
     `TestimonySystem.emits == frozenset()`, `Senses NOT in reads`.

### v2 additions — mask edge tests (Codex amendment 4) (3 tests)

55f. Mask edge: WitnessRecord with `ASPECT_ACTOR_KIND` visible AND
     `ASPECT_EVENT_KIND` hidden → `read_belief_inputs(...).kind is
     None` → `BeliefFormationSystem` skips the record (no first-hand
     belief formed) → `TestimonySystem` has nothing to transmit.
     Confirms the source-kind guard is the only path; ACTOR_KIND
     visibility alone does NOT bypass it.
55g. Mask edge: speaker has a first-hand belief with
     `about_event_kind = "raid_initiated"` (legal kind) but listener's
     existing index has a corrupted/stale record with
     `about_event_kind` outside the 6-kind set → testimony eligibility
     check (rule 4) rejects, NO insertion. Defense-in-depth audit.
55h. Mask edge: speaker `attribution_override = None`, listener
     receives second-hand record with `attribution_override = None`.
     No fabrication.

### Determinism / regression (3 tests)

55. Same seed, same world, same two ticks: identical tuple of
    second-hand records on every observer.
56. No event emission: `TestimonySystem.run` returns commands but
    every command is `AddComponent` or `UpdateComponent` of
    `BeliefIndex`; no `EmitEvent` commands.
57. No RNG use: instrument `ctx.rng` calls during a tick with
    TestimonySystem active; expect zero calls (D083-J guard).

### v3 additions — first-hand replacement + pruning interaction (Codex v2 amendment-4) (1 test)

56a. **Replacement-then-prune interaction** (v3 amendment-4): given
     a listener at 64-record cap (e.g., 48 first-hand + 16
     second-hand) including a second-hand record `B_old` for event
     E, when listener witnesses E first-hand at tick T:
     - `BeliefFormationSystem` upgrades the second-hand record to
       first-hand (replacing `B_old` on same `BeliefKey`).
     - `prune_belief_index` runs on the merged candidate list (no
       duplicate same-key records permitted).
     - Assert: upgraded record survives pruning. NO duplicate
       `BeliefKey(observer, about_event_id, interpretation_version)`
       in the resulting `BeliefIndex`.
     - Assert: total count <= 64; second-hand count ≤ 16.
     - Assert: family-aware drop order continues to honor
       `source_class_rank` after the upgrade.

### Player-not-privileged (2 tests)

58. Player creature as speaker: testifies under same predicate as
    NPC; no special-case branch.
59. Player creature as listener: receives second-hand record under
    same predicate as NPC; no `is_player` exception path.

### v3 additions — invalid-provenance handling (Codex v2 amendment-1) (3 tests)

56b. **Validator raises on malformed source_class**: construct a
     `BeliefRecord` with `source_class = "rumor"` (not in locked
     enum) and call `validate_belief_record(record)`. Expect
     `ValueError`. (test/debug helper)
56c. **Pruning demotes unknown source_class**: insert a record with
     `source_class = "synthetic"` into a 65-record candidate list
     alongside valid first-hand and second-hand records; run
     `prune_belief_index`. Assert the malformed record is dropped
     FIRST (rank 0). Assert no valid record drops while malformed
     remains.
56d. **Pruning preserves first-hand vs malformed-second-hand**:
     same-family malformed second-hand record (e.g., `source_class
     = "second_hand"` with `source_observer = None`) at confidence
     9999, plus first-hand 1000 same family, family at quota.
     Assert malformed drops; first-hand 1000 survives. Confidence
     does NOT outweigh rank.

### Total: ~71 tests (v3: 67 v2-baseline + 1 v3 amendment-4 + 3 v3 amendment-1 = 71), all default-tier (no `pytest.mark.slow`)

Expected runtime: 1-3s. Within Trigger T threshold.

### Slow-tier: D079 harness re-run (existing slow test)

After implementation, run `pytest -m slow tests/` and verify
verdicts unchanged from D082 baseline. NOT a new test; uses
existing harness gating.

---

## 11. Codex consult prompt

Used after this draft is reviewed by the human. Pasted with full
verified API surfaces. See section "Codex consult brief" appended at
end of this spec.

---

## Appendix A: Locked constants

```python
# hadar/sim/testimony.py
TESTIMONY_RADIUS                            = 2
TESTIMONY_CONFIDENCE_FLOOR                  = 1500    # 0..10000
TESTIMONY_CONFIDENCE_DECAY_NUM              = 7000
TESTIMONY_CONFIDENCE_DECAY_DEN              = 10000
TESTIMONY_MAX_INSERTIONS_PER_SPEAKER_PER_TICK = 4
TESTIMONY_MAX_HOPS_V1                       = 1
TESTIMONY_SECOND_HAND_QUOTA                 = 16

# hadar/sim/belief.py (extended)
BELIEF_MAX_RECORDS_PER_OBSERVER             = 64       # unchanged
ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND      = "MOST_RECENT_SAME_KIND"  # unchanged
```

## Appendix B: Surface symbol exports

Exports added to `hadar/sim/__init__.py`:

- `TestimonySystem`
- `TESTIMONY_RADIUS`
- `TESTIMONY_CONFIDENCE_FLOOR`
- `TESTIMONY_CONFIDENCE_DECAY_NUM`
- `TESTIMONY_CONFIDENCE_DECAY_DEN`
- `TESTIMONY_MAX_INSERTIONS_PER_SPEAKER_PER_TICK`
- `TESTIMONY_MAX_HOPS_V1`
- `TESTIMONY_SECOND_HAND_QUOTA`

`BeliefRecord` retains its existing export but with the extended field
set; `source_class`, `source_observer`, `hop_count`, `about_event_kind`
become accessible attributes. Existing imports unaffected.

## Appendix C: Files touched

Production:
- `hadar/sim/belief.py` — `BeliefRecord` field extension; default
  population in `BeliefFormationSystem.run`; pruning extension for
  second-hand quota tier.
- `hadar/sim/testimony.py` — NEW. `TestimonySystem` and constants.
- `hadar/sim/__init__.py` — export additions.

Tests:
- `tests/test_d083_testimony.py` — NEW. ~59 tests.
- `tests/test_d082_belief.py` — `BeliefRecord` field-count test
  updated from 7 → 11; defaults test added; otherwise unchanged.

Tools / harness:
- `tools/run_phase4_exit_criterion.py` — register `TestimonySystem`
  in BOOKKEEPING after `BeliefFormationSystem` for D079 regression
  evidence (analog of D082 closeout).

Spec / decision:
- `D083_SPEC_DRAFT.md` — this file.
- `DECISIONS.md` — D083 entry to be appended ONLY after Codex
  GREEN-LIGHT and human approval.

## Appendix D: D079 regression contract (post-D083)

After D083 ships, the following must hold:

1. `pytest tests/` (default tier) → all green.
2. `pytest -m slow tests/` (slow tier) → all green.
3. `tools/run_phase4_exit_criterion.py` produces VERBATIM:
   - SUPPLY_CHOKE EMERGENT depth=6
   - STRUCTURAL_UNDERSUPPLY EMERGENT depth=6
   - DISTANT_HAMLET ENGINEERED depth=3
   - SUITE VERDICT: 2 of 3 EMERGENT → MET

ANY drift in any of three → D083 implementation halts AND D079
re-opens (Trigger D083-H).

## Appendix E: Generalizable rules to lock at SHIP time

(Promoted only after Codex GREEN-LIGHT + impl + ship.)

1. **Provenance fields land in v1, not v2.** Codex GREEN-LIGHT named
   "provenance collapse" as the failure mode if added later. When a
   new substrate consumer can multiply records, source/hop metadata
   is structural, not optional.
2. **Source-class-aware pruning, NOT class quotas on top of class-blind
   pruning** (v2 amendment, replaces v1 rule 2). When adding a second
   class to a bounded index, drop ordering at every decision point
   (family, global, etc.) must include `source_class_rank` as the
   primary axis. A class-quota tier on top of class-blind pruning is
   structurally insufficient — within a family-quota drop, class-blind
   `_drop_key` can still evict a higher-priority record. Codex v1
   spec-pass blocker.
3. **Inherit, don't recompute.** Cross-observer propagation copies
   speaker's interpretation. Recomputing on listener collapses
   propagation into sync and loses the divergence emergent.
4. **`consumes = frozenset()` for cross-observer copy systems.**
   Testimony copies BeliefRecords; it does NOT consume ledger events.
   Future cross-observer systems should follow.
5. **Lag stacks: perceive-tick + interpret-tick + propagate-tick.**
   Each consumer in the chain accepts one extra tick of lag from its
   predecessor's commits. Cascade explosion is structurally
   prevented by snapshot semantics.
6. **Singleton enforcement for whole-component-replacement systems**
   (v2 addition, Codex blocker-4). A system whose write shape is
   `UpdateComponent(target, NewWholeValue)` must be registered at most
   once; two instances clobber each other deterministically but
   incorrectly. Either enforce singleton at registration, or rewrite
   to a commutative per-record merge command. Singleton is the smaller
   v1 answer for component types like `BeliefIndex`.
7. **Strict superseding direction: first-hand replaces second-hand,
   never the reverse** (v2 addition, Codex blocker-2). When a new
   record arrives with the same identity key as an existing one, the
   class with stronger epistemic standing wins. Direct perception
   supersedes hearsay; hearsay never overwrites direct perception.
   Audit metadata is NOT preserved across upgrade — clean replace.
8. **Avoid coupling to fields the system does not actually use** (v2
   addition, Codex blocker-5). `Senses` in `TestimonySystem.reads`
   bought no hearing safety because `Senses.sight_radius` is the only
   field; it added a Gate-1-creep risk via future site-mutated sight.
   Reads sets should only declare components the system structurally
   needs; speculative inclusions create coupling without payoff.

---

## Appendix F: Implementation watchlist (Codex spec-pass v2 risks-still-active)

Codex GREEN-LIGHT v2 logged 5 risks that remain active during
implementation. These are NOT spec gaps — Codex confirmed v3 spec is
GREEN; these are watchpoints for the impl session.

1. **Class-blind `_drop_key` regression risk.** Implementation may
   accidentally use the original D082 `_drop_key` in one path
   instead of the shared `prune_belief_index(...)`. **Watchpoint**:
   AST grep test that verifies no production path computes a drop
   ordering without going through `source_class_rank`. Single-source
   pruning function discipline.

2. **Singleton-bypass via wrapper.** Registry guard may miss
   duplicate testimony-like systems if a future system wraps
   TestimonySystem in a non-isinstance shape (composition rather
   than inheritance). **Watchpoint**: contract test enumerates the
   production system list at startup and asserts isinstance
   uniqueness.

3. **Future BOOKKEEPING-after-testimony BeliefIndex writers.** Whole-
   component replacement remains fragile if later systems also
   write `BeliefIndex` in BOOKKEEPING after testimony.
   **Watchpoint**: contract test asserts `BeliefIndex` writers in
   the system list are exactly `{BeliefFormationSystem,
   TestimonySystem}` — adding any third writer requires a
   D-decision (because either the new writer needs to merge with
   testimony output or the architecture needs a per-record
   commutative merge primitive).

4. **AST-guard bypass via aliasing.** AST guards can create false
   confidence if future code aliases `world.ledger` or hides deref
   behind helper functions. **Watchpoint**: keep the allowlist
   strict; any new helper that touches the ledger gets explicitly
   added to the allowlist with a code comment naming the D-decision
   that approved it.

5. **D079 drift remains the real ship gate.** Unit tests are not
   enough; the slow-tier verdict text must stay verbatim post-D083.
   **Watchpoint**: harness re-run with TestimonySystem registered
   produces verbatim verdicts. Drift = halt + D079 re-open
   (Trigger D083-H).

---

## Appendix G: Post-ship closeout fixes

This appendix records narrow corrections applied AFTER the v3 spec was
GREEN-LIT and after the initial D083 ship commit. Each fix preserves the
locked v3 contracts; it does not constitute a new D-decision (per Codex
stress-test recorded in DECISIONS.md). Every entry lists: the bug, the
contract surface affected, and the fix predicate.

### closeout-fix-1 — singleton enforcement at TickScheduler.register()

Bug discovered post-ship-1: the `assert_singleton_testimony_system()`
helper was correct but never invoked at production registration. A
caller could `sched.register(TestimonySystem())` twice and the
scheduler would accept both, then the whole-component
`UpdateComponent(BeliefIndex)` writes from each instance would clobber.

Fix: generic `System.validate_registration(existing_systems)` hook
called from `TickScheduler.register` after `validate_contract`.
Default no-op for compatibility. `TestimonySystem.validate_registration`
overrides to call `assert_singleton_testimony_system([*existing, self])`,
catching same-class AND subclass duplicates via `isinstance()`.

Contract preserved: singleton-system invariant; whole-component
write-collision invariant (this surface only).

### closeout-fix-2 — listener-busy gate (cross-system clobber)

Bug discovered post-ship-2: same hazard as closeout-fix-1, different
surface. `BeliefFormationSystem` and `TestimonySystem` both run in
BOOKKEEPING and both emit whole-component `UpdateComponent(BeliefIndex)`
on the SAME listener when:
1. listener has a prior-tick-committed `WitnessLog` record that BFS
   will form into first-hand BeliefRecord this tick, AND
2. listener has an in-range speaker with a transmittable first-hand
   belief that TestimonySystem will turn into a second-hand record.

Both reads run against the phase-start snapshot (per the locked engine
phase-commit semantics in `tick.py::_run_phase`); the later commit
(TestimonySystem, registered after BFS) clobbers BFS's first-hand
write — or raises `ComponentAlreadyPresentError` on a fresh listener
where both systems return `AddComponent`.

Singleton guard does NOT catch this: it bounds duplicate
TestimonySystem instances, not cross-system collisions on the same
component.

Fix predicate (system-local listener-busy gate, per Codex GREEN-LIGHT
on thread `019e022f-b2b7-79b1-9628-39adf9997bfe`):

> A listener is "busy" this BOOKKEEPING phase if its `WitnessLog`
> contains at least one record whose first-hand BeliefKey
> `(observer, event_id, interpretation_version=0)` is NOT already
> present in the listener's first-hand `BeliefIndex` slice.
> `TestimonySystem` skips busy listeners. The listener resumes
> receiving testimony the next tick once BFS commits its first-hand
> record (key now present, predicate clears).

The predicate mirrors BFS's firing condition exactly without ledger
access:
- BFS skips `WitnessRecord r` if a first-hand record at `(observer,
  r.event_id, 0)` already exists. Otherwise BFS calls
  `read_belief_inputs(world, r)` — a ledger dereference — and forms
  first-hand if `inputs.kind in PHASE_4_D081_WITNESSED_KINDS`.
- TestimonySystem CANNOT call `read_belief_inputs` (its `consumes =
  frozenset()` is AST-guarded; ledger deref forbidden in this layer).
  The listener-busy gate is therefore the strictest non-ledger-
  dereferencing predicate that matches BFS firing.

**Locked over-skip risk** (Codex stress-test outcome): a `WitnessLog`
record whose ledger event kind falls outside
`PHASE_4_D081_WITNESSED_KINDS` would never become first-hand and
would block testimony for that listener until the record is pruned.
For v1 the risk is theoretical because `PerceptionSystem` writes
WitnessRecords ONLY for kinds in `PHASE_4_D081_WITNESSED_KINDS`. If
`PerceptionSystem` is ever extended to write a wider kind set, this
appendix entry is the documented re-open trigger (Trigger D083-M):
revisit the listener-busy predicate.

Contract surface affected:
1. `TestimonySystem.reads` extended by `WitnessLog` (was `{Position,
   Vitality, BeliefIndex}`). No new ledger dependency. No new
   causality reads. No INTENT participation. No D076/D078/D079/D080
   walk participation.
2. Trigger F/G permitted-list (D081 AST guard) extended to include
   `testimony.py`. Strictly narrower exemption than `belief.py`:
   testimony reads ONLY `WitnessLog.records` event-id keys for write-
   coordination, never `read_belief_inputs`, never any record content
   field.
3. Listener eligibility: a busy listener does NOT receive testimony
   THIS tick; testimony resumes naturally next tick. The locked
   "two-tick lag" remains the steady-state guarantee for non-busy
   listeners; busy listeners experience a one-tick delay beyond steady
   state. This is intentional, deterministic, and bounded.

Regression contract (added):
- `test_listener_clobber_first_hand_vs_second_hand_same_tick_d083_closeout`
  — listener with same-tick BFS first-hand formation + in-range
  speaker. Asserts: first-hand survives the tick, no
  `ComponentAlreadyPresentError`, second-hand suppressed by busy gate.
- `test_listener_receives_testimony_next_tick_after_bfs_completes_d083_closeout`
  — same setup over two ticks. Asserts: tick T first-hand only;
  tick T+1 first-hand AND second-hand.

Why NOT a new D-decision (per Codex):
- No new testimony mechanism.
- No new causal source.
- No new ledger dependency.
- No new phase boundary.
- Predicate exists solely to preserve the existing v3 contract under
  locked phase-commit semantics. Therefore: closeout fix, not D-bump.

Ship gate after closeout-fix-2:
- 79 D083 tests + 52 D082 tests pass.
- Default suite 653 passed, 23 deselected, ~51s wall.
- Phase-4 exit-criterion harness verbatim verdict: 2 of 3 EMERGENT.
- Slow-tier rerun-before-push (`pytest -m slow tests/`) STILL PENDING.

---

*End of D083 SPEC DRAFT v3 (with post-ship closeout fixes).*
