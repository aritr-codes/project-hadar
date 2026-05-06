"""Named perception predicates (D027).

All perception decisions in predator and witness systems route through these
functions. Phase 1 implementations are simple (sight-radius bounded, alive-only,
diet-mismatch); phase 2 will refine to LOS, sound, smell, weather, darkness
without changing the call sites.
"""

from typing import TYPE_CHECKING

from ..entity import EntityHandle
from .components import Position, Senses, SpeciesTraits, Vitality

if TYPE_CHECKING:
    from ..world import World


def can_perceive(world: "World", observer: EntityHandle, target: EntityHandle) -> bool:
    """True iff observer can sense target right now.

    Phase 1: Chebyshev distance within `Senses.sight_radius`. Both must be alive
    Position-bearing entities. No LOS, no sound, no darkness, no weather.
    """
    if observer == target:
        return False
    if not world.entities.is_alive(observer):
        return False
    if not world.entities.is_alive(target):
        return False
    senses = world.get_component(observer, Senses)
    obs_pos = world.get_component(observer, Position)
    tgt_pos = world.get_component(target, Position)
    if senses is None or obs_pos is None or tgt_pos is None:
        return False
    dx = abs(obs_pos.x - tgt_pos.x)
    dy = abs(obs_pos.y - tgt_pos.y)
    return max(dx, dy) <= senses.sight_radius


def is_prey_candidate(
    world: "World", predator: EntityHandle, target: EntityHandle
) -> bool:
    """True iff predator may legally hunt target.

    Phase 1 rules:
    - target must be alive (Vitality > 0).
    - predator's diet must be carnivore or omnivore.
    - same-diet creatures are not prey (wolf does not hunt wolf).
    Phase 2 will add: faction, pack, threat profile, desperation, cannibalism.
    Do NOT bake any of these directly into predator AI; refine here.
    """
    if predator == target:
        return False
    if not world.entities.is_alive(target):
        return False
    target_vit = world.get_component(target, Vitality)
    if target_vit is None or target_vit.value <= 0:
        return False
    pred_traits = world.get_component(predator, SpeciesTraits)
    target_traits = world.get_component(target, SpeciesTraits)
    if pred_traits is None or target_traits is None:
        return False
    if pred_traits.diet not in ("carnivore", "omnivore"):
        return False
    if pred_traits.diet == target_traits.diet:
        return False
    return True
