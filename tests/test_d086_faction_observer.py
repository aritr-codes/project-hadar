"""D086 v1 unit tests: Site-news v1 faction-axis observer.

Spec source of truth: ``D086_SPEC_DRAFT.md`` v1.2 (post Codex consult AMEND
+ post spec-review pass; Codex thread ``019e05f9-ba41-78f3-911b-d95531da3aad``).

Coverage map (matches spec §11):
    Positive dispatch                         — 2 tests (§11.1)
    Grievance permanent exclusion             — 4 tests (§11.2)
    Host invariant enforcement (B1)           — 2 tests (§11.3)
    Stale handle defense                      — 1 test  (§11.4)
    Multi-anchor co-existence                 — 1 test  (§11.5)
    Bilateral hostility                       — 1 test  (§11.6)
    No-op suppression contract                — 1 test  (§11.7)
    Same-tick RESOLUTION→BOOKKEEPING          — 1 test  (§11.8)
    Lifecycle persistence                     — 1 test  (§11.9)
    Shared-cap competition (B3)               — 1 test  (§11.10)
    Resolver-key parity                       — 1 test  (§11.11)
    Causal-walk string guard (B2)             — 1 test  (§11.12)
    Re-export audit                           — 1 test  (§11.13)
    HFM3: site_news.py no .faction import     — 1 test  (§11.13a)
    HFM2: SettlementFaction not in reads      — 1 test  (§11.13b)
    D085-E discharge marker                   — 1 test  (§11.14)

Total: 21 tests, default-tier.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path
from typing import Iterable

from hadar import TickScheduler, World
from hadar.command import (
    AddComponent,
    Command,
    EmitEvent,
    LinkedAction,
    UpdateComponent,
)
from hadar.entity import EntityHandle
from hadar.phase import Phase
from hadar.system import System, SystemContext

from hadar.sim import (
    Position,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    SiteNewsSystem,
    bootstrap_site_news,
)
from hadar.sim.faction import SettlementFaction
from hadar.sim.site_news import (
    ANCHOR_FACTION,
    ANCHOR_STRUCTURE,
    MAX_RECORDS_PER_SITE,
    SITE_NEWS_ANCHORS,
    SITE_NEWS_SOURCE_KINDS,
    SITE_RESOLVER,
    SiteNewsLog,
    SiteNewsRecord,
)
from hadar.sim.site_news_query import news_for_site


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SITE_NEWS_PY = PROJECT_ROOT / "hadar" / "sim" / "site_news.py"
SIM_INIT_PY = PROJECT_ROOT / "hadar" / "sim" / "__init__.py"


# ---------------------------------------------------------------------------
# Helpers (mirrors test_d085_site_news.py shapes)
# ---------------------------------------------------------------------------


def _build_world(seed: int = 1) -> World:
    return World(master_seed=seed)


def _spawn_site(world: World, *, name: str, pos: Position) -> EntityHandle:
    """Settlement with both SettlementIdentity AND SettlementLifecycle.
    Mirrors test_d085_site_news._spawn_site."""
    site = world.entities.create()
    world.components.setdefault(Position, {})[site] = pos
    world.components.setdefault(SettlementIdentity, {})[site] = SettlementIdentity(
        name=name,
        founded_at_tick=world.tick,
        founded_by_event=-1,
        initial_residents=0,
    )
    world.components.setdefault(SettlementLifecycle, {})[site] = SettlementLifecycle(
        status=SettlementStatus.OCCUPIED,
        since_tick=world.tick,
        caused_by_event=-1,
    )
    return site


def _emit(world, *, kind, phase=Phase.RESOLUTION, actor=None, subjects=(),
          location=None, payload=None, direct_causes=()):
    return world.ledger.emit(
        tick=world.tick, phase=phase, actor=actor, subjects=subjects,
        kind=kind, location=location, payload=payload or {},
        direct_causes=direct_causes,
    )


def _apply(world, cmds):
    for c in cmds:
        if isinstance(c, AddComponent):
            world.components.setdefault(type(c.component), {})[c.entity] = c.component
        elif isinstance(c, UpdateComponent):
            world.components.setdefault(type(c.component), {})[c.entity] = c.component


def _run_site_news(world, *, tick=None) -> list:
    sys = SiteNewsSystem()
    if tick is not None:
        world.tick = tick
    ctx = SystemContext(world, world.tick, Phase.BOOKKEEPING, subpass=0)
    return list(sys.run(ctx))


# ===========================================================================
# §11.1 — Positive dispatch (2 tests)
# ===========================================================================


def test_faction_hostility_changed_records_on_actor_site():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(
        world,
        kind="faction_hostility_changed",
        actor=site,
        payload={
            "site": site,
            "faction_id": 1,
            "added": (2,),
            "removed": (),
            "new_hostility_set": (2,),
            "tick": world.tick,
        },
    )
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert len(recs) == 1
    rec = recs[0]
    assert rec.event_kind == "faction_hostility_changed"
    assert rec.anchor == ANCHOR_FACTION
    assert rec.anchor == "faction"


def test_resolver_uses_actor_not_payload_site():
    """Defends against payload drift. payload['site'] is a duplicate;
    canonical handle is event.actor. If the two ever diverge, actor wins."""
    world = _build_world()
    bootstrap_site_news(world)
    site_a = _spawn_site(world, name="A", pos=Position(5, 5))
    site_b = _spawn_site(world, name="B", pos=Position(10, 10))
    _emit(
        world,
        kind="faction_hostility_changed",
        actor=site_a,
        payload={
            "site": site_b,           # intentionally diverged from actor
            "faction_id": 1,
            "added": (2,),
            "removed": (),
            "new_hostility_set": (2,),
            "tick": world.tick,
        },
    )
    cmds = _run_site_news(world)
    _apply(world, cmds)
    assert len(news_for_site(world, site_a)) == 1
    assert len(news_for_site(world, site_b)) == 0


# ===========================================================================
# §11.2 — Grievance permanent exclusion (4 tests, D086-E)
# ===========================================================================


def _grievance_excluded_helper(kind: str) -> None:
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind=kind, actor=site)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    assert news_for_site(world, site) == ()


def test_faction_grievance_added_never_records():
    _grievance_excluded_helper("faction_grievance_added")


def test_faction_grievance_refreshed_never_records():
    _grievance_excluded_helper("faction_grievance_refreshed")


def test_faction_grievance_decayed_never_records():
    _grievance_excluded_helper("faction_grievance_decayed")


def test_faction_grievance_resolved_never_records():
    _grievance_excluded_helper("faction_grievance_resolved")


# ===========================================================================
# §11.3 — Host invariant enforcement (B1, 2 tests)
# ===========================================================================


def test_actor_without_settlement_identity_skipped():
    """Entity has SettlementLifecycle but NOT SettlementIdentity. Resolver
    must skip and produce zero records."""
    world = _build_world()
    bootstrap_site_news(world)
    fake = world.entities.create()
    world.components.setdefault(Position, {})[fake] = Position(5, 5)
    world.components.setdefault(SettlementLifecycle, {})[fake] = SettlementLifecycle(
        status=SettlementStatus.OCCUPIED, since_tick=0, caused_by_event=-1,
    )
    _emit(world, kind="faction_hostility_changed", actor=fake)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    log = world.get_component(fake, SiteNewsLog)
    assert log is None


def test_actor_without_settlement_lifecycle_skipped():
    """Entity has SettlementIdentity but NOT SettlementLifecycle. Resolver
    must skip and produce zero records."""
    world = _build_world()
    bootstrap_site_news(world)
    fake = world.entities.create()
    world.components.setdefault(Position, {})[fake] = Position(5, 5)
    world.components.setdefault(SettlementIdentity, {})[fake] = SettlementIdentity(
        name="ghost", founded_at_tick=0, founded_by_event=-1, initial_residents=0,
    )
    _emit(world, kind="faction_hostility_changed", actor=fake)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    log = world.get_component(fake, SiteNewsLog)
    assert log is None


# ===========================================================================
# §11.4 — Stale handle defense (1 test)
# ===========================================================================


def test_actor_destroyed_before_resolver_skipped():
    """Emit, then destroy the actor entity, then run SiteNewsSystem.
    `_coerce_handle` returns None on dead handle → resolver returns []."""
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind="faction_hostility_changed", actor=site)
    # Destroy the site entity before SiteNewsSystem runs.
    for store in list(world.components.values()):
        store.pop(site, None)
    world.entities.destroy(site)
    cmds = _run_site_news(world)
    # Should produce ZERO record-bearing commands (cursor advance is fine).
    add_or_update_log = [
        c for c in cmds
        if isinstance(c, (AddComponent, UpdateComponent))
        and isinstance(c.component, SiteNewsLog)
    ]
    assert add_or_update_log == []


# ===========================================================================
# §11.5 — Multi-anchor co-existence (1 test)
# ===========================================================================


def test_faction_record_coexists_with_raid_record_same_tick():
    world = _build_world()
    bootstrap_site_news(world)
    site_a = _spawn_site(world, name="A", pos=Position(5, 5))
    site_b = _spawn_site(world, name="B", pos=Position(10, 5))
    # raid_initiated payload uses (id, generation) tuples (raid_system.py:223-224).
    _emit(
        world,
        kind="raid_initiated",
        phase=Phase.ACTION,
        actor=None,
        payload={
            "origin_settlement":  (site_a.id, site_a.generation),
            "target_settlement":  (site_b.id, site_b.generation),
            "tick": world.tick,
        },
    )
    _emit(
        world,
        kind="faction_hostility_changed",
        phase=Phase.RESOLUTION,
        actor=site_a,
        payload={
            "site": site_a,
            "faction_id": 1,
            "added": (2,),
            "removed": (),
            "new_hostility_set": (2,),
            "tick": world.tick,
        },
    )
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site_a)
    kinds = {r.event_kind for r in recs}
    assert "raid_initiated" in kinds
    assert "faction_hostility_changed" in kinds
    # Sorted by (recorded_at_tick, event_id).
    sorted_recs = sorted(recs, key=lambda r: (r.recorded_at_tick, r.event_id))
    assert tuple(r.event_id for r in recs) == tuple(r.event_id for r in sorted_recs)


# ===========================================================================
# §11.6 — Bilateral hostility (1 test)
# ===========================================================================


def test_bilateral_hostility_records_at_each_site_only():
    world = _build_world()
    bootstrap_site_news(world)
    site_a = _spawn_site(world, name="A", pos=Position(5, 5))
    site_b = _spawn_site(world, name="B", pos=Position(10, 5))
    for actor, faction_id, added in ((site_a, 1, (2,)), (site_b, 2, (1,))):
        _emit(
            world,
            kind="faction_hostility_changed",
            actor=actor,
            payload={
                "site": actor, "faction_id": faction_id,
                "added": added, "removed": (),
                "new_hostility_set": added, "tick": world.tick,
            },
        )
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs_a = news_for_site(world, site_a)
    recs_b = news_for_site(world, site_b)
    assert len(recs_a) == 1
    assert len(recs_b) == 1
    # No cross-recording. Each site has exactly its own event.
    assert recs_a[0].event_id != recs_b[0].event_id


# ===========================================================================
# §11.7 — No-op suppression contract (1 test)
# ===========================================================================


def test_no_faction_event_means_no_record():
    """When no `faction_hostility_changed` events appear in the ledger,
    SiteNewsSystem produces zero faction records. Confirms the
    suppression contract at the consumer side: D086 only records what
    the producer emits, and D080 Step 4 explicitly suppresses no-ops
    (faction.py:506 — `if projected_set == current_faction.hostility_set:
    continue`)."""
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    # Emit other allowlist kinds but no faction_hostility_changed.
    _emit(world, kind="settlement_abandoned", phase=Phase.ACTION, actor=site)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    faction_recs = [r for r in recs if r.event_kind == "faction_hostility_changed"]
    assert faction_recs == []


# ===========================================================================
# §11.8 — Same-tick RESOLUTION→BOOKKEEPING visibility (1 test)
# ===========================================================================


class _ResolutionFactionEmitter(System):
    """Stub system that emits one faction_hostility_changed at RESOLUTION.

    Verifies cross-phase visibility — RESOLUTION commits before BOOKKEEPING
    runs in the same tick (per `tick.py:_run_phase` semantics)."""
    phase = Phase.RESOLUTION
    reads = frozenset({SettlementIdentity, SettlementLifecycle})
    writes = frozenset()
    emits = frozenset({"faction_hostility_changed"})
    consumes = frozenset()

    def __init__(self, target_site: EntityHandle) -> None:
        self.target_site = target_site
        self._fired = False

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        if self._fired:
            return []
        self._fired = True
        return [EmitEvent(
            kind="faction_hostility_changed",
            actor=self.target_site,
            payload={
                "site": self.target_site, "faction_id": 1,
                "added": (2,), "removed": (), "new_hostility_set": (2,),
                "tick": ctx.tick,
            },
        )]


def test_resolution_emit_visible_to_bookkeeping_same_tick():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    sched = TickScheduler(world)
    sched.register(_ResolutionFactionEmitter(target_site=site))
    sched.register(SiteNewsSystem())
    sched.step()
    recs = news_for_site(world, site)
    assert len(recs) == 1
    rec = recs[0]
    assert rec.event_kind == "faction_hostility_changed"
    # Same-tick: recorded_at_tick is the tick when SiteNewsSystem ran (ctx.tick),
    # which is the SAME tick as the emit. Scheduler advances world.tick AFTER step().
    assert rec.recorded_at_tick == 0


# ===========================================================================
# §11.9 — Lifecycle persistence (1 test)
# ===========================================================================


def test_faction_record_persists_through_abandoned():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind="faction_hostility_changed", actor=site,
          payload={"site": site, "faction_id": 1, "added": (2,),
                   "removed": (), "new_hostility_set": (2,), "tick": 0})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    assert len(news_for_site(world, site)) == 1
    # Flip lifecycle to ABANDONED (D085 §4 host invariant: identity persists,
    # lifecycle status flips; entity not destroyed).
    old_lifecycle = world.get_component(site, SettlementLifecycle)
    world.components[SettlementLifecycle][site] = replace(
        old_lifecycle, status=SettlementStatus.ABANDONED,
    )
    # Records still readable.
    recs = news_for_site(world, site)
    assert len(recs) == 1
    assert recs[0].event_kind == "faction_hostility_changed"


# ===========================================================================
# §11.10 — Shared-cap competition (B3, 1 test)
# ===========================================================================


def test_faction_records_compete_for_shared_cap():
    """Pre-fill site with MAX_RECORDS_PER_SITE structure_destroyed records,
    then add one faction_hostility_changed. New record lands; oldest
    structure record evicted. Documents accepted v1 shared-cap behavior."""
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    # Pre-fill with synthetic event_ids in a high range to avoid collision
    # with the auto-assigned ledger event_id of the live emit below.
    pre_offset = 1000
    pre_records = tuple(
        SiteNewsRecord(
            event_id=pre_offset + i,
            event_kind="structure_destroyed",
            recorded_at_tick=i,
            anchor=ANCHOR_STRUCTURE,
        )
        for i in range(MAX_RECORDS_PER_SITE)
    )
    world.components.setdefault(SiteNewsLog, {})[site] = SiteNewsLog(records=pre_records)
    # Advance world.tick so the new record sorts AFTER pre-fills by tick.
    world.tick = MAX_RECORDS_PER_SITE + 10
    _emit(world, kind="faction_hostility_changed", actor=site,
          payload={"site": site, "faction_id": 1, "added": (2,),
                   "removed": (), "new_hostility_set": (2,), "tick": world.tick})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert len(recs) == MAX_RECORDS_PER_SITE      # cap held
    last = recs[-1]
    assert last.event_kind == "faction_hostility_changed"
    # Oldest pre-fill (event_id=pre_offset, recorded_at_tick=0) evicted.
    assert all(r.event_id != pre_offset for r in recs)


# ===========================================================================
# §11.11 — Resolver-key parity (1 test)
# ===========================================================================


def test_source_kinds_resolver_keys_still_match():
    """D085 rule 10 invariant — source-kind set MUST equal dispatch-table
    key set by construction."""
    assert set(SITE_RESOLVER.keys()) == set(SITE_NEWS_SOURCE_KINDS)


# ===========================================================================
# §11.12 — Causal-walk string guard (B2, 1 test)
# ===========================================================================


_CAUSAL_WALKER_FORBIDDEN_FILES = (
    "tools/run_phase4_exit_criterion.py",
    "tools/run_exit_criterion.py",
    "tools/d079_diagnostic.py",
)


def test_faction_hostility_changed_string_not_in_classifiers():
    """B2 string guard: literal `"faction_hostility_changed"` must NOT
    appear in D076/D078/D079 walker source files. Forbidden file list is
    EXPLICIT (no globs). Other repo files unscanned by design."""
    forbidden_literal = '"faction_hostility_changed"'
    forbidden_literal_alt = "'faction_hostility_changed'"
    for relpath in _CAUSAL_WALKER_FORBIDDEN_FILES:
        path = PROJECT_ROOT / relpath
        if not path.exists():
            continue       # file may not exist in all branches; skip cleanly
        src = path.read_text(encoding="utf-8")
        assert forbidden_literal not in src, (
            f"Forbidden faction-kind string in classifier {relpath}: "
            f"would silently couple D086 to D076/D078/D079 walks."
        )
        assert forbidden_literal_alt not in src, (
            f"Forbidden faction-kind string in classifier {relpath}."
        )


# ===========================================================================
# §11.13 — Re-export audit (1 test)
# ===========================================================================


def _imported_names_from_init(src: str, module_basename: str) -> set[str]:
    tree = ast.parse(src)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            # Relative imports lose the dot prefix in node.module; check the basename.
            if mod == module_basename or mod.endswith("." + module_basename):
                for alias in node.names:
                    names.add(alias.asname or alias.name)
    return names


def test_anchor_faction_not_re_exported():
    """B5 surface preservation — D086 must NOT add ANCHOR_FACTION to the
    package re-export surface. Stays submodule-only via `hadar.sim.site_news`."""
    src = SIM_INIT_PY.read_text(encoding="utf-8")
    site_news_imports = _imported_names_from_init(src, "site_news")
    assert "ANCHOR_FACTION" not in site_news_imports


# ===========================================================================
# §11.13a — HFM3 enforcement: site_news.py does NOT import faction module
# ===========================================================================


def test_site_news_does_not_import_faction_module():
    """HFM3 — site_news.py uses the literal `"faction_hostility_changed"`.
    A `from .faction import …` (or any path ending in `.faction`) would
    silently couple the modules. Forbidden."""
    src = SITE_NEWS_PY.read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        mod = node.module or ""
        # Reject module name == "faction" OR any dotted path ending in ".faction".
        is_faction = (mod == "faction") or mod.endswith(".faction")
        if is_faction:
            raise AssertionError(
                f"site_news.py imports from faction module ({mod!r}); "
                f"HFM3 requires the faction event-kind string to be inlined."
            )


# ===========================================================================
# §11.13b — HFM2 enforcement: SettlementFaction not in SiteNewsSystem.reads
# ===========================================================================


def test_site_news_system_reads_excludes_settlement_faction():
    """HFM2 — D086 resolver only validates identity/lifecycle host
    components. Adding SettlementFaction to reads would silently broaden
    the system's data dependency."""
    sys = SiteNewsSystem()
    assert SettlementFaction not in sys.reads


# ===========================================================================
# §11.14 — D085-E discharge marker (1 test)
# ===========================================================================


def test_d085_e_discharge_marker():
    """Symbolic checkpoint that D085-E (D080 inclusion DEFERRED) is now
    DISCHARGED v1 by `faction_hostility_changed` admission."""
    assert "faction_hostility_changed" in SITE_NEWS_SOURCE_KINDS
    assert ANCHOR_FACTION in SITE_NEWS_ANCHORS
