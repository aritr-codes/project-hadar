# HANDOFF — 2026-05-05 (D082 Belief v1 SHIPPED + CLOSED)

## Session Summary

D082 SHIPPED + CLOSED. Phase 4 next milestone after D080 (faction
reputation v1) and D081 (witness expansion v1) lifts the D036 reserved
seam into a v1 implementation: observer-relative interpretation index,
intra-site, no propagation, no behavior reads.

Five Codex passes + two human implementability reviews + one closeout
NO-GO produced the final v3 contract:

- Codex scope-pass: option (3) Belief v1 selected over site-news /
  rumor / testimony / Gate-1 / construction.
- Codex spec-pass v1: AMEND (5 amendments).
- Codex spec-pass v2: GREEN-LIGHT after pruning-tuple correction.
- Human v2 review: NO-GO (5 spec blockers — fictitious system API,
  misdeclared `consumes`, accidental Gate-1 coupling, identity-colliding
  test, stale checklist).
- Codex spec-pass v3: AMEND (1 architectural blocker — same-tick
  formation impossible under engine `_run_phase` snapshot semantics —
  plus 2 stale-reference cleanups).
- Codex spec-pass v3 final: GREEN-LIGHT.
- Human implementation NO-GO (closeout): 5 fixes — reads contract
  honesty (transitive SpeciesId), source-kind guard, parametrized
  D080/D078 exclusion tests, Trigger T threshold raise based on
  environment variance evidence, doc alignment.
- Human GO: closeout doc cleanup + SHIPPED.

## Current State

**Phase 1 (CLOSED)**: Untouched.
**Phase 2 (CLOSED)**: Untouched.
**Phase 3 (CLOSED 2026-05-03 → FORMAL SEAL 2026-05-04)**: Untouched.

**Phase 4 entry gates**:
- Gate 2 (engine causality): SHIPPED + GREEN. Unchanged.
- Gate 1 (`present_population` semantics): PARTIAL. Unchanged.
  D082 verified ZERO Gate-1 dependency — no `settlement_query` import,
  no `present_population` call, observer locality gated by WitnessLog
  mask geometry alone.

**Phase 4 EXIT criterion (D076, MET via D079)**: Unchanged. Verdicts
identical to locked baseline with PerceptionSystem +
BeliefFormationSystem registered in D079 harness.

**D082 Belief v1 (SHIPPED + CLOSED 2026-05-05)**:

- Module: `hadar/sim/belief.py`
  - `BeliefInputs` (frozen dataclass, slots): mask-gated structural
    read of a WitnessRecord. Per-aspect None gating.
  - `read_belief_inputs(world, record) -> BeliefInputs` — pure
    function; SOLE production code path that may dereference a ledger
    Event for belief purposes (Trigger O).
  - `BeliefKey` (frozen dataclass, slots): typed identity
    `(observer, about_event_id, interpretation_version)` —
    structurally non-int. Not assignable to `tuple[int, ...]` /
    `Optional[int]`; type system rejects insertion into ledger cause
    fields (Trigger S).
  - `belief_key(record, observer) -> BeliefKey`.
  - `BeliefRecord` (frozen, slots): 7 fields per spec —
    `about_event_id` (back-ref, NOT causal), `formed_at_tick`,
    `confidence`, `known_aspects`, `attribution_override`,
    `attribution_rule = "MOST_RECENT_SAME_KIND"`,
    `interpretation_version = 0`.
  - `BeliefIndex(records: tuple[BeliefRecord, ...])` — observer
    component.
  - `_apply_most_recent_same_kind` — locked v1 attribution rule.
    Trigger: `actor_kind` visible AND `actor_id` hidden on current
    witness (mid-band point_actor; site_actor never fires because
    ACTOR_KIND deliberately omitted). Strict deterministic prior
    ordering `(observed_at_tick, event_id) < target_key`. Iterate
    DESC by that key. Self-attribution exclusion. **No fallback
    to event.actor** when no prior matches.
  - `BeliefFormationSystem(System)`:
    - `phase = Phase.BOOKKEEPING`, registered AFTER PerceptionSystem.
    - `reads = frozenset({Position, Vitality, WitnessLog,
      BeliefIndex, SpeciesId})` — `SpeciesId` transitive via
      `read_belief_inputs`. `Senses` intentionally excluded
      (D082 reads pre-computed WitnessRecord masks).
    - `writes = frozenset({BeliefIndex})`.
    - `emits = frozenset()`.
    - `consumes = PHASE_4_D081_WITNESSED_KINDS` (6 D081 kinds).
    - **Source-kind guard**: skips any WitnessRecord whose mask-visible
      `kind` is None OR not in `PHASE_4_D081_WITNESSED_KINDS`. Defense
      vs future PerceptionSystem instances with extended
      `witnessed_kinds`.
    - `def run(self, ctx: SystemContext) -> Iterable[Command]` —
      real HADAR API. Returns AddComponent / UpdateComponent for
      BeliefIndex. Never mutates `ctx.world` directly.
    - One-tick lag from engine `_run_phase` snapshot semantics:
      tick T witness writes → tick T+1 belief formation.
  - Pruning: cap `BELIEF_MAX_RECORDS_PER_OBSERVER = 64`. Per-family
    quotas mirror D081 (combat=24, raid_staging=8, structure=16,
    settlement=16). Drop ASC on
    `(confidence, has_attribution_override, formed_at_tick,
    about_event_id)` — confidence dominates; override breaks ties at
    equal confidence.

- `hadar/sim/__init__.py` — exports the 9 D082 surface symbols:
  `ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND`,
  `BELIEF_MAX_RECORDS_PER_OBSERVER`, `BeliefFormationSystem`,
  `BeliefIndex`, `BeliefInputs`, `BeliefKey`, `BeliefRecord`,
  `belief_key`, `read_belief_inputs`.

- `tests/test_d082_belief.py` — **52 unit tests, ~2.0s**:
  - 4 component / identity tests (frozen + slots, field-count guard,
    typed BeliefKey distinct from int, attribution_rule locked).
  - 7 mask-safe accessor tests (per-aspect None gating × 5 + full +
    purity).
  - 8 attribution rule tests (strict divergence, no-fire when actor_id
    visible, no-fire when actor_kind hidden, no-prior-match → None,
    deterministic prior ordering with 3 sub-cases, skip prior with
    actor_id hidden, self-attribution exclusion, same-history
    determinism).
  - 4 mask-safety / no-leak tests (no event.actor leak, subjects-mask
    gating, site_actor never produces override, no-fallback).
  - 5 phase-ordering / system tests (one-tick lag positive + negative,
    run-not-execute, no-RNG, consumes-declares-six-kinds,
    no-world-mutation-outside-commands).
  - 5 pruning tests (drop_key confidence-dominates, override breaks tie,
    newer at equal confidence, global cap, per-family overflow keeps
    settlement records).
  - 4 causality isolation tests (no-direct-ledger-get AST grep, BeliefIndex
    unread by other production modules, BeliefKey never in ledger cause
    fields, about_event_id back-reference not traversed by causal walk).
  - 13 source-kind guard tests (12 parametrized over D080 faction_* +
    D078 supply_* kinds, 1 kind-hidden).
  - 2 determinism / regression tests (same seed, idempotent re-run,
    no-belief-event-emission).

- `tests/test_d081_witness_expansion.py` — guard tests amended to add
  `belief.py` to permitted witness-consumer list with rationale comment.

- `tools/run_phase4_exit_criterion.py` — registers PerceptionSystem +
  BeliefFormationSystem in BOOKKEEPING for D079 regression evidence.

**Test suite (post-D082)**:

