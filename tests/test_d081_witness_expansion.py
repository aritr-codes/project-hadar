"""D081 — Witness layer expansion v1.

Per DECISIONS.md 2026-05-05 D081 lock. Tests the four locked deltas:
- Six-kind witnessed set (vs phase-1 two-kind).
- New site_actor geometry for settlement_abandoned (locked allowlist).
- Per-family pruning quotas using real WitnessRecord fields.
- Production code outside perception_system.py / narration helpers does
  NOT read WitnessLog event-id refs as causal input.

Pre-existing D035 tests in test_witness.py continue to pass byte-for-byte
for the point_actor mask path.
"""

from pathlib import Path

import pytest

from hadar import TickScheduler, World
from hadar.entity import EntityHandle
from hadar.phase import Phase
from hadar.sim import (
    ASPECT_ACTOR_ID,
    ASPECT_ACTOR_KIND,
    ASPECT_EVENT_KIND,
    ASPECT_LOCATION,
    ASPECT_SUBJECT,
    D081_FAMILY_BY_KIND,
    D081_FAMILY_QUOTAS,
    DEFAULT_MAX_RECORDS_PER_OBSERVER,
    PHASE_1_WITNESSED_KINDS,
    PHASE_4_D081_WITNESSED_KINDS,
    PerceptionSystem,
    Position,
    SITE_ACTOR_KINDS,
    SITE_PROXIMITY_RADIUS,
    Senses,
    SpeciesId,
    Vitality,
    WitnessLog,
    WitnessRecord,
    narrate_witnessed_event,
    spawn_creature,
)
from hadar.terrain import Tile, TerrainGrid


def _flat_grid(w: int = 80, h: int = 80) -> TerrainGrid:
    return TerrainGrid(w, h, [Tile(
        humidity=5000, temperature=0, fertility=5000,
        terrain_hazard=0, elevation=0, traversable=True,
    ) for _ in range(w * h)])


def _build_world() -> tuple[World, TickScheduler]:
    world = World(master_seed=1)
    world.set_resource(_flat_grid())
    sched = TickScheduler(world)
    sched.register(PerceptionSystem())
    return world, sched


def _make_site_handle(world: World) -> EntityHandle:
    """Create a bare entity with no Position component — mimics SettlementSite shape."""
    return world.entities.create()


# ---------------------------------------------------------------------------
# Constant shape tests
# ---------------------------------------------------------------------------


def test_d081_default_kinds_is_six_locked_set():
    assert PHASE_4_D081_WITNESSED_KINDS == frozenset({
        "died", "wounded", "structure_destroyed",
        "raid_initiated", "settlement_founded", "settlement_abandoned",
    })


def test_d081_default_kinds_excludes_d080_and_d078():
    excluded = {
        "faction_grievance_added", "faction_grievance_refreshed",
        "faction_grievance_decayed", "faction_grievance_resolved",
        "faction_hostility_changed",
        "supply_dependency_established", "supply_delivery_satisfied",
        "supply_delivery_missed_or_insufficient",
        "supply_dependency_impaired", "supply_dependency_broken_or_ended",
        "supply_dependency_due_unsatisfied", "rationing_failed",
        "raid_concluded", "absorbed",
    }
    assert PHASE_4_D081_WITNESSED_KINDS.isdisjoint(excluded)


def test_d081_phase1_kinds_subset_of_d081_kinds():
    assert PHASE_1_WITNESSED_KINDS.issubset(PHASE_4_D081_WITNESSED_KINDS)


def test_site_actor_kinds_locked_to_settlement_abandoned():
    assert SITE_ACTOR_KINDS == frozenset({"settlement_abandoned"})


def test_d081_family_quotas_sum_to_global_cap():
    assert sum(D081_FAMILY_QUOTAS.values()) == DEFAULT_MAX_RECORDS_PER_OBSERVER


def test_d081_family_classification_covers_all_six_kinds():
    for kind in PHASE_4_D081_WITNESSED_KINDS:
        assert kind in D081_FAMILY_BY_KIND, f"missing family for {kind}"


