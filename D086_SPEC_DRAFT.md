# D086 — Site-news v1: faction-axis observer (`faction_hostility_changed`)

**Status:** v1.2 DRAFT — post Codex consult AMEND + post spec-review pass (B-R1 through B-R5 applied). Awaiting implementation pass.

**Codex thread:** `019e05f9-ba41-78f3-911b-d95531da3aad` (gpt-5.5, high reasoning).

**Predecessor:** D085 v1.1 site-news v0 (SHIPPED + CLOSED 2026-05-07, HEAD `934e0fa`).

**Discharges:** D085-E forward trigger ("D080 inclusion: DEFERRED to D086").

---

## §1 — Decision and non-goals

### Decision

Extend D085's `SiteNewsSystem` source-kind allowlist by exactly ONE event kind: `faction_hostility_changed` (D080 `KIND_HOSTILITY_CHANGED`). Add ONE new anchor (`ANCHOR_FACTION = "faction"`). Add ONE new resolver `_resolve_faction_hostility_changed` that returns the event actor (a settlement site) ONLY after host-invariant validation.

D086 is a CONSUMER milestone. Zero new ledger event kinds. Zero new components. Zero new system. Zero new cursor. Zero new bootstrap helper. Zero `__init__.py` re-export changes. Zero phase placement changes.

### Non-goals (locked)

- No `faction_grievance_added` / `_refreshed` / `_decayed` / `_resolved` admission. **Permanently excluded** under D080 honesty lock + D086-E trigger (see §10).
- No D078 supply event admission.
- No `wounded` re-introduction (D085-U guard inherited).
- No WitnessLog / BeliefIndex / Testimony coupling.
- No causal-walk inclusion (D076 / D078 / D079 / D080 walks).
- No Gate 1 trigger.
- No off-site movement, no `present_population` reads.
- No INTENT cognition.
- No new player-facing API.
- No payload-summary fields on `SiteNewsRecord` (record shape locked under D085-P).

---

## §2 — Codex consult summary

**Verdict: AMEND.** Three blockers + four forward triggers + three hidden failure modes. All folded into v1.1 below.

**v1.2 spec-review pass amendments (post-Codex):**
- B-R1: §11.12 forbidden file list made concrete (no glob patterns; explicit 3-file list).
- B-R2: §9 D085-E discharge wording: replaced incorrect "permanently excluded under D086-A trigger" with "permanently excluded per §9 inclusion criterion + new D086-E trigger". D086-A is per-anchor quota (§10), not grievance exclusion — cross-reference fixed.
- B-R3: New trigger D086-E added (§10) — grievance-kind admission guard.
- B-R4: §11.13a added — HFM3 enforcement test (`site_news.py` does NOT `from .faction import` anything).
- B-R5: §11.13b added — HFM2 enforcement test (`SettlementFaction not in SiteNewsSystem().reads`).

### Blockers (applied to spec)

**B1 (Q1) — Resolver MUST enforce host invariant.**
Codex: "Production settlement creation paths attach both identity and lifecycle, but `spawn_settlement_faction()` and direct fixture writes do not enforce that the handle is a settlement."
Resolver returns a record ONLY when `_coerce_handle(world, ev.actor)` is live AND carries BOTH `SettlementIdentity` AND `SettlementLifecycle`. See §6.

**B2 (Q10) — Targeted causal-walk string guard.**
Codex: "Existing D085 guards protect against D085 component/query import leakage, but they do not specifically catch a future classifier hardcoding `\"faction_hostility_changed\"`."
New AST/string guard: `tests/test_d086_faction_observer.py::test_faction_hostility_changed_string_not_in_classifiers` scans D076/D078/D079 walker source files for the literal `"faction_hostility_changed"` and fails if present. Allowed in `faction.py`, `site_news.py`, D080 tests, D081/D082/D085/D086 exclusion tests. See §10.

**B3 (Q2) — Shared-cap competition documented as accepted v1.**
Codex: "Keep shared-cap v1, but document accepted cap competition and add a forward trigger for per-anchor quotas if faction churn buries physical-history records."
§8 explicitly accepts shared-cap behavior. D086-A trigger covers reopen if RAID_PRESSURE-style scenarios show eviction dominance.

