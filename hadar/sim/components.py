"""Creature, corpse, and site-mark components.

All components are frozen dataclasses with slots. Behavior lives in systems.
The component set was locked in D015–D021; do not bundle Vitality/Hunger/Fatigue
into a single Body without re-opening D015.

Range conventions (centi-units, integer):
- Vitality: 0..10000, 0 = dead.
- Hunger: 0..10000, 10000 = starving.
- Fatigue: 0..10000, 10000 = collapse.
- Decay: 0..10000, 10000 = fresh corpse.
"""

from dataclasses import dataclass

from ..entity import EntityHandle

VITAL_MAX: int = 10000
HUNGER_MAX: int = 10000
FATIGUE_MAX: int = 10000
DECAY_MAX: int = 10000


@dataclass(frozen=True, slots=True)
class Position:
    x: int
    y: int


@dataclass(frozen=True, slots=True)
class Vitality:
    value: int


@dataclass(frozen=True, slots=True)
class Hunger:
    value: int


@dataclass(frozen=True, slots=True)
class Fatigue:
    value: int


@dataclass(frozen=True, slots=True)
class Mood:
    fear: int
    aggression: int


@dataclass(frozen=True, slots=True)
class Age:
    ticks_alive: int


@dataclass(frozen=True, slots=True)
class Faction:
    id: str


@dataclass(frozen=True, slots=True)
class SpeciesId:
    name: str


@dataclass(frozen=True, slots=True)
class SpeciesTraits:
    diet: str  # "herbivore" | "carnivore" | "omnivore" | "scavenger"
    locomotion: str  # "quadruped" | "biped" | "winged" | "serpentine"
    sociality: str  # "solitary" | "pack" | "herd"
    fear_triggers: tuple[str, ...]
    size_class: int  # 1..10
    metabolic_rate: int  # hunger units per tick
    starvation_rate: int  # vitality lost per tick at max hunger
    default_sight_radius: int
    default_hearing_radius: int
    biomass_at_death: int  # how much Edible.biomass a corpse spawns with
    attack_damage: int = 0  # vitality damage per successful bite (D033). Herbivore=0.
    # D044 reproduction trait fields. Defaults make a species non-reproductive
    # so existing test fixtures and templates not yet touched stay backwards
    # compatible. Phase-2 templates (deer, wolf) populate these explicitly.
    maturity_age: int = 0
    repro_seasons: tuple[str, ...] = ()
    repro_hunger_max: int = 0  # max Hunger that still permits reproduction
    repro_vitality_min: int = 0  # min Vitality required to reproduce
    repro_recovery_window: int = 0  # ticks until next eligible attempt after birth
    repro_forage_min: int = 0  # herbivore: min nearby Edible biomass for D046 gate
    repro_forage_radius: int = 0  # herbivore: scan radius for forage (Chebyshev)
    repro_feed_window: int = 0  # carnivore: max ticks since last feed for D046 gate
    repro_attempt_prob_pct: int = 0  # 0..100; 0 = species does not reproduce


@dataclass(frozen=True, slots=True)
class Senses:
    sight_radius: int
    hearing_radius: int


@dataclass(frozen=True, slots=True)
class Edible:
    biomass: int
    nutrition_per_biomass: int
    edible_by: tuple[str, ...]
    consume_range: int = 0  # 0 = same-tile only; >0 = adjacent reach (forage may opt in)


@dataclass(frozen=True, slots=True)
class Corpse:
    former_entity: EntityHandle
    decay: int
    species_label: str
    killed_at_tick: int


@dataclass(frozen=True, slots=True)
class SiteMark:
    kind: str  # "corpse_decay" | future kinds
    strength: int  # 0..10000, decays over time externally
    created_at_tick: int


# Aspect vocabulary (D035) — perceptual access mask. The observer knows
# only the parts of an event named in their WitnessRecord.observed_aspects.
ASPECT_EVENT_KIND: str = "EVENT_KIND"
ASPECT_SUBJECT: str = "SUBJECT"
ASPECT_ACTOR_ID: str = "ACTOR_ID"
ASPECT_ACTOR_KIND: str = "ACTOR_KIND"
ASPECT_LOCATION: str = "LOCATION"


@dataclass(frozen=True, slots=True)
class WitnessRecord:
    """A single witness entry. Lives inside WitnessLog, NOT a component itself.

    Per D035: an observer's perception of a ledger event. event_id is an index;
    observed_aspects is the access mask declaring which parts of the event the
    observer perceived. Narration must use only the aspects in the mask;
    dereferencing event_id for fields outside the mask is a D016 violation.
    """
    event_id: int
    observed_at_tick: int
    confidence: int  # 0..10000
    observed_aspects: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WitnessLog:
    """Per-observer collection of WitnessRecords. Bounded capacity (D035 pruning).

    `records` is sorted oldest-first for stable iteration. When pruning fires,
    lowest-confidence records drop first.
    """
    records: tuple[WitnessRecord, ...]


