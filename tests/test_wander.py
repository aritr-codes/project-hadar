"""Wander: terrain-bounded random walk, deterministic, fatigue cost."""

from hadar import TickScheduler, World, generate_terrain, world_hash
from hadar.sim import (
    Fatigue,
    Position,
    WanderSystem,
    spawn_creature,
)


def _build(seed: int = 7):
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=16, height=16))
    sched = TickScheduler(world)
    sched.register(WanderSystem())
    return world, sched


def test_wander_moves_creature_within_grid():
    world, sched = _build()
    h = spawn_creature(world, "deer", Position(8, 8))
    for _ in range(10):
        sched.step()
    pos = world.get_component(h, Position)
    assert 0 <= pos.x < 16
    assert 0 <= pos.y < 16


def test_wander_step_is_at_most_one_tile():
    world, sched = _build()
    h = spawn_creature(world, "deer", Position(8, 8))
    last = world.get_component(h, Position)
    for _ in range(20):
        sched.step()
        cur = world.get_component(h, Position)
        assert abs(cur.x - last.x) <= 1
        assert abs(cur.y - last.y) <= 1
        last = cur


def test_wander_is_deterministic():
    a, sa = _build(seed=42)
    b, sb = _build(seed=42)
    spawn_creature(a, "deer", Position(8, 8))
    spawn_creature(b, "deer", Position(8, 8))
    for _ in range(20):
        sa.step()
        sb.step()
    assert world_hash(a) == world_hash(b)


def test_wander_fatigues_creature():
    world, sched = _build()
    h = spawn_creature(world, "deer", Position(8, 8))
    initial_fatigue = world.get_component(h, Fatigue).value
    moved_at_least_once = False
    for _ in range(5):
        sched.step()
        if world.get_component(h, Fatigue).value > initial_fatigue:
            moved_at_least_once = True
            break
    assert moved_at_least_once, "creature should fatigue after at least one step"


def test_wander_does_not_cross_impassable_tiles():
    """Force the creature into a sealed pocket and verify it never escapes."""
    from hadar.terrain import Tile, TerrainGrid

    # 3x3 grid: only center is traversable; ring is impassable.
    tiles = []
    for y in range(3):
        for x in range(3):
            traversable = (x == 1 and y == 1)
            tiles.append(Tile(
                humidity=0,
                temperature=0,
                fertility=0,
                terrain_hazard=0 if traversable else 9000,
                elevation=0,
                traversable=traversable,
            ))
    grid = TerrainGrid(3, 3, tiles)

    world = World(master_seed=1)
    world.set_resource(grid)
    sched = TickScheduler(world)
    sched.register(WanderSystem())
    h = spawn_creature(world, "deer", Position(1, 1))
    for _ in range(20):
        sched.step()
    pos = world.get_component(h, Position)
    assert (pos.x, pos.y) == (1, 1), f"creature escaped its pocket to ({pos.x},{pos.y})"


def test_dead_creature_does_not_wander():
    world, sched = _build()
    h = spawn_creature(world, "deer", Position(8, 8), initial_vitality=0)
    start = world.get_component(h, Position)
    for _ in range(10):
        sched.step()
    end = world.get_component(h, Position)
    assert end == start
