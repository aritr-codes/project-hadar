# ROADMAP — Project Hadar

Phase tracker. Updates as milestones complete or shift. Phases are not strict gates; later phases may begin in stub form earlier.

---

## Phase 0 — Foundation (current)

Goal: bedrock that all later systems sit on without rewrite.

- [x] `VISION.md` written and locked
- [x] `DECISIONS.md` initialized with D001–D010
- [x] `hadar/` package skeleton: `world.py`, `entity.py`, `component.py`, `system.py`, `tick.py`, `command.py`, `rng.py`, `ledger.py`, `mutation.py`, `query.py`, `serialize.py`, `phase.py`, `errors.py`
- [x] Phase pipeline implemented (intent → action → resolution → reaction → bookkeeping → commit)
- [x] Keyed RNG implementation
- [x] Causal DAG ledger with intent/outcome split
- [x] Mutation log
- [x] Generational entity handles + stale detection
- [x] Canonical snapshot serialization + SHA-256 hashing
- [x] System data-contract declaration + registration validation
- [x] `tests/test_determinism.py` — same seed → same hash after N ticks
- [x] `tests/test_phases.py` — same-tick causality (A kills B → C panics same tick) verified
- [ ] Decide reaction-cap audit policy (silent stop vs ledger event)
- [ ] Decide whether to auto-validate component shape on first write
- [ ] Mutation log compaction policy (defer until size becomes a problem)

Exit criteria: empty world with two stub systems can run 1000 ticks deterministically and produce a stable hash. **Met.** 8/8 tests pass.

---

## Phase 1 — Minimum living world

Goal: a world that breathes without the player.

- [x] Terrain grid: square 64×64, 8-neighbor, integer trait composition (humidity / temperature / fertility / terrain_hazard / elevation), deterministic generator, immutable for now
- [x] Biome named-predicate library + UI-only label derivation
- [x] Clock as pure function of tick (year/day/hour/month, season derivation, day/night split)
- [x] Phase-1 integration seam: actor with `Position(x,y)`, terrain as world resource, end-to-end determinism test
- [ ] Weather as world resource (temperature/precipitation drift over season; deferred until a system needs it)
- [x] Creature archetype: Position, Vitality, Hunger, Fatigue, SpeciesId, SpeciesTraits, Senses, Mood, Age, optional Faction
- [x] Species templates (deer, wolf, raven, bear) + spawn helper
- [x] Named species predicates (`is_carnivore`, `is_pack_animal`, etc.) — no species-name switching
- [x] MetabolismSystem (BOOKKEEPING): hunger drift + starvation damage + fatigue recovery
- [x] WanderSystem (ACTION): terrain-aware random walk, traversability gating, fatigue cost, dead creatures don't move
- [x] DeathSystem (RESOLUTION): unified "died" event with cause; creature entity destroyed, corpse entity created
- [x] DecaySystem (BOOKKEEPING): corpse decay → coord-anchored SiteMark
- [x] Phase-1-step-2 smoke test: 20 creatures, deterministic full life cycle, non-flat population trend
- [x] Forage as aggregate `ForagePatch` entities on arable/fertile tiles, deterministic per-tile spawn
- [x] ForageGrowthSystem (BOOKKEEPING): fertility-scaled, season-modulated regrowth (winter slowed)
- [x] Spatial index (`build_index`, `entities_at`) for coord-local queries
- [x] Eating contract: `can_consume`, same-tile default range, live-prey rejection, source-specific depletion
- [x] EatingSystem (ACTION) handles forage grazing + corpse scavenging through the same code path
- [x] `ate` events with rich payload (source_kind, biomass_consumed, nutrition_gained, target_species)
- [x] Phase-1-step-3 forage smoke test: deer with forage outlive deer without forage; forage population stable
- [x] Named perception predicates: `can_perceive` (sight-radius), `is_prey_candidate` (alive + diet)
- [x] Predator hybrid satiation: `Predator(last_successful_feed_tick, satiation_window_ticks)` + `is_sated`
- [x] PursuitTarget component, PredatorSystem (INTENT) with corpse-eating priority
- [x] PursuitMovementSystem (ACTION) with fatigue + hunger cost
- [x] AttackSystem (ACTION) with damage aggregation per D031 (no last-write-wins bug)
- [x] EatingSystem refreshes Predator.last_successful_feed_tick on corpse consumption
- [x] WanderSystem skips pursuers + on-food + frozen-under-pursuit prey
- [x] Multi-seed closed ecology smoke (3 seeds, divergent collapse signatures, deterministic per seed)
- [x] Tuning pass: ~25 kills/seed × 600 ticks; deer crash 80→25; wolves overhunt then collapse; 3 distinct quadrants for last-wolf-standing
- [x] Causal chain wired (D034): `died.direct_causes` references same-tick `wounded` events; `died.actor` is the killer
- [x] Causal chain integrity tests (corpse → death → wounded → killer walkable; no chain when no predation)
- [x] Witness layer (D035): `WitnessLog` per observer with `WitnessRecord(event_id, observed_at_tick, confidence, observed_aspects)`. Index-not-mirror.
- [x] PerceptionSystem (BOOKKEEPING): writes witness for `died`/`wounded` only; distance-gated aspects (full at d=0, ACTOR_KIND only at d≤sight/2, LOCATION only at d>sight/2)
- [x] `narrate_witnessed_event` helper: respects observed_aspects mask for narration
- [x] Witness pruning by lowest-confidence
- [ ] Belief layer (D036 reserved): observer-relative interpretation, attribution_override
- [ ] Testimony layer (D037 reserved): second-hand accounts → Belief, not Witness
- [ ] Soil enrichment: SiteMarks → fertility uplift (closes ecology loop)
- [ ] Weather as world resource (temperature/precipitation drift over season)
- [ ] Terminal renderer reading snapshot only (never world directly)

