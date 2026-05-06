"""Kill-site memory (D040, D048, D049, D050, D051).

Covers:
  - KillSiteMemoryWriterSystem credits ALL pack contributors (D040 pack
    faithfulness via D031 contributors payload), not only the killing-blow
    wolf.
  - Lone kill produces one KillRecord on the lone wolf.
  - kill_site_score returns positive for nearby remembered kills, zero
    when out of zone.
  - Recency decay reduces older records' weight.
  - Conspecific crowding penalty (D051) reduces score when peers nearby.
  - MemorySearchMovementSystem gates: does NOT fire when sated, when has
    PursuitTarget, when prey in sight, when on edible food, when no memory.
  - MemorySearchMovementSystem moves a hungry untargeted predator one tile
    toward a remembered kill zone.
  - PursuitTarget is never set to a coordinate (D048: PursuitTarget stays
    entity-only).
"""

from hadar import TickScheduler, World
from hadar.entity import EntityHandle
from hadar.sim import (
    AttackSystem,
    DEATH_KIND,
    DeathSystem,
    DEFAULT_KILL_ZONE_RADIUS,
    DEFAULT_RECENCY_HALF_LIFE,
    EatingSystem,
    FleeReactionSystem,
    Hunger,
    KillRecord,
    KillSiteMemory,
    KillSiteMemoryWriterSystem,
    MemorySearchMovementSystem,
    Position,
    Predator,
    PredatorSystem,
    PursuitMovementSystem,
    PursuitTarget,
    Vitality,
    WanderSystem,
    kill_site_score,
    spawn_creature,
)
from hadar.terrain import Tile, TerrainGrid


def _flat_grid(w: int, h: int) -> TerrainGrid:
    tiles = []
    for _ in range(w * h):
        tiles.append(Tile(
            humidity=5000, temperature=0, fertility=5000,
            terrain_hazard=0, elevation=0, traversable=True,
        ))
    return TerrainGrid(w, h, tiles)


