"""Mutation log: every component write produces a record.

Lets determinism tests assert "same seed -> same mutation sequence", which is
stricter than "same final hash". Also enables answering "why does this entity
have this component?" by walking back through mutations.
"""

from dataclasses import dataclass
from typing import Optional

from .entity import EntityHandle
from .phase import Phase


@dataclass(frozen=True, slots=True)
class Mutation:
    id: int
    tick: int
    phase: Phase
    event_id: Optional[int]
    entity: EntityHandle
    component_type: str
    op: str  # 'add' | 'update' | 'remove' | 'entity_create' | 'entity_destroy'
    new_repr: Optional[str]


class MutationLog:
    def __init__(self) -> None:
        self._records: list[Mutation] = []
        self._next_id: int = 0

    def append(
        self,
        *,
        tick: int,
        phase: Phase,
        event_id: Optional[int],
        entity: EntityHandle,
        component_type: str,
        op: str,
        new_repr: Optional[str],
    ) -> Mutation:
        record = Mutation(
            id=self._next_id,
            tick=tick,
            phase=phase,
            event_id=event_id,
            entity=entity,
            component_type=component_type,
            op=op,
            new_repr=new_repr,
        )
        self._next_id += 1
        self._records.append(record)
        return record

    def __len__(self) -> int:
        return len(self._records)

    def __iter__(self):
        return iter(self._records)

    def all(self) -> list[Mutation]:
        return list(self._records)

    def since(self, mutation_id: int) -> list[Mutation]:
        return [m for m in self._records if m.id >= mutation_id]
