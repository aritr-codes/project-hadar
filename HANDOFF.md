# HANDOFF — 2026-05-07 (D085 Site-news v0 SHIPPED + CLOSED)

## Session Summary

D085 SHIPPED + CLOSED. First place-axis narrative observer in phase 4.
SiteNewsSystem aggregates physical-history events from D068 / D070 /
D071 / D072 / D084 producers + D062 lifecycle into per-settlement
`SiteNewsLog` indices. Strictly objective place-axis, structurally
distinct from creature-axis chain D081 / D082 / D083. `emits =
frozenset()`; zero new ledger event kinds. NEVER enters D076 / D078 /
D079 / D080 causal walks (Trigger D085-G + AST guards). All five
verification gates green:
- D085 unit tests: 68/68 (~0.7s)
- Prior-D regression: 313/313 (D081 38 + D082 52 + D083 79 + D084 76 + D085 68)
- Default suite: 797/797 (729 prior + 68 D085)
- D079 harness: BYTE-IDENTICAL VERBATIM baseline (3 seeds, 3 verdicts,
  depths, settlement_ids exact match to pre-D085)
- Slow tier: 23/23 (zero D085 slow-tier additions)

Codex consult `019e0351-2cb5-7291-aee6-6b919dc3f561` (gpt-5.5 high
reasoning) returned AMEND with 4 blockers + 8 forward triggers + 3
hidden failure modes. Spec-review pass on the human side added 5 more
blockers (B1-B5). All 9 blockers applied to `D085_SPEC_DRAFT.md` v1.1
before implementation.

## Current State

**Phase 1 (CLOSED)**: Untouched.
**Phase 2 (CLOSED)**: Untouched.
**Phase 3 (CLOSED 2026-05-03 -> FORMAL SEAL 2026-05-04)**: Untouched.

**Phase 4 entry gates**:
- Gate 2 (engine causality): SHIPPED + GREEN. Unchanged.
- Gate 1 (`present_population` semantics): PARTIAL. Unchanged.
  D085 verified ZERO Gate-1 dependency — no `present_population`,
  no off-site movement, no INTENT cognition. AST guard test
  `test_no_present_population_import` enforces.

**Phase 4 EXIT criterion (D076, MET via D079)**: Unchanged. Verdicts
BYTE-IDENTICAL to locked baseline with PerceptionSystem +
BeliefFormationSystem + TestimonySystem + RepairSystem +
SiteNewsSystem registered in D079 harness:
- SUPPLY_CHOKE          EMERGENT     depth=6  settlement_ids=[381, 389]
- STRUCTURAL_UNDERSUPPLY EMERGENT    depth=6  settlement_ids=[355, 363]
- DISTANT_HAMLET        ENGINEERED  depth=3  settlement_ids=[528]

**D085 Site-news v0 (SHIPPED + CLOSED 2026-05-07)**:

- Module: `hadar/sim/site_news.py` (NEW, 405 lines)
  - `SiteNewsRecord` (frozen dataclass, 4 fields locked v1):
    `event_id`, `event_kind`, `recorded_at_tick`, `anchor`. Index
    entry only, NOT a payload snapshot. D085-P trigger fires on
    extension.
  - `SiteNewsLog(records: tuple[SiteNewsRecord, ...])` — hosted
    only on entities carrying `SettlementIdentity` +
    `SettlementLifecycle`. Persists through `SettlementStatus.
    ABANDONED`.
  - `SiteNewsCursor(last_event_id_seen: int)` — singleton component
    on dedicated cursor host entity. Monotone non-decreasing.
  - `SiteNewsSystem(System)`:
    - `phase = Phase.BOOKKEEPING`.
    - `reads = {SettlementIdentity, SettlementLifecycle, SiteNewsLog,
      SiteNewsCursor, PartOfSettlement, RaidCohort}`.
    - `writes = {SiteNewsLog, SiteNewsCursor}`.
    - `emits = frozenset()`.
    - `consumes = SITE_NEWS_SOURCE_KINDS`.
    - `validate_registration` enforces singleton via `isinstance()`.
  - Constants: `MAX_RECORDS_PER_SITE = 64` (mirrors D081 cap).
  - `bootstrap_site_news(world)` — explicit cursor-host entity
    bootstrap helper. Idempotency-checked. MUST be called once at
    world setup before any tick that runs SiteNewsSystem.
  - `_coerce_handle(world, value)` — module-private; accepts
    tuple-form `(id, generation)` OR raw `EntityHandle`. ALL
    resolvers route through it (D085-Z guard).
  - 7 module-private resolver functions: `_resolve_structure`,
    `_resolve_raid_initiated`, `_resolve_raid_concluded`,
    `_resolve_absorbed`, `_resolve_founded`, `_resolve_abandoned`,
    `_resolve_died`. Per-kind dispatch via `SITE_RESOLVER` table.
  - `assert_singleton_site_news_system(systems)` helper.
  - Anchor enum-strings: `ANCHOR_STRUCTURE`, `ANCHOR_RAID_LOCAL`,
    `ANCHOR_MEMBERSHIP`, `ANCHOR_LIFECYCLE`, `ANCHOR_MORTALITY`.

