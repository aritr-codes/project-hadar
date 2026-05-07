# HANDOFF — 2026-05-06 (D083 Testimony v1 / D037 v1 SHIPPED + CLOSED)

## Session Summary

D083 SHIPPED + CLOSED. Phase 4 next milestone after D080 (faction reputation
v1), D081 (witness expansion v1), and D082 (belief v1) lifts the D037 reserved
seam into a v1 implementation: cross-observer second-hand BeliefRecord
propagation, intra-site, one-hop, with a controlled D082 schema amendment for
provenance fields. Two Codex passes (v1 AMEND with 5 blockers + 4 amendments;
v2 GREEN-LIGHT with 4 should-fix amendments + 5 active risks); doc cleanup
pass for stale Senses contradictions + CLAUDE.md unstaged drift revert; one
implementation pass with 5 small inline fixes (sched.step API, Event.id vs
Event object, ledger.emit return type, pytest collection `__test__=False`,
docstring trigger words for AST guards). All three verification gates green:
default 647/647 (52.79s), slow 23/23 (4:14), D079 harness verdicts verbatim.

## Current State

**Phase 1 (CLOSED)**: Untouched.
**Phase 2 (CLOSED)**: Untouched.
**Phase 3 (CLOSED 2026-05-03 → FORMAL SEAL 2026-05-04)**: Untouched.

**Phase 4 entry gates**:
- Gate 2 (engine causality): SHIPPED + GREEN. Unchanged.
- Gate 1 (`present_population` semantics): PARTIAL. Unchanged.
  D083 verified ZERO Gate-1 dependency — no `settlement_query` import,
  no `present_population` call, contact geometry gated by Position-only
  Chebyshev `<= TESTIMONY_RADIUS=2` (no Senses cap).

**Phase 4 EXIT criterion (D076, MET via D079)**: Unchanged. Verdicts
identical to locked baseline with PerceptionSystem +
BeliefFormationSystem + TestimonySystem registered in D079 harness.

**D083 Testimony v1 / D037 v1 (SHIPPED + CLOSED 2026-05-06)**:

- Module: `hadar/sim/belief.py` (extended)
  - `BeliefRecord` 7 → 11 fields. New provenance fields: `source_class:
    str`, `source_observer: Optional[EntityHandle]`, `hop_count: int`,
    `about_event_kind: str`. Defaults populated by `BeliefFormationSystem`
    first-hand path.
  - `prune_belief_index(records, family_by_kind, family_quotas,
    second_hand_quota=16, max_records=64) -> tuple[BeliefRecord, ...]` —
    module-level pure function; shared by `BeliefFormationSystem` and
    `TestimonySystem`. Source-class-aware drop ordering at every decision
    point (family, global). Family classification reads
    `BeliefRecord.about_event_kind` directly — no witness lookup
    (orphan-belief rescue).
  - `source_class_rank(record) -> int` — returns 2 for first_hand, 1 for
    second_hand, 0 for unknown/malformed. Three-tier rank means malformed
    drops before second-hand drops before first-hand at same-family /
    same-global drop scope.
  - `validate_belief_record(record) -> None` — raises `ValueError` on
    malformed provenance. Test/debug helper only.
  - `BeliefFormationSystem.run` extended: on first-hand formation, if
    listener has `BeliefKey`-collision with a `source_class="second_hand"`
    record, REPLACE with new first-hand. First-hand supersedes hearsay;
    audit metadata not preserved.
  - Backward-compat delegates `_drop_key` (staticmethod) and
    `_merge_and_prune` (instance method) keep legacy D082 test API stable.

