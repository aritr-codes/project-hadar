"""Terrain grid resource.

Per D011: tiles are passive data, not entities. Per D012: traits are integer
centi-units; biome NAME is derived (see hadar/biome.py), not stored. Per D013:
default 64x64 square 8-neighbor.

Phase 1 generator is deliberately simple: latitude-driven temperature gradient
plus per-tile keyed RNG for humidity/fertility/hazard. Coherent biome patches
will be added when ecology balancing actually needs them.

Tiles are immutable in phase 1. When tile mutation arrives it MUST go through
an audited path; do not add a setter here without writing the decision first.
"""

from dataclasses import dataclass
from typing import Iterator

from .rng import keyed_rng

DEFAULT_WIDTH: int = 64
DEFAULT_HEIGHT: int = 64

TRAIT_MIN: int = -10000
TRAIT_MAX: int = 10000
NONNEG_TRAIT_MAX: int = 10000  # for humidity, fertility, terrain_hazard


@dataclass(frozen=True, slots=True)
class Tile:
    humidity: int
    temperature: int
    fertility: int
    terrain_hazard: int
    elevation: int  # integer meters
    traversable: bool


def _clamp(value: int, lo: int, hi: int) -> int:
    if value < lo:
        return lo
    if value > hi:
        return hi
    return value


@dataclass(frozen=True, slots=True)
class Coord:
    """Read-only coordinate. Distinct from EntityHandle. Used for area refs."""
    x: int
    y: int


class TerrainGrid:
    """A bounded 2D grid of tiles. Stored flat for cache friendliness later.

    Out-of-bounds access raises IndexError. Use in_bounds(x, y) for guarded access.
    """
    __slots__ = ("width", "height", "_tiles")

    def __init__(self, width: int, height: int, tiles: list[Tile]) -> None:
        if width <= 0 or height <= 0:
            raise ValueError(f"non-positive grid dims: {width}x{height}")
        if len(tiles) != width * height:
            raise ValueError(
                f"tile count mismatch: expected {width * height}, got {len(tiles)}"
            )
        self.width = width
        self.height = height
        self._tiles: tuple[Tile, ...] = tuple(tiles)

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def tile_at(self, x: int, y: int) -> Tile:
        if not self.in_bounds(x, y):
            raise IndexError(f"tile out of bounds: ({x},{y}) on {self.width}x{self.height}")
        return self._tiles[y * self.width + x]

    def neighbors8(self, x: int, y: int) -> Iterator[tuple[int, int, Tile]]:
        """Yield (nx, ny, tile) for the 8 in-bounds Moore neighbors."""
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                nx, ny = x + dx, y + dy
                if self.in_bounds(nx, ny):
                    yield nx, ny, self._tiles[ny * self.width + nx]

    def traversable_neighbors8(self, x: int, y: int) -> Iterator[tuple[int, int, Tile]]:
        for nx, ny, t in self.neighbors8(x, y):
            if t.traversable:
                yield nx, ny, t

    def iter_tiles(self) -> Iterator[tuple[int, int, Tile]]:
        for y in range(self.height):
            for x in range(self.width):
                yield x, y, self._tiles[y * self.width + x]

    def __len__(self) -> int:
        return len(self._tiles)


def generate_terrain(
    seed: int,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
) -> TerrainGrid:
    """Deterministic terrain generator.

    Phase 1 model: temperature gradient by latitude (y axis, north cold / south
    warm), per-tile keyed RNG for humidity/fertility/hazard/elevation.

    Coherence (smoothed biome patches) is intentionally absent — neighbors are
    independent. Add coherent noise when ecology balance demands it.
    """
    tiles: list[Tile] = []
    # Temperature ranges from -8000 (top, y=0) to +8000 (bottom, y=height-1)
    # with ±2000 per-tile jitter.
    for y in range(height):
        # Linear lerp; integer-only.
        if height > 1:
            base_temp = TRAIT_MIN * 8 // 10 + (TRAIT_MAX - TRAIT_MIN) * 8 // 10 * y // (height - 1)
        else:
            base_temp = 0
        for x in range(width):
            rng = keyed_rng(seed, "terrain.tile", 0, x, y)
            jitter = rng.randint(-2000, 2000)
            temperature = _clamp(base_temp + jitter, TRAIT_MIN, TRAIT_MAX)
            humidity = rng.randint(0, NONNEG_TRAIT_MAX)
            # fertility correlates loosely with mid-temp + mid-high humidity.
            fertility_base = NONNEG_TRAIT_MAX - abs(temperature) // 2
            fertility = _clamp(
                fertility_base * humidity // NONNEG_TRAIT_MAX + rng.randint(-1000, 1000),
                0,
                NONNEG_TRAIT_MAX,
            )
            # Terrain hazard low almost everywhere, occasional spikes (cliffs/mire).
            hazard_roll = rng.randint(0, 100)
            if hazard_roll < 95:
                terrain_hazard = rng.randint(0, 1500)
            else:
                terrain_hazard = rng.randint(7000, 10000)
            elevation = rng.randint(-50, 1500)
            traversable = terrain_hazard < 8000 and elevation < 1300
            tiles.append(
                Tile(
                    humidity=humidity,
                    temperature=temperature,
                    fertility=fertility,
                    terrain_hazard=terrain_hazard,
                    elevation=elevation,
                    traversable=traversable,
                )
            )
    return TerrainGrid(width, height, tiles)
