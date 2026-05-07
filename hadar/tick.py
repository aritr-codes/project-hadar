"""Tick scheduler.

Each tick advances through PHASE_ORDER. Within a phase, all registered systems
run on the same phase-start snapshot, return commands, and a commit applies
them in declared system-registration order. The REACTION phase loops up to
MAX_REACTION_SUBPASSES, exiting early if no commands are emitted.

This is the only module allowed to mutate world state.
"""

from dataclasses import replace as dc_replace
from typing import TYPE_CHECKING

from .command import (
    AddComponent,
    Command,
    CreateEntity,
    DestroyEntity,
    EmitEvent,
    EventRef,
    LinkedAction,
    Ref,
    RemoveComponent,
    UpdateComponent,
)
from .component import canonical_dict
from .errors import (
    ComponentAlreadyPresentError,
    ComponentMissingError,
    PhaseError,
    SystemContractError,
    UnknownEntityError,
)
from .ledger import Event
from .phase import MAX_REACTION_SUBPASSES, PHASE_ORDER, Phase
from .system import System, SystemContext

if TYPE_CHECKING:
    from .world import World


class TickScheduler:
    def __init__(self, world: "World") -> None:
        self.world = world
        self._systems_by_phase: dict[Phase, list[System]] = {p: [] for p in Phase}
        self._registered_names: set[str] = set()

    def register(self, system: System) -> None:
        system.validate_contract()
        # Generic cross-system registration hook (D083 amendment v3-3).
        # Subclasses (e.g. TestimonySystem) override `validate_registration`
        # to enforce singleton / mutual-exclusion / cross-system rules.
        # Default is a no-op so existing systems continue to register
        # without changes. Iterates a flattened snapshot of currently-
        # registered systems across all phases.
        existing = [
            s for phase_systems in self._systems_by_phase.values()
            for s in phase_systems
        ]
        system.validate_registration(existing)
        if not system.name:
            system.name = type(system).__qualname__
        if system.name in self._registered_names:
            raise SystemContractError(f"system name collision: {system.name}")
        self._registered_names.add(system.name)
        self._systems_by_phase[system.phase].append(system)

    def step(self) -> None:
        """Advance the world by one tick."""
        for phase in PHASE_ORDER:
            if phase is Phase.REACTION:
                self._run_reaction_phase()
            else:
                self._run_phase(phase, subpass=0)
        self.world.tick += 1

    def _run_phase(self, phase: Phase, subpass: int) -> int:
        """Run all systems in a phase. Return total commands emitted."""
        systems = self._systems_by_phase[phase]
        if not systems:
            return 0
        # Phase boundary: previous phase's commits may have invalidated derived
        # caches (D026). Drop them so the first cache read in this phase rebuilds
        # from current world state.
        self.world.invalidate_phase_caches()
        snapshots: list[tuple[System, list[Command]]] = []
        for sys in systems:
            ctx = SystemContext(self.world, self.world.tick, phase, subpass)
            cmds = list(sys.run(ctx))
            self._validate_emits(sys, cmds)
            snapshots.append((sys, cmds))
        total = 0
        for sys, cmds in snapshots:
            self._commit(cmds, phase)
            total += len(cmds)
        return total

    def _run_reaction_phase(self) -> None:
        """Run REACTION subpasses up to MAX_REACTION_SUBPASSES.

        Per D042: if the cap is reached without the loop quieting, emit a
        `reaction_cap_hit` ledger event with the contributors of the final
        subpass. Does NOT raise — observability over fail-fast.
        """
        systems = self._systems_by_phase[Phase.REACTION]
        if not systems:
            return
        last_emit_count = 0
        last_contributors: tuple[str, ...] = ()
        for subpass in range(MAX_REACTION_SUBPASSES):
            self.world.invalidate_phase_caches()
            snapshots: list[tuple[System, list[Command]]] = []
            for sys in systems:
                ctx = SystemContext(self.world, self.world.tick, Phase.REACTION, subpass)
                cmds = list(sys.run(ctx))
                self._validate_emits(sys, cmds)
                snapshots.append((sys, cmds))
            contributors: list[str] = []
            emitted = 0
            for sys, cmds in snapshots:
                self._commit(cmds, Phase.REACTION)
                if cmds:
                    contributors.append(sys.name)
                    emitted += len(cmds)
            last_emit_count = emitted
            last_contributors = tuple(contributors)
            if emitted == 0:
                return
        self.world.ledger.emit(
            tick=self.world.tick,
            phase=Phase.REACTION,
            actor=None,
            kind="reaction_cap_hit",
            payload={
                "final_subpass_count": MAX_REACTION_SUBPASSES,
                "last_emit_count": last_emit_count,
                "by_system": last_contributors,
            },
        )

    def _validate_emits(self, sys: System, commands: list[Command]) -> None:
        if not sys.emits:
            return
        for cmd in commands:
            event = cmd.event if isinstance(cmd, LinkedAction) else (cmd if isinstance(cmd, EmitEvent) else None)
            if event is None:
                continue
            if event.kind not in sys.emits:
                raise SystemContractError(
                    f"system {sys.name} emitted undeclared event kind {event.kind!r}; "
                    f"declared emits: {sorted(sys.emits)}"
                )

    def _commit(self, commands: list[Command], phase: Phase) -> None:
        for cmd in commands:
            if isinstance(cmd, EmitEvent):
                self._emit_event(cmd, phase, ())
            elif isinstance(cmd, LinkedAction):
                ev = self._emit_event(cmd.event, phase, ())
                mut_ids: list[int] = []
                created_handles: list = []
                # D071: build a key-to-handle map as keyed CreateEntity
                # commands commit; resolve Refs in subsequent mutations
                # and the event payload against this map.
                # D072: EventRef() in any mutation/payload field resolves
                # to ev.id (the just-emitted event). Resolver dispatches
                # on sentinel type; no-op for components/payloads with
                # neither Ref nor EventRef.
                key_to_handle: dict[str, "EntityHandle"] = {}
                for m in cmd.mutations:
                    m_resolved = _resolve_command_refs(m, key_to_handle, ev.id)
                    mid, created = self._apply_mutation(m_resolved, phase, event_id=ev.id)
                    mut_ids.append(mid)
                    if created is not None:
                        created_handles.append(created)
                        if isinstance(m_resolved, CreateEntity) and m_resolved.key:
                            key_to_handle[m_resolved.key] = created
                if mut_ids:
                    new_ev = dc_replace(ev, mutation_refs=tuple(mut_ids))
                    # D071: payload Ref resolution. Must happen BEFORE the
                    # D041 born-event patch, since both write the payload
                    # field — born logic should see resolved Refs.
                    # D072: payload EventRef resolution piggybacks here
                    # (same walker, same phase position).
                    if ev.payload:
                        new_payload = _resolve_payload_refs(ev.payload, key_to_handle, ev.id)
                        if new_payload is not ev.payload:
                            new_ev = dc_replace(new_ev, payload=new_payload)
                    # D041: born events carry offspring_id in payload. The new
                    # entity handle is unknowable until CreateEntity commits, so
                    # the scheduler patches the payload here. SpawnSystem emits
                    # the event with offspring_id absent or placeholder; this
                    # block fills it from the first CreateEntity in mutations.
                    if ev.kind == "born" and created_handles:
                        offspring = created_handles[0]
                        payload = dict(new_ev.payload or {})
                        payload["offspring_id"] = (offspring.id, offspring.generation)
                        new_ev = dc_replace(new_ev, payload=payload)
                    self.world.ledger._events[ev.id] = new_ev
            elif isinstance(cmd, (AddComponent, UpdateComponent, RemoveComponent, CreateEntity, DestroyEntity)):
                self._apply_mutation(cmd, phase, event_id=None)
            else:
                raise PhaseError(f"unknown command type: {type(cmd).__name__}")

    def _emit_event(self, cmd: EmitEvent, phase: Phase, mutation_refs: tuple[int, ...]) -> Event:
        return self.world.ledger.emit(
            tick=self.world.tick,
            phase=phase,
            actor=cmd.actor,
            kind=cmd.kind,
            outcome_kind=cmd.outcome_kind,
            subjects=cmd.subjects,
            location=cmd.location,
            direct_causes=cmd.direct_causes,
            enabling_causes=cmd.enabling_causes,
            intent_ref=cmd.intent_ref,
            payload=cmd.payload,
            mutation_refs=mutation_refs,
        )

    def _apply_mutation(self, cmd: Command, phase: Phase, event_id: int | None):
        """Apply one mutation command. Return (mut_id, created_handle | None).

        `created_handle` is the new entity for CreateEntity, None otherwise.
        Used by _commit to patch the offspring_id of `born` events (D041).
        """
        world = self.world

        if isinstance(cmd, AddComponent):
            ctype = type(cmd.component)
            if not world.entities.is_alive(cmd.entity):
                raise UnknownEntityError(f"AddComponent on dead/unknown entity {cmd.entity}")
            store = world.components.setdefault(ctype, {})
            if cmd.entity in store:
                raise ComponentAlreadyPresentError(
                    f"{ctype.__qualname__} already present on {cmd.entity}"
                )
            store[cmd.entity] = cmd.component
            mid = world.mutations.append(
                tick=world.tick, phase=phase, event_id=event_id,
                entity=cmd.entity, component_type=ctype.__qualname__,
                op="add", new_repr=_canon_repr(cmd.component),
            ).id
            return mid, None

        if isinstance(cmd, UpdateComponent):
            ctype = type(cmd.component)
            if not world.entities.is_alive(cmd.entity):
                raise UnknownEntityError(f"UpdateComponent on dead/unknown entity {cmd.entity}")
            store = world.components.get(ctype)
            if store is None or cmd.entity not in store:
                raise ComponentMissingError(
                    f"UpdateComponent: {ctype.__qualname__} not on {cmd.entity}"
                )
            store[cmd.entity] = cmd.component
            mid = world.mutations.append(
                tick=world.tick, phase=phase, event_id=event_id,
                entity=cmd.entity, component_type=ctype.__qualname__,
                op="update", new_repr=_canon_repr(cmd.component),
            ).id
            return mid, None

        if isinstance(cmd, RemoveComponent):
            store = world.components.get(cmd.component_type)
            if store is None or cmd.entity not in store:
                raise ComponentMissingError(
                    f"RemoveComponent: {cmd.component_type.__qualname__} not on {cmd.entity}"
                )
            del store[cmd.entity]
            mid = world.mutations.append(
                tick=world.tick, phase=phase, event_id=event_id,
                entity=cmd.entity, component_type=cmd.component_type.__qualname__,
                op="remove", new_repr=None,
            ).id
            return mid, None

        if isinstance(cmd, CreateEntity):
            handle = world.entities.create()
            mid = world.mutations.append(
                tick=world.tick, phase=phase, event_id=event_id,
                entity=handle, component_type="<entity>",
                op="entity_create", new_repr=None,
            ).id
            for comp in cmd.components:
                ctype = type(comp)
                store = world.components.setdefault(ctype, {})
                store[handle] = comp
                world.mutations.append(
                    tick=world.tick, phase=phase, event_id=event_id,
                    entity=handle, component_type=ctype.__qualname__,
                    op="add", new_repr=_canon_repr(comp),
                )
            return mid, handle

        if isinstance(cmd, DestroyEntity):
            if not world.entities.is_alive(cmd.entity):
                raise UnknownEntityError(f"DestroyEntity on dead/unknown entity {cmd.entity}")
            for ctype, store in list(world.components.items()):
                if cmd.entity in store:
                    del store[cmd.entity]
                    world.mutations.append(
                        tick=world.tick, phase=phase, event_id=event_id,
                        entity=cmd.entity, component_type=ctype.__qualname__,
                        op="remove", new_repr=None,
                    )
            world.entities.destroy(cmd.entity)
            mid = world.mutations.append(
                tick=world.tick, phase=phase, event_id=event_id,
                entity=cmd.entity, component_type="<entity>",
                op="entity_destroy", new_repr=None,
            ).id
            return mid, None

        raise PhaseError(f"_apply_mutation: not a mutation command: {type(cmd).__name__}")


