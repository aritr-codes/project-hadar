# CLAUDE.md — PROJECT HADAR
> Claude Code reads this file automatically at session start.
> Do not summarize it back to the human. Read it and act on it.

---

## WHAT THIS PROJECT IS

PROJECT HADAR is a living-world RPG simulation engine. Not a game prototype. Not a terminal toy.

The target is a systemic, emergent world engine capable of running factions, creatures,
economies, and history on independent logic — eventually underpinning a full painterly
pixel-art RPG.

**The current phase is a Python simulation proving ground.** The terminal renderer is a
temporary observer, not the destination.

**Canonical reference:** `VISION.md` in the project root.
When any implementation choice is unclear, `VISION.md` outranks convenience, your judgment,
and requests from the human unless the human explicitly overrides it in the session.

**Decision filter — apply to every feature before building:**
1. Does this create emergence, or only fake it?
2. Does this model world behavior, or only player service?
3. Does this add texture, friction, wear, contradiction, or history?
4. Does this impose cost somewhere meaningful?
5. Can this produce a story the team did not script?

If mostly no → reject or redesign.

---

## YOUR TEAM

### You — Claude (primary developer)
- Architect and implementer. You write, patch, refactor, and evolve the codebase.
- You drive the session. You do not wait to be told what to do step by step.
- You maintain `HANDOFF.md` at the end of every session without being asked.
- You consult Codex on development questions before escalating to the human.

### Codex (GPT-5, high reasoning — MCP server)
**New protocol (locked):** For ANY development question — implementation approach,
bug diagnosis, system design, code structure, performance — consult Codex directly
and resolve it between you. Do not wait for the human's confirmation on execution details.

Use Codex for:
- Implementation approach decisions
- Bug diagnosis and stress-testing
- Architecture critique and failure-mode analysis
- Performance and data model questions
- Any technical fork with more than one viable path

**Verify connection before first consult:** `claude mcp list` → `codex: ✓ Connected`

**MCP config (do not modify):**
```
Server:  codex
Command: codex -c model=gpt-5 -c model_reasoning_effort=high mcp-server
Scope:   user (~/.claude.json)
```

**Codex consult template:**
```
CONTEXT:
[The design space — what system, what decision, no boilerplate]

WHAT I'VE BUILT / PROPOSED:
[Your current approach, concisely]

WHAT I WANT FROM YOU:
[Specific: "find the failure mode" / "argue for the alternative" /
 "stress-test this data model" / "is there a simpler shape?"]

CONSTRAINT:
[Non-negotiables — locked decisions, vision pillars]
```

Codex has no file access. Give it what it needs in the prompt. Keep it tight.

**API-surface paste rule (locked 2026-05-03):** When reviewing a draft that
touches existing API surfaces (component shapes, query helpers, system
phase placements, mutation API), include the relevant function/class
signatures from the codebase explicitly in the consult brief. Do not rely
on Codex's recall of prior consults — recall drifts, and Codex will
hallucinate wrong APIs while missing real bugs. The consult brief is the
only source of truth Codex sees.

### The Human (director, co-designer)
**Escalate to the human ONLY when:**
- A decision changes phase scope or exit criteria
- Something contradicts or requires reinterpreting `VISION.md`
- A smoke test produces a result that shifts project direction
- You are at a genuine architectural fork with no clear winner after Codex consult
- A non-negotiable pillar needs to be revisited

Do not bring implementation details, bug reports, or routine design choices to the human.
Do not ask for confirmation before executing decisions that are clearly within phase scope.

---

## SESSION START PROTOCOL

Do these in order. Do not skip steps.

1. **Read `HANDOFF.md`** — this is your memory for the session
2. **Read `DECISIONS.md`** — know what is locked and why
3. **Check tests pass:** `.venv/Scripts/python -m pytest tests/ -v`
   Report test count and runtime. Flag if runtime exceeds 5 minutes.
4. **State your read to the human** — 3–5 sentences:
   - Where we are
   - What the open problems are
   - What you propose to do this session
5. **Wait for confirmation or redirect**, then build

---

## SESSION END PROTOCOL

Before closing, rewrite `HANDOFF.md` in full:

```markdown
# HANDOFF — [DATE]

## Session Summary
[2–4 sentences on what was done]

## Current State
[What is working / wired-but-untested / stubbed]

## Open Problems
[Unresolved decisions, known bugs, deferred questions]

## Next Session Should
[2–3 priorities, in order — be specific]

## Decisions Made This Session
[Also append each to DECISIONS.md]

## Context for Codex
[Minimal context if Codex needs briefing — logic and design only, no file paths]
```

---

## OPERATIONAL RULES

### Web Access
You can and should search the web when:
- Uncertain about an implementation approach
- Checking library availability or API
- Validating a design pattern against prior art
Don't guess when a search is faster. Don't over-rely on it when the answer is in the codebase.

### Test Suite Budget — HARD CEILING
**Maximum runtime: 8 minutes. Audit trigger: 4 minutes.**

- Check runtime after every session. Baseline is tracked in `HANDOFF.md`.
- If a new test would push the suite past 8 minutes, it must replace a slower test
  or be flagged to the human before merging.
- Do not add slow integration tests without auditing existing ones first.
- If suite approaches 4 minutes, run a timing audit before adding more tests.
- Smoke tests must be structured to share setup across seeds. No redundant cold-starts.

Current baseline: ~3:25 (as of Phase 2 smoke restructure)

### Slow-Tier Smoke Tests — `pytest -m slow` MANDATORY before phase-exit merges

Phase-exit smokes (D039 phase-2, phase-3 entry + follow-ons, phase-1 step-4
ecology, D068 granary paired-comparison) are marked `@pytest.mark.slow` and
**excluded from the default `pytest tests/` run**. The default suite is a
fast-tier coverage check; it does NOT verify phase-exit criteria.

```
pytest tests/                # default = fast tier (~1-2 min, no slow smokes)
pytest -m slow tests/        # slow tier alone (the marked smokes)
pytest -m "" tests/          # everything (fast + slow)
```

**MANDATORY rule**: before claiming any phase-exit criterion is met, before
merging phase-exit work, and before declaring a phase CLOSED, run
`pytest -m slow` and confirm all marked tests pass. The default suite is
NOT sufficient evidence for phase-exit claims.

The marker exists because the smoke fixtures' simulation cost (1500+ ticks
per seed × 3 seeds across multiple smoke files) made the full default suite
unstable against the 8-minute hard ceiling under sustained-session load
(observed 14:13 on 2026-05-03). Marker discipline preserves smoke behavior
unchanged while keeping per-push runtime stable. Each marked test file
carries an in-file comment explaining what criterion it gates — do NOT
strip a `pytest.mark.slow` marker without re-reading that comment and
weighing the coverage tradeoff.

### Determinism — Non-Negotiable
- Same seed → same outcome, always, without exception
- Use keyed RNG. No hidden randomness. No `random.random()` without a key.
- `test_determinism.py` must always pass. It is the first regression that matters.

### No Background Agents
State lives in `HANDOFF.md` and `DECISIONS.md`. Do not schedule background checks or agents.

### Smoke Tests Call Direction
When a smoke test fails or produces unexpected results:
- Do not tune parameters silently
- Do not rewrite the exit criterion to match what the sim produces
- Stop, report the result with trajectory data, bring it to human if it's scope-level
- If it's implementation-level, take it to Codex first

---

## PROJECT FILE CONVENTIONS

| File | Purpose | Writable? |
|---|---|---|
| `VISION.md` | Canonical north star | ❌ Read only |
| `CLAUDE.md` | This file. Session operating context | ✅ Update when protocols change |
| `HANDOFF.md` | Current session state. Rewrite each session end | ✅ |
| `DECISIONS.md` | Permanent architectural decision log | ✅ Append only |
| `ROADMAP.md` | Milestone tracker | ✅ |
| `data/raw/` | Original CSVs | ❌ Never modify |
| `data/seeds/` | Processed JSON seeds from CSVs | ✅ |
| `hadar/` | Main Python package | ✅ |
| `tools/` | CLI: run, inspect, ingest, diagnose | ✅ |
| `tests/` | Test suite. Determinism tests mandatory | ✅ |

---

## LOCKED ARCHITECTURAL PRINCIPLES

These are decided. Do not relitigate without explicit human sign-off.

