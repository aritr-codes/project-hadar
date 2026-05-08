# HANDOFF — 2026-05-08 (D086 Site-news v1 SHIPPED + CLOSED)

## Session Summary

D086 SHIPPED + CLOSED. First place-axis OBSERVER EXTENSION in phase 4.
Adds EXACTLY ONE D080 source kind (`faction_hostility_changed`) and ONE
new anchor (`ANCHOR_FACTION = "faction"`) to D085's SiteNewsSystem
allowlist. Discharges D085-E forward trigger. Strictly consumer-only:
zero new components, zero new system, zero new cursor, zero new
bootstrap helper, zero new ledger event kinds, zero `__init__.py`
re-export changes, zero phase placement changes. Resolver enforces host
invariant (`SettlementIdentity` AND `SettlementLifecycle`) per Codex
B1; literal source-kind string per HFM3; `SettlementFaction` NOT in
`SiteNewsSystem.reads` per HFM2.

All five verification gates green:
- D086 unit tests: 21/21 (~0.4s)
- Prior-D regression: 313/313 (D081 38 + D082 52 + D083 79 + D084 76 + D085 68)
- Default suite: 818/818 (797 prior + 21 D086)
- D079 harness: BYTE-IDENTICAL VERBATIM baseline (3 seeds, 3 verdicts,
  depths, settlement_ids exact match to pre-D086)
- Slow tier: 23/23 (zero D086 slow-tier additions)

Codex consult `019e05f9-ba41-78f3-911b-d95531da3aad` (gpt-5.5 high
reasoning) returned AMEND with 3 blockers + 4 forward triggers + 3
hidden failure modes. Spec-review pass added 5 more amendments
(B-R1 through B-R5). All 8 amendments folded into `D086_SPEC_DRAFT.md`
v1.2 before implementation.

## Current State

**Phase 1 (CLOSED)**: Untouched.
**Phase 2 (CLOSED)**: Untouched.
**Phase 3 (CLOSED 2026-05-03 → FORMAL SEAL 2026-05-04)**: Untouched.

**Phase 4 entry gates**:
- Gate 2 (engine causality): SHIPPED + GREEN. Unchanged.
- Gate 1 (`present_population` semantics): PARTIAL. Unchanged.
  D086 verified ZERO Gate-1 dependency — no `present_population`,
  no off-site movement, no INTENT cognition. AST guard
  `test_no_present_population_import` (D085 inheritance) enforces.

**Phase 4 EXIT criterion (D076, MET via D079)**: Unchanged. Verdicts
BYTE-IDENTICAL to locked baseline with PerceptionSystem +
BeliefFormationSystem + TestimonySystem + RepairSystem +
SiteNewsSystem (now with D086 faction-axis observer extension)
registered in D079 harness:
- SUPPLY_CHOKE          EMERGENT     depth=6  settlement_ids=[381, 389]
- STRUCTURAL_UNDERSUPPLY EMERGENT    depth=6  settlement_ids=[355, 363]
- DISTANT_HAMLET        ENGINEERED  depth=3  settlement_ids=[528]

**D086 Site-news v1 (SHIPPED + CLOSED 2026-05-08)**:

- Module: `hadar/sim/site_news.py` (MODIFIED, ~30 lines added)
  - `ANCHOR_FACTION: str = "faction"` constant (NEW).
  - `SITE_NEWS_ANCHORS` extended (cardinality 5 → 6).
  - `SITE_NEWS_SOURCE_KINDS` extended (cardinality 9 → 10) via
    LITERAL string `"faction_hostility_changed"` per HFM3 (do
    NOT `from .faction import`).
  - `_resolve_faction_hostility_changed(world, ev)` (NEW).
    - Routes `ev.actor` through `_coerce_handle` (D085-Z).
    - Validates host invariant: actor MUST carry BOTH
      `SettlementIdentity` AND `SettlementLifecycle` (Codex B1).
    - Failure path returns `[]` (skip), never raises.
    - Reads `ev.actor`, NOT `payload['site']` (canonical-handle
      discipline; defends against payload drift).
  - `SITE_RESOLVER` dispatch table extended.
  - `SiteNewsSystem.consumes` automatically extends via shared
    `SITE_NEWS_SOURCE_KINDS` frozenset (D085 rule 9).
  - `SiteNewsSystem.reads` UNCHANGED (HFM2).
  - `SiteNewsSystem.emits = frozenset()` UNCHANGED.
  - `SiteNewsSystem.writes` UNCHANGED.
  - `SiteNewsSystem.phase = Phase.BOOKKEEPING` UNCHANGED.

- Heterogeneous-lag classification (per D085 rule 2):
  - `faction_hostility_changed` emitted by `FactionMemorySystem`
    at `Phase.RESOLUTION`. Visible same-tick at BOOKKEEPING per
    `_run_phase` snapshots-then-commits semantics (RESOLUTION
    commits before BOOKKEEPING runs in the same `step()` call).
  - Same-tick lag class (NOT T+1 like `raid_concluded`).

