"""Death and decay.

DeathSystem (RESOLUTION): any creature with Vitality.value <= 0 dies. Emits
the unified `died` event (D020) with cause derived from one of three paths,
checked in priority order:
  1. `PendingFatalWound` present (D072 raid combat) — cause="raid",
     direct_causes=(source_event_id,), actor from the wounded event.
  2. Same-tick `wounded` events target this subject (predation) — cause
     ="predation", direct_causes from those wounded events, actor from
     the most recent.
  3. `Hunger >= HUNGER_MAX` — cause="starved".
  4. Otherwise — cause="wound".
Creates a Corpse entity at the creature's position, destroys the creature.

Single death authority (D072 PASS 2 generalizable rule): EVERY upstream
cause of death funnels through this system. Combat does not call
`DestroyEntity`; it sets `Vitality(0)` + attaches `PendingFatalWound`
and lets DeathSystem do the actual destroy next tick. Lifecycle drift
between parallel pipelines is the failure this avoids — exactly one
`died` event per creature lifecycle.

Causal chain (D034): when same-tick wounded events target this prey, their
event ids are recorded as `direct_causes` of the died event, and the wounded
event's actor (primary attacker) becomes the died event's actor. The same
chain is preserved across the tick boundary by `PendingFatalWound`
(D072 PASS 2 bridge component) — the wounded event id is threaded through
`source_event_id` and read here next tick. The ledger stays walkable:
corpse → death event → wounded event → killer.

D069: payload now carries `was_resident_of` — the site EntityHandle if the
dying creature had `ResidentOf` at death, else None. Captured BEFORE the
destroy mutation commits, since `DestroyEntity` removes all components and
the answer is unrecoverable afterward.

DecaySystem (BOOKKEEPING): each Corpse loses `decay_rate` per tick. When
decay reaches 0, the corpse entity is destroyed and a `SiteMark(kind="corpse_decay")`
entity is created at its position to honor "history leaves physical marks"
(per D014).
"""

from dataclasses import replace
from typing import Iterable

from ..command import (
    Command,
    CreateEntity,
    DestroyEntity,
    EmitEvent,
    LinkedAction,
)
from ..phase import Phase
from ..system import System, SystemContext
from .components import (
    DECAY_MAX,
    HUNGER_MAX,
    Corpse,
    Edible,
    Hunger,
    Position,
    SiteMark,
    SpeciesId,
    SpeciesTraits,
    Vitality,
)
from .metabolism import PendingStarvationDeath
from .raid import PendingFatalWound
from .settlement import ResidentOf
from .settlement_query import was_resident_of

DEATH_KIND: str = "died"
DEFAULT_DECAY_RATE: int = 250
DEFAULT_SITEMARK_STRENGTH: int = 4000
DEFAULT_SITEMARK_DECAY_RATE: int = 10


class DeathSystem(System):
    phase = Phase.RESOLUTION
    reads = frozenset({Vitality, Position, Hunger, SpeciesId, SpeciesTraits, ResidentOf, PendingFatalWound, PendingStarvationDeath})
    writes = frozenset()  # mutations are entity-create/destroy, not component writes
    emits = frozenset({DEATH_KIND})
    consumes = frozenset({"wounded"})

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        # Index this tick's wounded events by subject, for causal chain lookup.
        wounded_by_subject: dict[object, list] = {}
        for ev in ctx.world.ledger.by_tick(ctx.tick):
            if ev.kind != "wounded":
                continue
            for subj in ev.subjects:
                wounded_by_subject.setdefault(subj, []).append(ev)

        out: list[Command] = []
        for handle, vitality in ctx.world.query(Vitality):
            if vitality.value > 0:
                continue
            pos = ctx.world.get_component(handle, Position)
            hunger = ctx.world.get_component(handle, Hunger)
            species_id = ctx.world.get_component(handle, SpeciesId)
            traits = ctx.world.get_component(handle, SpeciesTraits)
            species_label = species_id.name if species_id else "unknown"

            wounded_events = wounded_by_subject.get(handle, [])
            pending = ctx.world.get_component(handle, PendingFatalWound)
            if pending is not None:
                # D072 PASS 2: combat-induced death across tick boundary.
                # `wounded` event was emitted in tick T (REACTION); we run in
                # tick T+1 (RESOLUTION). The bridge component carries the
                # source_event_id so direct_causes stays populated and the
                # D034 chain (corpse → died → wounded → killer) holds.
                cause = "raid"
                wounded_ev = ctx.world.ledger.get(pending.source_event_id)
                actor = wounded_ev.actor if wounded_ev.actor is not None else handle
                direct_causes = (pending.source_event_id,)
            elif wounded_events:
                cause = "predation"
                # Primary attacker per AttackSystem is the wounded event's actor.
                # Use the last (most recent / lethal) wounded event.
                killer = wounded_events[-1].actor
                actor = killer if killer is not None else handle
                direct_causes = tuple(ev.id for ev in wounded_events)
            else:
                pending_starvation = ctx.world.get_component(handle, PendingStarvationDeath)
                if pending_starvation is not None:
                    # D075: starvation causal-chain bridge. The hunger_critical
                    # event id was captured at first-crossing (or spawn-at-max)
                    # and threaded forward; consume it as direct_causes so the
                    # ledger walks corpse → died → hunger_critical.
                    cause = "starved"
                    actor = handle
                    direct_causes = (pending_starvation.source_event_id,)
                elif hunger is not None and hunger.value >= HUNGER_MAX:
                    # Fallback for fixtures / edge cases where the bridge was
                    # never attached (creature spawned with vitality<=0, or
                    # state hand-constructed). Backward compatible with the
                    # pre-D075 behavior.
                    cause = "starved"
                    actor = handle
                    direct_causes = ()
                else:
                    cause = "wound"
                    actor = handle
                    direct_causes = ()

            corpse_components: list[object] = []
            if pos is not None:
                corpse_components.append(pos)
            corpse_components.append(
                Corpse(
                    former_entity=handle,
                    decay=DECAY_MAX,
                    species_label=species_label,
                    killed_at_tick=ctx.tick,
                )
            )
            if traits is not None:
                edible_by = ("scavenger", "carnivore")
                corpse_components.append(
                    Edible(
                        biomass=traits.biomass_at_death,
                        nutrition_per_biomass=10,
                        edible_by=edible_by,
                    )
                )

            # D069: snapshot residency BEFORE DestroyEntity wipes ResidentOf.
            # None for wild creatures, emigrants, anyone without ResidentOf.
            residency_site = was_resident_of(ctx.world, handle)

            payload = {
                "cause": cause,
                "species": species_label,
                "final_vitality": vitality.value,
                "was_resident_of": residency_site,
            }
            if cause == "predation" and actor is not handle:
                payload["killer_id"] = actor.id
            if cause == "raid" and pending is not None:
                # D072: raid_id + attacker_id surface in payload so witness /
                # KillSiteMemory aftermath can match deaths to the raid that
                # caused them. Stored as int (handle.id) for durability —
                # attacker handle may be stale next tick if attacker also died.
                payload["raid_id"] = pending.raid_id
                payload["killer_id"] = pending.attacker_id

            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind=DEATH_KIND,
                        actor=actor,
                        subjects=(handle,),
                        outcome_kind=cause,
                        location=(pos.x, pos.y) if pos else None,
                        direct_causes=direct_causes,
                        payload=payload,
                    ),
                    mutations=(
                        CreateEntity(components=tuple(corpse_components)),
                        DestroyEntity(handle),
                    ),
                )
            )
        return out