- Module: `hadar/sim/site_news_query.py` (NEW)
  - `news_for_site(world, site, *, since_tick=None, kind_filter=None)
    -> tuple[SiteNewsRecord, ...]`. Read-only.

- Source-kind allowlist v1 (locked):
  - `structure_destroyed`, `structure_repair_started`,
    `structure_repaired`, `raid_initiated`, `raid_concluded`,
    `absorbed`, `settlement_founded`, `settlement_abandoned`, `died`
  EXCLUDED: `wounded` (B3, D085-U), all D080 `faction_*`, all D078
  `supply_*`.

- Heterogeneous lag (BLOCKER 1 resolution):
  - ACTION / RESOLUTION / REACTION events recorded same-tick.
  - BOOKKEEPING events (only `raid_concluded` in v1) recorded T+1.
  - Cursor monotone advance prevents re-recording.

- Per-kind site-resolution corrections (BLOCKER 4):
  - structure events: subject `PartOfSettlement.settlement`.
  - `raid_initiated`: payload tuples (id, gen) — both sites record.
  - `raid_concluded`: actor=cohort, deref `RaidCohort.origin/target_settlement`
    (raw EntityHandle on dataclass). Cohort persists at
    `stage="concluded"` per RaidReturnSystem.
  - `absorbed`: payload tuples — both sites record.
  - `settlement_founded`: payload `site_id` is raw EntityHandle
    (Ref-resolved at LinkedAction commit per tick.py:476).
  - `settlement_abandoned`: actor IS the site entity.
  - `died`: payload `was_resident_of` raw EntityHandle (D069
    snapshot-before-destroy).

- Cursor placement (BLOCKER 4 / B4): dedicated singleton entity
  carrying `SiteNewsCursor`. NOT a `World.resource` (would bypass
  phase-commit invariant). Cursor advance via `UpdateComponent`.

- Re-export surface (B5): `hadar/sim/__init__.py` re-exports ONLY
  `SiteNewsSystem` + `bootstrap_site_news`. All component / record /
  cursor / query / resolver / source-kind / anchor symbols stay
  submodule-only. AST guard `test_sim_init_re_export_audit`
  enforces.

- Harness registration: `tools/run_phase4_exit_criterion.py`
  - `SiteNewsSystem` registered in BOOKKEEPING after `TestimonySystem`.
  - `bootstrap_site_news(world)` called in `run_scenario` AFTER
    builder returns AND AFTER initial-regime capture, so cursor
    entity gets the next free slot. Pre-D085 settlement entity-id
    assignments preserved byte-identical (B4 follow-on; rule 9
    promoted).

- `tests/test_d085_site_news.py` — 68 unit tests in ~0.7s, organized
  by spec §10.1:
  - 5 cursor monotone invariant
  - 18 per-kind dispatch (9 kinds × 2)
  - 4 heterogeneous lag (BLOCKER 1)
  - 3 multi-anchor events
  - 3 payload-shape edges (B2)
  - 1 cohort persistence regression (B3)
  - 3 bootstrap helper (B4)
  - 2 lifecycle persistence
  - 5 pruning
  - 3 singleton enforcement
  - 8 honesty / contract
  - 5 AST guards (B5 re-export audit)
  - 2 player-not-privileged
  - 3 determinism
  - 1 wounded explicit exclusion
  - 2 D080 / D078 explicit exclusion