### Codex test-plan amendments (Q12)

- Add `SettlementLifecycle`-missing skip test (parallel to identity-missing).
- Keep resolver-key parity test (`SITE_NEWS_SOURCE_KINDS` ≡ `SITE_RESOLVER` keys after extension).
- Add forbidden re-export audit including `ANCHOR_FACTION`.
- Add explicit test that resolver routes via `actor`, NOT payload `site` (defense against payload drift).
- Drop redundant player-not-privileged tests (faction events are site-actor; one cheap consistency check sufficient).
- D079 byte-identical harness regression is a GATE RUN, not a unit test inside `test_d086_faction_observer.py`.

### Hidden failure modes (folded in)

**HFM1.** Existing D085 `test_faction_events_never_record` (verified at `tests/test_d085_site_news.py:1070-1081`) lists `faction_hostility_changed` in the never-record set. D086 implementation pass MUST amend this test to split: 4 grievance kinds remain in never-record set; `faction_hostility_changed` moves to a NEW positive recording test. See §11.

**HFM2.** Do NOT add `SettlementFaction` to `SiteNewsSystem.reads`. Resolver only needs `SettlementIdentity` + `SettlementLifecycle` validation; both already in `reads` (D085 spec §5.2). Adding `SettlementFaction` would broaden the reads contract unnecessarily.

**HFM3.** Do NOT import D080 constants (`KIND_HOSTILITY_CHANGED` etc.) into `site_news.py`. Use the literal string `"faction_hostility_changed"` in `SITE_NEWS_SOURCE_KINDS`. Coupling to `hadar.sim.faction` would force a cross-module import for a single string and complicate the AST classifier-import audits. Literal string is honest for a tiny observer delta.

---

## §3 — D080 / faction API surfaces (verbatim paste)

### §3.1 — Event kind constants (`hadar/sim/faction.py:78-92`)

```python
KIND_GRIEVANCE_ADDED:     str = "faction_grievance_added"
KIND_GRIEVANCE_REFRESHED: str = "faction_grievance_refreshed"
KIND_GRIEVANCE_DECAYED:   str = "faction_grievance_decayed"
KIND_GRIEVANCE_RESOLVED:  str = "faction_grievance_resolved"
KIND_HOSTILITY_CHANGED:   str = "faction_hostility_changed"

GRIEVANCE_INITIAL_SEVERITY:    int = 1000
GRIEVANCE_DECAY_PER_TICK:      int = 1
INIT_TIME_SOURCE_EVENT_ID:     int = -1
```

### §3.2 — `FactionMemorySystem` declaration (`hadar/sim/faction.py:233-270`)

```python
class FactionMemorySystem(System):
    phase = Phase.RESOLUTION
    reads = frozenset({SettlementFaction, FactionGrievance, RaidCohort, SettlementLifecycle})
    writes = frozenset({SettlementFaction, FactionGrievance})
    emits = frozenset({KIND_GRIEVANCE_ADDED, KIND_GRIEVANCE_REFRESHED,
                       KIND_GRIEVANCE_DECAYED, KIND_GRIEVANCE_RESOLVED,
                       KIND_HOSTILITY_CHANGED})
    consumes = frozenset({"raid_concluded"})
```

### §3.3 — Step 4 hostility-change emit loop (`hadar/sim/faction.py:498-527`)

```python
all_faction_sites: list[tuple[EntityHandle, SettlementFaction]] = sorted(
    world.query(SettlementFaction),
    key=lambda t: (t[0].id, t[0].generation),
)
for site, current_faction in all_faction_sites:
    projected_set = frozenset(projected.get(site, set()))
    if projected_set == current_faction.hostility_set:
        continue                                   # explicit no-op suppression
    added   = projected_set - current_faction.hostility_set
    removed = current_faction.hostility_set - projected_set
    out.append(LinkedAction(
        event=EmitEvent(
            kind=KIND_HOSTILITY_CHANGED,
            actor=site,                            # raw EntityHandle
            payload={
                "site":               site,        # raw EntityHandle
                "faction_id":         current_faction.faction_id,
                "added":              tuple(sorted(added)),
                "removed":            tuple(sorted(removed)),
                "new_hostility_set":  tuple(sorted(projected_set)),
                "tick":               ctx.tick,
            },
        ),
        mutations=(UpdateComponent(
            site,
            replace(current_faction, hostility_set=projected_set),
        ),),
    ))
```