class DecaySystem(System):
    phase = Phase.BOOKKEEPING
    reads = frozenset({Corpse, Position})
    writes = frozenset({Corpse})
    emits = frozenset({"decayed"})
    consumes = frozenset()

    def __init__(self, decay_rate: int = DEFAULT_DECAY_RATE,
                 sitemark_strength: int = DEFAULT_SITEMARK_STRENGTH) -> None:
        self.decay_rate = decay_rate
        self.sitemark_strength = sitemark_strength
        # Wired by DecaySystem so the SiteMark created from full corpse decay
        # carries the configured strength.

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        from ..command import UpdateComponent
        out: list[Command] = []
        for handle, corpse in ctx.world.query(Corpse):
            new_decay = corpse.decay - self.decay_rate
            if new_decay > 0:
                out.append(UpdateComponent(handle, replace(corpse, decay=new_decay)))
                continue
            pos = ctx.world.get_component(handle, Position)
            sitemark_components: list[object] = [
                SiteMark(
                    kind="corpse_decay",
                    strength=self.sitemark_strength,
                    created_at_tick=ctx.tick,
                ),
            ]
            if pos is not None:
                sitemark_components.append(pos)
            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="decayed",
                        actor=handle,
                        location=(pos.x, pos.y) if pos else None,
                        payload={"former_species": corpse.species_label},
                    ),
                    mutations=(
                        CreateEntity(components=tuple(sitemark_components)),
                        DestroyEntity(handle),
                    ),
                )
            )
        return out


class SiteMarkDecaySystem(System):
    """Decays SiteMark.strength each tick; destroys the entity at strength<=0.

    Without this, soil enrichment (ForageGrowthSystem reads SiteMarks for a
    regrowth multiplier) is permanent — every kill makes the local area
    forever more fertile. Decay makes enrichment transient: rich on a recent
    kill, baseline after enough time. Default rate ~16 days from full to gone
    at the default strength (4000 / 10 per tick / 24 ticks per day).
    """
    phase = Phase.BOOKKEEPING
    reads = frozenset({SiteMark})
    writes = frozenset({SiteMark})
    emits = frozenset({"sitemark_decayed"})
    consumes = frozenset()

    def __init__(self, decay_rate: int = DEFAULT_SITEMARK_DECAY_RATE) -> None:
        self.decay_rate = decay_rate

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        from ..command import UpdateComponent

        out: list[Command] = []
        for handle, mark in ctx.world.query(SiteMark):
            new_strength = mark.strength - self.decay_rate
            if new_strength > 0:
                out.append(UpdateComponent(handle, replace(mark, strength=new_strength)))
                continue
            pos = ctx.world.get_component(handle, Position)
            location = (pos.x, pos.y) if pos else None
            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="sitemark_decayed",
                        actor=handle,
                        location=location,
                        payload={"kind": mark.kind, "lifespan": ctx.tick - mark.created_at_tick},
                    ),
                    mutations=(DestroyEntity(handle),),
                )
            )
        return out
