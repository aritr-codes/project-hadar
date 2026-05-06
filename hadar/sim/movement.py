"""Wander: terrain-aware random walk.

Phase: ACTION. Each living creature picks a random traversable 8-neighbor and
moves there, paying a fixed Fatigue cost. No-move (chose to stay) is a valid
option. Moves are gated by the TerrainGrid resource.

Per D019: future predator-prey systems read perception via Senses; movement
itself does not need perception — wandering is undirected.
"""

from dataclasses import replace
from typing import Iterable

from ..command import Command, EmitEvent, LinkedAction, UpdateComponent
from ..phase import Phase
from ..system import System, SystemContext
from ..terrain import TerrainGrid
from .components import (
    FATIGUE_MAX,
    Fatigue,
    Position,
    PursuitTarget,
    SpeciesTraits,
    Vitality,
)
from .settlement import ResidentOf

DEFAULT_FATIGUE_COST_PER_STEP: int = 60


class WanderSystem(System):
    """Random walk for creatures with no other call on their movement.

    Skips creatures with a `PursuitTarget` (PursuitMovementSystem handles them)
    and creatures standing on a tile with eligible Edible food (EatingSystem
    handles them). Both decisions are made against the same phase-start
    snapshot as the systems they defer to (D003), so the sequencing is correct
    without cross-system mid-phase coordination.

    D066: also skips creatures with `ResidentOf`. Settlement residents are
    stationary by design — settlement subsistence rations to them, they don't
    self-feed via wandering. Emigrants (had `ResidentOf`, now removed by D065
    departure) and non-residents wander normally.
    """
    phase = Phase.ACTION
    reads = frozenset({Position, Vitality, Fatigue, SpeciesTraits, PursuitTarget, ResidentOf})
    writes = frozenset({Position, Fatigue})
    emits = frozenset({"moved"})
    consumes = frozenset()

    def __init__(self, fatigue_cost: int = DEFAULT_FATIGUE_COST_PER_STEP) -> None:
        self.fatigue_cost = fatigue_cost

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        from .spatial import (
            any_eligible_food_at_tile,
            build_index,
            is_being_pursued_at_tile,
        )

        terrain: TerrainGrid | None = ctx.world.get_resource(TerrainGrid)
        if terrain is None:
            return ()
        index = build_index(ctx.world)
        out: list[Command] = []
        for handle, pos, vitality, fatigue, _traits in ctx.world.query(
            Position, Vitality, Fatigue, SpeciesTraits
        ):
            if vitality.value <= 0:
                continue
            if fatigue.value >= FATIGUE_MAX:
                continue
            # Skip pursuers (PursuitMovementSystem handles them).
            if ctx.world.has_component(handle, PursuitTarget):
                continue
            # D066: settlement residents are stationary; settlement rations to them.
            if ctx.world.has_component(handle, ResidentOf):
                continue
            # Skip if standing on eligible food (let EatingSystem handle).
            if any_eligible_food_at_tile(ctx.world, handle, pos, index):
                continue
            # Skip if a predator on this tile is targeting me (phase-1 "frozen
            # under attack"; phase 2 will model flight via witness/fear).
            if is_being_pursued_at_tile(ctx.world, handle, pos, index):
                continue
            options = list(terrain.traversable_neighbors8(pos.x, pos.y))
            options.append((pos.x, pos.y, None))  # staying still is allowed
            rng = ctx.rng("wander", "step", handle)
            choice = rng.choice(options)
            nx, ny, _tile = choice
            if nx == pos.x and ny == pos.y:
                continue
            new_pos = replace(pos, x=nx, y=ny)
            new_fatigue = replace(fatigue, value=min(FATIGUE_MAX, fatigue.value + self.fatigue_cost))
            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="moved",
                        actor=handle,
                        location=(nx, ny),
                        payload={"from_x": pos.x, "from_y": pos.y, "to_x": nx, "to_y": ny},
                    ),
                    mutations=(
                        UpdateComponent(handle, new_pos),
                        UpdateComponent(handle, new_fatigue),
                    ),
                )
            )
        return out
