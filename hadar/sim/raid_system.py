"""D072 raid systems: initiation (ACTION), combat (REACTION subpass 0),
return (BOOKKEEPING).

Phase ordering (D072 PASS 1 lock, sealed; PASS 2 mortality lock):

    ACTION (RaidInitiationSystem)
      - Scan OCCUPIED settlement pairs (A, B) where `is_hostile(A, B)`.
      - Eligible raiders of A: ResidentOf(A) + alive + NOT Emigrating
        + NOT already RaidParticipant + within Chebyshev-RAID_RANGE of B.
      - If cohort >= MIN_RAID_COHORT and target B is OCCUPIED, fire ONE
        raid via a single LinkedAction:
            CreateEntity(key="cohort", components=(RaidCohort(...),))
          + per raider:
              RemoveComponent(ResidentOf)
              AddComponent(RaidParticipant(cohort=Ref("cohort"), role="raider"))
        emit `raid_initiated` with cohort id resolved via Ref in payload.

    RESOLUTION
      - Existing membership-settling runs UNCHANGED.

    REACTION (CombatSystem, subpass 0 only — no cascade for first lock)
      - For each RaidCohort with stage="initiated":
          - Defenders selected FRESH from POST-RESOLUTION membership:
            ResidentOf(target) + alive + NOT Emigrating + within
            Chebyshev-DEFENDER_RANGE of target site Position. Sorted by
            (id, generation) for deterministic pairing.
          - Pair raiders to defenders deterministically (each raider →
            lowest-id reachable defender within Chebyshev-RAID_RANGE).
          - Per pairing LinkedAction:
              EmitEvent(kind="wounded", actor=raider, subjects=(defender,))
              UpdateComponent(defender, Vitality(0))
              AddComponent(defender, PendingFatalWound(EventRef(),
                  raid_id=cohort.id, attacker_id=raider.id, inflicted_tick=T))
              AddComponent(defender, RaidParticipant(cohort=cohort, role="defender"))
                  — only on first wound per defender (idempotency: lapse-7).
          - Structure-burn: pick one intact granary at target reachable
            from any raider (Chebyshev-RAID_RANGE); UpdateComponent
            (Structure(integrity=0, status="ruined")) + emit
            `structure_destroyed` event.
          - UpdateComponent(cohort, RaidCohort(stage="engaged")).

    BOOKKEEPING (RaidReturnSystem)
      - For each RaidCohort with stage="engaged":
          - Surviving raiders (alive, no PendingFatalWound): RemoveComponent
            (RaidParticipant) + AddComponent(ResidentOf(origin)).
          - Defenders' RaidParticipant removed; ResidentOf(target) is
            already on them (defenders never lost membership).
          - UpdateComponent(cohort, RaidCohort(stage="concluded")).
          - emit `raid_concluded` event.

D034 chain preserved: combat sets Vitality(0) + PendingFatalWound; next-tick
DeathSystem detects Vitality<=0, reads PendingFatalWound.source_event_id,
emits `died` with direct_causes carrying the wounded event id. Single
death authority (PASS 2 lock).

Membership-settling barrier respected: combat reads POST-RESOLUTION
ResidentOf, NEVER frozen ACTION-time state. An emigrant who departed
during RESOLUTION is excluded from defender pool by the Emigrating-skip
check (lapse 4 contract).
"""

from dataclasses import replace
from typing import Iterable

from ..command import (
    AddComponent,
    Command,
    CreateEntity,
    EmitEvent,
    EventRef,
    LinkedAction,
    Ref,
    RemoveComponent,
    UpdateComponent,
)
from ..entity import EntityHandle
from ..phase import Phase
from ..system import System, SystemContext
from .components import Position, Vitality
from .raid import (
    PendingFatalWound,
    RaidCohort,
    RaidParticipant,
    SettlementFaction,
    is_hostile,
)
from .settlement import (
    Emigrating,
    GranaryStorage,
    PartOfSettlement,
    ResidentOf,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    Stockpile,
    Structure,
)