def _canon_repr(component: object) -> str:
    """Canonical string form of a component for the mutation log.

    Sorted-key dict-of-fields, no whitespace. Sufficient for replay diffs and
    snapshot hashing without full JSON cost on every write.
    """
    d = canonical_dict(component)
    return repr(sorted(d.items()))


# ----- D071/D072: symbolic-handle resolution in LinkedAction --------------
#
# Walks dataclass fields of components and dict values of event payloads to
# substitute sentinel placeholders with their resolved values:
# - `Ref(key)` -> EntityHandle from same-LinkedAction `CreateEntity(key=...)`
#   commit (D071).
# - `EventRef()` -> int id of the event THIS LinkedAction emits (D072).
#
# Resolution happens in command order during a LinkedAction commit. Each
# keyed CreateEntity adds its handle to `key_to_handle` AFTER it commits;
# subsequent commands resolve their Refs against the accumulated map.
# `event_id` is constant for the whole LinkedAction — set when the event
# is recorded, before any mutation applies — so EventRef resolves uniformly.
#
# An unresolved Ref at substitution time raises PhaseError (caller bug:
# Ref used before its keyed CreateEntity, or wrong key string).
#
# Reuse-safe across ALL component types because resolution is field-driven
# and no-op for components that hold neither sentinel. Future systems
# spawning-and-linking or wiring-event-id-back-into-mutations in one atomic
# batch get this behavior for free.


