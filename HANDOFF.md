# HANDOFF — 2026-05-07 (D084 Construction / Repair v1 SHIPPED + CLOSED)

## Session Summary

D084 SHIPPED + CLOSED. First producer/mutator milestone after the four-layer
consumer-only chain (D080 -> D081 -> D082 -> D083). In-place granary repair
via a per-structure `RepairProgress` accumulator, single-system,
`Phase.REACTION` subpass-1 self-gated, Shape S1 drain-on-start, Policy A
same-tick burn -> repair-start, completion requires PRE-EXISTING progress
(earliest T+1). D068 storage contract preserved verbatim — Option A is
automatic via existing `status != "ruined"` filter, zero helper changes.
All five verification gates green: D084 76/76 (1.69s), D081/D082/D083
169/169 (4.87s), default 729/729 (63.24s), D079 harness 2/3 EMERGENT
verbatim, slow-tier 23/23 (3:07 — well under 8:00 hard ceiling).

## Current State

**Phase 1 (CLOSED)**: Untouched.
**Phase 2 (CLOSED)**: Untouched.
**Phase 3 (CLOSED 2026-05-03 -> FORMAL SEAL 2026-05-04)**: Untouched.

**Phase 4 entry gates**:
- Gate 2 (engine causality): SHIPPED + GREEN. Unchanged.
- Gate 1 (`present_population` semantics): PARTIAL. Unchanged.
  D084 verified ZERO Gate-1 dependency — only `labor_force` from
  `settlement_query` is imported; no `present_population`, no off-site
  builders, no INTENT cognition. AST import inspection enforced by
  §10.8 (eight tests).

**Phase 4 EXIT criterion (D076, MET via D079)**: Unchanged. Verdicts
identical to locked baseline with PerceptionSystem +
BeliefFormationSystem + TestimonySystem + RepairSystem registered in
D079 harness.

**D084 Construction / Repair v1 (SHIPPED + CLOSED 2026-05-07)**:

- Module: `hadar/sim/repair.py` (NEW)
  - `RepairProgress` (frozen dataclass, 4 fields locked v1):
    `accumulated_labor`, `materials_invested`, `started_tick`,
    `last_accrual_tick`. D084-O trigger fires on extension.
  - `RepairSystem(System)`:
    - `phase = Phase.REACTION`, self-gated to `ctx.subpass == 1`
      (CombatSystem already self-gates `subpass == 0`).
    - `reads`: 10-type set per v1.4 amendment v1.4-1 (5 helper-
      transitive types declared honestly: `ResidentOf`, `Vitality`,
      `Hunger`, `SpeciesTraits`, `Age`).
    - `writes`: `{Stockpile, Structure, RepairProgress}`.
    - `emits`: `{"structure_repair_started", "structure_repaired"}`.
    - `consumes = frozenset()` (no ledger deref; D084-B guard).
    - `validate_registration` enforces singleton via `isinstance()`
      (catches subclasses; D083 v3-3 inheritance).
  - Constants: `LABOR_PER_WORKER_PER_TICK=10`,
    `MATERIAL_COST_PER_INTEGRITY_TICK=5`, `MIN_LABOR_FOR_REPAIR=1`,
    `REPAIR_LAPSE_TICKS=5`, `REPAIR_COMPLETION_THRESHOLD=1000`,
    `GRANARY_RESTORED_INTEGRITY=10000`.
  - `assert_singleton_repair_system(systems)` — `isinstance()`-based
    helper, mirrors `assert_singleton_testimony_system`.

- Branch logic:
  - Start branch (no pre-existing progress): preconditions
    `stockpile.quantity >= MATERIAL_COST` AND `len(labor_force) >=
    MIN_LABOR_FOR_REPAIR` -> atomic LinkedAction (AddComponent
    RepairProgress + drain + emit `structure_repair_started`).
    Shape S1: `accumulated_labor=0`, `materials_invested=
    MATERIAL_COST` at start.
  - Accrue branch (pre-existing progress): has-labor + has-material
    -> accrue + drain. Complete (atomic UpdateComponent Structure
    intact + RemoveComponent RepairProgress + emit
    `structure_repaired`) iff `accumulated_labor >=
    REPAIR_COMPLETION_THRESHOLD`. No-labor or no-material -> lapse
    check `(ctx.tick - last_accrual_tick) >= REPAIR_LAPSE_TICKS`
    -> RemoveComponent (status stays ruined).

- D068 storage contract preserved (Option A invariant): no helper
  changes. `granaries_for_settlement` already filters
  `status != "ruined"`. Mid-repair stockpile is fully exposed
  (capacity = 0); intact-after-completion granary contributes full
  `GranaryStorage.capacity`.