# Raid tuning constants. Soft — smoke calls direction.
MIN_RAID_COHORT: int = 2
RAID_RANGE: int = 6
DEFENDER_RANGE: int = 4


def _chebyshev(a: Position, b: Position) -> int:
    return max(abs(a.x - b.x), abs(a.y - b.y))


def _occupied_sites_with_position(world) -> list[tuple[EntityHandle, Position]]:
    out: list[tuple[EntityHandle, Position]] = []
    for site, lifecycle in world.query(SettlementLifecycle):
        if lifecycle.status != SettlementStatus.OCCUPIED:
            continue
        pos = world.get_component(site, Position)
        if pos is None:
            continue
        out.append((site, pos))
    out.sort(key=lambda t: (t[0].id, t[0].generation))
    return out


def _residents_of(world, site: EntityHandle) -> list[EntityHandle]:
    out: list[EntityHandle] = []
    for creature, residency in world.query(ResidentOf):
        if residency.settlement == site:
            out.append(creature)
    out.sort(key=lambda h: (h.id, h.generation))
    return out


# ----- ACTION: raid initiation ----------------------------------------------


class RaidInitiationSystem(System):
    """Predicate-driven raid initiation. Per-tick scan of hostile pairs;
    one raid per (origin, target) pair with eligible cohort. No RNG.

    Lapse 5b contract: emigrants (creatures with `Emigrating`) are NEVER
    eligible raiders, even if they used to be a resident of the origin.
    """
    phase = Phase.ACTION
    reads = frozenset({
        SettlementIdentity,
        SettlementLifecycle,
        SettlementFaction,
        Position,
        Vitality,
        ResidentOf,
        Emigrating,
        RaidParticipant,
    })
    writes = frozenset({ResidentOf, RaidParticipant, RaidCohort})
    emits = frozenset({"raid_initiated"})
    consumes = frozenset()

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        world = ctx.world
        sites = _occupied_sites_with_position(world)
        used_raiders: set[EntityHandle] = set()
        out: list[Command] = []

        for origin_site, _ in sites:
            for target_site, target_pos in sites:
                if origin_site == target_site:
                    continue
                if not is_hostile(world, origin_site, target_site):
                    continue
                eligible: list[EntityHandle] = []
                for r in _residents_of(world, origin_site):
                    if r in used_raiders:
                        continue
                    if world.has_component(r, Emigrating):
                        continue
                    if world.has_component(r, RaidParticipant):
                        continue
                    vit = world.get_component(r, Vitality)
                    if vit is None or vit.value <= 0:
                        continue
                    rpos = world.get_component(r, Position)
                    if rpos is None:
                        continue
                    if _chebyshev(rpos, target_pos) > RAID_RANGE:
                        continue
                    eligible.append(r)
                if len(eligible) < MIN_RAID_COHORT:
                    continue

                # Atomic flip: cohort + per-raider mutations + raid_initiated event.
                # Gate-2 (2026-05-03): cohort.initiated_event_id captures the
                # raid_initiated event id via EventRef() resolution at commit,
                # so CombatSystem's downstream `wounded` events can chain back
                # to the originating raid via direct_causes.
                mutations: list = [
                    CreateEntity(
                        key="cohort",
                        components=(
                            RaidCohort(
                                origin_settlement=origin_site,
                                target_settlement=target_site,
                                stage="initiated",
                                initiated_event_id=EventRef(),
                            ),
                        ),
                    ),
                ]
                for r in eligible:
                    mutations.append(RemoveComponent(r, ResidentOf))
                    mutations.append(AddComponent(
                        r, RaidParticipant(cohort=Ref("cohort"), role="raider"),
                    ))
                    used_raiders.add(r)

                out.append(LinkedAction(
                    event=EmitEvent(
                        kind="raid_initiated",
                        actor=eligible[0],  # lead raider, deterministic (lowest id)
                        subjects=tuple(eligible),
                        outcome_kind="raid_initiated",
                        location=(target_pos.x, target_pos.y),
                        payload={
                            "cohort_id": Ref("cohort"),
                            "origin_settlement": (origin_site.id, origin_site.generation),
                            "target_settlement": (target_site.id, target_site.generation),
                            "raider_count": len(eligible),
                        },
                    ),
                    mutations=tuple(mutations),
                ))
        return out


