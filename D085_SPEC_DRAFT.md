# D085 SPEC DRAFT v1.0 — Site-news v0
## Site-anchored objective record/index of physical-history events at settlements; intra-site; bounded source-kind set; no causal-walk inclusion.

**Status:** DRAFT v1.1 (post spec-review pass — review blockers B1-B5 applied 2026-05-07)
**Predecessor:** v1.0 (post-Codex consult AMEND, Codex blockers 1-4 applied)
**Codex thread:** `019e0351-2cb5-7291-aee6-6b919dc3f561` (model gpt-5.5 high reasoning, AMEND verdict, 4 blockers + 8 forward triggers + 3 hidden failure modes)
**Authoritative reference state:** `09b8dae7cc1b05abd188df0dc02793570c94aa86` on `main`/`origin/main`. D079 baseline verbatim: SUPPLY_CHOKE EMERGENT depth=6, STRUCTURAL_UNDERSUPPLY EMERGENT depth=6, DISTANT_HAMLET ENGINEERED depth=3 (2/3 EMERGENT → MET).

---

## 1. Decision and non-goals

**Decision:** introduce a place-axis index (`SiteNewsLog`) of physical-history events at settlements, populated by a BOOKKEEPING system reading the objective ledger via a deterministic global cursor, with a per-kind site-resolution dispatch table and a strictly bounded source-kind allowlist.

**Goal (single):** make the producer cluster D068 / D070 / D071 / D072 / D084 + D062 lifecycle queryable per settlement without (a) becoming a second ledger, (b) collapsing creature-relative observer boundaries, or (c) participating in any D076 / D078 / D079 / D080 causal walk.

**Non-goals (explicit):**
- Observer-relative interpretation. (Belief / Testimony territory.)
- Creature-axis perception. (Witness territory.)
- Cross-site propagation. (Rumor territory; blocked on D083-A lineage redesign.)
- D080 faction event consumption. (Defer to D086 with explicit honesty filter.)
- D078 supply event consumption. (D079 harness territory.)
- New ledger event kinds. (`emits = frozenset()`.)
- Player UI / notification surface.
- Off-site activity (Gate 1).
- Multi-hop / cross-site / network propagation.
- INTENT cognition or any behavior read.

---

## 2. Codex consult result summary

**Verdict:** AMEND. Concept architecturally sound. Four contract mismatches with the actual code identified; all verified against source and applied below. Amendments inline at §3, §4, §5, §6, §7, §11.

### 2.1 Blockers applied

**BLOCKER 1 — Same-phase BOOKKEEPING commit boundary.** `RaidReturnSystem.phase = Phase.BOOKKEEPING` (`raid_system.py:498`). `world.ledger.by_tick(ctx.tick)` at a peer BOOKKEEPING system's `run()` call sees only ACTION/RESOLUTION/REACTION events from this tick, because `_run_phase` collects all `run()` snapshots BEFORE any commits. `raid_concluded` (BOOKKEEPING) is invisible same-tick to a peer BOOKKEEPING reader. **Resolution:** global ingestion cursor + heterogeneous lag (§5.4). Same-tick for ACTION/RESOLUTION/REACTION-source events, T+1 lag for BOOKKEEPING-source events.

**BLOCKER 2 — Component naming.** `SettlementSite` does NOT exist. Real settlement-site components: `SettlementIdentity` (identity, `name`, `founded_at_tick`, `founded_by_event`, `initial_residents`) and `SettlementLifecycle` (`status: SettlementStatus`, `since_tick`, `caused_by_event`). Site entities query as `(SettlementIdentity, SettlementLifecycle)`. **Resolution:** `SiteNewsLog` is hosted on entities carrying both `SettlementIdentity` and `SettlementLifecycle`. Persists across `SettlementLifecycle.status == ABANDONED` for narrative archaeology — site entity is not destroyed at abandonment (only status flips).

**BLOCKER 3 — `wounded` cannot be residency-exact.** `wounded` payload at `raid_system.py:380-384` and `predation.py:339,391` is `{raid_id, attacker_id, victim_id}` — NO `was_resident_of` field. Predation can also wound lethally in ACTION → DeathSystem destroys victim in RESOLUTION → BOOKKEEPING `ResidentOf` lookup fails. **Resolution:** D085 v1 INCLUDES `died` (residency-gated by `event.payload["was_resident_of"]`, present per D069 snapshot-before-destroy contract); D085 v1 EXCLUDES `wounded`. Re-open trigger D085-U for `wounded` payload extension.

**BLOCKER 4 — Per-kind site-resolution dispatch corrections.** Verified against actual emit code:
- `raid_initiated` (`raid_system.py:221-226`): payload `origin_settlement` and `target_settlement` are `(id, generation)` handle-tuples. BOTH sites record.
- `raid_concluded` (`raid_system.py:548-556`): actor=cohort_handle, payload has `cohort_id` only — must dereference `RaidCohort.origin_settlement` and `.target_settlement` from the cohort entity.
- `absorbed` (`settlement_system.py:643-652`): payload `origin_site_id` and `destination_site_id` are `(id, generation)` handle-tuples. BOTH sites record.
- `settlement_founded` (`settlement_system.py:983-989`): actor=founder (creature), payload `site_id = Ref("site")` resolves to the new SettlementIdentity-carrying handle.
- `settlement_abandoned` (`settlement_system.py:348`): actor=site entity itself.
- `structure_destroyed` / `structure_repair_started` / `structure_repaired`: subject structure entity has `PartOfSettlement(settlement)`.
- `died`: `event.payload["was_resident_of"]` if set, else NO site records.

### 2.2 Hidden failure modes named by Codex

- **Whole-component write clobbering** if two `SiteNewsSystem` instances UpdateComponent the same `SiteNewsLog`. Singleton enforcement is mandatory, not optional. Mirrors D083 / D084 invariant.
- **Re-recording after pruning** if iteration uses `ledger.all()` without a durable monotone watermark. The cursor must NOT walk back over pruned ids.
- **D079 drift via timing/perf/imports** if SiteNewsSystem is registered in the harness and either (a) introduces enough work to perturb timing, (b) writes components classifiers can read, or (c) imports symbols that classifier modules accidentally reach via re-export. Mitigation: AST guards on classifier files (§9).

### 2.3 Forward triggers added by Codex