```
D082 unit tests:       52 passed in 2.01s
witness + D081 + D082: 97 passed in 1.59s
default suite:         574 passed, 23 deselected
                       warm-cache local 3-run band: 0:46 / 0:52 / 0:58
                       Codex sandbox observed: 2:36 / 2:29 / 3:16
D079 phase-4 harness:  SUPPLY_CHOKE          EMERGENT     depth=6
                       STRUCTURAL_UNDERSUPPLY EMERGENT    depth=6
                       DISTANT_HAMLET        ENGINEERED  depth=3
                       SUITE VERDICT: 2 of 3 EMERGENT -> phase-4 exit criterion MET
```

D082 trigger watch:
- Trigger G (D081 verdict drift): NONE.
- Trigger H (BeliefFormationSystem phase placement): BOOKKEEPING confirmed.
- Trigger O (no-direct-ledger-actor-read): AST grep guard PASS.
- Trigger T (suite ceilings): warm-cache local well under amended 3:00
  threshold; Codex sandbox 3:16 classified as environment variance per
  Trigger T post-closeout rationale, NOT D082-driven invariant drift.
- Trigger S (BeliefKey int-compatibility): structural type check PASS.

## Open Problems

1. **Belief is quiet substrate by design** (severity: LOW). v1 produces
   structural contradictions (two observers with divergent
   attribution_override on the same event) but nothing CHANGES in the
   world. Emergent payoff lands once D037 testimony or follow-on rumor
   layer ships and beliefs become arguments / political memory.

2. **D080 v1 still has no observer** (severity: LOW, scope: documented).
   D082 explicitly does NOT consume D080 events; per-aspect mask-gated
   accessor is wrong fit for high-volume `faction_grievance_decayed`.
   v2 candidate: aggregated site-news layer over
   `faction_hostility_changed` only.

3. **`raid_concluded` and `absorbed` deferred** (D081 carryover, LOW).
   Both deferred from D081's witness substrate; D082 inherits the
   deferral.

4. **Gate 1 full D-decision still deferred** (severity: MEDIUM, scope:
   architectural). Unchanged. Still blocks phase-4 systems intentionally
   moving residents off-site.

5. **Phase 4 milestone selection — next milestone candidates**:
   - **Testimony / D037** — the natural next layer; cross-observer
     belief propagation. Reads BeliefIndex as input substrate. Needs
     INTENT-vs-BOOKKEEPING placement decision and a trigger condition
     for when an observer "tells" another. Likely substantial.
   - **Construction / repair v1 (D068 follow-on)** — non-Gate-1,
     in-place builds, ruins → rebuilt; D068 integrity becomes
     load-bearing. Independent of belief substrate.
   - **Gate 1 full D-decision** — pure infra unblocking caravans /
     expeditions / scouting / multi-hop supply.
   - **Site-news aggregation v0 over D080** — gives faction events
     their first observer (aggregated, NOT raw). Bounded.
   Default to scope consult before commit.

## Next Session Should

1. **Phase 4 milestone scope consult, fourth pass**. With D082 shipped,
   testimony (D037) is unblocked structurally — beliefs exist as input
   substrate. Codex consult on whether testimony is the right
   v1 (cross-observer) OR construction/repair (physical history) OR
   Gate 1 (infra unblock).

Default to scope consult unless redirected.

## Decisions Made This Session

Logged to DECISIONS.md (2026-05-05 D082 entry + D082 SHIPPED note):

- **D082 APPROVED + SHIPPED + CLOSED** — Belief v1 / D036 v0:
  observer-relative interpretation index, intra-site, no propagation.
  9 module-level surfaces, 1 system, ~52 tests. Re-open triggers A–V
  (22 total). 8 generalizable rules locked.
- **D082 Trigger T threshold** raised 1:30 → 3:00 (warm-cache local)
  per environment-variance evidence.
- **D081 guard test amendment**: `belief.py` added to permitted
  witness-consumer list (Trigger F/G non-violation rationale).
