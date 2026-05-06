"""Reproduction (D043, D044, D045, D046).

D043: birth resolves in RESOLUTION; the `born` ledger event is the same-tick
channel for any future predator-senses-newborn-distress reaction. REACTION
systems consume the event, NOT the newborn entity directly (D003 snapshot
discipline).

D044: trigger is the named predicate `is_reproduction_eligible`, composed of:
maturity, recovery cooldown (D045), body condition (Hunger / Vitality), season
(`clock_at(world.tick)`), local resource gate (D046), and a per-individual
keyed-RNG stagger gate so that a herd does not synchronize births on a single
tick (D023 variation discipline restated for reproduction).

D045: stored cooldown via `ReproductiveState(next_eligible_tick, recovery_window,
last_birth_tick)`. SpawnSystem advances `next_eligible_tick` after every birth.

D046: population control is density-dependent via `local_resource_supports_
reproduction`. Herbivores need adjacent forage biomass; carnivores need a
recent successful feed (Predator.last_successful_feed_tick within window). NO
hardcoded per-species ceiling — carrying capacity emerges.

D041: `born` event canonical payload is `{parent_ids, offspring_id,
generation_index}`. SpawnSystem emits the event with `parent_ids` and
`generation_index` populated; the scheduler patches in `offspring_id` after
the CreateEntity mutation commits and the new handle is known.
"""

from dataclasses import replace
from typing import TYPE_CHECKING, Iterable

from ..clock import clock_at
from ..command import (
    Command,
    CreateEntity,
    EmitEvent,
    LinkedAction,
    UpdateComponent,
)
from ..entity import EntityHandle
from ..phase import Phase
from ..system import System, SystemContext
from .components import (
    Age,
    Edible,
    Fatigue,
    Hunger,
    KillSiteMemory,
    Mood,
    Position,
    Predator,
    ReproductiveState,
    Senses,
    SpeciesId,
    SpeciesTraits,
    Vitality,
)
from .spatial import build_index
from .templates import DEFAULT_SATIATION_WINDOW_TICKS

if TYPE_CHECKING:
    from ..world import World

# Initial Hunger/Vitality of a newborn. Higher hunger than a freshly-spawned
# adult so newborns are immediately ecologically active (must find food, can
# starve), per the D039 "world is not waiting for the player" framing.
NEWBORN_INITIAL_HUNGER: int = 4000
NEWBORN_INITIAL_VITALITY: int = 8000

# D060: maximum number of parent's most-recent KillRecords copied into the
# pup's KillSiteMemory at birth. Bounded so a parent with a saturated memory
# does not flood the pup with stale records that would still pass freshness.
MAX_INHERITED_KILL_RECORDS: int = 4
NEWBORN_INITIAL_FATIGUE: int = 0


def is_reproduction_eligible(world: "World", handle: EntityHandle) -> bool:
    """D044: composed predicate for reproduction eligibility.

    Returns True iff every gate passes. The per-individual stagger is NOT
    part of this predicate — that's a per-tick probabilistic gate applied
    by SpawnSystem.run, kept separate so eligibility is a stable function
    of state rather than a sampled one.
    """
    traits = world.get_component(handle, SpeciesTraits)
    if traits is None or traits.repro_attempt_prob_pct <= 0:
        return False
    repro = world.get_component(handle, ReproductiveState)
    if repro is None:
        return False
    if world.tick < repro.next_eligible_tick:
        return False
    age = world.get_component(handle, Age)
    if age is None or age.ticks_alive < traits.maturity_age:
        return False
    vit = world.get_component(handle, Vitality)
    if vit is None or vit.value <= 0:
        return False
    if vit.value < traits.repro_vitality_min:
        return False
    hunger = world.get_component(handle, Hunger)
    if hunger is None or hunger.value > traits.repro_hunger_max:
        return False
    if traits.repro_seasons:
        season = clock_at(world.tick).season
        if season.value not in traits.repro_seasons:
            return False
    if not local_resource_supports_reproduction(world, handle):
        return False
    return True