D085-O through D085-V appended to §12.

---

## 3. Hard constraints (locked, do not relitigate)

| # | Constraint |
|---|---|
| C1 | Objective place-axis. NOT WitnessLog, NOT BeliefIndex, NOT Testimony. |
| C2 | `emits = frozenset()`. Zero new ledger event kinds. |
| C3 | Records are bounded INDEX entries `(event_id, event_kind, recorded_at_tick, anchor)`. NO payload snapshots. |
| C4 | NEVER enters D076 / D078 / D079 / D080 causal walks. AST guards mandatory (§9). |
| C5 | No INTENT reads. No behavior reads. No RNG. No `present_population` / Gate 1. |
| C6 | Player-not-privileged. |
| C7 | Singleton `SiteNewsSystem` enforced via `validate_registration` + `isinstance()`. |
| C8 | `SiteNewsLog` hosted only on `(SettlementIdentity, SettlementLifecycle)`-carrying entities. |
| C9 | No D080 faction events in v1. No D078 supply events in v1. No `wounded` in v1. |
| C10 | Deterministic ingestion: monotone global cursor, no RNG. |

---

## 4. Data model

```python
# hadar/sim/site_news.py

# Locked v1 anchor enum-string. Per-kind site-resolution dispatch table
# (§7) chooses which anchor a SiteNewsRecord carries. Anchor is a coarse
# narrative label, NOT a primary key — primary key is (site_handle, event_id).
ANCHOR_STRUCTURE: str = "structure"            # structure_destroyed / repair_started / repaired
ANCHOR_RAID_LOCAL: str = "raid_local"          # raid_initiated / raid_concluded; both origin and target
ANCHOR_MEMBERSHIP: str = "membership"          # absorbed (origin and destination)
ANCHOR_LIFECYCLE: str = "lifecycle"            # settlement_founded, settlement_abandoned
ANCHOR_MORTALITY: str = "mortality"            # died with was_resident_of

SITE_NEWS_ANCHORS: frozenset[str] = frozenset({
    ANCHOR_STRUCTURE,
    ANCHOR_RAID_LOCAL,
    ANCHOR_MEMBERSHIP,
    ANCHOR_LIFECYCLE,
    ANCHOR_MORTALITY,
})


@dataclass(frozen=True, slots=True)
class SiteNewsRecord:
    """One physical-history event recorded at a settlement.

    Index entry, NOT a payload snapshot. Dereference via
    ``world.ledger.get(event_id)`` for full event detail. Mirrors D082's
    deref-by-id discipline (`read_belief_inputs`).

    Field set is locked at v1 — D085-P trigger fires on extension.
    """
    event_id: int
    event_kind: str
    recorded_at_tick: int
    anchor: str  # one of SITE_NEWS_ANCHORS


@dataclass(frozen=True, slots=True)
class SiteNewsLog:
    """Place-axis index on a settlement site entity. Bounded oldest-first.

    Hosted only on entities carrying both ``SettlementIdentity`` and
    ``SettlementLifecycle``. Persists through ``SettlementLifecycle.status
    == ABANDONED`` (the site entity is not destroyed; only status flips).

    Records are sorted oldest-first by ``(recorded_at_tick, event_id)``
    for stable iteration. Pruning drops oldest first.
    """
    records: tuple[SiteNewsRecord, ...]


@dataclass(frozen=True, slots=True)
class SiteNewsCursor:
    """Singleton component on a dedicated cursor host entity. Tracks the
    highest ledger event id D085 has examined.

    Monotone non-decreasing by construction. Advances at the end of every
    SiteNewsSystem.run() to ``max(visible_event_id_at_phase_start)``.
    Initial value: -1 (no events ingested).

    BLOCKER-1 mechanism: at BOOKKEEPING phase-start of tick T, peer-
    BOOKKEEPING events from tick T are NOT yet committed to the ledger,
    so they fall outside the visible prefix. They become visible at
    BOOKKEEPING phase-start of tick T+1 and are recorded with
    ``recorded_at_tick = T+1``. ACTION / RESOLUTION / REACTION events
    from tick T are committed before BOOKKEEPING runs and are recorded
    same-tick with ``recorded_at_tick = T``.
    """
    last_event_id_seen: int  # -1 = never ingested
```

**Cursor host: dedicated component on a singleton entity (v1.1 LOCKED).**

Spec-review B3 rejected `World.resources` placement. `World.resources` is direct mutation outside the phase-commit pipeline (`world.set_resource(...)` is not a `Command`). That violates the "systems do not mutate world directly" invariant locked at phase 0. The cursor MUST be a `Component` on an `Entity`, advanced via `UpdateComponent` so it routes through `TickScheduler._commit`.

**Locked shape:**
- One singleton entity, conventionally named the *world cursor host*. Created at world bootstrap via `bootstrap_site_news(world)` helper (§11.4).
- Carries `SiteNewsCursor` as its first component. Future world-level cursor systems may co-locate additional cursor components on the same entity (forward-compatibility); D085 does NOT speculate on those — re-open trigger D085-W if cursor host moves.
- Not in `EntityRegistry` archetype tables — discovered by `world.query(SiteNewsCursor)` returning exactly one tuple (assertion in tests §10).
- Persistence: snapshot-serializable (frozen dataclass on a normal entity); deterministic.

**Why a helper, not lazy auto-create.** A lazy `if cursor missing: emit CreateEntity` path inside `SiteNewsSystem.run` would require either (a) a new event kind to log the bootstrap (violates `emits = frozenset()`), or (b) silent entity creation that diverges across registration paths. Explicit `bootstrap_site_news(world)` makes the contract loud at world setup and aligns with how the rest of the engine bootstraps fixtures.

---

## 5. System contract