Exit criteria: 200 creatures across 3 biomes survive/die/migrate over a simulated year. Population dynamics legible. Replay deterministic.

---

## Phase 2 — Memory and generational ecology  **CLOSED**

Goal: populations persist (or fail to persist) through reproduction, predation memory, and ecology, on a foundation of phase-1 closed ecology + witness infrastructure.

- [x] Reproduction + lineage (D043–D046: SpawnSystem, ReproductiveState, lineage ledger-derived per D041, "born" events)
- [x] Nonlethal encounter / escape survival (D053: limping vitality threshold, escape outcome vocabulary)
- [x] Predator kill-site memory (D040, D048–D051: KillSiteMemory + KillSiteMemoryWriterSystem + MemorySearchMovementSystem + conspecific crowding)
- [x] D026 promotion: spatial index is a phase-cached resource
- [x] Reaction-cap audit policy (D042)
- [x] Pack ecology: pack-share kill (D055), outcome vocabulary unification (D056), pursuit-lock threshold (D057), hearing-radius kill broadcast (D058), remote pack provisioning (D059), pup KillSiteMemory inheritance (D060)
- [x] Hunger-aware satiation gate (D054)
- [x] Wolf metabolic recalibration + classifier rewrite + D039 clarification (D061)

Exit criterion (D039, clarified per D061):

> *≥2 of 3 seeds produce distinct ecological regimes (COEXISTENCE / MARGINAL / EXTINCTION), at least one with surviving predators. Predator pressure no longer ONLY causes collapse.*

**Met.** Smoke 1500 ticks across seeds 2026/2027/2028:
- 2026 → COEXISTENCE: wolves sustained 12-16 for ~1000 ticks, vestigial floor of 2 sustained to end; deer 65%
- 2027 → MARGINAL: lone-wolf holdout 700 ticks; deer 123%
- 2028 → EXTINCTION: wolves overhunt and die; deer 104%

Generalizable rule (recorded in D061): single-axis classifiers are always provisional. New species axis → classifier must be updated.

**OUT OF SCOPE (deferred to later phases)**: Belief (D036), Testimony (D037), Soil enrichment polish, Weather as resource, ExperienceMemory prey-side (D052 reserved seam).

---

## Phase 3 — Settlement and economy  **CLOSED**

Goal: collective behavior with material consequence.

Entry lock: **D062** — settlement-as-site-entity + relation-derived population (hybrid). Population is never stored as aggregate truth; structures and stockpiles are coord-anchored child entities pointing at the site.

### Entry shape (D062 + D063)