- Allowlist extension: D083's `test_ledger_get_allowlisted_in_sim`
  extended to include `site_news.py` (D085 §5.4 — sole production
  path that dereferences ledger by event-id; resolver chain only).

**Test suite (post-D085)**:

```
D085 unit tests:       68 passed (~0.7s focused run)
D081 unit tests:       38 passed (no regression)
D082 unit tests:       52 passed (no regression)
D083 unit tests:       79 passed (no regression)
D084 unit tests:       76 passed (no regression)
default suite:         797 passed
slow tier:             23 passed
D079 phase-4 harness:  BYTE-IDENTICAL VERBATIM baseline
                       SUPPLY_CHOKE          EMERGENT     depth=6  ids=[381, 389]
                       STRUCTURAL_UNDERSUPPLY EMERGENT    depth=6  ids=[355, 363]
                       DISTANT_HAMLET        ENGINEERED  depth=3  ids=[528]
                       SUITE VERDICT: 2 of 3 EMERGENT -> phase-4 exit criterion MET
```

D085 trigger watch (post-ship):
- D085-A through D085-Z (26 triggers): ALL GREEN at ship time.
- Trigger D079 verdict regression: NONE — byte-identical baseline.

## Open Problems

1. **Belief substrate quiet under D085** (severity: LOW, no change).
   D085 is a place-axis observer. It does NOT consume BeliefRecord
   and does NOT produce events that BeliefFormationSystem ingests.
   Belief substrate continues operating with two-tick lag from
   perception to second-hand without D085 interaction.

2. **D080 v1 still has no observer** (severity: LOW, scope:
   documented). Unchanged. D085 v1 EXCLUDES D080 faction events
   per spec §5.1; observer for `faction_hostility_changed` is a
   D086 candidate. `faction_grievance_decayed` permanently excluded
   per D080 honesty lock.

3. **`raid_concluded` and `absorbed` deferred from D081** (carryover,
   LOW). Unchanged. D085 consumes both directly from objective
   ledger via the place-axis firewall (rule 1 promoted under D085);
   no D081 honesty violation.

4. **Gate 1 full D-decision still deferred** (severity: MEDIUM,
   scope: architectural). Unchanged. D085 verified Gate-1-clean —
   intra-site only, no off-site movement, no `present_population`
   read.

5. **Multi-hop / Rumor v1 deferred** (D083 carryover, LOW).
   Unchanged. D085 is intra-site; no cross-site propagation.

6. **No fire-event / D072-burn trigger in D085 default-tier or
   harness fixtures** (severity: LOW, new). D085 ingests `structure_
   destroyed` from the allowlist, but D079 seeds carry no settlement
   burns through the pipeline. Repair/burn cycle exercise via
   site-news under sustained burn pressure is a phase-4 follow-on
   smoke candidate.

7. **Phase 4 next-milestone candidates** (post-D085):
   - **Site-news v1 / Faction-events observer (D086 candidate)** —
     extend SiteNewsSystem `consumes` to include
     `faction_hostility_changed` (and ONLY that — `faction_grievance_*`
     stays excluded per D080 honesty lock). Ships with anchor
     `ANCHOR_FACTION` and per-event resolver. Pure consumer, no
     producer changes.
   - **Construction / repair v2** — walls / workshops as additional
     `Structure.kind` values; per-kind repair via the same
     RepairSystem branch-on-kind shape (Codex preference).
   - **Repair smoke under sustained burn pressure** — exercise
     RepairSystem + SiteNewsLog end-to-end in a multi-tick
     simulation where RAID_PRESSURE seed burns the granary
     periodically.
   - **Rumor v1 (D083-A trigger)** — multi-hop testimony with
     degraded confidence; needs lineage redesign D-decision first.
   - **Gate 1 full D-decision** — pure infra unblocking caravans /
     expeditions / scouting / multi-hop supply.
   - **Archive / scar system** — distinct from site-news, may emerge
     as derived view of SiteNewsLog + ruined-Structure entities.

   Default to scope consult before commit.

## Next Session Should