def _resolve_entity_ref(entity, key_to_handle: dict):
    if isinstance(entity, Ref):
        if entity.key not in key_to_handle:
            raise PhaseError(
                f"Unresolved Ref({entity.key!r}) on entity field; key never created"
            )
        return key_to_handle[entity.key]
    return entity


def _resolve_component_refs(component, key_to_handle: dict, event_id: int | None = None):
    """Substitute top-level Ref / EventRef instances in component fields.
    Returns a new component if any substitution happened, else the original.
    `event_id` is required when the component may contain `EventRef()`; pass
    None only for legacy callers with no LinkedAction context."""
    import dataclasses as _dc
    if not _dc.is_dataclass(component):
        return component
    substitutions: dict = {}
    for f in _dc.fields(component):
        v = getattr(component, f.name)
        if isinstance(v, Ref):
            if v.key not in key_to_handle:
                raise PhaseError(
                    f"Unresolved Ref({v.key!r}) in "
                    f"{type(component).__qualname__}.{f.name}"
                )
            substitutions[f.name] = key_to_handle[v.key]
        elif isinstance(v, EventRef):
            if event_id is None:
                raise PhaseError(
                    f"EventRef() in {type(component).__qualname__}.{f.name} "
                    f"requires emitting event context (no LinkedAction event)"
                )
            substitutions[f.name] = event_id
    if not substitutions:
        return component
    return _dc.replace(component, **substitutions)


