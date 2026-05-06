"""EatingSystem — one system handles all Edible consumption (D025).

Shared bite math; source-specific depletion:
- Forage: keep entity, biomass set to 0, ForageGrowthSystem regrows it.
- Corpse: remove Edible component when biomass reaches 0; corpse continues
  decaying via DecaySystem until SiteMark stage.
- Live creatures: rejected at the `can_consume` gate. Predation must produce a
  Corpse before its biomass is eatable.

Range default same-tile (per D025). `Edible.consume_range > 0` opts into
adjacent reach. Eaters take one bite per tick.

Events emitted use the unified `kind="ate"` (D029) with rich payload so
predation, witness, and faction-mood can distinguish source types.
"""

from dataclasses import replace
from typing import Iterable

from ..command import (
    Command,
    EmitEvent,
    LinkedAction,
    RemoveComponent,
    UpdateComponent,
)
from ..phase import Phase
from ..system import System, SystemContext
from .components import (
    Corpse,
    Edible,
    Forage,
    Hunger,
    KillSiteMemory,
    Position,
    Predator,
    Senses,
    SpeciesId,
    SpeciesTraits,
    Vitality,
)
from .predicates import is_carnivore
from .settlement import ResidentOf, SettlementIdentity
from .spatial import build_index, can_consume, in_consume_range, neighbors_within

DEFAULT_BITE_SIZE: int = 200
DEFAULT_EAT_THRESHOLD: int = 500

# D055 pack-share-kill: when N≥2 eligible carnivores are within this Chebyshev
# distance of a corpse, EatingSystem distributes one bite to each in a single
# tick. Tight by design — adjacency, not range proximity.
PACK_SHARE_RADIUS: int = 1

# D059 remote pack provisioning: hunger reduction granted to a hungry pack peer
# (same species, sociality=pack, has fresh KillSiteMemory) within feeder's
# hearing_radius when the feeder eats from a corpse this tick. Models pack-level
# food distribution that cannot be expressed via tile-local consumption.
REMOTE_PROVISION_NUTRITION: int = 500


