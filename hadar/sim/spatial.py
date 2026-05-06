"""Spatial index helpers (D026).

Phase-boundary cached: TickScheduler invalidates `SpatialIndex` at the start
of every phase, so within a phase all systems share one rebuild. Cache lives
in `world.resources[SpatialIndex]` and is registered as a `PhaseCache`. Not
serialized into the snapshot hash — derivation is canonical from
world.components + world.entities, so determinism is preserved.

`can_consume` is the eligibility predicate for EatingSystem (D025): live prey
without an explicit consumable state are rejected even if they have Edible.
"""

from typing import TYPE_CHECKING, Iterable

from ..entity import EntityHandle
from .components import Corpse, Edible, Forage, Position, SpeciesTraits, Vitality
from .predicates import can_eat

if TYPE_CHECKING:
    from ..world import World


class SpatialIndex:
    """Coord → handle list cache, lazily rebuilt on first read after invalidation.

    The TickScheduler invalidates this at every phase boundary; the first call
    to `build_index` in a phase rebuilds, subsequent calls reuse. Tests that
    mutate world.components directly (no scheduler) get a fresh rebuild on
    their first build_index call because cache starts None.
    """

    __slots__ = ("_cache",)

    def __init__(self) -> None:
        self._cache: dict[tuple[int, int], list[EntityHandle]] | None = None

    def invalidate(self) -> None:
        self._cache = None

    def get(self, world: "World") -> dict[tuple[int, int], list[EntityHandle]]:
        if self._cache is None:
            self._cache = _rebuild_spatial(world)
        return self._cache


def _rebuild_spatial(world: "World") -> dict[tuple[int, int], list[EntityHandle]]:
    idx: dict[tuple[int, int], list[EntityHandle]] = {}
    store = world.components.get(Position, {})
    for handle, pos in store.items():
        if not world.entities.is_alive(handle):
            continue
        idx.setdefault((pos.x, pos.y), []).append(handle)
    for cell in idx.values():
        cell.sort(key=lambda h: (h.id, h.generation))
    return idx


def build_index(world: "World") -> dict[tuple[int, int], list[EntityHandle]]:
    """Group every alive Position-bearing entity by (x,y).

    Returned lists are sorted by (id, generation) for deterministic iteration.
    Phase-cached via `SpatialIndex`; first call after a phase boundary rebuilds.
    """
    si = world.resources.get(SpatialIndex)
    if si is None:
        si = SpatialIndex()
        world.set_resource(si)
        world.register_phase_cache(si)
    return si.get(world)


def entities_at(world: "World", x: int, y: int) -> list[EntityHandle]:
    """Convenience for one-off lookups. For loops, use build_index once."""
    cell: list[EntityHandle] = []
    store = world.components.get(Position, {})
    for handle, pos in store.items():
        if pos.x != x or pos.y != y:
            continue
        if not world.entities.is_alive(handle):
            continue
        cell.append(handle)
    cell.sort(key=lambda h: (h.id, h.generation))
    return cell


def is_consumable_source(world: "World", target: EntityHandle) -> bool:
    """A target is a legal eating source iff it carries Forage OR Corpse.

    Live creatures with Edible somehow attached are NOT consumable here (D025).
    Predation must produce a Corpse before its biomass can be eaten.
    """
    if not world.entities.is_alive(target):
        return False
    if world.get_component(target, Edible) is None:
        return False
    return world.has_component(target, Forage) or world.has_component(target, Corpse)


def can_consume(world: "World", eater: EntityHandle, target: EntityHandle) -> bool:
    if eater == target:
        return False
    if not is_consumable_source(world, target):
        return False
    edible = world.get_component(target, Edible)
    if edible is None or edible.biomass <= 0:
        return False
    eater_traits = world.get_component(eater, SpeciesTraits)
    if eater_traits is None:
        return False
    return can_eat(eater_traits, edible.edible_by)


def in_consume_range(eater_pos: Position, target_pos: Position, edible: Edible) -> bool:
    """Same-tile by default; Edible.consume_range>0 allows adjacent reach."""
    dx = abs(eater_pos.x - target_pos.x)
    dy = abs(eater_pos.y - target_pos.y)
    if edible.consume_range <= 0:
        return dx == 0 and dy == 0
    return dx <= edible.consume_range and dy <= edible.consume_range


def neighbors_within(
    world: "World",
    index: dict[tuple[int, int], list[EntityHandle]],
    x: int,
    y: int,
    radius: int,
) -> Iterable[EntityHandle]:
    """Yield entities within Chebyshev distance `radius` of (x,y), sorted."""
    if radius < 0:
        return
    found: list[EntityHandle] = []
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            cell = index.get((x + dx, y + dy))
            if cell:
                found.extend(cell)
    found.sort(key=lambda h: (h.id, h.generation))
    yield from found


def any_eligible_food_at_tile(
    world: "World",
    eater: EntityHandle,
    eater_pos: Position,
    index: dict[tuple[int, int], list[EntityHandle]] | None = None,
) -> bool:
    """True iff there is an eligible Edible source on the same tile as the eater.

    Used by WanderSystem and PredatorSystem to defer to EatingSystem (D032).
    Both decisions are made against the same phase-start snapshot, so the
    sequencing is correct without cross-system coordination.
    """
    if index is None:
        index = build_index(world)
    cell = index.get((eater_pos.x, eater_pos.y), ())
    for cand in cell:
        if cand == eater:
            continue
        if can_consume(world, eater, cand):
            return True
    return False


def is_being_pursued_at_tile(
    world: "World",
    prey: EntityHandle,
    prey_pos: Position,
    index: dict[tuple[int, int], list[EntityHandle]] | None = None,
    *,
    freeze_radius: int = 1,
) -> bool:
    """True iff some entity within Chebyshev distance `freeze_radius` of prey
    has `prey` as its PursuitTarget.

    Used by WanderSystem to freeze prey under direct predator attack — without
    this, prey wanders one tile per tick and predators with similar movement
    speed cannot catch up. Default radius=1 freezes prey when a pursuer is
    adjacent (deer freezing in headlights). radius=0 restricts to same-tile.
    Phase 2 with witness/fear may model flight properly; phase 1 freezes.
    """
    from .components import PursuitTarget

    if index is None:
        index = build_index(world)
    for dy in range(-freeze_radius, freeze_radius + 1):
        for dx in range(-freeze_radius, freeze_radius + 1):
            cell = index.get((prey_pos.x + dx, prey_pos.y + dy), ())
            for cand in cell:
                if cand == prey:
                    continue
                pt = world.get_component(cand, PursuitTarget)
                if pt is not None and pt.target_eid == prey:
                    return True
    return False