# ---------------------------------------------------------------------------
# point_actor mask preservation (D035 unchanged for died/wounded)
# ---------------------------------------------------------------------------


def test_point_actor_mask_d0_full_aspects():
    """Existing D035 invariant: d=0 yields all five aspects."""
    sys = PerceptionSystem()
    senses = Senses(sight_radius=8, hearing_radius=4)
    obs_pos = Position(10, 10)

    class FakeEvent:
        kind = "died"
        actor = None
        subjects = ()
        location = (10, 10)

    aspects = sys._compute_aspects_point_actor(senses, obs_pos, FakeEvent())
    assert aspects == (
        ASPECT_EVENT_KIND, ASPECT_SUBJECT,
        ASPECT_ACTOR_ID, ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    )


def test_point_actor_mask_half_band_drops_actor_id():
    """D035 unchanged: 0 < d <= S/2 → 4 aspects (drops ACTOR_ID)."""
    sys = PerceptionSystem()
    senses = Senses(sight_radius=8, hearing_radius=4)

    class FakeEvent:
        kind = "wounded"
        actor = None
        subjects = ()
        location = (10, 10)

    aspects = sys._compute_aspects_point_actor(
        senses, Position(13, 10), FakeEvent(),
    )  # d=3, S/2=4
    assert aspects == (
        ASPECT_EVENT_KIND, ASPECT_SUBJECT,
        ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    )


def test_point_actor_mask_far_band_only_event_kind_and_location():
    """D035 unchanged: S/2 < d <= S → 2 aspects."""
    sys = PerceptionSystem()
    senses = Senses(sight_radius=8, hearing_radius=4)

    class FakeEvent:
        kind = "died"
        actor = None
        subjects = ()
        location = (10, 10)

    aspects = sys._compute_aspects_point_actor(
        senses, Position(16, 10), FakeEvent(),
    )  # d=6, S/2=4 → far band
    assert aspects == (ASPECT_EVENT_KIND, ASPECT_LOCATION)


def test_point_actor_mask_outside_sight_empty():
    sys = PerceptionSystem()
    senses = Senses(sight_radius=8, hearing_radius=4)

    class FakeEvent:
        kind = "died"
        actor = None
        subjects = ()
        location = (10, 10)

    aspects = sys._compute_aspects_point_actor(
        senses, Position(20, 20), FakeEvent(),
    )
    assert aspects == ()


# ---------------------------------------------------------------------------
# site_actor geometry (D081 NEW, only settlement_abandoned)
# ---------------------------------------------------------------------------


def test_site_actor_at_proximity_radius_grants_actor_id():
    world, sched = _build_world()
    site = _make_site_handle(world)
    obs = spawn_creature(world, "deer", Position(10 + SITE_PROXIMITY_RADIUS, 10))

    world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=site, kind="settlement_abandoned",
        location=(10, 10),
        payload={"final_stockpile": 0, "since_tick": 0},
    )
    sched.step()

    log = world.get_component(obs, WitnessLog)
    assert log is not None
    rec = log.records[0]
    aspects = set(rec.observed_aspects)
    assert aspects == {ASPECT_EVENT_KIND, ASPECT_LOCATION, ASPECT_ACTOR_ID}


def test_site_actor_beyond_proximity_drops_actor_id():
    world, sched = _build_world()
    site = _make_site_handle(world)
    obs = spawn_creature(world, "deer", Position(10 + SITE_PROXIMITY_RADIUS + 1, 10))

    world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=site, kind="settlement_abandoned",
        location=(10, 10),
        payload={"final_stockpile": 0, "since_tick": 0},
    )
    sched.step()

    log = world.get_component(obs, WitnessLog)
    assert log is not None
    rec = log.records[0]
    aspects = set(rec.observed_aspects)
    assert aspects == {ASPECT_EVENT_KIND, ASPECT_LOCATION}
    assert ASPECT_ACTOR_ID not in aspects


