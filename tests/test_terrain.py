"""Terrain grid: construction, bounds, neighbors, deterministic generation."""

import pytest

from hadar.terrain import (
    DEFAULT_HEIGHT,
    DEFAULT_WIDTH,
    NONNEG_TRAIT_MAX,
    TRAIT_MAX,
    TRAIT_MIN,
    TerrainGrid,
    Tile,
    generate_terrain,
)


def _flat_tile(**overrides) -> Tile:
    base = dict(
        humidity=5000,
        temperature=0,
        fertility=5000,
        terrain_hazard=0,
        elevation=100,
        traversable=True,
    )
    base.update(overrides)
    return Tile(**base)


def test_grid_construction_round_trip():
    tiles = [_flat_tile() for _ in range(4)]
    g = TerrainGrid(2, 2, tiles)
    assert g.width == 2
    assert g.height == 2
    assert len(g) == 4
    assert g.tile_at(0, 0) == tiles[0]
    assert g.tile_at(1, 1) == tiles[3]


def test_grid_rejects_size_mismatch():
    with pytest.raises(ValueError):
        TerrainGrid(2, 2, [_flat_tile()])


def test_grid_rejects_nonpositive_dims():
    with pytest.raises(ValueError):
        TerrainGrid(0, 5, [])
    with pytest.raises(ValueError):
        TerrainGrid(5, -1, [])


def test_in_bounds():
    g = TerrainGrid(3, 3, [_flat_tile() for _ in range(9)])
    assert g.in_bounds(0, 0)
    assert g.in_bounds(2, 2)
    assert not g.in_bounds(3, 0)
    assert not g.in_bounds(0, 3)
    assert not g.in_bounds(-1, 0)


def test_tile_at_out_of_bounds_raises():
    g = TerrainGrid(2, 2, [_flat_tile() for _ in range(4)])
    with pytest.raises(IndexError):
        g.tile_at(2, 0)
    with pytest.raises(IndexError):
        g.tile_at(-1, 0)


def test_neighbors8_corner():
    g = TerrainGrid(3, 3, [_flat_tile() for _ in range(9)])
    coords = {(nx, ny) for nx, ny, _ in g.neighbors8(0, 0)}
    assert coords == {(1, 0), (0, 1), (1, 1)}


def test_neighbors8_edge():
    g = TerrainGrid(3, 3, [_flat_tile() for _ in range(9)])
    coords = {(nx, ny) for nx, ny, _ in g.neighbors8(1, 0)}
    assert coords == {(0, 0), (2, 0), (0, 1), (1, 1), (2, 1)}


def test_neighbors8_interior_count():
    g = TerrainGrid(3, 3, [_flat_tile() for _ in range(9)])
    coords = list(g.neighbors8(1, 1))
    assert len(coords) == 8


def test_traversable_neighbors_filters():
    tiles = [_flat_tile(traversable=(i != 4)) for i in range(9)]
    g = TerrainGrid(3, 3, tiles)
    # Center is index 4 (1,1), but we ask from (0,0) — center should be skipped if non-traversable.
    g_neigh = list(g.traversable_neighbors8(0, 0))
    coords = {(nx, ny) for nx, ny, _ in g_neigh}
    # (1,1) is the impassable center, must be excluded.
    assert (1, 1) not in coords
    assert {(1, 0), (0, 1)} <= coords


def test_generate_terrain_deterministic():
    a = generate_terrain(seed=42)
    b = generate_terrain(seed=42)
    for y in range(a.height):
        for x in range(a.width):
            assert a.tile_at(x, y) == b.tile_at(x, y)


def test_generate_terrain_different_seed_diverges():
    a = generate_terrain(seed=42, width=16, height=16)
    b = generate_terrain(seed=43, width=16, height=16)
    diffs = sum(1 for y in range(16) for x in range(16) if a.tile_at(x, y) != b.tile_at(x, y))
    assert diffs > 200, f"expected most tiles to differ, only {diffs} did"


def test_generate_terrain_default_dims():
    g = generate_terrain(seed=1)
    assert g.width == DEFAULT_WIDTH
    assert g.height == DEFAULT_HEIGHT
    assert len(g) == DEFAULT_WIDTH * DEFAULT_HEIGHT


def test_generate_terrain_traits_in_range():
    g = generate_terrain(seed=7, width=32, height=32)
    for _, _, t in g.iter_tiles():
        assert TRAIT_MIN <= t.temperature <= TRAIT_MAX
        assert 0 <= t.humidity <= NONNEG_TRAIT_MAX
        assert 0 <= t.fertility <= NONNEG_TRAIT_MAX
        assert 0 <= t.terrain_hazard <= NONNEG_TRAIT_MAX
        assert isinstance(t.traversable, bool)


def test_generate_terrain_temperature_gradient():
    """Pole to equator: average temperature should rise with y."""
    g = generate_terrain(seed=99, width=32, height=32)
    top_avg = sum(g.tile_at(x, 0).temperature for x in range(32)) // 32
    bot_avg = sum(g.tile_at(x, 31).temperature for x in range(32)) // 32
    assert bot_avg > top_avg + 5000, f"gradient too weak: top={top_avg} bot={bot_avg}"


def test_generated_grid_has_some_impassable_tiles():
    """Sanity: not every tile is traversable, otherwise hazard model is dead."""
    g = generate_terrain(seed=2026, width=64, height=64)
    impassable = sum(1 for _, _, t in g.iter_tiles() if not t.traversable)
    assert impassable > 0, "expected some hazard/elevation impassable tiles"
