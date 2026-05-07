# D084 SPEC DRAFT v1.4 — Construction / repair v1 (granary repair, in-place, site-anchored)

> **Status**: DRAFT v1.4 — pre-Codex spec-pass. NO IMPLEMENTATION YET.
>
> **v1.4 changes vs v1.3** (Codex spec-pass-v1.3 verdict: AMEND):
> - **Amendment v1.4-1 (BLOCKER 1 fix)**: `RepairSystem.reads` declared honestly. v1.3 narrative reads list was `{Structure, GranaryStorage, Stockpile, PartOfSettlement, RepairProgress}` but RepairSystem calls `labor_force(world, site)` which transitively dereferences `ResidentOf` (via `resident_population`), `Vitality` + `Hunger` (via `mouths_to_feed`), and `SpeciesTraits` + `Age` (via `labor_force` directly). Per D082 closeout reads-contract discipline, transitive component reads MUST be declared in `reads`. v1.4 adds: `ResidentOf`, `Vitality`, `Hunger`, `SpeciesTraits`, `Age`. NEW §5.5.1 ships explicit System contract block. Tests #37–#44 (§10.8) extended with reads-list assertion (#38a NEW). Gate 1 cleanliness preserved — these additions are helper-transitive, NOT a Gate-1 expansion. `present_population`, `settlement_query` types beyond named helpers, off-site movement: still excluded.
> - **Amendment v1.4-2 (BLOCKER 2 fix)**: D084-L trigger BOOKKEEPING/two-phase fallback parenthetical removed. v1.3 wording said "any phase other than REACTION (and BOOKKEEPING for the two-phase split fallback)" — that contradicts the v1.1+v1.3 lock of single RepairSystem in `Phase.REACTION` with no split system. v1.4 D084-L: any RepairSystem phase other than `Phase.REACTION` re-opens D084. Future BOOKKEEPING/split designs require new D-decision or re-spec, not a silent trigger carveout.
> - **Amendment v1.4-3 (Codex spec-pass-v1.4 doc-contract fix)**: Scope IN #7 rewritten. v1.4 baseline said "Repair never references `present_population`, `settlement_query` in any new module, or any off-site state" — contradicted v1.4-1's explicit `from .settlement_query import labor_force` and the `D084-G` trigger language allowing `labor_force` through. v1.4-3 aligns Scope IN #7 with the actual contract: never `present_population`; only the named helper `labor_force` from `settlement_query`; no other `settlement_query` helpers/types; no off-site state or movement; invariant preserved.
>
> **v1.3 changes vs v1.2** (Codex review-pass-B GO + watch items):
> - **Amendment v1.3-1**: initial RepairProgress record shape pinned to **Shape S1 (drain-on-start)**. v1.2 §5.8 implementation sketch was ambiguous on whether start-tick drains MATERIAL_COST. v1.2 tests #26a/#26b/#26c implicitly assumed Shape S1 (drain-on-start). v1.3 makes it explicit: §5.8.1 NEW locks initial values `accumulated_labor=0`, `materials_invested=MATERIAL_COST_PER_INTEGRITY_TICK`, `started_tick=ctx.tick`, `last_accrual_tick=ctx.tick`, plus three commit commands (AddComponent + UpdateComponent Stockpile drain + EmitEvent). Appendix C extended with initial-values lock. `accumulated_labor=0` at start IS the structural completion-timing guarantee (regardless of labor_count, start cannot reach REPAIR_COMPLETION_THRESHOLD). Q12c sub-question (ii) extended to explicitly challenge S1 vs S2.
> - **Amendment v1.3-2**: Appendix E NEW — Implementation watchlist. CombatSystem.writes contract-vs-runtime mismatch promoted from Q12a side-note to a tracked watch item. Plus 7 other watchpoints for impl session: accumulated_labor=0-at-start preservation, drain-on-start preservation, completion-eligibility-via-world-read, singleton via isinstance, subpass-self-gate-as-first-line, D079 verdict preservation, AST guards against coupling.
> - **Amendment v1.3-3**: Codex prompt Q12c reorganized into sub-questions (i) completion-timing, (ii) initial RepairProgress shape S1 vs S2, (iii) edge case (insufficient post-fire-loss Stockpile blocks start).
>
> **v1.2 changes vs v1.1** (Codex review-pass-B blockers, preserved):
> - **Amendment v1.2-1 (BLOCKER 1 fix)**: REACTION Stockpile-writer claim corrected. v1.1 said "REACTION is the only phase with no existing Stockpile writer." False. `CombatSystem._maybe_burn_structure` (`hadar/sim/raid_system.py:441-458`) emits `UpdateComponent(sp_handle, replace(sp, quantity=sp.quantity - loss))` for granary fire-loss in REACTION subpass 0. Therefore REACTION already has a Stockpile writer. v1.2 reframes the discharge: REACTION is acceptable because the two Stockpile writers are subpass-disjoint (CombatSystem subpass 0 fire-loss debit; RepairSystem subpass 1 repair-drain debit). Subpass 1 reads post-subpass-0 committed Stockpile → repair drain applies AFTER fire loss. §5.1, §5.2, §5.4, §6 rewritten.
> - **Amendment v1.2-2 (BLOCKER 2 fix)**: completion-timing rule locked. v1.1 left open whether a freshly-added `RepairProgress` could hit `REPAIR_COMPLETION_THRESHOLD` in the same subpass-1 run that added it (e.g., huge labor cohort + low threshold + same-tick burn → start → complete). v1.2 locks: **completion requires PRE-EXISTING RepairProgress at REACTION subpass-1 phase-start snapshot**. RepairProgress added by THIS subpass-1 run is NOT eligible for completion in the same run. Earliest `structure_repaired` event is tick T+1, where T is the burn-then-start tick. Test #20b preserved structurally; new tests #62a + #62b + #62c added under §10.14. §5.8 NEW.
> - **Amendment v1.2-3 (BLOCKER 3 fix)**: stale references purged. "RepairCompletionSystem" / "RepairLaborAccrualSystem" / "register RepairSystem in REACTION subpass 1" wording removed. Single RepairSystem registered into `Phase.REACTION` with subpass-1 self-gate is the only locked shape.
> - **Amendment v1.2-4**: new re-open triggers D084-W (Stockpile-writer-misclaim drift) + D084-X (same-tick completion-from-fresh-RepairProgress drift).
> - **Amendment v1.2-5**: Codex consult prompt §12 extended with Q12 (Stockpile contention + completion timing). Q1 reframed for subpass-disjointness on Stockpile (analog of Structure case).
>
> **v1.1 changes vs v1** (Codex review-pass-A blocker, preserved):
> - **Amendment v1.1-1**: phase placement reframed. v1 spoke of "REACTION subpass 1" as if subpass were a scheduler registration target. The actual engine contract (`hadar/tick.py` `_run_reaction_phase`) runs every REACTION system on every subpass; systems self-gate via `if ctx.subpass != N: return []`. v1.1 fixes the contract surface and locks RepairSystem self-gating on `subpass == 1`. CombatSystem self-gates on `subpass == 0` (existing, raid_system.py:266).
> - **Amendment v1.1-2**: same-tick burn/repair policy locked. v1's Test #17 claim ("same-tick RepairSystem does NOT write that granary because phase-start status is intact") was false under subpass semantics — subpass 1 reads the committed post-subpass-0 ruined state. v1.1 locks **Policy A**: same-tick repair start after burn is INTENDED behavior. Combat burns at subpass 0; RepairSystem at subpass 1 of the same tick reads ruined-state and adds RepairProgress with `started_tick = ctx.tick`. Narrative artifact ("started rebuilding the same tick the smoke cleared") accepted as v1 scope.
> - **Amendment v1.1-3**: subpass-discipline tests added (§10.3 rewritten + §10.13 new). RepairSystem must emit `[]` on subpass != 1 and must not cause `reaction_cap_hit` via repeated emissions across subpasses 2..MAX-1.
> - **Amendment v1.1-4**: new re-open trigger D084-U for subpass-discipline drift.
> - **Amendment v1.1-5**: Codex consult prompt section 12 extended with subpass-architecture question (Q11) and updated API-surface paste covering `TickScheduler._run_reaction_phase`, `SystemContext.subpass` property, and `CombatSystem.run` subpass guard.
>
> **Source / sequence**: D084 lifts construction/repair as the producer/mutator
> follow-on to D068 (granary structure shape) + D072 (raid burn → status="ruined"
> + `structure_destroyed` event). D084 closes the inverse leg: residents of a
> site with a ruined granary spend labor + stockpile materials over time to
> rebuild it, flipping `status="ruined"` → `status="intact"` on completion.
>
> **Direction**: GO from scope-consult-pass-5. NO-GO from Codex review pass A
> until the granary capacity/status hazard is resolved in spec.
>
> **Capacity/status hazard resolution (Codex review verdict, locked)**:
> **Option A** chosen. `Structure.status` value set stays `{"intact", "damaged",
> "ruined"}` exactly as locked by D068. NO new "under_repair" status. Repair
> progress lives in a NEW narrow component `RepairProgress` on the Structure
> entity. While repair is in progress, the granary's `Structure.status` remains
> `"ruined"` — therefore `granaries_for_settlement(world, site)`,
> `total_granary_capacity(world, site)`, and `effective_storage_protection
> (world, site)` continue to exclude it from capacity. Stockpile protection
> only re-engages when D084's `RepairSystem` (subpass-1 self-gated) flips
> `Structure.status` to `"intact"` AND removes `RepairProgress` in one
> atomic LinkedAction at completion.
> Rationale: avoids rewriting D068 capacity helper contract or its 8 unit
> tests, avoids rewriting D072 burn-pipeline expectations, keeps capacity
> binary (0 or full) which is the load-bearing invariant the D079 baseline
> implicitly depends on.

---

## 1. Decision summary

Ship Construction / repair v1 as the smallest seam that lifts D068 ruined
granaries into rebuilt structures.

- **Scope**: ruined-granary repair only. In-place. Site-anchored. Resident
  labor + generic Stockpile materials.
- **Output medium**: `Structure(status="intact", integrity=full)` flip on
  completion + `RepairProgress` lifecycle on the structure entity.
- **Substrate**: D068 `Structure` + `GranaryStorage`, D062 `Stockpile`,
  `PartOfSettlement`, plus the `labor_force()` named helper from
  `settlement_query`. Helper-transitive component reads (`ResidentOf`,
  `Vitality`, `Hunger`, `SpeciesTraits`, `Age`) are declared honestly in
  `RepairSystem.reads` per D082 closeout discipline (v1.4 amendment
  v1.4-1, see §5.5.1). NO new resource kind. NO off-site movement.
  NO Gate-1 dependency (no `present_population`, no off-site activity).