@dataclass(frozen=True, slots=True)
class Predator:
    """Hunting-inhibition memory (D028).

    Eating meat updates last_successful_feed_tick. Predator AI consults
    is_sated(world.tick, predator) before pursuing. NOT a second hunger
    reservoir — physiological hunger lives in the universal Hunger component.
    """
    last_successful_feed_tick: int  # -1 = never fed
    satiation_window_ticks: int  # how many ticks after a feed before hunting again


@dataclass(frozen=True, slots=True)
class ReproductiveState:
    """D045: stored cooldown for reproduction; readiness is derived.

    Updated by SpawnSystem after a successful birth: `next_eligible_tick` is
    set to `world.tick + recovery_window`, `last_birth_tick` records the
    tick of the birth event. Read by `is_reproduction_eligible` (D044) but
    never copied into the ledger — born events carry only `parent_ids`,
    `offspring_id`, `generation_index` (D041 canonical payload).
    """
    next_eligible_tick: int
    recovery_window: int
    last_birth_tick: int | None  # None until first successful birth


@dataclass(frozen=True, slots=True)
class PursuitTarget:
    """Predator's committed prey. Cleared in INTENT when target gone or sated."""
    target_eid: EntityHandle
    set_at_tick: int


@dataclass(frozen=True, slots=True)
class KillRecord:
    """A single kill in a predator's authored memory (D040, D050).

    Schema is hard-capped: this is the minimum needed for kill-site memory
    bias. Payload mirroring is forbidden — if more is needed, dereference
    the ledger event by id (same discipline as WitnessRecord).

    `subject_kind` is the prey's species name at time of death; used for
    future multi-prey predicates (phase 3+) so the design does not silently
    lock in single-species memory.
    """
    event_id: int  # ledger died-event id; dereferenceable for full causal context
    kill_tick: int
    location: tuple[int, int]
    subject_kind: str


@dataclass(frozen=True, slots=True)
class KillSiteMemory:
    """Per-predator authored kill log (D040). NOT a witness store.

    Bounded by max_records (default 16; pruning rule per D049). The actor
    knows what they did; access here is authored, not perceptual — D040's
    explicit rule. Do not apply the WitnessRecord observed_aspects mask.
    """
    records: tuple[KillRecord, ...]


@dataclass(frozen=True, slots=True)
class Forage:
    """Aggregate plant cover at one tile. See D024.

    `season_modifier_winter` is a 0..100 multiplier applied to regrow during
    winter (e.g., 25 = 25% of normal regrowth). Other seasons run at 100.
    Lazy-add humidity/drought modifiers when a pressure system needs them.
    """
    max_biomass: int
    regrow_rate: int  # base biomass added per tick at full fertility, summer
    season_modifier_winter: int


# ----- D074 trade-as-shipment ----------------------------------------------


@dataclass(frozen=True, slots=True)
class Shipment:
    """Cargo-as-world-state (D074). Coord-anchored entity; v1: forage only.

    Active-transit filter: a `Shipment` WITHOUT `StrandedCargo` is in transit;
    a `Shipment` WITH `StrandedCargo` is stranded; absence of `Shipment`
    means delivered or never existed. `ShipmentTransitSystem` and
    `TradeOpportunitySystem` both filter active transit by checking
    `not world.has_component(handle, StrandedCargo)`.

    Endpoint coord-snapshot: `origin_coord` and `destination_coord` are
    captured at dispatch and immutable for the route; future site movement
    does not retarget in-flight shipments.

    `dispatch_event_id` is captured at dispatch via `EventRef()` resolution
    in this component-field; the resolver substitutes the int id of the
    just-emitted `shipment_dispatched` event at LinkedAction commit. Read
    raw at arrival/stranding and passed into `direct_causes` for the
    cross-tick causal walk (mirror of D072's
    `PendingFatalWound.source_event_id`).

    Generalizable rule (D074): "Cross-settlement state lives on dedicated
    entities, not on residents." Shipment is the first formal user.
    """
    origin_site: EntityHandle
    destination_site: EntityHandle
    origin_coord: tuple[int, int]
    destination_coord: tuple[int, int]
    cargo_kind: str
    quantity: int
    dispatched_tick: int
    route_total_ticks: int
    dispatch_event_id: int


@dataclass(frozen=True, slots=True)
class StrandedCargo:
    """Marker added to a Shipment when destination is unreachable at
    arrival check (D074). Reasons exported as STRANDED_REASON_* constants
    in `hadar/sim/trade.py`.

    Marker presence shifts a Shipment from active-transit to stranded.
    Code paths that iterate active shipments MUST filter via
    `not world.has_component(handle, StrandedCargo)`. Stranded shipments
    persist as world state — they accumulate harmlessly until a future
    decay-stranded-cargo or looted-stranded-cargo system consumes them.
    """
    stranded_tick: int
    reason: str