def _resolve_command_refs(cmd, key_to_handle: dict, event_id: int | None = None):
    """Return a copy of cmd with Refs / EventRefs in component fields and
    entity targets resolved. No-op if no sentinels are present (return
    original)."""
    if isinstance(cmd, AddComponent):
        new_entity = _resolve_entity_ref(cmd.entity, key_to_handle)
        new_comp = _resolve_component_refs(cmd.component, key_to_handle, event_id)
        if new_entity is cmd.entity and new_comp is cmd.component:
            return cmd
        return AddComponent(entity=new_entity, component=new_comp)
    if isinstance(cmd, UpdateComponent):
        new_entity = _resolve_entity_ref(cmd.entity, key_to_handle)
        new_comp = _resolve_component_refs(cmd.component, key_to_handle, event_id)
        if new_entity is cmd.entity and new_comp is cmd.component:
            return cmd
        return UpdateComponent(entity=new_entity, component=new_comp)
    if isinstance(cmd, RemoveComponent):
        new_entity = _resolve_entity_ref(cmd.entity, key_to_handle)
        if new_entity is cmd.entity:
            return cmd
        return RemoveComponent(entity=new_entity, component_type=cmd.component_type)
    if isinstance(cmd, CreateEntity):
        # CreateEntity components may themselves contain Refs to EARLIER
        # keyed CreateEntity siblings (D071), or EventRef to the firing
        # event id (D072). Resolution order = command order.
        new_components = tuple(
            _resolve_component_refs(c, key_to_handle, event_id)
            for c in cmd.components
        )
        if all(nc is c for nc, c in zip(new_components, cmd.components)):
            return cmd
        return CreateEntity(components=new_components, key=cmd.key)
    if isinstance(cmd, DestroyEntity):
        new_entity = _resolve_entity_ref(cmd.entity, key_to_handle)
        if new_entity is cmd.entity:
            return cmd
        return DestroyEntity(entity=new_entity)
    return cmd