```python
# hadar/sim/site_news.py

class SiteNewsSystem(System):
    """Place-axis ingestion of physical-history events into per-site
    SiteNewsLog. BOOKKEEPING. Singleton via validate_registration
    isinstance() check (mirrors D083 / D084).

    Reads ledger via global cursor; emits zero events; writes only
    SiteNewsLog and SiteNewsCursor.
    """

    phase = Phase.BOOKKEEPING

    reads = frozenset({
        # Site identity / lifecycle
        SettlementIdentity,
        SettlementLifecycle,
        SiteNewsLog,
        SiteNewsCursor,        # read host-entity cursor component
        # Per-kind site-resolution helpers
        PartOfSettlement,      # structure events: structure -> site
        RaidCohort,            # raid_concluded: cohort -> origin/target sites
        # No behavior / INTENT / population reads.
    })
    writes = frozenset({SiteNewsLog, SiteNewsCursor})  # cursor write via UpdateComponent
    emits = frozenset()
    consumes = SITE_NEWS_SOURCE_KINDS  # enumerates ledger kinds (§5.1)

    def validate_registration(self, existing_systems) -> None:
        assert_singleton_site_news_system([*existing_systems, self])

    def run(self, ctx: SystemContext) -> Iterable[Command]: ...
```

### 5.1 Source-kind allowlist (locked v1)

```python
SITE_NEWS_SOURCE_KINDS: frozenset[str] = frozenset({
    "structure_destroyed",        # D068/D072 burn
    "structure_repair_started",   # D084
    "structure_repaired",         # D084
    "raid_initiated",             # D072 ACTION
    "raid_concluded",             # D072 BOOKKEEPING (T+1 lag)
    "absorbed",                   # D070 RESOLUTION
    "settlement_founded",         # D071 RESOLUTION
    "settlement_abandoned",       # D062 ACTION (SettlementSubsistenceSystem)
    "died",                       # residency-gated via payload was_resident_of
})
```

Excluded by D085 v1 (re-open triggers in §12):
- `wounded` (BLOCKER 3).
- All `faction_*` (D085-E).
- All `supply_*` (D085-F).
- All `belief_*` / `testimony_*` (none exist; included for AST defense).
- `reaction_cap_hit` (engine bookkeeping; never narrative).
- `born`, `ate`, `forage_extracted`, `hunger_critical`, `rationing_failed`, `supply_delivery_*`, `supply_dependency_*` (out of v1 scope).

### 5.2 Honesty contract on `consumes`

`SiteNewsSystem.consumes` enumerates `SITE_NEWS_SOURCE_KINDS` honestly. Mirrors D081 PerceptionSystem (`consumes = PHASE_4_D081_WITNESSED_KINDS`) and D082 BeliefFormationSystem (`consumes = PHASE_4_D081_WITNESSED_KINDS`, verified at `belief.py:445`). Diverges from D082 TestimonySystem and D084 RepairSystem (`consumes = frozenset()`), where the system either copies a derived record (D083) or never reads the ledger (D084).

**Rule (lifted from this consult):** `System.consumes` enumerates the ledger event kinds the system reads from `world.ledger`. A system that copies a derived record without dereferencing the ledger has `consumes = frozenset()`. A system that dereferences the ledger by event-id MUST enumerate the source kinds it filters on.

### 5.3 Reads-honesty (lifted from D082 closeout discipline)

`SiteNewsSystem.reads` declares every component type it reads — directly or transitively via helpers. Cursor read, log read, site identity/lifecycle reads, and per-kind site-resolution reads all enumerated. Helper-transitive reads (D082 closeout rule, D084 §5.5.1 inheritance) MUST be declared. The full set is bounded by §7 dispatch table.

### 5.4 Ingestion algorithm (BLOCKER 1 resolution)

```
run(ctx):
    cursor_handle, cursor = world.get_singleton(SiteNewsCursor)
    last_seen = cursor.last_event_id_seen

    # Visible prefix at BOOKKEEPING phase-start: all events committed
    # before THIS phase ran. By TickScheduler contract, peer-BOOKKEEPING
    # events from tick == ctx.tick are NOT yet committed; they will
    # become visible at next tick's BOOKKEEPING.
    visible_max_id = len(world.ledger) - 1  # phase-start snapshot

    if visible_max_id <= last_seen:
        return []  # nothing new

    # Iterate event-id range deterministically.
    new_records_by_site: dict[EntityHandle, list[SiteNewsRecord]] = {}
    for eid in range(last_seen + 1, visible_max_id + 1):
        ev = world.ledger.get(eid)
        if ev.kind not in SITE_NEWS_SOURCE_KINDS:
            continue
        # Per-kind site-resolution dispatch (§7).
        for site, anchor in SITE_RESOLVER[ev.kind](world, ev):
            new_records_by_site.setdefault(site, []).append(
                SiteNewsRecord(
                    event_id=eid,
                    event_kind=ev.kind,
                    recorded_at_tick=ctx.tick,
                    anchor=anchor,
                )
            )

    # Build commands: per-site UpdateComponent / AddComponent + cursor advance.
    out: list[Command] = []
    for site, new_records in sorted(new_records_by_site.items(),
                                    key=lambda kv: (kv[0].id, kv[0].generation)):
        existing = world.get_component(site, SiteNewsLog)
        existing_records = list(existing.records) if existing else []
        # De-dupe defense: a record with the same event_id MUST NOT exist
        # (cursor is monotone). Sanity assertion in tests, not runtime.
        merged = existing_records + new_records
        merged.sort(key=lambda r: (r.recorded_at_tick, r.event_id))
        pruned = _prune(merged, MAX_RECORDS_PER_SITE)
        if existing is None:
            out.append(AddComponent(site, SiteNewsLog(records=tuple(pruned))))
        else:
            out.append(UpdateComponent(site, SiteNewsLog(records=tuple(pruned))))

    # Cursor advance LAST.
    out.append(UpdateComponent(
        cursor_handle,
        SiteNewsCursor(last_event_id_seen=visible_max_id),
    ))
    return out
```

**Determinism guarantees:**
- Event-id range iteration is sorted ascending.
- Site iteration is sorted by `(handle.id, handle.generation)`.
- Per-site record list is sorted by `(recorded_at_tick, event_id)`.
- Cursor advance is last command, monotone non-decreasing.
- No RNG access. No clock-time access.

**Lag profile:**
- ACTION / RESOLUTION / REACTION events: same-tick (`recorded_at_tick == event.tick`).
- BOOKKEEPING events (currently only `raid_concluded`): T+1 lag (`recorded_at_tick == event.tick + 1`).
- Lag is deterministic. Test plan §10 covers both regimes.

---

## 6. Per-kind site-resolution dispatch table (§7 detail; locked v1)