- **Phase placement**: `Phase.REACTION`, self-gated to `ctx.subpass == 1`. RepairSystem returns `[]` on every other subpass. CombatSystem (existing) self-gates `ctx.subpass == 0`. REACTION already has Stockpile writers (CombatSystem fire-loss debit at subpass 0; v1.2 amendment v1.2-1) — D074 same-phase-write rule is discharged by **subpass-disjointness**, NOT by absence of other Stockpile writers in the phase. INTENT/ACTION/RESOLUTION/BOOKKEEPING are unavailable: each has an existing Stockpile writer with no subpass discipline available (single-pass phases). Subpass self-gating is the engine-correct shape — NOT scheduler-level subpass registration. See §5.
- **Same-tick burn/repair policy (locked)**: **Policy A** — same-tick repair start after burn is intended behavior. CombatSystem burns intact→ruined at subpass 0 (committed at subpass-0 end). RepairSystem at subpass 1 reads the committed ruined-state and adds `RepairProgress(started_tick=ctx.tick)`. Both `structure_destroyed` (subpass 0) and `structure_repair_started` (subpass 1) appear in the same tick's ledger; ordering is honest. See §5.6.
- **Same-tick fire-loss → repair-drain ordering (locked, v1.2 amendment v1.2-1)**: CombatSystem subpass 0 debits Stockpile by `fire_loss = (protected_slice * granary.fire_loss_fraction) // 10000` when a granary burns. Subpass 0 commits. RepairSystem subpass 1 reads the post-fire-loss Stockpile and applies its own `MATERIAL_COST_PER_INTEGRITY_TICK` debit. If post-fire-loss Stockpile < `MATERIAL_COST_PER_INTEGRITY_TICK`, repair start/accrual is blocked that tick (see §6 + §10.4). See §5.4.
- **Completion-timing rule (locked, v1.2 amendment v1.2-2)**: completion requires **PRE-EXISTING `RepairProgress` at REACTION subpass-1 phase-start snapshot**. A `RepairProgress` added by THIS subpass-1 run is NOT eligible for completion in the same run. Earliest `structure_repaired` event for a granary is the tick AFTER `RepairProgress` was added. See §5.8.
- **Living-world payoff**: physical history. A settlement that survived a
  raid spends in-game weeks rebuilding the granary it lost. Ruins → rebuilt
  → ruined again across long-running seeds. VISION pillar 6 ("history leaves
  physical marks on ruins, roads, borders, and memory") promoted from
  reserved D068 lifecycle seam to operational mechanic.

This is a PRODUCER milestone. It deliberately breaks the consumer-only
D080 → D081 → D082 → D083 chain and accepts D079 verdict-drift risk as
part of v1 scope.

---

## 2. Existing surfaces (real code, pasted)

### 2.1 Components — `hadar/sim/settlement.py`

```python
@dataclass(frozen=True, slots=True)
class Structure:
    """D068 marker for an entity that is a settlement structure.
    `status` is "intact" | "damaged" | "ruined". Phase-3 first lock only
    uses "intact" — the burn-event handler's seam writes "ruined" but no
    system emits the event yet (fire mechanic is phase-4)."""
    kind: str           # "granary" in D068 first lock
    integrity: int      # 0..10000
    status: str         # locked enum: "intact" | "damaged" | "ruined"

@dataclass(frozen=True, slots=True)
class GranaryStorage:
    """D068 capability component: granary-specific decay-protection math."""
    capacity: int
    protected_decay_per_thousand: int
    exposed_decay_per_thousand: int
    fire_loss_fraction: int

@dataclass(frozen=True, slots=True)
class Stockpile:
    """Material reserve held by a settlement (D062)."""
    resource_kind: str   # "forage" in phase-3 entry
    quantity: int

@dataclass(frozen=True, slots=True)
class PartOfSettlement:
    """Relation: this entity (stockpile, structure) belongs to a site (D062)."""
    settlement: EntityHandle

@dataclass(frozen=True, slots=True)
class ResidentOf:
    """Relation: this creature lives at the named settlement site (D062)."""
    settlement: EntityHandle

class SettlementStatus(str, Enum):
    OCCUPIED = "occupied"
    ABANDONED = "abandoned"
    RUINED = "ruined"

@dataclass(frozen=True, slots=True)
class SettlementLifecycle:
    status: SettlementStatus
    since_tick: int
    caused_by_event: int
```

### 2.2 Helpers — `hadar/sim/structure_query.py`

```python
def structures_for_settlement(world: World, site: EntityHandle) -> list[EntityHandle]:
    """All Structure entities with PartOfSettlement(site). Sorted (handle.id, generation)."""

def granaries_for_settlement(world: World, site: EntityHandle) -> list[EntityHandle]:
    """Subset of structures_for_settlement filtered to kind=='granary'
    AND status != 'ruined'. Ruined granaries don't contribute capacity
    (their integrity is gone)."""

def structures_by_status(world: World, site: EntityHandle, status: str) -> list[EntityHandle]:
    """Subset of structures_for_settlement filtered by Structure.status (D072 PASS 2)."""

def total_granary_capacity(world: World, site: EntityHandle) -> int:
    """Sum of capacity across non-ruined granaries for this site. 0 if none."""

def effective_storage_protection(world: World, site: EntityHandle) -> tuple[int, int]:
    """Return (protected, exposed) portions of this site's stockpile.
    protected = min(stockpile.quantity, total_granary_capacity).
    exposed   = max(0, stockpile.quantity - total_granary_capacity)."""
```

### 2.3 Helpers — `hadar/sim/settlement_query.py`

```python
def resident_population(world, site) -> list[EntityHandle]:
    """All alive creatures with ResidentOf(site). Sorted handle list."""

def present_population(world, site, *, radius=DEFAULT_PRESENT_RADIUS) -> list[EntityHandle]:
    """Alive residents currently within Chebyshev radius of the site's coord.
    For phase-3 entry, residents are stationary so present == resident."""

def mouths_to_feed(world, site) -> list[EntityHandle]:
    """Alive residents eligible for rationing (alive + has Hunger)."""

def labor_force(world, site) -> list[EntityHandle]:
    """Alive residents with work-capable role/state. Phase-3 provisional rule:
    mature residents (Age >= maturity_age) qualify."""

def defenders(world, site) -> list[EntityHandle]:
    """Alive residents with combat capability. Phase-3 entry: returns []."""
```

### 2.4 System contracts — actual code

`SettlementSubsistenceSystem` (`hadar/sim/settlement_system.py:115`):
```python
phase = Phase.ACTION
reads = frozenset({SettlementIdentity, SettlementLifecycle, Position, Forage,
                   Edible, Hunger, Vitality, ResidentOf, ...})
writes = frozenset({Edible, Stockpile, Hunger, SettlementLifecycle})
emits = frozenset({"settlement_harvested", "settlement_rationed",
                   "settlement_abandoned", "forage_extracted",
                   KIND_RATIONING_FAILED})
consumes = frozenset()
```

`StockpileDecaySystem` (`hadar/sim/settlement_system.py:667`):
```python
phase = Phase.BOOKKEEPING
reads = frozenset({Stockpile, PartOfSettlement, Structure, GranaryStorage})
writes = frozenset({Stockpile})
emits = frozenset()
consumes = frozenset()
```

`ShipmentTransitSystem` (`hadar/sim/trade.py:330`):
```python
phase = Phase.RESOLUTION
reads = frozenset({Shipment, Position, StrandedCargo,
                   SettlementIdentity, SettlementLifecycle,
                   PartOfSettlement, Stockpile})
writes = frozenset({Position, Stockpile, StrandedCargo})
emits = frozenset({"shipment_arrived", "shipment_stranded"})
consumes = frozenset()
```

`TradeOpportunitySystem` (`hadar/sim/trade.py:217`):
```python
phase = Phase.INTENT
reads = frozenset({SettlementIdentity, SettlementLifecycle, SettlementFaction,
                   Position, Stockpile, PartOfSettlement, Hunger, ResidentOf,
                   Shipment, StrandedCargo})
writes = frozenset({Stockpile})
emits = frozenset({"shipment_dispatched"})
consumes = frozenset()
```

### 2.5 Scheduler / singleton hook — `hadar/system.py`, `hadar/tick.py`

```python
class System(ABC):
    phase: Phase = Phase.BOOKKEEPING
    reads: frozenset[type] = frozenset()
    writes: frozenset[type] = frozenset()
    emits: frozenset[str] = frozenset()
    consumes: frozenset[str] = frozenset()
    name: str = ""

    def validate_registration(self, existing_systems: Iterable["System"]) -> None:
        """Generic cross-system registration hook (D083 amendment v3-3).
        Subclasses override to enforce singleton / mutual-exclusion rules.
        Default: no-op."""
        return None

class TickScheduler:
    def register(self, system: System) -> None:
        system.validate_contract()
        existing = [s for phase_list in self._systems_by_phase.values() for s in phase_list]
        system.validate_registration(existing)
        if system.name in self._registered_names:
            raise SystemContractError(f"system name collision: {system.name}")
        ...
```

D083's `TestimonySystem` already uses the `validate_registration` hook for
isinstance-based singleton enforcement. D084 inherits the same pattern if
RepairSystem becomes singleton (see §5).

### 2.6 REACTION subpass contract — actual code (`hadar/tick.py`, `hadar/system.py`)

```python
# hadar/system.py
class SystemContext:
    """Read-only context passed to System.run."""
    __slots__ = ("world", "tick", "phase", "_subpass")

    def __init__(self, world: "World", tick: int, phase: Phase, subpass: int = 0):
        self.world = world
        self.tick = tick
        self.phase = phase
        self._subpass = subpass

    @property
    def subpass(self) -> int:
        return self._subpass

# hadar/tick.py
class TickScheduler:
    def step(self) -> None:
        for phase in PHASE_ORDER:
            if phase is Phase.REACTION:
                self._run_reaction_phase()
            else:
                self._run_phase(phase, subpass=0)
        self.world.tick += 1

    def _run_reaction_phase(self) -> None:
        """Run REACTION subpasses up to MAX_REACTION_SUBPASSES.

        Per D042: if the cap is reached without the loop quieting, emit a
        `reaction_cap_hit` ledger event with the contributors of the final
        subpass. Does NOT raise — observability over fail-fast.
        """
        systems = self._systems_by_phase[Phase.REACTION]
        if not systems:
            return
        last_emit_count = 0
        last_contributors: list[str] = []
        for subpass in range(MAX_REACTION_SUBPASSES):
            self.world.invalidate_phase_caches()
            snapshots: list[tuple[System, list[Command]]] = []
            for sys in systems:
                ctx = SystemContext(self.world, self.world.tick, Phase.REACTION, subpass)
                cmds = list(sys.run(ctx))
                self._validate_emits(sys, cmds)
                snapshots.append((sys, cmds))
            contributors: list[str] = []
            ...  # commits per subpass, early-exit if no commands emitted
        # If cap reached, emit reaction_cap_hit event (D042).
```

### 2.7 CombatSystem subpass-0 self-gate — actual code (`hadar/sim/raid_system.py:264-267`)

```python
def run(self, ctx: SystemContext) -> Iterable[Command]:
    # First lock: subpass 0 only — no cascade.
    if ctx.subpass != 0:
        return []
    world = ctx.world
    out: list[Command] = []
    ...
```

**Engine contract summary**:

1. Every REACTION system runs on every subpass `0..MAX_REACTION_SUBPASSES-1`.
2. Each subpass commits at its own end before the next subpass reads.
3. A REACTION system that fires only in some subpasses MUST self-gate via `if ctx.subpass != N: return []`.
4. If any system still emits commands at subpass `MAX_REACTION_SUBPASSES-1`, the engine emits `reaction_cap_hit` (D042). Observability, not a crash. A correct REACTION system quiets after its target subpass.

**Implication for D084**: RepairSystem cannot be "registered into subpass 1." It is registered into `Phase.REACTION` like any other REACTION system, and self-gates `if ctx.subpass != 1: return []` to fire exactly once per tick.

---

## 3. Scope IN

1. **Ruined-granary repair only.** Single repairable target: `Structure(kind="granary", status="ruined")`. Wall, workshop, road, fortification deferred to future D-decisions.
2. **In-place site-anchored.** Builders are `ResidentOf(site)` throughout. NO movement event. NO worksite component outside site footprint. Repair targets are coord-anchored child entities of the site via existing `PartOfSettlement(settlement)` relation.
3. **Resident labor only.** Labor is contributed by `labor_force(world, site)` membership — the existing D062 named helper. NO new query helper. Labor is a per-tick scalar contribution count, NOT a per-resident assignment, NOT a movement, NOT an INTENT read, NOT an action targeting. Helper transitively reads `ResidentOf` (via `resident_population`), `Vitality` + `Hunger` (via `mouths_to_feed`), and `SpeciesTraits` + `Age` (via `labor_force` directly). Per D082 closeout reads-contract discipline (v1.4 amendment v1.4-1), all five transitive types are declared in `RepairSystem.reads`. See §5.5.1 for the explicit contract block.
4. **Generic Stockpile materials.** Repair drains the existing settlement Stockpile (resource_kind="forage") at a fixed material cost per integrity tick. NO new resource kind ("lumber", "stone", "building_materials"). Single-axis material.
5. **`RepairProgress` lifecycle component.** New narrow component on the Structure entity tracking accumulated labor + invested materials + start tick. Removed atomically when repair completes (status flip to "intact"). See §5.
6. **Two new producer events**: `structure_repair_started`, `structure_repaired`. Producer-side. Provenance-payload only. Carry `direct_causes=()` empty in v1 (no upstream cause-chain wiring).
7. **No Gate-1 trigger.** Repair never references `present_population`; imports/uses only the named helper `labor_force` from `settlement_query`; does not import or call other `settlement_query` helpers/types (e.g., `present_population`, `mouths_to_feed`, `defenders`, `resident_population`, `was_resident_of`, `site_stockpile_quantity`, `settlement_regime`); and introduces no off-site state or off-site movement. `assert_no_undetached_resident_off_site` invariant continues to hold throughout repair.
8. **No D080/D081/D082/D083 coupling.** No WitnessLog read, no BeliefIndex read, no Testimony read. RepairSystem cannot consume those events nor their kinds.
9. **No INTENT-phase behavior reads.** RepairSystem is an unconditional producer when conditions exist (a ruined granary + minimum labor + minimum materials). No "decide to repair" cognition. Phase-4 may add decision layer.
10. **Player-not-privileged.** A player creature with `ResidentOf(site)` contributes labor under same predicate. Repair fires regardless of player identity.
11. **Determinism.** No RNG. Same seed → same repair trajectory. Iteration order on Structure entities sorted `(handle.id, handle.generation)` (matches D068 helper ordering).
12. **Singleton enforcement.** RepairSystem registered exactly once. Multiple instances writing whole-component `UpdateComponent(Structure, ...)` would clobber each other. Enforced via `validate_registration` hook with `isinstance()` check (D083 v3-3 pattern). See §5.

---

## 4. Scope OUT (locked)

- **New construction from scratch.** No `BuildingPlan` component, no "build new granary" path, no decision to construct second granary. Repair existing ruined granary only.
- **Roads, walls, workshops, fortifications, towers, watchtowers.** Single structure kind: granary. All other structure kinds = future D-decisions.
- **Off-site builders or worksites.** No expedition mechanic. No traveling masons. No cross-site labor contribution.
- **New material kinds.** `lumber`, `stone`, `clay`, `building_materials` — none. Generic Stockpile only. (See §6 for risk discussion.)
- **Player UI or dialogue surface.** No `start_repair` action. No notification. RepairSystem is autonomous.
- **Behavior reads in INTENT.** No "should this settlement repair?" cognition. Repair fires when preconditions hold; preconditions are stockpile + labor + ruined-granary presence.
- **Site-news, rumor, belief, testimony consumption.** D080→D083 chain stays untouched. RepairSystem does not read or emit into that chain.
- **`structure_repair_started` / `structure_repaired` in D076/D078/D079/D080 causal walks.** Producer events stay outside the exit-criterion walks (analog of D080 honesty lock + D083-Q exclusion). If a future narrative consumer wants them in walks, that's a new D-decision.
- **Repair priority queues.** Phase-3 first lock places one granary per settlement at spawn (D068). Phase-4 multi-granary work is forward-compatible but D084 v1 assumes at most one ruined granary per site, deterministic iteration.
- **Builder skill, experience, specialization.** Labor is uniform scalar. No `Mason` role, no skill tree.
- **Faction-funded reconstruction.** No cross-faction repair. No grievance discharge via reconstruction.
- **Material variety.** Stockpile drain is `resource_kind="forage"` (the only kind in phase-3). Forage-as-construction-material is a known abstraction wart — see §6 risk.
- **Repair of player-owned buildings in player-territory.** No player ownership concept yet.
- **Incremental partial protection.** Granary capacity is binary: 0 while `status != "intact"`, full when `status == "intact"`. No mid-repair partial protection. (This is the Option-A invariant.)
- **`Structure.integrity` as a continuous capacity-bearing field.** D068 documents `integrity` as `0..10000` but no system reads it for capacity. v1 sets it to full on completion atomically with status flip. Future damage/decay/maintenance D-decisions may make it continuous.
- **WitnessLog writes.** RepairSystem writes `Structure`, `Stockpile`, `RepairProgress` only. No WitnessLog. Witness expansion (D081) does not read repair events in v1.
- **TestimonySystem extension.** D083 source-kind set is locked at `PHASE_4_D081_WITNESSED_KINDS` (6 kinds). D084 events are NOT added. D083-Q trigger fires if anyone tries to wire them in.

---

## 5. Phase placement analysis

### 5.1 Stockpile writers per phase / subpass (existing + proposed) — v1.2 corrected

| Phase | Subpass | System | Stockpile write | Self-gate |
|---|---|---|---|---|
| INTENT | — | `TradeOpportunitySystem` | dispatch debit | (single-pass) |
| ACTION | — | `SettlementSubsistenceSystem` | harvest credit + ration debit | (single-pass) |
| RESOLUTION | — | `ShipmentTransitSystem` | arrival credit | (single-pass) |
| REACTION | 0 | `CombatSystem._maybe_burn_structure` (D068+D072) | granary fire-loss debit | `if ctx.subpass != 0: return []` |
| REACTION | 1 | **`RepairSystem`** (D084 v1) | repair material drain debit | `if ctx.subpass != 1: return []` |
| BOOKKEEPING | — | `StockpileDecaySystem` | spoilage debit | (single-pass) |

Per D074 same-phase-write rule (DECISIONS.md L2780-2817), two systems writing the same EXISTING component on the same entity within the same phase-run silently overwrite. **REACTION is unique: each subpass IS its own phase-run** with its own commit boundary inside `_run_reaction_phase` (§2.6). Subpass-disjointness therefore discharges the rule — CombatSystem and RepairSystem write Stockpile in DIFFERENT subpasses, never the same.

**Why not the other phases**: INTENT/ACTION/RESOLUTION/BOOKKEEPING are single-pass. Adding RepairSystem to any of them creates a same-phase-run conflict on Stockpile. Splitting RepairSystem across two single-pass phases would add system count without payoff. REACTION subpass discipline is the cheapest correct shape.

**v1.2 correction (amendment v1.2-1)**: v1.1 incorrectly stated REACTION had no existing Stockpile writer. CombatSystem._maybe_burn_structure debits Stockpile at subpass 0 when burning a granary (raid_system.py:441-458). RepairSystem joins REACTION at subpass 1; the two writers do NOT collide because each subpass commits before the next reads.

### 5.2 Structure writers per REACTION subpass (existing + proposed)

| REACTION subpass | System | Structure write | Self-gate |
|---|---|---|---|
| 0 | `CombatSystem` (D072) | burn `intact` → `ruined` | `if ctx.subpass != 0: return []` |
| 1 | **`RepairSystem`** (D084 v1) | flip `ruined` → `intact` on completion | `if ctx.subpass != 1: return []` |
| 2..MAX-1 | (none) | — | — |

**Subpass discipline (engine-correct)**:

- Subpass 0: CombatSystem fires (subpass 0 self-gate passes). Subpass 0 commits at end of subpass: any `Structure(intact→ruined)` writes land in world state.
- Subpass 1: world state re-snapshotted. CombatSystem returns `[]` (self-gate `!= 0`). RepairSystem fires (subpass 1 self-gate passes), reads world state including any subpass-0 commits. RepairSystem writes RepairProgress (AddComponent / UpdateComponent), Stockpile (drain), and on completion `Structure(ruined→intact)`. Subpass 1 commits.
- Subpass 2..MAX-1: both CombatSystem and RepairSystem return `[]`. No commands emitted. REACTION phase quiets. NO `reaction_cap_hit`.

**Same-subpass write contention** (v1.2 corrected):

- **Structure**: CombatSystem writes at subpass 0 (intact→ruined burns); RepairSystem writes at subpass 1 (ruined→intact completions). Different subpasses → no contention. ✓
- **Stockpile**: CombatSystem debits at subpass 0 (granary fire-loss when burning); RepairSystem debits at subpass 1 (repair material drain). Different subpasses → no contention. Subpass 1 reads post-subpass-0 Stockpile state (post-fire-loss). ✓
- **RepairProgress**: only RepairSystem writes; sole writer across all phases/subpasses. ✓

D074 same-phase-write rule is discharged structurally by subpass-disjointness, NOT by predicate-disjointness, NOT by absence of other writers in REACTION. Each REACTION subpass is its own phase-run with its own commit boundary inside `_run_reaction_phase` (§2.6).

This is the engine-correct shape. Subpass self-gating, NOT scheduler-level subpass registration. v1.1 amendment v1.1-1, v1.2 amendment v1.2-1.

### 5.3 RepairProgress component placement

`RepairProgress` is a NEW component on the Structure entity. AddComponent on first repair tick (no contention — new component, no prior writer). UpdateComponent on subsequent accrual ticks (only RepairSystem writes this component — no contention). RemoveComponent atomically with status flip on completion (single LinkedAction).

Per CreateEntity carve-out (DECISIONS.md L2798-2809): component creation via AddComponent on a NEW (component-type, entity) pair is structurally exempt from the same-phase-write rule. RepairProgress is well-defined under this carve-out.

### 5.4 Tick ordering (engine-correct, subpass self-gating)

Tick T:
1. INTENT: TradeOpportunitySystem decides shipments (Stockpile debit at dispatch).
2. ACTION: SettlementSubsistenceSystem harvests + rations (Stockpile credit + Hunger debit).
3. RESOLUTION: ShipmentTransitSystem arrivals (Stockpile credit at arrival).
4. REACTION subpass 0:
   - CombatSystem self-gate `subpass == 0` passes → combat resolution. For each granary burn that fires:
     - `UpdateComponent(Structure, status="ruined", integrity=0)`
     - `UpdateComponent(Stockpile, quantity = quantity - fire_loss)` where `fire_loss = (protected_slice * granary.fire_loss_fraction) // 10000`
     - `EmitEvent("structure_destroyed", payload)`
     All three commands commit atomically at subpass-0 end.
   - RepairSystem self-gate `subpass == 1` fails → returns `[]`.
5. REACTION subpass 1:
   - World state re-snapshotted with subpass-0 commits visible: ruined granaries are visible, post-fire-loss Stockpile is visible.
   - CombatSystem self-gate `subpass == 0` fails → returns `[]`.
   - RepairSystem self-gate `subpass == 1` passes → reads world state (including just-burned-this-tick ruined granaries per Policy A AND post-fire-loss Stockpile), accrues progress on PRE-EXISTING `RepairProgress` records (§5.8), or starts new `RepairProgress` if none exists. Material drain `MATERIAL_COST_PER_INTEGRITY_TICK` debits the post-fire-loss Stockpile. Optionally completes (Structure flip + RepairProgress remove) ONLY if `RepairProgress` was visible at subpass-1 phase-start (NOT this tick's freshly added one). Emits events. Commits at subpass-1 end.
6. REACTION subpass 2..MAX-1:
   - Both systems return `[]` (no self-gates pass). REACTION phase quiets. No `reaction_cap_hit`.
7. BOOKKEEPING: StockpileDecaySystem reads post-REACTION phase-start Stockpile (= post-fire-loss-and-post-repair-drain). Decay applies to leftovers.

Reads phase-start state correctly across the chain. No silent-overwrite hazard. CombatSystem and RepairSystem write Structure AND Stockpile in disjoint subpasses; each subpass-0 commit (Structure + Stockpile) is visible to subpass-1 reads.

### 5.5 Singleton enforcement

RepairSystem writes `Structure` via whole-component `UpdateComponent(structure_handle, Structure(kind, integrity, status))`. Two RepairSystem instances would clobber each other (D083 v3-3 pattern). Subclasses must also be caught.

Override `validate_registration`:

```python
class RepairSystem(System):
    phase = Phase.REACTION
    ...
    def run(self, ctx: SystemContext):
        if ctx.subpass != 1:
            return []
        ...

    def validate_registration(self, existing_systems):
        existing_repair = sum(1 for s in existing_systems if isinstance(s, RepairSystem))
        if existing_repair >= 1:
            raise SystemContractError(
                f"RepairSystem singleton invariant: instance already registered "
                f"(found {existing_repair}). Multiple instances clobber Structure writes."
            )
```

`isinstance()` not `type()` — catches future subclasses.

### 5.5.1 RepairSystem System contract block (v1.4 amendment v1.4-1)

Explicit per-attribute declaration. `reads` includes helper-transitive component types per D082 closeout discipline.

```python
from .belief import (...)  # NOT imported — D084-I trigger guard
from .components import (
    Age,
    Hunger,
    Position,           # not strictly required by RepairSystem itself; declared for
                        # determinism via spatial sort if needed by future structures.
                        # If unused at impl time, remove.
    ResidentOf,
    SpeciesTraits,
    Stockpile,
    Vitality,
)
from .settlement import (
    GranaryStorage,
    PartOfSettlement,
    Structure,
)
# RepairProgress lives in repair.py (this module) per Appendix C.
from .settlement_query import labor_force


class RepairSystem(System):
    phase    = Phase.REACTION
    reads    = frozenset({
        # D068/D072 structure substrate
        Structure,
        GranaryStorage,
        # D062 settlement substrate
        Stockpile,
        PartOfSettlement,
        # D084 lifecycle
        RepairProgress,
        # labor_force() transitive reads (v1.4 amendment v1.4-1):
        ResidentOf,        # via resident_population
        Vitality,          # via mouths_to_feed
        Hunger,            # via mouths_to_feed
        SpeciesTraits,     # via labor_force (maturity check)
        Age,               # via labor_force (maturity check)
    })
    writes   = frozenset({Stockpile, Structure, RepairProgress})
    emits    = frozenset({"structure_repair_started", "structure_repaired"})
    consumes = frozenset()  # NO ledger deref

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        if ctx.subpass != 1:
            return []
        ...

    def validate_registration(self, existing_systems: Iterable["System"]) -> None:
        ...  # singleton via isinstance, see §5.5
```

**Reads-contract honesty rule (lifted from D082 closeout, applied here)**: a system's `reads` set declares the union of component types the system AND its helpers dereference. Helper-transitive reads are NOT exempt. Inline `world.get_component(...)` calls inside helper functions count as reads of the helper's caller per D082 closeout. v1.3's narrow reads list `{Structure, GranaryStorage, Stockpile, PartOfSettlement, RepairProgress}` was dishonest because `labor_force(world, site)` walks `resident_population → mouths_to_feed → labor_force` and dereferences `ResidentOf`, `Vitality`, `Hunger`, `SpeciesTraits`, `Age` along the way.

**Why this is NOT a Gate 1 violation**:

- `present_population` is NOT called. RepairSystem reads `labor_force` only.
- No off-site movement. No `Emigrating`, no `AbsorbedFrom`, no `FoundedBy`.
- No `settlement_query` types beyond `labor_force` are imported.
- The `assert_no_undetached_resident_off_site` invariant is preserved.
- Gate 1 is about **off-site activity / mobile residents**, not about which on-site residency components a system reads. Reading `ResidentOf` to count residents in `labor_force` is exactly what D062 named helpers were designed to enable.

D084-G trigger is unchanged: any future read of `present_population` / `mouths_to_feed` (directly, NOT via `labor_force`) / `defenders` / `resident_population` (directly) / `settlement_query` types beyond `labor_force` re-opens D084. The honest reads list does NOT relax D084-G.

### 5.6 Same-tick burn/repair policy — **Policy A locked** (v1.1 amendment v1.1-2)

The choice space (per Codex review-pass-A):

- **Policy A**: allow same-tick repair start after burn; test it as intended behavior.
- **Policy B**: disallow same-tick repair of newly ruined structures via explicit provenance/tick guard.
- **Policy C**: move repair to a later phase or tick to dodge the question.

**v1 locks Policy A**.

Mechanism: CombatSystem at REACTION subpass 0 burns intact→ruined and commits at subpass-0 end. RepairSystem at REACTION subpass 1 of the same tick reads the just-committed ruined-state and adds `RepairProgress(started_tick=ctx.tick)`. The same tick's ledger contains:
- subpass 0: `structure_destroyed` (burn cause)
- subpass 1: `structure_repair_started` (response)

Ledger ordering by subpass commit is honest. The narrative artifact ("residents start rebuilding the same tick the smoke clears") is a one-tick acceptance and is the cheapest correct shape. Policy B's explicit provenance guard would require a new `last_status_change_tick` field on `Structure` (re-opens D068) OR a transient `RecentlyRuined(at_tick)` marker (extra component just to delay one tick) OR a ledger-walk in REACTION (couples RepairSystem to ledger.get, regressing on D082/D083 discipline). Policy C (move repair to BOOKKEEPING) re-creates Stockpile-write contention with StockpileDecaySystem.

**Policy A is the cheapest correct shape and is locked**. Test #17 (v1) is rewritten under §10.3 to assert Policy A behavior, NOT Policy-B-style "same-tick disallowed".

### 5.7 `reaction_cap_hit` non-trigger argument

`reaction_cap_hit` (D042) fires when REACTION fails to quiet by `MAX_REACTION_SUBPASSES`. RepairSystem must not contribute to cap-hit risk.

- Subpass 0: RepairSystem returns `[]` (self-gate fails). Zero commands.
- Subpass 1: RepairSystem emits commands at most once per ruined-granary-with-labor-and-materials per tick. Bounded by number of qualifying structures at that subpass. Commits at subpass-1 end.
- Subpass 2: world state re-snapshotted. CombatSystem returns `[]` (self-gate). RepairSystem returns `[]` (self-gate). No commands. REACTION quiets at subpass 2 → loop exits early per `_run_reaction_phase` early-exit-on-no-commands path.

RepairSystem's subpass-1-only behavior is structurally incapable of contributing to cap-hit. Test §10.13 #56 verifies the loop quiets at subpass 2.

### 5.8 Completion-timing rule — **PRE-EXISTING-RepairProgress only** (v1.2 amendment v1.2-2)

**Rule**: completion of a repair (`Structure.status` flip ruined→intact + `RepairProgress` remove + `structure_repaired` emit) is eligible ONLY for `RepairProgress` records that exist at REACTION subpass-1 phase-start snapshot. A `RepairProgress` added by THIS subpass-1 run cannot complete in the same run.

**Why this matters**: without the rule, a high-`labor_count` settlement on a same-tick burn could:

1. Subpass 0: burn granary (status→ruined, fire-loss Stockpile debit, structure_destroyed).
2. Subpass 1: read ruined-state, AddComponent RepairProgress with first-tick accrual `LABOR_PER_WORKER_PER_TICK * labor_count`. If `LABOR_PER_WORKER_PER_TICK * labor_count >= REPAIR_COMPLETION_THRESHOLD`, complete same-run: UpdateComponent Structure to intact + RemoveComponent RepairProgress + EmitEvent structure_repaired.

That collapses tests #20b ("no double Structure write same tick" → granary would be written ruined→ruined→intact across subpass 0+1) AND #62 ("end of tick T: structure has Structure(status=ruined, integrity=0) AND RepairProgress(started_tick=T)" → would have status="intact" instead). It also produces `structure_destroyed` and `structure_repaired` for the same structure in the same tick — narratively absurd ("burned and rebuilt the same day").

**Implementation shape**:

```python
def run(self, ctx: SystemContext):
    if ctx.subpass != 1:
        return []
    out: list[Command] = []
    world = ctx.world
    for site_handle in occupied_sites(world):
        for granary_handle in structures_by_status(world, site_handle, "ruined"):
            existing_progress = world.get_component(granary_handle, RepairProgress)
            if existing_progress is None:
                # New repair: start only. NO completion this tick.
                # Start IS an accrual (drain-on-start = Shape S1, §5.8).
                if _preconditions_met(world, site_handle, granary_handle):
                    out.extend(_emit_start_with_drain(ctx, site_handle, granary_handle))
            else:
                # Pre-existing progress: accrue + maybe complete.
                out.extend(_accrue_and_maybe_complete(
                    ctx, site_handle, granary_handle, existing_progress))
    return out
```

The branch `existing_progress is None → start only` is the structural completion-timing guard.

### 5.8.1 Initial RepairProgress record shape — **Shape S1 locked (drain-on-start)**

When `existing_progress is None` and preconditions hold (post-fire-loss `Stockpile.quantity >= MATERIAL_COST_PER_INTEGRITY_TICK` AND `labor_count >= MIN_LABOR_FOR_REPAIR`), the start branch emits:

```python
RepairProgress(
    accumulated_labor=0,                          # NO labor credited at start
    materials_invested=MATERIAL_COST_PER_INTEGRITY_TICK,  # one tick of materials drained at start
    started_tick=ctx.tick,
    last_accrual_tick=ctx.tick,                   # start counts as the first accrual tick
)
```

Plus the matching commands:
- `AddComponent(granary_handle, RepairProgress(...))` — record above.
- `UpdateComponent(stockpile_handle, replace(sp, quantity=sp.quantity - MATERIAL_COST_PER_INTEGRITY_TICK))` — drain-on-start.
- `EmitEvent("structure_repair_started", payload)`.

**Why Shape S1 (drain-on-start) and not Shape S2 (no-drain-on-start)**:

- **Symmetry**: every repair tick (start or subsequent) consumes one `MATERIAL_COST_PER_INTEGRITY_TICK`. No special-case for start vs accrual ticks.
- **Test alignment**: tests #26a (fire-loss + repair-drain both applied same tick), #26b (materials_invested = MATERIAL_COST after subpass 1), #26c (insufficient post-fire-loss stockpile blocks start) all assume drain-on-start.
- **Determinism cleanness**: `materials_invested` field strictly equals `(ctx.tick - started_tick + 1) * MATERIAL_COST_PER_INTEGRITY_TICK` until completion. With Shape S2 it would equal `(ctx.tick - started_tick) * MATERIAL_COST_PER_INTEGRITY_TICK`, off by one — easy to fence-post-bug.
- **`accumulated_labor=0` at start, NOT `LABOR_PER_WORKER_PER_TICK * labor_count`**: this is the structural completion-timing guard. Even with huge `labor_count`, start can never reach `REPAIR_COMPLETION_THRESHOLD`. Labor accrual begins at the NEXT tick (subpass 1 of T+1) where the existing-RepairProgress branch fires.

**Asymmetric semantic locked**: start-tick = drain-only (no labor credited). Subsequent ticks = drain + labor credit. The only special-case is "labor at start tick = 0", which is the load-bearing structural guarantee that same-tick burn + start cannot complete.

**Lapse interaction**: `last_accrual_tick = ctx.tick` at start means the lapse counter (§10.2 #15-#16) starts ticking from the start tick. If labor falls to zero for `REPAIR_LAPSE_TICKS` consecutive ticks AFTER start, RepairProgress lapses (RemoveComponent), and the materials_invested at lapse-time is forfeit.

**Q12c (§12) explicitly asks Codex to challenge S1 vs S2.** Lock S1 in the spec; if Codex prefers S2, the spec re-opens with full test rewrite of #26b + #26c.

**Earliest event timeline**:

- Tick T (burn tick): `structure_destroyed` (subpass 0) + `structure_repair_started` (subpass 1).
- Tick T+1..T+N-1: per-tick accrual via UpdateComponent RepairProgress.
- Tick T+N: `structure_repaired` (subpass 1, completion).

**`structure_repair_started` and `structure_repaired` cannot occur for the same structure in the same tick**. Test #66 (§10.14) is the active guard.

**Future Rumor v1 / Future structure-construction-from-scratch interaction**: not affected. The rule is local to RepairSystem's subpass-1 logic.

---

## 6. Material model

### 6.1 Decision: generic existing Stockpile (single-axis, `resource_kind="forage"`)

v1 drains the settlement's existing Stockpile entity (the same one used for subsistence) at fixed cost `MATERIAL_COST_PER_INTEGRITY_TICK` per accrual tick. NO new resource kind. NO new Stockpile entity.

### 6.2 Why single-axis

- Preserves D068 storage-protection contract (`effective_storage_protection` returns `(protected, exposed)` based on `total_granary_capacity` and existing Stockpile.quantity). Adding a `building_materials` Stockpile would require D068 helper extension, D072 burn-pipeline extension (does fire damage building_materials?), and a new round of capacity-axis tests.
- Preserves D078 SupplyDependency contract — `SupplyDependency` events read off forage stockpile. New resource kind would need its own dependency primitive.
- Smallest seam. Single mutation API surface. Single test surface.

### 6.3 The forage-as-construction-material wart (acknowledged)

Forage is grain/biomass, not lumber. Using forage as repair material is narratively odd. The narrative-correctness gap is acknowledged and explicitly deferred. The wart is justified by:

- Single-axis simplicity for v1.
- Forage IS labor's energy input — workers eat forage to do work; the bookkeeping consolidation is one degree from physical reality.
- Phase-4 multi-resource D-decision (likely paired with structure-construction-from-scratch) is the right place to introduce material taxonomy.

If Codex rejects the abstraction, fallback is **6.4 Alternative**: introduce `building_materials` as a second Stockpile entity per site, drained for repair only. Explicit D079 risk: D078 supply-dependency walks may shift if a new always-zero stockpile primitive is observable.

### 6.4 Same-tick fire-loss → repair-drain ordering (v1.2 amendment v1.2-1)

When a granary burns at tick T:

1. REACTION subpass 0 (CombatSystem): Stockpile debit by `fire_loss = (protected_slice * granary.fire_loss_fraction) // 10000`. Commits at subpass-0 end.
2. REACTION subpass 1 (RepairSystem): reads post-fire-loss Stockpile. If `Stockpile.quantity >= MATERIAL_COST_PER_INTEGRITY_TICK`, repair starts (AddComponent RepairProgress + Stockpile debit `MATERIAL_COST_PER_INTEGRITY_TICK`). If `Stockpile.quantity < MATERIAL_COST_PER_INTEGRITY_TICK`, repair start is BLOCKED that tick (preconditions not met). Commits at subpass-1 end.
3. BOOKKEEPING (StockpileDecaySystem): reads post-fire-loss-and-post-repair-drain Stockpile. Applies decay to leftovers.

Final tick-T Stockpile = `quantity_at_REACTION_start - fire_loss - repair_drain - decay` (with each sequential debit floored at 0).

**Insufficient-stockpile-after-fire-loss case**: a settlement whose forage stockpile is mostly granary-protected can lose a large fraction to fire_loss in a single burn. If post-fire-loss `Stockpile.quantity < MATERIAL_COST_PER_INTEGRITY_TICK`, RepairSystem cannot start repair that tick. Earliest start is the next tick where Subsistence harvest + ShipmentTransit arrival have replenished Stockpile to at least the material cost. Tests #67 + #68 (§10.4) are the active guards.

**Same-tick double-debit**: structurally impossible. Subpass 0 fire-loss debit and subpass 1 repair-drain debit are separate `UpdateComponent(Stockpile, ...)` commands committed in different subpasses. Subpass 1 reads the post-subpass-0 Stockpile snapshot — there is no race condition.

### 6.5 D079 verdict-drift risk from material drain

Repair material drain reduces forage Stockpile. This can:

- Reduce mouths-fed nutrition next tick (Subsistence runs ACTION before next-tick REACTION but reads phase-start Stockpile, so feed comes from pre-repair-drain state — nutrition NOT affected at the same-tick boundary, only at the next-tick boundary).
- Tip a STRAINED settlement into MARGINAL/COLLAPSED if repair runs concurrent with an ecological pinch.
- Compound with same-tick fire-loss when a raid-burnt granary triggers immediate repair start: post-fire-loss Stockpile is ALREADY reduced; repair-drain on top can deepen the dip.
- Either of those could shift D079 named-seed verdicts. **The D079 baseline assumes no Stockpile drain pathway beyond Trade + Decay + Subsistence + (existing CombatSystem fire-loss when a granary burns)**. Adding RepairSystem repair-drain is a 5th drain pathway and a load-bearing change for the harness.

Acceptable verdict drift (see §9):
- **Verbatim baseline (preferred)**: SUPPLY_CHOKE EMERGENT depth=6, STRUCTURAL_UNDERSUPPLY EMERGENT depth=6, DISTANT_HAMLET ENGINEERED depth=3, 2/3 EMERGENT MET. Achievable if the harness seeds do not contain ruined-granary states (D072 raids do not fire in D079 seeds → no ruined granaries → RepairSystem never fires → Stockpile drain never happens → harness identical).
- **Deliberate drift**: if any harness seed enters a state where a granary is ruined and resident labor + materials remain, RepairSystem will fire and shift trajectory. DECISIONS.md must record the drift mechanism + new baseline.

Pre-implementation prediction: the D079 harness as documented in HANDOFF (SUPPLY_CHOKE / STRUCTURAL_UNDERSUPPLY / DISTANT_HAMLET) does not include raid pressure, so granaries should NOT be ruined in any seed. Verbatim baseline is the expected outcome. **Empirical verification required before ship** (§9).

---

## 7. Labor model

### 7.1 Decision: scalar via existing `labor_force(world, site)`

Labor accrual per tick: `labor_count = len(labor_force(world, site))`. Each labor unit contributes `LABOR_PER_WORKER_PER_TICK` to RepairProgress.accumulated_labor. NO new component on residents. NO `LaborContribution` per-resident assignment.

### 7.2 Why scalar

- Simplest seam. Reuses an existing named helper without extending it.
- Gate-1-clean: `labor_force` is settlement_query-resident, but it does not introduce off-site movement or `present_population` divergence at the v1 boundary. No D-decision needed on present-vs-resident.
- Forward-compatible with future skill/role refinement: a phase-4 `LaborSpecialization` D-decision can reshape this without rewriting D084 contract — labor scalar can be replaced with weighted contribution sum.

### 7.3 No inline ResidentOf query outside named helper

Per D062 named-helper rule: any system that reads residency MUST go through `resident_population` / `mouths_to_feed` / `labor_force` / etc. RepairSystem calls `labor_force(world, site)` and does NOT inline `world.query(ResidentOf)`. AST-grep guard test enforced (analog of D082-N / D083-N).

### 7.4 Labor-vs-subsistence interaction

Labor is contributed by the same residents who feed via subsistence. There is no mutual exclusion: a resident is both a mouth and a worker every tick. v1 does NOT model labor cost on Hunger (no extra hunger drain from working). If Codex stress-tests this and finds emergence-relevant, escalate.

### 7.5 Minimum labor threshold

Repair fires only when `labor_count >= MIN_LABOR_FOR_REPAIR` (locked constant, default 1). Sites with zero workers do not accrue progress. This prevents a trivially-staffed site (e.g., one resident who is just-below-maturity) from rebuilding via labor=0 progress.

---

## 8. Event policy

### 8.1 New emit set

`RepairSystem.emits = frozenset({"structure_repair_started", "structure_repaired"})`.

- `structure_repair_started`: fired exactly once per repair lifecycle, on the tick `RepairProgress` is added (AddComponent commit). Payload includes `structure_id`, `site_id`, `kind`, `started_tick`, `initial_labor_count`. `direct_causes=()` empty in v1.
- `structure_repaired`: fired on the tick `Structure.status` flips `ruined → intact`. Payload includes `structure_id`, `site_id`, `kind`, `started_tick`, `completed_tick`, `total_labor_invested`, `total_material_invested`. `direct_causes=()` empty in v1.

### 8.2 Explicit exclusion from D076/D078/D079/D080 causal walks

Both events are producer-side narrative records, not load-bearing causality. They MUST NOT enter:

- D076 phase-4 exit-criterion classifier walks.
- D078 `SupplyDependency` causal-chain walks.
- D079 harness `tools/run_phase4_exit_criterion.py` evidence layer.
- D080 `faction_*` causal walks.

D076/D078/D079/D080 classifiers stay calibrated to economic-collapse cause domains (forage, supply, hunger, predation, raid). Construction is not a collapse cause. If a future narrative system needs construction in walks, that's a new D-decision (analog of D080 honesty lock).

### 8.3 No D081/D082/D083 consumption

`RepairSystem.consumes = frozenset()`. RepairSystem reads world-state components only, not ledger events. WitnessLog / BeliefIndex are never read.

D081 PerceptionSystem `witnessed_kinds` set is NOT extended to include repair events. D082 / D083 consumed kinds (`PHASE_4_D081_WITNESSED_KINDS`) is unchanged. Construction events are out-of-scope for the consumer-only chain in v1. If a future site-news / belief substrate wants to consume them, that's a new D-decision (D083-Q analog).

### 8.4 Causality contract (Trigger D084-K analog of D083-K)

- Empty `direct_causes=()` for both repair events in v1. This is honest: the cause of repair is "ruined-granary state + labor + materials", not a single upstream event. Future narrative consumers may want to walk `structure_repaired → structure_destroyed` (the prior burn that created the ruined state). v2 may add this; v1 does not.
- New trigger D084-K fires if `structure_repair_started` or `structure_repaired` lands in any of D076/D078/D079/D080 causal walks. Analog of D080 honesty lock + D083-K.

---

## 9. D079 regression contract

### 9.1 Expected verdicts (verbatim baseline preferred)

```
SUPPLY_CHOKE          EMERGENT    depth=6
STRUCTURAL_UNDERSUPPLY EMERGENT   depth=6
DISTANT_HAMLET        ENGINEERED  depth=3
SUITE VERDICT: 2 of 3 EMERGENT → phase-4 exit criterion MET
```

Mechanism: D079 named seeds do not include raid pressure → no ruined granaries → RepairSystem never fires → Stockpile drain unchanged → trajectories identical.

### 9.2 Acceptable drift vs. regression

**Acceptable drift** (must be documented in DECISIONS.md, not absorbed silently):
- Suite verdict still MET (`>= 2 of 3 EMERGENT`), but per-seed `chain_depth` shifts. Acceptable if mechanism is identifiable and tied to RepairSystem firing.
- Per-seed regime label shifts (THRIVING → STRAINED, etc.) provided suite verdict still MET.

**Regression (halt + re-open)**:
- Suite verdict drops below 2 of 3 EMERGENT.
- Any seed regresses from EMERGENT to ENGINEERED.
- DISTANT_HAMLET drops below ENGINEERED.
- Any seed produces a verdict text that doesn't match the documented enum.

Trigger D084-H (analog of D083-H, D082-G): D076/D078/D079/D080 verdict drift caused by D084 re-opens D084.

### 9.3 Full harness rerun mandatory before ship

`tools/run_phase4_exit_criterion.py` MUST run with RepairSystem registered. Output captured into HANDOFF + DECISIONS verbatim. If output text does not exactly match the locked baseline, DECISIONS.md drift entry written with mechanism trace before commit.

Slow-tier reread: `pytest -m slow tests/` MUST run + complete under 8:00 hard ceiling. The HANDOFF L294-306 9:37 over-ceiling reading is logged as environment variance with rerun-before-push action; that note remains active for D084 — the actual D084 ship gate requires sub-8:00 confirmation under low-noise conditions.

### 9.4 Three-orthogonal-evidence-layers rule (DECISIONS.md L3060)

Phase-4 follow-on D-decisions inherit the same evidence rule: default green + slow-tier green + harness verdict at spec threshold. D084 ships only with all three. Any single layer broken at ship time = no ship.

---

## 10. Test plan

Target: ~50–60 unit tests in new `tests/test_d084_repair.py`. All default-tier (no `pytest.mark.slow`).

### 10.1 Status / capacity hazard (Option A invariant) — 8 tests

1. Granary `Structure(status="ruined")` with `RepairProgress` present is excluded from `granaries_for_settlement`.
2. `total_granary_capacity` returns 0 for site whose only granary is ruined-with-RepairProgress.
3. `effective_storage_protection` returns `(0, full_quantity)` for site whose only granary is ruined-with-RepairProgress (no protection during repair).
4. After repair completes (status flip + RepairProgress removed), `granaries_for_settlement` includes the structure.
5. After completion, `total_granary_capacity` returns full GranaryStorage.capacity.
6. After completion, `effective_storage_protection` returns `(min(quantity, capacity), max(0, quantity - capacity))`.
7. Mid-repair: `structures_by_status(world, site, "ruined")` includes the structure (lifecycle visible to narrative consumers).
8. Mid-repair: `Structure.integrity` value is unchanged from `0` set by D072 burn until completion (NOT continuously interpolated in v1).

### 10.2 RepairProgress lifecycle — 8 tests

9. AddComponent on first tick when preconditions met (ruined granary + labor + materials).
10. UpdateComponent on subsequent ticks accumulates labor.
11. **(S1 invariant)** `RepairProgress.accumulated_labor` matches `sum of LABOR_PER_WORKER_PER_TICK * labor_count over POST-START accrual ticks only`. Start tick contributes 0 to `accumulated_labor` (Shape S1 lock §5.8.1 — start credits zero labor; first labor credit is at tick T+1). Deterministic.
12. **(S1 invariant)** `RepairProgress.materials_invested` matches `MATERIAL_COST_PER_INTEGRITY_TICK * (ctx.tick - started_tick + 1)` for every repair tick INCLUDING the start tick (Shape S1 lock §5.8.1 — start drains MATERIAL_COST). Equivalently: equals number of repair ticks elapsed (start tick = 1) times MATERIAL_COST.
13. Removal atomic with status flip (single LinkedAction): no tick exists where `status == "intact"` AND RepairProgress is still present.
14. Removal atomic with status flip: no tick exists where RepairProgress is removed AND status is still `"ruined"`.
15. RepairProgress lapses if labor falls to zero for `REPAIR_LAPSE_TICKS` consecutive ticks: RepairProgress removed, but Structure stays ruined (no progress flip).
16. RepairProgress lapses if Stockpile is empty for `REPAIR_LAPSE_TICKS` consecutive ticks: same lapse semantics.

### 10.3 Subpass disjointness with CombatSystem (Policy A) — 6 tests

17. **Policy A — same-tick burn-then-repair**: CombatSystem subpass 0 of tick T burns `intact → ruined` and commits. RepairSystem subpass 1 of tick T reads the committed ruined-state, adds `RepairProgress(started_tick=T)`, emits `structure_repair_started`. Ledger contains `structure_destroyed` (subpass-0 commit) followed by `structure_repair_started` (subpass-1 commit) in the same tick. Both events present. RepairProgress is on the structure entity at end of tick T.
18. **Sub-pass-write disjointness**: CombatSystem and RepairSystem do NOT both emit Structure writes in the same subpass. Verified by enumerating commands per-subpass: subpass 0 has CombatSystem writes only; subpass 1 has RepairSystem writes only.
19. **Burn-then-repair over multiple ticks**: granary intact at T-1, burns at T (intact→ruined), repair accrues T..T+N-1, completes at T+N (ruined→intact). Trace verified end-to-end.
20. **Repair-then-burn over multiple ticks**: granary ruined at T-N, repair completes at T (ruined→intact), survives, burns again at T+M (intact→ruined). Trace verified end-to-end.
20a. **Combat does NOT burn newly intact granary same tick**: Policy A is asymmetric — burn-then-repair fires same-tick; repair-then-burn does NOT fire same-tick because CombatSystem self-gates `subpass == 0` and RepairSystem completes at subpass 1, so a granary that flips ruined→intact at subpass 1 of tick T is NOT eligible for burn at the SAME tick. Earliest re-burn is T+1.
20b. **No double Structure write in same tick**: across all subpasses of one tick, a given granary entity receives at most one Structure UpdateComponent (either from CombatSystem subpass 0 OR RepairSystem subpass 1, never both).

### 10.4 Stockpile drain — 10 tests (v1.2: 6 v1-baseline + 4 fire-loss-interaction)

21. Stockpile.quantity decreases by `MATERIAL_COST_PER_INTEGRITY_TICK` per accrual tick.
22. Insufficient stockpile (< MATERIAL_COST): RepairSystem does not advance progress that tick (or lapses progress per §10.2 #16).
23. Repair-drain happens REACTION; StockpileDecaySystem (BOOKKEEPING) reads post-drain phase-start state.
24. Determinism: same seed, same world, same tick → same Stockpile.quantity post-repair.
25. Stockpile drain plus subsistence ration on same tick: ration runs ACTION (reads phase-start), repair runs REACTION (reads ration-applied phase-start). Final Stockpile = phase-start - ration_used + harvest + arrival - repair_drain - decay.
26. Player-as-resident does not double-drain: each labor unit contributes once per tick regardless of player identity.
26a. **Same-tick fire-loss + repair-drain ordering (v1.2 amendment v1.2-1)**: fixture with granary armed for raid burn at tick T + labor + sufficient stockpile. Advance one tick. Subpass 0 commits fire-loss debit `(protected_slice * fire_loss_fraction) // 10000`. Subpass 1 reads post-fire-loss Stockpile and commits repair-drain debit `MATERIAL_COST_PER_INTEGRITY_TICK`. Final Stockpile = `phase-start - ration_used + harvest + arrival - fire_loss - repair_drain - decay`. Both debits applied in order.
26b. **Repair sees post-fire-loss Stockpile**: in the same fixture, `RepairProgress.materials_invested` after subpass 1 = `MATERIAL_COST_PER_INTEGRITY_TICK` (NOT the pre-fire-loss Stockpile.quantity); the in-flight Stockpile snapshot RepairSystem reads at subpass 1 is verified to equal `pre-REACTION-Stockpile - fire_loss`.
26c. **Insufficient post-fire-loss stockpile blocks repair**: fixture where `pre-REACTION Stockpile - fire_loss < MATERIAL_COST_PER_INTEGRITY_TICK`. Advance one tick. Granary burns (status→ruined, fire-loss debit, structure_destroyed). Repair does NOT start: no RepairProgress added at subpass 1, no `structure_repair_started` event. Earliest start is tick T+1 if Stockpile recovers.
26d. **No same-subpass Stockpile contention**: enumerate REACTION commands per-subpass. Subpass 0 contains at most one `UpdateComponent(Stockpile, ...)` per Stockpile entity (CombatSystem fire-loss); subpass 1 contains at most one `UpdateComponent(Stockpile, ...)` per Stockpile entity (RepairSystem repair-drain). Never two writers to same Stockpile entity in same subpass.

### 10.5 Event emission — 5 tests

27. `structure_repair_started` fires exactly once per repair lifecycle on AddComponent tick.
28. `structure_repaired` fires exactly once per repair lifecycle on completion tick.
29. Both events have `direct_causes=()` empty in v1.
30. Repair lapse does NOT emit `structure_repaired`.
31. Repair lapse does NOT emit a `structure_repair_lapsed` event in v1 (deferred — RepairProgress removal is sufficient evidence; future narrative D-decision may add the event).

### 10.6 Singleton — 3 tests

32. Two `RepairSystem` instances → `SystemContractError` at second register.
33. RepairSystem subclass + RepairSystem → `SystemContractError` at second register (isinstance catches subclass).
34. Single RepairSystem → registers cleanly.

### 10.7 Player-not-privileged — 2 tests

35. Player creature with `ResidentOf(site)` contributes labor in `labor_force` cohort: progress accrues identically to NPC labor.
36. Player creature does NOT trigger early completion or special handling.

### 10.8 No-Gate-1 / no-belief-coupling guards + honest reads (v1.4 amendment v1.4-1) — 11 tests

37. AST grep: `hadar/sim/repair.py` does NOT import `present_population`.
38. AST grep: `hadar/sim/repair.py` does NOT import `settlement_query` types beyond `labor_force` (the named helper). Specifically: NO import of `present_population`, `mouths_to_feed`, `defenders`, `resident_population`, `was_resident_of`, `site_stockpile_quantity`, `settlement_regime`.
38a. **(v1.4 amendment v1.4-1)** Contract test: `RepairSystem.reads == frozenset({Structure, GranaryStorage, Stockpile, PartOfSettlement, RepairProgress, ResidentOf, Vitality, Hunger, SpeciesTraits, Age})`. Honest helper-transitive reads — five labor_force-transitive types declared.
38b. **(v1.4 amendment v1.4-1)** Contract test: `RepairSystem.writes == frozenset({Stockpile, Structure, RepairProgress})`.
39. AST grep: `hadar/sim/repair.py` does NOT import `WitnessLog` / `BeliefIndex` / `BeliefRecord` / `TestimonySystem`.
40. AST grep: `hadar/sim/repair.py` does NOT import `read_belief_inputs` / `WitnessRecord`.
41. AST grep: `RepairSystem.consumes == frozenset()` (no ledger deref).
42. AST grep: `RepairSystem.emits == frozenset({"structure_repair_started", "structure_repaired"})`.
43. AST grep: `RepairSystem` does not appear in any allowlist consumer list for `BeliefIndex` writers.
44. Invariant unit test: `assert_no_undetached_resident_off_site` continues to hold across a 50-tick repair smoke fixture.

### 10.9 D068/D072 helper regression — 4 tests

45. `granaries_for_settlement` filter contract unchanged: returns granaries with `status != "ruined"`.
46. `total_granary_capacity` contract unchanged.
47. `effective_storage_protection` contract unchanged.
48. `structures_by_status(world, site, "ruined")` returns the ruined-with-RepairProgress granary (lifecycle still visible).

### 10.10 Determinism / regression — 4 tests

49. Same seed, same world, same N ticks: identical RepairProgress trajectory, identical Stockpile drain, identical events.
50. No RNG: instrument `ctx.rng` calls during repair tick; expect zero (D084-J trigger guard).
51. Repair completes in deterministic tick count given seed + initial labor + initial stockpile.
52. AST grep: no `ctx.rng` reference in `hadar/sim/repair.py`.

### 10.11 D079 harness regression — slow-tier (existing harness, no new test)

53. `tools/run_phase4_exit_criterion.py` produces verbatim baseline with RepairSystem registered: SUPPLY_CHOKE EMERGENT depth=6, STRUCTURAL_UNDERSUPPLY EMERGENT depth=6, DISTANT_HAMLET ENGINEERED depth=3, 2/3 EMERGENT MET. (Not a new test; uses existing harness gating.)

### 10.12 No-walk inclusion — 2 tests

54. `structure_repair_started` event NOT in any of D076/D078/D079/D080 causal walks (AST + classifier inspection).
55. `structure_repaired` event NOT in any of D076/D078/D079/D080 causal walks.

### 10.13 Subpass discipline (v1.1 amendment v1.1-3) — 6 tests

56. **Empty-on-subpass-0**: instantiate RepairSystem in a fixture where preconditions for repair hold (ruined granary + labor + stockpile); call `system.run(SystemContext(world, tick=T, phase=Phase.REACTION, subpass=0))` directly; assert returned command list is empty `[]`.
57. **Active-on-subpass-1**: same fixture; call `system.run(ctx with subpass=1)`; assert command list is non-empty (AddComponent RepairProgress + EmitEvent structure_repair_started + UpdateComponent Stockpile).
58. **Empty-on-subpass-2-and-beyond**: same fixture, `subpass=2`, `subpass=3`, ... up to `MAX_REACTION_SUBPASSES-1`; assert each call returns `[]`. RepairSystem cannot accrue progress more than once per tick.
59. **No `reaction_cap_hit` from RepairSystem**: full-tick smoke with RepairSystem registered + ruined granary + labor + stockpile; advance one tick via `scheduler.step()`; assert ledger does NOT contain `reaction_cap_hit` event for this tick. REACTION quiets at subpass 2.
60. **No duplicate `structure_repair_started`**: same fixture; advance one tick; assert ledger contains exactly ONE `structure_repair_started` event for the granary, NOT one per subpass.
61. **No duplicate Stockpile drain across subpasses**: same fixture; advance one tick; assert Stockpile.quantity decreased by exactly `MATERIAL_COST_PER_INTEGRITY_TICK`, NOT by `MATERIAL_COST_PER_INTEGRITY_TICK * MAX_REACTION_SUBPASSES`.

### 10.14 Same-tick burn → repair Policy A (v1.1 amendment v1.1-2) — 3 tests

62. **Burn-then-repair-same-tick (Policy A explicit)**: world fixture with intact granary + raid pipeline armed + labor + stockpile. Advance one tick. Subpass 0 fires CombatSystem (granary burns, `structure_destroyed` event lands). Subpass 1 fires RepairSystem (RepairProgress added, `structure_repair_started` event lands). At end of tick: ledger has both events; structure has Structure(status="ruined", integrity=0) AND RepairProgress(started_tick=T).
63. **Ledger ordering Policy A**: in the same fixture, `structure_destroyed.id < structure_repair_started.id` (subpass-0 events commit before subpass-1 events).
64. **Policy A asymmetry**: burn-at-completion-tick is impossible — fixture where granary ruined at T-N, repair would complete at tick T (subpass 1 ruined→intact), AND raid would burn at tick T (subpass 0 needs intact). Setup: at start of tick T, granary is `status="ruined"`. CombatSystem subpass 0 reads `ruined`, predicate-fails (CombatSystem only burns `status="intact"`), returns `[]`. RepairSystem subpass 1 reads `ruined`, completes (flip to `intact`). Tick ends. Earliest re-burn is tick T+1.

### 10.15 Completion-timing rule (v1.2 amendment v1.2-2) — 5 tests

65. **Huge-labor cohort cannot complete on burn tick**: fixture with intact granary armed for burn + labor cohort large enough that `LABOR_PER_WORKER_PER_TICK * labor_count >= REPAIR_COMPLETION_THRESHOLD` + sufficient stockpile after fire-loss. Advance one tick. Subpass 0: granary burns (status→ruined, fire-loss). Subpass 1: RepairSystem reads ruined-state with NO existing RepairProgress, takes the start-only branch (AddComponent RepairProgress + emit `structure_repair_started`); does NOT accrue further; does NOT emit `structure_repaired`. Tick ends with `Structure.status == "ruined"` AND `RepairProgress` present.
66. **structure_repair_started + structure_repaired never same tick same structure**: enumerate ledger after a multi-tick repair lifecycle; assert no tick contains BOTH events for the same structure_id.
67. **Test #20b preserved under high-labor**: across all subpasses of any tick, a given granary entity receives at most one Structure UpdateComponent. Verified under high-labor fixture from #65.
68. **Completion requires PRE-EXISTING RepairProgress**: fixture with no RepairProgress on a ruined granary at tick T phase-start. Advance one tick. Subpass 1 RepairSystem detects no existing RepairProgress, takes start-only branch (AddComponent + emit start, NO complete). Re-run subpass 1 logic with mock context where RepairProgress IS present at phase-start AND `accumulated_labor + LABOR_PER_WORKER_PER_TICK * labor_count >= REPAIR_COMPLETION_THRESHOLD`: complete branch fires (UpdateComponent Structure intact + RemoveComponent RepairProgress + emit `structure_repaired`).
69. **Earliest-completion = T+1**: fixture, granary burns at tick T (Policy A start at T). Threshold tuned so completion happens at T+1. Assert `structure_repaired` fires at tick T+1, NOT tick T. (The T+N general case is covered by tests #19 and #62; this test pins the minimum-distance case explicitly.)

**Total: ~80 unit tests (v1.4: 78 v1.3-baseline + 2 v1.4 reads/writes contract assertions = 80), default-tier, expected runtime < 3s. + existing slow-tier harness re-run.**

---

## 11. Re-open triggers

D084 inherits all D068 + D072 + D078 + D079 triggers. In addition:

| ID | Trigger condition |
|---|---|
| D084-A | New `Structure.status` value introduced (e.g., "under_repair", "damaged-active") without an accompanying capacity-helper amendment in D068. |
| D084-B | `RepairSystem.consumes` becomes non-empty (would couple repair to ledger event consumption — out of v1 scope). |
| D084-C | `RepairSystem.writes` extends beyond `{Stockpile, Structure, RepairProgress}` (adding any other component is a scope violation requiring re-spec). |
| D084-D | `RepairSystem.emits` extends beyond `{"structure_repair_started", "structure_repaired"}`. |
| D084-E | Material model changes from generic Stockpile to multi-resource (introduces new resource kinds) — re-opens scope decision. |
| D084-F | Labor model changes from scalar to per-resident assignment — re-opens scope decision. |
| D084-G | RepairSystem reads `present_population`, `settlement_query` types beyond `labor_force`, OR introduces off-site builders — Gate 1 violation. |
| D084-H | D076/D078/D079/D080 verdict drift caused by D084 (verbatim baseline must hold OR drift documented as deliberate scope outcome). |
| D084-I | RepairSystem reads `WitnessLog` / `BeliefIndex` / `BeliefRecord` / consumes D080/D081 events — substrate-coupling violation. |
| D084-J | RepairSystem introduces RNG. |
| D084-K | `structure_repair_started` / `structure_repaired` enters any of D076/D078/D079/D080 causal walks. |
| D084-L | RepairSystem placed in any `Phase` other than `Phase.REACTION` re-opens D084 (v1.4 amendment v1.4-2). Phase placement is structural to the subpass-disjointness discharge of D074 same-phase-write (§5.2). v1.3's "BOOKKEEPING for the two-phase split fallback" parenthetical is REMOVED — single RepairSystem in `Phase.REACTION` with subpass-1 self-gate is the only locked shape. Future BOOKKEEPING placement OR a split-system design (`RepairLaborAccrualSystem` + `RepairCompletionSystem` etc.) requires a NEW D-decision or a re-spec, not a silent trigger carveout. |
| D084-M | `Structure.status` enum extends beyond `{"intact", "damaged", "ruined"}` (the D068 set). Adding "under_repair" or any new status re-opens both D068 capacity contract AND D084 lifecycle. |
| D084-N | `granaries_for_settlement` filter changes from `status != "ruined"` to anything else (e.g., `status == "intact"`) — would change capacity semantics and require Codex pass + D-decision. |
| D084-O | `RepairProgress` field set extends without D-decision. v1 fields are locked (see §12). |
| D084-P | Repair targets a structure kind other than "granary" without D-decision (wall/workshop/road require their own scope decision). |
| D084-Q | Singleton enforcement weakened (e.g., `type()` instead of `isinstance()`, or removed entirely). |
| D084-R | Repair-completion mutation split across multiple ticks (status flip + RepairProgress remove must be atomic in one LinkedAction; non-atomic completion re-introduces the capacity hazard). |
| D084-S | Player-special predicate added to RepairSystem. |
| D084-T | `MATERIAL_COST_PER_INTEGRITY_TICK` or `LABOR_PER_WORKER_PER_TICK` retuned without D-decision (these are calibration knobs; retune likely needs D079 re-baseline). |
| D084-U | RepairSystem subpass discipline drift (v1.1 amendment v1.1-4). RepairSystem must self-gate `if ctx.subpass != 1: return []`. Removing the gate, gating on a different subpass without explicit policy reframe, OR emitting commands in subpasses 2..MAX-1 (which would risk `reaction_cap_hit`) re-opens D084. Codex review-pass-A pinned this rule because v1 misframed subpass as a scheduler registration target. |
| D084-V | Same-tick burn/repair policy drift away from Policy A (v1.1 amendment v1.1-2). Switching to Policy B (provenance/tick guard disallowing same-tick repair) or Policy C (move repair to a later phase) without a new D-decision re-opens D084. Test #62 + #63 + #64 are the active guards. |
| D084-W | REACTION Stockpile-writer-misclaim drift (v1.2 amendment v1.2-1). v1.1's "REACTION has no Stockpile writer" claim was structurally false (CombatSystem._maybe_burn_structure debits Stockpile at subpass 0). Any future spec edit that re-introduces the false claim, OR any code change that places another Stockpile writer in the same REACTION subpass as RepairSystem (subpass 1), re-opens D084. Test #26d is the active guard. |
| D084-X | Same-tick completion-from-fresh-RepairProgress drift (v1.2 amendment v1.2-2). RepairSystem must NOT complete a `RepairProgress` that was added in the same subpass-1 run. Completion eligibility requires `RepairProgress` visible at REACTION subpass-1 phase-start snapshot. Test #65 + #66 + #67 + #68 + #69 are the active guards. The narrative invariant ("`structure_destroyed` and `structure_repaired` cannot co-occur same tick same structure") is the user-visible expression of this rule. |

---

## 12. Codex consult prompt

```
CONTEXT:
D084 Construction / repair v1 — D068 follow-on, D072 ruined-granary inverse.
Phase 4 producer/mutator milestone after D080-D083 consumer-only chain.

WHAT I'VE BUILT / PROPOSED:
- Capacity/status hazard resolution: Option A (per Codex review verdict).
  Structure.status enum unchanged ({"intact","damaged","ruined"}).
  New narrow component RepairProgress on Structure entity tracks
  accumulated_labor + materials_invested + started_tick.
  Granary stays status="ruined" until completion; D068 helpers
  (granaries_for_settlement, total_granary_capacity,
  effective_storage_protection) untouched. Capacity binary: 0 mid-repair,
  full on completion.
- Phase placement: Phase.REACTION, self-gated to ctx.subpass == 1.
  RepairSystem returns [] on every other subpass. CombatSystem
  (existing) self-gates ctx.subpass == 0. REACTION already has a
  Stockpile writer (CombatSystem._maybe_burn_structure debits
  Stockpile by fire_loss at subpass 0 when burning a granary,
  raid_system.py:441-458). v1.2 corrected the v1.1 false claim;
  D074 same-phase-write rule is discharged by SUBPASS-DISJOINTNESS
  on Stockpile + Structure (each REACTION subpass is its own
  phase-run with its own commit boundary in _run_reaction_phase).
  INTENT=Trade, ACTION=Subsistence, RESOLUTION=ShipmentTransit,
  BOOKKEEPING=Decay are single-pass and unavailable for RepairSystem.
- Same-tick fire-loss → repair-drain ordering: subpass 0
  CombatSystem fire-loss debit commits → subpass 1 RepairSystem
  reads post-fire-loss Stockpile and applies repair-drain debit.
  Insufficient post-fire-loss Stockpile blocks repair start that
  tick.
- Same-tick burn/repair policy: Policy A locked. CombatSystem subpass
  0 burns intact→ruined, commits at subpass-0 end; RepairSystem
  subpass 1 reads committed ruined-state, adds RepairProgress
  (started_tick=ctx.tick), emits structure_repair_started. Ledger
  contains both structure_destroyed (subpass 0) and
  structure_repair_started (subpass 1) in the same tick. Narrative
  artifact accepted as v1 scope; Policy B (provenance guard) and
  Policy C (move to BOOKKEEPING, recreates Stockpile contention with
  StockpileDecaySystem) rejected as more expensive.
- Completion-timing rule: completion requires PRE-EXISTING
  RepairProgress at REACTION subpass-1 phase-start snapshot. A
  RepairProgress added by THIS subpass-1 run is NOT eligible for
  completion in the same run. Earliest structure_repaired event
  is tick T+1 (where T is burn-then-start tick). structure_repair_
  started and structure_repaired cannot co-occur for the same
  structure in the same tick.
- Material model: drain existing Stockpile (resource_kind="forage")
  at fixed cost per accrual tick. NO new resource kind.
- Labor model: scalar via existing labor_force(world, site) named helper.
  No per-resident component. No INTENT decision.
- Singleton enforcement via validate_registration override (D083 v3-3
  pattern): isinstance() check, catches subclasses.
- Repair completion = single LinkedAction: UpdateComponent(Structure,
  status="intact", integrity=full) + RemoveComponent(RepairProgress) +
  EmitEvent(structure_repaired).
- Repair start = AddComponent(RepairProgress, ...) + EmitEvent
  (structure_repair_started).

API SURFACES (from real code, pasted verbatim):
[Section 2.1 — Components: Structure, GranaryStorage, Stockpile,
 PartOfSettlement, ResidentOf, SettlementStatus, SettlementLifecycle]
[Section 2.2 — Helpers: structures_for_settlement,
 granaries_for_settlement, structures_by_status,
 total_granary_capacity, effective_storage_protection]
[Section 2.3 — Helpers: resident_population, present_population,
 mouths_to_feed, labor_force, defenders]
[Section 2.4 — System contracts: SettlementSubsistenceSystem (ACTION),
 StockpileDecaySystem (BOOKKEEPING), ShipmentTransitSystem (RESOLUTION),
 TradeOpportunitySystem (INTENT)]
[Section 2.5 — Scheduler: TickScheduler.register, System.validate_contract,
 System.validate_registration]
[Section 2.6 — REACTION subpass contract: SystemContext.subpass property,
 TickScheduler.step (REACTION branch), TickScheduler._run_reaction_phase
 (every-system-every-subpass loop), MAX_REACTION_SUBPASSES,
 reaction_cap_hit emit shape]
[Section 2.7 — CombatSystem subpass-0 self-gate: raid_system.py:264-267
 verbatim]

WHAT I WANT FROM YOU:
1. Phase placement under engine subpass contract. v1.1 amendment
   reframed phase placement: RepairSystem registers into Phase.REACTION
   (single system, NO split into accrual/completion subsystems) and
   self-gates `if ctx.subpass != 1: return []`. CombatSystem already
   self-gates `if ctx.subpass != 0: return []`. Therefore the two
   systems write Structure (and Stockpile, per v1.2 amendment v1.2-1)
   on DIFFERENT subpasses, never the same. D074 same-phase-write rule
   is discharged structurally (each subpass is its own phase-run with
   its own commit boundary, per hadar/tick.py _run_reaction_phase).
   Confirm: is subpass-disjointness an adequate discharge of the
   same-phase-write rule for BOTH Structure AND Stockpile? My read:
   subpass-disjointness IS structural separation under the engine
   contract; the same argument applies to both components. Confirm.

2. Material model — single-axis (forage) vs multi-axis. Does the
   "forage as construction material" abstraction wart matter at v1
   scope? Or does it justify a `building_materials` Stockpile primitive
   even at v1 cost (D078 supply-dependency walk implications, D068
   helper extension, D072 burn-pipeline extension)?

3. Same-phase-write rule for AddComponent of NEW component type.
   RepairProgress is added (AddComponent) on first tick, then
   UpdateComponent thereafter. Only RepairSystem writes RepairProgress
   — no contention. CreateEntity carve-out (D074 generalizable rule)
   names entity creation as exempt; is AddComponent of a new
   component-type on an existing entity also exempt by the same logic?
   Strict reading would say yes, the carve-out is about entity
   creation only and AddComponent on existing entity is structurally
   distinct. Confirm.

4. D079 verdict prediction. D079 named seeds (SUPPLY_CHOKE,
   STRUCTURAL_UNDERSUPPLY, DISTANT_HAMLET) do not include raid pressure
   (no D072 firing path documented). Therefore no ruined granaries
   in any seed. Therefore RepairSystem never fires. Therefore verbatim
   baseline. Is this prediction correct, or is there a path I'm
   missing where a granary ends up status="ruined" without D072?
   (D068 says burn fires only via raid burn — but I want the explicit
   audit before relying on it.)

5. Failure mode catalog. Stress-test:
   (a) Repair fires concurrent with subsistence collapse — material
       drain tips STRAINED → MARGINAL on a marginal seed.
   (b) Repair starts, settlement abandoned mid-repair (depopulation
       removes labor_force) → RepairProgress lapses, granary stays
       ruined. Persists as evidence of incomplete history.
   (c) Granary repaired, raid burns it again, repair fires again.
       Multiple repair cycles in one seed. Material drain across
       cycles. Any emergence-relevant pattern?
   (d) Player-as-only-resident contributes 1 labor/tick. Solo
       player-driven slow rebuild. Does this work mechanically as
       intended?
   (e) Repair-during-emigration: residents emigrating reduce labor
       force, slowing repair to lapse threshold. Acceptable.

6. Singleton vs. commutative merge. RepairSystem writes whole-component
   UpdateComponent(Structure). Is singleton the right v1 shape, or
   is there a case where multiple RepairSystem instances (e.g., one
   per structure-kind) would be valid? Phase-3 first lock pins
   one-granary-per-settlement, so singleton is sufficient for v1.
   Forward look: phase-4 walls/workshops add new structure kinds —
   does that reshape into per-kind RepairSystem instances? My
   current preference: stay singleton, branch on `kind` inside a
   single system. Confirm.

7. Atomic completion structure. RepairCompletion = single LinkedAction
   with UpdateComponent(Structure) + RemoveComponent(RepairProgress) +
   EmitEvent(structure_repaired). Is LinkedAction the right primitive
   here, or should this be a Ref(key)/EventRef() pattern (D071/D072)?
   Single LinkedAction without symbolic-handle refs is sufficient
   because the structure_handle is known statically. Confirm.

8. Event causality. v1 ships structure_repair_started and
   structure_repaired with empty direct_causes=(). Is this honest
   (cause is "ruined-state + labor + materials", not a single upstream
   event), or should structure_repaired wire direct_causes to the
   prior structure_destroyed event that created the ruined state?
   v1 says no — wiring would couple D084 to D068 burn pipeline as
   load-bearing causality, which is a phase-4 narrative concern not
   a v1 primitive.

9. Test count and coverage. ~80 unit tests in §10 plus existing
   slow-tier harness re-run. Is this sufficient for v1 ship-grade?
   Anything missing that would catch a non-obvious regression?

10. Generalizable rule promotion. Promote at SHIP time:
    "Producer/mutator milestones in a long consumer-only substrate
     chain require explicit D079 (or equivalent phase-exit harness)
     re-baseline acknowledgement as part of D-decision scope, not
     post-hoc. Verbatim baseline is the preferred outcome but not
     the assumed outcome." Worth promoting? Better wording?

11. Subpass-architecture acceptability (v1.1 amendment v1.1-1 +
    v1.1-2). The full proposed RepairSystem subpass policy is:
      a. RepairSystem.phase = Phase.REACTION.
      b. RepairSystem.run starts with `if ctx.subpass != 1: return []`.
      c. CombatSystem (existing) starts with `if ctx.subpass != 0:
         return []`.
      d. Subpass 0: CombatSystem writes Structure (intact→ruined),
         emits structure_destroyed, commits.
      e. Subpass 1: RepairSystem reads committed Structure state
         (including any subpass-0 burns this tick), adds/updates
         RepairProgress, drains Stockpile, optionally completes
         (Structure ruined→intact + remove RepairProgress), emits
         structure_repair_started or structure_repaired. Commits.
      f. Subpass 2..MAX-1: both systems return []. REACTION quiets;
         no reaction_cap_hit.
      g. Same-tick burn-then-repair (Policy A) is intended behavior:
         a granary burned at subpass 0 of tick T can have RepairProgress
         added at subpass 1 of tick T (started_tick=T).
      h. Singleton enforced via validate_registration override
         (isinstance, catches subclasses).

    Questions:
    11a. Is (a)+(b) the engine-correct way to express "RepairSystem
         fires once per tick at subpass 1"? Or would you prefer an
         alternative shape (e.g., a wrapper system that decides
         dispatch by subpass, leaving RepairSystem subpass-agnostic)?
    11b. Is (g) acceptable narratively + architecturally for v1, or
         does the same-tick burn-then-repair create a downstream
         narrative consumer hazard (e.g., a future site-news consumer
         producing "burned and rebuilt the same day" gibberish)?
         I argue Policy A is the cheapest correct shape and any
         narrative weirdness is bounded to one tick. Push back if
         you disagree.
    11c. Confirm the subpass-disjointness argument structurally
         discharges D074 same-phase-write. CombatSystem and
         RepairSystem write Structure in DIFFERENT subpasses. Each
         subpass is its own commit boundary in _run_reaction_phase.
         Therefore no two systems write the same Structure component
         in the same subpass-snapshot. ✓ ?
    11d. Is the cap-hit non-trigger argument complete? RepairSystem
         emits commands only on subpass 1. Subpass 2 reads post-
         subpass-1 state, but RepairSystem self-gate fails, returns
         []. CombatSystem self-gate fails, returns []. Engine early-
         exits on no commands. No cap-hit. ✓ ?

12. Stockpile contention + completion timing (v1.2 amendments
    v1.2-1 + v1.2-2).

    12a. CombatSystem._maybe_burn_structure debits Stockpile at
         subpass 0 (raid_system.py:441-458). RepairSystem debits
         Stockpile at subpass 1. Different subpasses, different
         commit boundaries. Confirm subpass-disjointness fully
         discharges D074 same-phase-write for Stockpile, identical
         to the Structure case. (Side-note: CombatSystem.writes
         declares {Vitality, PendingFatalWound, RaidParticipant,
         RaidCohort, Structure} — Stockpile is NOT declared, but
         _maybe_burn_structure DOES emit UpdateComponent(Stockpile,
         ...). That's a CombatSystem contract-vs-runtime mismatch
         outside D084 scope; flagging here in case you want it
         addressed alongside.)
    12b. Same-tick fire-loss → repair-drain ordering: subpass 0
         fire_loss = (protected_slice * fire_loss_fraction) // 10000
         commits; subpass 1 reads post-fire-loss Stockpile and
         applies MATERIAL_COST_PER_INTEGRITY_TICK debit. Final
         tick Stockpile = phase-start - ration_used + harvest +
         arrival - fire_loss - repair_drain - decay. If post-fire-
         loss Stockpile < MATERIAL_COST, repair start is BLOCKED
         that tick (preconditions fail). Earliest start is the
         next tick where Stockpile recovers. Acceptable as v1
         shape, or do you want a different policy (e.g., partial
         drain to whatever is available)?
    12c. Completion-timing rule + initial RepairProgress shape.
         Two sub-decisions, both structurally load-bearing:

         (i) Completion-timing rule: completion requires PRE-EXISTING
             RepairProgress at subpass-1 phase-start snapshot. A
             RepairProgress added by THIS subpass-1 run is NOT
             eligible for completion in the same run. Earliest
             structure_repaired = tick T+1 where T = burn-then-start
             tick. structure_repair_started and structure_repaired
             cannot co-occur for the same structure in the same tick.
             Implementation: branch on `existing_progress = world.
             get_component(granary_handle, RepairProgress)`; if
             None, start-only branch; else accrue + maybe complete
             branch. Confirm.

         (ii) Initial RepairProgress record shape — Shape S1 vs
              Shape S2. v1.3 spec locks Shape S1 (drain-on-start):

              Shape S1: start IS an accrual tick. AddComponent
                with materials_invested = MATERIAL_COST_PER_
                INTEGRITY_TICK, accumulated_labor = 0,
                started_tick = ctx.tick, last_accrual_tick =
                ctx.tick. Stockpile drained by MATERIAL_COST at
                subpass-1 commit. accumulated_labor = 0 is the
                structural guarantee that same-tick start cannot
                complete (regardless of labor_count).

              Shape S2 (alternative): start is NOT an accrual
                tick. AddComponent with materials_invested = 0,
                accumulated_labor = 0, started_tick = ctx.tick,
                last_accrual_tick = ctx.tick. NO Stockpile drain
                at start; first drain is tick T+1.

              v1.3 picks S1 because:
                - symmetry (every repair tick consumes one
                  MATERIAL_COST, no start-tick special case);
                - test alignment (existing #26a/#26b/#26c all
                  assume drain-on-start);
                - determinism cleanness (materials_invested =
                  (ctx.tick - started_tick + 1) * MATERIAL_COST
                  exactly, no off-by-one);
                - structural completion-timing guarantee
                  (accumulated_labor=0 at start, not labor*per_
                  worker, makes same-tick start→complete
                  structurally impossible regardless of any
                  labor or threshold tune).

              Acceptable, or do you prefer S2 (and accept tests
              #26a/#26b/#26c rewrite + asymmetric start semantics)?
              My read: S1 is the cheaper invariant. Push back if
              S2 is meaningfully better.

         (iii) Edge case: what if `MATERIAL_COST_PER_INTEGRITY_TICK
               > post-fire-loss Stockpile.quantity` AND the start
               tick is the burn tick? v1.2 says: start blocked
               that tick (preconditions fail), no AddComponent,
               no Stockpile drain (other than fire_loss already
               committed at subpass 0). Earliest start tick is
               the next tick where Stockpile recovers. Confirm.
    12d. v1.2 verdict prediction. Does v1.2 correctly resolve
         BLOCKER 1 (Stockpile writer claim) and BLOCKER 2
         (completion timing under-specification) in your view?
         Are there residual issues in §5.1, §5.2, §5.4, §5.8, §6.4,
         §10.4 (#26a-#26d), §10.15 (#65-#69), §11 (D084-W +
         D084-X)?

CONSTRAINT:
- Gate 1 stays untouched. RepairSystem must not introduce off-site
  movement or settlement_query usage beyond labor_force().
- D080→D081→D082→D083 consumer-only chain stays untouched. RepairSystem
  must not consume those event kinds nor write into their substrates.
- D079 verdict drift is an explicit ship gate. Verbatim baseline OR
  documented-deliberate-drift, no third option.
- D084 events stay out of D076/D078/D079/D080 causal walks.
- Singleton via validate_registration / isinstance, not type().
- Determinism preserved: no RNG.
- Player-not-privileged.
```

---

## Appendix A: Locked constants (proposed, subject to Codex tune)

```python
# hadar/sim/repair.py
LABOR_PER_WORKER_PER_TICK              = 10      # progress units per worker per tick
MATERIAL_COST_PER_INTEGRITY_TICK       = 5       # Stockpile.quantity drained per accrual tick
MIN_LABOR_FOR_REPAIR                   = 1       # min labor_force size to accrue progress
REPAIR_LAPSE_TICKS                     = 5       # consecutive zero-labor or zero-material ticks before lapse
REPAIR_COMPLETION_THRESHOLD            = 1000    # accumulated_labor needed for completion
GRANARY_RESTORED_INTEGRITY             = 10000   # Structure.integrity on completion
```

Calibration: at LABOR_PER_WORKER_PER_TICK=10 and 16-resident settlement (D079 default), repair completes in `1000 / (10*16) ≈ 7 ticks`. Material drain over 7 ticks at 5/tick = 35 stockpile units (against typical 40000 stockpile mass). Negligible at D079 scale; meaningful at MARGINAL settlement scale. Codex confirm/retune.

## Appendix B: Surface symbol exports

Exports added to `hadar/sim/__init__.py`:

- `RepairSystem`
- `RepairProgress` (component)
- `LABOR_PER_WORKER_PER_TICK`
- `MATERIAL_COST_PER_INTEGRITY_TICK`
- `MIN_LABOR_FOR_REPAIR`
- `REPAIR_LAPSE_TICKS`
- `REPAIR_COMPLETION_THRESHOLD`
- `GRANARY_RESTORED_INTEGRITY`

`Structure` retains its existing export with status enum unchanged.

## Appendix C: `RepairProgress` component shape (v1 lock, v1.2 initial-values lock)

```python
@dataclass(frozen=True, slots=True)
class RepairProgress:
    """D084 v1: per-structure repair lifecycle accumulator.

    Lives on the Structure entity. Added (AddComponent) when RepairSystem
    starts repair on a ruined granary in subpass 1; updated
    (UpdateComponent) each subsequent accrual tick; removed
    (RemoveComponent) atomically with Structure.status flip to "intact"
    on completion.

    Field set is locked at v1 — D084-O trigger fires on extension.
    """
    accumulated_labor: int       # 0..REPAIR_COMPLETION_THRESHOLD
    materials_invested: int      # cumulative Stockpile.quantity drained
    started_tick: int            # tick on which RepairProgress was added
    last_accrual_tick: int       # tick of most recent labor accrual (lapse detection)
```

Four fields. NO `under_repair_status_marker`. NO `expected_completion_tick`. NO `assigned_workers` list. The narrow shape is the load-bearing scope discipline.

**Initial-values lock at start tick** (v1.3 amendment v1.3-1, Shape S1, §5.8.1):

```python
RepairProgress(
    accumulated_labor=0,                                  # NO labor credited at start
    materials_invested=MATERIAL_COST_PER_INTEGRITY_TICK,  # one tick of materials drained at start
    started_tick=ctx.tick,
    last_accrual_tick=ctx.tick,                           # start counts as first accrual tick
)
```

Same-tick subpass-1 commits include three commands:
1. `AddComponent(granary_handle, RepairProgress(...))` — record above.
2. `UpdateComponent(stockpile_handle, replace(sp, quantity=sp.quantity - MATERIAL_COST_PER_INTEGRITY_TICK))` — drain-on-start.
3. `EmitEvent("structure_repair_started", payload)`.

`accumulated_labor=0` at start IS the structural completion-timing guarantee: regardless of `labor_count`, start cannot reach `REPAIR_COMPLETION_THRESHOLD`. Labor accrual begins at the NEXT tick (subpass 1 of T+1) where `existing_progress is None` evaluates False and the accrue+maybe-complete branch runs.

**Invariant**: `materials_invested == (ctx.tick - started_tick + 1) * MATERIAL_COST_PER_INTEGRITY_TICK` until completion (assuming no lapse). With Shape S2 (no-drain-on-start, alternative rejected by v1.3), the invariant would be off-by-one: `materials_invested == (ctx.tick - started_tick) * MATERIAL_COST_PER_INTEGRITY_TICK`. Off-by-one is fence-post-bug bait — v1.3 picks the symmetric S1 shape.

## Appendix E: Implementation watchlist (v1.3 lock)

Active during impl session. NOT spec gaps — these are watchpoints, not blockers.

1. **`CombatSystem.writes` contract-vs-runtime mismatch (NON-D084-SCOPE, tracked).**
   `hadar/sim/raid_system.py:260` declares:
   ```python
   writes = frozenset({Vitality, PendingFatalWound, RaidParticipant, RaidCohort, Structure})
   ```
   But `_maybe_burn_structure` (raid_system.py:441-458) emits:
   ```python
   stockpile_debit = UpdateComponent(
       sp_handle,
       replace(sp, quantity=sp.quantity - loss),
   )
   ```
   `Stockpile` is NOT in the declared `writes` set. Latent contract drift in CombatSystem itself — pre-D084. Either:
   (a) the engine does not strictly enforce `writes` at runtime (Codex confirm via tick.py inspection), OR
   (b) `Stockpile` should be added to `CombatSystem.writes` as part of the D072 burn-pipeline lock (a D072 closeout fix, not D084).
   **Watchpoint**: D084 implementation MUST NOT silently fix this without acknowledgement. If the fix lands as part of D084 PR, it must be called out explicitly in commit message and HANDOFF, AND a brief note must land in the D072 entry of DECISIONS.md (or as a NEW closeout-fix entry under 2026-05-03 D072). Do NOT make the fix invisible. **The D084 spec does NOT depend on this fix** — D084 works with or without `Stockpile` in `CombatSystem.writes` because subpass-disjointness is the runtime discharge, not the contract-set discharge. But the latent mismatch should not survive D084 implementation work without resolution.

2. **`accumulated_labor=0` at start preserved (Shape S1 invariant).**
   Implementation may accidentally credit start-tick labor (e.g., copying the accrue branch's `accumulated_labor + LABOR_PER_WORKER_PER_TICK * labor_count` into the start branch). That collapses the structural completion-timing guarantee. **Watchpoint**: test #65 (huge-labor cohort cannot complete on burn tick) is the active guard; AST review of `RepairSystem.run()` start branch must not assign non-zero `accumulated_labor`.

3. **Drain-on-start preserved (Shape S1 invariant).**
   Implementation may accidentally skip start-tick Stockpile drain (e.g., gating drain on `existing_progress is not None`). That breaks invariant `materials_invested == (ctx.tick - started_tick + 1) * MATERIAL_COST_PER_INTEGRITY_TICK`. **Watchpoint**: tests #26a + #26b are the active guards.

4. **Pre-existing-RepairProgress completion-eligibility check.**
   Implementation must read `existing_progress = world.get_component(...)` and branch on `is None`. NOT branch on the same `accumulated_labor` value computed in-flight. **Watchpoint**: test #65 + #67 + #68 + #69 are the active guards. AST review confirms branch reads world state, not in-flight commands.

5. **Singleton enforcement via `isinstance()` not `type()`.**
   D083 v3-3 lesson. **Watchpoint**: tests #32, #33, #34 in §10.6 are the active guards.

6. **Subpass self-gate placement.**
   `if ctx.subpass != 1: return []` MUST be the FIRST line of `RepairSystem.run()`, before any state read. A late self-gate would make RepairSystem do per-subpass work even if no commands emit. **Watchpoint**: tests #56, #57, #58, #59, #60, #61 are the active guards.

7. **D079 verdict preservation.**
   Verbatim baseline OR documented-deliberate-drift, no third option. **Watchpoint**: D084-H trigger; harness re-run with `tools/run_phase4_exit_criterion.py` and full slow-tier under low-noise conditions before any commit. HANDOFF L294-306 9:37 over-ceiling reading must be cleared by a sub-8:00 confirmed run.

8. **AST guards against Gate-1 / Belief / Testimony / WitnessLog coupling.**
   §10.8 #37–#44. Tests run AT IMPLEMENTATION TIME against real `hadar/sim/repair.py`; they MUST pass before D084 SHIPPED claim.

## Appendix D: Files touched (proposed)

**Production**:
- `hadar/sim/repair.py` — NEW. `RepairSystem`, `RepairProgress`, constants.
- `hadar/sim/settlement.py` — extends imports if `RepairProgress` lives in components module (alternatively, lives in repair.py for narrow scope).
- `hadar/sim/__init__.py` — export additions.

**Tests**:
- `tests/test_d084_repair.py` — NEW. ~80 tests.
- `tests/test_d068_granary.py` — UNCHANGED. Helper contracts unaltered (Option A invariant).
- `tests/test_d072_raid.py` — UNCHANGED. Burn pipeline unaltered.

**Tools / harness**:
- `tools/run_phase4_exit_criterion.py` — register `RepairSystem` (single instance, `Phase.REACTION`; subpass-1 self-gate is internal to the system) for D079 regression evidence (analog of D082/D083 closeout).

**Spec / decision**:
- `D084_SPEC_DRAFT.md` — this file.
- `DECISIONS.md` — D084 entry to be appended ONLY after Codex GREEN-LIGHT and human approval.

---

## Pre-end checklist (v1.4)

- **Capacity/status blocker resolution (v1)**: **Option A chosen** (per Codex review verdict A). `Structure.status` enum unchanged at `{"intact", "damaged", "ruined"}`. NO new "under_repair" status. Repair progress lives in narrow `RepairProgress` component on Structure entity. D068 capacity helper contract untouched.
- **Subpass-semantics blocker resolution (v1.1 amendment)**: **engine-correct shape locked**. RepairSystem registers into `Phase.REACTION` and self-gates `if ctx.subpass != 1: return []`. CombatSystem retains its existing self-gate `if ctx.subpass != 0: return []` (raid_system.py:266). Subpass-disjointness structurally discharges the D074 same-phase-write rule because each subpass is its own commit boundary in `_run_reaction_phase`. **No claim that RepairSystem can be "registered into subpass 1"** — the engine has no such API.
- **Stockpile-writer + completion-timing blocker resolution (v1.2 amendment)**: REACTION already has a Stockpile writer (CombatSystem fire-loss debit at subpass 0, raid_system.py:441-458). v1.2 corrects v1.1's false "no Stockpile writer in REACTION" claim. Subpass-disjointness on Stockpile (CombatSystem subpass 0 fire-loss debit; RepairSystem subpass 1 repair-drain debit) discharges D074 same-phase-write — same shape as the Structure case. Subpass 1 reads post-fire-loss Stockpile; if `< MATERIAL_COST_PER_INTEGRITY_TICK`, repair start blocked that tick. Completion-timing rule locked: PRE-EXISTING RepairProgress at subpass-1 phase-start snapshot is the only completion-eligible record. Earliest `structure_repaired` = tick T+1 where T = burn-then-start tick. `structure_repair_started` and `structure_repaired` cannot co-occur for the same structure in the same tick.
- **Initial RepairProgress shape S1 lock (v1.3 amendment v1.3-1)**: §5.8.1 NEW. Start tick = drain-only (NO labor credited). Initial values `accumulated_labor=0`, `materials_invested=MATERIAL_COST_PER_INTEGRITY_TICK`, `started_tick=ctx.tick`, `last_accrual_tick=ctx.tick`. Three subpass-1 commit commands: AddComponent + UpdateComponent Stockpile drain + EmitEvent. `accumulated_labor=0` at start is the structural completion-timing guarantee — same-tick start→complete is impossible regardless of labor_count. Symmetric invariant: `materials_invested == (ctx.tick - started_tick + 1) * MATERIAL_COST_PER_INTEGRITY_TICK`. Codex Q12c (ii) explicitly challenges S1 vs S2.
- **Implementation watchlist (v1.3 amendment v1.3-2)**: Appendix E NEW. 8 watchpoints for impl session, including `CombatSystem.writes` contract-vs-runtime mismatch (NON-D084-SCOPE but tracked — silent fix prohibited; explicit acknowledgement required if fixed alongside). Watchlist preserves D083 spec-pass discipline.
- **Same-tick burn/repair policy**: **Policy A locked** — same-tick repair start after burn is intended behavior. Tests #62, #63, #64 are the active guards.
- **Stale references purged (v1.2 amendment v1.2-3)**: "RepairCompletionSystem", "RepairLaborAccrualSystem", "register RepairSystem in REACTION subpass 1", "REACTION is the only/sole phase with no existing Stockpile writer" — all removed or rewritten. Single RepairSystem in `Phase.REACTION` with subpass-1 self-gate is the only locked shape.
- **Test count**: ~80 unit tests total (v1: ~55 → v1.1: ~64 → v1.2: ~78 → v1.4: ~80). +4 fire-loss interaction tests (#26a–#26d in §10.4). +5 completion-timing tests (#65–#69 in §10.15). +2 v1.4 reads/writes contract assertions (#38a + #38b in §10.8).
- **Re-open triggers**: D084-A through D084-X. v1.2 adds D084-W (Stockpile-writer-misclaim drift) and D084-X (same-tick completion-from-fresh drift).
- **Codex consult prompt**: Q1 reframed for engine-correct phase placement (covers Stockpile + Structure subpass-disjointness); Q11 covers subpass architecture sub-questions (11a–11d); Q12 NEW covers Stockpile contention + completion timing (12a–12d). API surface paste reference updated to include §2.6 (REACTION subpass contract) + §2.7 (CombatSystem self-gate).
- **Gate-1 cleanliness**: D084 v1.4 is **Gate-1-clean**. RepairSystem `reads` declared honestly per D082 closeout discipline (v1.4 amendment v1.4-1, see §5.5.1) as `frozenset({Structure, GranaryStorage, Stockpile, PartOfSettlement, RepairProgress, ResidentOf, Vitality, Hunger, SpeciesTraits, Age})` — the last five are helper-transitive via `labor_force()` (`resident_population` reads `ResidentOf`; `mouths_to_feed` reads `Vitality` + `Hunger`; `labor_force` reads `SpeciesTraits` + `Age` for maturity check). NO `present_population` import, NO off-site movement, NO `settlement_query` types beyond `labor_force`. The `assert_no_undetached_resident_off_site` invariant is preserved across all v1.4 amendments. Gate 1 = "off-site activity / mobile residents". Reading on-site residency components via `labor_force` is exactly what D062 named helpers were designed to enable, NOT a Gate-1 expansion.
- **No-coupling preservation**: WitnessLog / BeliefIndex / TestimonySystem coupling — none. D080→D081→D082→D083 chain untouched. `RepairSystem.consumes = frozenset()`. `RepairSystem.emits = frozenset({"structure_repair_started", "structure_repaired"})`.
- **No-walk inclusion preservation**: `structure_repair_started` and `structure_repaired` MUST NOT enter D076/D078/D079/D080 causal walks. D084-K trigger active.
- **D083 dirty baseline impact (unchanged)**: D083 dirty tree does NOT block this v1.4 spec amendment. It DOES block D084 implementation and D084 commit — D083 must be committed first to give D084 a clean baseline for the D079 harness regression comparison and a clean revert path. Per HANDOFF L294-306, slow-tier rerun-before-push gate also applies before any D084 implementation work begins.

*End of D084 SPEC DRAFT v1.4. NO IMPLEMENTATION. NO DECISIONS.md APPEND. NO COMMIT. Stop here.*
