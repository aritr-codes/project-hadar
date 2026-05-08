"""D085 v1 unit tests: Site-news v0.

Spec source of truth: ``D085_SPEC_DRAFT.md`` v1.1 (post Codex consult AMEND
+ post spec-review pass; Codex thread ``019e0351-2cb5-7291-aee6-6b919dc3f561``).

Coverage map (matches spec §10.1):
    Cursor monotone invariant            — 5 tests
    Per-kind dispatch (9 kinds × 2)      — 18 tests
    Heterogeneous lag (BLOCKER 1)        — 4 tests
    Multi-anchor events                  — 3 tests
    Payload-shape edges (B2)             — 3 tests
    Cohort persistence regression (B3)   — 1 test
    Bootstrap helper (B4)                — 3 tests
    Lifecycle persistence                — 2 tests
    Pruning                              — 5 tests
    Singleton enforcement                — 3 tests
    Honesty / contract                   — 8 tests
    AST guards (B5 re-export audit)      — 5 tests
    D079 regression (harness invocation deferred to harness rerun)
    Player-not-privileged                — 2 tests
    Determinism                          — 3 tests
    Wounded explicit exclusion           — 1 test
    D080 / D078 explicit exclusion       — 2 tests

Total: ~63 tests, default-tier.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from hadar import TickScheduler, World
from hadar.command import (
    AddComponent,
    EmitEvent,
    LinkedAction,
    RemoveComponent,
    UpdateComponent,
)
from hadar.entity import EntityHandle
from hadar.errors import SystemContractError
from hadar.phase import Phase
from hadar.system import SystemContext

from hadar.sim import (
    PartOfSettlement,
    Position,
    ResidentOf,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    SiteNewsSystem,
    Stockpile,
    Structure,
    bootstrap_site_news,
    spawn_settlement,
)
from hadar.sim.raid import RaidCohort
from hadar.sim.site_news import (
    ANCHOR_LIFECYCLE,
    ANCHOR_MEMBERSHIP,
    ANCHOR_MORTALITY,
    ANCHOR_RAID_LOCAL,
    ANCHOR_STRUCTURE,
    MAX_RECORDS_PER_SITE,
    SITE_NEWS_ANCHORS,
    SITE_NEWS_SOURCE_KINDS,
    SITE_RESOLVER,
    SiteNewsCursor,
    SiteNewsLog,
    SiteNewsRecord,
    _coerce_handle,
    assert_singleton_site_news_system,
)
from hadar.sim.site_news_query import news_for_site


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SITE_NEWS_PY = PROJECT_ROOT / "hadar" / "sim" / "site_news.py"
SITE_NEWS_QUERY_PY = PROJECT_ROOT / "hadar" / "sim" / "site_news_query.py"
HARNESS_PY = PROJECT_ROOT / "tools" / "run_phase4_exit_criterion.py"
SIM_INIT_PY = PROJECT_ROOT / "hadar" / "sim" / "__init__.py"


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def _build_world(seed: int = 1) -> World:
    return World(master_seed=seed)


def _spawn_site(world: World, *, name: str, pos: Position) -> EntityHandle:
    """Light-weight settlement: identity + lifecycle + position only.

    Avoids spawn_settlement's stockpile/granary noise so tests focus on
    SiteNewsLog ingestion.
    """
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


def _emit(world, *, kind, phase=Phase.ACTION, actor=None, subjects=(), location=None,
          payload=None, direct_causes=()):
    return world.ledger.emit(
        tick=world.tick, phase=phase, actor=actor, subjects=subjects,
        kind=kind, location=location, payload=payload or {},
        direct_causes=direct_causes,
    )


def _apply(world, cmds):
    """Apply SiteNewsSystem commands manually (bypass scheduler)."""
    for c in cmds:
        if isinstance(c, AddComponent):
            world.components.setdefault(type(c.component), {})[c.entity] = c.component
        elif isinstance(c, UpdateComponent):
            world.components.setdefault(type(c.component), {})[c.entity] = c.component


def _run_site_news(world, *, tick=None) -> list:
    """Invoke SiteNewsSystem.run() at the supplied tick (default world.tick)
    and return the command list. Does NOT apply commands — caller picks."""
    sys = SiteNewsSystem()
    if tick is not None:
        world.tick = tick
    ctx = SystemContext(world, world.tick, Phase.BOOKKEEPING, subpass=0)
    return list(sys.run(ctx))


# ===========================================================================
# Cursor monotone invariant — 5 tests
# ===========================================================================


def test_cursor_initial_value_is_minus_one():
    world = _build_world()
    bootstrap_site_news(world)
    entries = list(world.query(SiteNewsCursor))
    assert len(entries) == 1
    _, cursor = entries[0]
    assert cursor.last_event_id_seen == -1


def test_cursor_advances_to_max_visible_event_id():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind="settlement_abandoned", actor=site, location=(5, 5),
          payload={"final_stockpile": 0, "since_tick": 0})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    _, cursor = list(world.query(SiteNewsCursor))[0]
    assert cursor.last_event_id_seen == len(world.ledger) - 1


def test_cursor_no_op_on_empty_tick_after_first_run():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind="settlement_abandoned", actor=site, location=(5, 5))
    cmds1 = _run_site_news(world)
    _apply(world, cmds1)
    _, cursor1 = list(world.query(SiteNewsCursor))[0]
    cmds2 = _run_site_news(world)
    # No new events; system returns empty.
    assert cmds2 == []
    _, cursor2 = list(world.query(SiteNewsCursor))[0]
    assert cursor2.last_event_id_seen == cursor1.last_event_id_seen


def test_cursor_persists_across_abandonment():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind="settlement_abandoned", actor=site)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    # Flip site to ABANDONED status.
    lc = world.components[SettlementLifecycle][site]
    world.components[SettlementLifecycle][site] = SettlementLifecycle(
        status=SettlementStatus.ABANDONED,
        since_tick=lc.since_tick,
        caused_by_event=lc.caused_by_event,
    )
    # Cursor entity is OTHER than the site; should not be affected.
    entries = list(world.query(SiteNewsCursor))
    assert len(entries) == 1


def test_cursor_advance_is_monotone_across_multiple_ticks():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    last_seen = -1
    for t in range(3):
        world.tick = t
        _emit(world, kind="settlement_abandoned", actor=site)
        cmds = _run_site_news(world)
        _apply(world, cmds)
        _, cur = list(world.query(SiteNewsCursor))[0]
        assert cur.last_event_id_seen >= last_seen
        last_seen = cur.last_event_id_seen


# ===========================================================================
# Per-kind dispatch — 18 tests (9 kinds × positive + negative)
# ===========================================================================


def _make_structure(world: World, site: EntityHandle, *, status="ruined") -> EntityHandle:
    s = world.entities.create()
    world.components.setdefault(Position, {})[s] = world.components[Position][site]
    world.components.setdefault(PartOfSettlement, {})[s] = PartOfSettlement(settlement=site)
    world.components.setdefault(Structure, {})[s] = Structure(
        kind="granary", integrity=0 if status == "ruined" else 10000, status=status,
    )
    return s


def test_dispatch_structure_destroyed_records():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    structure = _make_structure(world, site)
    _emit(world, kind="structure_destroyed", actor=site, subjects=(structure,))
    cmds = _run_site_news(world)
    _apply(world, cmds)
    log = world.get_component(site, SiteNewsLog)
    assert log is not None
    assert any(r.event_kind == "structure_destroyed" and r.anchor == ANCHOR_STRUCTURE
               for r in log.records)


def test_dispatch_structure_destroyed_no_partofsettlement_records_nothing():
    world = _build_world()
    bootstrap_site_news(world)
    # Subject lacking PartOfSettlement → resolver returns []
    orphan = world.entities.create()
    world.components.setdefault(Position, {})[orphan] = Position(0, 0)
    world.components.setdefault(Structure, {})[orphan] = Structure(
        kind="granary", integrity=0, status="ruined",
    )
    _emit(world, kind="structure_destroyed", actor=None, subjects=(orphan,))
    cmds = _run_site_news(world)
    _apply(world, cmds)
    # Cursor-only command + no per-site UpdateComponent.
    site_writes = [c for c in cmds if isinstance(c.component if hasattr(c, "component") else None,
                                                   SiteNewsLog)]
    assert site_writes == []


def test_dispatch_structure_repair_started_records():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    structure = _make_structure(world, site)
    _emit(world, kind="structure_repair_started", actor=site, subjects=(structure,))
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert any(r.event_kind == "structure_repair_started" for r in recs)


def test_dispatch_structure_repair_started_no_subject_records_nothing():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind="structure_repair_started", actor=site, subjects=())
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert recs == ()


def test_dispatch_structure_repaired_records():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    structure = _make_structure(world, site, status="intact")
    _emit(world, kind="structure_repaired", actor=site, subjects=(structure,))
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert len(recs) == 1
    assert recs[0].event_kind == "structure_repaired"
    assert recs[0].anchor == ANCHOR_STRUCTURE


def test_dispatch_structure_repaired_no_partofsettlement_records_nothing():
    world = _build_world()
    bootstrap_site_news(world)
    orphan = world.entities.create()
    world.components.setdefault(Structure, {})[orphan] = Structure(
        kind="granary", integrity=10000, status="intact",
    )
    _emit(world, kind="structure_repaired", actor=None, subjects=(orphan,))
    cmds = _run_site_news(world)
    # Only cursor advance, no SiteNewsLog write.
    sn_writes = [c for c in cmds if isinstance(getattr(c, "component", None), SiteNewsLog)]
    assert sn_writes == []


def test_dispatch_raid_initiated_records_both_sites():
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    b = _spawn_site(world, name="B", pos=Position(20, 20))
    _emit(world, kind="raid_initiated", actor=None,
          payload={
              "origin_settlement": (a.id, a.generation),
              "target_settlement": (b.id, b.generation),
          })
    cmds = _run_site_news(world)
    _apply(world, cmds)
    assert any(r.event_kind == "raid_initiated" and r.anchor == ANCHOR_RAID_LOCAL
               for r in news_for_site(world, a))
    assert any(r.event_kind == "raid_initiated" and r.anchor == ANCHOR_RAID_LOCAL
               for r in news_for_site(world, b))


def test_dispatch_raid_initiated_missing_payload_records_nothing():
    world = _build_world()
    bootstrap_site_news(world)
    _emit(world, kind="raid_initiated", payload={})
    cmds = _run_site_news(world)
    sn_writes = [c for c in cmds if isinstance(getattr(c, "component", None), SiteNewsLog)]
    assert sn_writes == []


def test_dispatch_raid_concluded_records_both_sites_via_cohort():
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    b = _spawn_site(world, name="B", pos=Position(20, 20))
    cohort = world.entities.create()
    world.components.setdefault(RaidCohort, {})[cohort] = RaidCohort(
        origin_settlement=a, target_settlement=b, stage="concluded",
        initiated_event_id=-1,
    )
    _emit(world, kind="raid_concluded", actor=cohort,
          payload={"raiders_returned": 2, "defenders_engaged": 1})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    assert any(r.event_kind == "raid_concluded" for r in news_for_site(world, a))
    assert any(r.event_kind == "raid_concluded" for r in news_for_site(world, b))


def test_dispatch_raid_concluded_no_cohort_records_nothing():
    world = _build_world()
    bootstrap_site_news(world)
    fake_actor = world.entities.create()  # no RaidCohort component
    _emit(world, kind="raid_concluded", actor=fake_actor)
    cmds = _run_site_news(world)
    sn_writes = [c for c in cmds if isinstance(getattr(c, "component", None), SiteNewsLog)]
    assert sn_writes == []


def test_dispatch_absorbed_records_both_sites():
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    b = _spawn_site(world, name="B", pos=Position(20, 20))
    _emit(world, kind="absorbed", actor=b, payload={
        "origin_site_id": (a.id, a.generation),
        "destination_site_id": (b.id, b.generation),
    })
    cmds = _run_site_news(world)
    _apply(world, cmds)
    assert any(r.event_kind == "absorbed" and r.anchor == ANCHOR_MEMBERSHIP
               for r in news_for_site(world, a))
    assert any(r.event_kind == "absorbed" and r.anchor == ANCHOR_MEMBERSHIP
               for r in news_for_site(world, b))


def test_dispatch_absorbed_missing_payload_records_nothing():
    world = _build_world()
    bootstrap_site_news(world)
    _emit(world, kind="absorbed", payload={})
    cmds = _run_site_news(world)
    sn_writes = [c for c in cmds if isinstance(getattr(c, "component", None), SiteNewsLog)]
    assert sn_writes == []


def test_dispatch_settlement_founded_records():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="NEW", pos=Position(10, 10))
    _emit(world, kind="settlement_founded", payload={"site_id": site})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert any(r.event_kind == "settlement_founded" and r.anchor == ANCHOR_LIFECYCLE
               for r in recs)


def test_dispatch_settlement_founded_no_site_id_records_nothing():
    world = _build_world()
    bootstrap_site_news(world)
    _emit(world, kind="settlement_founded", payload={})
    cmds = _run_site_news(world)
    sn_writes = [c for c in cmds if isinstance(getattr(c, "component", None), SiteNewsLog)]
    assert sn_writes == []


def test_dispatch_settlement_abandoned_records():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind="settlement_abandoned", actor=site)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert any(r.event_kind == "settlement_abandoned" and r.anchor == ANCHOR_LIFECYCLE
               for r in recs)


def test_dispatch_settlement_abandoned_actor_not_site_records_nothing():
    world = _build_world()
    bootstrap_site_news(world)
    fake = world.entities.create()
    world.components.setdefault(Position, {})[fake] = Position(0, 0)
    _emit(world, kind="settlement_abandoned", actor=fake)
    cmds = _run_site_news(world)
    sn_writes = [c for c in cmds if isinstance(getattr(c, "component", None), SiteNewsLog)]
    assert sn_writes == []


def test_dispatch_died_with_was_resident_of_records():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    victim = world.entities.create()
    _emit(world, kind="died", subjects=(victim,),
          payload={"was_resident_of": site, "cause": "predation"})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert any(r.event_kind == "died" and r.anchor == ANCHOR_MORTALITY for r in recs)


def test_dispatch_died_wilderness_records_nothing():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    victim = world.entities.create()
    _emit(world, kind="died", subjects=(victim,),
          payload={"was_resident_of": None, "cause": "predation"})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert recs == ()


# ===========================================================================
# Heterogeneous lag — 4 tests
# ===========================================================================


def test_lag_action_event_recorded_same_tick():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    world.tick = 0
    a = _spawn_site(world, name="OO", pos=Position(20, 20))
    _emit(world, kind="raid_initiated", phase=Phase.ACTION,
          payload={"origin_settlement": (site.id, site.generation),
                   "target_settlement": (a.id, a.generation)})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    rec = next(r for r in news_for_site(world, site) if r.event_kind == "raid_initiated")
    assert rec.recorded_at_tick == 0


def test_lag_resolution_event_recorded_same_tick():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    world.tick = 7
    victim = world.entities.create()
    _emit(world, kind="died", phase=Phase.RESOLUTION, subjects=(victim,),
          payload={"was_resident_of": site, "cause": "predation"})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    rec = next(r for r in news_for_site(world, site) if r.event_kind == "died")
    assert rec.recorded_at_tick == 7


def test_lag_reaction_event_recorded_same_tick():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    structure = _make_structure(world, site)
    world.tick = 3
    _emit(world, kind="structure_destroyed", phase=Phase.REACTION,
          actor=site, subjects=(structure,))
    cmds = _run_site_news(world)
    _apply(world, cmds)
    rec = next(r for r in news_for_site(world, site) if r.event_kind == "structure_destroyed")
    assert rec.recorded_at_tick == 3


def test_lag_bookkeeping_event_recorded_t_plus_1():
    """raid_concluded emits in BOOKKEEPING. SiteNewsSystem at tick T's
    BOOKKEEPING phase-start sees ledger PREFIX excluding peer-BOOKKEEPING
    events. Therefore raid_concluded is recorded at tick T+1.
    """
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    b = _spawn_site(world, name="B", pos=Position(20, 20))
    cohort = world.entities.create()
    world.components.setdefault(RaidCohort, {})[cohort] = RaidCohort(
        origin_settlement=a, target_settlement=b, stage="engaged",
        initiated_event_id=-1,
    )
    # Tick T: simulate that the ledger has the event committed BEFORE the
    # next BOOKKEEPING run. This mimics next-tick visibility.
    world.tick = 5
    _emit(world, kind="raid_concluded", phase=Phase.BOOKKEEPING, actor=cohort,
          payload={"raiders_returned": 2, "defenders_engaged": 1})
    # Now run SiteNewsSystem at tick T+1 (mimics next BOOKKEEPING).
    world.tick = 6
    cmds = _run_site_news(world)
    _apply(world, cmds)
    rec = next(r for r in news_for_site(world, a) if r.event_kind == "raid_concluded")
    assert rec.recorded_at_tick == 6


# ===========================================================================
# Multi-anchor — 3 tests
# ===========================================================================


def test_multi_anchor_raid_initiated_origin_eq_target_dedupes():
    """Degenerate same-site raid: seen-set filters duplicate."""
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind="raid_initiated", payload={
        "origin_settlement": (a.id, a.generation),
        "target_settlement": (a.id, a.generation),
    })
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = [r for r in news_for_site(world, a) if r.event_kind == "raid_initiated"]
    assert len(recs) == 1


def test_multi_anchor_absorbed_origin_eq_destination_dedupes():
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind="absorbed", actor=a, payload={
        "origin_site_id": (a.id, a.generation),
        "destination_site_id": (a.id, a.generation),
    })
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = [r for r in news_for_site(world, a) if r.event_kind == "absorbed"]
    assert len(recs) == 1


def test_multi_anchor_raid_concluded_distinct_sites():
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    b = _spawn_site(world, name="B", pos=Position(20, 20))
    cohort = world.entities.create()
    world.components.setdefault(RaidCohort, {})[cohort] = RaidCohort(
        origin_settlement=a, target_settlement=b, stage="concluded",
        initiated_event_id=-1,
    )
    _emit(world, kind="raid_concluded", actor=cohort)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    assert any(r.event_kind == "raid_concluded" for r in news_for_site(world, a))
    assert any(r.event_kind == "raid_concluded" for r in news_for_site(world, b))


# ===========================================================================
# Payload-shape edges (B2) — 3 tests
# ===========================================================================


def test_coerce_handle_accepts_tuple_form():
    world = _build_world()
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    coerced = _coerce_handle(world, (site.id, site.generation))
    assert coerced == site


def test_coerce_handle_accepts_raw_entity_handle():
    world = _build_world()
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    coerced = _coerce_handle(world, site)
    assert coerced == site


def test_coerce_handle_rejects_stale_generation():
    world = _build_world()
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    stale = (site.id, site.generation + 99)
    assert _coerce_handle(world, stale) is None


# ===========================================================================
# Cohort persistence regression (B3) — 1 test
# ===========================================================================


def test_raid_concluded_resolver_works_after_cohort_stage_concluded():
    """RaidReturnSystem flips cohort.stage to 'concluded' but does NOT
    DestroyEntity. SiteNewsSystem must still resolve origin/target."""
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    b = _spawn_site(world, name="B", pos=Position(20, 20))
    cohort = world.entities.create()
    world.components.setdefault(RaidCohort, {})[cohort] = RaidCohort(
        origin_settlement=a, target_settlement=b, stage="concluded",
        initiated_event_id=-1,
    )
    _emit(world, kind="raid_concluded", actor=cohort)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    assert news_for_site(world, a)
    assert news_for_site(world, b)


# ===========================================================================
# Bootstrap helper (B4) — 3 tests
# ===========================================================================


def test_bootstrap_creates_one_cursor():
    world = _build_world()
    handle = bootstrap_site_news(world)
    assert isinstance(handle, EntityHandle)
    entries = list(world.query(SiteNewsCursor))
    assert len(entries) == 1
    assert entries[0][0] == handle


def test_bootstrap_double_call_raises():
    world = _build_world()
    bootstrap_site_news(world)
    with pytest.raises(SystemContractError, match="bootstrap_site_news"):
        bootstrap_site_news(world)


def test_run_without_bootstrap_raises():
    world = _build_world()
    sys = SiteNewsSystem()
    ctx = SystemContext(world, world.tick, Phase.BOOKKEEPING, subpass=0)
    with pytest.raises(SystemContractError, match="no SiteNewsCursor"):
        list(sys.run(ctx))


# ===========================================================================
# Lifecycle persistence — 2 tests
# ===========================================================================


def test_log_persists_through_abandoned_status():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    _emit(world, kind="settlement_abandoned", actor=site)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    # Flip lifecycle to ABANDONED.
    lc = world.components[SettlementLifecycle][site]
    world.components[SettlementLifecycle][site] = SettlementLifecycle(
        status=SettlementStatus.ABANDONED, since_tick=lc.since_tick,
        caused_by_event=lc.caused_by_event,
    )
    # Log still queryable.
    recs = news_for_site(world, site)
    assert any(r.event_kind == "settlement_abandoned" for r in recs)


def test_log_accumulates_across_ticks():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    structure = _make_structure(world, site)
    world.tick = 0
    _emit(world, kind="structure_destroyed", actor=site, subjects=(structure,))
    _apply(world, _run_site_news(world))
    world.tick = 1
    _emit(world, kind="structure_repair_started", actor=site, subjects=(structure,))
    _apply(world, _run_site_news(world))
    recs = news_for_site(world, site)
    assert len(recs) == 2
    assert recs[0].recorded_at_tick == 0
    assert recs[1].recorded_at_tick == 1


# ===========================================================================
# Pruning — 5 tests
# ===========================================================================


def test_prune_under_cap_keeps_all():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    for i in range(5):
        world.tick = i
        _emit(world, kind="settlement_abandoned", actor=site)
        _apply(world, _run_site_news(world))
    recs = news_for_site(world, site)
    assert len(recs) == 5


def test_prune_at_cap_keeps_cap():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    for i in range(MAX_RECORDS_PER_SITE):
        world.tick = i
        _emit(world, kind="settlement_abandoned", actor=site)
        _apply(world, _run_site_news(world))
    recs = news_for_site(world, site)
    assert len(recs) == MAX_RECORDS_PER_SITE


def test_prune_over_cap_drops_oldest():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    for i in range(MAX_RECORDS_PER_SITE + 5):
        world.tick = i
        _emit(world, kind="settlement_abandoned", actor=site)
        _apply(world, _run_site_news(world))
    recs = news_for_site(world, site)
    assert len(recs) == MAX_RECORDS_PER_SITE
    # Oldest 5 dropped: tick 0..4 should not be present.
    for r in recs:
        assert r.recorded_at_tick >= 5


def test_prune_oldest_first_ordering():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    for i in range(MAX_RECORDS_PER_SITE + 3):
        world.tick = i
        _emit(world, kind="settlement_abandoned", actor=site)
        _apply(world, _run_site_news(world))
    recs = news_for_site(world, site)
    # Records sorted by (recorded_at_tick, event_id) ascending.
    keys = [(r.recorded_at_tick, r.event_id) for r in recs]
    assert keys == sorted(keys)


def test_prune_per_site_not_global():
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    b = _spawn_site(world, name="B", pos=Position(20, 20))
    # Fill A to cap; then add events to B. B's log unaffected by A's prune.
    for i in range(MAX_RECORDS_PER_SITE + 5):
        world.tick = i
        _emit(world, kind="settlement_abandoned", actor=a)
    for i in range(3):
        world.tick = MAX_RECORDS_PER_SITE + 5 + i
        _emit(world, kind="settlement_abandoned", actor=b)
    _apply(world, _run_site_news(world))
    a_recs = news_for_site(world, a)
    b_recs = news_for_site(world, b)
    assert len(a_recs) == MAX_RECORDS_PER_SITE
    assert len(b_recs) == 3


# ===========================================================================
# Singleton enforcement — 3 tests
# ===========================================================================


def test_two_site_news_systems_raises():
    world = _build_world()
    sched = TickScheduler(world)
    sched.register(SiteNewsSystem())
    with pytest.raises(SystemContractError, match="At most one SiteNewsSystem"):
        sched.register(SiteNewsSystem())


def test_subclass_caught_via_isinstance():
    class MySiteNewsSystem(SiteNewsSystem):
        pass
    world = _build_world()
    sched = TickScheduler(world)
    sched.register(SiteNewsSystem())
    with pytest.raises(SystemContractError):
        sched.register(MySiteNewsSystem())


def test_single_site_news_system_ok():
    world = _build_world()
    sched = TickScheduler(world)
    sched.register(SiteNewsSystem())  # no raise


# ===========================================================================
# Honesty / contract — 8 tests
# ===========================================================================


def test_consumes_enumerates_source_kinds():
    sys = SiteNewsSystem()
    assert sys.consumes == SITE_NEWS_SOURCE_KINDS


def test_emits_is_empty_frozenset():
    sys = SiteNewsSystem()
    assert sys.emits == frozenset()


def test_writes_locked_set():
    sys = SiteNewsSystem()
    assert sys.writes == frozenset({SiteNewsLog, SiteNewsCursor})


def test_reads_includes_required_components():
    sys = SiteNewsSystem()
    required = {SettlementIdentity, SettlementLifecycle, SiteNewsLog,
                SiteNewsCursor, PartOfSettlement, RaidCohort}
    assert required.issubset(sys.reads)


def test_no_rng_call_in_module():
    src = SITE_NEWS_PY.read_text()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            assert not (node.value.id == "ctx" and node.attr == "rng"), \
                "site_news.py must not call ctx.rng"


def test_no_present_population_import():
    src = SITE_NEWS_PY.read_text()
    assert "present_population" not in src


def test_phase_locked_to_bookkeeping():
    sys = SiteNewsSystem()
    assert sys.phase == Phase.BOOKKEEPING


def test_source_kinds_resolver_keys_match():
    """Resolver dispatch table covers exactly the v1 allowlist."""
    assert set(SITE_RESOLVER.keys()) == set(SITE_NEWS_SOURCE_KINDS)


# ===========================================================================
# AST guards (B5 re-export audit) — 5 tests
# ===========================================================================


def _imported_names_from_module(src: str, module: str) -> set[str]:
    """Return the set of imported names from ``module``.

    Matches both absolute imports (``from hadar.sim import X``, level=0,
    module="hadar.sim") and relative imports inside the same package
    (``from .site_news import X``, level=1, module="site_news"). For
    relative imports the caller passes the bare module name without
    leading dot.
    """
    tree = ast.parse(src)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == module:
            for alias in node.names:
                names.add(alias.name)
    return names


def test_harness_does_not_import_d085_restricted_symbols():
    src = HARNESS_PY.read_text()
    for module in ("hadar.sim", "hadar.sim.site_news", "hadar.sim.site_news_query"):
        names = _imported_names_from_module(src, module)
        for forbidden in ("SiteNewsLog", "SiteNewsRecord", "SiteNewsCursor",
                          "news_for_site", "SITE_NEWS_SOURCE_KINDS",
                          "ANCHOR_STRUCTURE", "ANCHOR_RAID_LOCAL",
                          "ANCHOR_MEMBERSHIP", "ANCHOR_LIFECYCLE",
                          "ANCHOR_MORTALITY", "SITE_RESOLVER"):
            assert forbidden not in names, \
                f"D085-G violation: harness imports forbidden symbol {forbidden!r} from {module}"


def test_harness_walker_body_does_not_reference_d085_symbols():
    """_ledger_walk and surrounding classifier code must not reference
    D085 component / record / cursor / query names by string."""
    src = HARNESS_PY.read_text()
    for forbidden in ("SiteNewsLog", "SiteNewsRecord", "SiteNewsCursor",
                      "news_for_site", "SITE_NEWS_SOURCE_KINDS"):
        assert forbidden not in src, \
            f"D085-G violation: harness body contains forbidden symbol {forbidden!r}"


def test_sim_init_re_export_audit():
    """hadar/sim/__init__.py re-exports ONLY SiteNewsSystem and
    bootstrap_site_news. All other D085 symbols stay submodule-only.

    Module name passed without leading dot per ``ast.ImportFrom.module``
    semantics for relative imports (level=1)."""
    src = SIM_INIT_PY.read_text()
    names = _imported_names_from_module(src, "site_news")
    assert names == {"SiteNewsSystem", "bootstrap_site_news"}, (
        f"D085 re-export surface mismatch: {names}"
    )


def test_ledger_walk_uses_only_direct_causes():
    """_ledger_walk references direct_causes as the only chain axis.

    Harness may import SiteNewsSystem + bootstrap_site_news for
    registration, but the walker / classifier body must never read
    SiteNewsLog/Record/Cursor names — covered by
    test_harness_walker_body_does_not_reference_d085_symbols.
    """
    src = HARNESS_PY.read_text()
    assert "direct_causes" in src


def test_sim_init_does_not_re_export_restricted_d085_symbols():
    src = SIM_INIT_PY.read_text()
    # All __all__ entries on lines that mention SiteNews-prefixed names.
    for forbidden in ("SiteNewsLog", "SiteNewsRecord", "SiteNewsCursor",
                      "news_for_site", "SITE_NEWS_SOURCE_KINDS",
                      "SITE_NEWS_ANCHORS", "ANCHOR_STRUCTURE",
                      "ANCHOR_RAID_LOCAL", "ANCHOR_MEMBERSHIP",
                      "ANCHOR_LIFECYCLE", "ANCHOR_MORTALITY",
                      "MAX_RECORDS_PER_SITE", "SITE_RESOLVER",
                      "_coerce_handle"):
        assert f'"{forbidden}"' not in src, \
            f"D085-G violation: __init__.py re-exports forbidden symbol {forbidden!r}"


# ===========================================================================
# Player-not-privileged — 2 tests
# ===========================================================================


def test_player_resident_died_records_same_as_npc():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    player = world.entities.create()  # treated as a creature
    _emit(world, kind="died", subjects=(player,),
          payload={"was_resident_of": site, "cause": "raid"})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    assert any(r.event_kind == "died" for r in news_for_site(world, site))


def test_player_attacker_raid_records_on_cohort_sites():
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    b = _spawn_site(world, name="B", pos=Position(20, 20))
    cohort = world.entities.create()
    world.components.setdefault(RaidCohort, {})[cohort] = RaidCohort(
        origin_settlement=a, target_settlement=b, stage="concluded",
        initiated_event_id=-1,
    )
    _emit(world, kind="raid_concluded", actor=cohort)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    assert news_for_site(world, a) and news_for_site(world, b)


# ===========================================================================
# Determinism — 3 tests
# ===========================================================================


def _build_seeded_world(seed: int) -> tuple[World, EntityHandle]:
    world = World(master_seed=seed)
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    structure = _make_structure(world, site)
    _emit(world, kind="structure_destroyed", actor=site, subjects=(structure,))
    _emit(world, kind="settlement_abandoned", actor=site)
    _apply(world, _run_site_news(world))
    return world, site


def test_determinism_same_seed_same_records():
    w1, s1 = _build_seeded_world(42)
    w2, s2 = _build_seeded_world(42)
    r1 = news_for_site(w1, s1)
    r2 = news_for_site(w2, s2)
    assert [(r.event_id, r.event_kind, r.recorded_at_tick, r.anchor) for r in r1] == \
           [(r.event_id, r.event_kind, r.recorded_at_tick, r.anchor) for r in r2]


def test_determinism_record_ordering_stable():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    for tick in range(10):
        world.tick = tick
        _emit(world, kind="settlement_abandoned", actor=site)
    _apply(world, _run_site_news(world))
    recs = news_for_site(world, site)
    keys = [(r.recorded_at_tick, r.event_id) for r in recs]
    assert keys == sorted(keys)


def test_determinism_two_sites_iteration_order():
    """Per-site dispatch ordered by (handle.id, generation)."""
    world = _build_world()
    bootstrap_site_news(world)
    a = _spawn_site(world, name="A", pos=Position(5, 5))
    b = _spawn_site(world, name="B", pos=Position(20, 20))
    _emit(world, kind="settlement_abandoned", actor=a)
    _emit(world, kind="settlement_abandoned", actor=b)
    cmds = _run_site_news(world)
    site_writes = [c for c in cmds if isinstance(getattr(c, "component", None), SiteNewsLog)]
    # Lower-id first (deterministic).
    assert [c.entity for c in site_writes] == sorted(
        [c.entity for c in site_writes], key=lambda h: (h.id, h.generation)
    )


# ===========================================================================
# Wounded explicit exclusion — 1 test
# ===========================================================================


def test_wounded_event_never_records():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    victim = world.entities.create()
    _emit(world, kind="wounded", subjects=(victim,),
          payload={"raid_id": 1, "attacker_id": 2, "victim_id": victim.id})
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert recs == ()
    # Confirm "wounded" is NOT in the allowlist.
    assert "wounded" not in SITE_NEWS_SOURCE_KINDS


# ===========================================================================
# D080 / D078 explicit exclusion — 2 tests
# ===========================================================================


def test_faction_grievance_events_never_record():
    """Honesty lock — the four grievance kinds remain permanently
    excluded under D086-E. The hostility-change kind moved out of
    this test in D086 v1 (HFM1) and is covered by
    `tests/test_d086_faction_observer.py`.
    """
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    for kind in ("faction_grievance_added", "faction_grievance_refreshed",
                 "faction_grievance_decayed", "faction_grievance_resolved"):
        _emit(world, kind=kind, actor=site)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert recs == ()


def test_supply_events_never_record():
    world = _build_world()
    bootstrap_site_news(world)
    site = _spawn_site(world, name="A", pos=Position(5, 5))
    for kind in ("supply_dependency_established", "supply_dependency_satisfied",
                 "supply_dependency_due_unsatisfied",
                 "supply_delivery_missed_or_insufficient",
                 "supply_dependency_impaired", "supply_dependency_broken",
                 "rationing_failed", "hunger_critical"):
        _emit(world, kind=kind, actor=site)
    cmds = _run_site_news(world)
    _apply(world, cmds)
    recs = news_for_site(world, site)
    assert recs == ()
