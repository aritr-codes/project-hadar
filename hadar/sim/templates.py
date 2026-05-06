"""Species templates and creature spawn helpers.

Templates are convenience defaults; per D018 traits remain stored per-entity.
`spawn_creature` is for world initialization (before tick 0). Runtime spawns
should go through a scheduler-driven system that emits CreateEntity commands.
"""

from typing import Optional

from ..entity import EntityHandle
from ..world import World
from .components import (
    Age,
    Fatigue,
    Hunger,
    Mood,
    Position,
    Predator,
    ReproductiveState,
    Senses,
    SpeciesId,
    SpeciesTraits,
    Vitality,
)

DEFAULT_SATIATION_WINDOW_TICKS: int = 120  # ~5 days at 1 tick/hour

# D054: physiological override on the satiation gate. Even within the satiation
# window, a predator whose Hunger has climbed at or above this threshold is
# treated as unsated — memory yields to physiology when survival is at stake.
# Set at 0.7 × HUNGER_MAX. Smoke test calls if 0.7 is wrong; the constant is
# intentionally findable so phase-3 designers can reason about it without
# reading predicate code.
SATED_OVERRIDE_THRESHOLD: int = 7000

# D044/D046 phase-2 reproduction fields. Tunable starting numbers; smoke tests
# adjust if the resulting birth rate fails the D039 exit criterion.
SPECIES_TEMPLATES: dict[str, SpeciesTraits] = {
    "deer": SpeciesTraits(
        diet="herbivore",
        locomotion="quadruped",
        sociality="herd",
        fear_triggers=("loud_sound", "predator"),
        size_class=4,
        metabolic_rate=120,
        starvation_rate=400,
        default_sight_radius=8,
        default_hearing_radius=10,
        biomass_at_death=4000,
        attack_damage=0,
        maturity_age=720,  # ~30 days at 1 tick/hour
        repro_seasons=("spring",),
        repro_hunger_max=4000,
        repro_vitality_min=6000,
        repro_recovery_window=720,  # one fawn per ~30 days
        repro_forage_min=400,  # local biomass within radius required
        repro_forage_radius=4,
        repro_attempt_prob_pct=5,  # ~1/20 ticks when eligible; spreads across season
    ),
    "wolf": SpeciesTraits(
        diet="carnivore",
        locomotion="quadruped",
        sociality="pack",
        fear_triggers=("fire",),
        size_class=3,
        metabolic_rate=60,
        starvation_rate=350,
        default_sight_radius=14,
        default_hearing_radius=12,
        biomass_at_death=2500,
        attack_damage=4500,
        maturity_age=1440,  # ~60 days
        repro_seasons=("spring", "winter"),  # late-winter denning + spring
        repro_hunger_max=5000,
        repro_vitality_min=5000,
        repro_recovery_window=1440,  # one litter per ~60 days
        repro_feed_window=200,  # must have fed within ~8 days
        repro_attempt_prob_pct=5,
    ),
    "raven": SpeciesTraits(
        diet="scavenger",
        locomotion="winged",
        sociality="solitary",
        fear_triggers=("predator",),
        size_class=1,
        metabolic_rate=80,
        starvation_rate=300,
        default_sight_radius=14,
        default_hearing_radius=8,
        biomass_at_death=200,
        attack_damage=200,
        # No reproduction in phase 2; population doesn't churn enough to matter.
    ),
    "bear": SpeciesTraits(
        diet="omnivore",
        locomotion="quadruped",
        sociality="solitary",
        fear_triggers=("fire",),
        size_class=7,
        metabolic_rate=160,
        starvation_rate=300,
        default_sight_radius=9,
        default_hearing_radius=11,
        biomass_at_death=8000,
        attack_damage=7000,
    ),
    # Phase-3 entry (D062). `human` is the resident species for the first
    # settlement build. Diet is omnivore but in the entry test residents do
    # NOT eat directly — the SettlementSubsistenceSystem rations to them.
    # Reproduction fields stay zero in phase-3 entry; population dynamics
    # are food-driven (via stockpile rationing) before they're birth-driven.
    "human": SpeciesTraits(
        diet="omnivore",
        locomotion="biped",
        sociality="herd",
        fear_triggers=("predator", "fire"),
        size_class=4,
        metabolic_rate=200,
        starvation_rate=400,
        default_sight_radius=10,
        default_hearing_radius=8,
        biomass_at_death=3000,
        attack_damage=1000,
        maturity_age=2880,  # ~120 days at 1 tick/hour
    ),
}


