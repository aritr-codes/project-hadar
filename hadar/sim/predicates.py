"""Named predicates over SpeciesTraits.

Per D018: systems read traits via predicates; never `species_id.name == "wolf"`.
Add predicates here as content rules need them. Pure functions: traits in, bool out.
"""

from .components import SpeciesTraits


def is_carnivore(t: SpeciesTraits) -> bool:
    return t.diet == "carnivore"


def is_herbivore(t: SpeciesTraits) -> bool:
    return t.diet == "herbivore"


def is_omnivore(t: SpeciesTraits) -> bool:
    return t.diet == "omnivore"


def is_scavenger(t: SpeciesTraits) -> bool:
    return t.diet == "scavenger"


def is_pack_animal(t: SpeciesTraits) -> bool:
    return t.sociality == "pack"


def is_solitary(t: SpeciesTraits) -> bool:
    return t.sociality == "solitary"


def is_grazing_herd(t: SpeciesTraits) -> bool:
    return t.sociality == "herd" and t.diet == "herbivore"


def can_eat(eater: SpeciesTraits, edible_by: tuple[str, ...]) -> bool:
    """Match eater diet against an Edible.edible_by tuple."""
    return eater.diet in edible_by