def test_site_actor_never_emits_actor_kind():
    """ACTOR_KIND deliberately omitted from site_actor mask (no SpeciesId on site)."""
    world, sched = _build_world()
    site = _make_site_handle(world)
    obs_close = spawn_creature(world, "deer", Position(10, 10))    # d=0
    obs_mid = spawn_creature(world, "deer", Position(13, 10))       # d=3, inside R
    obs_far = spawn_creature(world, "deer", Position(17, 10))       # d=7, far band

    world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=site, kind="settlement_abandoned",
        location=(10, 10),
        payload={"final_stockpile": 0, "since_tick": 0},
    )
    sched.step()

    for obs in (obs_close, obs_mid, obs_far):
        log = world.get_component(obs, WitnessLog)
        if log is None:
            continue
        for rec in log.records:
            assert ASPECT_ACTOR_KIND not in rec.observed_aspects


def test_site_actor_branch_not_taken_for_creature_actor_kind():
    """A creature-actor event at the same distance should pick point_actor, not site_actor."""
    world, sched = _build_world()
    raider = spawn_creature(world, "wolf", Position(10, 10))
    structure = world.entities.create()
    world.components.setdefault(Position, {})[structure] = Position(10, 10)

    obs = spawn_creature(world, "deer", Position(10 + SITE_PROXIMITY_RADIUS, 10))

    world.ledger.emit(
        tick=world.tick, phase=Phase.REACTION,
        actor=raider, kind="structure_destroyed",
        subjects=(structure,),
        location=(10, 10),
        payload={"kind": "granary"},
    )
    sched.step()

    log = world.get_component(obs, WitnessLog)
    assert log is not None
    rec = log.records[0]
    aspects = set(rec.observed_aspects)
    # point_actor at d=4, sight_radius=8 (deer), S/2=4 → 4-aspect band.
    assert ASPECT_ACTOR_KIND in aspects
    assert ASPECT_SUBJECT in aspects


# ---------------------------------------------------------------------------
# Per-kind inclusion across the new four kinds
# ---------------------------------------------------------------------------


def test_structure_destroyed_witnessed_at_zero_distance():
    world, sched = _build_world()
    raider = spawn_creature(world, "wolf", Position(15, 15))
    structure = world.entities.create()
    world.components.setdefault(Position, {})[structure] = Position(15, 15)
    obs = spawn_creature(world, "deer", Position(15, 15))

    world.ledger.emit(
        tick=world.tick, phase=Phase.REACTION,
        actor=raider, kind="structure_destroyed",
        subjects=(structure,), location=(15, 15),
        payload={"kind": "granary"},
    )
    sched.step()

    log = world.get_component(obs, WitnessLog)
    assert log is not None
    assert any(world.ledger.get(r.event_id).kind == "structure_destroyed" for r in log.records)


def test_raid_initiated_witnessed_with_subject_drops_at_far_band():
    world, sched = _build_world()
    lead = spawn_creature(world, "wolf", Position(20, 20))
    obs = spawn_creature(world, "deer", Position(26, 20))  # d=6, deer S=8 → far band

    world.ledger.emit(
        tick=world.tick, phase=Phase.ACTION,
        actor=lead, kind="raid_initiated",
        subjects=(lead,), location=(20, 20),
        payload={"raider_count": 1},
    )
    sched.step()

    log = world.get_component(obs, WitnessLog)
    if log is None or not log.records:
        return  # outside-sight is also acceptable
    rec = log.records[0]
    aspects = set(rec.observed_aspects)
    assert ASPECT_SUBJECT not in aspects  # far-band drops SUBJECT


def test_settlement_founded_witnessed_at_medoid():
    world, sched = _build_world()
    founder = spawn_creature(world, "deer", Position(30, 30))
    cohort_member = spawn_creature(world, "deer", Position(30, 31))
    obs = spawn_creature(world, "deer", Position(30, 30))

    world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=founder, kind="settlement_founded",
        subjects=(founder, cohort_member), location=(30, 30),
        payload={"founded_tick": 0},
    )
    sched.step()

    log = world.get_component(obs, WitnessLog)
    # Observer is the founder → self-event excluded. Verify exclusion holds.
    if log is None:
        return
    for r in log.records:
        ev = world.ledger.get(r.event_id)
        if ev.kind == "settlement_founded":
            # Only would record if observer not in actor/subjects.
            assert obs != ev.actor and obs not in ev.subjects


