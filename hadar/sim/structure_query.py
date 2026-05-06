"""D068 named structure-query helpers.

Mirrors the D062 named-helper rule for residents (`settlement_query.py`):
nothing reads `Structure` directly outside this module. Systems that need
"structures of settlement S" call one of these helpers; this keeps the
direct-read leakage closed (the same discipline that protected the
population-as-relation rule from being subverted).

Phase-3 first lock has only granary-typed structures. New kinds (wall,
workshop) will add new helpers here when they ship; existing helpers
stay backward-compatible.
"""

from typing import Iterable

from ..entity import EntityHandle
from ..world import World
from .settlement import (
    GranaryStorage,
    PartOfSettlement,
    Stockpile,
    Structure,
)


def structures_for_settlement(world: World, site: EntityHandle) -> list[EntityHandle]:
    """All Structure entities with `PartOfSettlement(site)`. Iteration is
    sorted by `(handle.id, handle.generation)` for determinism — burn /
    decay / destruction passes that iterate this list will see the same
    order across same-seed runs."""
    out: list[EntityHandle] = []
    for handle, struct in world.query(Structure):
        part = world.get_component(handle, PartOfSettlement)
        if part is None or part.settlement != site:
            continue
        out.append(handle)
    out.sort(key=lambda h: (h.id, h.generation))
    return out


def granaries_for_settlement(world: World, site: EntityHandle) -> list[EntityHandle]:
    """Subset of `structures_for_settlement` filtered to kind=='granary'
    AND status != 'ruined'. Ruined granaries don't contribute capacity
    (their integrity is gone). They still exist as ledger evidence until
    a future cleanup pass removes them."""
    out: list[EntityHandle] = []
    for handle in structures_for_settlement(world, site):
        struct = world.get_component(handle, Structure)
        if struct is None or struct.kind != "granary":
            continue
        if struct.status == "ruined":
            continue
        out.append(handle)
    return out


def structures_by_status(
    world: World, site: EntityHandle, status: str
) -> list[EntityHandle]:
    """Subset of `structures_for_settlement` filtered by `Structure.status`
    (D072 PASS 2).

    Narrative consumers (witness reconstruction, scene description, future
    ruin-decay system) need to find structures in a specific status without
    walking `PartOfSettlement` children directly — same discipline as the
    D062 named-helper rule, extended to the status axis.

    First-lock callers: phase-3 raid-burn aftermath ("ruins of an old
    granary" narrative), future ruin-decay sweep, witness consumers
    asking "what's at this coord?". Iteration is sorted by
    `(handle.id, handle.generation)` (inherited from
    `structures_for_settlement`) for deterministic narrative ordering.
    """
    out: list[EntityHandle] = []
    for handle in structures_for_settlement(world, site):
        struct = world.get_component(handle, Structure)
        if struct is None or struct.status != status:
            continue
        out.append(handle)
    return out


def total_granary_capacity(world: World, site: EntityHandle) -> int:
    """Sum of capacity across non-ruined granaries for this site. 0 if none.

    Phase-3 first lock enforces one-granary-per-settlement at spawn, but
    this helper sums across whatever granaries exist — forward-compatible
    with phase-4 multi-granary work."""
    total = 0
    for granary_handle in granaries_for_settlement(world, site):
        g = world.get_component(granary_handle, GranaryStorage)
        if g is None:
            continue
        total += g.capacity
    return total


def effective_storage_protection(
    world: World, site: EntityHandle
) -> tuple[int, int]:
    """Return `(protected, exposed)` portions of this site's stockpile.

    `protected` = min(stockpile.quantity, total_granary_capacity).
    `exposed`   = max(0, stockpile.quantity - total_granary_capacity).

    No-granary site → `(0, stockpile.quantity)` — backward-compatible with
    pre-D068 StockpileDecaySystem behavior. Site with no Stockpile entity
    → `(0, 0)`.
    """
    capacity = total_granary_capacity(world, site)
    quantity = 0
    for sp_handle, part in world.query(PartOfSettlement):
        if part.settlement != site:
            continue
        sp = world.get_component(sp_handle, Stockpile)
        if sp is None:
            continue
        quantity = sp.quantity
        break
    protected = min(quantity, capacity)
    exposed = max(0, quantity - capacity)
    return protected, exposed