- [x] `SettlementSite` entity (lifecycle/identity/coord) + `ResidentOf`/`PartOfSettlement` relations (D062)
- [x] `settlement_query.py` named helpers: `resident_population`, `present_population`, `mouths_to_feed`, `labor_force`, `defenders` (D062)
- [x] Structures and stockpiles as coord-anchored child entities (no `Settlement.structures` field) (D062)
- [x] Phase-3 collapse taxonomy: own regime labels (THRIVING / STRAINED / MARGINAL / COLLAPSED), not inherited from phase-2 (D063, per D061 generalizable rule)
- [x] `SettlementSubsistenceSystem` (ACTION) — harvest local forage → stockpile → ration to mouths → lifecycle transition on full depopulation (D062)
- [x] `StockpileDecaySystem` (BOOKKEEPING) — bounding/hygiene; phase-ordered after rationing (D064)

### Stress + cross-system feedback (D065 → D068)

- [x] `SettlementStressAccumulatorSystem` (BOOKKEEPING) + `SettlementEmigrationSystem` (RESOLUTION) — asymmetric drift INC=100/DEC=50, 33% stressed-tick threshold, EMIGRATION_DISCHARGE prevents post-threshold spam (D065)
- [x] Roaming-pressure: residents stationary + rationed, emigrants wander and self-feed via existing ecology (D066). Single-settlement-firing; `AbsorbedFrom` reserved metadata.
- [x] Overharvest as path-dependent forage damage: per-patch `pressure_debt` accumulator + `ForageDamage(severity)` write at 50%-of-max-biomass crossing; growth multiplied by `(SEVERITY_CAP - severity)/SEVERITY_CAP`; linear recovery, no permanent floor (D067)
- [x] Structures as entities: marker (`Structure(kind, integrity, status)`) + capability composition (`GranaryStorage`); protected/exposed stockpile split via `total_granary_capacity()` named helper; differential decay rates; burn-event seam (`structure_destroyed`) wired (D068)

### Mortality + multi-settlement substrate (D069 → D071)