- `tools/run_phase4_exit_criterion.py` — RepairSystem registered at
  REACTION between AbsorptionSystem/FoundingSystem and the rest of
  the harness pipeline.

- `tests/test_d084_repair.py` — 76 unit tests in 1.69s, organized
  by spec §10:
  - 8 status / capacity hazard (Option A)
  - 8 RepairProgress lifecycle (start, accrue, lapse, atomic completion)
  - 6 subpass disjointness with CombatSystem (Policy A)
  - 10 Stockpile drain (incl. fire-loss + repair-drain ordering)
  - 5 event emission (incl. empty `direct_causes`, no
    `structure_repair_lapsed` in v1)
  - 3 singleton (same-class, subclass-via-isinstance, single-OK)
  - 2 player-not-privileged
  - 11 no-Gate-1 / no-belief-coupling guards + honest reads (AST
    import inspection, contract tests)
  - 4 D068/D072 helper regression
  - 4 determinism / regression (incl. AST guard for `ctx.rng`)
  - 2 no-walk inclusion (harness AST scan)
  - 6 subpass discipline (empty/active/empty per subpass, no
    `reaction_cap_hit`, no duplicate emit/drain across subpasses)
  - 3 same-tick Policy A explicit
  - 5 completion-timing rule (incl. huge-labor cohort cannot
    complete on burn tick, earliest-completion = T+1)

**Test suite (post-D084)**:

```
D084 unit tests:       76 passed in 1.69s   (focused run)
D083 unit tests:       79 passed in ~2s     (no regression)
D082 unit tests:       52 passed in ~1s     (no regression, D082+D083 amendments held)
D081 unit tests:       38 passed in ~2s     (no regression)
default suite:         729 passed, 23 deselected, 63.24s
slow tier:             23 passed, 729 deselected, 187.35s (3:07)
D079 phase-4 harness:  SUPPLY_CHOKE          EMERGENT     depth=6
                       STRUCTURAL_UNDERSUPPLY EMERGENT    depth=6
                       DISTANT_HAMLET        ENGINEERED  depth=3
                       SUITE VERDICT: 2 of 3 EMERGENT -> phase-4 exit criterion MET
```

D084 added 76 unit tests + 0 slow-tier tests (D079 harness regression
only). RepairSystem registered in harness for regression evidence;
verdicts unchanged. `hadar/sim/repair.py` is the new production
module; no other production file modified except `hadar/sim/__init__.py`
exports + `tools/run_phase4_exit_criterion.py` registration. Spec at
`D084_SPEC_DRAFT.md` v1.4-3 + DECISIONS.md D084 entry are the
authoritative contract.

D084 trigger watch:
- Trigger D084-A (new Structure.status value): NONE.
- Trigger D084-B/C (consumes / writes shape): structural —
  `consumes=frozenset()`, `writes={Stockpile, Structure,
  RepairProgress}`.
- Trigger D084-D (emits shape): structural — `emits={
  "structure_repair_started", "structure_repaired"}`.
- Trigger D084-G (Gate-1 violation): PASS — AST imports clean.
- Trigger D084-H (D076/D078/D079/D080 verdict drift): NONE.
- Trigger D084-I (Belief / Witness coupling): PASS.
- Trigger D084-J (RNG): PASS — AST `ctx.rng` grep clean.
- Trigger D084-K (causal-walk inclusion): PASS — harness AST scan
  clean.
- Trigger D084-L (phase placement drift): NONE — Phase.REACTION
  locked.
- Trigger D084-O (RepairProgress field-set extension): NONE.

## Open Problems

1. **Belief substrate quiet under D084** (severity: LOW, no change).
   D084 is a producer/mutator milestone. It does NOT consume
   BeliefRecord, does NOT produce events that BeliefFormationSystem
   ingests (D081 witnessed kinds remain a fixed set). Belief
   substrate continues operating with two-tick lag from perception
   to second-hand without D084 interaction.

2. **D080 v1 still has no observer** (severity: LOW, scope:
   documented). Unchanged. Aggregated site-news layer over
   `faction_hostility_changed` only is the v2 candidate.

3. **`raid_concluded` and `absorbed` deferred** (D081 carryover, LOW).
   Unchanged.

4. **Gate 1 full D-decision still deferred** (severity: MEDIUM,
   scope: architectural). Unchanged. Still blocks phase-4 systems
   intentionally moving residents off-site.

5. **Multi-hop / Rumor v1 deferred** (D083 carryover, LOW).
   Unchanged.

