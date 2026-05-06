"""Components are frozen dataclasses with slots, per D015–D021."""

import pytest

from hadar.sim import (
    Age,
    Corpse,
    Edible,
    Faction,
    Fatigue,
    Hunger,
    Mood,
    Position,
    Senses,
    SiteMark,
    SpeciesId,
    SpeciesTraits,
    Vitality,
)
from hadar.sim.components import (
    DECAY_MAX,
    FATIGUE_MAX,
    HUNGER_MAX,
    VITAL_MAX,
)
from hadar.entity import EntityHandle


COMPONENTS = [
    Vitality(value=10000),
    Hunger(value=0),
    Fatigue(value=0),
    Mood(fear=0, aggression=0),
    Age(ticks_alive=0),
    Faction(id="bandits"),
    SpeciesId(name="wolf"),
    SpeciesTraits(
        diet="carnivore",
        locomotion="quadruped",
        sociality="pack",
        fear_triggers=("fire",),
        size_class=3,
        metabolic_rate=100,
        starvation_rate=350,
        default_sight_radius=10,
        default_hearing_radius=12,
        biomass_at_death=2500,
    ),
    Senses(sight_radius=10, hearing_radius=12),
    Position(x=0, y=0),
    Edible(biomass=1000, nutrition_per_biomass=10, edible_by=("scavenger",)),
    Corpse(former_entity=EntityHandle(0, 0), decay=10000, species_label="wolf", killed_at_tick=0),
    SiteMark(kind="corpse_decay", strength=4000, created_at_tick=0),
]


@pytest.mark.parametrize("component", COMPONENTS)
def test_components_frozen(component):
    """Frozen dataclasses must reject attribute assignment."""
    field_names = type(component).__dataclass_fields__.keys()
    name = next(iter(field_names))
    with pytest.raises((AttributeError, TypeError)):
        setattr(component, name, getattr(component, name))


@pytest.mark.parametrize("component", COMPONENTS)
def test_components_use_slots(component):
    """Slots prevent stray attributes and reduce memory."""
    cls = type(component)
    assert "__slots__" in cls.__dict__, f"{cls.__qualname__} has no __slots__"


def test_constants_have_expected_scale():
    assert VITAL_MAX == 10000
    assert HUNGER_MAX == 10000
    assert FATIGUE_MAX == 10000
    assert DECAY_MAX == 10000


def test_species_traits_required_fields():
    traits = SpeciesTraits(
        diet="herbivore",
        locomotion="quadruped",
        sociality="herd",
        fear_triggers=(),
        size_class=4,
        metabolic_rate=120,
        starvation_rate=400,
        default_sight_radius=8,
        default_hearing_radius=10,
        biomass_at_death=4000,
    )
    assert traits.diet == "herbivore"
    assert traits.fear_triggers == ()