# ----- REACTION subpass 0: combat lands ------------------------------------


class CombatSystem(System):
    """Combat lands fatal wounds in REACTION subpass 0. Defenders selected
    FRESH from POST-RESOLUTION membership.

    Idempotency (lapse 7): a defender already holding `PendingFatalWound`
    is NOT re-targeted. First wound wins.

    Structure-burn: one ruined structure per raid (deterministic: lowest-id
    intact granary at target reachable from any raider). Emits
    `structure_destroyed` and flips Structure.status to "ruined".
    """
    phase = Phase.REACTION
    reads = frozenset({
        RaidCohort,
        RaidParticipant,
        Position,
        Vitality,
        ResidentOf,
        Emigrating,
        Structure,
        PartOfSettlement,
        SettlementLifecycle,
        PendingFatalWound,
    })
    writes = frozenset({Vitality, PendingFatalWound, RaidParticipant, RaidCohort, Structure})
    emits = frozenset({"wounded", "structure_destroyed"})
    consumes = frozenset()

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        # First lock: subpass 0 only — no cascade.
        if ctx.subpass != 0:
            return []
        world = ctx.world
        out: list[Command] = []

        # Index raiders per cohort (deterministic order).
        raiders_by_cohort: dict[EntityHandle, list[EntityHandle]] = {}
        for creature, participant in world.query(RaidParticipant):
            if participant.role != "raider":
                continue
            raiders_by_cohort.setdefault(participant.cohort, []).append(creature)
        for k in raiders_by_cohort:
            raiders_by_cohort[k].sort(key=lambda h: (h.id, h.generation))

        # Track who's already been fatally wounded THIS pass to prevent
        # second-strike stacking within the same combat round.
        wounded_this_pass: set[EntityHandle] = set()
        # Track defender RaidParticipant adds within the same pass.
        defender_marked_this_pass: set[EntityHandle] = set()

        cohorts = sorted(
            ((h, c) for h, c in world.query(RaidCohort) if c.stage == "initiated"),
            key=lambda t: (t[0].id, t[0].generation),
        )

        for cohort_handle, cohort in cohorts:
            target = cohort.target_settlement
            target_pos = world.get_component(target, Position)
            if target_pos is None:
                continue
            target_lifecycle = world.get_component(target, SettlementLifecycle)
            if target_lifecycle is None or target_lifecycle.status != SettlementStatus.OCCUPIED:
                continue

            # Defenders FRESH from current state.
            defenders: list[EntityHandle] = []
            for creature, residency in world.query(ResidentOf):
                if residency.settlement != target:
                    continue
                # Membership-settling barrier: emigrants are NOT defenders
                # (lapse 4 contract). Even if they technically still have
                # ResidentOf at the same time, the Emigrating marker means
                # they're mid-departure and unavailable.
                if world.has_component(creature, Emigrating):
                    continue
                vit = world.get_component(creature, Vitality)
                if vit is None or vit.value <= 0:
                    continue
                if creature in wounded_this_pass:
                    continue  # already pending-fatal from this combat round
                if world.has_component(creature, PendingFatalWound):
                    continue  # idempotency: already pending from prior round
                cpos = world.get_component(creature, Position)
                if cpos is None:
                    continue
                if _chebyshev(cpos, target_pos) > DEFENDER_RANGE:
                    continue
                defenders.append(creature)
            defenders.sort(key=lambda h: (h.id, h.generation))

            raiders = raiders_by_cohort.get(cohort_handle, [])
            available_defenders = list(defenders)
            for raider in raiders:
                if not available_defenders:
                    break
                rpos = world.get_component(raider, Position)
                if rpos is None:
                    continue
                # Find lowest-id defender within RAID_RANGE.
                chosen = None
                for d in available_defenders:
                    dpos = world.get_component(d, Position)
                    if dpos is None:
                        continue
                    if _chebyshev(rpos, dpos) <= RAID_RANGE:
                        chosen = d
                        break
                if chosen is None:
                    continue

                # Build the wounded LinkedAction.
                dpos = world.get_component(chosen, Position)
                mutations: list = [
                    UpdateComponent(chosen, Vitality(value=0)),
                    AddComponent(chosen, PendingFatalWound(
                        source_event_id=EventRef(),
                        raid_id=cohort_handle.id,
                        attacker_id=raider.id,
                        inflicted_tick=ctx.tick,
                    )),
                ]
                # Defender RaidParticipant: add only if not already marked.
                if chosen not in defender_marked_this_pass:
                    mutations.append(AddComponent(
                        chosen, RaidParticipant(cohort=cohort_handle, role="defender"),
                    ))
                    defender_marked_this_pass.add(chosen)

                # Gate-2 (2026-05-03): chain wounded -> raid_initiated via the
                # raw int captured in cohort.initiated_event_id at cohort
                # creation. Sentinel -1 (test fixtures bypassing RaidInitiation
                # System) yields empty causes to preserve walkability semantics.
                wounded_causes: tuple[int, ...] = (
                    (cohort.initiated_event_id,)
                    if cohort.initiated_event_id >= 0 else ()
                )
                out.append(LinkedAction(
                    event=EmitEvent(
                        kind="wounded",
                        actor=raider,
                        subjects=(chosen,),
                        outcome_kind="wounded",
                        location=(dpos.x, dpos.y) if dpos else None,
                        direct_causes=wounded_causes,
                        payload={
                            "raid_id": cohort_handle.id,
                            "attacker_id": raider.id,
                            "victim_id": chosen.id,
                        },
                    ),
                    mutations=tuple(mutations),
                ))
                wounded_this_pass.add(chosen)
                available_defenders.remove(chosen)

            # Structure-burn: one intact granary at target, reachable from
            # any raider, ruined per raid.
            burn_cmd = self._maybe_burn_structure(world, target, raiders, ctx.tick)
            if burn_cmd is not None:
                out.append(burn_cmd)

            # Advance cohort stage.
            out.append(UpdateComponent(
                cohort_handle,
                replace(cohort, stage="engaged"),
            ))

        return out

    def _maybe_burn_structure(
        self, world, target_site: EntityHandle,
        raiders: list[EntityHandle], tick: int,
    ) -> Command | None:
        # Find intact structures at target.
        candidates: list[tuple[EntityHandle, Structure, Position]] = []
        for structure_handle, structure in world.query(Structure):
            if structure.status != "intact":
                continue
            part = world.get_component(structure_handle, PartOfSettlement)
            if part is None or part.settlement != target_site:
                continue
            spos = world.get_component(structure_handle, Position)
            if spos is None:
                continue
            candidates.append((structure_handle, structure, spos))
        if not candidates:
            return None
        # Lowest-id reachable from any raider.
        candidates.sort(key=lambda t: (t[0].id, t[0].generation))
        for s_handle, structure, spos in candidates:
            for raider in raiders:
                rpos = world.get_component(raider, Position)
                if rpos is None:
                    continue
                if _chebyshev(rpos, spos) <= RAID_RANGE:
                    # D068 fire_loss_fraction wiring: if the burning
                    # structure is a granary, debit a fraction of the
                    # protected stockpile slice in the same atomic
                    # LinkedAction. Non-granary structures (future walls,
                    # workshops) burn for zero stockpile loss.
                    # Multi-granary first-lock note: `protected_slice`
                    # uses THIS granary's capacity, not site-total. With
                    # one granary per site (D068 spawn invariant), this
                    # equals the site's full protected slice. Multi-
                    # granary apportionment is phase-4 work.
                    fire_loss = 0
                    stockpile_debit: Command | None = None
                    granary = world.get_component(s_handle, GranaryStorage)
                    if granary is not None:
                        for sp_handle, part in world.query(PartOfSettlement):
                            if part.settlement != target_site:
                                continue
                            sp = world.get_component(sp_handle, Stockpile)
                            if sp is None or sp.quantity <= 0:
                                continue
                            protected_slice = min(sp.quantity, granary.capacity)
                            loss = (protected_slice * granary.fire_loss_fraction) // 10000
                            if loss > 0:
                                fire_loss = loss
                                stockpile_debit = UpdateComponent(
                                    sp_handle,
                                    replace(sp, quantity=sp.quantity - loss),
                                )
                            break
                    mutations: list = [
                        UpdateComponent(
                            s_handle,
                            replace(structure, integrity=0, status="ruined"),
                        ),
                    ]
                    if stockpile_debit is not None:
                        mutations.append(stockpile_debit)
                    return LinkedAction(
                        event=EmitEvent(
                            kind="structure_destroyed",
                            actor=raider,
                            subjects=(s_handle,),
                            outcome_kind="ruined",
                            location=(spos.x, spos.y),
                            payload={
                                "kind": structure.kind,
                                "site": (target_site.id, target_site.generation),
                                "destroyed_at_tick": tick,
                                "fire_loss": fire_loss,
                            },
                        ),
                        mutations=tuple(mutations),
                    )
        return None


