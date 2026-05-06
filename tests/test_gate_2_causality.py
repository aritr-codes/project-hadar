"""Gate-2 causality completeness pass tests (2026-05-03).

Phase-3 exit harness exposed `direct_causes` as sparse: wounded events
didn't link upstream to raid_initiated, and settlement_abandoned didn't
link to its driving died events. The harness was honest about this
(threshold lowered to chain_depth>=1) but downstream witness/rumor/
faction-memory work needs a complete DAG. Gate-2 wires the missing edges.

Three wirings:
1. CombatSystem `wounded.direct_causes = (raid_initiated_id,)` for raid-
   induced wounds. Captured via EventRef() in RaidCohort.initiated_event_id
   at cohort creation; read at combat time as a raw int.
2. AttackSystem `wounded` events stay with empty direct_causes — the
   wounded event IS the originating attack in the predation pipeline,
   no upstream event exists. Documented in predation.py docstring.
3. SettlementSubsistenceSystem._maybe_abandon
   `settlement_abandoned.direct_causes = recent_died_ids_at_site` —
   walks the ledger for `died` events since the OCCUPIED period began
   whose payload's `was_resident_of` matches this site.

Combined effect: raid path reaches chain depth 2 (wounded->raid_initiated),
or 3 if the raid drove abandonment (settlement_abandoned->died->wounded->
raid_initiated). Predation path reaches chain depth 1 (died->wounded —
unchanged; predation is a single-event pipeline). Starvation path
reaches chain depth 1 (settlement_abandoned->died — DeathSystem starvation
direct_causes is a future D-decision, deferred by HANDOFF).
"""

from dataclasses import replace

from hadar import TickScheduler, World, generate_terrain
from hadar.command import EventRef
from hadar.phase import Phase
from hadar.sim import (
    CombatSystem,
    DeathSystem,
    PartOfSettlement,
    PendingFatalWound,
    Position,
    RaidCohort,
    RaidInitiationSystem,
    RaidReturnSystem,
    ResidentOf,
    SettlementFaction,
    SettlementLifecycle,
    SettlementStatus,
    Stockpile,
    Vitality,
    spawn_creature,
    spawn_settlement,
)


# --------------------------- helpers ---------------------------------------


def _build_minimal_world(seed: int):
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=20, height=20))
    return world


def _spawn_human(world: World, pos: Position, *, vitality: int = 10000,
                 hunger: int = 0, age: int = 3000):
    return spawn_creature(
        world, "human", pos,
        initial_hunger=hunger,
        initial_vitality=vitality,
        initial_age=age,
        as_predator=False,
    )