```python
# Returns list of (site_handle, anchor) — multiple sites for shared events.
SITE_RESOLVER: dict[str, Callable[[World, Event], list[tuple[EntityHandle, str]]]] = {
    "structure_destroyed":       _resolve_structure,        # subject -> PartOfSettlement
    "structure_repair_started":  _resolve_structure,
    "structure_repaired":        _resolve_structure,
    "raid_initiated":            _resolve_raid_initiated,   # payload origin+target
    "raid_concluded":            _resolve_raid_concluded,   # actor cohort -> RaidCohort.origin/target
    "absorbed":                  _resolve_absorbed,         # payload origin+destination
    "settlement_founded":        _resolve_founded,          # payload site_id
    "settlement_abandoned":      _resolve_abandoned,        # actor site
    "died":                      _resolve_died,             # payload was_resident_of (residency-gated)
}
```

### Resolver contracts

**Payload-handle shape rule (v1.1 B2 amendment):** event payloads carry settlement handles in TWO shapes depending on emit site:

- **Tuple form** `(id, generation)` — `raid_initiated.payload["origin_settlement"/"target_settlement"]` (`raid_system.py:223-224`), `absorbed.payload["origin_site_id"/"destination_site_id"]` (`settlement_system.py:644-647`), `structure_destroyed.payload["site"]` (`raid_system.py:477`). Re-materialized via `_materialize_handle_tuple(world, (id, gen))` checking generation match.
- **Raw `EntityHandle` form** — `settlement_founded.payload["site_id"]` (Ref-resolved at LinkedAction commit per `tick.py:476`, returns the `EntityHandle` directly), `died.payload["was_resident_of"]` (raw handle from `was_resident_of(world, creature)` helper, `death.py:167`).

Resolvers below dispatch on shape via `_coerce_handle(world, value)`. Returns `EntityHandle | None`.

```python
def _coerce_handle(world: "World", value) -> "EntityHandle | None":
    """Accept tuple-form (id, generation) or raw EntityHandle. Returns
    a live EntityHandle if the entity exists with matching generation,
    else None. Defensive against destroyed entities."""
    from ..entity import EntityHandle
    if value is None:
        return None
    if isinstance(value, EntityHandle):
        return value if world.entities.is_live(value) else None
    if isinstance(value, tuple) and len(value) == 2:
        eid, gen = value
        handle = EntityHandle(id=eid, generation=gen)
        return handle if world.entities.is_live(handle) else None
    return None


def _resolve_structure(world: World, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Subject is the structure entity. Read PartOfSettlement(settlement).

    NOTE: structure_destroyed payload also carries `site` as tuple form,
    but reading PartOfSettlement is the canonical path and works for
    structure_repair_started / structure_repaired which do NOT carry
    site in payload."""
    if not ev.subjects:
        return []
    structure = ev.subjects[0]
    pos = world.get_component(structure, PartOfSettlement)
    if pos is None:
        return []
    return [(pos.settlement, ANCHOR_STRUCTURE)]

def _resolve_raid_initiated(world: World, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Payload origin_settlement and target_settlement are (id, generation)
    tuples (raid_system.py:223-224). Both record."""
    pl = dict(ev.payload or ())
    out = []
    seen: set[EntityHandle] = set()
    for key in ("origin_settlement", "target_settlement"):
        site = _coerce_handle(world, pl.get(key))
        if site is not None and site not in seen:
            seen.add(site)
            out.append((site, ANCHOR_RAID_LOCAL))
    return out

def _resolve_raid_concluded(world: World, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Actor is the cohort handle. Read RaidCohort.origin_settlement and
    .target_settlement (raid.py:99-135). Both record.

    Cohort persistence verified at `raid_system.py:541-544` — RaidReturnSystem
    UpdateComponents the cohort to ``stage="concluded"`` but does NOT call
    DestroyEntity. The cohort lives on indefinitely in the world. Defensive
    check kept against future destruction policy change (D085-Q analog).

    Both fields are RAW EntityHandle on the dataclass (raid.py:132-133),
    NOT tuple-form. _coerce_handle accepts EntityHandle directly."""
    cohort_handle = ev.actor
    if cohort_handle is None:
        return []
    cohort = world.get_component(cohort_handle, RaidCohort)
    if cohort is None:
        return []  # defensive: cohort destroyed in some future policy
    out = []
    seen: set[EntityHandle] = set()
    for handle in (cohort.origin_settlement, cohort.target_settlement):
        site = _coerce_handle(world, handle)
        if site is not None and site not in seen:
            seen.add(site)
            out.append((site, ANCHOR_RAID_LOCAL))
    return out

def _resolve_absorbed(world: World, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Payload origin_site_id and destination_site_id are (id, generation)
    tuples (settlement_system.py:644-647). Both record. Same site filtered
    via seen-set."""
    pl = dict(ev.payload or ())
    out = []
    seen: set[EntityHandle] = set()
    for key in ("origin_site_id", "destination_site_id"):
        site = _coerce_handle(world, pl.get(key))
        if site is not None and site not in seen:
            seen.add(site)
            out.append((site, ANCHOR_MEMBERSHIP))
    return out

def _resolve_founded(world: World, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Payload site_id is the new settlement handle (settlement_system.py:984).
    Was Ref('site') at emit; resolved by mutation API at commit (tick.py:476)
    to a RAW EntityHandle, NOT tuple-form. _coerce_handle accepts both."""
    pl = dict(ev.payload or ())
    site = _coerce_handle(world, pl.get("site_id"))
    if site is None:
        return []
    return [(site, ANCHOR_LIFECYCLE)]

def _resolve_abandoned(world: World, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Actor IS the site entity (settlement_system.py:349). SettlementLifecycle
    has flipped to ABANDONED; SettlementIdentity persists, so the entity
    remains in EntityRegistry. Actor field is a raw EntityHandle."""
    site = ev.actor
    if site is None or not world.entities.is_live(site):
        return []
    if world.get_component(site, SettlementIdentity) is None:
        return []  # actor not a site; defensive
    return [(site, ANCHOR_LIFECYCLE)]

def _resolve_died(world: World, ev: Event) -> list[tuple[EntityHandle, str]]:
    """Residency-gated. payload['was_resident_of'] (D069 snapshot-before-destroy
    contract, death.py:167-173) is a RAW EntityHandle of the site if the
    victim was a resident at death, or None otherwise. Wilderness deaths
    produce zero records.

    Note: payload may also store None explicitly; _coerce_handle returns
    None for None input."""
    pl = dict(ev.payload or ())
    site = _coerce_handle(world, pl.get("was_resident_of"))
    if site is None:
        return []
    return [(site, ANCHOR_MORTALITY)]
```