### §3.4 — Init-time helpers (NO event emission)

`spawn_settlement_faction()` and `migrate_init_time_hostility_to_grievances()` (`hadar/sim/faction.py:135-227`) write `SettlementFaction` and `FactionGrievance` directly via `world.components.setdefault(...)`. No `EmitEvent` calls. Therefore `KIND_HOSTILITY_CHANGED` only fires inside `FactionMemorySystem.run` at RESOLUTION phase, tick ≥ 0.

### §3.5 — `_run_phase` cross-phase visibility (`hadar/tick.py:77-96`)

```python
def _run_phase(self, phase: Phase, subpass: int) -> int:
    systems = self._systems_by_phase[phase]
    if not systems: return 0
    self.world.invalidate_phase_caches()
    snapshots: list[tuple[System, list[Command]]] = []
    for sys in systems:
        ctx = SystemContext(self.world, self.world.tick, phase, subpass)
        cmds = list(sys.run(ctx))
        self._validate_emits(sys, cmds)
        snapshots.append((sys, cmds))
    total = 0
    for sys, cmds in snapshots:
        self._commit(cmds, phase)
        total += len(cmds)
    return total
```

`step()` (`hadar/tick.py:68-75`) iterates `PHASE_ORDER` sequentially. RESOLUTION COMMITS BEFORE BOOKKEEPING `_run_phase` is invoked. Therefore `faction_hostility_changed` events ARE in `len(world.ledger)` at SiteNewsSystem.run's `visible_max_id` calculation. Same-tick visible.

---

## §4 — Data model deltas

**ZERO** new components, dataclasses, or persisted state.

**ONE** new module-level constant (string-enum):

```python
ANCHOR_FACTION: str = "faction"
```

`SITE_NEWS_ANCHORS` extended (cardinality 5 → 6):

```python
SITE_NEWS_ANCHORS: frozenset[str] = frozenset({
    ANCHOR_STRUCTURE,
    ANCHOR_RAID_LOCAL,
    ANCHOR_MEMBERSHIP,
    ANCHOR_LIFECYCLE,
    ANCHOR_MORTALITY,
    ANCHOR_FACTION,            # D086 ADD
})
```

`SiteNewsRecord` field set UNCHANGED (locked under D085-P trigger). `anchor` field of newly-recorded faction records carries the string `"faction"`.

---

## §5 — Source-kind allowlist delta

`SITE_NEWS_SOURCE_KINDS` extended (cardinality 9 → 10):

```python
SITE_NEWS_SOURCE_KINDS: frozenset[str] = frozenset({
    "structure_destroyed",
    "structure_repair_started",
    "structure_repaired",
    "raid_initiated",
    "raid_concluded",
    "absorbed",
    "settlement_founded",
    "settlement_abandoned",
    "died",
    "faction_hostility_changed",       # D086 ADD
})
```

**Permanent exclusions (locked v1):**
- `faction_grievance_added`
- `faction_grievance_refreshed`
- `faction_grievance_decayed`
- `faction_grievance_resolved`

Each grievance kind generates O(grievance_count × tick_window) events (per-tick decay sweeps, per-raid refreshes). `faction_hostility_changed` is the narrative compression point: one event per actual `SettlementFaction.hostility_set` mutation. Codex Q8: PASS.

`SiteNewsSystem.consumes` automatically extends because `SiteNewsSystem.consumes = SITE_NEWS_SOURCE_KINDS` (the same frozenset object). No separate declaration needed. Codex Q9: PASS.

---

## §6 — Resolver contract

```python
def _resolve_faction_hostility_changed(
    world,
    ev: Event,
) -> list[tuple[EntityHandle, str]]:
    """D086: site-anchored faction hostility shift.

    Actor IS the site (verified at faction.py:513). Per Codex B1, the
    resolver MUST validate the host invariant: live entity AND
    SettlementIdentity AND SettlementLifecycle. Catches dishonest
    fixture/helper paths where SettlementFaction is attached to a
    non-settlement entity.
    """
    site = _coerce_handle(world, ev.actor)
    if site is None:
        return []
    if world.get_component(site, SettlementIdentity) is None:
        return []
    if world.get_component(site, SettlementLifecycle) is None:
        return []
    return [(site, ANCHOR_FACTION)]
```