6. **No fire-event trigger in default-tier or harness fixtures**
   (severity: LOW, new). RepairSystem fires only on ruined
   granaries. D079 seeds carry no settlement burns through the
   pipeline. Repair behavior under sustained burn pressure is
   covered by 76 unit tests but is NOT exercised in slow-tier
   simulation. Future raid-pressure smoke (next milestone or
   phase-4 follow-on) would naturally exercise repair-end-to-end
   under engine flow.

7. **Phase 4 next-milestone candidates** (post-D084):
   - **Repair smoke under sustained burn pressure** — exercise
     RepairSystem end-to-end in a multi-tick simulation where
     RAID_PRESSURE seed burns the granary periodically. Validates
     accrual / lapse / completion under engine flow rather than
     unit-test fixtures only. Light scope.
   - **Site-news aggregation v0 over D080** — gives D080 faction
     events their first observer (aggregated, NOT raw). MUST NOT
     ingest `faction_grievance_decayed` per D080 honesty lock.
   - **Rumor v1** — multi-hop testimony with degraded confidence;
     needs lineage tracking (D083-A trigger gate); future
     D-decision.
   - **Gate 1 full D-decision** — pure infra unblocking caravans /
     expeditions / scouting / multi-hop supply.
   - **Construction / repair v2** — walls / workshops as
     additional `Structure.kind` values; per-kind repair via the
     same RepairSystem branch-on-kind shape (Codex preference,
     §12 Q6 on D084 v1).
   Default to scope consult before commit.

## Next Session Should

1. **Phase 4 milestone scope consult, sixth pass**. With D084
   shipped (first producer/mutator), the team has both
   substrate-and-observer (D080 -> D083) AND world-mutation
   (D084) primitives in phase 4. Codex consult on whether to:
   - Pivot to a repair-smoke under sustained burn pressure
     (light scope, validates D084 in engine flow); OR
   - Continue producer/mutator work with construction v2
     (walls / workshops); OR
   - Resolve Gate 1 full D-decision before any off-site-activity
     milestone; OR
   - Ship Site-news aggregation v0 (consumer of D080 events).

   Default to scope consult unless redirected.

2. **Push gate**: D084 commit(s) need to land on `origin/main`
   after slow-tier rerun-before-push confirmation. Same protocol
   as D083 (Trigger T amended threshold for default tier; slow-
   tier hard ceiling 8:00).

## Decisions Made This Session

Logged to DECISIONS.md (2026-05-07 D084 entry):

- **D084 APPROVED + SHIPPED + CLOSED** — Construction / repair v1:
  in-place granary repair via per-structure `RepairProgress`
  accumulator, `Phase.REACTION` subpass-1 self-gated, no Belief /
  Witness coupling, no causal-walk inclusion.
- **Shape S1 drain-on-start locked** — `materials_invested =
  MATERIAL_COST` at start tick; `accumulated_labor=0` at start IS
  the structural completion-timing guard. Same-tick burn + start
  cannot complete regardless of any labor or threshold tune.
- **Policy A same-tick burn -> repair-start locked** — subpass-
  disjointness is the runtime discharge for shared
  Structure / Stockpile write surfaces. Policy B (provenance
  guard) and Policy C (move repair to BOOKKEEPING) rejected by
  Codex as more expensive.
- **Pre-existing-RepairProgress completion eligibility** —
  completion branch reads `world.get_component(...)` and gates on
  `is None`, NOT on the in-flight accumulator value. Earliest
  completion = T+1.
- **Option A capacity-by-status invariant** — D068 helpers
  unchanged. `granaries_for_settlement` already filters
  `status != "ruined"`; in-progress repair leaves status at
  `"ruined"`, capacity flips back to full only on the completion
  atomic LinkedAction.
- **Singleton RepairSystem via `isinstance()`** — catches
  subclasses (D083 v3-3 inheritance). `validate_registration`
  hook enforces at `TickScheduler.register`.
- **Five helper-transitive reads declared honestly** —
  `ResidentOf`, `Vitality`, `Hunger`, `SpeciesTraits`, `Age`
  declared in `RepairSystem.reads` per v1.4 amendment v1.4-1
  (D082 closeout reads-honesty discipline lifted to general rule).
- **Producer events stay outside D076/D078/D079/D080 causal walks**
  — analog of D080 honesty lock + D083-Q exclusion.
  `structure_repair_started` / `structure_repaired` are
  observers' narrative evidence, not collapse-cause inputs.
  Future inclusion is a NEW D-decision.
- **8 generalizable rules promoted under D084** (see DECISIONS.md
  D084 entry); notable additions: drain-on-start over no-drain-on-
  start; zero-labor-at-start as completion-timing structural
  guard; pre-existing-progress-only completion check; subpass-
  disjointness as runtime discharge; helper-transitive read
  declarations as contract; capacity-as-binary-of-status preserves
  D068; producer events stay outside causal walks unless
  explicitly wired; AST-grep guards inspect imports, not raw
  substrings.