1. **Phase 4 milestone scope consult, seventh pass**. With D085
   shipped (first place-axis observer), the team has both
   substrate-and-observer (D080 -> D083 + D085) AND world-mutation
   (D084) primitives in phase 4. Codex consult on whether to:
   - Pivot to Site-news v1 / D080 observer follow-on (D086);
   - Pivot to Construction / repair v2 (walls / workshops);
   - Resolve Gate 1 full D-decision before any off-site-activity
     milestone; or
   - Open D083-A lineage redesign for Rumor v1 substrate.

   Default to scope consult unless redirected.

2. **Push gate**: D085 commit(s) need to land on `origin/main`. No
   slow-tier rerun-before-push needed (slow tier verified at ship
   time, 23 passed; D085 added zero slow-tier tests).

## Decisions Made This Session

Logged to DECISIONS.md (2026-05-07 D085 entry):

- **D085 APPROVED + SHIPPED + CLOSED** — Site-news v0: place-axis
  objective per-settlement index; intra-site only; bounded source-
  kind allowlist; deref-by-event-id; no causal-walk inclusion.
- **Cursor as Component on dedicated entity** (B4) — not
  `World.resource`; advance via `UpdateComponent`; explicit
  bootstrap helper; D085-W and D085-Y triggers.
- **Heterogeneous lag locked** (BLOCKER 1) — same-tick for
  ACTION/RESOLUTION/REACTION events, T+1 for BOOKKEEPING events;
  cursor monotone discharges; D085-V trigger.
- **Per-kind site-resolution dispatch table** (BLOCKER 4) —
  coordinate-proximity rejected; D085-O trigger.
- **`_coerce_handle` mandatory in resolvers** (B2) — single-source-
  of-truth for tuple-form vs raw-EntityHandle; D085-Z trigger.
- **`wounded` excluded v1** (B3) — payload lacks `was_resident_of`;
  D085-U re-introduction trigger.
- **Re-export surface restricted** (B5) — only `SiteNewsSystem` +
  `bootstrap_site_news` in `hadar/sim/__init__.py`; AST audit.
- **Bootstrap ordering preserves D079 baseline** (post-impl) —
  cursor entity created AFTER scenario builders complete; pre-D085
  settlement entity-ids unchanged byte-for-byte.
- **`consumes` enumerates honestly** — system that dereferences
  ledger by event-id MUST enumerate the source kinds it filters on.
  Rule promoted under D085 §5.2.

- **10 generalizable rules promoted under D085** (see DECISIONS.md
  D085 entry); notable additions: place-axis vs creature-axis
  structural firewall (rule 1); heterogeneous lag is acceptable
  when caused by engine commit-order semantics (rule 2); per-kind
  dispatch over coordinate proximity for mixed-shape payloads (rule
  3); handle-coercion as single-source-of-truth (rule 4); explicit
  bootstrap over lazy auto-create (rule 5); singleton component on
  dedicated entity over `World.resource` for phase-commit-pipeline
  state (rule 6); restricted re-export surface paired with AST
  audit (rule 7); AST imports + body-grep are necessary together
  (rule 8); bootstrap ordering preserves entity-id baselines (rule
  9); source-kind set ≡ resolver-key set by construction (rule
  10).

## Context for Codex

D085 SHIPPED. Site-news v0 substrate operational:

- Per-settlement `SiteNewsLog` index of physical-history events,
  hosted on entities carrying `SettlementIdentity` +
  `SettlementLifecycle`. Persists through ABANDONED status.
- `SiteNewsSystem` at BOOKKEEPING ingests via global
  `SiteNewsCursor` on a dedicated cursor host entity. Cursor
  monotone advance prevents re-recording across ticks.
- 9-kind allowlist; per-kind dispatch table; `_coerce_handle`
  unifies tuple-form and raw-handle payload shapes.
- Heterogeneous lag locked: ACTION/RESOLUTION/REACTION same-tick;
  BOOKKEEPING (only `raid_concluded` in v1) recorded T+1 because
  `_run_phase` snapshots-then-commits hides peer-phase events from
  same-phase readers.
- `emits = frozenset()` — adds zero new ledger event kinds.
  Producer events stay outside D076/D078/D079/D080 causal walks
  per spec §9; AST guards enforce.
