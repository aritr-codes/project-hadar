"""Metabolism: hunger drift, fatigue recovery, starvation damage."""

from hadar import TickScheduler, World
from hadar.sim import (
    Fatigue,
    Hunger,
    MetabolismSystem,
    Position,
    Vitality,
    spawn_creature,
)
from hadar.sim.components import HUNGER_MAX, VITAL_MAX


def _world_with_creature(seed: int = 1, **spawn_kwargs):
    world = World(master_seed=seed)
    sched = TickScheduler(world)
    sched.register(MetabolismSystem())
    handle = spawn_creature(world, "deer", Position(0, 0), **spawn_kwargs)
    return world, sched, handle


def test_hunger_drifts_up_each_tick():
    world, sched, h = _world_with_creature()
    initial = world.get_component(h, Hunger).value
    sched.step()
    assert world.get_component(h, Hunger).value > initial


def test_hunger_caps_at_max():
    world, sched, h = _world_with_creature(initial_hunger=HUNGER_MAX - 50)
    for _ in range(3):
        sched.step()
    assert world.get_component(h, Hunger).value == HUNGER_MAX


def test_starvation_damages_vitality_only_at_max_hunger():
    world, sched, h = _world_with_creature(initial_hunger=HUNGER_MAX // 2)
    sched.step()
    # Mid-hunger, vitality unaffected.
    assert world.get_component(h, Vitality).value == VITAL_MAX


def test_starvation_at_max_drains_vitality():
    world, sched, h = _world_with_creature(initial_hunger=HUNGER_MAX)
    initial_vit = world.get_component(h, Vitality).value
    sched.step()
    assert world.get_component(h, Vitality).value < initial_vit


def test_fatigue_recovers_when_no_movement():
    world, sched, h = _world_with_creature(initial_fatigue=5000)
    sched.step()
    assert world.get_component(h, Fatigue).value < 5000


def test_no_metabolism_for_dead_creature():
    world, sched, h = _world_with_creature(initial_vitality=0)
    initial_hunger = world.get_component(h, Hunger).value
    sched.step()
    # Dead creatures don't metabolize.
    assert world.get_component(h, Hunger).value == initial_hunger


def test_metabolism_is_deterministic():
    def run(seed):
        w, s, h = _world_with_creature(seed=seed, initial_hunger=5000)
        for _ in range(20):
            s.step()
        return (
            w.get_component(h, Hunger).value,
            w.get_component(h, Vitality).value,
            w.get_component(h, Fatigue).value,
        )
    assert run(123) == run(123)
