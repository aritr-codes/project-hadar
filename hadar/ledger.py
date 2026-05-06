"""Causal DAG ledger.

Every event has direct_causes and enabling_causes (separate lists), an optional
intent_ref distinct from outcome, and mutation_refs pointing at world-state
changes that materialized from this event. Aftermath that persists in the
world is stored as components, not in event payload.
"""

from dataclasses import dataclass, field
from typing import Optional

from .entity import EntityHandle
from .phase import Phase


@dataclass(frozen=True, slots=True)
class Event:
    id: int
    tick: int
    phase: Phase
    actor: Optional[EntityHandle]
    subjects: tuple[EntityHandle, ...]
    kind: str
    location: Optional[tuple[int, int]]
    direct_causes: tuple[int, ...]
    enabling_causes: tuple[int, ...]
    intent_ref: Optional[int]
    outcome_kind: str
    payload: tuple[tuple[str, object], ...]  # canonical sorted key-value pairs
    mutation_refs: tuple[int, ...]


class Ledger:
    def __init__(self) -> None:
        self._events: list[Event] = []
        self._next_id: int = 0
        self._by_kind: dict[str, list[int]] = {}
        self._by_tick: dict[int, list[int]] = {}

    def emit(
        self,
        *,
        tick: int,
        phase: Phase,
        actor: Optional[EntityHandle],
        kind: str,
        outcome_kind: str | None = None,
        subjects: tuple[EntityHandle, ...] = (),
        location: Optional[tuple[int, int]] = None,
        direct_causes: tuple[int, ...] = (),
        enabling_causes: tuple[int, ...] = (),
        intent_ref: Optional[int] = None,
        payload: dict | None = None,
        mutation_refs: tuple[int, ...] = (),
    ) -> Event:
        canon_payload: tuple[tuple[str, object], ...] = (
            tuple(sorted((payload or {}).items())) if payload else ()
        )
        event = Event(
            id=self._next_id,
            tick=tick,
            phase=phase,
            actor=actor,
            subjects=subjects,
            kind=kind,
            location=location,
            direct_causes=direct_causes,
            enabling_causes=enabling_causes,
            intent_ref=intent_ref,
            outcome_kind=outcome_kind or kind,
            payload=canon_payload,
            mutation_refs=mutation_refs,
        )
        self._next_id += 1
        self._events.append(event)
        self._by_kind.setdefault(kind, []).append(event.id)
        self._by_tick.setdefault(tick, []).append(event.id)
        return event

    def get(self, event_id: int) -> Event:
        return self._events[event_id]

    def by_kind(self, kind: str) -> list[Event]:
        return [self._events[i] for i in self._by_kind.get(kind, ())]

    def by_tick(self, tick: int) -> list[Event]:
        return [self._events[i] for i in self._by_tick.get(tick, ())]

    def causal_ancestors(self, event_id: int) -> set[int]:
        """All ancestor event_ids reachable via direct_causes."""
        seen: set[int] = set()
        stack = [event_id]
        while stack:
            current = stack.pop()
            ev = self._events[current]
            for cause in ev.direct_causes:
                if cause not in seen:
                    seen.add(cause)
                    stack.append(cause)
        return seen

    def __len__(self) -> int:
        return len(self._events)

    def __iter__(self):
        return iter(self._events)

    def all(self) -> list[Event]:
        return list(self._events)
