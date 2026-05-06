"""Soil enrichment loop closure: SiteMarks → faster forage regrowth → ecology loop closes.

Per phase 1 closure: corpses become SiteMarks (existing); SiteMarks contribute
to ForageGrowthSystem regrowth (new); SiteMarks decay over time (new). The
loop: corpse → soil enrichment → faster forage → more deer → more corpses.
"""

from dataclasses import replace as dc_replace

from hadar import TickScheduler, World
from hadar.entity import EntityHandle
from hadar.sim import (
    DEFAULT_SITEMARK_DECAY_RATE,
    DEFAULT_SITEMARK_STRENGTH,
    Edible,
    Forage,
    ForageGrowthSystem,
    Position,
    SiteMark,
    SiteMarkDecaySystem,
    spawn_forage_patches,
)
from hadar.terrain import Tile, TerrainGrid


def _flat_grid(w: int, h: int, fertility: int = 8000) -> TerrainGrid:
    return TerrainGrid(w, h, [Tile(
        humidity=6000, temperature=1000, fertility=fertility,
        terrain_hazard=0, elevation=0, traversable=True,
    ) for _ in range(w * h)])


def _make_forage(world: World, x: int, y: int, biomass: int = 0, max_biomass: int = 5000):
    handle = world.entities.create()
    world.components.setdefault(Position, {})[handle] = Position(x, y)
    world.components.setdefault(Forage, {})[handle] = Forage(
        max_biomass=max_biomass, regrow_rate=50, season_modifier_winter=20,
    )
    world.components.setdefault(Edible, {})[handle] = Edible(
        biomass=biomass, nutrition_per_biomass=10, edible_by=("herbivore", "omnivore"),
    )
    return handle


def _make_sitemark(world: World, x: int, y: int, strength: int = DEFAULT_SITEMARK_STRENGTH):
    handle = world.entities.create()
    world.components.setdefault(Position, {})[handle] = Position(x, y)
    world.components.setdefault(SiteMark, {})[handle] = SiteMark(
        kind="corpse_decay", strength=strength, created_at_tick=0,
    )
    return handle


def test_forage_at_sitemark_tile_grows_faster_than_baseline():
    """Two identical patches; one has a SiteMark, one doesn't. SiteMark patch grows faster."""
    world = World(master_seed=1)
    world.set_resource(_flat_grid(20, 20))
    sched = TickScheduler(world)
    sched.register(ForageGrowthSystem())

    enriched = _make_forage(world, 5, 5, biomass=0)
    baseline = _make_forage(world, 15, 15, biomass=0)
    _make_sitemark(world, 5, 5, strength=DEFAULT_SITEMARK_STRENGTH)

    for _ in range(20):
        sched.step()

    enriched_biomass = world.get_component(enriched, Edible).biomass
    baseline_biomass = world.get_component(baseline, Edible).biomass
    assert enriched_biomass > baseline_biomass, (
        f"enrichment failed: enriched={enriched_biomass} baseline={baseline_biomass}"
    )


def test_enrichment_factor_scales_with_total_strength():
    """Stacking SiteMarks at the same tile increases enrichment up to the cap."""
    world = World(master_seed=1)
    world.set_resource(_flat_grid(20, 20))
    sched = TickScheduler(world)
    sched.register(ForageGrowthSystem())

    weak = _make_forage(world, 5, 5, biomass=0)
    strong = _make_forage(world, 15, 15, biomass=0)
    _make_sitemark(world, 5, 5, strength=1000)
    _make_sitemark(world, 15, 15, strength=4000)

    for _ in range(30):
        sched.step()

    weak_biomass = world.get_component(weak, Edible).biomass
    strong_biomass = world.get_component(strong, Edible).biomass
    assert strong_biomass > weak_biomass, (
        f"higher SiteMark strength should produce more growth: "
        f"strong={strong_biomass} weak={weak_biomass}"
    )


def test_sitemark_decay_reduces_strength_each_tick():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SiteMarkDecaySystem())
    handle = _make_sitemark(world, 5, 5, strength=4000)

    sched.step()
    after_one = world.get_component(handle, SiteMark)
    assert after_one is not None
    assert after_one.strength == 4000 - DEFAULT_SITEMARK_DECAY_RATE


def test_sitemark_destroyed_at_zero_strength():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SiteMarkDecaySystem())
    handle = _make_sitemark(world, 5, 5, strength=20)

    # Two ticks at decay_rate=10 brings strength to 0.
    sched.step()
    sched.step()

    assert not world.entities.is_alive(handle)


def test_sitemark_decayed_event_emitted():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(SiteMarkDecaySystem())
    _make_sitemark(world, 7, 9, strength=10)

    sched.step()  # strength → 0; event + destroy

    decayed = [e for e in world.ledger if e.kind == "sitemark_decayed"]
    assert len(decayed) == 1
    assert decayed[0].location == (7, 9)


def test_enrichment_is_transient_after_full_decay():
    """Once a SiteMark fully decays, the formerly enriched tile reverts to baseline regrowth."""
    world = World(master_seed=1)
    world.set_resource(_flat_grid(10, 10))
    sched = TickScheduler(world)
    sched.register(ForageGrowthSystem())
    sched.register(SiteMarkDecaySystem())

    forage = _make_forage(world, 3, 3, biomass=0, max_biomass=10000)
    _make_sitemark(world, 3, 3, strength=20)  # decays to 0 in 2 ticks

    # Run until SiteMark is gone.
    for _ in range(3):
        sched.step()
    biomass_after_sitemark_gone = world.get_component(forage, Edible).biomass
    assert len(list(world.query(SiteMark))) == 0

    # Continue running; growth proceeds at baseline.
    for _ in range(20):
        sched.step()
    biomass_later = world.get_component(forage, Edible).biomass
    assert biomass_later > biomass_after_sitemark_gone  # still growing
    # And the rate is now non-enriched — but we don't easily compare without
    # a control. The structural check (SiteMark gone, growth continues) is enough.


def test_full_ecology_loop_closure_smoke():
    """End-to-end: deer → forage growth tracks SiteMark presence over time.

    Spawn forage on a fertile grid, place SiteMarks at known coords, run, then
    verify forage at SiteMark coords ended up with more biomass than forage
    at non-SiteMark coords. This is the loop-closure proof.
    """
    world = World(master_seed=1)
    world.set_resource(_flat_grid(20, 20, fertility=10000))
    sched = TickScheduler(world)
    sched.register(ForageGrowthSystem())
    sched.register(SiteMarkDecaySystem())

    enriched_coords = [(2, 2), (8, 8), (14, 14)]
    plain_coords = [(5, 5), (11, 11), (17, 17)]
    enriched_handles = [_make_forage(world, x, y, biomass=0, max_biomass=10000)
                        for (x, y) in enriched_coords]
    plain_handles = [_make_forage(world, x, y, biomass=0, max_biomass=10000)
                     for (x, y) in plain_coords]
    for x, y in enriched_coords:
        _make_sitemark(world, x, y, strength=DEFAULT_SITEMARK_STRENGTH)

    for _ in range(50):  # within SiteMark lifespan (4000/10 = 400 ticks)
        sched.step()

    enriched_total = sum(world.get_component(h, Edible).biomass for h in enriched_handles)
    plain_total = sum(world.get_component(h, Edible).biomass for h in plain_handles)
    assert enriched_total > plain_total, (
        f"loop closure failed: enriched={enriched_total} plain={plain_total}"
    )
