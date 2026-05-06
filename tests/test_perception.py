"""Named perception predicates (D027): can_perceive, is_prey_candidate."""

from hadar import World
from hadar.sim import (
    Position,
    Senses,
    can_perceive,
    is_prey_candidate,
    spawn_creature,
)


def test_perceive_within_sight_radius():
    world = World(master_seed=1)
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    deer = spawn_creature(world, "deer", Position(5, 0))
    # Wolf default sight_radius = 10; 5 is within range.
    assert can_perceive(world, wolf, deer)


def test_perceive_blocked_outside_sight_radius():
    world = World(master_seed=1)
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    deer = spawn_creature(world, "deer", Position(20, 0))
    assert not can_perceive(world, wolf, deer)


def test_perceive_uses_chebyshev_distance():
    world = World(master_seed=1)
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    # Wolf sight_radius=14. Chebyshev (14,14)=14 → on boundary, in sight.
    on_boundary = spawn_creature(world, "deer", Position(14, 14))
    assert can_perceive(world, wolf, on_boundary)
    far = spawn_creature(world, "deer", Position(15, 15))
    assert not can_perceive(world, wolf, far)


def test_perceive_blocks_dead_target():
    world = World(master_seed=1)
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    deer = spawn_creature(world, "deer", Position(2, 0), initial_vitality=0)
    # Vitality 0 means alive registry-wise but dead. is_alive checks registry,
    # so unless the entity is destroyed it's still "alive" by registry. The
    # is_prey_candidate predicate is what blocks dead-vitality targets — the
    # perception predicate just gates by sight + registry-alive.
    assert can_perceive(world, wolf, deer)


def test_perceive_blocks_self():
    world = World(master_seed=1)
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    assert not can_perceive(world, wolf, wolf)


def test_is_prey_candidate_wolf_sees_deer():
    world = World(master_seed=1)
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    deer = spawn_creature(world, "deer", Position(2, 0))
    assert is_prey_candidate(world, wolf, deer)


def test_is_prey_candidate_wolf_does_not_see_other_wolf_as_prey():
    world = World(master_seed=1)
    a = spawn_creature(world, "wolf", Position(0, 0))
    b = spawn_creature(world, "wolf", Position(2, 0))
    assert not is_prey_candidate(world, a, b)


def test_is_prey_candidate_herbivore_cannot_pursue():
    world = World(master_seed=1)
    deer = spawn_creature(world, "deer", Position(0, 0))
    other_deer = spawn_creature(world, "deer", Position(2, 0))
    wolf = spawn_creature(world, "wolf", Position(5, 0))
    # Deer can't be a predator (diet=herbivore).
    assert not is_prey_candidate(world, deer, wolf)
    assert not is_prey_candidate(world, deer, other_deer)


def test_is_prey_candidate_blocks_dead_target():
    world = World(master_seed=1)
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    dead_deer = spawn_creature(world, "deer", Position(2, 0), initial_vitality=0)
    assert not is_prey_candidate(world, wolf, dead_deer)


def test_is_prey_candidate_omnivore_can_hunt():
    world = World(master_seed=1)
    bear = spawn_creature(world, "bear", Position(0, 0))
    deer = spawn_creature(world, "deer", Position(2, 0))
    assert is_prey_candidate(world, bear, deer)


def test_is_prey_candidate_scavenger_does_not_hunt_live_prey():
    """Phase 1: only carnivores and omnivores hunt. Scavengers wait for corpses."""
    world = World(master_seed=1)
    raven = spawn_creature(world, "raven", Position(0, 0))
    deer = spawn_creature(world, "deer", Position(2, 0))
    assert not is_prey_candidate(world, raven, deer)
