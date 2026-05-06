"""Canonical world snapshot + SHA-256 hash.

The hash is the determinism contract: for the same master_seed and the same
sequence of system runs, world_hash(world) at any tick T must be identical
across runs, machines, and Python versions (within reason — we only support
CPython 3.11+).
"""

import hashlib
import json
from typing import TYPE_CHECKING, Any

from .component import canonical_dict
from .entity import EntityHandle

if TYPE_CHECKING:
    from .world import World


def _default(obj: Any) -> Any:
    if isinstance(obj, EntityHandle):
        return [obj.id, obj.generation]
    if isinstance(obj, tuple):
        return list(obj)
    if isinstance(obj, frozenset):
        return sorted(obj)
    raise TypeError(f"non-canonical type in snapshot: {type(obj).__name__}={obj!r}")


def _dump(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_default).encode("utf-8")


def snapshot_bytes(world: "World") -> bytes:
    parts: list[bytes] = []

    parts.append(_dump({"tick": world.tick, "seed": world.master_seed}))

    parts.append(b"--components--")
    for ctype in sorted(world.components.keys(), key=lambda t: t.__qualname__):
        store = world.components[ctype]
        for handle in sorted(store.keys(), key=lambda h: (h.id, h.generation)):
            comp = store[handle]
            parts.append(_dump({
                "ct": ctype.__qualname__,
                "e": [handle.id, handle.generation],
                "c": canonical_dict(comp),
            }))

    parts.append(b"--ledger--")
    for ev in world.ledger.all():
        parts.append(_dump({
            "id": ev.id,
            "tick": ev.tick,
            "phase": ev.phase.value,
            "actor": [ev.actor.id, ev.actor.generation] if ev.actor else None,
            "subjects": [[s.id, s.generation] for s in ev.subjects],
            "kind": ev.kind,
            "location": list(ev.location) if ev.location else None,
            "dc": list(ev.direct_causes),
            "ec": list(ev.enabling_causes),
            "ir": ev.intent_ref,
            "ok": ev.outcome_kind,
            "p": dict(ev.payload),
            "mr": list(ev.mutation_refs),
        }))

    parts.append(b"--mutations--")
    for m in world.mutations:
        parts.append(_dump({
            "id": m.id,
            "tick": m.tick,
            "phase": m.phase.value,
            "ev": m.event_id,
            "e": [m.entity.id, m.entity.generation],
            "ct": m.component_type,
            "op": m.op,
            "nr": m.new_repr,
        }))

    return b"\n".join(parts)


def world_hash(world: "World") -> str:
    return hashlib.sha256(snapshot_bytes(world)).hexdigest()