def spawn_creature(
    world: World,
    species: str,
    position: Position,
    *,
    initial_vitality: int = 10000,
    initial_hunger: int = 0,
    initial_fatigue: int = 0,
    initial_age: int = 0,
    fear: int = 0,
    aggression: int = 0,
    senses: Optional[Senses] = None,
    traits_override: Optional[SpeciesTraits] = None,
    as_predator: Optional[bool] = None,
    satiation_window_ticks: int = DEFAULT_SATIATION_WINDOW_TICKS,
    initial_repro_offset: Optional[int] = None,
) -> EntityHandle:
    """Stage a creature directly into world component stores.

    Use only at world initialization (before tick 0). Bypasses the mutation log
    by design — initial state is not a mutation.

    `as_predator` defaults to True for carnivore/omnivore diets and False
    otherwise. Override explicitly to differ.

    `initial_repro_offset` (D045): if the species has reproduction traits set
    (`repro_attempt_prob_pct > 0` and `repro_recovery_window > 0`), the spawned
    creature gets a `ReproductiveState` with `next_eligible_tick = offset`.
    Defaults to 0 (eligible immediately, subject to other gates). World init
    should pass varied offsets per creature (D023) so an entire founding herd
    is not all reproductive on the same tick.
    """
    traits = traits_override or SPECIES_TEMPLATES.get(species)
    if traits is None:
        raise KeyError(f"unknown species template: {species!r}")

    handle = world.entities.create()
    components: dict[type, object] = {
        Position: position,
        Vitality: Vitality(value=initial_vitality),
        Hunger: Hunger(value=initial_hunger),
        Fatigue: Fatigue(value=initial_fatigue),
        SpeciesId: SpeciesId(name=species),
        SpeciesTraits: traits,
        Senses: senses or Senses(traits.default_sight_radius, traits.default_hearing_radius),
        Mood: Mood(fear=fear, aggression=aggression),
        Age: Age(ticks_alive=initial_age),
    }
    if as_predator is None:
        as_predator = traits.diet in ("carnivore", "omnivore")
    if as_predator:
        components[Predator] = Predator(
            last_successful_feed_tick=-1,
            satiation_window_ticks=satiation_window_ticks,
        )
    if traits.repro_attempt_prob_pct > 0 and traits.repro_recovery_window > 0:
        offset = 0 if initial_repro_offset is None else initial_repro_offset
        components[ReproductiveState] = ReproductiveState(
            next_eligible_tick=offset,
            recovery_window=traits.repro_recovery_window,
            last_birth_tick=None,
        )
    for ctype, comp in components.items():
        world.components.setdefault(ctype, {})[handle] = comp
    return handle


def is_sated(
    current_tick: int,
    predator: Predator,
    hunger: Hunger | None = None,
) -> bool:
    """D028 + D054: sated by memory AND not physiologically starving.

    Returns True only if the predator both (a) fed within `satiation_window_ticks`
    ticks ago AND (b) has Hunger below `SATED_OVERRIDE_THRESHOLD`. If hunger is
    None or omitted (legacy callers), the physiological override is skipped and
    the function reduces to the D028 memory-only behavior — but new callers
    SHOULD pass hunger so the override can fire.
    """
    if predator.last_successful_feed_tick < 0:
        return False
    if current_tick - predator.last_successful_feed_tick >= predator.satiation_window_ticks:
        return False
    if hunger is not None and hunger.value >= SATED_OVERRIDE_THRESHOLD:
        return False
    return True