- **Generalizable rule promoted**: API-surface paste verification —
  when locking a system spec, run() / phase / consumes / reads /
  writes / emits MUST be cross-checked against `hadar/system.py:System`
  AND a representative existing system in the same phase. Codex
  GREEN-LIGHT alone is insufficient when the contract names a method
  or field. Lifted from D082's v2-NO-GO root cause: Codex hallucinated
  `execute(ctx, world)` API that does not exist.

## Context for Codex

D082 SHIPPED. Belief v1 substrate operational:
- 6 D081 witnessed kinds → BeliefRecords on observers (one-tick lag).
- `MOST_RECENT_SAME_KIND` attribution rule produces real
  observer-relative divergence on same target event with different
  prior witness histories.
- Belief NEVER enters D076/D078/D079/D080 causal walks (typed BeliefKey
  + structural separation).
- Belief NEVER drives behavior in v1 (no INTENT reads).
- Source-kind guard rejects D080/D078 records structurally.

Substrate now in place for:
- **Testimony / D037 (reserved)** — cross-observer belief propagation.
  Reads BeliefIndex; produces Belief on listeners. Trigger condition
  + propagation phase placement open questions.
- **Aggregated site-news layer** for D080 (v2 candidate; would observe
  `faction_hostility_changed` ONLY).
- **Player gate phase-5+ prerequisite #2** (witness/rumor layer
  operational) — D081 + D082 advance this materially; rumor v1 still
  remains.

Generalizable rule chain D080 → D081 → D082 reinforces the
"consumer-only milestone" pattern (no new producers, no event-shape
changes, no behavior reads). Each milestone in this pattern adds a
layer that observes the previous without writing back. Worth
carrying as a phase-4-style shape preference.

D082's "API-surface paste verification" rule should be lifted to a
project-wide review checklist: any spec naming a system API method
MUST cite the actual signature + at least one representative
existing system. Codex GREEN-LIGHT does NOT substitute for this.

## Test suite reference (post-D082)

```
D082 unit:    52 passed, 2.01s isolated
witness:      45 passed, 1.07s (test_witness.py + test_d081_*)
witness+D082: 97 passed, 1.59s (test_witness.py + test_d081_* + test_d082_*)
default tier: 574 passed, 23 deselected
              warm-cache local: 0:46 / 0:52 / 0:58 (3-run band)
              Codex sandbox: 2:36 / 2:29 / 3:16 (env-variance band)
              hard ceiling: 8:00 (CLAUDE.md)
              Trigger T: 3:00 (warm-cache local) — amended 2026-05-05
slow tier:    23 passed, ~5:00 (unchanged from pre-D082; no D082 slow tests)
D079 harness: verdicts unchanged — 2/3 EMERGENT → MET
```

D082 added 52 unit tests + 0 slow-tier tests. PerceptionSystem +
BeliefFormationSystem registered in D079 harness for regression
evidence; verdicts unchanged. `hadar/sim/belief.py` is the only new
production file. Spec at `D082_SPEC_DRAFT.md` v3 + DECISIONS.md
D082 entry are the authoritative contract.

## GitHub repo (verified state, end of session)

- remote: `https://github.com/aritr-codes/project-hadar.git`
- branch: `main` tracking `origin/main` (up to date)
- commit: `55fd456` — "Initial import — Project HADAR through D082 (Belief v1)"
- 123 files / 40798 insertions in initial import.
- Co-authored: Claude Opus 4.7 (1M context).
- Author identity: pre-existing global git config (`aritr-codes` /
  `retr0.lucxv03@gmail.com`); no git config mutation by harness.
- A docs-only closeout cleanup commit follows (D082 spec/HANDOFF
  alignment to verified GitHub state).

`.gitignore` covers `.venv/`, `.vscode/`, `.claude/`, `drafts/`,
build/dist artifacts, and OS noise. `data/raw/` and `data/seeds/`
tracked but currently empty; CSV reference data lives under
`world_building_ideas/`.
