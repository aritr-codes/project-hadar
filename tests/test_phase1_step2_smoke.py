"""Phase-1 step-2 smoke test: full life cycle, deterministic.

Spawns a small herd of creatures with elevated starting hunger so they progress
through the life cycle inside a reasonable tick budget. No food source exists
yet (predation/forage is phase-1 step-3), so the expected outcome is universal
starvation, full corpse pipeline, and SiteMark accumulation.

Asserts:
- All creatures die within budget.
- All corpses decay within budget.
- SiteMarks remain at every death location.
- Same seed produces identical world hash and ledger.
- Population trends are non-trivial (not flatlined, not extinct in 5 ticks).
"""

from hadar import TickScheduler, World, generate_terrain, keyed_rng, world_hash
from hadar.sim import (
    Corpse,
    DEATH_KIND,
    DecaySystem,
    DeathSystem,
    MetabolismSystem,
    Position,
    SiteMark,
    SpeciesId,
    Vitality,
    WanderSystem,
    spawn_creature,
)
from hadar.sim.components import HUNGER_MAX


def _build_world(seed: int, pop: int) -> tuple[World, TickScheduler]:
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=32, height=32))
    sched = TickScheduler(world)
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    sched.register(MetabolismSystem())
    sched.register(DecaySystem())
    # Spawn-time variation: each creature has a different starting hunger and
    # vitality. Without this, identical metabolisms produce a synchronized
    # die-off (every creature reaches HUNGER_MAX on the same tick), which is
    # not the ecology we want to model. Deterministic via keyed_rng.
    for i in range(pop):
        rng = keyed_rng(seed, "smoke.spawn", 0, i)
        x = (i * 5) % 30 + 1
        y = ((i * 7) % 30) + 1
        spawn_creature(
            world,
            "deer",
            Position(x=x, y=y),
            initial_hunger=HUNGER_MAX - rng.randint(400, 1800),
            initial_vitality=rng.randint(7000, 10000),
        )
    return world, sched


def test_smoke_full_cycle_deterministic():
    world_a, sched_a = _build_world(seed=2026, pop=20)
    world_b, sched_b = _build_world(seed=2026, pop=20)
    for _ in range(120):
        sched_a.step()
        sched_b.step()
    assert world_hash(world_a) == world_hash(world_b)


def test_smoke_all_creatures_die():
    world, sched = _build_world(seed=2026, pop=20)
    initial_alive = len(list(world.query(SpeciesId)))
    assert initial_alive == 20
    for _ in range(120):
        sched.step()
    remaining = len(list(world.query(SpeciesId)))
    assert remaining == 0, f"expected all 20 creatures to starve, {remaining} alive"


def test_smoke_corpses_decay_to_sitemarks():
    world, sched = _build_world(seed=2026, pop=20)
    for _ in range(120):
        sched.step()
    assert len(list(world.query(Corpse))) == 0
    sitemarks = list(world.query(SiteMark))
    assert len(sitemarks) == 20, f"expected 20 sitemarks, got {len(sitemarks)}"


def test_smoke_population_is_not_trivially_flat():
    """Ensure deaths are spread over time, not all in one tick."""
    world, sched = _build_world(seed=2026, pop=20)
    deaths_per_tick: list[int] = []
    last_count = 20
    for _ in range(120):
        sched.step()
        # SpeciesId is preserved on the *creature* entity only; corpses don't have it.
        alive = len(list(world.query(SpeciesId)))
        deaths_per_tick.append(last_count - alive)
        last_count = alive
    # Deaths should occur over multiple ticks, not in a single mass die-off.
    nonzero_death_ticks = sum(1 for n in deaths_per_tick if n > 0)
    assert nonzero_death_ticks >= 3, (
        f"deaths only happened on {nonzero_death_ticks} tick(s); "
        f"system is probably synchronizing too aggressively"
    )


def test_smoke_died_events_match_dead_count():
    world, sched = _build_world(seed=2026, pop=20)
    for _ in range(120):
        sched.step()
    deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
    assert len(deaths) == 20


def test_smoke_different_seed_diverges():
    world_a, sched_a = _build_world(seed=2026, pop=20)
    world_b, sched_b = _build_world(seed=2027, pop=20)
    for _ in range(120):
        sched_a.step()
        sched_b.step()
    assert world_hash(world_a) != world_hash(world_b)