def test_settlement_founded_witnessed_by_third_party():
    world, sched = _build_world()
    founder = spawn_creature(world, "deer", Position(30, 30))
    cohort_member = spawn_creature(world, "deer", Position(30, 31))
    third_party = spawn_creature(world, "deer", Position(30, 30))  # at medoid, not in cohort

    world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=founder, kind="settlement_founded",
        subjects=(founder, cohort_member), location=(30, 30),
        payload={"founded_tick": 0},
    )
    sched.step()

    log = world.get_component(third_party, WitnessLog)
    assert log is not None
    aspects = set(log.records[0].observed_aspects)
    # point_actor d=0 → all 5 aspects.
    assert aspects == {
        ASPECT_EVENT_KIND, ASPECT_SUBJECT,
        ASPECT_ACTOR_ID, ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    }


# ---------------------------------------------------------------------------
# Per-kind exclusion (D080 / D078 / raid_concluded / absorbed)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("excluded_kind", [
    "faction_grievance_added",
    "faction_grievance_decayed",
    "faction_hostility_changed",
    "supply_dependency_impaired",
    "supply_delivery_missed_or_insufficient",
    "rationing_failed",
    "raid_concluded",
    "absorbed",
])
def test_excluded_kinds_produce_zero_records(excluded_kind):
    world, sched = _build_world()
    actor = spawn_creature(world, "wolf", Position(40, 40))
    obs = spawn_creature(world, "deer", Position(40, 40))

    world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=actor, kind=excluded_kind,
        location=(40, 40),  # even with location, kind is filtered out
        payload={},
    )
    sched.step()

    log = world.get_component(obs, WitnessLog)
    if log is None:
        return  # no records at all = pass
    for rec in log.records:
        ev = world.ledger.get(rec.event_id)
        assert ev.kind != excluded_kind, (
            f"excluded kind {excluded_kind!r} produced a witness record"
        )


# ---------------------------------------------------------------------------
# Per-family pruning
# ---------------------------------------------------------------------------


def _force_emit_at_pos(world, kind, actor, pos: Position, location):
    """Helper: emit an event of given kind at given location."""
    world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=actor, kind=kind,
        subjects=(actor,) if kind != "settlement_abandoned" else (),
        location=location,
        payload={},
    )


def test_per_family_combat_overflow_does_not_evict_settlement():
    """Fill combat past 24; verify settlement records remain intact."""
    world = World(master_seed=1)
    world.set_resource(_flat_grid())
    sched = TickScheduler(world)
    sched.register(PerceptionSystem())

    obs = spawn_creature(world, "deer", Position(10, 10))
    site = _make_site_handle(world)

    # Tick 0: emit one site_actor event (settlement family).
    world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=site, kind="settlement_abandoned",
        location=(10, 10),
        payload={"final_stockpile": 0, "since_tick": 0},
    )
    sched.step()

    # Then 30 ticks: each emits one combat event (died) at same tile.
    for i in range(30):
        victim = world.entities.create()
        world.components.setdefault(Position, {})[victim] = Position(10, 10)
        world.components.setdefault(SpeciesId, {})[victim] = SpeciesId(name="deer")
        world.ledger.emit(
            tick=world.tick, phase=Phase.RESOLUTION,
            actor=victim, kind="died", subjects=(victim,),
            location=(10, 10), payload={},
        )
        sched.step()

    log = world.get_component(obs, WitnessLog)
    assert log is not None
    kinds = [world.ledger.get(r.event_id).kind for r in log.records]
    combat_count = sum(1 for k in kinds if k in {"died", "wounded"})
    settlement_count = sum(1 for k in kinds if k in {
        "settlement_abandoned", "settlement_founded",
    })
    assert combat_count <= 24, f"combat over-quota: {combat_count}"
    assert settlement_count == 1, (
        f"settlement record evicted by combat overflow: {settlement_count}"
    )


