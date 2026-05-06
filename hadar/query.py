"""Central query API. All component access goes through here.

Iteration is deterministic: entities sorted by (id, generation). Query results
are intersections of component-type stores. Stale or destroyed entities never
appear — registry liveness is checked.
"""

from typing import TYPE_CHECKING, Iterator

from .entity import EntityHandle

if TYPE_CHECKING:
    from .world import World


def query(world: "World", *types: type) -> Iterator[tuple]:
    """Yield (entity, comp1, comp2, ...) for every alive entity that has all listed types.

    Order is stable: entities iterated in sorted-id order. Generation is checked
    against the registry; mismatches (which should not happen normally) are
    skipped silently because the registry is the source of truth on liveness.
    """
    if not types:
        for handle in world.entities.alive_handles():
            yield (handle,)
        return

    stores = [world.components.get(t, {}) for t in types]
    smallest = min(range(len(stores)), key=lambda i: len(stores[i]))
    pivot = stores[smallest]

    candidates = sorted(pivot.keys(), key=lambda h: (h.id, h.generation))
    alive = world.entities

    for handle in candidates:
        if not alive.is_alive(handle):
            continue
        comps = []
        ok = True
        for store in stores:
            comp = store.get(handle)
            if comp is None:
                ok = False
                break
            comps.append(comp)
        if ok:
            yield (handle, *comps)


def get_component(world: "World", entity: EntityHandle, component_type: type):
    """Return the component of given type for the entity, or None if absent."""
    if not world.entities.is_alive(entity):
        return None
    store = world.components.get(component_type)
    if store is None:
        return None
    return store.get(entity)


def has_component(world: "World", entity: EntityHandle, component_type: type) -> bool:
    return get_component(world, entity, component_type) is not None
