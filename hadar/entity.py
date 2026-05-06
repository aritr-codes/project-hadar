from dataclasses import dataclass, field
from typing import NamedTuple

from .errors import StaleEntityError, UnknownEntityError


class EntityHandle(NamedTuple):
    """Generational handle. id identifies the slot, generation prevents stale-ref reuse.

    Two handles compare equal only if both id and generation match. A handle whose
    generation is older than the registry's current generation for that id is stale
    and resolves to nothing.
    """
    id: int
    generation: int


@dataclass
class EntityRegistry:
    _next_id: int = 0
    _generations: dict[int, int] = field(default_factory=dict)
    _free_slots: list[int] = field(default_factory=list)
    _alive: set[int] = field(default_factory=set)

    def create(self) -> EntityHandle:
        if self._free_slots:
            slot = self._free_slots.pop()
            gen = self._generations[slot] + 1
            self._generations[slot] = gen
        else:
            slot = self._next_id
            self._next_id += 1
            gen = 0
            self._generations[slot] = gen
        self._alive.add(slot)
        return EntityHandle(slot, gen)

    def destroy(self, handle: EntityHandle) -> None:
        self._validate(handle)
        self._alive.discard(handle.id)
        self._free_slots.append(handle.id)

    def is_alive(self, handle: EntityHandle) -> bool:
        if handle.id not in self._generations:
            return False
        if self._generations[handle.id] != handle.generation:
            return False
        return handle.id in self._alive

    def _validate(self, handle: EntityHandle) -> None:
        if handle.id not in self._generations:
            raise UnknownEntityError(f"entity {handle} never existed")
        current = self._generations[handle.id]
        if current != handle.generation:
            raise StaleEntityError(
                f"entity handle {handle} is stale; current generation is {current}"
            )

    def alive_handles(self) -> list[EntityHandle]:
        """Deterministic ordered list of currently alive handles, sorted by id."""
        return [EntityHandle(eid, self._generations[eid]) for eid in sorted(self._alive)]

    def __len__(self) -> int:
        return len(self._alive)