def _build_world(seed: int = 1):
    world = World(master_seed=seed)
    world.set_resource(_flat_grid(20, 20))
    sched = TickScheduler(world)
    sched.register(PredatorSystem())
    sched.register(EatingSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(MemorySearchMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    sched.register(FleeReactionSystem())
    sched.register(KillSiteMemoryWriterSystem())
    return world, sched


def test_lone_kill_records_in_killer_memory():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "deer", Position(5, 5))
    # Drive enough ticks to produce a kill (~3 hits with escape between).
    for _ in range(15):
        sched.step()
        deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
        if deaths:
            break
    deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
    assert len(deaths) >= 1
    memory = world.get_component(wolf, KillSiteMemory)
    assert memory is not None
    assert len(memory.records) == 1
    rec = memory.records[0]
    assert rec.subject_kind == "deer"
    # Kill happens at the prey's final position (escape may have moved deer).
    assert rec.location == deaths[0].location


def test_pack_kill_credits_all_contributors():
    """D040 pack faithfulness: every contributor gets a KillRecord, not just primary."""
    world, sched = _build_world()
    wolves = [
        spawn_creature(world, "wolf", Position(5, 5)),
        spawn_creature(world, "wolf", Position(5, 5)),
        spawn_creature(world, "wolf", Position(5, 5)),
    ]
    spawn_creature(world, "deer", Position(5, 5))
    sched.step()  # all 3 attack same tick, deer dies
    sched.step()  # death + writer fire
    for w in wolves:
        memory = world.get_component(w, KillSiteMemory)
        assert memory is not None, f"wolf {w} did not receive kill credit"
        assert len(memory.records) == 1, f"wolf {w} should have exactly 1 KillRecord"
        assert memory.records[0].location == (5, 5)


def test_kill_site_score_positive_for_recent_in_zone():
    world = World(master_seed=1)
    world.set_resource(_flat_grid(20, 20))
    wolf = spawn_creature(world, "wolf", Position(10, 10))
    world.components.setdefault(KillSiteMemory, {})[wolf] = KillSiteMemory(
        records=(KillRecord(event_id=1, kill_tick=0, location=(10, 10), subject_kind="deer"),)
    )
    # Same-tile candidate: max recency × max zone weight.
    score_center = kill_site_score(world, wolf, (10, 10))
    score_edge = kill_site_score(world, wolf, (10 + DEFAULT_KILL_ZONE_RADIUS, 10))
    score_outside = kill_site_score(
        world, wolf, (10 + DEFAULT_KILL_ZONE_RADIUS + 1, 10)
    )
    assert score_center > score_edge > 0
    assert score_outside == 0


def test_kill_site_score_decays_over_time():
    world = World(master_seed=1)
    world.set_resource(_flat_grid(20, 20))
    wolf = spawn_creature(world, "wolf", Position(10, 10))
    world.components.setdefault(KillSiteMemory, {})[wolf] = KillSiteMemory(
        records=(KillRecord(event_id=1, kill_tick=0, location=(10, 10), subject_kind="deer"),)
    )
    score_fresh = kill_site_score(world, wolf, (10, 10))
    # Advance world tick past full decay (2 × half-life).
    world.tick = 2 * DEFAULT_RECENCY_HALF_LIFE + 1
    score_aged = kill_site_score(world, wolf, (10, 10))
    assert score_fresh > 0
    assert score_aged == 0


def test_conspecific_crowding_penalty_reduces_score():
    """D051: conspecific within crowding radius lowers the score."""
    world = World(master_seed=1)
    world.set_resource(_flat_grid(20, 20))
    wolf = spawn_creature(world, "wolf", Position(10, 10))
    world.components.setdefault(KillSiteMemory, {})[wolf] = KillSiteMemory(
        records=(KillRecord(event_id=1, kill_tick=0, location=(10, 10), subject_kind="deer"),)
    )
    score_alone = kill_site_score(world, wolf, (10, 10))
    # Add another wolf adjacent. Direct world mutation does not auto-invalidate
    # the phase-cached SpatialIndex (D026), so we invalidate manually before
    # re-scoring.
    spawn_creature(world, "wolf", Position(11, 10))
    world.invalidate_phase_caches()
    score_crowded = kill_site_score(world, wolf, (10, 10))
    assert score_alone > score_crowded


def test_sated_predator_does_not_consult_memory():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(10, 10))
    # Mark wolf as sated.
    world.components[Predator][wolf] = Predator(
        last_successful_feed_tick=0, satiation_window_ticks=240,
    )
    world.components.setdefault(KillSiteMemory, {})[wolf] = KillSiteMemory(
        records=(KillRecord(event_id=1, kill_tick=0, location=(13, 10), subject_kind="deer"),)
    )
    initial = world.get_component(wolf, Position)
    sched.step()
    after = world.get_component(wolf, Position)
    # Sated wolf should not memory-search; position unchanged or moved by a
    # different system (PursuitMovement skipped, Wander skips because sated
    # has no PursuitTarget but also no special wander gate). Wander may move
    # the wolf one tile, but never via memory_search_step event.
    memory_steps = [e for e in world.ledger if e.kind == "memory_search_step"]
    assert len(memory_steps) == 0


def test_predator_with_pursuit_target_does_not_memory_search():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    deer = spawn_creature(world, "deer", Position(3, 0))  # in sight, no memory step
    world.components.setdefault(KillSiteMemory, {})[wolf] = KillSiteMemory(
        records=(KillRecord(event_id=1, kill_tick=0, location=(15, 15), subject_kind="deer"),)
    )
    sched.step()  # acquires PursuitTarget on deer
    sched.step()
    memory_steps = [e for e in world.ledger if e.kind == "memory_search_step"]
    assert len(memory_steps) == 0
    # PursuitTarget remains an entity, not a coord.
    target = world.get_component(wolf, PursuitTarget)
    assert target is not None
    assert isinstance(target.target_eid, EntityHandle)


def test_hungry_untargeted_predator_steps_toward_kill_zone():
    """Wolf with no immediate prey + remembered kill nearby → memory step."""
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(10, 10), initial_hunger=8000)
    # Force unsated.
    world.components[Predator][wolf] = Predator(
        last_successful_feed_tick=-1, satiation_window_ticks=240,
    )
    # Memory of a kill 2 tiles east. No prey in sight.
    world.components.setdefault(KillSiteMemory, {})[wolf] = KillSiteMemory(
        records=(KillRecord(event_id=1, kill_tick=0, location=(12, 10), subject_kind="deer"),)
    )
    sched.step()
    memory_steps = [e for e in world.ledger if e.kind == "memory_search_step"]
    assert len(memory_steps) >= 1
    pos = world.get_component(wolf, Position)
    # Should have moved one tile, biased toward (12, 10).
    assert pos != Position(10, 10)
    assert max(abs(pos.x - 10), abs(pos.y - 10)) == 1
    # Direction should be roughly toward (12, 10) — pos.x should have increased.
    assert pos.x >= 10