`_coerce_handle` is the only handle-materialization surface used by resolvers. Callers MUST NOT bypass it. Direct payload-handle access without coercion reopens D085-O / D085-X (resolver dispatch correctness).

---

## 7. Site-resolution rules summary

Per Codex blocker 4, site resolution is per-kind dispatch — never coordinate proximity, never single rule. Coordinate-based "near the site" rules are dishonest because (a) raids cross map distances, (b) absorption involves emigrant transit, (c) deaths happen wherever the creature died. Each kind has a ledger-payload-or-actor source for the site identity.

| Source kind | Site source | Anchors per event |
|---|---|---|
| structure_destroyed | subject `PartOfSettlement.settlement` | 1 |
| structure_repair_started | subject `PartOfSettlement.settlement` | 1 |
| structure_repaired | subject `PartOfSettlement.settlement` | 1 |
| raid_initiated | payload origin + target | up to 2 |
| raid_concluded | cohort `RaidCohort.origin/target_settlement` | up to 2 |
| absorbed | payload origin + destination | up to 2 (1 if same — deduped) |
| settlement_founded | payload `site_id` | 1 |
| settlement_abandoned | actor (the site itself) | 1 |
| died | payload `was_resident_of` | 0 or 1 |

---

## 8. Pruning policy

```python
MAX_RECORDS_PER_SITE: int = 64   # mirrors D081 PerceptionSystem cap
```

**Drop ordering:** oldest first by `(recorded_at_tick ASC, event_id ASC)`. NO tick-age window in v1 — records persist as long as cap allows. Persistent-history bias matches VISION pillar 6 ("history leaves physical marks").

```python
def _prune(records: list[SiteNewsRecord], cap: int) -> list[SiteNewsRecord]:
    if len(records) <= cap:
        return records
    # records already sorted by (recorded_at_tick, event_id) on entry per §5.4.
    return records[-cap:]   # keep newest cap
```

No class hierarchy (all records objective place-axis, no first-hand vs second-hand distinction). No source-class-aware drop ordering needed (D082 / D083 territory).

**Re-recording defense:** the cursor monotone invariant prevents re-ingestion of pruned event ids. A pruned event id is `< cursor.last_event_id_seen`; cursor only advances. Test §10 verifies this.

---

## 9. Causal-walk exclusion policy

### 9.1 Lock

`SiteNewsLog`, `SiteNewsRecord`, `SiteNewsCursor`, `SITE_NEWS_SOURCE_KINDS`, `news_for_site`, and `SiteNewsSystem` MUST NOT be imported or referenced by:
- `tools/run_phase4_exit_criterion.py` (D079 harness — except for `SiteNewsSystem` registration in the system registry, which is necessary for regression evidence).
- Any classifier code participating in D076 / D078 / D079 / D080 walks.
- `_ledger_walk` / `WalkResult` / `chain_depth` / `EMERGENT` / `ENGINEERED` predicates.

### 9.2 AST guards (mandatory tests)

Per Codex Q14 amendment ("AST-scoped, not just grep"):

```python
# tests/test_d085_site_news.py

def test_d079_classifier_does_not_import_site_news_log():
    """AST scan: tools/run_phase4_exit_criterion.py imports SiteNewsSystem
    (registration only) but MUST NOT import SiteNewsLog, SiteNewsRecord,
    SiteNewsCursor, news_for_site, or SITE_NEWS_SOURCE_KINDS."""
    tree = ast.parse(Path("tools/run_phase4_exit_criterion.py").read_text())
    forbidden = {
        "SiteNewsLog", "SiteNewsRecord", "SiteNewsCursor",
        "news_for_site", "SITE_NEWS_SOURCE_KINDS",
    }
    for node in ast.walk(tree):
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            for alias in node.names:
                assert alias.name not in forbidden, ...

def test_classifier_function_body_does_not_reference_site_news():
    """AST scan: _ledger_walk and verdict-decision functions do not
    reference any D085 symbol in their bodies, even via star-import or
    re-export through hadar.sim.__init__."""
    ...

def test_hadar_sim_init_export_audit():
    """If hadar/sim/__init__.py re-exports D085 symbols, classifier
    file imports of hadar.sim must not reach them by name in
    _ledger_walk / classifier bodies."""
    ...
```

### 9.3 Re-open trigger D085-G

If any harness, classifier, or causal-walk module begins reading `SiteNewsLog` / `SiteNewsRecord` / `SiteNewsCursor` / `news_for_site` for verdict computation, D085 reopens. The re-open spec must define:
- Whether site-news participates in `chain_depth` (it currently does NOT — `direct_causes` is the only depth axis).
- Whether D079 verdict thresholds change.
- Honesty contract for which event kinds are recordable into a walk.

---

## 10. Test plan

### 10.1 Unit tests (`tests/test_d085_site_news.py`)

Estimated 55-70 tests (v1.1 expanded for B2 payload-shape edges and B4 bootstrap). Categories:

| Category | Count | Coverage |
|---|---|---|
| Cursor monotone invariant | 5 | start-state -1; advance after ingest; no regress on no-op tick; cursor persists across abandonment; cursor advance equals max visible event id. |
| Per-kind dispatch | 18 | one positive + one negative per source kind (9 kinds × 2). |
| Heterogeneous lag (BLOCKER 1) | 4 | ACTION-emit recorded same-tick; RESOLUTION-emit recorded same-tick; REACTION-emit recorded same-tick; BOOKKEEPING-emit `raid_concluded` recorded T+1. |
| Multi-anchor events | 3 | raid_initiated records both sites; absorbed records both sites; raid_concluded records both sites (or one if same — ABSORPTION same-side edge). |
| **Payload-shape edges (B2)** | **3** | **tuple-form coerced via `_coerce_handle`; raw EntityHandle coerced; tuple with stale generation rejected (None).** |
| **Cohort persistence regression (B3)** | **1** | **raid_concluded resolver succeeds when cohort.stage="concluded" — cohort entity NOT destroyed (regression guard against future destruction policy).** |
| **Bootstrap helper (B4)** | **3** | **`bootstrap_site_news` creates one cursor; second call raises SystemContractError; SiteNewsSystem on world without bootstrap raises deterministic error on first tick.** |
| Lifecycle persistence | 2 | SiteNewsLog persists through ABANDONED status; SiteNewsLog accumulates after re-OCCUPIED transitions. |
| Pruning | 5 | exact cap; cap+1 drops oldest; oldest-first ordering; pruned ids never re-recorded after cursor advance; pruning is per-site not global. |
| Singleton enforcement | 3 | two SiteNewsSystems → SystemContractError; subclass-via-isinstance trap; single OK. |
| Honesty / contract | 8 | `consumes == SITE_NEWS_SOURCE_KINDS`; `emits == frozenset()`; `writes == {SiteNewsLog, SiteNewsCursor}`; reads honesty (helper-transitive); no RNG (AST grep on `ctx.rng`); no `present_population` import (AST grep); no Gate-1 helper imports; phase locked at BOOKKEEPING. |
| AST guards | 5 | classifier doesn't import D085 component/record/cursor/query symbols; walk bodies don't reference D085 names; `__init__.py` re-export audit (only `SiteNewsSystem` + `bootstrap_site_news` exported); `_ledger_walk` references only `direct_causes`; `hadar.sim.__init__` does NOT re-export `SiteNewsLog`/`SiteNewsRecord`/`SiteNewsCursor`/`news_for_site`/`SITE_NEWS_SOURCE_KINDS`. |
| D079 regression | 1 | running the harness with `SiteNewsSystem` registered reproduces the locked baseline VERBATIM (3 seeds, 3 verdicts, depth values exact). |
| Player-not-privileged | 2 | player resident `died` records; player attacker on raid still records on cohort sites. |
| Determinism | 3 | same seed, same tick → same SiteNewsLog records (exact equality including order); two-instance world hashing; cross-platform record ordering. |
| Wounded explicit exclusion | 1 | `wounded` event NEVER records (assertion). |
| D080 / D078 explicit exclusion | 2 | faction events emit but are ignored; supply events emit but are ignored. |

**Total: ~63 unit tests.** Comfortably inside default-tier budget headroom (D084 baseline 63s, D085 estimated +0.8-1.5s).

### 10.2 Slow-tier impact

NONE. D085 v1 ships with zero slow-tier tests. D079 harness regression is a fast-tier check (the `SiteNewsSystem` registration must not perturb verdict). Slow-tier suite re-run before push to confirm 8:00 hard ceiling not breached.

### 10.3 Suite budget

D084 default-tier baseline 63s. D085 estimated +0.6-1.2s call cost (40-55 unit tests, all O(small ledger) or O(handful of sites)). Comfortable inside 8:00 hard ceiling.

---

## 11. Phase placement and registration

**Phase:** `Phase.BOOKKEEPING`. Late-tick observer of the visible ledger prefix.

**Registration order within BOOKKEEPING:** AFTER `PerceptionSystem`, `BeliefFormationSystem`, `TestimonySystem` (creature-axis chain). Site-news is independent of these — order does not affect correctness, but consistent ordering aids reproducibility audits. Lock placement: registered AFTER `RaidReturnSystem` so the cursor can pick up `raid_concluded` at NEXT tick's BOOKKEEPING (not this tick — see §5.4).

**D079 harness registration:** `SiteNewsSystem` registered in `tools/run_phase4_exit_criterion.py` after the existing BOOKKEEPING systems. Cursor entity created at world bootstrap.

**Singleton helper:**

```python
def assert_singleton_site_news_system(systems: Iterable["System"]) -> None:
    """Mirrors D083 assert_singleton_testimony_system / D084
    assert_singleton_repair_system. isinstance() catches subclasses."""
    count = sum(1 for s in systems if isinstance(s, SiteNewsSystem))
    if count > 1:
        raise SystemContractError(
            f"At most one SiteNewsSystem (or subclass) permitted; found {count}."
        )
```

### 11.4 Bootstrap helper (v1.1 B4 amendment)

```python
def bootstrap_site_news(world: "World") -> EntityHandle:
    """Create the cursor host entity and seed SiteNewsCursor.

    MUST be called once at world setup BEFORE the first tick.

    Idempotency: if a SiteNewsCursor already exists in the world, raises
    SystemContractError (catches accidental double-bootstrap from fixture
    composition). Single-cursor invariant is asserted in tests §10.

    Returns the cursor host EntityHandle for caller introspection."""
    existing = list(world.query(SiteNewsCursor))
    if existing:
        raise SystemContractError(
            "bootstrap_site_news: SiteNewsCursor already present; "
            "double-bootstrap is a contract violation."
        )
    handle = world.entities.create()
    world.components.setdefault(SiteNewsCursor, {})[handle] = SiteNewsCursor(
        last_event_id_seen=-1
    )
    return handle
```

**Call sites required at implementation time:**
- `tools/run_phase4_exit_criterion.py` — call `bootstrap_site_news(world)` after `World()` creation, before `TickScheduler` registration block. (Already in §15 file manifest.)
- Any future test fixture that registers `SiteNewsSystem` MUST call `bootstrap_site_news(world)` first. Without bootstrap, `SiteNewsSystem.run` raises a deterministic error on first tick rather than silently mis-ingesting (tested in §10).

**Lazy auto-create rejected** because (a) it would require a new event kind to log the bootstrap (violates `emits = frozenset()`), or (b) silent CreateEntity inside `run()` couples the contract to system internals across registration paths. Explicit helper makes the contract loud.

---

## 12. Re-open triggers

User-named (15) + Codex-added (8 = D085-O through D085-V).