Dispatch table extended:

```python
SITE_RESOLVER: dict[str, Callable[..., list[tuple[EntityHandle, str]]]] = {
    "structure_destroyed":       _resolve_structure,
    "structure_repair_started":  _resolve_structure,
    "structure_repaired":        _resolve_structure,
    "raid_initiated":            _resolve_raid_initiated,
    "raid_concluded":            _resolve_raid_concluded,
    "absorbed":                  _resolve_absorbed,
    "settlement_founded":        _resolve_founded,
    "settlement_abandoned":      _resolve_abandoned,
    "died":                      _resolve_died,
    "faction_hostility_changed": _resolve_faction_hostility_changed,    # D086 ADD
}
```

**Why `actor` not payload `site`** (Codex Q12 amendment): the `actor` field is the canonical event-emitter handle in the ledger DAG; `payload['site']` is a duplicate stored for convenience. Reading actor preserves the same dispatch shape as `_resolve_abandoned` (which also reads `ev.actor`). Reading payload would diverge from the existing pattern and fail loudly if `payload['site']` is ever dropped or renamed in future D080 spec revisions. The two values are guaranteed equal at emit time per `faction.py:513-515`, so the choice is honesty-preserving.

**Multi-anchor co-existence**: a single `raid_concluded` (BOOKKEEPING T-1) can produce, on T+1 RESOLUTION, multiple `faction_hostility_changed` events (one per affected site). Each fires with its own `actor=site`. SiteNewsSystem records each at its own site only (Codex Q5: PASS). No cross-recording from `added` / `removed` faction_id arrays.

---

## §7 — Phase / lag contract

| Source kind                  | Emitter phase | Visible to BOOKKEEPING | Lag class       |
|------------------------------|---------------|------------------------|-----------------|
| `structure_destroyed` (D072) | REACTION      | same-tick              | same-tick       |
| `structure_repair_started`   | REACTION      | same-tick              | same-tick       |
| `structure_repaired`         | REACTION      | same-tick              | same-tick       |
| `raid_initiated`             | ACTION        | same-tick              | same-tick       |
| `raid_concluded`             | BOOKKEEPING   | NEXT tick              | T+1             |
| `absorbed`                   | RESOLUTION    | same-tick              | same-tick       |
| `settlement_founded`         | RESOLUTION    | same-tick              | same-tick       |
| `settlement_abandoned`       | ACTION        | same-tick              | same-tick       |
| `died`                       | RESOLUTION    | same-tick              | same-tick       |
| **`faction_hostility_changed` (D086)** | **RESOLUTION** | **same-tick** | **same-tick** |

Codex Q4: PASS. Cross-phase visibility per `_run_phase` semantics — RESOLUTION commits before BOOKKEEPING `run()` snapshot. The underlying `raid_concluded` driver remains T+1 (D085 v1 allowlist), but the `faction_hostility_changed` event the resolver records is itself same-tick-visible at T+1 BOOKKEEPING.

**Causal trail across two ticks**: a `raid_concluded` at tick T BOOKKEEPING → recorded by SiteNewsSystem at T+1 BOOKKEEPING (T+1 lag class). FactionMemorySystem reads prior-tick `raid_concluded` at T+1 RESOLUTION → emits `faction_hostility_changed` at T+1 RESOLUTION → recorded by SiteNewsSystem at T+1 BOOKKEEPING (same-tick class). **Both records land on the same SiteNewsLog tick (T+1)** but reference different ledger event ids. Narrative consumers see "raid concluded; faction hostility shifted" as adjacent records.

---

## §8 — Pruning / cap policy

**No change to D085 v1.** `MAX_RECORDS_PER_SITE = 64`. Drop-oldest-first by `(recorded_at_tick, event_id)` per `_prune` in `site_news.py:355-360`.

**Shared cap across all anchors (Codex B3 ACCEPTED).** Faction records compete with structure / raid / membership / lifecycle / mortality records under the same 64-entry budget. Per Codex Q2 analysis: a single default-severity two-site pair across 1500 ticks does NOT generate 30+ flips by itself (refreshes do not change `hostility_set`; only material projection diffs emit). Multiple-faction or low-severity test scenarios CAN exceed remaining cap.