class EatingSystem(System):
    """One system handles all `Edible` consumption.

    D066: skips creatures with `ResidentOf`. Settlement residents are passively
    rationed by `SettlementSubsistenceSystem` — they don't self-feed via
    direct on-tile eating. Without this skip, residents standing on a forage
    patch at the settlement coord would be double-fed (rationed AND eat).
    Emigrants (no `ResidentOf` after D065 departure) eat normally.
    """
    phase = Phase.ACTION
    reads = frozenset(
        {Position, Hunger, Vitality, SpeciesTraits, Edible, Forage, Corpse,
         SpeciesId, Predator, Senses, KillSiteMemory, ResidentOf}
    )
    writes = frozenset({Hunger, Edible, Predator})
    emits = frozenset({"ate", "pack_share_consumed", "pack_provisioned", "forage_extracted"})
    consumes = frozenset()

    def __init__(
        self,
        bite_size: int = DEFAULT_BITE_SIZE,
        eat_threshold: int = DEFAULT_EAT_THRESHOLD,
    ) -> None:
        self.bite_size = bite_size
        self.eat_threshold = eat_threshold

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        index = build_index(ctx.world)
        out: list[Command] = []
        # D067 optimization: skip per-bite forage_extracted emission when no
        # settlement exists in the world. Phase-1 / phase-2 worlds have no
        # settlements → no ForagePressureSystem → events have no consumer.
        # Each grazing bite would otherwise allocate a frozen Event dataclass
        # + canonical payload tuple + ledger index updates. Phase-2 smoke
        # had thousands of such events per seed pre-gate; net deadweight.
        emit_forage_extracted = bool(ctx.world.components.get(SettlementIdentity))
        # D055 pre-pass: pack-share-kill. Scan corpses; for each with N≥2
        # eligible carnivores within PACK_SHARE_RADIUS, emit N "ate" events,
        # deduct N bites from corpse, mark participants so the per-eater
        # main pass below skips them.
        pack_fed: set = set()
        pack_consumed_corpses: set = set()
        out.extend(self._pack_share_pass(ctx, index, pack_fed, pack_consumed_corpses))
        # Pre-existing race fix (pre-D055 too): two co-located eaters can both
        # schedule RemoveComponent(corpse, Edible) when both bite the last of
        # the biomass. RemoveComponent is not idempotent — second commit fails.
        # Track corpses scheduled for Edible removal in this run so the second
        # eater drops the duplicate RemoveComponent.
        edible_removed_this_tick: set = set(pack_consumed_corpses)

        for eater, pos, hunger, vit, traits in ctx.world.query(
            Position, Hunger, Vitality, SpeciesTraits
        ):
            if vit.value <= 0:
                continue
            if hunger.value < self.eat_threshold:
                continue
            if eater in pack_fed:
                continue
            # D066: settlement residents are rationed by SubsistenceSystem.
            if ctx.world.has_component(eater, ResidentOf):
                continue

            target = self._pick_target(
                ctx.world, index, eater, pos, pack_consumed_corpses
            )
            if target is None:
                continue

            edible = ctx.world.get_component(target, Edible)
            target_pos = ctx.world.get_component(target, Position)
            if edible is None or target_pos is None:
                continue

            bite = min(self.bite_size, edible.biomass)
            nutrition_gained = bite * edible.nutrition_per_biomass
            new_biomass = edible.biomass - bite
            new_hunger_value = max(0, hunger.value - nutrition_gained)

            mutations: list[Command] = [
                UpdateComponent(eater, replace(hunger, value=new_hunger_value)),
            ]

            is_forage = ctx.world.has_component(target, Forage)
            is_corpse = ctx.world.has_component(target, Corpse)

            if new_biomass <= 0:
                if is_forage:
                    mutations.append(UpdateComponent(target, replace(edible, biomass=0)))
                elif target not in edible_removed_this_tick:
                    # Corpse or other consumable: drop Edible. The corpse entity
                    # continues to exist and decay until SiteMark stage.
                    mutations.append(RemoveComponent(target, Edible))
                    edible_removed_this_tick.add(target)
                # else: another eater already scheduled the removal this tick.
            else:
                mutations.append(UpdateComponent(target, replace(edible, biomass=new_biomass)))

            # D028: refresh predator hunting-inhibition memory when meat is consumed.
            if is_corpse:
                predator = ctx.world.get_component(eater, Predator)
                if predator is not None:
                    mutations.append(
                        UpdateComponent(
                            eater,
                            replace(predator, last_successful_feed_tick=ctx.tick),
                        )
                    )

            source_kind = "forage" if is_forage else ("corpse" if is_corpse else "unknown")
            outcome = (
                "grazed" if is_forage
                else "scavenged" if is_corpse
                else "ate"
            )
            target_species = self._target_species(ctx.world, target, is_corpse)

            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="ate",
                        actor=eater,
                        subjects=(target,),
                        outcome_kind=outcome,
                        location=(pos.x, pos.y),
                        payload={
                            "source_kind": source_kind,
                            "biomass_consumed": bite,
                            "nutrition_gained": nutrition_gained,
                            "target_species": target_species,
                        },
                    ),
                    mutations=tuple(mutations),
                )
            )
            # D067: per-patch extraction fact for ForagePressureSystem.
            # Mutation is already linked to "ate" above; this is a thin
            # event-only fact pointing at the affected patch. Gated on
            # world having a settlement (else no consumer exists).
            if is_forage and emit_forage_extracted:
                target_pos_xy = (target_pos.x, target_pos.y)
                out.append(EmitEvent(
                    kind="forage_extracted",
                    actor=eater,
                    subjects=(target,),
                    location=target_pos_xy,
                    payload={
                        "amount": bite,
                        "source_kind": "creature",
                    },
                ))
        # D059 remote pack provisioning: scan this-tick corpse-feeders, find
        # eligible pack peers in feeder's hearing radius, emit pack_provisioned
        # event with hunger reduction. Caps each listener at one provision per
        # tick. Determinism via sorted iteration over feeders and listeners.
        out.extend(self._remote_provision_pass(ctx, out))
        return out

    def _remote_provision_pass(
        self,
        ctx: SystemContext,
        out_so_far: list,
    ) -> Iterable[Command]:
        # Collect feeders this tick — actors of any "ate" event with corpse target.
        feeders: dict = {}  # feeder_handle -> feeder_pos
        for cmd in out_so_far:
            if not isinstance(cmd, LinkedAction):
                continue
            ev = cmd.event
            if ev.kind != "ate":
                continue
            payload = dict(ev.payload) if ev.payload else {}
            if payload.get("source_kind") != "corpse":
                continue
            feeders[ev.actor] = ev.location  # already a tuple
        if not feeders:
            return ()
        from .kill_site import DEFAULT_RECENCY_HALF_LIFE

        out: list = []
        provisioned: set = set()
        # Sort feeders by handle for determinism.
        for feeder in sorted(feeders.keys(), key=lambda h: (h.id, h.generation)):
            f_pos = feeders[feeder]
            if f_pos is None:
                continue
            f_traits = ctx.world.get_component(feeder, SpeciesTraits)
            f_species = ctx.world.get_component(feeder, SpeciesId)
            f_senses = ctx.world.get_component(feeder, Senses)
            if f_traits is None or f_species is None or f_senses is None:
                continue
            if f_traits.sociality != "pack":
                continue
            fx, fy = f_pos
            for listener, sid in ctx.world.query(SpeciesId):
                if listener in provisioned or listener in feeders:
                    continue
                if sid.name != f_species.name:
                    continue
                if not ctx.world.entities.is_alive(listener):
                    continue
                if not ctx.world.has_component(listener, Predator):
                    continue
                l_traits = ctx.world.get_component(listener, SpeciesTraits)
                l_pos = ctx.world.get_component(listener, Position)
                l_hunger = ctx.world.get_component(listener, Hunger)
                l_memory = ctx.world.get_component(listener, KillSiteMemory)
                if l_traits is None or l_pos is None or l_hunger is None:
                    continue
                if l_traits.sociality != "pack":
                    continue
                if l_hunger.value < self.eat_threshold:
                    continue
                if l_memory is None or not l_memory.records:
                    continue
                # Fresh memory check: at least one record within recency window.
                if not any(
                    (ctx.tick - r.kill_tick) < DEFAULT_RECENCY_HALF_LIFE
                    for r in l_memory.records
                ):
                    continue
                d = max(abs(l_pos.x - fx), abs(l_pos.y - fy))
                if d > f_senses.hearing_radius:
                    continue
                new_hunger = max(0, l_hunger.value - REMOTE_PROVISION_NUTRITION)
                out.append(
                    LinkedAction(
                        event=EmitEvent(
                            kind="pack_provisioned",
                            actor=feeder,
                            subjects=(listener,),
                            location=(l_pos.x, l_pos.y),
                            payload={
                                "nutrition_gained": REMOTE_PROVISION_NUTRITION,
                                "feeder_id": feeder.id,
                            },
                        ),
                        mutations=(
                            UpdateComponent(listener, replace(l_hunger, value=new_hunger)),
                        ),
                    )
                )
                provisioned.add(listener)
        return out

    def _pick_target(self, world, index, eater, eater_pos: Position, skip: set | None = None):
        """Find the first eligible target reachable from eater_pos.

        Iteration is sorted (build_index sorts cells by handle), so target
        choice is deterministic for the same world state. `skip` excludes
        corpses already consumed by the D055 pack-share pre-pass this tick.
        """
        skip = skip or set()
        # Same-tile candidates first.
        for cand in index.get((eater_pos.x, eater_pos.y), ()):
            if cand == eater or cand in skip:
                continue
            if can_consume(world, eater, cand):
                cand_pos = world.get_component(cand, Position)
                cand_edible = world.get_component(cand, Edible)
                if cand_pos is None or cand_edible is None:
                    continue
                if in_consume_range(eater_pos, cand_pos, cand_edible):
                    return cand
        # Then adjacent candidates whose Edible declares consume_range >= 1.
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                for cand in index.get((eater_pos.x + dx, eater_pos.y + dy), ()):
                    if cand == eater or cand in skip:
                        continue
                    if not can_consume(world, eater, cand):
                        continue
                    cand_edible = world.get_component(cand, Edible)
                    cand_pos = world.get_component(cand, Position)
                    if cand_edible is None or cand_pos is None:
                        continue
                    if in_consume_range(eater_pos, cand_pos, cand_edible):
                        return cand
        return None

    def _pack_share_pass(
        self,
        ctx: SystemContext,
        index: dict,
        pack_fed: set,
        pack_consumed_corpses: set,
    ) -> Iterable[Command]:
        """D055: scan corpses; emit pack-share-kill bundles when N≥2 eligible
        carnivores ring a corpse within PACK_SHARE_RADIUS.

        Determinism: corpses iterated in sorted handle order; pack members
        within each corpse sorted by handle. When biomass < N bites, the
        lowest-handle wolves eat first (one bite each); the rest go without.
        """
        out: list[Command] = []
        # Iterate corpses deterministically by handle.
        corpse_store = ctx.world.components.get(Corpse, {})
        for corpse_handle in sorted(corpse_store.keys(), key=lambda h: (h.id, h.generation)):
            if not ctx.world.entities.is_alive(corpse_handle):
                continue
            edible = ctx.world.get_component(corpse_handle, Edible)
            corpse_pos = ctx.world.get_component(corpse_handle, Position)
            if edible is None or corpse_pos is None or edible.biomass <= 0:
                continue
            # Pack-eligibility: carnivore within radius, hungry, alive, can_consume.
            pack: list = []
            for cand in neighbors_within(
                ctx.world, index, corpse_pos.x, corpse_pos.y, PACK_SHARE_RADIUS
            ):
                if cand == corpse_handle:
                    continue
                if cand in pack_fed:
                    continue
                traits = ctx.world.get_component(cand, SpeciesTraits)
                if traits is None or not is_carnivore(traits):
                    continue
                vit = ctx.world.get_component(cand, Vitality)
                hunger = ctx.world.get_component(cand, Hunger)
                if vit is None or vit.value <= 0:
                    continue
                if hunger is None or hunger.value < self.eat_threshold:
                    continue
                if not can_consume(ctx.world, cand, corpse_handle):
                    continue
                pack.append(cand)
            if len(pack) < 2:
                continue  # solo eater handled by main pass
            pack.sort(key=lambda h: (h.id, h.generation))
            # Cap pack size by available biomass: each member eats one bite.
            max_bites = edible.biomass // self.bite_size
            if edible.biomass % self.bite_size:
                max_bites += 1  # last bite is short, but counts
            participants = pack[: min(len(pack), max_bites)]
            if len(participants) < 2:
                continue  # only one wolf can fit a bite — fall back to solo
            # Emit one ate event per participant, deduct one bite each.
            biomass_left = edible.biomass
            corpse_pos_tuple = (corpse_pos.x, corpse_pos.y)
            target_species = self._target_species(ctx.world, corpse_handle, True)
            corpse_mutations: list[Command] = []
            for member in participants:
                hunger_m = ctx.world.get_component(member, Hunger)
                pos_m = ctx.world.get_component(member, Position)
                bite = min(self.bite_size, biomass_left)
                if bite <= 0:
                    break
                nutrition_gained = bite * edible.nutrition_per_biomass
                new_hunger_value = max(0, hunger_m.value - nutrition_gained)
                m_muts: list[Command] = [
                    UpdateComponent(member, replace(hunger_m, value=new_hunger_value)),
                ]
                pred = ctx.world.get_component(member, Predator)
                if pred is not None:
                    m_muts.append(
                        UpdateComponent(
                            member,
                            replace(pred, last_successful_feed_tick=ctx.tick),
                        )
                    )
                out.append(
                    LinkedAction(
                        event=EmitEvent(
                            kind="ate",
                            actor=member,
                            subjects=(corpse_handle,),
                            outcome_kind="scavenged",
                            location=(pos_m.x, pos_m.y) if pos_m else corpse_pos_tuple,
                            payload={
                                "source_kind": "corpse",
                                "biomass_consumed": bite,
                                "nutrition_gained": nutrition_gained,
                                "target_species": target_species,
                                "pack_size": len(participants),
                            },
                        ),
                        mutations=tuple(m_muts),
                    )
                )
                biomass_left -= bite
                pack_fed.add(member)
            # Single corpse mutation — biomass after total pack consumption.
            if biomass_left <= 0:
                corpse_mutations.append(RemoveComponent(corpse_handle, Edible))
            else:
                corpse_mutations.append(
                    UpdateComponent(corpse_handle, replace(edible, biomass=biomass_left))
                )
            # Wrap corpse mutations in a no-event LinkedAction so they apply
            # in the same tick alongside the per-member ate events. Use a
            # sentinel "pack_share_consumed" event for ledger trace + audit.
            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="pack_share_consumed",
                        actor=participants[0],
                        subjects=(corpse_handle,),
                        outcome_kind="scavenged",
                        location=corpse_pos_tuple,
                        payload={
                            "pack_size": len(participants),
                            "total_biomass_consumed": edible.biomass - biomass_left,
                        },
                    ),
                    mutations=tuple(corpse_mutations),
                )
            )
            pack_consumed_corpses.add(corpse_handle)
        return out

    def _target_species(self, world, target, is_corpse: bool):
        if is_corpse:
            corpse = world.get_component(target, Corpse)
            return corpse.species_label if corpse else None
        species_id = world.get_component(target, SpeciesId)
        return species_id.name if species_id else None