| ID | Trigger condition |
|---|---|
| D085-A | Source-kind allowlist extends. (Including silent re-introduction of `wounded`.) |
| D085-B | `consumes` shape changes. |
| D085-C | `writes` extends beyond `{SiteNewsLog, SiteNewsCursor}`. |
| D085-D | `emits` becomes non-empty. |
| D085-E | D080 faction event inclusion. |
| D085-F | D078 supply event inclusion. |
| D085-G | Causal-walk inclusion (any harness/classifier reads SiteNewsLog/Record/Cursor or imports D085 symbols). |
| D085-H | Gate 1 trigger (any off-site read or `present_population` access). |
| D085-I | Player-facing UI / notification surface. |
| D085-J | Cross-site propagation / rumor / multi-hop. |
| D085-K | Ledger compaction (would orphan deref). |
| D085-L | Payload snapshot replaces deref-by-id. |
| D085-M | Phase placement drift (BOOKKEEPING → other). |
| D085-N | SiteNewsLog hosted on non-`SettlementIdentity`-carrying entities. |
| **D085-O** | Site resolution changes from per-kind dispatch to coordinate/proximity aggregation. |
| **D085-P** | Record shape adds payload snapshots or non-index facts. |
| **D085-Q** | Ingestion cursor / watermark / idempotency semantics change. |
| **D085-R** | `SiteNewsLog` feeds WitnessLog / BeliefIndex / Testimony. |
| **D085-S** | Any INTENT / behavior / RNG read introduced. |
| **D085-T** | Query API returns ledger payload fields by default instead of records. |
| **D085-U** | `wounded` inclusion without exact `was_resident_of` payload support added to all wounded emitters. |
| **D085-V** | BOOKKEEPING-source events added to allowlist without explicit one-tick lag / cursor contract. |
| **D085-W** | Cursor host moves from a dedicated `SiteNewsCursor`-bearing entity to `World.resources` or another world-level placement. |
| **D085-X** | Resolver dispatch table extended without payload-shape verification (tuple-form vs raw-EntityHandle). |
| **D085-Y** | `bootstrap_site_news` becomes lazy / auto-create inside `SiteNewsSystem.run`. |
| **D085-Z** | `_coerce_handle` is bypassed by any resolver (direct payload-handle access without coercion). |

---

## 13. Out-of-scope list (locked)

Identical to §3 + the following narrative-adjacent surfaces:

- **Decay / forgetting as in-fiction aging.** Pruning is bookkeeping bound, NOT narrative aging. No "memory faded" events. (If wanted, separate D-decision.)
- **Cross-site site-news roll-up.** No "regional newspaper" aggregation.
- **Site-news for non-settlement entities.** No wilderness scars, battlefield records, ruin scars in v1. (Future scar-system D-decision territory, distinct from D085.)
- **Site-news read by behavior systems.** No "settlement reacts to its own history" feedback loops in v1. Read-only narrative consumer surface only.
- **`raid_concluded` payload extension.** Defer until cohort entity destruction timing is locked (RaidCohort destroy after `raid_concluded` would cut off the resolver). v1 uses cohort handle while cohort still alive at BOOKKEEPING phase-start.
- **Tick-age window pruning.** Not in v1. Only max-records cap.
- **Per-anchor quotas.** Not in v1. Single global cap per site.

---

## 14. Codex consult transcript summary

**Thread:** `019e0351-2cb5-7291-aee6-6b919dc3f561`. Model: gpt-5.5 with high reasoning.

**Verdict:** AMEND.

**Blockers applied verbatim against source verification:**

1. **Same-phase BOOKKEEPING commit boundary** → §5.4 cursor + heterogeneous lag.
2. **`SettlementSite` ≠ real component** → §3 C8, §4 host contract, §6 docstrings reference `SettlementIdentity` + `SettlementLifecycle`.
3. **`wounded` cannot be residency-exact** → §5.1 excludes `wounded`; D085-U trigger.
4. **Per-kind dispatch corrections** → §6 resolver bodies; D085-O trigger guards against future drift.

**Per-Q answers folded in:**
- Q1 (BLOCKER 1) — cursor approach.
- Q2 — `consumes` enumerates honestly. Rule lifted in §5.2.
- Q3 — deref-by-id confirmed. D085-K trigger for ledger compaction.
- Q4 (BLOCKER 3) — `died` in, `wounded` out.
- Q5 — D080 deferred to D086. `faction_grievance_decayed` permanently excluded path.
- Q6 — D078 deferred. D079 territory preserved.
- Q7 — firewall named: D081 creature-axis observer-relative; D085 place-axis objective.
- Q8 (BLOCKER 4) — per-kind dispatch with corrected payload paths.
- Q9 (BLOCKER 2) — `SettlementIdentity` host; persistence through ABANDONED.
- Q10 — max-records cap only; cursor monotone defends against re-recording.
- Q11 — direct ledger read; firewall named in §5.2.
- Q12 — `validate_registration` + `isinstance()` (§11).
- Q13 — player-not-privileged (§10 tests).
- Q14 — AST guards required (§9.2). Re-export audit included.
- Q15 — original 14 triggers + Codex's 8 additions = 22 triggers (§12).

**Hidden failure modes flagged by Codex (folded in):**
- Whole-component clobbering → singleton via isinstance (§11).
- Re-recording after pruning → cursor monotone invariant (§5.4, §8).
- D079 timing/import drift → AST guards + harness regression test (§9, §10).

**Codex closing observation:** D085 must stay lean enough that future construction-v2 (walls / workshops) can ship as a producer that piggybacks on `SiteNewsLog` without re-opening D085. Trigger D085-A (source-kind extension) handles future structure-kind producers IF their event kinds are NEW; the same-named `structure_destroyed` etc. for new kinds would NOT trigger D085-A by themselves. Confirmed forward-compatible.

---

## 15. Files to be created / modified at implementation time (NOT this session)

- NEW: `hadar/sim/site_news.py` — `SiteNewsRecord`, `SiteNewsLog`, `SiteNewsCursor`, `SiteNewsSystem`, `_coerce_handle` (module-private), resolver functions (module-private), `SITE_NEWS_SOURCE_KINDS`, anchor constants, `assert_singleton_site_news_system`, `bootstrap_site_news`.
- NEW: `hadar/sim/site_news_query.py` — `news_for_site(world, site, *, since_tick=None, kind_filter=None) -> tuple[SiteNewsRecord, ...]`.
- MODIFIED: `hadar/sim/__init__.py` — re-export ONLY `SiteNewsSystem` and `bootstrap_site_news`. Do NOT re-export `SiteNewsLog`, `SiteNewsRecord`, `SiteNewsCursor`, `news_for_site`, `SITE_NEWS_SOURCE_KINDS` — see §9.2 AST guard. Resolver functions and `_coerce_handle` stay module-private (underscore prefix).
- MODIFIED: `tools/run_phase4_exit_criterion.py` — `from hadar.sim import bootstrap_site_news, SiteNewsSystem`; call `bootstrap_site_news(world)` after `World()` creation; register `SiteNewsSystem()` after BOOKKEEPING peers (PerceptionSystem / BeliefFormationSystem / TestimonySystem / RaidReturnSystem).
- NEW: `tests/test_d085_site_news.py` — ~63 unit tests per §10.1.
- NO modification to D068 / D070 / D071 / D072 / D080 / D081 / D082 / D083 / D084 production code surfaces.