**Accepted v1 trade-off**: shared cap preserves narrative simplicity (one rolling window per site, sortable by tick). Per-anchor quotas, severity-keyed weighted pruning, or aggregation windows are forward work under D086-A trigger if real RAID_PRESSURE-style fixtures show eviction dominance.

---

## §9 — D085-E discharge

D085-E (forward trigger from D085 v1.1): "D080 inclusion: DEFERRED to D086".

**On D086 ship:**
> **D085-E: DISCHARGED v1** — only `faction_hostility_changed` admitted from D080 surface. All four `KIND_GRIEVANCE_*` kinds permanently excluded per the §9 future-inclusion criterion (clauses 3-4) and the new D086-E trigger (see §10).

**Future faction-event inclusion criterion (Codex Q7 refined):**

> A future D080-or-equivalent event qualifies for `SITE_NEWS_SOURCE_KINDS` admission if and only if:
>
> 1. The event carries an EXPLICIT settlement-site `EntityHandle` in its `actor` slot (no `faction_id`-only events that require global resolver inference).
> 2. The site is verifiable as a live entity carrying both `SettlementIdentity` AND `SettlementLifecycle` at resolver-call time.
> 3. The event represents a MATERIAL inter-settlement state transition — alliance formation, treaty signing, war declaration, hostility set mutation — NOT per-grievance / per-tick bookkeeping churn.
> 4. The exclusion criterion (every grievance kind under D086) holds: if admission inflates record volume by O(grievance_count × tick_window) it is bookkeeping noise and must be excluded.

Each future admission requires its own D-decision (D086-N for the Nth). Do not relitigate via session-level discussion.

---

## §10 — Re-open / forward triggers

Inherits all D085-A through D085-Z triggers unchanged. Adds:

- **D086-A** — Per-anchor quota / weighted pruning. Fires if RAID_PRESSURE-style scenarios show faction-anchor records evicting > 25% of physical-history records (structure/raid/membership/lifecycle/mortality combined) at the per-site cap. Mitigation candidates: per-anchor quota (e.g., faction ≤ 16 of 64), severity-weighted pruning, OR aggregation window (collapse N adjacent same-anchor events into one summary record).

- **D086-B** — Faction-id-only event admission. Fires if any future D080 v2+ event lands on the ledger WITHOUT an explicit settlement `actor` (i.e., requires resolver to infer affected sites by walking `SettlementFaction.hostility_set` membership). Such events MUST be excluded from `SITE_NEWS_SOURCE_KINDS` until a site-resolvable contract is added at the emitter.

- **D086-C** — `SettlementFaction` host invariant at writer. Fires if `SettlementFaction` becomes attachable to non-settlement entities in production code (today only fixture/helper paths can do this). Mitigation: enforce host invariant at component-add time in `world.py` or `spawn_settlement_faction()`, not only at D086 resolver time. Defensive resolver check stays regardless.

- **D086-D** — Payload-summary on `SiteNewsRecord`. Fires if narrative consumers (terminal renderer, future quest engine) demand `added`/`removed`/`new_hostility_set` detail without dereferencing the ledger event. Treated as a separate D-decision: extending the locked `SiteNewsRecord` field set under D085-P is not in D086 scope. Cheap workaround for v1: caller dereferences `world.ledger.get(record.event_id).payload` for full detail.

- **D086-E** — Grievance-kind admission guard. Fires on any future PR that adds `"faction_grievance_added"`, `"faction_grievance_refreshed"`, `"faction_grievance_decayed"`, or `"faction_grievance_resolved"` to `SITE_NEWS_SOURCE_KINDS`. Each grievance kind generates O(grievance_count × tick_window) bookkeeping events that bury physical-history records under the shared 64-cap. Re-admission requires a fresh D-decision that satisfies ALL FOUR clauses of §9 (specifically clause 4: NOT bookkeeping noise) AND demonstrates emergent-narrative justification beyond what `faction_hostility_changed` already exposes.

---

## §11 — Test plan