## Context for Codex

D084 SHIPPED. Construction / repair v1 substrate operational:

- Ruined granary -> intact granary via per-structure
  `RepairProgress` accumulator. One-granary-per-settlement
  first-lock invariant from D068 holds; multi-granary support
  is forward-compatible (running stockpile remainder tracked
  per site).
- `Phase.REACTION` subpass-1 self-gated. CombatSystem owns
  subpass 0 (burn); RepairSystem owns subpass 1 (repair).
  Subpass-disjointness IS the runtime discharge for shared
  Structure / Stockpile write surfaces.
- Shape S1 drain-on-start: MATERIAL_COST drained on start tick;
  `accumulated_labor=0` at start IS the structural completion-
  timing guard. Same-tick burn + start cannot complete regardless
  of labor cohort size.
- Pre-existing-progress completion eligibility: completion
  branches on `world.get_component(...) is None`, NOT in-flight
  accumulator. Earliest completion = T+1.
- D068 storage contract preserved verbatim — Option A invariant
  is automatic via existing `status != "ruined"` filter. NO
  helper changes.
- Producer events `structure_repair_started` /
  `structure_repaired` carry `direct_causes=()` empty in v1.
  Explicitly excluded from D076/D078/D079/D080 causal walks.
- `consumes = frozenset()` — no ledger deref. Repair never reads
  Belief / Witness state. AST import inspection enforces.
- Singleton enforced via `isinstance()` at registration.

The producer/mutator milestone pattern (D084 first user) breaks
cleanly from the consumer-only chain (D080 -> D083): instead of
adding an observer/interpreter layer over existing events, D084
adds a NEW state-change pathway with NEW events. D079 verdicts
remain verbatim because the new events are NOT in any walk and
the seeds carry no burns through the pipeline.

D084's "drain-on-start over no-drain-on-start" rule and "pre-
existing-progress-only completion check" rule should be lifted
to project-wide review checklist for any future per-tick
accumulator system that has both same-tick start and same-tick
completion paths.

## Test suite reference (post-D084)

```
D084 unit:    76 passed in 1.69s   (focused run)
D083 unit:    79 passed in ~2s     (no regression)
D082 unit:    52 passed in ~1s     (no regression)
D081 unit:    38 passed in ~2s     (no regression)
default tier: 729 passed, 23 deselected, 63.24s
              warm-cache local readings: 63s
              Trigger T amended threshold: 3:00 warm-cache local
              hard ceiling: 8:00 (CLAUDE.md)
slow tier:    23 passed, 729 deselected, 187.35s (3:07)
              well under 8:00 hard ceiling
D079 harness: verdicts unchanged — 2/3 EMERGENT -> MET (verbatim baseline)
              SUPPLY_CHOKE EMERGENT depth=6
              STRUCTURAL_UNDERSUPPLY EMERGENT depth=6
              DISTANT_HAMLET ENGINEERED depth=3
```

D084 added 76 unit tests + 0 slow-tier tests. RepairSystem
registered in D079 harness for regression evidence; verdicts
unchanged. `hadar/sim/repair.py` is the new production module;
spec at `D084_SPEC_DRAFT.md` v1.4-3 + DECISIONS.md D084 entry are
the authoritative contract.

## Files changed this session

- `hadar/sim/repair.py` — NEW (RepairProgress, RepairSystem, 6
  constants, singleton helper)
- `hadar/sim/__init__.py` — exports added (9 D084 surface symbols)
- `tools/run_phase4_exit_criterion.py` — `RepairSystem` import +
  registration
- `tests/test_d084_repair.py` — NEW (76 unit tests)
- `DECISIONS.md` — D084 entry appended
- `HANDOFF.md` — this rewrite

`D084_SPEC_DRAFT.md` v1.4-3 remains untracked active spec at
session end (per ops protocol — only committed at ship/closeout
fold-in to a follow-on session).

## Phase 4 sequencing (locked, post-D084)

1. D080 (faction reputation v1) — SHIPPED 2026-05-05.
2. D081 (witness expansion v1) — SHIPPED + CLOSED 2026-05-05.
3. D082 (belief v1 / D036 v0) — SHIPPED + CLOSED 2026-05-05.
4. D083 (testimony v1 / D037 v1) — SHIPPED + CLOSED 2026-05-06.
5. D084 (construction / repair v1) — SHIPPED + CLOSED 2026-05-07.
6. Next milestone TBD pending Codex scope consult (sixth pass).