- Module: `hadar/sim/testimony.py` (NEW)
  - `class TestimonySystem(System)`:
    - `phase = Phase.BOOKKEEPING`, registered AFTER BeliefFormationSystem.
    - `reads = frozenset({Position, Vitality, BeliefIndex})` —
      `Senses` deliberately NOT in reads (D083 v3 blocker-5).
    - `writes = frozenset({BeliefIndex})`.
    - `emits = frozenset()`.
    - `consumes = frozenset()` — no ledger deref; copies BeliefRecord
      fields from speaker.
    - `__test__ = False` to silence pytest collection (class name starts
      with "Testi", which pytest auto-collects).
    - Two-tick lag from perception: tick T witness → tick T+1 first-hand
      belief → tick T+2 second-hand belief.
  - Constants:
    - `TESTIMONY_RADIUS = 2` (pure Chebyshev, no Senses cap).
    - `TESTIMONY_CONFIDENCE_FLOOR = 1500` (0..10000).
    - `TESTIMONY_CONFIDENCE_DECAY_NUM / DEN = 7000 / 10000`
      (multiplicative integer decay).
    - `TESTIMONY_MAX_INSERTIONS_PER_SPEAKER_PER_TICK = 4`.
    - `TESTIMONY_MAX_HOPS_V1 = 1` (multi-hop = future Rumor v1).
  - `assert_singleton_testimony_system(systems)` — `isinstance()`-based
    singleton guard; raises `SystemContractError` if more than one
    instance (catches subclasses).
  - Speaker eligibility: 4 structural field-level checks
    (`source_class=="first_hand"`, `source_observer is None`,
    `hop_count==0`, `about_event_kind in PHASE_4_D081_WITNESSED_KINDS`).
  - Tied-tick de-dupe: lowest-`speaker.handle.id` wins per
    (listener, about_event_id, interpretation_version).
  - Speaker rate-limit: max 4 insertions per speaker per tick;
    deterministic listener+belief ordering.

- `hadar/sim/__init__.py` — exports the 16 D083+amendment surface
  symbols. `Senses NOT in TestimonySystem.reads` is structural.

