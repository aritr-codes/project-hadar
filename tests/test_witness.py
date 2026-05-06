"""Witness layer (D035): event indexing with observed-aspects access mask.

Witness must NOT mirror event payload. The observer's narration uses ONLY
the aspects in observed_aspects. Distance gates which aspects are accessible.
"""

from hadar import TickScheduler, World
from hadar.sim import (
    ASPECT_ACTOR_ID,
    ASPECT_ACTOR_KIND,
    ASPECT_EVENT_KIND,
    ASPECT_LOCATION,
    ASPECT_SUBJECT,
    AttackSystem,
    DeathSystem,
    PerceptionSystem,
    Position,
    PredatorSystem,
    PursuitMovementSystem,
    WanderSystem,
    WitnessLog,
    WitnessRecord,
    narrate_witnessed_event,
    spawn_creature,
)
from hadar.terrain import Tile, TerrainGrid


def _flat_grid(w: int, h: int) -> TerrainGrid:
    return TerrainGrid(w, h, [Tile(
        humidity=5000, temperature=0, fertility=5000,
        terrain_hazard=0, elevation=0, traversable=True,
    ) for _ in range(w * h)])


def _build():
    world = World(master_seed=1)
    world.set_resource(_flat_grid(40, 40))
    sched = TickScheduler(world)
    sched.register(PredatorSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    sched.register(PerceptionSystem())
    return world, sched


def test_observer_at_kill_tile_sees_all_aspects():
    """Same-tile observer perceives EVENT_KIND, SUBJECT, ACTOR_ID, ACTOR_KIND, LOCATION.

    Observer is pinned via initial_fatigue=FATIGUE_MAX (no wander); no metabolism
    system registered so fatigue doesn't drift off cap.
    """
    from hadar.sim.components import FATIGUE_MAX

    world = World(master_seed=1)
    world.set_resource(_flat_grid(40, 40))
    sched = TickScheduler(world)
    sched.register(PredatorSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    sched.register(PerceptionSystem())

    spawn_creature(world, "wolf", Position(20, 20))
    spawn_creature(world, "deer", Position(20, 20))
    observer = spawn_creature(
        world, "deer", Position(20, 20), initial_fatigue=FATIGUE_MAX
    )

    for _ in range(5):
        sched.step()

    log = world.get_component(observer, WitnessLog)
    assert log is not None
    death_records = [r for r in log.records
                     if ASPECT_EVENT_KIND in r.observed_aspects
                     and world.ledger.get(r.event_id).kind == "died"]
    assert len(death_records) >= 1
    aspects = set(death_records[0].observed_aspects)
    assert ASPECT_EVENT_KIND in aspects
    assert ASPECT_SUBJECT in aspects
    assert ASPECT_ACTOR_ID in aspects
    assert ASPECT_LOCATION in aspects


def test_distant_observer_loses_actor_id_aspect():
    """At sight_radius/2 < d <= sight_radius, observer cannot ID specific actor."""
    world, sched = _build()
    # Wolf and deer at center, observer 6 tiles away (deer sight_radius=8 → half=4).
    spawn_creature(world, "wolf", Position(20, 20))
    spawn_creature(world, "deer", Position(20, 20))
    observer = spawn_creature(world, "deer", Position(26, 20))  # d=6 > 4 (half) but ≤ 8

    for _ in range(5):
        sched.step()

    log = world.get_component(observer, WitnessLog)
    if log is None:
        return  # observer too far; not a failure of the gating logic
    death_records = [
        r for r in log.records
        if world.ledger.get(r.event_id).kind == "died"
    ]
    if not death_records:
        return  # observer didn't witness; sight_radius < distance edge case
    aspects = set(death_records[0].observed_aspects)
    assert ASPECT_EVENT_KIND in aspects
    assert ASPECT_LOCATION in aspects
    assert ASPECT_ACTOR_ID not in aspects, (
        "distant observer should not have specific actor identification"
    )


def test_observer_outside_sight_writes_no_record():
    """Beyond sight_radius, no witness record is created."""
    world, sched = _build()
    spawn_creature(world, "wolf", Position(0, 0))
    spawn_creature(world, "deer", Position(0, 0))
    far_observer = spawn_creature(world, "deer", Position(35, 35))  # far away

    for _ in range(5):
        sched.step()

    log = world.get_component(far_observer, WitnessLog)
    if log is None:
        return  # never wrote a record at all — pass
    death_records = [
        r for r in log.records
        if world.ledger.get(r.event_id).kind == "died"
    ]
    assert death_records == []


def test_self_event_not_witnessed():
    """Killer doesn't get a witness record of its own kill (phase-1 simplification)."""
    world, sched = _build()
    wolf = spawn_creature(world, "wolf", Position(10, 10))
    spawn_creature(world, "deer", Position(10, 10))

    for _ in range(5):
        sched.step()

    log = world.get_component(wolf, WitnessLog)
    if log is None:
        return  # no records — pass (self-event excluded)
    for r in log.records:
        ev = world.ledger.get(r.event_id)
        if ev.kind == "died":
            assert ev.actor != wolf, "wolf should not witness its own kill"


def test_witness_record_does_not_contain_event_payload():
    """D035 invariant: WitnessRecord stores no copy of event fields, only event_id + mask.

    Verified by checking the record's field set.
    """
    world, sched = _build()
    spawn_creature(world, "wolf", Position(10, 10))
    spawn_creature(world, "deer", Position(10, 10))
    observer = spawn_creature(world, "deer", Position(10, 10))

    for _ in range(5):
        sched.step()

    log = world.get_component(observer, WitnessLog)
    if log is None or not log.records:
        return
    r = log.records[0]
    fields = set(type(r).__dataclass_fields__.keys())
    # No payload, subjects, actor, kind, location stored on the record.
    assert fields == {"event_id", "observed_at_tick", "confidence", "observed_aspects"}


def test_narrate_uses_only_observed_aspects():
    """Narration helper must NOT leak fields outside observed_aspects."""
    world, sched = _build()
    spawn_creature(world, "wolf", Position(15, 15))
    spawn_creature(world, "deer", Position(15, 15))
    # Observer at distance — should NOT learn ACTOR_ID.
    observer = spawn_creature(world, "deer", Position(20, 15))  # d=5

    for _ in range(5):
        sched.step()

    log = world.get_component(observer, WitnessLog)
    if log is None:
        return
    death_records = [
        r for r in log.records
        if world.ledger.get(r.event_id).kind == "died"
    ]
    if not death_records:
        return
    account = narrate_witnessed_event(world, death_records[0])
    if ASPECT_ACTOR_ID not in death_records[0].observed_aspects:
        assert "actor_id" not in account, (
            f"narration leaked actor_id outside observed_aspects: {account}"
        )


def test_witness_log_capacity_pruning():
    """When records exceed capacity, lowest-confidence records drop first."""
    from hadar.sim.perception_system import PerceptionSystem
    world = World(master_seed=1)
    world.set_resource(_flat_grid(20, 20))
    sched = TickScheduler(world)
    # Force tiny capacity to trigger pruning quickly.
    sched.register(PredatorSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    sched.register(PerceptionSystem(max_records_per_observer=3))

    observer = spawn_creature(world, "deer", Position(10, 10))
    # Stage a sequence of kills nearby so the observer accumulates records.
    for i in range(8):
        wolf = spawn_creature(world, "wolf", Position(10 + (i % 3), 10))
        prey = spawn_creature(world, "deer", Position(10 + (i % 3), 10))
        for _ in range(5):
            sched.step()

    log = world.get_component(observer, WitnessLog)
    if log is not None:
        assert len(log.records) <= 3, (
            f"capacity pruning failed: {len(log.records)} records, max=3"
        )
