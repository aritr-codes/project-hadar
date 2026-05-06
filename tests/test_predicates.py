"""Predicates are pure functions over SpeciesTraits. No species-name strings."""

from hadar.sim import (
    SpeciesTraits,
    is_carnivore,
    is_herbivore,
    is_omnivore,
    is_pack_animal,
    is_scavenger,
    is_solitary,
)
from hadar.sim.predicates import can_eat, is_grazing_herd


def make_traits(**overrides) -> SpeciesTraits:
    base = dict(
        diet="herbivore",
        locomotion="quadruped",
        sociality="herd",
        fear_triggers=(),
        size_class=4,
        metabolic_rate=100,
        starvation_rate=300,
        default_sight_radius=8,
        default_hearing_radius=10,
        biomass_at_death=2000,
    )
    base.update(overrides)
    return SpeciesTraits(**base)


def test_diet_predicates():
    assert is_carnivore(make_traits(diet="carnivore"))
    assert is_herbivore(make_traits(diet="herbivore"))
    assert is_omnivore(make_traits(diet="omnivore"))
    assert is_scavenger(make_traits(diet="scavenger"))
    assert not is_carnivore(make_traits(diet="herbivore"))


def test_sociality_predicates():
    assert is_pack_animal(make_traits(sociality="pack"))
    assert is_solitary(make_traits(sociality="solitary"))
    assert not is_pack_animal(make_traits(sociality="herd"))


def test_grazing_herd_compound():
    assert is_grazing_herd(make_traits(diet="herbivore", sociality="herd"))
    assert not is_grazing_herd(make_traits(diet="carnivore", sociality="herd"))
    assert not is_grazing_herd(make_traits(diet="herbivore", sociality="solitary"))


def test_can_eat_matches_diet_to_edible_by():
    wolf = make_traits(diet="carnivore")
    raven = make_traits(diet="scavenger")
    deer = make_traits(diet="herbivore")
    corpse_eaters = ("scavenger", "carnivore")
    assert can_eat(wolf, corpse_eaters)
    assert can_eat(raven, corpse_eaters)
    assert not can_eat(deer, corpse_eaters)