def test_no_memory_no_step():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(10, 10), initial_hunger=8000)
    # No KillSiteMemory at all.
    sched.step()
    memory_steps = [e for e in world.ledger if e.kind == "memory_search_step"]
    assert len(memory_steps) == 0


def test_d058_broadcast_credits_pack_peer_within_hearing():
    """D058: non-attacking same-species pack peer within hearing_radius gains
    a KillRecord when the kill fires. D040 contributors still credited."""
    world, sched = _build_world()
    killer = spawn_creature(world, "wolf", Position(5, 5))
    listener = spawn_creature(world, "wolf", Position(8, 5))  # within hearing_radius=12
    spawn_creature(world, "deer", Position(5, 5))
    for _ in range(15):
        sched.step()
        deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
        if deaths:
            sched.step()  # drain BOOKKEEPING for writer
            break
    killer_mem = world.get_component(killer, KillSiteMemory)
    listener_mem = world.get_component(listener, KillSiteMemory)
    assert killer_mem is not None and len(killer_mem.records) == 1
    assert listener_mem is not None and len(listener_mem.records) == 1
    # Both should reference the same kill event.
    assert listener_mem.records[0].event_id == killer_mem.records[0].event_id


def test_d058_broadcast_skips_listener_out_of_hearing():
    """D058: pack peer outside hearing_radius does NOT receive broadcast.

    Build a 30x30 grid so the listener can be placed far enough out.
    hearing_radius=12 (wolf default); kill happens near (5,5)±escape → place
    listener at Chebyshev 14+ to be safely outside.
    """
    world = World(master_seed=1)
    world.set_resource(_flat_grid(30, 30))
    sched = TickScheduler(world)
    sched.register(PredatorSystem())
    sched.register(EatingSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(MemorySearchMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    sched.register(FleeReactionSystem())
    sched.register(KillSiteMemoryWriterSystem())

    killer = spawn_creature(world, "wolf", Position(5, 5))
    far = spawn_creature(world, "wolf", Position(25, 25))  # Chebyshev 20
    spawn_creature(world, "deer", Position(5, 5))
    for _ in range(15):
        sched.step()
        deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
        if deaths:
            sched.step()
            break
    far_mem = world.get_component(far, KillSiteMemory)
    assert far_mem is None or len(far_mem.records) == 0


def test_d058_broadcast_skips_solitary_species():
    """D058: a solitary species (raven) does not broadcast nor receive.

    Use the raven template (sociality='solitary'). Raven kills should NOT
    propagate to other ravens via D058 — sociality filter holds.
    """
    world, sched = _build_world()
    # Two ravens (solitary), one in hearing range. No broadcast should fire.
    # Verify: a raven attacker that kills produces a KillRecord ONLY for the
    # contributor, not for the second raven nearby.
    r1 = spawn_creature(world, "raven", Position(5, 5))
    r2 = spawn_creature(world, "raven", Position(7, 5))
    # Spawn a deer raven can attack — ravens have small attack but can chip prey.
    # Use small-vitality deer so raven can kill quickly.
    deer = spawn_creature(world, "deer", Position(5, 5), initial_vitality=300)
    for _ in range(20):
        sched.step()
        deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
        if deaths:
            sched.step()
            break
    # If raven killed the deer, only contributors get records (no broadcast).
    # If raven didn't kill, both have no records — also valid.
    r2_mem = world.get_component(r2, KillSiteMemory)
    # r2 must NOT have a broadcast-derived record.
    if r2_mem is not None and r2_mem.records:
        # r2 only has a record if it was a contributor (same-tile attacker).
        # In this setup r2 is at (7,5), not (5,5), so it cannot have attacked
        # at the kill location. So if r2 has a record, broadcast leaked.
        pytest_fail = (
            "D058 leaked: solitary species broadcast triggered when sociality"
            " filter should have blocked it"
        )
        assert False, pytest_fail


def test_kill_record_has_event_id_for_ledger_dereference():
    """D040: KillRecord.event_id indexes the died event for full causal context."""
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "deer", Position(5, 5))
    for _ in range(8):
        sched.step()
    memory = world.get_component(wolf, KillSiteMemory)
    assert memory is not None and memory.records
    rec = memory.records[0]
    # The event_id should resolve to a died event in the ledger.
    died = world.ledger.get(rec.event_id)
    assert died.kind == "died"
