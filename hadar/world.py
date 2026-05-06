"""World — single shared state.

Holds the entity registry, all component stores, the causal ledger, the
mutation log, the master seed, and the current tick. Systems do not mutate
the world directly; the tick scheduler applies their commands.
"""

from typing import Any, Protocol

from . import query as _query
from .entity import EntityHandle, EntityRegistry
from .ledger import Ledger
from .mutation import MutationLog


class PhaseCache(Protocol):
    """A cache invalidated at every phase boundary by the TickScheduler.

    Phase caches are derived state (spatial index, component-type-bucket
    lookups, etc.). They are NOT serialized into the snapshot hash; their
    contents must be deterministically rebuildable from world.components +
    world.entities. Live behavior reading a non-canonical cache risks
    same-seed divergence — see D026.
    """
    def invalidate(self) -> None: ...


class World:
    __slots__ = (
        "master_seed",
        "tick",
        "entities",
        "components",
        "resources",
        "ledger",
        "mutations",
        "_phase_caches",
    )

    def __init__(self, master_seed: int) -> None:
        self.master_seed: int = master_seed
        self.tick: int = 0
        self.entities: EntityRegistry = EntityRegistry()
        self.components: dict[type, dict[EntityHandle, Any]] = {}
        self.resources: dict[type, Any] = {}
        self.ledger: Ledger = Ledger()
        self.mutations: MutationLog = MutationLog()
        self._phase_caches: list[PhaseCache] = []

    def register_phase_cache(self, cache: PhaseCache) -> None:
        self._phase_caches.append(cache)

    def invalidate_phase_caches(self) -> None:
        for c in self._phase_caches:
            c.invalidate()

    def query(self, *types: type):
        return _query.query(self, *types)

    def get_component(self, entity: EntityHandle, component_type: type):
        return _query.get_component(self, entity, component_type)

    def has_component(self, entity: EntityHandle, component_type: type) -> bool:
        return _query.has_component(self, entity, component_type)

    def set_resource(self, resource: Any) -> None:
        """Resources are singleton state (clock, weather, etc.). Keyed by concrete type."""
        self.resources[type(resource)] = resource

    def get_resource(self, resource_type: type):
        return self.resources.get(resource_type)