def local_resource_supports_reproduction(world: "World", handle: EntityHandle) -> bool:
    """D046: density-dependent local resource gate.

    Herbivore: adjacent Edible biomass within `repro_forage_radius` must reach
    `repro_forage_min`. Sums any tile-resident `Edible` component within the
    radius (forage patches and corpses both count, but corpses are short-lived
    and unlikely to bias herbivore reproduction in practice).

    Carnivore/omnivore: predator must have fed within `repro_feed_window`
    ticks (Predator.last_successful_feed_tick). Predation success is itself
    the gate — a wolf that hasn't eaten doesn't breed.

    Other diets (scavenger, etc.): not eligible in phase 2.
    """
    traits = world.get_component(handle, SpeciesTraits)
    if traits is None:
        return False
    if traits.diet == "herbivore":
        return _herbivore_local_forage_ok(world, handle, traits)
    if traits.diet in ("carnivore", "omnivore"):
        return _carnivore_recent_feed_ok(world, handle, traits)
    return False


def _herbivore_local_forage_ok(
    world: "World", handle: EntityHandle, traits: SpeciesTraits
) -> bool:
    pos = world.get_component(handle, Position)
    if pos is None:
        return False
    radius = traits.repro_forage_radius
    if radius <= 0:
        return False
    index = build_index(world)
    total = 0
    edible_store = world.components.get(Edible, {})
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            cell = index.get((pos.x + dx, pos.y + dy))
            if not cell:
                continue
            for cand in cell:
                edible = edible_store.get(cand)
                if edible is None:
                    continue
                if "herbivore" not in edible.edible_by:
                    continue
                total += edible.biomass
                if total >= traits.repro_forage_min:
                    return True
    return False


def _carnivore_recent_feed_ok(
    world: "World", handle: EntityHandle, traits: SpeciesTraits
) -> bool:
    pred = world.get_component(handle, Predator)
    if pred is None or pred.last_successful_feed_tick < 0:
        return False
    if traits.repro_feed_window <= 0:
        return False
    return world.tick - pred.last_successful_feed_tick <= traits.repro_feed_window


