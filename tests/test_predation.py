"""Predation: target acquisition, pursuit, attack, kill chain (single predator)."""

from hadar import TickScheduler, World, generate_terrain
from hadar.sim import (
    AttackSystem,
    Corpse,
    DEATH_KIND,
    DeathSystem,
    EatingSystem,
    Edible,
    Fatigue,
    Hunger,
    Position,
    Predator,
    PredatorSystem,
    PursuitMovementSystem,
    PursuitTarget,
    Vitality,
    WanderSystem,
    is_sated,
    spawn_creature,
)
from hadar.terrain import Tile, TerrainGrid


def _flat_grid(w: int, h: int) -> TerrainGrid:
    """All-traversable grid for predictable predator pathing tests."""
    tiles = []
    for _ in range(w * h):
        tiles.append(Tile(
            humidity=5000, temperature=0, fertility=5000,
            terrain_hazard=0, elevation=0, traversable=True,
        ))
    return TerrainGrid(w, h, tiles)


def _build_world():
    world = World(master_seed=1)
    world.set_resource(_flat_grid(20, 20))
    sched = TickScheduler(world)
    # Per D032: ACTION order = Eating → Attack → Pursuit → Wander
    sched.register(PredatorSystem())
    sched.register(EatingSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    return world, sched


def test_predator_acquires_pursuit_target_when_prey_in_sight():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(8, 5))  # 3 tiles away, in sight

    sched.step()

    target = world.get_component(wolf, PursuitTarget)
    assert target is not None
    assert target.target_eid == deer


def test_predator_no_target_when_prey_out_of_sight():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    spawn_creature(world, "deer", Position(19, 19))  # Chebyshev dist 19, sight=10

    sched.step()

    assert world.get_component(wolf, PursuitTarget) is None


def test_sated_predator_does_not_hunt():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    spawn_creature(world, "deer", Position(2, 0))
    # Mark wolf as freshly fed.
    pred = world.get_component(wolf, Predator)
    world.components[Predator][wolf] = Predator(
        last_successful_feed_tick=0,
        satiation_window_ticks=240,
    )

    sched.step()

    assert world.get_component(wolf, PursuitTarget) is None


def test_predator_pursues_target_one_step_per_tick():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    spawn_creature(world, "deer", Position(5, 0))
    last_pos = world.get_component(wolf, Position)

    for _ in range(3):
        sched.step()
        cur = world.get_component(wolf, Position)
        # Step at most one tile each tick.
        assert abs(cur.x - last_pos.x) <= 1
        assert abs(cur.y - last_pos.y) <= 1
        last_pos = cur


def test_pursuit_increments_fatigue_and_hunger():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(0, 0), initial_hunger=2000)
    spawn_creature(world, "deer", Position(5, 0))
    initial_fatigue = world.get_component(wolf, Fatigue).value
    initial_hunger = world.get_component(wolf, Hunger).value

    sched.step()
    sched.step()

    assert world.get_component(wolf, Fatigue).value > initial_fatigue
    assert world.get_component(wolf, Hunger).value > initial_hunger


def test_predator_kills_prey_after_enough_attacks():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))  # same tile = immediate attack

    # Wolf attack_damage=4500; deer vitality=10000 → 3 bites kill.
    for _ in range(5):
        sched.step()

    assert not world.entities.is_alive(deer)
    deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
    assert len(deaths) >= 1


def test_kill_creates_corpse_at_prey_position():
    world, sched = _build_world()
    spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))

    for _ in range(8):
        sched.step()

    corpses = list(world.query(Corpse))
    assert len(corpses) == 1
    corpse_handle, corpse = corpses[0]
    assert corpse.former_entity == deer
    assert world.get_component(corpse_handle, Position) == Position(5, 5)


def test_wounded_event_distinguishes_lethal_outcome():
    world, sched = _build_world()
    spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "deer", Position(5, 5))
    for _ in range(8):
        sched.step()
    wounded = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded) >= 1
    lethal_count = sum(1 for w in wounded if w.outcome_kind == "lethal")
    assert lethal_count == 1, "exactly one wounded event should be lethal"


def test_predator_after_kill_eats_corpse_next_tick():
    """Corpse-eating priority: predator that just killed should eat, not chase another.

    Verified by checking that the wolf emits at least one "ate" event with
    source_kind="corpse" at its kill location.
    """
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5), initial_hunger=10000)
    spawn_creature(world, "deer", Position(5, 5))

    # Drive a complete kill-and-eat sequence.
    for _ in range(15):
        sched.step()

    ate_events = [
        e for e in world.ledger
        if e.kind == "ate" and e.actor == wolf
        and dict(e.payload).get("source_kind") == "corpse"
    ]
    assert len(ate_events) >= 1, (
        "wolf must eat the corpse it just made (D032 corpse-eating priority)"
    )


def test_eating_corpse_resets_predator_satiation():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
    spawn_creature(world, "deer", Position(5, 5))
    for _ in range(15):
        sched.step()
    pred = world.get_component(wolf, Predator)
    hunger = world.get_component(wolf, Hunger)
    assert pred.last_successful_feed_tick >= 0
    assert is_sated(world.tick, pred, hunger)


def test_d054_satiation_overridden_when_hungry():
    """D054: a recently-fed predator becomes unsated if Hunger crosses
    SATED_OVERRIDE_THRESHOLD. Memory yields to physiology when starving."""
    from hadar.sim import SATED_OVERRIDE_THRESHOLD
    pred = Predator(last_successful_feed_tick=10, satiation_window_ticks=240)
    # Within memory window AND hunger below threshold → sated.
    low = Hunger(value=SATED_OVERRIDE_THRESHOLD - 1)
    assert is_sated(50, pred, low) is True
    # Within memory window BUT hunger AT threshold → unsated.
    at = Hunger(value=SATED_OVERRIDE_THRESHOLD)
    assert is_sated(50, pred, at) is False
    # Within memory window BUT hunger above threshold → unsated.
    high = Hunger(value=9000)
    assert is_sated(50, pred, high) is False
    # Past memory window — unsated regardless of hunger.
    assert is_sated(500, pred, low) is False


def test_d054_legacy_call_without_hunger_skips_override():
    """Backwards-compat: omitting hunger reduces is_sated to D028 memory-only."""
    pred = Predator(last_successful_feed_tick=10, satiation_window_ticks=240)
    # No hunger arg — override skipped, memory-only judgement.
    assert is_sated(50, pred) is True
    assert is_sated(500, pred) is False


def test_predator_loses_target_when_prey_dies_off_screen():
    """If something else kills the target (or it's destroyed), PursuitTarget clears."""
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(8, 5))
    sched.step()  # acquire target
    assert world.get_component(wolf, PursuitTarget) is not None

    world.entities.destroy(deer)
    # Manual cleanup: deer's components must be removed for queries to be consistent.
    # In normal flow this happens via DeathSystem; for this test we simulate
    # a destroy-without-death (entity simply disappeared). The validator in
    # PredatorSystem will use can_perceive (which checks is_alive) to clear.
    sched.step()
    assert world.get_component(wolf, PursuitTarget) is None


def test_pursuit_target_cleared_when_predator_becomes_sated():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "deer", Position(8, 5))
    sched.step()
    assert world.get_component(wolf, PursuitTarget) is not None

    world.components[Predator][wolf] = Predator(
        last_successful_feed_tick=world.tick,
        satiation_window_ticks=240,
    )
    sched.step()
    assert world.get_component(wolf, PursuitTarget) is None
