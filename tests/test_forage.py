"""Forage spawn + regrowth (D024)."""

from hadar import TickScheduler, World, generate_terrain, world_hash
from hadar.clock import HOURS_PER_DAY, DAYS_PER_YEAR
from hadar.sim import (
    Edible,
    Forage,
    ForageGrowthSystem,
    Position,
    count_forage_patches,
    spawn_forage_patches,
)


def _world_with_terrain(seed: int = 7, w: int = 32, h: int = 32):
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=w, height=h))
    return world


def test_spawn_creates_some_patches():
    world = _world_with_terrain(seed=2026)
    n = spawn_forage_patches(world, seed=2026)
    assert n > 0, "expected at least one productive tile to seed forage on"
    assert count_forage_patches(world) == n


def test_spawn_is_deterministic():
    a = _world_with_terrain(seed=2026)
    b = _world_with_terrain(seed=2026)
    spawn_forage_patches(a, seed=2026)
    spawn_forage_patches(b, seed=2026)
    assert count_forage_patches(a) == count_forage_patches(b)
    a_state = sorted(
        (pos.x, pos.y, world_a_edible.biomass, world_a_forage.max_biomass)
        for h, pos in a.query(Position)
        if (world_a_forage := a.get_component(h, Forage))
        and (world_a_edible := a.get_component(h, Edible))
    )
    b_state = sorted(
        (pos.x, pos.y, world_b_edible.biomass, world_b_forage.max_biomass)
        for h, pos in b.query(Position)
        if (world_b_forage := b.get_component(h, Forage))
        and (world_b_edible := b.get_component(h, Edible))
    )
    assert a_state == b_state


def test_patches_have_position_forage_edible():
    world = _world_with_terrain(seed=2026)
    spawn_forage_patches(world, seed=2026)
    for handle, _forage in world.query(Forage):
        assert world.get_component(handle, Position) is not None
        assert world.get_component(handle, Edible) is not None


def test_initial_biomass_varies_across_patches():
    """D023: spawn-time variation must yield non-identical patches."""
    world = _world_with_terrain(seed=2026)
    spawn_forage_patches(world, seed=2026)
    biomasses = {
        world.get_component(h, Edible).biomass for h, _ in world.query(Forage)
    }
    assert len(biomasses) > 5, f"only {len(biomasses)} distinct biomass values"


def test_forage_growth_increases_biomass_over_time():
    world = _world_with_terrain(seed=2026)
    spawn_forage_patches(world, seed=2026)
    sched = TickScheduler(world)
    sched.register(ForageGrowthSystem())

    # Sample one patch's biomass before/after several ticks.
    h, _forage = next(iter(world.query(Forage)))
    initial = world.get_component(h, Edible).biomass
    forage = world.get_component(h, Forage)
    if initial >= forage.max_biomass:
        # Patch already saturated; pick another.
        for h2, _ in world.query(Forage):
            f2 = world.get_component(h2, Forage)
            e2 = world.get_component(h2, Edible)
            if e2.biomass < f2.max_biomass:
                h = h2
                initial = e2.biomass
                break

    for _ in range(50):
        sched.step()
    final = world.get_component(h, Edible).biomass
    assert final > initial


def test_forage_does_not_exceed_max_biomass():
    world = _world_with_terrain(seed=2026)
    spawn_forage_patches(world, seed=2026)
    sched = TickScheduler(world)
    sched.register(ForageGrowthSystem())
    for _ in range(1000):
        sched.step()
    for h, forage in world.query(Forage):
        edible = world.get_component(h, Edible)
        assert edible.biomass <= forage.max_biomass


def test_winter_regrowth_is_slower_than_summer():
    """Run the same world twice — once in summer ticks, once in winter.

    Summer regrowth must outpace winter regrowth on identical setups.
    """
    summer_start = HOURS_PER_DAY * 100  # day 100 = summer
    winter_start = HOURS_PER_DAY * 300  # day 300 = winter

    def _measure(start_tick: int) -> int:
        world = _world_with_terrain(seed=2026)
        spawn_forage_patches(world, seed=2026)
        # Set every patch to a known biomass below max and advance a known
        # number of ticks worth of regrowth.
        for h, forage in world.query(Forage):
            edible = world.get_component(h, Edible)
            world.components[Edible][h] = edible.__class__(
                biomass=0,
                nutrition_per_biomass=edible.nutrition_per_biomass,
                edible_by=edible.edible_by,
                consume_range=edible.consume_range,
            )
        world.tick = start_tick
        sched = TickScheduler(world)
        sched.register(ForageGrowthSystem())
        for _ in range(50):
            sched.step()
        return sum(world.get_component(h, Edible).biomass for h, _ in world.query(Forage))

    summer_total = _measure(summer_start)
    winter_total = _measure(winter_start)
    assert summer_total > winter_total, (
        f"winter regrowth not slower: summer={summer_total} winter={winter_total}"
    )


def test_forage_growth_is_deterministic():
    a = _world_with_terrain(seed=2026)
    b = _world_with_terrain(seed=2026)
    spawn_forage_patches(a, seed=2026)
    spawn_forage_patches(b, seed=2026)
    sa = TickScheduler(a)
    sa.register(ForageGrowthSystem())
    sb = TickScheduler(b)
    sb.register(ForageGrowthSystem())
    for _ in range(100):
        sa.step()
        sb.step()
    assert world_hash(a) == world_hash(b)