class SpawnSystem(System):
    """RESOLUTION: emit `born` events + create offspring entities (D043).

    Per D044, eligibility is `is_reproduction_eligible(world, parent)` plus a
    per-tick keyed-RNG stagger gate at probability `traits.repro_attempt_prob_pct/100`.
    Eligible parents that pass the stagger emit a single LinkedAction:
      - CreateEntity for the offspring
      - UpdateComponent on the parent advancing ReproductiveState
      - EmitEvent kind="born" with canonical D041 payload (offspring_id is
        patched in by the scheduler post-CreateEntity)

    Phase-2 reproduction is asexual (single parent in `parent_ids`). Mate
    selection is deferred to phase 2.5+ per Codex consult A — paired
    reproduction lands when a behavioral consumer (pack inheritance, mate
    bonds) demands it.
    """
    phase = Phase.RESOLUTION
    reads = frozenset({
        Position,
        SpeciesId,
        SpeciesTraits,
        Age,
        Vitality,
        Hunger,
        ReproductiveState,
        Predator,
        Edible,
        Mood,
        Senses,
        Fatigue,
    })
    writes = frozenset({ReproductiveState})
    emits = frozenset({"born"})
    consumes = frozenset()

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []
        for handle, traits, repro, age, vit, hunger, pos, species_id in ctx.world.query(
            SpeciesTraits, ReproductiveState, Age, Vitality, Hunger, Position, SpeciesId
        ):
            if not is_reproduction_eligible(ctx.world, handle):
                continue
            # Per-individual per-tick stagger (D044). Keyed by tick + entity so
            # the draw is deterministic and order-independent.
            rng = ctx.rng("spawn.attempt", handle)
            if rng.randrange(100) >= traits.repro_attempt_prob_pct:
                continue
            offspring_components = self._build_offspring_components(
                ctx, handle, traits, species_id, pos, rng
            )
            new_repro = replace(
                repro,
                next_eligible_tick=ctx.tick + repro.recovery_window,
                last_birth_tick=ctx.tick,
            )
            generation_index = self._derive_generation_index(ctx.world, handle)
            parent_payload = [(handle.id, handle.generation)]
            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="born",
                        actor=handle,
                        subjects=(handle,),
                        location=(pos.x, pos.y),
                        payload={
                            "parent_ids": parent_payload,
                            "generation_index": generation_index,
                            "species": species_id.name,
                        },
                    ),
                    mutations=(
                        CreateEntity(components=tuple(offspring_components)),
                        UpdateComponent(handle, new_repro),
                    ),
                )
            )
        return out

    @staticmethod
    def _build_offspring_components(
        ctx: SystemContext,
        parent: EntityHandle,
        traits: SpeciesTraits,
        species_id: SpeciesId,
        parent_pos: Position,
        rng,
    ) -> list[object]:
        """Build the component tuple for a newborn.

        Newborn carries the same SpeciesTraits as parent (D018: traits stored
        per-entity), full Vitality but elevated Hunger so it must immediately
        feed (or starve), zero Fatigue, age zero, fresh ReproductiveState
        with cooldown set to maturity_age (so a newborn cannot itself breed
        until it reaches maturity AND any further recovery window passes).
        """
        # Per-individual variation in initial state (D023).
        hunger_jitter = rng.randrange(-200, 201)  # ±2% noise
        vitality_jitter = rng.randrange(-200, 201)
        components: list[object] = [
            parent_pos,
            Vitality(value=max(1, NEWBORN_INITIAL_VITALITY + vitality_jitter)),
            Hunger(value=max(0, NEWBORN_INITIAL_HUNGER + hunger_jitter)),
            Fatigue(value=NEWBORN_INITIAL_FATIGUE),
            SpeciesId(name=species_id.name),
            traits,  # SpeciesTraits is frozen; share the instance per D018
            Senses(traits.default_sight_radius, traits.default_hearing_radius),
            Mood(fear=0, aggression=0),
            Age(ticks_alive=0),
            ReproductiveState(
                # Newborn is eligible no earlier than its own maturity_age
                # plus a stagger offset; this prevents a freshly-spawned
                # cohort from all becoming eligible on the same future tick.
                next_eligible_tick=ctx.tick + traits.maturity_age + rng.randrange(
                    0, max(1, traits.repro_recovery_window)
                ),
                recovery_window=traits.repro_recovery_window,
                last_birth_tick=None,
            ),
        ]
        if traits.diet in ("carnivore", "omnivore"):
            components.append(
                Predator(
                    last_successful_feed_tick=-1,
                    satiation_window_ticks=DEFAULT_SATIATION_WINDOW_TICKS,
                )
            )
        # D060: pup inherits parent's KillSiteMemory at birth (most recent N
        # records). Pack offspring are born informationally pack-aware, not
        # feral. Without this, D058 broadcast and D059 provisioning don't fire
        # for newborns until they hear their first kill — leaving a
        # birth-to-first-kill gap during which the pup starves.
        # Phase 2 inherits up to MAX_INHERITED_KILL_RECORDS most recent records.
        if traits.sociality == "pack" and traits.diet in ("carnivore", "omnivore"):
            parent_memory = ctx.world.get_component(parent, KillSiteMemory)
            if parent_memory is not None and parent_memory.records:
                inherited = parent_memory.records[-MAX_INHERITED_KILL_RECORDS:]
                components.append(KillSiteMemory(records=tuple(inherited)))
        return components

    @staticmethod
    def _derive_generation_index(world: "World", parent: EntityHandle) -> int:
        """D041: generation_index = parent_max + 1, walking born events.

        Founders (parents who themselves have no born event in the ledger)
        have generation_index 0; their offspring are 1; and so on. Phase 2
        does not promote LineageIndex (D047 query-shape threshold not met),
        so this walk is bounded by ledger size — fine at phase-2 scale.
        """
        # Find any born event whose offspring_id matches this parent.
        for ev in world.ledger:
            if ev.kind != "born":
                continue
            if not ev.payload:
                continue
            offspring = ev.payload.get("offspring_id")
            if offspring == (parent.id, parent.generation):
                return int(ev.payload.get("generation_index", 0)) + 1
        return 1  # parent is a founder (gen 0); offspring is gen 1
