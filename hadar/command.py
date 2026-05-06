"""Commands are what a system returns from its run() to describe intended changes.

Within a phase, all systems run on the same phase-start snapshot and return
commands. A commit step applies them in declared system order. This keeps
intra-phase parallelism possible later (systems with disjoint write sets).

Causality model:
- A standalone EmitEvent records an event with no linked mutations.
- A LinkedAction records an event AND the mutations it caused, in one atomic
  commit unit. The event's mutation_refs and each Mutation.event_id are
  set bidirectionally during commit.

Symbolic-handle resolution (D071):
- `CreateEntity` may be tagged with a `key` so subsequent commands in the
  same `LinkedAction` can reference the not-yet-known entity handle via
  `Ref(key)` placed inside any component field or event-payload value.
  Resolution happens at commit, in command order, against a `key_to_handle`
  map built up as keyed CreateEntities commit. Generalizable pipeline
  capability — future systems spawning-and-linking in one atomic batch
  inherit this without a new D-decision (D071 is the first user).

Event-id resolution (D072):
- `EventRef()` sentinel placed inside any component field or event-payload
  value resolves to the int id of the event THIS LinkedAction emits.
  Used when a mutation needs to reference its own emitting event id —
  e.g., `PendingFatalWound(source_event_id=EventRef(), ...)` carrying the
  D034 causal chain across a tick boundary. Mirrors `Ref(key)` mechanically;
  resolves at commit AFTER the event is recorded but BEFORE mutations apply.
  Generalizable pipeline capability — D072 first user.
"""

from dataclasses import dataclass
from typing import Optional, Union

from .entity import EntityHandle


@dataclass(frozen=True, slots=True)
class Ref:
    """Symbolic reference to a `CreateEntity(key=...)` in the same LinkedAction.

    Place inside a component field or event-payload value when you need to
    atomically create an entity AND reference it in the same batch. The
    referenced CreateEntity must appear EARLIER in the LinkedAction's
    mutation list so its handle is known by the time the Ref is resolved.
    Unresolved `Ref` at commit time raises `PhaseError` (caller bug).
    """
    key: str


@dataclass(frozen=True, slots=True)
class EventRef:
    """Symbolic reference to the ledger event THIS LinkedAction emits (D072).

    Resolved at commit time to the int id of the just-emitted event. Use
    when a mutation in the same LinkedAction needs to record the firing
    event's id — e.g., `PendingFatalWound(source_event_id=EventRef(), ...)`
    preserves the D034 causal chain across the wound→death tick boundary.

    No fields. The sentinel itself carries no data; the resolver substitutes
    `ev.id` from the LinkedAction's just-emitted event. Only valid inside
    `LinkedAction.mutations`; placing `EventRef()` outside an emitting
    context will raise `PhaseError` at commit (no event to reference).
    """
    pass


@dataclass(frozen=True, slots=True)
class EmitEvent:
    kind: str
    actor: Optional[EntityHandle] = None
    subjects: tuple[EntityHandle, ...] = ()
    outcome_kind: Optional[str] = None
    location: Optional[tuple[int, int]] = None
    direct_causes: tuple[int, ...] = ()
    enabling_causes: tuple[int, ...] = ()
    intent_ref: Optional[int] = None
    payload: Optional[dict] = None


@dataclass(frozen=True, slots=True)
class AddComponent:
    entity: EntityHandle
    component: object


@dataclass(frozen=True, slots=True)
class UpdateComponent:
    entity: EntityHandle
    component: object


@dataclass(frozen=True, slots=True)
class RemoveComponent:
    entity: EntityHandle
    component_type: type


@dataclass(frozen=True, slots=True)
class CreateEntity:
    """Create a new entity with the given components.

    The handle is unknowable to the system that emits the command. Two ways
    to reference the new entity in the SAME phase:
    (a) Read it back via query in a later phase (next tick or next phase).
    (b) Inside a `LinkedAction`, tag this CreateEntity with `key="<name>"`
        and reference the resulting handle via `Ref("<name>")` placed in
        any component field or event-payload value of LATER commands in
        the same LinkedAction. The scheduler resolves Refs at commit time.
        See D071 in DECISIONS.md for the generalizable pattern.
    """
    components: tuple[object, ...]
    key: Optional[str] = None


@dataclass(frozen=True, slots=True)
class DestroyEntity:
    entity: EntityHandle


MutationCommand = Union[
    AddComponent,
    UpdateComponent,
    RemoveComponent,
    CreateEntity,
    DestroyEntity,
]


@dataclass(frozen=True, slots=True)
class LinkedAction:
    """One event + the mutations it directly caused."""
    event: EmitEvent
    mutations: tuple[MutationCommand, ...] = ()


Command = Union[EmitEvent, MutationCommand, LinkedAction]