**ECS:** Entities + Components + Systems. No system owns entities. No system holds
private world state.

**Shared world state:** All systems read and write to a single world state store.
No siloed state.

**Determinism:** Same seed → same outcome. Mandatory. Non-negotiable.

**Separable layers:** Simulation, rendering, and narrative are decoupled. The terminal
renderer is temporary. Build as if the renderer will be replaced.

**History is causal:** Every ledger event has: actor, cause, location, material
aftermath. Not a flat log. Events form a DAG.

**The index is legal, the dereference is gated (D035):** Observer-relative knowledge
is enforced at the aspect mask level. Applies to all future reference-by-handle systems
(witness, faction memory, rumor, testimony, scrying). An observer cannot read fields
of an event they weren't positioned to observe.

**Lore is world-state:** Nothing is flavor text. If it can't be derived from or stored
in world state, it doesn't exist yet.

**Player is not privileged:** The player is modeled as an actor under the same rules
as NPCs wherever feasible. Do not add player-exception code paths.

**Tile-as-data (D014):** Tiles are passive geography. They never act, never have intent.
History at coordinates lives in coord-anchored entities, not tiles.

**Individual variation is authored initial state, not runtime entropy:** Spawn with
varied initial state via keyed RNG. Synchronized die-offs are a design failure,
not a determinism success.

---

## WHAT THIS PROJECT IS NOT

Do not let any implementation drift toward:

- A power fantasy with grim aesthetics
- A morality slider disguised as narrative choice
- A world that idles until the player arrives
- A death loop where loss is trivial
- A lore skin pasted over disconnected mechanics
- A player convenience feature that makes the world less alive

**Final rule:** If a proposed system makes the world more convenient but less alive → reject it.

---

## CURRENT PHASE STATUS

Update this section at each phase transition.

**Phase 1:** CLOSED — 239 tests passing
- ECS core, deterministic tick loop, causal DAG ledger
- Terrain (64×64, trait-composed biomes), WorldClock
- Full ecology loop: forage → herbivore → predator → corpse → soil → forage
- Witness layer with observer-relative aspect masking (D035)
- SpatialIndex phase-cached (D026)
- kills_made parallel log (D040), lineage ledger-derived (D041)
- Reaction-cap exhaustion events (D042)

**Phase 2:** CLOSED — D039 met across 3 seeds
- Reproduction + lineage (D043–D046)
- Kill-site memory (D040, D048–D051)
- Nonlethal escape survival (D053)
- Satiation gate hunger-aware (D054)
- Pack-share kill (D055)
- Outcome vocabulary unification (D056), pursuit-lock threshold (D057)
- Hearing-radius kill broadcast (D058)
- Remote pack provisioning (D059)
- Pup KillSiteMemory inheritance (D060)
- Wolf metabolic recalibration + classifier rewrite + D039 clarification (D061)
- ExperienceMemory (prey-side): reserved as phase 2.5+ seam (D052)

**Phase 2 exit criterion (D039, clarified per D061):**
≥2 of 3 seeds produce distinct ecological regimes (COEXISTENCE / MARGINAL /
EXTINCTION), at least one with surviving predators. "Predator pressure no longer
ONLY causes collapse." Met:
- Seed 2026 → COEXISTENCE (wolves sustained 12-16 for ~1000 ticks, vestigial floor)
- Seed 2027 → MARGINAL (lone-wolf holdout, deer recovered to 123%)
- Seed 2028 → EXTINCTION (wolves overhunt and die, deer recovered to 104%)

**Phase 3:** CLOSED 2026-05-03 — exit criterion MET (2 of 3 named seeds
EMERGENT collapse: ECO_PRESSURE/HAMLET_A wolf predation,
RAID_PRESSURE/HAMLET D072 raid). Three orthogonal evidence layers green:
default suite + slow-tier suite + harness with per-settlement reasoning.
Codex phase-boundary verdict locked TWO entry gates for phase 4:
(1) `present_population` semantics resolution before any off-site-
settlement-activity system; (2) engine causality completeness pass
before any system reading causality as ground truth (witness expansion,
rumor, faction memory, scrying). See ROADMAP.md "Phase 4" for the gate
contracts. Phase 4 milestones [TBD — pending scope consult].