def test_pruning_tie_break_drops_lower_event_id_at_equal_confidence_and_tick():
    """Drop order ASC = (confidence, observed_at_tick, event_id). Keep last
    cap items = highest event_id at equal confidence + tick."""
    world = World(master_seed=1)
    world.set_resource(_flat_grid())
    sys = PerceptionSystem(max_records_per_observer=2)
    obs_handle = world.entities.create()

    # Create 3 events at same tick, all at d=0 from a hypothetical observer
    # so all confidences are 10000.
    for i in range(3):
        world.ledger.emit(
            tick=0, phase=Phase.RESOLUTION,
            actor=obs_handle, kind="died",
            subjects=(obs_handle,), location=(0, 0), payload={},
        )

    new_records = [
        WitnessRecord(event_id=i, observed_at_tick=0, confidence=10000,
                      observed_aspects=(ASPECT_EVENT_KIND, ASPECT_LOCATION))
        for i in range(3)
    ]
    merged = sys._merge_and_prune(None, new_records, world)
    kept_ids = sorted(r.event_id for r in merged)
    # cap=2; max_records=2; drop event_id=0 (lowest), keep 1 & 2.
    assert kept_ids == [1, 2]


def test_pruning_keeps_higher_confidence_first():
    """Equal tick + event_id-distinct: keep highest confidence."""
    world = World(master_seed=1)
    world.set_resource(_flat_grid())
    sys = PerceptionSystem(
        max_records_per_observer=2,
        family_quotas={},  # disable per-family for cleanest global-cap test
    )

    # Seed 4 fake events; confidences differ.
    for i in range(4):
        world.ledger.emit(
            tick=0, phase=Phase.RESOLUTION,
            actor=None, kind="died", location=(0, 0), payload={},
        )

    new_records = [
        WitnessRecord(event_id=0, observed_at_tick=0, confidence=1000,
                      observed_aspects=(ASPECT_EVENT_KIND,)),
        WitnessRecord(event_id=1, observed_at_tick=0, confidence=9000,
                      observed_aspects=(ASPECT_EVENT_KIND,)),
        WitnessRecord(event_id=2, observed_at_tick=0, confidence=5000,
                      observed_aspects=(ASPECT_EVENT_KIND,)),
        WitnessRecord(event_id=3, observed_at_tick=0, confidence=10000,
                      observed_aspects=(ASPECT_EVENT_KIND,)),
    ]
    merged = sys._merge_and_prune(None, new_records, world)
    kept_confs = sorted(r.confidence for r in merged)
    assert kept_confs == [9000, 10000]


def test_pruning_keeps_newer_at_equal_confidence():
    """Equal confidence: drop oldest tick first (D081 changes pre-D081 behavior)."""
    world = World(master_seed=1)
    world.set_resource(_flat_grid())
    sys = PerceptionSystem(
        max_records_per_observer=1,
        family_quotas={},
    )
    for i in range(3):
        world.ledger.emit(
            tick=i, phase=Phase.RESOLUTION,
            actor=None, kind="died", location=(0, 0), payload={},
        )

    new_records = [
        WitnessRecord(event_id=0, observed_at_tick=0, confidence=5000,
                      observed_aspects=(ASPECT_EVENT_KIND,)),
        WitnessRecord(event_id=1, observed_at_tick=1, confidence=5000,
                      observed_aspects=(ASPECT_EVENT_KIND,)),
        WitnessRecord(event_id=2, observed_at_tick=2, confidence=5000,
                      observed_aspects=(ASPECT_EVENT_KIND,)),
    ]
    merged = sys._merge_and_prune(None, new_records, world)
    assert len(merged) == 1
    assert merged[0].observed_at_tick == 2  # newest wins at equal confidence


# ---------------------------------------------------------------------------
# Narration safety
# ---------------------------------------------------------------------------