def _payload_needs_resolution(payload, key_to_handle: dict) -> bool:
    """Fast-path early-exit check: does this payload contain a Ref or
    EventRef sentinel that needs resolution?

    Hot path — called once per LinkedAction commit. Avoids allocating a
    new tuple/dict when the payload is sentinel-free (the common case).
    Returns False fast if `key_to_handle` is empty AND no EventRef appears
    in payload values; in that case there's nothing to substitute.

    When `key_to_handle` is non-empty, callers always need to walk
    (a Ref might be present), so we short-circuit True without scanning.
    """
    if key_to_handle:
        return True
    if isinstance(payload, dict):
        for v in payload.values():
            if isinstance(v, EventRef):
                return True
        return False
    for kv in payload:
        if isinstance(kv[1], EventRef):
            return True
    return False


def _resolve_payload_refs(payload, key_to_handle: dict, event_id: int | None = None):
    """Substitute Ref / EventRef values in an Event payload. Returns a new
    payload of the same shape if any substitution happened, else the original.

    Event.payload is canonicalized by the ledger as a tuple of sorted
    `(key, value)` pairs, but the in-flight payload during commit may
    still be a dict if the call site bypasses the canonical form.
    Handle both shapes — tuple-of-pairs returns a new tuple-of-pairs;
    dict returns a new dict.
    """
    if not payload:
        return payload
    if not _payload_needs_resolution(payload, key_to_handle):
        return payload

    def _resolved(k, v):
        if isinstance(v, Ref):
            if v.key not in key_to_handle:
                raise PhaseError(
                    f"Unresolved Ref({v.key!r}) in event payload key {k!r}"
                )
            return key_to_handle[v.key]
        if isinstance(v, EventRef):
            if event_id is None:
                raise PhaseError(
                    f"EventRef() in event payload key {k!r} requires emitting "
                    f"event context (no LinkedAction event)"
                )
            return event_id
        return v

    if isinstance(payload, dict):
        out: dict | None = None
        for k, v in payload.items():
            new_v = _resolved(k, v)
            if new_v is not v:
                if out is None:
                    out = dict(payload)
                out[k] = new_v
        return out if out is not None else payload
    # Canonical tuple-of-(key, value)-pairs form.
    new_items: list | None = None
    for i, kv in enumerate(payload):
        k, v = kv
        new_v = _resolved(k, v)
        if new_v is not v:
            if new_items is None:
                new_items = list(payload)
            new_items[i] = (k, new_v)
    return tuple(new_items) if new_items is not None else payload