- [x] Resident-mortality via predation: reuse existing `died` event, payload extension `was_resident_of` captured in `DeathSystem` BEFORE `DestroyEntity` commits; `was_resident_of` named helper (D069)
- [x] Absorption (multi-settlement seam #1): atomic flip `Emigrating` → `ResidentOf(destination)` + `AbsorbedFrom` provenance + `absorbed` event in one LinkedAction; spatial firewall test gates substrate cleanliness; named seeds with explicit outcomes (absorption / founding-deferred / no-overlap control) (D070)
- [x] Founding-from-overflow (multi-settlement seam #2): founder-anchored `FoundingCandidate(support_ticks, since_tick)` accumulator + Chebyshev-radius cohort gate; `FOUNDING_DWELL_TICKS=10`; cohort = founder + currently-eligible neighbors; Chebyshev medoid coord; per-cohort-member atomic flip with `FoundedBy` provenance; three anti-thrash gates (D070-eligibility exclusion, disjoint-cohort claim set, post-founding exclusion) (D071)
- [x] Mutation-API extension: `Ref(key)` symbolic-handle resolution in `LinkedAction` — `CreateEntity(key="site", …)` + `ResidentOf(settlement=Ref("site"))` resolved at commit (generalizable pipeline capability locked under D071) (D071)

### Inter-settlement action (D072)

- [x] Raids — first inter-settlement ACTION. Four-phase split: ACTION (RaidInitiationSystem; predicate-driven; atomic raider flip via `Ref("cohort")`) → RESOLUTION (membership-settling unchanged) → REACTION subpass 0 (CombatSystem; defenders selected FRESH from POST-RESOLUTION membership; `wounded` event + `PendingFatalWound` bridge; structure-burn fires D068 deferred `structure_destroyed` via `UpdateComponent(Structure(integrity=0, status="ruined"))`, ruined granaries persist as physical evidence) → BOOKKEEPING (RaidReturnSystem; survivors flip back; KillSiteMemoryWriterSystem placement structurally lifts D069 amplification deferral) (D072)
- [x] Mortality PASS 2: combat does NOT call `DestroyEntity`; next-tick `DeathSystem` reads `PendingFatalWound.source_event_id`, emits `died` with `direct_causes=(source_event_id,)` + `cause="raid"`. **Single death authority preserved** — combat is one more upstream cause of `Vitality<=0`, structurally indistinguishable from predation/starvation at the death pipeline. (D072)
- [x] Mutation-API extension: `EventRef()` sentinel (mirrors `Ref(key)`) — resolves at LinkedAction commit to int id of the just-emitted event. Generalizable pipeline capability locked under D072. (D072)
- [x] Faction primitive: binary `is_hostile(world, A, B)` via `SettlementFaction(faction_id, hostility_set: frozenset[int])`. Init-time hostility only; runtime hostility shifts deferred to phase-4 diplomacy. NAME DISAMBIGUATION: existing creature-side `Faction(id: str)` placeholder kept as-is. (D072)
- [x] Narrative-query helper: `structures_by_status(site, status)` ships in `structure_query.py` so consumers can navigate post-burn evidence ("ruins of an old granary"). Locked as part of D072 PASS 2. (D072)
- [x] D068 `fire_loss_fraction` wired into D072 burn: same-LinkedAction debit of protected slice; multi-granary apportionment deferred. (2026-05-03)
- [x] Q3-b integration smoke: real RESOLUTION-driven emigration during raid REACTION same tick; emigrant defender excluded by belt-and-suspenders (Emigrating-skip + ResidentOf-removal). Both protection layers load-bearing. (2026-05-03)

### Phase-3 exit harness + verdict (2026-05-03)

- [x] `tools/run_exit_criterion.py` — three named scenarios (ECO_PRESSURE seed=3001, RAID_PRESSURE seed=3002, COMBINED seed=3003); two-layer classifier (Layer-1 strict DAG depth via `direct_causes`, Layer-2 domain breadth in site-activity window).
- [x] Slow-tier marker discipline (Pruning Option A): `pytest.mark.slow` registered + default-excluded; four phase-exit smokes marked with per-file rationale + pointer to CLAUDE.md "Slow-Tier Smoke Tests" rule. Default 50s + slow 3:40 isolation = ~4:30 combined vs pre-pruning 14:13 monolithic.
- [x] Three orthogonal evidence layers green: default suite 333/333 + slow tier 20/20 + harness with per-settlement reasoning citing locked D-decisions.

### Phase 3 exit criterion (verbatim from HANDOFF 2026-05-03)

> *A settlement collapses from causes the developers did not script (e.g., ecology shift cuts off prey → hunger → emigration → depopulation → ruins).*

**Met. 2 of 3 named seeds produced EMERGENT collapse, exit criterion MET.** Verdict cleared after fixing two harness bugs (unicode `≥` crash, `initial_residents=0` artifact forcing permanent COLLAPSED regime).

- ECO_PRESSURE / HAMLET_A → **EMERGENT** (chain_depth=1, 8 domains; DEATH_PREDATION + died-wounded chain via wolf attacks reaching residents).
- RAID_PRESSURE / HAMLET → **EMERGENT** (chain_depth=1, 5 domains; DEATH_RAID + 5 D072 wounded-driven defender deaths).
- RAID_PRESSURE / STRONGHOLD → ENGINEERED (chain_depth=0; forward camp at (31, 25) starves outside `DEFAULT_PRESENT_RADIUS=4` from site at (5, 5) — honest emergent observation about supply-line gap, but the chain isn't represented in the engine's `direct_causes` links).
- COMBINED / REDSTONE + GREYHOLD → NO_COLLAPSE (both OCCUPIED at tick 2000; wolves preferred deer over stationary residents under D066 skip rule).

### Phase 3 closing note (Codex phase-boundary verdict)

Two caveats Codex locked at phase boundary, with two corresponding entry gates for phase 4:

1. **`chain_depth=1` caveat.** Maximum harness chain depth reachable in the current engine is 1 (`died` → `wounded`). `wounded.direct_causes` does NOT point at `raid_initiated`; starvation `died` events have empty `direct_causes`. Threshold lowered from spec's `>= 2` to `>= 1`, with engine limitation documented in harness docstring as "ENGINE-LIMIT NOTE." The honest classifier reports chain_depth=0 / ENGINEERED for STRONGHOLD even though a real chain (forward-camp → starvation → emigration → abandonment) is happening, because that chain isn't represented in `direct_causes` links. Right response: fix engine's causality wiring, not lenify the classifier.

2. **`present_population` semantics caveat.** STRONGHOLD's collapse exposed that "present" via `DEFAULT_PRESENT_RADIUS=4` is a single-settlement assumption baked into the named-helper layer. Any system that introduces off-site settlement activity (foraging expeditions, trade caravans, multi-tile work parties) needs a clean answer to "where is each resident *right now*, and which settlement is responsible for rationing them" before it ships, not after.

These two caveats correspond to the two phase-4 entry gates below.

---

## Phase 4 — TBD (entry gates locked, milestones pending scope consult)

Goal: TBD — pending phase-4 scope consult with the human + Codex.

Phase 3 closed with two structural caveats that Codex named as **non-negotiable entry gates** for phase 4. No phase-4 system that touches either axis ships before its corresponding gate is resolved. Both gates are infrastructure work, not feature work — they make the next layer of features expressible without rewriting the layer below.

### Entry gate 1 — `present_population` semantics resolution

**Trigger:** any phase-4 system that introduces off-site settlement activity — foraging expeditions, trade caravans, multi-tile work parties, supply lines, scouting, or any mechanic that lets a `ResidentOf(site)` creature operate meaningfully outside `DEFAULT_PRESENT_RADIUS=4` of the site.

**Why this gate exists:** STRONGHOLD's harness collapse (RAID_PRESSURE, 2026-05-03) demonstrated that the current `present_population` helper assumes a single-settlement, residents-stay-near-home model. Forward-deploying A's residents at (31, 25) — 30 tiles from A's site at (5, 5) — put them outside the rationing zone; `SettlementSubsistenceSystem` couldn't ration them, they starved, and A abandoned. This was honest emergent behavior of the model, but it also revealed that the named-helper contract for "present" is too narrow to support any future system that legitimately moves residents off-site for a duration.

**What "resolved" means (locked at phase boundary):** every off-site-activity system has a clean, named-helper-driven answer to:
- Where is each resident *right now*?
- Which settlement is responsible for rationing them this tick?
- What's the failure mode when those answers diverge (e.g., absent caravan starves vs is rationed remotely vs carries its own provisions)?

The shape of the resolution (radius adjustment, per-resident `Stationed`/`Detached` component, per-system override, supply-line entity) is open. The decision must be a D-decision before any phase-4 off-site system ships.

**Affected systems (any one triggers the gate):** supply lines, trade caravans, foraging expeditions, multi-settlement work parties, raiding parties that pre-stage outside the home settlement, scouting/exploration, hunting expeditions.

### Entry gate 2 — engine causality pass

**Trigger:** any phase-4 system that **reads causality as ground truth** — witness layer (D035 expansion), rumor (D036 reserved), faction memory, testimony (D037 reserved), scrying, lineage-aware narrative queries, or any classifier that walks `direct_causes` to attribute outcomes.

**Why this gate exists:** the phase-3 exit harness exposed `direct_causes` as sparse. Maximum chain depth via existing wiring is 1. `wounded.direct_causes` does not point at `raid_initiated` (CombatSystem doesn't wire it), nor at `attack` (AttackSystem doesn't either), and starvation `died` events have empty `direct_causes`. `settlement_abandoned` has no link to the resident-died events that drove the collapse. The phase-3 harness was honest about this — it reports chain_depth=0 / ENGINEERED for STRONGHOLD rather than fabricating a chain — but any system that **reads** the DAG as if it were complete will draw the wrong conclusions for phase-4 narrative work.

**What "resolved" means (locked at phase boundary):** a single-session pass that wires `direct_causes` across the existing emit sites:
- `CombatSystem.run`: `wounded.direct_causes = (raid_initiated_id,)`
- `AttackSystem`: `wounded.direct_causes = (attack_id,)` (may be identity-equivalent depending on emit shape — to be checked)
- `SettlementSubsistenceSystem._maybe_abandon`: `settlement_abandoned.direct_causes` links to most-recent resident-died events in the same site-window
- `DeathSystem` starvation path: link to a "Hunger maxed" sentinel event if introduced (open question)

After the pass: the harness re-runs at `chain_depth >= 2` threshold; verify 2 of 3 seeds still pass at the stricter threshold (or revise scenarios). The pass also lets future witness/rumor/scrying systems read the DAG as ground truth without independently verifying that each link is wired.

**Affected systems (any one triggers the gate):** witness layer expansion (currently writes for `died`/`wounded` only — phase-4 expansion), Belief (D036 reserved), Testimony (D037 reserved), faction memory, rumor propagation, scrying, lineage-aware narrative queries, any new classifier walking `direct_causes`.

### Phase 4 milestones

[TBD — pending scope consult]

The two entry gates above are non-negotiable. Milestone selection (construction system, trade primitive, ruin-decay, faction reputation, supply lines, witness expansion, narrative scaffolding, …) happens in a follow-up Codex consult with the human, after the gates are addressed. **Player entity is NOT a phase-4 candidate** — locked to phase 5+ entry gate (see Phase 5+ section below).

### Phase 4 exit criterion

**Locked 2026-05-04 as D076 (Codex pass A + A.5)**, BEFORE milestone selection per the generalizable rule "exit criteria are locked before milestones, not derived from them."

> *In at least 2 of 3 named economic-depth seeds, a settlement that is not locally doomed at scenario start must collapse or abandon because an inter-settlement economic dependency fails, and the ledger walk from that terminal event must cross a dedicated cross-settlement economic entity (which is NOT a `Shipment`) before reaching the upstream cause. The walk must reach `chain_depth >= 4` (four causal hops back from the terminal event), cross at least two settlement ids, and not reduce to direct raid/death/burn causality.*

**Five-role walk** (depth = hop count, not label count; one event may satisfy two roles but counts as one hop): (i) terminal settlement failure → (ii) local deprivation / viability failure → (iii) unmet inbound economic dependency → (iv) standing cross-settlement dependency entity event → (v) upstream economic cause in another settlement.

**"Not locally doomed at scenario start"**: `settlement_regime(initial_population, initial_stockpile) in {THRIVING, STRAINED}` plus exclusion `no terminal local collapse condition true at tick 0`. `MARGINAL` excluded to prevent re-testing phase-3 subsistence under a phase-4 label.

**Substrate prerequisite (entailed, not the criterion itself)**: a standing cross-settlement economic dependency primitive (Codex named `SupplyDependency` as the minimum). `Shipment` (D074) does NOT qualify as the standing entity — it is a delivery event made physical, not a persistent relationship. Pass B (in flight) names the v1 shipping shape of the primitive.

**Causality wiring dependencies**: economic-flow causality on the standing dependency entity; downstream deprivation bridge (`PendingStarvationDeath` D075 sufficient only if its cause points back to the failed economic inflow); emigration-causality lift required if any seed collapses through pure emigration (sequencing decided in Pass B); harness path filter rejecting raid-only walks.

See DECISIONS.md D076 for the full lock including re-open triggers (substrate-prerequisite revision, depth threshold revision, predicate weakening, `Shipment`-or-raid path admission).

---

## Phase 5+ — Migration off the terminal + player entry

Out of scope until phases 0–4 are stable. Targets: pixel-art renderer, real-time tick scheduler, content authoring tools.

### Phase 5+ entry gate — player entity introduction (locked 2026-05-04)

> *Player entry requires Gate 1 full component, witness/rumor layer, and faction-memory operational. Earliest phase 5.*

**Why this gate exists:** the "player is not privileged" architectural pillar (CLAUDE.md, locked phase 1) requires that the player be modeled as an actor under the same rules as NPCs wherever feasible. Three substrate prerequisites have to be operational before that is even possible without exception code paths:

1. **Gate 1 full D-decision** (currently PARTIAL — invariant only). A player traveling between settlements is a `ResidentOf(site)` creature legitimately operating off-site. With Gate 1 partial, the invariant `assert_no_undetached_resident_off_site` blocks this. Without the full component (a `DetachedFrom` marker or equivalent), modeling player movement requires either suspending the invariant for player-only entities (a player-exception path) or restricting the player to never leaving a settlement (not a meaningful player).

2. **Witness/rumor layer operational.** Without observer-relative knowledge propagation (D035 expansion + D036/D037 reserved seams), the player has no legible world to navigate — only a world they can omnisciently inspect, which collapses to a debug console. The reference-by-handle systems Gate 2 unblocks (witness expansion, rumor, faction memory, scrying) are themselves phase-4 candidates; player entry sits structurally downstream.

3. **Faction memory operational.** The faction primitive (`SettlementFaction`, `is_hostile`) shipped with D072 is init-time only; runtime hostility shifts are deferred. A player whose actions don't shift faction state isn't acting on the world; they're observing it. Faction memory (reputation/diplomacy/trade-history-driven hostility shifts) must be operational before the player has a place to act.

**What "resolved" means:** all three prerequisites SHIPPED + GREEN (their corresponding D-decisions LOCKED + smoke-proven) before any player-related D-decision is opened. Earliest possible phase 5; may slip later if any prerequisite slips.

**Re-open trigger:** if a future phase-4 milestone makes one of the three prerequisites unnecessary by structural change (e.g., a different solution to off-site activity that doesn't need Gate 1 at all), this gate is revisited as its own D-decision. Do not relitigate via session-level decision.