Lives in NEW file `tests/test_d086_faction_observer.py`. Estimated count: ~17 tests. Estimated call cost: < 0.5s.

### §11.1 — Positive dispatch (2 tests)

| Test | Asserts |
|------|---------|
| `test_faction_hostility_changed_records_on_actor_site` | Emit `faction_hostility_changed` with `actor=site_A`. SiteNewsLog at site_A has 1 entry, `event_kind="faction_hostility_changed"`, `anchor="faction"`. |
| `test_resolver_uses_actor_not_payload_site` | Emit with `actor=site_A` and `payload={'site': site_B}`. Record lands at site_A only (canonical actor wins). Defends against payload drift. |

### §11.2 — Grievance permanent exclusion (4 tests)

One per grievance kind. Each emits the kind with `actor=site` and asserts `news_for_site(world, site) == ()`.

| Test |
|------|
| `test_faction_grievance_added_never_records` |
| `test_faction_grievance_refreshed_never_records` |
| `test_faction_grievance_decayed_never_records` |
| `test_faction_grievance_resolved_never_records` |

### §11.3 — Host invariant enforcement (2 tests, B1)

| Test | Asserts |
|------|---------|
| `test_actor_without_settlement_identity_skipped` | Emit with `actor=entity_with_only_SettlementLifecycle`. Zero records. |
| `test_actor_without_settlement_lifecycle_skipped` | Emit with `actor=entity_with_only_SettlementIdentity`. Zero records. |

### §11.4 — Stale handle defense (1 test)

| Test | Asserts |
|------|---------|
| `test_actor_destroyed_before_resolver_skipped` | Emit, then `DestroyEntity(actor)`, then run SiteNewsSystem. `_coerce_handle` returns None. Zero records. |

### §11.5 — Multi-anchor co-existence (1 test)

| Test | Asserts |
|------|---------|
| `test_faction_record_coexists_with_raid_record_same_tick` | Same tick: emit `raid_initiated` (A↔B) and `faction_hostility_changed` (actor=A). Both record at A. Order by `(recorded_at_tick, event_id)`. |

### §11.6 — Bilateral hostility (1 test)

| Test | Asserts |
|------|---------|
| `test_bilateral_hostility_records_at_each_site_only` | Emit two `faction_hostility_changed` events same tick: actor=A and actor=B. A's log has 1 entry; B's log has 1 entry. NO cross-recording from `added`/`removed` faction_id arrays. |

### §11.7 — No-op suppression contract (1 test)

| Test | Asserts |
|------|---------|
| `test_step4_suppresses_noop_emissions` | Drive `FactionMemorySystem.run` end-to-end with NO `raid_concluded` and NO state change. Zero `faction_hostility_changed` events on the ledger. SiteNewsLog unchanged. (Confirms `if projected_set == current_faction.hostility_set: continue` at faction.py:506.) |

### §11.8 — Same-tick phase visibility (1 test, Q4)

| Test | Asserts |
|------|---------|
| `test_resolution_emit_visible_to_bookkeeping_same_tick` | Run `FactionMemorySystem` at RESOLUTION emitting `faction_hostility_changed` at tick T. Run `SiteNewsSystem` at BOOKKEEPING tick T. Record lands at T (NOT T+1). |

### §11.9 — Lifecycle persistence (1 test)

| Test | Asserts |
|------|---------|
| `test_faction_record_persists_through_abandoned` | Record faction event at A. Flip A's `SettlementLifecycle.status` to `ABANDONED`. Records preserved (parallel to D085 lifecycle persistence). |

### §11.10 — Shared-cap competition (1 test, B3)

| Test | Asserts |
|------|---------|
| `test_faction_records_compete_for_shared_cap` | Pre-fill site A's SiteNewsLog with 64 `structure_destroyed` records. Emit `faction_hostility_changed`. New record lands; oldest structure record evicted. Documents accepted v1 behavior. |

### §11.11 — Resolver-key parity (1 test)

| Test | Asserts |
|------|---------|
| `test_source_kinds_resolver_keys_still_match` | `set(SITE_RESOLVER.keys()) == set(SITE_NEWS_SOURCE_KINDS)` after D086 extension. (Re-runs the D085 rule-10 test against post-D086 state.) |

### §11.12 — Causal-walk string guard (1 test, B2)