# ----- BOOKKEEPING: raid concludes, raiders return -------------------------


class RaidReturnSystem(System):
    """Aftermath: surviving raiders flip back to ResidentOf(origin);
    defender RaidParticipant cleared; cohort stage → 'concluded'.

    Dead raiders/defenders carrying RaidParticipant are cleaned by
    DeathSystem's destroy next tick (DestroyEntity wipes all components).
    No need to special-case them here.
    """
    phase = Phase.BOOKKEEPING
    reads = frozenset({
        RaidCohort,
        RaidParticipant,
        Vitality,
        PendingFatalWound,
    })
    writes = frozenset({RaidCohort, RaidParticipant, ResidentOf})
    emits = frozenset({"raid_concluded"})
    consumes = frozenset()

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        world = ctx.world
        out: list[Command] = []
        cohorts = sorted(
            ((h, c) for h, c in world.query(RaidCohort) if c.stage == "engaged"),
            key=lambda t: (t[0].id, t[0].generation),
        )
        for cohort_handle, cohort in cohorts:
            raiders_returned: list[EntityHandle] = []
            defenders_cleared: list[EntityHandle] = []
            for creature, participant in world.query(RaidParticipant):
                if participant.cohort != cohort_handle:
                    continue
                vit = world.get_component(creature, Vitality)
                if vit is None or vit.value <= 0:
                    # Will be destroyed next tick by DeathSystem; skip.
                    continue
                if participant.role == "raider":
                    raiders_returned.append(creature)
                elif participant.role == "defender":
                    defenders_cleared.append(creature)
            raiders_returned.sort(key=lambda h: (h.id, h.generation))
            defenders_cleared.sort(key=lambda h: (h.id, h.generation))

            mutations: list = []
            for r in raiders_returned:
                mutations.append(RemoveComponent(r, RaidParticipant))
                mutations.append(AddComponent(
                    r, ResidentOf(settlement=cohort.origin_settlement),
                ))
            for d in defenders_cleared:
                mutations.append(RemoveComponent(d, RaidParticipant))
            mutations.append(UpdateComponent(
                cohort_handle,
                replace(cohort, stage="concluded"),
            ))

            out.append(LinkedAction(
                event=EmitEvent(
                    kind="raid_concluded",
                    actor=cohort_handle,
                    subjects=tuple(raiders_returned),
                    outcome_kind="concluded",
                    payload={
                        "cohort_id": (cohort_handle.id, cohort_handle.generation),
                        "raiders_returned": len(raiders_returned),
                        "defenders_engaged": len(defenders_cleared),
                    },
                ),
                mutations=tuple(mutations),
            ))
        return out