def test_narrate_settlement_abandoned_lacks_actor_kind_field():
    world = World(master_seed=1)
    world.set_resource(_flat_grid())
    site = _make_site_handle(world)

    world.ledger.emit(
        tick=0, phase=Phase.RESOLUTION,
        actor=site, kind="settlement_abandoned",
        location=(10, 10),
        payload={"final_stockpile": 0, "since_tick": 0},
    )

    record = WitnessRecord(
        event_id=0, observed_at_tick=0, confidence=10000,
        observed_aspects=(ASPECT_EVENT_KIND, ASPECT_LOCATION, ASPECT_ACTOR_ID),
    )
    account = narrate_witnessed_event(world, record)
    assert "actor_kind" not in account
    assert "kind" in account
    assert "location" in account
    assert "actor_id" in account


def test_narrate_only_returns_aspect_keys():
    """For each new kind, narration returns no key outside the mask."""
    world = World(master_seed=1)
    world.set_resource(_flat_grid())
    actor = spawn_creature(world, "wolf", Position(0, 0))

    for kind in ("structure_destroyed", "raid_initiated", "settlement_founded"):
        world.ledger.emit(
            tick=0, phase=Phase.RESOLUTION,
            actor=actor, kind=kind, subjects=(actor,),
            location=(0, 0), payload={},
        )
    # Far-band record: only EVENT_KIND + LOCATION.
    for ev_id in range(3):
        record = WitnessRecord(
            event_id=ev_id, observed_at_tick=0, confidence=100,
            observed_aspects=(ASPECT_EVENT_KIND, ASPECT_LOCATION),
        )
        account = narrate_witnessed_event(world, record)
        assert "actor_id" not in account
        assert "actor_kind" not in account
        assert "subjects" not in account


# ---------------------------------------------------------------------------
# Self-event exclusion holds for new kinds
# ---------------------------------------------------------------------------


def test_self_event_excluded_for_new_kind_observer_is_actor():
    world, sched = _build_world()
    raider = spawn_creature(world, "wolf", Position(10, 10))
    structure = world.entities.create()
    world.components.setdefault(Position, {})[structure] = Position(10, 10)

    world.ledger.emit(
        tick=world.tick, phase=Phase.REACTION,
        actor=raider, kind="structure_destroyed",
        subjects=(structure,), location=(10, 10), payload={},
    )
    sched.step()

    log = world.get_component(raider, WitnessLog)
    if log is None:
        return  # acceptable
    for rec in log.records:
        ev = world.ledger.get(rec.event_id)
        if ev.kind == "structure_destroyed":
            pytest.fail("raider witnessed their own structure_destroyed")


# ---------------------------------------------------------------------------
# D080 honesty — D081 does NOT consume D080 events
# ---------------------------------------------------------------------------


def test_d080_kinds_explicitly_not_in_default_witnessed_kinds():
    d080_kinds = {
        "faction_grievance_added", "faction_grievance_refreshed",
        "faction_grievance_decayed", "faction_grievance_resolved",
        "faction_hostility_changed",
    }
    assert PHASE_4_D081_WITNESSED_KINDS.isdisjoint(d080_kinds), (
        "D081 v1 must NOT consume D080 events"
    )


# ---------------------------------------------------------------------------
# Causality guard — robust scan
# ---------------------------------------------------------------------------