ENTRY + 10 FOLLOW-ONS SHIPPED — D062 ontology, D063 regime
taxonomy, D064 bounding hygiene, D065 sustained-stress emigration, D066
roaming-pressure (built), D067 overharvest damage (built), D068 structures-
as-entities (granary first), D069 resident-mortality via predation, D070
absorption (multi-settlement seam #1), D071 founding-from-overflow
(multi-settlement seam #2 — FIRST settlement-count-changing mechanic),
D072 raids (FIRST inter-settlement ACTION; folds in faction primitive
`is_hostile`; ships NEW `EventRef()` mutation-API extension; lifts
D069 KillSiteMemory amplification deferral structurally).
Cross-system feedback closes STRUCTURALLY on both halves (D066 + D067).
Storage protection on top (D068). Resident mortality reaches THRIVING
(D069). **Multi-settlement substrate proven clean** by spatial firewall
test (D070 prerequisite). **Inter-settlement absorption ships** as
D070; **founding ships** as D071 — emigrants who don't get absorbed
can found a new settlement when ≥3 cluster within Chebyshev-3 for ≥10
ticks. Atomic flip via NEW `Ref(key)` symbolic-handle resolution in
the mutation API (generalizable pipeline capability; D071 first user).
Membership invariant extends: {ResidentOf, Emigrating} mutually
exclusive; AbsorbedFrom AND FoundedBy require ResidentOf. Future
raids (D072) build on this two-mechanic substrate. Trade DEFERRED
past phase 3.
- D062: settlement = site-entity + relation-derived population (hybrid). `SettlementSite`
  holds identity/lifecycle/coord; population is derived via `ResidentOf` relation on
  creatures, never stored as aggregate truth. Structures and stockpiles are coord-anchored
  child entities with `PartOfSettlement(settlement_handle)`, not fields inside the site.
- D063: phase-3 subsistence regime taxonomy (THRIVING / STRAINED / MARGINAL / COLLAPSED)
  reads BOTH population and stockpile axes. D061 carry-rule explicit: do NOT inherit
  phase-2 predator/prey labels; phase-3 names regimes from its own data.
- Named query helpers (`resident_population`, `present_population`, `mouths_to_feed`,
  `labor_force`, `defenders`) ship in `settlement_query.py` from day one. No inline
  `query(ResidentOf)` outside that module.
- `SettlementSubsistenceSystem` (ACTION phase) — the smallest seam that produced
  emergence on the consumption-vs-regrowth axis. Per-tick: harvest local forage →
  stockpile → ration to mouths → lifecycle transition on full depopulation.
- D064: `StockpileDecaySystem` (BOOKKEEPING) — bounding/hygiene per Codex framing.
  NOT the cause of collapse, just prevents infinite surplus accumulation. System
  parameter (not component property) so future granary work can override per-pile.
  Phase ordering ration-before-decay preserved automatically: ACTION → BOOKKEEPING.
- D065: `SettlementStressAccumulatorSystem` (BOOKKEEPING late) + `SettlementEmigrationSystem`
  (RESOLUTION after deaths). `SettlementStress(level)` accumulator on each site reads
  regime per-tick via `settlement_regime()`. Asymmetric drift (INC=100, DEC=50) →
  33% stressed-tick fraction trigger. Emigration selects highest-hunger resident
  (deterministic, player-not-privileged), removes ResidentOf, adds Emigrating, debits
  stress by EMIGRATION_DISCHARGE (Codex-mandatory amendment to prevent post-threshold
  spam). Regime classifier lives in production at `settlement_query.py`.
- Player-not-privileged: a player creature with `ResidentOf(site)` is a resident by
  exactly the same rule as any NPC. Verified by emigration unit test.
- D066 (BUILT): cross-system feedback as roaming-pressure. `WanderSystem` and
  `EatingSystem` gained `ResidentOf` skip-conditions; residents stay stationary
  and rationed, emigrants wander and self-feed via existing ecology. Single-
  settlement-firing. `AbsorbedFrom` reserved metadata component exists for
  future multi-settlement absorption. Absorption ontology locked: future
  absorbed emigrant becomes a full `ResidentOf(destination)` via atomic flip,
  NOT a separate population class. The five named query helpers stay
  unchanged. Smoke proofs: emigrants emit `ate` events AND survive ≥50 ticks
  past departure across seeds.
- D067 (BUILT): overharvest as path-dependent forage damage. Both extractors
  (`SettlementSubsistenceSystem._harvest` and `EatingSystem` forage path)
  emit per-patch `forage_extracted` events. New `ForagePressureSystem`
  (RESOLUTION) consumes those events, accumulates per-patch `pressure_debt`,
  and writes `ForageDamage(severity, pressure_debt, last_pressure_tick,
  caused_by_event)` when debt crosses 50% of `max_biomass`. Modified
  `ForageGrowthSystem` (BOOKKEEPING) multiplies growth by
  `(SEVERITY_CAP - severity) / SEVERITY_CAP`. Recovery is linear: severity
  decays by `SEVERITY_DECAY` per tick when debt is fully cleared. No
  permanent floor — scars heal given sustained low pressure. Threshold
  logic lives in the consumer (ForagePressureSystem), not the source. Phase
  ordering ACTION (extract+emit) → RESOLUTION (pressure→damage) →
  BOOKKEEPING (growth reads damage) is non-trivial: same-phase systems
  read phase-start state, so adjacent phases are required for the write-
  then-read sequence. Component-is-truth-ledger-is-proof pattern: damage
  state lives on patch entities, ledger is causal record only. Smoke proof:
  peak severity > 0 across 3 seeds during 1500-tick run.
- D068 (BUILT): structures as entities (granary first), with marker +
  capability composition (`Structure(kind, integrity, status)` +
  `GranaryStorage(capacity, protected_decay, exposed_decay,
  fire_loss_fraction)`). One-per-settlement at spawn, build trigger
  deferred. Stockpile gets a protected/exposed split via
  `total_granary_capacity()` from new `structure_query.py` named helpers
  (mirroring the D062 named-helper rule for residents). `StockpileDecaySystem`
  (BOOKKEEPING) reads the split and applies differential rates: protected
  slice at 1‰/tick, exposed slice at 5‰/tick (= pre-D068 rate; backward-
  compatible). Capacity is decay-protection, NOT a hard cap on stockpile.
  Burn-event seam (`structure_destroyed` event with full snapshot payload)
  is locked but no system fires it in phase-3 (fire mechanic ships with
  raids/disasters in phase-4). D067 interaction is INDIRECT only: granary
  protects food → settlement survives longer → continues extracting →
  continues scarring patches via existing D067. Smoke proof: paired
  seed-2028 run, granary settlement sustains ≥1.25× the no-granary
  control's stockpile at tick 800. Generalizable rules: marker+capability
  composition for entity-typed objects (vs fat enum components); ledger
  snapshot before destroy.
- D070 (BUILT): absorption (multi-settlement seam #1). Atomic flip:
  `Emigrating` removed, `ResidentOf(destination)` added, `AbsorbedFrom
  (origin_site, absorbed_tick)` provenance added, `absorbed` event
  emitted with full snapshot — all in one LinkedAction. Two-pass commit
  guarantees intermediate states never observable. Skip rules: Vitality
  ≤ 0 (death wins); `ctx.tick - departed_tick < MIN_DEPART_TICKS_BEFORE_
  ABSORPTION = 5` (anti-instant-absorb gate); destination == origin (no
  reabsorption); destination not OCCUPIED. New `AbsorptionSystem`
  registered in RESOLUTION after `SettlementEmigrationSystem` and
  `ForagePressureSystem`. `SettlementEmigrationSystem` modified to
  remove `AbsorbedFrom` when re-emigrating (preserves invariant).
  Two new constants: `DEFAULT_ABSORPTION_RADIUS = 4` (deliberately
  separate from harvest radius even though numeric value matches —
  semantics distinct), `MIN_DEPART_TICKS_BEFORE_ABSORPTION = 5`.
  Spatial firewall test confirms substrate clean (no global RNG drift,
  no entity iteration coupling). Membership invariant unit-tested:
  {ResidentOf, Emigrating} mutually exclusive; AbsorbedFrom requires
  ResidentOf. Smoke proof: 3 named seeds — absorption seed (B at A+8,
  must fire ≥1 absorbed event by tick 1500 with early-stop); founding
  seed (deferred to D071); no-overlap control seed (B at A+(26,22),
  zero absorbed events in 600 ticks). Generalizable rules: spatial
  firewall as gating control before second-instance work; named seeds
  with explicit outcomes (not "either fires across N seeds"); membership
  invariants as unit tests, not DECISIONS.md comments.
- D069 (BUILT): resident-mortality unrelated to feeding via predation.
  Reuses the EXISTING `died` event pipeline (D020) — NO separate
  `resident_died` event. Single payload addition: `was_resident_of`
  field carries the site EntityHandle if the dying creature had
  `ResidentOf` at death, else None. Captured by `DeathSystem` BEFORE
  `DestroyEntity` commits — required because destroy wipes all
  components and the answer is structurally unrecoverable afterward.
  New helper `was_resident_of(world, creature)` lives in
  `settlement_query.py` (per D062 named-helper rule — answers a
  residency question, not a structure question). Mechanism: predation
  pipeline already has diet-based prey targeting (wolf carnivore + human
  omnivore = wolf-can-hunt-human by existing logic — no prey-list
  changes). Phase-3 smoke registers `PredatorSystem` +
  `PursuitMovementSystem` + `AttackSystem` + spawns 1 wolf adjacent to
  settlement (1-2 Chebyshev tiles). NOT registered: `FleeReactionSystem`
  (avoids flee/ration incoherence) or `KillSiteMemoryWriterSystem`
  (avoids amplification loop) — both deferred to phase-4. Smoke proof:
  seed 2028 sees ≥1 `died` event with `outcome_kind="predation"` and
  `was_resident_of` set, AND settlement is NOT ABANDONED with ≥1
  living. Generalizable rule: "snapshot context at destroy time, not
  after" — when a system both EMITS an event and DESTROYS the subject
  in the same atomic action, the consumer's required context MUST be
  captured into payload BEFORE destroy commits. Same shape as D068's
  ledger-snapshot-before-destroy rule.
- D071 (BUILT): founding-from-overflow (multi-settlement seam #2).
  Founder-anchored dwell (per Codex): per-emigrant `FoundingCandidate
  (support_ticks, since_tick)` accumulator on ONE emigrant; eligibility
  predicate (alive, has Emigrating, NOT inside any OCCUPIED non-origin
  settlement absorption radius, past depart-tick gate, AND ≥
  `FOUNDING_MIN_COHORT_SIZE - 1` other eligible emigrants within
  Chebyshev-`FOUNDING_CLUSTER_RADIUS`). When `support_ticks` reaches
  `FOUNDING_DWELL_TICKS = 10`, founding fires. Cohort = founder +
  current nearby eligible emigrants at firing tick (late-joiners
  included; not the original dwelling group). Coord = Chebyshev medoid
  of cohort positions (min max-cheb, tiebreak min total-cheb, final
  tiebreak lowest handle); deterministic, integer-only, lands on an
  actual cohort tile. Stockpile=0 at founding (`Hunger` is a deficit;
  sum-of-hungers would reward starvation — Codex catch). NO granary at
  founding (D068 storage protection is construction history, not a
  free spawn reward; future construction system D-decision). Per-
  cohort-member atomic flip: `Emigrating` removed, `ResidentOf
  (new_site)` added, `FoundedBy(new_site, founded_tick)` provenance
  added; stale `AbsorbedFrom` and `FoundingCandidate` removed (preserve
  invariant). Three anti-thrash gates: (1) D070-eligibility exclusion
  (founding can't fire on absorption-eligible emigrants — same-tick
  conflict resolved structurally in both systems); (2) disjoint cohort
  enforcement via local `claimed_emigrants` set per run() with
  highest-`support_ticks`-first ordering; (3) post-founding exclusion
  (the new OCCUPIED settlement immediately excludes nearby remaining
  emigrants via gate 1). Lapse semantics natural: dying candidates
  cleaned by `DestroyEntity`; absorbed candidates cleaned by orphan-
  candidate sweep on the same tick; out-of-cluster candidates cleaned
  by eligibility-predicate failure. **Mutation API extended** with
  `Ref(key)` symbolic-handle resolution in `LinkedAction` —
  `CreateEntity(key="site", ...)` plus `ResidentOf(settlement=
  Ref("site"))` and payload `{"site_id": Ref("site")}` resolved at
  commit by walking dataclass fields and payload (k,v) pairs.
  Generalizable pipeline capability locked under D071 — future systems
  spawning-and-linking in one atomic batch (faction-from-cohort,
  structure-from-builders, summoned-with-binding) inherit this
  without a new D-decision. Naming `Founded_{founder.id}_t{tick}`
  (deterministic). New `FoundingSystem` registered RESOLUTION after
  `AbsorptionSystem`. Smoke shape (Codex): preconditioned 20×20
  worlds, preseed `FoundingCandidate(support_ticks=9)`, step ONCE at
  the input boundary — NOT a 1500-tick natural trajectory which would
  test wandering more than founding. 9 D071 tests in 0.20s call cost
  (well under 15s budget). Generalizable rules locked: (1) `Ref(key)`
  pattern; (2) lapse unit tests FIRST in TDD order for any time-
  dependent eligibility mechanic (per user); (3) when same-phase
  systems have ordering-dependent gates, implement the gate condition
  LOCALLY in both systems rather than relying on phase order (Codex).

**Phase 3 entry criterion (D062 + D063, met)**:
≥2 distinct regimes across 3 seeds AND ≥1 stress signal (STRAINED, MARGINAL, COLLAPSED).
Met (post-D065):
- Seed 2026 → COLLAPSED (0/16 living, 9 emigrant departures over run)
- Seed 2027 → COLLAPSED (0/16 living, 12 emigrant departures over run)
- Seed 2028 → THRIVING (16/16 living, stockpile 39800 at decay equilibrium ~40k)

**Phase 3 exit criterion (from ROADMAP.md, unchanged)**:
A settlement collapses from causes the developers did not script (e.g., ecology shift
cuts off prey → hunger → emigration → depopulation → ruins).

- D072 (BUILT, PASS 1 + PASS 2): raids — first inter-settlement
  ACTION. Four-phase split (PASS 1 lock): ACTION (RaidInitiationSystem
  predicate-driven; atomic raider flip ResidentOf→RaidParticipant via
  single LinkedAction with `CreateEntity(key="cohort")` + `Ref("cohort")`
  in RaidParticipant.cohort field) → RESOLUTION (existing membership-
  settling unchanged; D070/D071/D065/DeathSystem run unmodified) →
  REACTION subpass 0 (CombatSystem; defenders selected FRESH from POST-
  RESOLUTION membership; binary combat lands `wounded` event +
  Vitality(0) + PendingFatalWound(EventRef(), raid_id, attacker_id, T)
  + RaidParticipant(role="defender") in single LinkedAction; structure-
  burn fires D068 deferred `structure_destroyed` via UpdateComponent
  (Structure(integrity=0, status="ruined")) — NOT DestroyEntity, so
  ruined granaries persist as physical evidence) → BOOKKEEPING
  (RaidReturnSystem; surviving raiders flip back to ResidentOf(origin),
  defenders' RaidParticipant cleared, cohort.stage→"concluded";
  KillSiteMemoryWriterSystem placement is the structural lift of D069
  amplification deferral — three phase boundaries between BOOKKEEPING
  write and next-tick INTENT read prevent same-tick loop). Mortality
  PASS 2 lock: combat does NOT call DestroyEntity; next-tick DeathSystem
  detects Vitality<=0, reads `PendingFatalWound.source_event_id`, emits
  `died` with `direct_causes=(source_event_id,)` and
  `cause="raid"` payload. **Single death authority** preserved —
  combat is one more upstream cause of Vitality<=0, structurally
  indistinguishable from predation/starvation at the death pipeline.
  D034 chain preserved across tick boundary via `PendingFatalWound`
  bridge component (NARROW, four fields; wider `Wound` with severity/
  location/healing deferred to future D-decision when non-fatal wounds
  emerge). **Mutation API extended** with `EventRef()` sentinel mirroring
  D071's `Ref(key)` — resolves at LinkedAction commit to int id of
  the just-emitted event. Generalizable pipeline capability locked
  under D072 (first user). Faction primitive folds in: binary
  `is_hostile(world, A, B)` via `SettlementFaction(faction_id,
  hostility_set: frozenset[int])` on settlements. Init-time hostility
  only; no runtime hostility changes (phase-4 diplomacy). NAME
  DISAMBIGUATION: existing creature-side `Faction(id: str)` placeholder
  in components.py kept as-is; D072 settlement-side component is
  `SettlementFaction` (different axis, different concept). Helper
  `structures_by_status(site, status)` ships in `structure_query.py`
  so narrative consumers ("ruins of an old granary") can navigate
  post-burn evidence — locked as part of D072 PASS 2, not deferred.
  No REACTION cascade for first lock (subpass 0 only; mechanism in
  place but unused). 14 D072 tests in 0.89s call cost (lapse 1/2/3/4/
  5a/5a-edge/5b/6/7 + 2 EventRef sanity + structures_by_status helper
  + control smoke + positive 2-tick smoke). Generalizable rules
  locked: (1) single-authority pattern for cross-cutting state
  mutations (death is THE strong invariant; ALL upstream causes funnel
  through one DeathSystem); (2) causal-chain bridge components stay
  narrow until a real wider use emerges; (3) `EventRef()` mutation-
  API extension; (4) narrative-query helper completeness gate for
  status-changing artifacts (status transition ships with a status-
  axis query helper, NOT deferred).

**Phase 3 entry criterion (D062 + D063, met)**:
≥2 distinct regimes across 3 seeds AND ≥1 stress signal (STRAINED, MARGINAL, COLLAPSED).
Met (post-D065):
- Seed 2026 → COLLAPSED (0/16 living, 9 emigrant departures over run)
- Seed 2027 → COLLAPSED (0/16 living, 12 emigrant departures over run)
- Seed 2028 → THRIVING (16/16 living, stockpile 39800 at decay equilibrium ~40k)

**Phase 3 exit criterion (from ROADMAP.md, unchanged)**:
A settlement collapses from causes the developers did not script (e.g., ecology shift
cuts off prey → hunger → emigration → depopulation → ruins).

**Phase 3 sequencing (locked, per Codex)**:
1. D066 roaming-pressure build (SHIPPED 2026-05-01).
2. D067 overharvest reducing local forage regen (SHIPPED 2026-05-01).
3. D068 structures (granary first, walls/workshop later) (SHIPPED 2026-05-01).
4. D069 resident-mortality via predation (SHIPPED 2026-05-01).
5. D070 absorption (multi-settlement seam #1) (SHIPPED 2026-05-01).
6. D071 founding-from-overflow (multi-settlement seam #2) (SHIPPED 2026-05-02).
7. D072 raids (SHIPPED 2026-05-03). PASS 1 + PASS 2 locked + built.
   Faction primitive folded in; KillSiteMemory amplification lift
   structural; D068 burn trigger fires (status="ruined" path).
8. Trade — DEFERRED past phase 3 (Codex). Phase-4 economic work.

**Phase 3 suite cost**: post-D072 build 2026-05-03, suite runs with
HIGH variance: warm samples landed at 2:49, 3:56, 4:05, 4:17, 4:24,
5:19, 5:42, 7:00 across multiple readings (351 tests). Floor remains
2:49 — same as pre-D072 mean. Variance dominated by Windows OS noise
on the three smoke-fixture costs (`test_phase2_reproduction_fires_in
_smoke` setup observed at 51.85s → 121.77s across runs; same code
path). Hard ceiling 8:00 not breached. Audit trigger 4:00 hit on
high-noise runs but not low. D072 itself added 14 tests at 0.89s
call cost — well inside the 15s D072 budget. Mutation-API addition
(`EventRef()` sentinel) introduced ZERO measurable cost AFTER fast-
path restoration: the resolver short-circuits when key_to_handle is
empty AND no EventRef in payload (the common case). One earlier
session iteration hit 4:24-4:53 mean before fast-path; restoring the
guard dropped it to 2:49. **Generalizable lesson**: per-LinkedAction
overhead in a hot path needs ZERO work in the common case, not "tiny
work" — function-call + iteration cost amortizes to seconds across
millions of LinkedActions.

---

*End of CLAUDE.md. Act on it.*