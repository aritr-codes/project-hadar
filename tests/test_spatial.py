"""Spatial index helpers and consumption-eligibility predicates (D025, D026)."""

from hadar import TickScheduler, World
from hadar.entity import EntityHandle
from hadar.sim import (
    Corpse,
    Edible,
    Forage,
    Position,
    Vitality,
    build_index,
    can_consume,
    entities_at,
    in_consume_range,
    is_consumable_source,
    spawn_creature,
)
from hadar.sim.spatial import SpatialIndex


def _make_forage(world, x, y, biomass=1000, edible_by=("herbivore", "omnivore")):
    handle = world.entities.create()
    world.components.setdefault(Position, {})[handle] = Position(x, y)
    world.components.setdefault(Forage, {})[handle] = Forage(
        max_biomass=2000, regrow_rate=10, season_modifier_winter=20
    )
    world.components.setdefault(Edible, {})[handle] = Edible(
        biomass=biomass, nutrition_per_biomass=10, edible_by=edible_by
    )
    return handle


def _make_corpse(world, x, y, biomass=1000):
    handle = world.entities.create()
    world.components.setdefault(Position, {})[handle] = Position(x, y)
    world.components.setdefault(Corpse, {})[handle] = Corpse(
        former_entity=EntityHandle(0, 0),
        decay=10000,
        species_label="deer",
        killed_at_tick=0,
    )
    world.components.setdefault(Edible, {})[handle] = Edible(
        biomass=biomass, nutrition_per_biomass=10, edible_by=("scavenger", "carnivore")
    )
    return handle


def test_build_index_groups_by_coord():
    world = World(master_seed=1)
    a = _make_forage(world, 1, 2)
    b = _make_forage(world, 1, 2)
    c = _make_forage(world, 3, 4)
    idx = build_index(world)
    assert set(idx[(1, 2)]) == {a, b}
    assert idx[(3, 4)] == [c]


def test_build_index_skips_dead_entities():
    world = World(master_seed=1)
    a = _make_forage(world, 1, 2)
    b = _make_forage(world, 1, 2)
    world.entities.destroy(a)
    idx = build_index(world)
    assert idx[(1, 2)] == [b]


def test_build_index_orders_deterministically():
    world = World(master_seed=1)
    handles = [_make_forage(world, 5, 5) for _ in range(5)]
    idx = build_index(world)
    cell = idx[(5, 5)]
    assert cell == sorted(cell, key=lambda h: (h.id, h.generation))
    assert set(cell) == set(handles)


def test_entities_at_finds_correct_cell():
    world = World(master_seed=1)
    a = _make_forage(world, 0, 0)
    _make_forage(world, 1, 0)
    found = entities_at(world, 0, 0)
    assert found == [a]


def test_is_consumable_source_accepts_forage_and_corpse():
    world = World(master_seed=1)
    f = _make_forage(world, 0, 0)
    c = _make_corpse(world, 1, 1)
    assert is_consumable_source(world, f)
    assert is_consumable_source(world, c)


def test_is_consumable_source_rejects_live_creature_with_edible():
    """Even if a live creature has Edible, it is not generically consumable (D025)."""
    world = World(master_seed=1)
    deer = spawn_creature(world, "deer", Position(0, 0))
    # Forcibly add Edible to a live creature; should still fail the gate.
    world.components.setdefault(Edible, {})[deer] = Edible(
        biomass=4000, nutrition_per_biomass=10, edible_by=("carnivore",)
    )
    assert not is_consumable_source(world, deer)


def test_is_consumable_source_rejects_destroyed_entity():
    world = World(master_seed=1)
    f = _make_forage(world, 0, 0)
    world.entities.destroy(f)
    assert not is_consumable_source(world, f)


def test_can_consume_blocks_self():
    world = World(master_seed=1)
    deer = spawn_creature(world, "deer", Position(0, 0))
    assert not can_consume(world, deer, deer)


def test_can_consume_blocks_diet_mismatch():
    world = World(master_seed=1)
    wolf = spawn_creature(world, "wolf", Position(0, 0))  # carnivore
    f = _make_forage(world, 0, 0, edible_by=("herbivore",))
    assert not can_consume(world, wolf, f)


def test_can_consume_allows_correct_diet():
    world = World(master_seed=1)
    deer = spawn_creature(world, "deer", Position(0, 0))
    f = _make_forage(world, 0, 0)
    assert can_consume(world, deer, f)


def test_can_consume_rejects_zero_biomass():
    world = World(master_seed=1)
    deer = spawn_creature(world, "deer", Position(0, 0))
    f = _make_forage(world, 0, 0, biomass=0)
    assert not can_consume(world, deer, f)


def test_in_consume_range_default_is_same_tile():
    e0 = Edible(biomass=100, nutrition_per_biomass=10, edible_by=("herbivore",))
    assert in_consume_range(Position(2, 2), Position(2, 2), e0)
    assert not in_consume_range(Position(2, 2), Position(3, 2), e0)


def test_in_consume_range_supports_adjacent_with_explicit_range():
    e1 = Edible(biomass=100, nutrition_per_biomass=10, edible_by=("herbivore",), consume_range=1)
    assert in_consume_range(Position(2, 2), Position(3, 3), e1)
    assert not in_consume_range(Position(2, 2), Position(4, 4), e1)


# --- D026: phase-cached SpatialIndex regression guards ----------------------


def test_spatial_index_caches_within_phase():
    """Repeated build_index calls without invalidation return the SAME dict."""
    world = World(master_seed=1)
    _make_forage(world, 1, 1)
    a = build_index(world)
    b = build_index(world)
    assert a is b, "cache miss within a phase: rebuild instead of reuse"


def test_spatial_index_invalidates_on_phase_caches_invalidation():
    """invalidate_phase_caches() forces the next build_index to rebuild."""
    world = World(master_seed=1)
    _make_forage(world, 1, 1)
    first = build_index(world)
    world.invalidate_phase_caches()
    second = build_index(world)
    assert first is not second, "cache survived invalidation — would serve stale data"


def test_spatial_index_invalidation_picks_up_new_entities():
    """After invalidation, a freshly-added entity appears in the index."""
    world = World(master_seed=1)
    _make_forage(world, 1, 1)
    build_index(world)  # warm the cache
    new_handle = _make_forage(world, 2, 2)
    world.invalidate_phase_caches()
    idx = build_index(world)
    assert new_handle in idx[(2, 2)], "post-invalidation rebuild missed new entity"


def test_spatial_index_registers_as_phase_cache_once():
    """Multiple build_index calls don't stack duplicate registrations."""
    world = World(master_seed=1)
    _make_forage(world, 1, 1)
    build_index(world)
    build_index(world)
    build_index(world)
    spatials = [c for c in world._phase_caches if isinstance(c, SpatialIndex)]
    assert len(spatials) == 1, f"expected 1 SpatialIndex registered, got {len(spatials)}"


def test_spatial_index_resource_excluded_from_snapshot_hash():
    """SpatialIndex sits in world.resources but must not appear in snapshot bytes.

    Determinism contract: cache contents are derived from world.components +
    world.entities; including them would make hash non-deterministic across
    paths that differ only in cache warmness.
    """
    from hadar.serialize import snapshot_bytes

    world = World(master_seed=1)
    _make_forage(world, 1, 1)
    bytes_before = snapshot_bytes(world)
    build_index(world)  # populates SpatialIndex resource
    assert SpatialIndex in world.resources
    bytes_after = snapshot_bytes(world)
    assert bytes_before == bytes_after, "SpatialIndex leaked into snapshot bytes"