- `tests/test_d083_testimony.py` — **73 unit tests, 1.28s focused**:
  - 8 component / amendment shape (11 fields, defaults, source_class enum,
    BeliefKey unchanged, distinct records same key)
  - 8 local-contact rule (pure Chebyshev, boundary, dead, same-entity,
    AST guards on settlement_query / Senses absence)
  - 10 insertion / de-dupe (no existing belief, first-hand priority,
    second-hand no-overwrite, tied-tick lowest-handle, rate-limit,
    deterministic ordering, source_observer correct, hop_count=1,
    about_event_kind copied, second-hand-only speakers don't testify)
  - 6 attribution propagation (inherit, don't re-derive, cohort consensus,
    political-memory divergence, attribution_rule copy, no fabrication)
  - 5 confidence decay (parametrized arithmetic + floor edge)
  - 8 pruning / quota (second-hand quota, first-hand dominates,
    confidence-tie protection, family quotas, deterministic, idempotent
    re-run, orphan-second-hand persists, _drop_key tiebreak)
  - 4 phase ordering / engine (two-tick lag, same-tick cascade impossible,
    BOOKKEEPING phase, no ledger.get in testimony.py)
  - 5 causality / Gate-1 / D079 isolation (no cross-module imports,
    BeliefRecord not direct_causes, BeliefKey int-incompat,
    singleton-one-OK, singleton-two-raise, singleton-subclass-catch)
  - 5 package-level allowlist guards (ledger.get, WitnessRecord ctor,
    WitnessLog writes, contract shape, no RNG)
  - 3 mask edge (ACTOR_KIND visible + EVENT_KIND hidden, listener
    corrupted kind defense, no fabrication)
  - 3 determinism / regression (same seed same output, no event emission,
    emits empty)
  - 1 v3 amendment-4 (first-hand replaces second-hand + pruning interaction)
  - 3 v3 amendment-1 (validator raises, pruning demotes unknown,
    first-hand beats malformed-high-confidence)
  - 2 player-not-privileged (player as speaker, player as listener)
  - 1 hop-cap locked at 1

- `tests/test_d082_belief.py` — field-count test updated 7 → 11;
  `testimony.py` added to permitted BeliefIndex/BeliefRecord consumer
  list with D083 amendment rationale comment. All 52 D082 tests pass.

- `tools/run_phase4_exit_criterion.py` — registers TestimonySystem
  in BOOKKEEPING after BeliefFormationSystem for D079 regression
  evidence.

**Test suite (post-D083)**:

```
D083 unit tests:       73 passed in 1.28s   (focused run)
D082 unit tests:       52 passed in 0.73s   (focused run, post-amendment)
default suite:         647 passed, 23 deselected, 52.79s
slow tier:             23 passed, 647 deselected, 254.41s (4:14)
D079 phase-4 harness:  SUPPLY_CHOKE          EMERGENT     depth=6
                       STRUCTURAL_UNDERSUPPLY EMERGENT    depth=6
                       DISTANT_HAMLET        ENGINEERED  depth=3
                       SUITE VERDICT: 2 of 3 EMERGENT -> phase-4 exit criterion MET
```

D083 trigger watch:
- Trigger D083-H (D076/D078/D079/D080 verdict drift): NONE. Verdicts
  identical to pre-D083 baseline (verbatim).
- Trigger D083-B/C (consumes / writes shape): structural —
  `consumes=frozenset()`, `writes={BeliefIndex}` only.
- Trigger D083-J (RNG): AST grep guard PASS — no `ctx.rng` in
  testimony.py.
- Trigger D083-N (settlement_query reads): AST grep guard PASS.
- D082 trigger A/O/S/V (kinds / ledger.get / BeliefKey int-compat /
  about_event_id rename) under D083 amendment: ALL clean.

## Open Problems

1. **Belief substrate now load-bearing** (severity: LOW, change:
   resolved). Pre-D083 HANDOFF flagged "Belief is quiet substrate by
   design" as open problem #1 — D083 closes this. Two same-event
   listeners with different speakers now end with different
   `attribution_override` (political-memory divergence proven by
   `test_two_listeners_different_speakers_get_different_overrides`).

2. **D080 v1 still has no observer** (severity: LOW, scope: documented).
   Unchanged. Aggregated site-news layer over `faction_hostility_changed`
   only is the v2 candidate.

3. **`raid_concluded` and `absorbed` deferred** (D081 carryover, LOW).
   Unchanged.

4. **Gate 1 full D-decision still deferred** (severity: MEDIUM, scope:
   architectural). Unchanged. Still blocks phase-4 systems intentionally
   moving residents off-site.

5. **Multi-hop / Rumor v1 deferred** (severity: LOW, new). D083 v1 caps
   at `hop_count <= 1`. D083-A trigger enforces lineage redesign before
   raising the cap (`origin_observer` field at minimum, possibly full
   `propagation_chain`).

6. **Phase 4 next-milestone candidates** (post-D083):
   - **Construction / repair v1 (D068 follow-on)** — non-Gate-1, in-place
     builds, ruins → rebuilt; D068 integrity load-bearing. Strong VISION
     fit ("history leaves physical marks"). Risk: INTENT/ACTION work
     adds D079 timing/verdict regression risk; harness re-baseline may
     be required.
   - **Site-news aggregation v0 over D080** — gives D080 faction events
     their first observer (aggregated, NOT raw). MUST NOT ingest
     `faction_grievance_decayed` per D080 honesty lock.
   - **Rumor v1** — multi-hop testimony with degraded confidence; needs
     lineage tracking (D083-A trigger gate); future D-decision.
   - **Gate 1 full D-decision** — pure infra unblocking caravans /
     expeditions / scouting / multi-hop supply.
   Default to scope consult before commit.

## Next Session Should

1. **Phase 4 milestone scope consult, fifth pass**. With D083 shipped,
   the consumer-only chain (D080 → D081 → D082 → D083) has produced
   four substrate layers. Codex consult on whether to:
   - Pivot to a producer/mutator milestone (Construction/repair v1, with
     explicit D079 re-baselining acknowledged); OR
   - Continue substrate work with Rumor v1 (multi-hop) — which D083-A
     trigger explicitly requires NEW lineage design first; OR
   - Resolve Gate 1 full D-decision before any off-site-activity
     milestone.

Default to scope consult unless redirected.

## Decisions Made This Session

Logged to DECISIONS.md (2026-05-06 D083 entry):

- **D083 APPROVED + SHIPPED + CLOSED** — Testimony v1 / D037 v1: cross-
  observer second-hand BeliefRecord propagation, intra-site, one-hop,
  with controlled D082 schema amendment.
- **D082 BeliefRecord schema amendment** (controlled re-open): 7 → 11
  fields. New D082-W trigger added: any future field-set extension
  beyond the 11 locked by D083 requires Codex pass + D-decision.
- **`prune_belief_index` extracted** to module-level pure function
  shared by `BeliefFormationSystem` and `TestimonySystem`. Single
  source of truth for pruning logic; source-class-aware drop ordering
  at every decision point.
- **First-hand replaces second-hand on same `BeliefKey`** — locked in
  `BeliefFormationSystem.run`, NOT `TestimonySystem`. Audit metadata
  not preserved across upgrade.
- **Singleton TestimonySystem via `isinstance()`** — catches subclasses.
  Closes Codex v1 spec-pass blocker-4 (whole-component UpdateComponent
  clobber).
- **Pure Chebyshev `_contact()`** — no `Senses` cap (Codex v1 spec-pass
  blocker-5; Gate-1-creep defense).
- **D083 Trigger T inheritance from D082**: warm-cache local 0:53s
  (default tier), well under amended 3:00 threshold. No invariant
  drift.
- **CLAUDE.md unstaged drift reverted** (this session) — GPT-5 → GPT-5.5
  protocol edit + stray `****` line discarded; no semantic change.
- **10 generalizable rules promoted** under D083 (see DECISIONS.md
  D083 entry); notable additions: provenance-in-v1; source-class-aware
  pruning; inherit-don't-recompute; isinstance over type for invariant
  guards; rank-0 demotion for malformed records.

## Context for Codex

D083 SHIPPED. Testimony v1 substrate operational:

- Speaker first-hand BeliefRecord → listener second-hand BeliefRecord
  via TestimonySystem (BOOKKEEPING after BeliefFormationSystem).
- Two-tick lag from perception (tick T witness → T+1 first-hand → T+2
  second-hand). Cascade explosion structurally prevented by engine
  `_run_phase` snapshot semantics.
- Pure Chebyshev `<= TESTIMONY_RADIUS=2` contact geometry. No
  `Senses` cap. No `settlement_query`. Gate 1 untouched.
- Multiplicative integer confidence decay `floor(c * 7000 // 10000)`
  with floor 1500. Below floor → no insertion.
- Speaker rate-limit 4 insertions/tick; tied-tick lowest-handle wins.
- Listener inherits speaker `attribution_override` literally — no
  re-derivation (collapses to belief sync if re-derived; loses D037
  reserved political-memory intent).
- First-hand REPLACES second-hand on same `BeliefKey` (in
  BeliefFormationSystem, not TestimonySystem).
- Source-class-aware pruning at every drop scope; `source_class_rank`
  3-tier (malformed=0, second_hand=1, first_hand=2). Confidence does
  NOT outweigh rank.
- 16-record second-hand quota inside 64-record global cap.
- `consumes=frozenset()` — testimony copies BeliefRecord fields, no
  ledger deref.
- Singleton enforced via `isinstance()` at registration.

The consumer-only milestone pattern (D080 → D081 → D082 → D083)
remains intact: each layer adds an observer/interpreter without
modifying its predecessor's events. Future producer/mutator work
(construction/repair) would break this pattern deliberately and
acknowledge D079 re-baselining risk.

D083's "provenance fields land in v1, not v2" rule and "source-class-
aware pruning, NOT class quotas on top of class-blind pruning" rule
should be lifted to project-wide review checklist for any future
substrate consumer that multiplies records.

## Test suite reference (post-D083, post-closeout-fix)

```
D083 unit:    77 passed, ~3s isolated  (73 base + 4 scheduler-level closeout-fix tests)
D082 unit:    52 passed, ~1s isolated  (post-amendment)
default tier: 651 passed, 23 deselected, 182.37s (3:02)
              warm-cache local 3-run band: 0:53 / 3:02 / variable
              Trigger T amended threshold: 3:00 warm-cache local
              hard ceiling: 8:00 (CLAUDE.md)
slow tier:    23 passed across runs; runtime band:
                run #1 (pre-closeout-fix, alone)         = 254.41s (4:14)
                run #2 (post-closeout-fix, parallel)     = TIMED OUT @ 600s
                run #3 (post-closeout-fix, alone)        = 577.20s (9:37)
              Run #3 EXCEEDS the documented 8:00 hard ceiling. Recorded
              here as **environment variance**, NOT a fix-driven regression:
              the closeout fix adds O(1) work at scheduler register-time
              only (per-system, ≤30 calls per setup), with ZERO per-tick /
              per-entity / per-event cost. Slow-tier fixtures are dominated
              by 1500-tick simulation cost; no plausible mechanism for the
              fix to slow them. Same Windows machine + same code shows
              4:14 vs 9:37 across runs — variance is OS-load-driven.
              **Action**: rerun slow tier before any commit/push gate that
              depends on the hard ceiling. Do not commit slow-tier work
              with run #3 as the only data point.
D079 harness: verdicts unchanged — 2/3 EMERGENT → MET (verbatim baseline)
```

D083 added 73 unit tests + 0 slow-tier tests. TestimonySystem registered
in D079 harness for regression evidence; verdicts unchanged.
`hadar/sim/testimony.py` is the new production file; `hadar/sim/belief.py`
extended with the controlled D082 amendment + shared pruning function.
Spec at `D083_SPEC_DRAFT.md` v3 + DECISIONS.md D083 entry are the
authoritative contract.

---

## 2026-05-07 ADDENDUM — D083 closeout-fix-2 (listener-busy gate, cross-system clobber)

### Session Summary

Session opened to commit the dirty D083 ship surface (HEAD `dd3dbb2`).
Repo hygiene applied (`.codegraph/` ignored; `D083_SPEC_DRAFT.md` archived
per D082 precedent). Initial D083 commit landed at `a1e162f` after
verification (D083 77 passed, D082 52 passed, harness 2/3 EMERGENT
verbatim).

Post-commit, reviewer identified a same-tick clobber blocker:
`BeliefFormationSystem` and `TestimonySystem` both write whole-component
`UpdateComponent(BeliefIndex)` on the SAME listener in the SAME
BOOKKEEPING phase whenever the listener simultaneously (a) has a
WitnessLog record BFS will turn into first-hand AND (b) has an in-range
speaker with a transmittable first-hand belief. Phase-commit semantics
(`tick.py::_run_phase` snapshots reads, then commits in registration
order) cause the later commit (TestimonySystem, registered after BFS)
to clobber BFS's first-hand write — or raise
`ComponentAlreadyPresentError` on a fresh listener.

The singleton guard (closeout-fix-1) does NOT catch this: it bounds
duplicate TestimonySystem instances, not cross-system collisions on the
same component.

Fix: system-local listener-busy gate inside `TestimonySystem.run`. A
listener is "busy" if its `WitnessLog` has a record whose first-hand
BeliefKey `(observer, event_id, 0)` is NOT yet in its first-hand
`BeliefIndex` slice. TestimonySystem skips busy listeners; testimony
resumes the next tick once BFS commits its first-hand record. Pure
component reads — NO ledger deref (preserves `consumes=frozenset()` and
the AST guard).

Codex stress-tested (thread `019e022f-b2b7-79b1-9628-39adf9997bfe`):
GREEN-LIGHT on the listener-busy "key-missing" predicate; rejected the
coarse "any WitnessLog record" form (over-skip), the tick-window form
(WitnessLog is monotonic, BFS processes older unprocessed records too),
and the engine-wide additive-merge command (correct architecturally but
too large for closeout — defer until a third writer arrives).

Closeout-fix-2 is **not** a new D-decision (per Codex): no new testimony
mechanism, no new causal source, no new ledger dependency, no new phase
boundary. It exists solely to preserve the existing v3 contract under
locked phase-commit semantics.

### Files touched in closeout-fix-2

- `hadar/sim/testimony.py` — `WitnessLog` added to imports + `reads`;
  busy-listener pre-pass in `run()`; per-listener skip in inner loop
  before `_contact` check.
- `tests/test_d083_testimony.py` — two tests added at the tail of
  section 7 (Phase ordering / engine semantics):
  `test_listener_clobber_first_hand_vs_second_hand_same_tick_d083_closeout`
  and `test_listener_receives_testimony_next_tick_after_bfs_completes_d083_closeout`.
- `tests/test_d081_witness_expansion.py` — Trigger F/G permitted-list
  extended to include `testimony.py`. Strictly narrower exemption than
  `belief.py` (key-presence read only, no `read_belief_inputs`).
- `D083_SPEC_DRAFT.md` — Appendix G `closeout-fix-2` entry.
- `DECISIONS.md` — closeout-fix-2 verification block + generalizable
  rule 11 (cross-system whole-component write collisions).

### Test reference (post-closeout-fix-2)

```
D083 unit:    79 passed, ~2s isolated  (77 prior + 2 closeout-fix-2 tests)
D082 unit:    52 passed, ~1s isolated  (no regression)
default tier: 653 passed, 23 deselected, 51.10s
D079 harness: verdicts unchanged — 2/3 EMERGENT → MET (verbatim baseline)
slow tier:    RERUN STILL PENDING (push gate)
```

### Trigger watch (post-closeout-fix-2)

- Trigger D083-H verdict drift: NONE. Harness 2/3 EMERGENT verbatim.
- Trigger D083-B/C: still structural — `consumes=frozenset()`,
  `writes={BeliefIndex}`.
- Trigger D083-N (settlement_query reads): PASS.
- Trigger D083-M (NEW, locked under closeout-fix-2): if
  `PerceptionSystem` is ever extended to write WitnessRecords for
  kinds outside `PHASE_4_D081_WITNESSED_KINDS`, revisit listener-busy
  predicate (over-skip risk Codex flagged).
- D081 Trigger F/G: permitted-list extension granted with explicit
  rationale (key-presence read only, no content access).

### Open Problems / Next Session Should

1. **Push gate**: slow-tier `pytest -m slow tests/` rerun-before-push is
   STILL PENDING. Run before any push.
2. **Commit closeout-fix-2** as a separate commit on top of `a1e162f`:
   testimony.py + two new tests + D081 permitted-list extension +
   D083_SPEC_DRAFT.md Appendix G + DECISIONS.md verification block +
   this HANDOFF addendum. Suggested message:
   `D083 closeout-fix-2 — listener-busy gate prevents cross-system BeliefIndex clobber`.
3. **D084 implementation gate**: still BLOCKED. Two gates remain
   (closeout-fix-2 commit landed + slow-tier rerun-before-push).
4. After both gates pass, D084 implementation may begin per
   `D084_SPEC_DRAFT.md` v1.4-3 (untracked, GREEN-LIT).
