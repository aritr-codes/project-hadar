"""Hadar simulation core.

Public surface is intentionally small. Build feature systems in their own
modules; import from here for the foundation primitives.
"""

from . import biome
from .clock import (
    DAYS_PER_MONTH,
    DAYS_PER_YEAR,
    HOURS_PER_DAY,
    MONTHS_PER_YEAR,
    Season,
    WorldClock,
    clock_at,
    is_day,
    season_of,
    ticks_per_day,
    ticks_per_year,
)
from .command import (
    AddComponent,
    Command,
    CreateEntity,
    DestroyEntity,
    EmitEvent,
    LinkedAction,
    RemoveComponent,
    UpdateComponent,
)
from .entity import EntityHandle, EntityRegistry
from .terrain import (
    Coord,
    DEFAULT_HEIGHT,
    DEFAULT_WIDTH,
    NONNEG_TRAIT_MAX,
    TRAIT_MAX,
    TRAIT_MIN,
    TerrainGrid,
    Tile,
    generate_terrain,
)
from .errors import (
    ComponentAlreadyPresentError,
    ComponentMissingError,
    DeterminismError,
    HadarError,
    PhaseError,
    ReactionDepthExceededError,
    StaleEntityError,
    SystemContractError,
    UnknownEntityError,
)
from .ledger import Event, Ledger
from .mutation import Mutation, MutationLog
from .phase import MAX_REACTION_SUBPASSES, PHASE_ORDER, Phase
from .rng import keyed_rng, keyed_uint64
from .serialize import snapshot_bytes, world_hash
from .system import System, SystemContext
from .tick import TickScheduler
from .world import World

__all__ = [
    "AddComponent",
    "Command",
    "CreateEntity",
    "DestroyEntity",
    "EmitEvent",
    "LinkedAction",
    "RemoveComponent",
    "UpdateComponent",
    "EntityHandle",
    "EntityRegistry",
    "ComponentAlreadyPresentError",
    "ComponentMissingError",
    "DeterminismError",
    "HadarError",
    "PhaseError",
    "ReactionDepthExceededError",
    "StaleEntityError",
    "SystemContractError",
    "UnknownEntityError",
    "Event",
    "Ledger",
    "Mutation",
    "MutationLog",
    "MAX_REACTION_SUBPASSES",
    "PHASE_ORDER",
    "Phase",
    "keyed_rng",
    "keyed_uint64",
    "snapshot_bytes",
    "world_hash",
    "System",
    "SystemContext",
    "TickScheduler",
    "World",
    "biome",
    "Coord",
    "DEFAULT_HEIGHT",
    "DEFAULT_WIDTH",
    "NONNEG_TRAIT_MAX",
    "TRAIT_MAX",
    "TRAIT_MIN",
    "TerrainGrid",
    "Tile",
    "generate_terrain",
    "DAYS_PER_MONTH",
    "DAYS_PER_YEAR",
    "HOURS_PER_DAY",
    "MONTHS_PER_YEAR",
    "Season",
    "WorldClock",
    "clock_at",
    "is_day",
    "season_of",
    "ticks_per_day",
    "ticks_per_year",
]