- Permanent exclusions v1 (locked, per D080 honesty lock + D086-E):
  - `faction_grievance_added`, `faction_grievance_refreshed`,
    `faction_grievance_decayed`, `faction_grievance_resolved`.
  - Each grievance kind generates O(grievance_count × tick_window)
    events. `faction_hostility_changed` is the narrative
    compression point: one event per actual `SettlementFaction.
    hostility_set` mutation.

- Pruning policy: shared 64-cap UNCHANGED (Codex B3 ACCEPTED).
  D086-A trigger covers reopen if RAID_PRESSURE-style scenarios
  show eviction dominance.

- Future faction-event inclusion criterion (4-clause, locked in §9
  of D086 spec).

- D085-E discharge: "D080 inclusion: DEFERRED to D086" →
  **DISCHARGED v1**: only `faction_hostility_changed` admitted.

- D086 forward triggers (5 added, all green at ship):
  - **D086-A**: per-anchor quota / weighted pruning.
  - **D086-B**: faction-id-only event admission.
  - **D086-C**: `SettlementFaction` host invariant at writer.
  - **D086-D**: payload-summary on `SiteNewsRecord`.
  - **D086-E**: grievance-kind admission guard.

- `tests/test_d086_faction_observer.py` (NEW, 21 tests, ~0.4s):
  - 2 positive dispatch (§11.1)
  - 4 grievance permanent exclusion (§11.2)
  - 2 host invariant enforcement (§11.3 / B1)
  - 1 stale handle defense (§11.4)
  - 1 multi-anchor co-existence (§11.5)
  - 1 bilateral hostility (§11.6)
  - 1 no-op suppression contract (§11.7)
  - 1 same-tick RESOLUTION → BOOKKEEPING visibility (§11.8 — uses
    real `TickScheduler` with stub `_ResolutionFactionEmitter`)
  - 1 lifecycle persistence (§11.9)
  - 1 shared-cap competition (§11.10 / B3)
  - 1 resolver-key parity (§11.11)
  - 1 causal-walk string guard (§11.12 / B2)
  - 1 re-export audit (§11.13)
  - 1 HFM3 enforcement (§11.13a)
  - 1 HFM2 enforcement (§11.13b)
  - 1 D085-E discharge marker (§11.14)
  - Spec said 19 tests; impl landed at 21 (the 2 HFM-enforcement
    tests in §11.13a/b weren't summed into §11.16 originally).
    Drift documented in DECISIONS rule 7; spec is contract, not
    count.

- `tests/test_d085_site_news.py` (MODIFIED, HFM1):
  Existing `test_faction_events_never_record` SPLIT. Renamed to
  `test_faction_grievance_events_never_record`; the 4 grievance
  kinds remain in the never-record set; `faction_hostility_changed`
  removed from the loop and now covered by §11.1 in D086 file.
  D085 test count UNCHANGED at 68.

**Test suite (post-D086)**:

```
D086 unit tests:       21 passed (~0.4s focused run)
D081 unit tests:       38 passed (no regression)
D082 unit tests:       52 passed (no regression)
D083 unit tests:       79 passed (no regression)
D084 unit tests:       76 passed (no regression)
D085 unit tests:       68 passed (no regression after split rename)
default suite:         818 passed (797 prior + 21 D086)
slow tier:             23 passed (no D086 slow-tier additions)
D079 phase-4 harness:  BYTE-IDENTICAL VERBATIM baseline
                       SUPPLY_CHOKE          EMERGENT     depth=6  ids=[381, 389]
                       STRUCTURAL_UNDERSUPPLY EMERGENT    depth=6  ids=[355, 363]
                       DISTANT_HAMLET        ENGINEERED  depth=3  ids=[528]
                       SUITE VERDICT: 2 of 3 EMERGENT -> phase-4 exit criterion MET
```

D086 trigger watch (post-ship):
- D085-E (D080 inclusion deferral): DISCHARGED v1.
- D086-A through D086-E (5 forward triggers): ALL GREEN at ship.
- D085-G + AST guards + new B2 string guard: PASS.
- D079 verdict regression: NONE — byte-identical baseline.

## Open Problems

1. **Belief substrate STILL quiet** (severity: LOW, no change).
   D086 is place-axis; does NOT consume BeliefRecord. Belief
   substrate continues operating with two-tick lag from perception
   to second-hand without D086 interaction.

2. **D080 v2 not yet specced** (severity: LOW). Future D080
   events (e.g., faction_alliance_formed, faction_treaty_signed,
   faction_war_declared if invented) gate on the §9 4-clause
   inclusion criterion. Each future admission requires its own
   D-decision.

3. **`raid_concluded` and `absorbed` deferred from D081**
   (carryover, LOW). Unchanged. Place-axis records both via D085
   per the firewall rule.

4. **Gate 1 full D-decision still deferred** (severity: MEDIUM,
   scope: architectural). Unchanged. D086 verified Gate-1-clean.

5. **Multi-hop / Rumor v1 deferred** (D083 carryover, LOW).
   Unchanged. D086 is intra-site; no cross-site propagation.

6. **No fire-event / D072-burn trigger in D086 default-tier or
   harness fixtures** (severity: LOW, carryover from D085). D086
   inherits D085's fixture posture; no new burn coverage required.

7. **Phase 4 next-milestone candidates** (post-D086):
   - **Construction / repair v2** — walls / workshops as
     additional `Structure.kind` values; per-kind repair via the
     same RepairSystem branch-on-kind shape (Codex preference).
   - **Repair smoke under sustained burn pressure** — exercise
     RepairSystem + SiteNewsLog (now including faction-axis
     records around raids) end-to-end in a multi-tick simulation
     where RAID_PRESSURE seed burns the granary periodically.
   - **D086 follow-on: site-news v2 broader D080 admission** —
     ONLY if D080 v2 ships new event kinds satisfying the §9
     4-clause criterion. NOT relevant until D080 v2.
   - **Rumor v1 (D083-A trigger)** — multi-hop testimony with
     degraded confidence; needs lineage redesign D-decision first.
   - **Gate 1 full D-decision** — pure infra unblocking caravans /
     expeditions / scouting / multi-hop supply.
   - **Archive / scar system** — distinct from site-news; may
     emerge as derived view of SiteNewsLog (now faction-axis-
     aware) + ruined-Structure entities.

   Default to scope consult before commit.

## Next Session Should

1. **Phase 4 milestone scope consult, eighth pass**. With D086
   shipped (first place-axis OBSERVER EXTENSION), the team has
   both substrate-and-observer (D080 → D083 + D085 + D086) AND
   world-mutation (D084) primitives in phase 4. Codex consult on
   whether to:
   - Pivot to Construction / repair v2 (walls / workshops);
   - Pivot to Repair smoke under sustained burn pressure;
   - Resolve Gate 1 full D-decision before any off-site-activity
     milestone; or
   - Open D083-A lineage redesign for Rumor v1 substrate.

   Default to scope consult unless redirected.

2. **Push gate**: D086 commit(s) need to land on `origin/main`.
   No slow-tier rerun-before-push needed (slow tier verified at
   ship time, 23 passed; D086 added zero slow-tier tests).

## Decisions Made This Session

Logged to DECISIONS.md (2026-05-08 D086 entry):

- **D086 APPROVED + SHIPPED + CLOSED** — Site-news v1: faction-axis
  observer admitting `faction_hostility_changed` only; intra-site;
  consumer-only; no causal-walk inclusion.
- **Resolver enforces host invariant** (Codex B1) — actor must
  carry BOTH `SettlementIdentity` AND `SettlementLifecycle`;
  skip on failure (no raise).
- **Literal-string source-kind admission** (HFM3) — `site_news.py`
  uses `"faction_hostility_changed"` literally; AST guard
  enforces no `from .faction import …`.
- **HFM2 — `SettlementFaction` NOT in reads** — resolver only
  validates identity/lifecycle host components.
- **Shared-cap competition accepted v1** (Codex B3) — D086-A
  trigger covers reopen if eviction dominance observed.
- **D085-E discharged v1** — `faction_hostility_changed` admitted;
  4 grievance kinds permanently excluded under D086-E.
- **B2 string guard** — explicit 3-file forbidden list scanned
  for `"faction_hostility_changed"` literal in D076/D078/D079
  walkers.
- **Same-tick RESOLUTION→BOOKKEEPING visibility** — structural
  property of `_run_phase`; tested with stub
  `_ResolutionFactionEmitter` System + real `TickScheduler`.
- **Test name change for renamed coverage scope** (HFM1) —
  `test_faction_events_never_record` →
  `test_faction_grievance_events_never_record` in D085 file.

- **10 generalizable rules promoted under D086** (see DECISIONS.md
  D086 entry); notable additions: consumer-only milestones extend
  via allowlist+dispatch (rule 1); per-source-kind host invariants
  live in resolver (rule 2); inline literals beat cross-module
  imports for tiny coupling deltas (rule 3); forbidden-file lists
  stay explicit and concrete (rule 4); trigger labels mean what
  they say (rule 5); same-tick cross-phase visibility is structural
  (rule 6); test-count spec/impl drift is benign (rule 7);
  4-line production change deserves 21-test guard surface (rule 8);
  prior-D test naming follows axis not chronology (rule 9); stub
  Systems for cross-phase tests are first-class fixtures (rule 10).

## Context for Codex

D086 SHIPPED. Site-news v1 substrate operational:

- Per-settlement `SiteNewsLog` index NOW includes faction-axis
  records (anchor=`"faction"`) when `FactionMemorySystem`
  (RESOLUTION) emits `faction_hostility_changed` events.
- D086 resolver `_resolve_faction_hostility_changed` reads
  `ev.actor` (canonical handle), routes through `_coerce_handle`,
  and validates `SettlementIdentity` + `SettlementLifecycle` host
  invariant before recording. Skip on failure (no raise).
- Source-kind allowlist now 10 kinds; `SiteNewsSystem.consumes`
  auto-extends via shared frozenset.
- Heterogeneous lag UNCHANGED: 9 same-tick kinds (now including
  faction_hostility_changed at RESOLUTION) + 1 T+1 kind
  (raid_concluded at BOOKKEEPING).
- `emits = frozenset()` UNCHANGED. Producer events stay outside
  D076/D078/D079/D080 causal walks per spec §1; AST guards +
  new B2 string guard enforce.
- D085-Z (resolver bypass of `_coerce_handle`) and D086-A through
  D086-E are the load-bearing forward triggers — preserve them
  when consulting on D087 or future D080 v2 admissions.
- D079 verdicts BYTE-IDENTICAL to pre-D086 baseline including
  settlement_ids, walk metadata, and depth values. SiteNewsSystem
  registration order in harness UNCHANGED (after `TestimonySystem`
  in BOOKKEEPING).

The D086 generalizable rule 1 (consumer-only milestones extend
via allowlist+dispatch, NOT new types) is the most transferable
insight: the right pattern for ANY future `D08X` source-kind
admission is 4-line production delta + 15-25-test guard surface.
Reject scope creep — new components / new system / new cursor
for a single-kind admission is a smell.

## Test suite reference (post-D086)

```
D086 unit:    21 passed in ~0.4s
D085 unit:    68 passed (no regression after split rename)
D084 unit:    76 passed (no regression)
D083 unit:    79 passed (no regression)
D082 unit:    52 passed (no regression)
D081 unit:    38 passed (no regression)
default tier: 818 passed
              warm-cache local readings: ~70s (D086 +0.4s vs D085 baseline)
              hard ceiling: 8:00 (CLAUDE.md)
slow tier:    23 passed (no D086 additions)
              well under 8:00 hard ceiling
D079 harness: BYTE-IDENTICAL VERBATIM
              SUPPLY_CHOKE EMERGENT depth=6 ids=[381, 389]
              STRUCTURAL_UNDERSUPPLY EMERGENT depth=6 ids=[355, 363]
              DISTANT_HAMLET ENGINEERED depth=3 ids=[528]
              SUITE: 2/3 EMERGENT -> MET (verbatim baseline)
```

D086 added 21 unit tests + 0 slow-tier tests + ~30 lines of
production code. SiteNewsSystem registration in D079 harness
UNCHANGED. `D086_SPEC_DRAFT.md` v1.2 + DECISIONS.md D086 entry
are the authoritative contract.

## Files changed this session

- `hadar/sim/site_news.py` — MODIFIED
  (ANCHOR_FACTION constant; SITE_NEWS_ANCHORS extension;
   SITE_NEWS_SOURCE_KINDS extension with literal string;
   `_resolve_faction_hostility_changed` resolver; SITE_RESOLVER
   dispatch entry; module docstring updated)
- `tests/test_d086_faction_observer.py` — NEW (21 unit tests)
- `tests/test_d085_site_news.py` — MODIFIED
  (`test_faction_events_never_record` renamed to
   `test_faction_grievance_events_never_record`;
   `faction_hostility_changed` removed from loop per HFM1)
- `DECISIONS.md` — D086 entry appended (2026-05-08)
- `HANDOFF.md` — this rewrite
- `D086_SPEC_DRAFT.md` v1.2 — ship artifact (untracked active spec
  at session end per ops protocol; fold-in to repo on closeout)

## Phase 4 sequencing (locked, post-D086)

1. D080 (faction reputation v1) — SHIPPED 2026-05-05.
2. D081 (witness expansion v1) — SHIPPED + CLOSED 2026-05-05.
3. D082 (belief v1 / D036 v0) — SHIPPED + CLOSED 2026-05-05.
4. D083 (testimony v1 / D037 v1) — SHIPPED + CLOSED 2026-05-06.
5. D084 (construction / repair v1) — SHIPPED + CLOSED 2026-05-07.
6. D085 (site-news v0) — SHIPPED + CLOSED 2026-05-07.
7. D086 (site-news v1 faction observer) — SHIPPED + CLOSED 2026-05-08.
8. Next milestone TBD pending Codex scope consult (eighth pass).