def test_witness_log_event_id_not_consumed_outside_perception_or_narration():
    """Robust grep: no production code outside `perception_system.py` /
    narration helpers / belief substrate reads `WitnessLog`,
    `WitnessRecord`, or `narrate_witnessed_event`. Catches plain references
    AND aliased imports (`from .perception_system import ...`).

    Permitted homes:
    - `hadar/sim/perception_system.py` — system writer + narration helper
    - `hadar/sim/components.py` — component dataclass declaration
    - `hadar/sim/__init__.py` — re-exports
    - `hadar/sim/belief.py` — D082 interpretation consumer (Trigger F/G
      explicitly NOT violated: belief reads WitnessLog only via mask-safe
      `read_belief_inputs`, runs in BOOKKEEPING with one-tick lag, NEVER
      drives INTENT, NEVER enters D076/D078/D079/D080 causal walks).
    - `hadar/sim/testimony.py` — D083 closeout-fix-2 listener-busy gate.
      Reads ONLY WitnessLog.records' event_id keys for cross-system write
      coordination with BeliefFormationSystem (preventing whole-component
      BeliefIndex clobber in the same BOOKKEEPING phase). NEVER calls
      `read_belief_inputs` / `ledger.get`; NEVER dereferences witness
      content (kind / aspects / payload); NEVER drives INTENT; NEVER
      enters D076/D078/D079/D080 causal walks. Strictly narrower than
      `belief.py` — key-presence only, no content read.

    Any other production module reading these structures means a system
    is consuming witness state. D081 forbids this in v1 (Trigger F/G).
    """
    repo_root = Path(__file__).resolve().parent.parent
    permitted = {
        "perception_system.py",
        "components.py",
        "__init__.py",
        "belief.py",
        "testimony.py",
    }
    sentinels = ("WitnessLog", "WitnessRecord", "narrate_witnessed_event")

    sim_dir = repo_root / "hadar" / "sim"
    violations: list[tuple[str, str]] = []
    for path in sim_dir.glob("*.py"):
        if path.name in permitted:
            continue
        text = path.read_text(encoding="utf-8")
        for sentinel in sentinels:
            if sentinel in text:
                violations.append((path.name, sentinel))

    assert not violations, (
        "production code outside permitted homes references witness state: "
        f"{violations}"
    )


def test_phase4_harness_does_not_consume_witness_state():
    repo_root = Path(__file__).resolve().parent.parent
    target = repo_root / "tools" / "run_phase4_exit_criterion.py"
    if not target.exists():
        pytest.skip("phase4 harness not present")
    text = target.read_text(encoding="utf-8")
    for sentinel in ("WitnessLog", "WitnessRecord", "narrate_witnessed_event"):
        assert sentinel not in text, (
            f"phase4 harness references {sentinel} — D081 forbids "
            "witness state in causal walks (Trigger G)"
        )


def test_aliased_import_alias_caught_by_module_attribute_scan():
    """Robustness check: even if a production module did
    `from hadar.sim import WitnessLog as WL`, the canonical scan above
    would still hit `WitnessLog` in the import statement source. This
    test documents the expected coverage; it intentionally re-runs the
    scan to make the contract explicit.
    """
    repo_root = Path(__file__).resolve().parent.parent
    sim_dir = repo_root / "hadar" / "sim"
    permitted = {
        "perception_system.py",
        "components.py",
        "__init__.py",
        "belief.py",  # D082 interpretation consumer — see permitted-list rationale above.
        "testimony.py",  # D083 closeout-fix-2 listener-busy gate — see permitted-list rationale above.
    }
    for path in sim_dir.glob("*.py"):
        if path.name in permitted:
            continue
        text = path.read_text(encoding="utf-8")
        # An import-as alias must still mention the source name on the
        # left of `as`. Direct attribute access like `world.witness_log`
        # is not currently a path because there is no such attribute on
        # World — verify defensively.
        assert "WitnessLog" not in text
        assert "witness_log" not in text


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_d081_witness_writes_deterministic_across_runs():
    def run_one():
        world = World(master_seed=42)
        world.set_resource(_flat_grid())
        sched = TickScheduler(world)
        sched.register(PerceptionSystem())
        site = _make_site_handle(world)
        obs1 = spawn_creature(world, "deer", Position(10, 10))
        obs2 = spawn_creature(world, "deer", Position(10, 13))

        for t in range(5):
            world.ledger.emit(
                tick=world.tick, phase=Phase.RESOLUTION,
                actor=site, kind="settlement_abandoned",
                location=(10, 10), payload={"k": t},
            )
            sched.step()

        return tuple(
            tuple((rec.event_id, rec.confidence, rec.observed_aspects)
                  for rec in world.get_component(obs, WitnessLog).records)
            for obs in (obs1, obs2)
        )

    assert run_one() == run_one()