**Confirmed unchanged (AST audit at spec-review time):** no other file in `hadar/` or `tests/` requires touching to land D085 v1.

---

## 16. Pre-implementation checklist (gate before coding)

- [x] D085 spec draft (this file) v1.1 reviewed (spec-review pass 2026-05-07).
- [x] D079 harness re-run verbatim baseline confirmed at HEAD `09b8dae`.
- [x] Tree clean except untracked `D085_SPEC_DRAFT.md`.
- [x] **Cursor entity bootstrap location decided (B4 amendment)**: dedicated cursor host entity, created via `bootstrap_site_news(world)` helper, called from `tools/run_phase4_exit_criterion.py` and any future fixture that registers `SiteNewsSystem`.
- [x] **`__init__.py` re-export policy decided (B5 amendment)**: re-export ONLY `SiteNewsSystem` and `bootstrap_site_news`. AST guard test enforces. Component / record / cursor / query / kind-set stay submodule-only.
- [x] **Test count decided (v1.1)**: ~63 unit tests, zero slow-tier tests. Default-tier budget headroom confirmed.
- [ ] Codex thread `019e0351-2cb5-7291-aee6-6b919dc3f561` referenced in DECISIONS.md template (deferred to ship session).
- [ ] Human approval to proceed to implementation.

---

## 17. Spec-review pass 2026-05-07 — addendum

**Reviewer:** main-session (claude-opus-4-7), strict architecture pass against actual code surfaces at HEAD `09b8dae`.

**Verdict:** AMEND (5 blockers B1-B5 applied to spec; production code untouched).

**Blockers applied:**

| ID | Concern | Resolution |
|---|---|---|
| B1 | "Cursor placement underspecified" — original spec §4 said "dedicated singleton entity created at world init" but did not name bootstrap path. | §4 + §11.4: explicit `bootstrap_site_news(world)` helper, called from `tools/run_phase4_exit_criterion.py` and required for any test fixture registering `SiteNewsSystem`. |
| B2 | Payload-handle shape mismatch — resolvers uniformly used a fictional `_materialize_handle(world, ids)` but real emit sites mix tuple `(id, gen)` form (raid_initiated / absorbed / structure_destroyed payload `site`) with raw `EntityHandle` form (settlement_founded `site_id` post-Ref-resolution per `tick.py:476`; died `was_resident_of` per `death.py:167`). | §6 introduces `_coerce_handle(world, value)` accepting both shapes. All resolvers route through it. New trigger D085-Z guards against bypass. |
| B3 | "Cohort entity may have been destroyed by RaidReturnSystem" claim was overcautious — verified at `raid_system.py:541-544` that RaidReturnSystem UpdateComponents `stage="concluded"` but does NOT DestroyEntity. | §6 `_resolve_raid_concluded` docstring corrected; defensive `if cohort is None` kept against future destruction policy. New test §10.1 "cohort persistence regression" guard against future drift. |
| B4 | Cursor-as-`World.resource` placement (briefly considered during review) violates "systems do not mutate world directly" phase-commit invariant — `World.set_resource` is direct mutation, NOT a `Command`. | LOCKED: cursor MUST be a `Component` on a singleton entity, advanced via `UpdateComponent` through normal commit pipeline. New trigger D085-W guards. |
| B5 | `hadar/sim/__init__.py` re-export of all D085 symbols would defeat AST classifier-import guard. | §15 manifest restricts re-export to `SiteNewsSystem` + `bootstrap_site_news` only. §10.1 AST guard test enforces. §9.2 explicitly inspects re-export surface. |

**Explicit answers to three open user decisions:**

1. **Cursor host bootstrap location:** dedicated singleton entity holding `SiteNewsCursor`, created by `bootstrap_site_news(world)` helper called once at world setup. NOT a `World.resource`. NOT lazy auto-create. Future world-level cursor systems may co-locate components on the same entity (forward-compatibility); D085 itself only owns `SiteNewsCursor`.

2. **D085 symbol re-export from `hadar/sim/__init__.py`:** re-export ONLY two symbols — `SiteNewsSystem` (necessary for harness/fixture registration) and `bootstrap_site_news` (necessary for fixture setup). NOT `SiteNewsLog`, `SiteNewsRecord`, `SiteNewsCursor`, `news_for_site`, `SITE_NEWS_SOURCE_KINDS`, anchor constants, `_coerce_handle`, resolver functions. Submodule-only access for those. AST guard test (§10.1) verifies the re-export surface and asserts classifier modules never reach the restricted symbols by name.

3. **Test count 40-55 vs alternative:** revised to **~63 unit tests** (v1.1 §10.1) to absorb the new B2 / B3 / B4 categories. Estimated +0.8-1.5s default-tier call cost. Zero slow-tier tests. Comfortable inside CLAUDE.md 8:00 hard ceiling.

**Hidden risks named at review time (folded in):**
- Same-site multi-anchor events (origin == target after future absorption-into-self degenerate case): seen-set dedupe in `_resolve_raid_initiated` / `_resolve_absorbed` / `_resolve_raid_concluded` prevents duplicate records at the same site.
- `EntityHandle.is_live` check: `_coerce_handle` rejects stale generation tuples to prevent a long-running sim from re-anchoring a recycled entity slot.
- Bootstrap-missing failure mode: SiteNewsSystem on world without bootstrap raises deterministic error on first `run()` rather than silently no-op-ing.

**Production code unchanged this pass:** no D068 / D070 / D071 / D072 / D076 / D078 / D079 / D080 / D081 / D082 / D083 / D084 code surfaces edited. No `hadar/` files written. No `tests/` files written. No DECISIONS.md append.

---

*End of D085_SPEC_DRAFT.md v1.1. No DECISIONS.md append. No code changes. No commit. Spec only.*