| Test | Asserts |
|------|---------|
| `test_faction_hostility_changed_string_not_in_classifiers` | Source-grep the literal `"faction_hostility_changed"` across an EXPLICIT forbidden file list (no glob patterns). Test reads each file's source as text and asserts the literal does NOT appear. |

**Forbidden file list (concrete, locked v1):**
- `tools/run_phase4_exit_criterion.py` — D079 phase-4 exit criterion harness (D076 walk + classifier)
- `tools/run_exit_criterion.py` — Phase-3 exit criterion harness (D072-raid-path filter)
- `tools/d079_diagnostic.py` — D079 diagnostic walker

The test scans ONLY the files in the list. There is NO implicit allowlist — every other file in the repo is unscanned. Implementation pass extends the list ONLY when a new D076/D078/D079 walker file is created (and a new D-decision is opened).

Adding a glob like `tools/*.py` would over-trigger (`tools/wolf_death_classifier.py` and other phase-2 tools are unrelated). The literal-list approach trades brittleness on file rename for precision against false positives.

### §11.13 — Re-export audit (1 test)

| Test | Asserts |
|------|---------|
| `test_anchor_faction_not_re_exported` | AST `ImportFrom` walk on `hadar/sim/__init__.py`. Asserts `ANCHOR_FACTION` is NOT in re-exported names (B5 surface preserved). |

### §11.13a — HFM3 enforcement: site_news.py does NOT import faction module (1 test)

| Test | Asserts |
|------|---------|
| `test_site_news_does_not_import_faction_module` | AST `ImportFrom` walk on `hadar/sim/site_news.py`. Asserts NO `ImportFrom` node has `module == "faction"` (or `module == "hadar.sim.faction"` / any path ending in `.faction`). The `"faction_hostility_changed"` literal MUST be inlined as a string. Defends against later refactors silently coupling the modules per HFM3. |

### §11.13b — HFM2 enforcement: SettlementFaction not in SiteNewsSystem.reads (1 test)

| Test | Asserts |
|------|---------|
| `test_site_news_system_reads_excludes_settlement_faction` | Runtime assertion: `from hadar.sim.faction import SettlementFaction; assert SettlementFaction not in SiteNewsSystem().reads`. Resolver only validates identity/lifecycle host components; broadening reads contract to faction-state would silently widen the system's data dependency per HFM2. |

### §11.14 — D085-E discharge marker (1 test)

| Test | Asserts |
|------|---------|
| `test_d085_e_discharge_marker` | Asserts `"faction_hostility_changed" in SITE_NEWS_SOURCE_KINDS`. Symbolic checkpoint that D085-E is no longer "DEFERRED". |

### §11.15 — D085 test-suite amendment (1 test, HFM1)

`tests/test_d085_site_news.py::test_faction_events_never_record` (verified at line 1070-1081) MUST be amended in the implementation pass:

- Keep the 4 grievance kinds in the never-record set.
- REMOVE `"faction_hostility_changed"` from line 1076 (it now records).
- Add a positive companion test in the D085 file OR rely on §11.1 in the D086 file (preferred — single source of truth).

This is not a D086 NEW test; it is an EDIT to D085's test surface. Spec calls it out so implementation pass does not miss it.

### §11.16 — Test count summary

- D086 NEW tests: **19** (17 from §11.1-§11.14 + 2 from §11.13a/b HFM enforcement).
- D085 EDITS: **1** (split `test_faction_events_never_record` per HFM1).

### §11.17 — Gate runs (NOT inside `test_d086_faction_observer.py`)

Per Codex Q12: D079 byte-identical harness regression is a separate gate run.

```
rtk pytest tests/test_d086_faction_observer.py -q     # focused: 17 passed
rtk pytest tests/test_d085_site_news.py -q            # regression after edit: 68 passed
rtk pytest tests/test_d080_*.py tests/test_d081_*.py \
           tests/test_d082_*.py tests/test_d083_*.py \
           tests/test_d084_*.py -q                    # prior-D regression: ≥ all green pre-D086 counts
rtk pytest tests/ -q                                  # default suite: prior_count + 17
rtk pytest -m slow tests/ -q                          # slow tier: 23 (no D086 slow-tier additions)
rtk python tools/run_phase4_exit_criterion.py         # D079 byte-identical baseline
```