- D085-Z (resolver bypass of `_coerce_handle`) and D085-W (cursor
  host placement drift) are the two most load-bearing forward
  triggers — preserve them when consulting on D086 / Site-news v1.
- D079 verdicts BYTE-IDENTICAL to pre-D085 baseline including
  settlement_ids, walk metadata, and depth values. Bootstrap
  ordering (after builder, after initial-regime capture) is the
  rule that preserves it (rule 9 promoted).

The place-axis vs creature-axis firewall (rule 1) is the most
transferable insight: a single ledger event can be indexed under
two distinct axes WITHOUT collapsing observer-relative invariants,
as long as each axis preserves its own contract. This unlocks
future D086 / D087 observers that index along yet other axes
(faction-axis, region-axis) without re-litigating D081/D082/D083.

## Test suite reference (post-D085)

```
D085 unit:    68 passed in ~0.7s
D084 unit:    76 passed (no regression)
D083 unit:    79 passed (no regression)
D082 unit:    52 passed (no regression)
D081 unit:    38 passed (no regression)
default tier: 797 passed
              warm-cache local readings: ~65s
              hard ceiling: 8:00 (CLAUDE.md)
slow tier:    23 passed (no D085 additions)
              well under 8:00 hard ceiling
D079 harness: BYTE-IDENTICAL VERBATIM
              SUPPLY_CHOKE EMERGENT depth=6 ids=[381, 389]
              STRUCTURAL_UNDERSUPPLY EMERGENT depth=6 ids=[355, 363]
              DISTANT_HAMLET ENGINEERED depth=3 ids=[528]
              SUITE: 2/3 EMERGENT -> MET (verbatim baseline)
```

D085 added 68 unit tests + 0 slow-tier tests. SiteNewsSystem
registered in D079 harness for regression evidence; verdicts
unchanged; `hadar/sim/site_news.py` and `hadar/sim/site_news_query.py`
are the new production modules; spec at `D085_SPEC_DRAFT.md` v1.1 +
DECISIONS.md D085 entry are the authoritative contract.

## Files changed this session

- `hadar/sim/site_news.py` — NEW (SiteNewsRecord, SiteNewsLog,
  SiteNewsCursor, SiteNewsSystem, 7 resolvers, _coerce_handle,
  bootstrap_site_news, assert_singleton_site_news_system,
  source-kind constant, anchor constants, MAX_RECORDS_PER_SITE,
  SITE_RESOLVER table)
- `hadar/sim/site_news_query.py` — NEW (`news_for_site`)
- `hadar/sim/__init__.py` — re-export `SiteNewsSystem` +
  `bootstrap_site_news` only (B5)
- `tools/run_phase4_exit_criterion.py` — `SiteNewsSystem` import +
  registration in BOOKKEEPING after TestimonySystem;
  `bootstrap_site_news(world)` called in `run_scenario` after
  builder returns and after initial-regime capture (preserves
  byte-identical baseline)
- `tests/test_d085_site_news.py` — NEW (68 unit tests)
- `tests/test_d083_testimony.py` — `test_ledger_get_allowlisted_in_sim`
  allowed-set extended with `site_news.py` (D085 §5.4 legitimate
  consumer of ledger.get)
- `DECISIONS.md` — D085 entry appended (2026-05-07)
- `HANDOFF.md` — this rewrite
- `D085_SPEC_DRAFT.md` v1.1 — ship artifact (untracked active spec
  at session end per ops protocol; fold-in to repo on closeout)

## Phase 4 sequencing (locked, post-D085)

1. D080 (faction reputation v1) — SHIPPED 2026-05-05.
2. D081 (witness expansion v1) — SHIPPED + CLOSED 2026-05-05.
3. D082 (belief v1 / D036 v0) — SHIPPED + CLOSED 2026-05-05.
4. D083 (testimony v1 / D037 v1) — SHIPPED + CLOSED 2026-05-06.
5. D084 (construction / repair v1) — SHIPPED + CLOSED 2026-05-07.
6. D085 (site-news v0) — SHIPPED + CLOSED 2026-05-07.
7. Next milestone TBD pending Codex scope consult (seventh pass).