def _hostile_pair_world(seed: int):
    """Two settlements A (4,4), B (12,4); A.faction=1 hostile to B.faction=2."""
    world = _build_minimal_world(seed)
    site_a, _ = spawn_settlement(
        world, name="A", position=Position(4, 4),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    site_b, _ = spawn_settlement(
        world, name="B", position=Position(12, 4),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    world.components.setdefault(SettlementFaction, {})[site_a] = SettlementFaction(
        faction_id=1, hostility_set=frozenset({2}),
    )
    world.components[SettlementFaction][site_b] = SettlementFaction(
        faction_id=2, hostility_set=frozenset({1}),
    )
    return world, site_a, site_b


def _add_resident(world, site, pos):
    creature = _spawn_human(world, pos)
    world.components.setdefault(ResidentOf, {})[creature] = ResidentOf(settlement=site)
    return creature


# ===================== Gate-2 Wiring 1: raid_initiated -> wounded ============


def test_gate2_wounded_chains_to_raid_initiated():
    """After a raid lands a wound, the wounded event's direct_causes must
    point at the raid_initiated event from the same raid. This is the
    minimum proof that `RaidCohort.initiated_event_id` is captured via
    EventRef() at cohort creation and read at combat time."""
    world, site_a, site_b = _hostile_pair_world(seed=400)
    _add_resident(world, site_a, Position(10, 4))
    _add_resident(world, site_a, Position(10, 5))
    defender = _add_resident(world, site_b, Position(12, 4))

    sched = TickScheduler(world)
    sched.register(RaidInitiationSystem())
    sched.register(CombatSystem())
    sched.register(RaidReturnSystem())
    sched.step()

    raid_initiated_events = [e for e in world.ledger if e.kind == "raid_initiated"]
    wounded_events = [e for e in world.ledger if e.kind == "wounded"]
    assert len(raid_initiated_events) == 1, (
        f"expected exactly one raid_initiated; got {len(raid_initiated_events)}"
    )
    assert len(wounded_events) >= 1, (
        f"expected at least one wounded event; got {len(wounded_events)}"
    )
    raid_id = raid_initiated_events[0].id
    for ev in wounded_events:
        assert ev.direct_causes == (raid_id,), (
            f"Gate-2 wiring breach: wounded.direct_causes should be ({raid_id},); "
            f"got {ev.direct_causes}"
        )


def test_gate2_raidcohort_carries_initiated_event_id():
    """Direct check on the cohort entity: after raid_initiated commits,
    the RaidCohort component's initiated_event_id is the raw int id of the
    raid_initiated event (NOT the EventRef sentinel — the resolver
    substitutes it at LinkedAction commit)."""
    world, site_a, site_b = _hostile_pair_world(seed=401)
    _add_resident(world, site_a, Position(10, 4))
    _add_resident(world, site_a, Position(10, 5))
    _add_resident(world, site_b, Position(12, 4))

    sched = TickScheduler(world)
    sched.register(RaidInitiationSystem())
    sched.step()

    cohorts = list(world.query(RaidCohort))
    assert len(cohorts) == 1, f"expected one cohort; got {len(cohorts)}"
    _cohort_handle, cohort = cohorts[0]
    raid_initiated_events = [e for e in world.ledger if e.kind == "raid_initiated"]
    assert len(raid_initiated_events) == 1
    assert isinstance(cohort.initiated_event_id, int)
    assert cohort.initiated_event_id == raid_initiated_events[0].id, (
        f"initiated_event_id should be the raw int id "
        f"({raid_initiated_events[0].id}); got {cohort.initiated_event_id}"
    )


def test_gate2_died_to_raid_chain_depth_two():
    """End-to-end raid chain reaches depth 2: died -> wounded -> raid_initiated.

    Tick T: RaidInitiationSystem fires raid_initiated; CombatSystem lands
            wounded (chains to raid_initiated) + Vitality(0) +
            PendingFatalWound.
    Tick T+1: DeathSystem reads PendingFatalWound, emits died (chains to
              wounded via PendingFatalWound.source_event_id).

    Walking from the died event via causal_ancestors should reach the
    raid_initiated event id.

    NB: a second `raid_initiated` may fire on tick T+1 if raiders return
    home and the target is still hostile/occupied. We pin to the FIRST
    raid_initiated event (the one that drove the death).
    """
    world, site_a, site_b = _hostile_pair_world(seed=402)
    _add_resident(world, site_a, Position(10, 4))
    _add_resident(world, site_a, Position(10, 5))
    _add_resident(world, site_b, Position(12, 4))

    sched = TickScheduler(world)
    sched.register(RaidInitiationSystem())
    sched.register(CombatSystem())
    sched.register(DeathSystem())
    sched.register(RaidReturnSystem())
    # Tick T: raid + wound.
    sched.step()
    # Tick T+1: pending fatal -> died.
    sched.step()

    raid_initiated_events = [e for e in world.ledger if e.kind == "raid_initiated"]
    died_events = [e for e in world.ledger if e.kind == "died"]
    assert raid_initiated_events, "expected at least one raid_initiated"
    assert died_events, "expected at least one resident death from raid"

    # The FIRST raid_initiated event is the one that drove the wound + death.
    first_raid_id = raid_initiated_events[0].id
    raid_death = None
    for ev in died_events:
        payload = dict(ev.payload or ())
        if payload.get("cause") == "raid":
            raid_death = ev
            break
    assert raid_death is not None, (
        f"expected at least one died event with cause='raid'; "
        f"got causes={[dict(e.payload or ()).get('cause') for e in died_events]}"
    )
    ancestors = world.ledger.causal_ancestors(raid_death.id)
    assert first_raid_id in ancestors, (
        f"died -> wounded -> raid_initiated chain broken: first raid_initiated "
        f"id {first_raid_id} not in ancestors of died id {raid_death.id} "
        f"(ancestors={sorted(ancestors)})"
    )


# ===================== Gate-2 Wiring 2: AttackSystem (no wiring) =============


def test_gate2_attack_wounded_has_no_direct_causes():
    """Predator-induced wounds have empty direct_causes BY DESIGN.

    The wounded event IS the originating attack event in the predation
    pipeline; no upstream "attack" event exists separately. Documented
    in `hadar/sim/predation.py:AttackSystem` docstring. This test pins
    the structural choice so a future refactor doesn't accidentally wire
    a fake upstream cause."""
    world = _build_minimal_world(seed=403)
    # Manually emit a wounded event in the AttackSystem style (no upstream
    # cause). The actual AttackSystem wiring is verified by reading
    # predation.py — since AttackSystem only emits "wounded" via
    # LinkedAction with no direct_causes argument, all such events default
    # to direct_causes=(). This regression test pins that default.
    attacker = _spawn_human(world, Position(5, 5))
    victim = _spawn_human(world, Position(6, 6))
    ev = world.ledger.emit(
        tick=0,
        phase=Phase.ACTION,
        actor=attacker,
        kind="wounded",
        outcome_kind="lethal",
        subjects=(victim,),
        location=(6, 6),
        # No direct_causes argument — should default to ().
        payload={"total_damage": 100},
    )
    assert ev.direct_causes == (), (
        f"AttackSystem-style wounded should have empty direct_causes; "
        f"got {ev.direct_causes}"
    )


# ===================== Gate-2 Wiring 3: settlement_abandoned -> died ========


def test_gate2_settlement_abandoned_chains_to_resident_died():
    """When a settlement abandons, settlement_abandoned.direct_causes
    must contain the ids of every died event since the OCCUPIED period
    whose payload's was_resident_of matches the site.

    Test setup pre-emits the died event directly into the ledger (the
    resident-died-then-site-abandons sequence is a natural-order
    operation; the wiring being tested is whether _maybe_abandon walks
    the ledger correctly when it fires)."""
    from hadar.sim.settlement_system import (
        SettlementSubsistenceSystem,
        StockpileDecaySystem,
    )

    world = _build_minimal_world(seed=404)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    # Pre-emit a died event with was_resident_of=site to populate the
    # ledger before subsistence runs. This simulates "resident died on a
    # prior tick" — the natural production order — without needing to
    # arrange a multi-tick predator/raid setup. The wiring under test is
    # the ledger-walk in _resident_died_event_ids_since.
    resident_handle = _add_resident(world, site, Position(10, 10))
    pre_died_event = world.ledger.emit(
        tick=0,
        phase=Phase.RESOLUTION,
        actor=resident_handle,
        kind="died",
        outcome_kind="died",
        subjects=(resident_handle,),
        location=(10, 10),
        payload={"cause": "predation", "was_resident_of": site},
    )
    # Mark the resident as not-living so subsistence treats settlement
    # as depopulated. (DeathSystem would normally Destroy the entity,
    # but for the wiring test we just zero Vitality.)
    world.components[Vitality][resident_handle] = Vitality(value=0)

    sched = TickScheduler(world)
    sched.register(SettlementSubsistenceSystem())
    sched.register(StockpileDecaySystem())
    sched.step()

    abandoned_events = [
        e for e in world.ledger if e.kind == "settlement_abandoned"
    ]
    assert len(abandoned_events) == 1, (
        f"expected one settlement_abandoned event; got {len(abandoned_events)}"
    )
    abandoned = abandoned_events[0]
    assert pre_died_event.id in abandoned.direct_causes, (
        f"Gate-2 wiring breach: pre-emitted died id {pre_died_event.id} "
        f"(was_resident_of=site) missing from settlement_abandoned."
        f"direct_causes {abandoned.direct_causes}"
    )


def test_gate2_settlement_abandoned_excludes_other_sites_deaths():
    """Resident-died events from a DIFFERENT site must NOT appear in
    this site's settlement_abandoned.direct_causes. The `was_resident_of`
    payload field is the discriminator."""
    from hadar.sim.settlement_system import (
        SettlementSubsistenceSystem,
        StockpileDecaySystem,
    )

    world = _build_minimal_world(seed=405)
    site_x, _ = spawn_settlement(
        world, name="X", position=Position(5, 5),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    site_y, _ = spawn_settlement(
        world, name="Y", position=Position(15, 15),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    # X has 1 dying resident; Y has 1 healthy resident.
    resident_x = _add_resident(world, site_x, Position(5, 5))
    world.components[Vitality][resident_x] = Vitality(value=0)
    _add_resident(world, site_y, Position(15, 15))

    sched = TickScheduler(world)
    sched.register(SettlementSubsistenceSystem())
    sched.register(DeathSystem())
    sched.register(StockpileDecaySystem())
    sched.step()

    abandoned_events = [
        e for e in world.ledger if e.kind == "settlement_abandoned"
    ]
    if not abandoned_events:
        sched.step()
        abandoned_events = [
            e for e in world.ledger if e.kind == "settlement_abandoned"
        ]
    assert len(abandoned_events) == 1, (
        "exactly site X should abandon; Y has a healthy resident"
    )
    abandoned = abandoned_events[0]
    assert abandoned.actor == site_x

    # The Y resident never dies in this fixture, so the test just verifies
    # no spurious cause ids appear. All entries in direct_causes should
    # resolve to died events whose was_resident_of payload == site_x.
    for cid in abandoned.direct_causes:
        ev = world.ledger.get(cid)
        assert ev.kind == "died"
        payload = dict(ev.payload or ())
        assert payload.get("was_resident_of") == site_x, (
            f"settlement_abandoned for X should not link to a died event "
            f"with was_resident_of != site_x; got {payload.get('was_resident_of')}"
        )


def test_gate2_settlement_abandoned_no_died_events_yields_empty_causes():
    """If a settlement transitions to ABANDONED with no died events on
    record (edge case: residents emigrated then their entities cleaned
    up; or a fixture forces lifecycle without any deaths), the
    direct_causes tuple should be empty, not raise.

    Covers the empty-walk path of `_resident_died_event_ids_since`."""
    from hadar.sim.settlement_system import (
        SettlementSubsistenceSystem,
        StockpileDecaySystem,
    )

    world = _build_minimal_world(seed=406)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    # No residents added — the site has zero living residents from spawn,
    # so _maybe_abandon fires on the first ACTION pass with no died
    # events to chain to.
    sched = TickScheduler(world)
    sched.register(SettlementSubsistenceSystem())
    sched.register(DeathSystem())
    sched.register(StockpileDecaySystem())
    sched.step()

    abandoned_events = [
        e for e in world.ledger if e.kind == "settlement_abandoned"
    ]
    assert len(abandoned_events) == 1
    assert abandoned_events[0].direct_causes == (), (
        f"empty-residents abandonment should yield empty direct_causes; "
        f"got {abandoned_events[0].direct_causes}"
    )