D079 acceptance criteria (verbatim, MUST match):
```
SUPPLY_CHOKE          (seed=4001) EMERGENT  depth=6  settlement_ids=[381, 389]
STRUCTURAL_UNDERSUPPLY (seed=4002) EMERGENT  depth=6  settlement_ids=[355, 363]
DISTANT_HAMLET        (seed=4003) ENGINEERED depth=3  settlement_ids=[528]
SUITE VERDICT: 2 of 3 EMERGENT -> phase-4 exit criterion MET
```

---

## §12 — Out-of-scope (locked v1)

| Out | Reason |
|-----|--------|
| Any `faction_grievance_*` kind | D080 honesty lock + D086-E trigger |
| Any D078 `supply_*` kind | D085 v1 honesty lock unchanged |
| `wounded` re-introduction | D085-U guard inherited |
| Witness / Belief / Testimony coupling | Place-axis vs creature-axis firewall (D085 rule 1) |
| Causal-walk inclusion (D076 / D078 / D079 / D080) | D085-G + AST guards + new B2 string guard |
| Gate 1 trigger | No `present_population`, no off-site reads |
| INTENT cognition / RNG read | D085 §5 invariants |
| Player-facing API | D085 surface unchanged |
| New ledger event kinds | `emits = frozenset()` invariant |
| New components / dataclasses | Index-only via existing `SiteNewsLog` / `SiteNewsRecord` / `SiteNewsCursor` |
| New system / new cursor / new bootstrap helper | Single `SiteNewsSystem` extended via constants |
| `__init__.py` re-export expansion | D085 B5 surface preserved (only `SiteNewsSystem` + `bootstrap_site_news`) |
| Phase placement change | `Phase.BOOKKEEPING` unchanged |
| Adding `SettlementFaction` to `SiteNewsSystem.reads` | HFM2 — resolver only validates identity/lifecycle |
| Importing D080 constants into `site_news.py` | HFM3 — literal string keeps coupling tight |
| Per-anchor caps / weighted pruning / aggregation | Forward work under D086-A trigger |
| Payload-summary fields on `SiteNewsRecord` | Forward work under D086-D; D085-P locks field set |
| Multi-hop / cross-site faction propagation | Outside place-axis charter |
| Runtime hostility shifts beyond D080 mechanism | Out of D086 scope; D080 v2 future work |

---

## §13 — Pre-implementation checklist

Before implementation pass:

1. [ ] Spec-review pass against actual code (B1/B2/B3 amendments verified, HFM1 test confirmed at `tests/test_d085_site_news.py:1070-1081`).
2. [ ] Spec-review approves §6 resolver shape OR amends with tighter contract.
3. [ ] Confirm `tests/test_d086_faction_observer.py` count (~17) is realistic against ~0.5s budget.
4. [ ] Confirm D086-A through D086-E forward triggers are actionable (not vague).
5. [ ] Re-run D079 baseline + slow tier to confirm pre-D086 byte-identical state.
6. [ ] Append entry to DECISIONS.md ONLY after implementation + verification gates green.
7. [ ] No commit until DECISIONS + HANDOFF rewrites land.
8. [ ] No push until commit verified.

### Implementation order (TDD)

1. Write `tests/test_d086_faction_observer.py` with all §11 tests, expecting failure.
2. Edit `tests/test_d085_site_news.py:1070-1081` per HFM1.
3. Edit `hadar/sim/site_news.py`:
   - Add `ANCHOR_FACTION` constant.
   - Extend `SITE_NEWS_ANCHORS` frozenset.
   - Extend `SITE_NEWS_SOURCE_KINDS` frozenset (string literal `"faction_hostility_changed"`, NOT imported from `faction.py` per HFM3).
   - Add `_resolve_faction_hostility_changed` per §6.
   - Extend `SITE_RESOLVER` dispatch table.
4. Verify §11.1-§11.16 all green.
5. Verify §11.17 gate runs all green.
6. Append DECISIONS.md D086 entry.
7. Rewrite HANDOFF.md.
8. Stage exact D086 surface; commit; push.

---

*End D086_SPEC_DRAFT v1.2.*
