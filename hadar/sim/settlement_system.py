"""Phase-3 settlement systems.

Currently houses:
- `SettlementSubsistenceSystem` (D062 phase-3 entry seam, ACTION phase)
- `StockpileDecaySystem` (D064 bounding/hygiene, BOOKKEEPING phase)
- `SettlementStressAccumulatorSystem` (D065 sustained-stress, BOOKKEEPING late)
- `SettlementEmigrationSystem` (D065 departure on stress, RESOLUTION after deaths)

SettlementSubsistenceSystem is the smallest plausible system that produces
emergence on top of the D062 ontology lock: per tick, an OCCUPIED settlement
(1) extracts forage from local patches into its stockpile, (2) rations from
stockpile to its mouths, (3) transitions to ABANDONED if its
resident_population goes to zero.

Phase: ACTION. Runs before BOOKKEEPING so its hunger writes commit before
MetabolismSystem reads hunger to apply drift. Two-pass commit means
same-phase systems can't see each other's writes — Subsistence and
Metabolism MUST be in different phases or rationing silently overwrites
metabolism's drift.

D062 named-hole rule applied: this system reads population only via the
named helpers from `settlement_query.py`. No inline `query(ResidentOf)`.

What's intentionally NOT here (deferred to later phase-3 systems):
- emigration / migration on hunger pressure
- structures (granary etc.) holding the stockpile
- multi-resource stockpile (meat, wood, etc.)
- founding / abandonment caused by anything other than depopulation
- ABANDONED → RUINED transition (decay over time)
- creature-side EatingSystem coexistence (entry test omits it)
"""

from dataclasses import replace
from typing import Iterable

from ..command import (
    AddComponent,
    Command,
    CreateEntity,
    EmitEvent,
    LinkedAction,
    Ref,
    RemoveComponent,
    UpdateComponent,
)
from ..phase import Phase
from ..system import System, SystemContext
from .components import Edible, Forage, Hunger, Position, Vitality
from .settlement import (
    AbsorbedFrom,
    DEFAULT_ABSORPTION_RADIUS,
    DEFAULT_RATION_NUTRITION,
    DEFAULT_SETTLEMENT_HARVEST_RADIUS,
    DEFAULT_SETTLEMENT_HARVEST_RATE,
    EMIGRATION_DISCHARGE,
    Emigrating,
    FOUNDING_CLUSTER_RADIUS,
    FOUNDING_DWELL_TICKS,
    FOUNDING_MIN_COHORT_SIZE,
    FoundedBy,
    FoundingCandidate,
    GranaryStorage,
    MIN_DEPART_TICKS_BEFORE_ABSORPTION,
    NUTRITION_PER_BIOMASS,
    PartOfSettlement,
    RECOVERY_DECREMENT,
    ResidentOf,
    STRESS_CAP,
    STRESS_INCREMENT,
    STRESS_THRESHOLD,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStress,
    Stockpile,
    Structure,
)
from .settlement_query import (
    STRESS_REGIMES,
    mouths_to_feed,
    resident_population,
    settlement_regime,
)
from .structure_query import (
    granaries_for_settlement,
    total_granary_capacity,
)
from .supply import (
    KIND_RATIONING_FAILED,
    PendingSupplyPressureCause,
)


def _resident_died_event_ids_since(
    world, site, since_tick: int,
) -> tuple[int, ...]:
    """Return ids of `died` events emitted on or after `since_tick` whose
    payload's `was_resident_of` matches `site` (Gate-2 helper, 2026-05-03).

    Used by `SettlementSubsistenceSystem._maybe_abandon` to populate the
    causal chain `settlement_abandoned -> died`. Result tuple is sorted
    by event id for determinism.
    """
    ids: list[int] = []
    for ev in world.ledger.by_kind("died"):
        if ev.tick < since_tick:
            continue
        for k, v in ev.payload:
            if k == "was_resident_of" and v == site:
                ids.append(ev.id)
                break
    return tuple(sorted(ids))


class SettlementSubsistenceSystem(System):
    """Per-tick: harvest local forage → stockpile → ration to mouths.

    Settlement-level subsistence loop. The stockpile entity is the durable
    material truth (D062); residents derive food via rationing, not direct
    eating. Lifecycle transitions on depopulation.
    """

    phase = Phase.ACTION
    reads = frozenset({
        SettlementIdentity,
        SettlementLifecycle,
        Position,
        Forage,
        Edible,
        Hunger,
        Vitality,
        ResidentOf,
        PartOfSettlement,
        Stockpile,
        PendingSupplyPressureCause,
    })
    writes = frozenset({Edible, Stockpile, Hunger, SettlementLifecycle})
    emits = frozenset({
        "settlement_harvested",
        "settlement_rationed",
        "settlement_abandoned",
        "forage_extracted",
        KIND_RATIONING_FAILED,
    })
    consumes = frozenset()

    def __init__(
        self,
        harvest_radius: int = DEFAULT_SETTLEMENT_HARVEST_RADIUS,
        harvest_rate: int = DEFAULT_SETTLEMENT_HARVEST_RATE,
        ration_nutrition: int = DEFAULT_RATION_NUTRITION,
    ) -> None:
        self.harvest_radius = harvest_radius
        self.harvest_rate = harvest_rate
        self.ration_nutrition = ration_nutrition

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []
        # Sites: stable iteration order (sorted handles).
        sites: list[tuple] = list(
            ctx.world.query(SettlementIdentity, SettlementLifecycle, Position)
        )
        sites.sort(key=lambda t: (t[0].id, t[0].generation))
        # Pre-index stockpiles by site for O(1) lookup per site.
        stockpile_by_site: dict = {}
        for sh, part, sp in ctx.world.query(PartOfSettlement, Stockpile):
            # First-found wins; phase-3 entry assumes one stockpile per site.
            stockpile_by_site.setdefault(part.settlement, (sh, sp))

        for site, _ident, life, site_pos in sites:
            if life.status != SettlementStatus.OCCUPIED:
                continue
            stockpile_entry = stockpile_by_site.get(site)
            if stockpile_entry is None:
                continue
            stockpile_handle, stockpile_comp = stockpile_entry

            running_qty = stockpile_comp.quantity
            running_qty = self._harvest(ctx, site, site_pos, running_qty, out)
            running_qty, mouths_fed = self._ration(ctx, site, site_pos, running_qty, out)

            if running_qty != stockpile_comp.quantity:
                out.append(UpdateComponent(
                    stockpile_handle,
                    replace(stockpile_comp, quantity=running_qty),
                ))

            self._maybe_abandon(ctx, site, site_pos, life, running_qty, out)
        return out

    def _harvest(
        self,
        ctx: SystemContext,
        site,
        site_pos: Position,
        running_qty: int,
        out: list[Command],
    ) -> int:
        """Extract up to harvest_rate biomass from forage in radius.

        Iterates patches in deterministic order (sorted by (id, generation))
        so the order of partial-take across patches is stable.
        """
        patches: list[tuple] = []
        for ph, pos, _forage, edible in ctx.world.query(Position, Forage, Edible):
            if abs(pos.x - site_pos.x) > self.harvest_radius:
                continue
            if abs(pos.y - site_pos.y) > self.harvest_radius:
                continue
            if edible.biomass <= 0:
                continue
            patches.append((ph, edible))
        patches.sort(key=lambda t: (t[0].id, t[0].generation))

        harvested = 0
        for ph, edible in patches:
            remaining = self.harvest_rate - harvested
            if remaining <= 0:
                break
            take = min(remaining, edible.biomass)
            if take <= 0:
                continue
            patch_pos = ctx.world.get_component(ph, Position)
            out.append(LinkedAction(
                event=EmitEvent(
                    kind="forage_extracted",
                    actor=site,
                    subjects=(ph,),
                    location=(patch_pos.x, patch_pos.y) if patch_pos else (site_pos.x, site_pos.y),
                    payload={
                        "amount": take,
                        "source_kind": "settlement",
                    },
                ),
                mutations=(
                    UpdateComponent(ph, replace(edible, biomass=edible.biomass - take)),
                ),
            ))
            harvested += take

        if harvested > 0:
            out.append(EmitEvent(
                kind="settlement_harvested",
                actor=site,
                location=(site_pos.x, site_pos.y),
                payload={"biomass_harvested": harvested, "patches_visited": len(patches)},
            ))
        return running_qty + harvested

    def _ration(
        self,
        ctx: SystemContext,
        site,
        site_pos: Position,
        running_qty: int,
        out: list[Command],
    ) -> tuple[int, int]:
        """Distribute from stockpile to mouths. Returns (new_qty, mouths_fed).

        D078: emits `rationing_failed` when one or more eligible mouths
        could not be fed because the stockpile was exhausted. Payload's
        `affected_residents` carries the unrationed handles. If
        `PendingSupplyPressureCause` is on the site, `direct_causes` is
        populated with the stored impaired event id.
        """
        ration_biomass = max(1, self.ration_nutrition // NUTRITION_PER_BIOMASS)
        mouths = mouths_to_feed(ctx.world, site)
        mouths_fed = 0
        unrationed: list = []
        for mouth in mouths:
            hunger = ctx.world.get_component(mouth, Hunger)
            if hunger is None:
                continue
            if running_qty <= 0:
                # Stockpile exhausted; mouth is hungry (else mouths_to_feed
                # filter excluded it) — record as unrationed shortfall.
                if hunger.value > 0:
                    unrationed.append(mouth)
                continue
            give_biomass = min(ration_biomass, running_qty)
            nutrition = give_biomass * NUTRITION_PER_BIOMASS
            new_value = max(0, hunger.value - nutrition)
            if new_value == hunger.value:
                # Nothing to feed — mouth already at hunger=0. Don't waste stockpile.
                continue
            out.append(UpdateComponent(mouth, replace(hunger, value=new_value)))
            running_qty -= give_biomass
            mouths_fed += 1

        if mouths_fed > 0:
            out.append(EmitEvent(
                kind="settlement_rationed",
                actor=site,
                location=(site_pos.x, site_pos.y),
                payload={"mouths_fed": mouths_fed, "stockpile_remaining": running_qty},
            ))
        if unrationed:
            bridge = ctx.world.get_component(site, PendingSupplyPressureCause)
            direct_causes = (bridge.event_id,) if bridge is not None else ()
            out.append(EmitEvent(
                kind=KIND_RATIONING_FAILED,
                actor=site,
                location=(site_pos.x, site_pos.y),
                direct_causes=direct_causes,
                payload={
                    "site": site,
                    "affected_residents": tuple(unrationed),
                    "shortfall_ticks_unrationed": len(unrationed),
                },
            ))
        return running_qty, mouths_fed

    def _maybe_abandon(
        self,
        ctx: SystemContext,
        site,
        site_pos: Position,
        life: SettlementLifecycle,
        final_qty: int,
        out: list[Command],
    ) -> None:
        """Transition OCCUPIED → ABANDONED when no living residents remain.

        Lags one tick after the last resident dies (DeathSystem runs in
        RESOLUTION, after this ACTION-phase system). Acceptable for the
        entry seam — phase-3 follow-on can sharpen if needed.

        Gate-2 (2026-05-03): wires `settlement_abandoned.direct_causes` to
        every `died` event since the current OCCUPIED period began
        (`life.since_tick`) whose payload's `was_resident_of` matches this
        site. Walking the ledger by kind keeps lookup linear in died-event
        count; the since_tick filter bounds it to the current lifecycle
        window. This brings the harness's chain depth from
        `settlement_abandoned -> died` (depth 1) up to
        `settlement_abandoned -> died -> wounded -> raid_initiated`
        (depth 3) for raid-driven collapses, and depth 2 for
        predation-driven collapses.
        """
        living = [
            h for h in resident_population(ctx.world, site)
            if (v := ctx.world.get_component(h, Vitality)) is not None and v.value > 0
        ]
        if living:
            return
        causes = _resident_died_event_ids_since(ctx.world, site, life.since_tick)
        out.append(LinkedAction(
            event=EmitEvent(
                kind="settlement_abandoned",
                actor=site,
                location=(site_pos.x, site_pos.y),
                direct_causes=causes,
                payload={"final_stockpile": final_qty, "since_tick": life.since_tick},
            ),
            mutations=(
                UpdateComponent(
                    site,
                    replace(
                        life,
                        status=SettlementStatus.ABANDONED,
                        since_tick=ctx.tick,
                    ),
                ),
            ),
        ))


# D064: stockpile decay rate, parts per thousand per tick. 5 = 0.5%/tick.
# Tunable; chosen so that a +200/tick surplus equilibrates at quantity ~40k
# (decay = surplus → quantity = 200 × 1000 / 5 = 40000). Bounds the THRIVING
# seed's runaway accumulation without altering harvest or ration math.
DEFAULT_STOCKPILE_DECAY_PER_THOUSAND: int = 5


class SettlementStressAccumulatorSystem(System):
    """D065: per-tick stress accumulator with hysteresis (Codex shape C).

    Reads each OCCUPIED site's regime and updates `SettlementStress.level`:
      stressed regime: level += STRESS_INCREMENT (saturated at STRESS_CAP)
      non-stressed:    level -= RECOVERY_DECREMENT (saturated at 0)

    Asymmetric calibration: drift threshold is
    RECOVERY_DECREMENT / (STRESS_INCREMENT + RECOVERY_DECREMENT) = 33%.
    Settlements stressed >33% of the time drift upward over time.

    Phase: BOOKKEEPING. Registered LATE in BOOKKEEPING (after metabolism,
    forage growth, stockpile decay) so the regime read samples the
    "everything-after-this-tick" state. ABANDONED sites are skipped — no
    accumulation, no decay.

    Two-pass commit: emigration on tick T+1 reads the level we write here
    on tick T. No same-phase visibility traps (Codex flagged).
    """

    phase = Phase.BOOKKEEPING
    reads = frozenset({
        SettlementIdentity,
        SettlementLifecycle,
        SettlementStress,
        ResidentOf,
        Vitality,
        PartOfSettlement,
        Stockpile,
    })
    writes = frozenset({SettlementStress})
    emits = frozenset()
    consumes = frozenset()

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []
        for site, life, stress in ctx.world.query(
            SettlementLifecycle, SettlementStress
        ):
            if life.status != SettlementStatus.OCCUPIED:
                continue
            regime = settlement_regime(ctx.world, site)
            if regime in STRESS_REGIMES:
                new_level = min(STRESS_CAP, stress.level + STRESS_INCREMENT)
            else:
                new_level = max(0, stress.level - RECOVERY_DECREMENT)
            if new_level != stress.level:
                out.append(UpdateComponent(site, replace(stress, level=new_level)))
        return out


class SettlementEmigrationSystem(System):
    """D065: sustained-stress departure (Codex shape, RESOLUTION phase).

    Per tick, for each OCCUPIED site whose `SettlementStress.level >=
    STRESS_THRESHOLD`, select ONE living resident and depart them:
      - remove ResidentOf
      - add Emigrating(origin_site, departed_tick)
      - debit stress level by EMIGRATION_DISCHARGE (saturating at 0)
      - emit `settlement_emigrant_departed` event

    Selection: highest-hunger eligible resident, tie-break stable handle.
    Deterministic from world state — no RNG. Player-not-privileged: a
    player creature with ResidentOf is eligible by exactly the same rule.

    Phase: RESOLUTION. Runs AFTER `DeathSystem` (registration order in
    RESOLUTION phase) so dead residents are already cleared from query
    results. Reads stress accumulated through tick T-1 (accumulator runs
    in BOOKKEEPING, so its writes are visible by next tick's RESOLUTION).

    The discharge debit is the Codex-mandatory amendment that prevents
    spam-emigration once the threshold latches. After a departure, the
    site has to re-earn the threshold before the next emigrant leaves.
    """

    phase = Phase.RESOLUTION
    reads = frozenset({
        SettlementIdentity,
        SettlementLifecycle,
        SettlementStress,
        ResidentOf,
        Vitality,
        Hunger,
        Position,
        PartOfSettlement,
        Stockpile,
        PendingSupplyPressureCause,
    })
    writes = frozenset({SettlementStress})
    emits = frozenset({"settlement_emigrant_departed"})
    consumes = frozenset()

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []
        sites = list(ctx.world.query(
            SettlementIdentity, SettlementLifecycle, SettlementStress, Position
        ))
        sites.sort(key=lambda t: (t[0].id, t[0].generation))
        for site, _ident, life, stress, site_pos in sites:
            if life.status != SettlementStatus.OCCUPIED:
                continue
            if stress.level < STRESS_THRESHOLD:
                continue
            emigrant = self._select_emigrant(ctx, site)
            if emigrant is None:
                continue
            new_level = max(0, stress.level - EMIGRATION_DISCHARGE)
            regime = settlement_regime(ctx.world, site)
            # D070: also remove AbsorbedFrom if present, to preserve the
            # membership invariant "AbsorbedFrom requires ResidentOf." A
            # resident who was previously absorbed (D070) and now emigrates
            # again (D065) loses their provenance metadata; if absorbed
            # again, AbsorbedFrom will be re-added by AbsorptionSystem with
            # the new origin (the settlement they just left).
            mutations: list = [
                RemoveComponent(emigrant, ResidentOf),
                AddComponent(emigrant, Emigrating(
                    origin_site=site,
                    departed_tick=ctx.tick,
                )),
                UpdateComponent(site, replace(stress, level=new_level)),
            ]
            if ctx.world.has_component(emigrant, AbsorbedFrom):
                mutations.append(RemoveComponent(emigrant, AbsorbedFrom))
            # D078: read PendingSupplyPressureCause bridge on this site;
            # if present, populate direct_causes with the impaired event id.
            bridge = ctx.world.get_component(site, PendingSupplyPressureCause)
            direct_causes = (bridge.event_id,) if bridge is not None else ()
            out.append(LinkedAction(
                event=EmitEvent(
                    kind="settlement_emigrant_departed",
                    actor=site,
                    subjects=(emigrant,),
                    location=(site_pos.x, site_pos.y),
                    direct_causes=direct_causes,
                    payload={
                        "origin_site_id": (site.id, site.generation),
                        "emigrant_id": (emigrant.id, emigrant.generation),
                        "departed_tick": ctx.tick,
                        "regime_at_departure": regime,
                        "stress_level_pre_departure": stress.level,
                    },
                ),
                mutations=tuple(mutations),
            ))
        return out

    @staticmethod
    def _select_emigrant(ctx: SystemContext, site) -> object:
        """Highest-hunger eligible resident, tie-break stable handle.

        Eligibility: alive (Vitality > 0), has Hunger. ResidentOf already
        filtered by `resident_population`. Includes player creatures —
        no privilege carve-out.
        """
        candidates = []
        for handle in resident_population(ctx.world, site):
            vit = ctx.world.get_component(handle, Vitality)
            if vit is None or vit.value <= 0:
                continue
            hunger = ctx.world.get_component(handle, Hunger)
            if hunger is None:
                continue
            candidates.append((handle, hunger.value))
        if not candidates:
            return None
        # Sort: descending hunger, ascending (handle.id, generation) on tie.
        candidates.sort(key=lambda t: (-t[1], t[0].id, t[0].generation))
        return candidates[0][0]


class AbsorptionSystem(System):
    """D070: emigrant inside non-origin settlement's absorption radius for
    at least `MIN_DEPART_TICKS_BEFORE_ABSORPTION` ticks since departure
    flips atomically into a resident of that settlement.

    Atomic flip is a single LinkedAction:
      - emit `absorbed` event with full payload snapshot
      - RemoveComponent(Emigrating)
      - AddComponent(ResidentOf(destination))
      - AddComponent(AbsorbedFrom(origin_site, absorbed_tick))

    Two-pass commit guarantees: same-phase systems read phase-start state,
    so an emigrant absorbed at tick T is "Emigrating" to all phase-T
    systems and "ResidentOf(destination)" to all phase-(T+1) systems.
    Intermediate states never observable.

    Phase: RESOLUTION. Registered AFTER `SettlementEmigrationSystem` (so
    same-tick emigrants haven't flipped at phase-start) and AFTER
    `ForagePressureSystem`. Same phase as `DeathSystem` — ordering
    guarantees `Vitality.value <= 0` is visible (DeathSystem runs first
    by registration order; absorbing systems read phase-start vitality
    which is unaffected by same-tick deaths, but we filter on
    `vit.value <= 0` regardless to enforce the death-wins rule
    structurally).

    Skip rules (Codex-locked):
    - Vitality <= 0 (death wins).
    - `ctx.tick - emigrating.departed_tick < MIN_DEPART_TICKS_BEFORE_ABSORPTION`
      (gate prevents instant-absorption same tick a creature emigrates).
    - destination_site == emigrating.origin_site (no reabsorption).
    - destination lifecycle != OCCUPIED (ABANDONED/RUINED don't absorb).

    Determinism: settlements iterated sorted by (handle.id, generation);
    first non-origin in-radius candidate wins (one absorption per
    emigrant per tick).
    """

    phase = Phase.RESOLUTION
    reads = frozenset({
        Emigrating,
        Position,
        Vitality,
        SettlementIdentity,
        SettlementLifecycle,
    })
    writes = frozenset({Emigrating, ResidentOf, AbsorbedFrom})
    emits = frozenset({"absorbed"})
    consumes = frozenset()

    def __init__(
        self,
        absorption_radius: int = DEFAULT_ABSORPTION_RADIUS,
        min_depart_ticks: int = MIN_DEPART_TICKS_BEFORE_ABSORPTION,
    ) -> None:
        self.absorption_radius = absorption_radius
        self.min_depart_ticks = min_depart_ticks

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        # Collect OCCUPIED sites once per tick, sorted by handle for
        # deterministic candidate selection.
        sites: list[tuple] = []
        for site, life in ctx.world.query(SettlementLifecycle):
            if life.status != SettlementStatus.OCCUPIED:
                continue
            site_pos = ctx.world.get_component(site, Position)
            if site_pos is None:
                continue
            sites.append((site, site_pos))
        sites.sort(key=lambda t: (t[0].id, t[0].generation))
        if not sites:
            return ()

        out: list[Command] = []
        # Iterate emigrants deterministically.
        emigrants = list(ctx.world.query(Emigrating))
        emigrants.sort(key=lambda t: (t[0].id, t[0].generation))
        for emigrant, emig in emigrants:
            vit = ctx.world.get_component(emigrant, Vitality)
            if vit is None or vit.value <= 0:
                continue
            if ctx.tick - emig.departed_tick < self.min_depart_ticks:
                continue
            emi_pos = ctx.world.get_component(emigrant, Position)
            if emi_pos is None:
                continue
            for site, site_pos in sites:
                if site == emig.origin_site:
                    continue
                cheb = max(abs(emi_pos.x - site_pos.x), abs(emi_pos.y - site_pos.y))
                if cheb > self.absorption_radius:
                    continue
                # Atomic flip.
                out.append(LinkedAction(
                    event=EmitEvent(
                        kind="absorbed",
                        actor=site,
                        subjects=(emigrant,),
                        location=(emi_pos.x, emi_pos.y),
                        payload={
                            "origin_site_id": (
                                emig.origin_site.id, emig.origin_site.generation,
                            ),
                            "destination_site_id": (site.id, site.generation),
                            "departed_tick": emig.departed_tick,
                            "absorbed_tick": ctx.tick,
                            "creature_id": (emigrant.id, emigrant.generation),
                            "ticks_in_transit": ctx.tick - emig.departed_tick,
                        },
                    ),
                    mutations=(
                        RemoveComponent(emigrant, Emigrating),
                        AddComponent(emigrant, ResidentOf(settlement=site)),
                        AddComponent(emigrant, AbsorbedFrom(
                            origin_site=emig.origin_site,
                            absorbed_tick=ctx.tick,
                        )),
                    ),
                ))
                break
        return out


class StockpileDecaySystem(System):
    """D064 + D068: per-tick spoilage on stockpile entities.

    Bounding/hygiene (D064): prevents infinite surplus accumulation in
    THRIVING settlements. NOT the cause of collapse — ecological shortage
    is. Decay is intentionally framed narrow: a small fraction of stored
    biomass is lost per tick.

    D068 differential decay: each stockpile is split into a protected
    portion (up to `total_granary_capacity` for the owning settlement)
    and an exposed portion (the overflow). Protected biomass decays at
    the granary's `protected_decay_per_thousand` (typically 1‰), exposed
    at `exposed_decay_per_thousand` (typically 5‰, matching pre-D068).
    Stockpiles owned by a settlement WITHOUT a granary fall back to the
    system's `decay_per_thousand` constructor parameter — backward-
    compatible with pre-D068 behavior.

    Phase: BOOKKEEPING. Runs after ACTION-phase ration commits AND after
    RESOLUTION-phase burn events (when fire mechanic ships in phase-4),
    so decay reads post-ration AND post-burn stockpile state.

    Phase-3 first lock enforces one granary per settlement at spawn; this
    system tolerates multiple granaries by using their summed capacity
    and the FIRST granary's rates (handle-sorted, deterministic). Multi-
    granary rate aggregation is phase-4 work.
    """

    phase = Phase.BOOKKEEPING
    reads = frozenset({Stockpile, PartOfSettlement, Structure, GranaryStorage})
    writes = frozenset({Stockpile})
    emits = frozenset()
    consumes = frozenset()

    def __init__(
        self,
        decay_per_thousand: int = DEFAULT_STOCKPILE_DECAY_PER_THOUSAND,
    ) -> None:
        self.decay_per_thousand = decay_per_thousand

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []
        for handle, sp in ctx.world.query(Stockpile):
            if sp.quantity <= 0:
                continue
            part = ctx.world.get_component(handle, PartOfSettlement)
            if part is None:
                loss = (sp.quantity * self.decay_per_thousand) // 1000
            else:
                site = part.settlement
                capacity = total_granary_capacity(ctx.world, site)
                if capacity <= 0:
                    loss = (sp.quantity * self.decay_per_thousand) // 1000
                else:
                    granaries = granaries_for_settlement(ctx.world, site)
                    g0 = ctx.world.get_component(granaries[0], GranaryStorage)
                    protected = min(sp.quantity, capacity)
                    exposed = max(0, sp.quantity - capacity)
                    loss = (
                        (protected * g0.protected_decay_per_thousand) // 1000
                        + (exposed * g0.exposed_decay_per_thousand) // 1000
                    )
            if loss <= 0:
                continue
            new_qty = max(0, sp.quantity - loss)
            if new_qty == sp.quantity:
                continue
            out.append(UpdateComponent(handle, replace(sp, quantity=new_qty)))
        return out


class FoundingSystem(System):
    """D071: founding-from-overflow.

    Each tick, every emigrant is evaluated against an eligibility predicate
    (alive, has `Emigrating`, NOT inside any OCCUPIED non-origin settlement
    absorption radius, past the depart-tick gate, AND ≥
    `FOUNDING_MIN_COHORT_SIZE - 1` other eligible emigrants within
    Chebyshev-`FOUNDING_CLUSTER_RADIUS`). Eligible emigrants accrue
    `FoundingCandidate.support_ticks`; when a candidate's support reaches
    `FOUNDING_DWELL_TICKS`, founding fires:
      - new SettlementSite at the cohort's Chebyshev medoid coord
      - new Stockpile(quantity=0) child entity
      - NO granary at founding (D068 storage protection is construction
        history, not a free spawn reward)
      - per cohort member: `Emigrating` removed, `ResidentOf(new_site)`
        added, `FoundedBy(new_site, tick)` added; stale `AbsorbedFrom`
        and `FoundingCandidate` removed
      - emit `settlement_founded` event with full snapshot payload

    All in ONE LinkedAction via `Ref("site")` / `Ref("stockpile")`
    symbolic-handle resolution (the new mutation-API extension; see
    DECISIONS.md D071 + `hadar/command.py` for the generalizable pattern).

    LAPSE semantics — handled naturally:
    - Candidate dies → DestroyEntity wipes FoundingCandidate; system skips
      the dying entity (vitality ≤ 0 at phase-start).
    - Candidate absorbed → AbsorptionSystem flips Emigrating → ResidentOf;
      this system queues `RemoveComponent(FoundingCandidate)` in the same
      tick (orphan-lapse pass) since the entity no longer matches the
      candidate-eligibility predicate.
    - Candidate moves out of cluster → eligibility fails on the spot;
      same-tick `RemoveComponent(FoundingCandidate)`.

    ANTI-THRASH gates (three; see DECISIONS.md D071):
    1. Absorption-eligible emigrants (within OCCUPIED non-origin settlement
       absorption radius AND past depart-tick gate) are EXCLUDED from
       candidate eligibility — AbsorptionSystem will absorb them this
       tick; founding must NOT also fire.
    2. Disjoint cohorts within one run() via `claimed_emigrants` set —
       sorted candidate processing ensures the highest-`support_ticks`
       candidate (tiebreak lowest handle) wins any cohort overlap.
    3. Post-founding the new settlement is OCCUPIED immediately and
       excludes nearby emigrants on subsequent ticks via gate 1.

    Phase: RESOLUTION. Register AFTER `SettlementEmigrationSystem`,
    `ForagePressureSystem`, `AbsorptionSystem`, and `DeathSystem`. All
    same-phase systems read phase-start state, so the eligibility check
    in this system is the structural enforcement of "absorbed wins" /
    "death wins" — phase-ordering is correctness backup, not the gate.
    """

    phase = Phase.RESOLUTION
    reads = frozenset({
        Emigrating,
        Position,
        Vitality,
        SettlementIdentity,
        SettlementLifecycle,
        FoundingCandidate,
        AbsorbedFrom,
        ResidentOf,
    })
    writes = frozenset({
        FoundingCandidate,
        Emigrating,
        ResidentOf,
        FoundedBy,
        AbsorbedFrom,
        # SettlementIdentity / SettlementLifecycle / SettlementStress /
        # PartOfSettlement / Stockpile / Position are written via
        # CreateEntity (entity-level mutations); per existing convention
        # (see DeathSystem.writes), entity-level writes are NOT listed
        # in `writes`.
    })
    emits = frozenset({"settlement_founded"})
    consumes = frozenset()

    def __init__(
        self,
        dwell_ticks: int = FOUNDING_DWELL_TICKS,
        min_cohort_size: int = FOUNDING_MIN_COHORT_SIZE,
        cluster_radius: int = FOUNDING_CLUSTER_RADIUS,
        absorption_radius: int = DEFAULT_ABSORPTION_RADIUS,
        min_depart_ticks: int = MIN_DEPART_TICKS_BEFORE_ABSORPTION,
    ) -> None:
        self.dwell_ticks = dwell_ticks
        self.min_cohort_size = min_cohort_size
        self.cluster_radius = cluster_radius
        self.absorption_radius = absorption_radius
        self.min_depart_ticks = min_depart_ticks

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        # 1. Collect OCCUPIED sites for D070-eligibility check.
        occupied: list[tuple] = []
        for site, life in ctx.world.query(SettlementLifecycle):
            if life.status != SettlementStatus.OCCUPIED:
                continue
            site_pos = ctx.world.get_component(site, Position)
            if site_pos is None:
                continue
            occupied.append((site, site_pos))
        occupied.sort(key=lambda t: (t[0].id, t[0].generation))

        # 2. Build basic-eligibility map for emigrants:
        #    alive, has Position+Vitality, past depart-tick gate, NOT
        #    D070-eligible (anti-thrash gate 1).
        eligible_basic: dict = {}
        for handle, emig in ctx.world.query(Emigrating):
            vit = ctx.world.get_component(handle, Vitality)
            pos = ctx.world.get_component(handle, Position)
            if vit is None or pos is None or vit.value <= 0:
                continue
            if ctx.tick - emig.departed_tick < self.min_depart_ticks:
                continue
            d070_eligible = False
            for site, site_pos in occupied:
                if site == emig.origin_site:
                    continue
                cheb = max(abs(pos.x - site_pos.x), abs(pos.y - site_pos.y))
                if cheb <= self.absorption_radius:
                    d070_eligible = True
                    break
            if d070_eligible:
                continue
            eligible_basic[handle] = (emig, pos, vit)

        eligible_handles = sorted(
            eligible_basic.keys(),
            key=lambda h: (h.id, h.generation),
        )

        # 3. Candidate-eligibility: ≥(min_cohort_size - 1) nearby peers in
        #    eligible_basic within Chebyshev-cluster_radius.
        candidate_eligible: dict = {}
        for h in eligible_handles:
            _, pos, _ = eligible_basic[h]
            cnt = 0
            for h2 in eligible_handles:
                if h2 == h:
                    continue
                _, p2, _ = eligible_basic[h2]
                cheb = max(abs(pos.x - p2.x), abs(pos.y - p2.y))
                if cheb <= self.cluster_radius:
                    cnt += 1
                    # Early-exit: enough peers found.
                    if cnt >= self.min_cohort_size - 1:
                        break
            candidate_eligible[h] = cnt >= self.min_cohort_size - 1

        # 4. Compute would-be next-tick support_ticks for candidate-eligible
        #    emigrants. Non-candidate-eligible emigrants get 0 (they will
        #    lapse below if they hold a FoundingCandidate).
        new_support_ticks: dict = {}
        for h in eligible_handles:
            if not candidate_eligible[h]:
                new_support_ticks[h] = 0
                continue
            existing = ctx.world.get_component(h, FoundingCandidate)
            new_support_ticks[h] = (
                existing.support_ticks + 1 if existing is not None else 1
            )

        # 5. FIRE founding for candidates whose new_support_ticks >= dwell.
        #    Process in order: highest support, tiebreak lowest handle.
        firing: list = [
            (h, new_support_ticks[h])
            for h in eligible_handles
            if candidate_eligible[h]
            and new_support_ticks[h] >= self.dwell_ticks
        ]
        firing.sort(key=lambda t: (-t[1], t[0].id, t[0].generation))

        out: list[Command] = []
        claimed: set = set()  # cohort members of FIRED foundings this tick
        for founder, _supp in firing:
            if founder in claimed:
                continue
            f_emig, f_pos, _ = eligible_basic[founder]
            cohort = [founder]
            for h in eligible_handles:
                if h == founder or h in claimed:
                    continue
                _, p2, _ = eligible_basic[h]
                cheb = max(abs(f_pos.x - p2.x), abs(f_pos.y - p2.y))
                if cheb <= self.cluster_radius:
                    cohort.append(h)
            if len(cohort) < self.min_cohort_size:
                # Cohort lost too many members to claims this tick; skip.
                continue
            for h in cohort:
                claimed.add(h)

            cohort_positions = [
                (eligible_basic[h][1].x, eligible_basic[h][1].y)
                for h in cohort
            ]
            medoid_idx = self._chebyshev_medoid_index(cohort_positions, cohort)
            medoid_x, medoid_y = cohort_positions[medoid_idx]

            site_components = (
                Position(medoid_x, medoid_y),
                SettlementIdentity(
                    name=f"Founded_{founder.id}_t{ctx.tick}",
                    founded_at_tick=ctx.tick,
                    founded_by_event=-1,
                    initial_residents=len(cohort),
                ),
                SettlementLifecycle(
                    status=SettlementStatus.OCCUPIED,
                    since_tick=ctx.tick,
                    caused_by_event=-1,
                ),
                SettlementStress(level=0),
            )
            stockpile_components = (
                Position(medoid_x, medoid_y),
                PartOfSettlement(settlement=Ref("site")),
                Stockpile(resource_kind="forage", quantity=0),
            )
            mutations: list = [
                CreateEntity(components=site_components, key="site"),
                CreateEntity(components=stockpile_components, key="stockpile"),
            ]
            for member in cohort:
                mutations.append(RemoveComponent(member, Emigrating))
                mutations.append(AddComponent(
                    member, ResidentOf(settlement=Ref("site")),
                ))
                mutations.append(AddComponent(
                    member, FoundedBy(site=Ref("site"), founded_tick=ctx.tick),
                ))
                # Lapse the candidate component if present (founder always
                # has it at >=dwell_ticks-1; cohort latecomers may not).
                if ctx.world.has_component(member, FoundingCandidate):
                    mutations.append(RemoveComponent(member, FoundingCandidate))
                # Preserve invariant: a founder cannot also carry stale
                # AbsorbedFrom from a prior absorption. Mirrors D065
                # emigration's AbsorbedFrom cleanup.
                if ctx.world.has_component(member, AbsorbedFrom):
                    mutations.append(RemoveComponent(member, AbsorbedFrom))
            out.append(LinkedAction(
                event=EmitEvent(
                    kind="settlement_founded",
                    actor=founder,
                    subjects=tuple(cohort),
                    location=(medoid_x, medoid_y),
                    payload={
                        "site_id": Ref("site"),
                        "stockpile_id": Ref("stockpile"),
                        "founder_id": (founder.id, founder.generation),
                        "cohort_ids": [
                            (h.id, h.generation) for h in cohort
                        ],
                        "founded_tick": ctx.tick,
                        "medoid_coord": (medoid_x, medoid_y),
                    },
                ),
                mutations=tuple(mutations),
            ))

        # 6. Non-firing candidates: increment / add / lapse.
        for h in eligible_handles:
            if h in claimed:
                continue
            existing = ctx.world.get_component(h, FoundingCandidate)
            if candidate_eligible[h]:
                target = new_support_ticks[h]
                if target >= self.dwell_ticks:
                    # Was a firing candidate that lost cohort to claims.
                    # Leave at phase-start support_ticks; next tick try again.
                    continue
                if existing is None:
                    out.append(AddComponent(h, FoundingCandidate(
                        support_ticks=target,
                        since_tick=ctx.tick,
                    )))
                elif existing.support_ticks != target:
                    out.append(UpdateComponent(
                        h, replace(existing, support_ticks=target),
                    ))
            else:
                if existing is not None:
                    out.append(RemoveComponent(h, FoundingCandidate))

        # 7. Orphan-candidate lapse: any FoundingCandidate holder NOT in
        #    eligible_basic (no Emigrating, dead, etc.) AND not claimed.
        #    Skip dying entities — DestroyEntity will clean up naturally
        #    and queueing RemoveComponent on a soon-to-be-destroyed entity
        #    would raise during commit.
        for h, _fc in ctx.world.query(FoundingCandidate):
            if h in eligible_basic or h in claimed:
                continue
            vit = ctx.world.get_component(h, Vitality)
            if vit is None or vit.value <= 0:
                continue
            out.append(RemoveComponent(h, FoundingCandidate))

        return out

    @staticmethod
    def _chebyshev_medoid_index(positions: list, handles: list) -> int:
        """Return index of position that minimizes max chebyshev distance
        to all positions; tiebreak by min total chebyshev distance; final
        tiebreak by lowest (handle.id, handle.generation).

        Integer-only arithmetic. Always lands on an actual cohort member
        coord (not a centroid that could fall on an unoccupied tile).
        """
        best_score = None
        best_idx = -1
        for i, (x, y) in enumerate(positions):
            max_cheb = 0
            total_cheb = 0
            for j, (ox, oy) in enumerate(positions):
                if i == j:
                    continue
                cheb = max(abs(x - ox), abs(y - oy))
                if cheb > max_cheb:
                    max_cheb = cheb
                total_cheb += cheb
            h = handles[i]
            score = (max_cheb, total_cheb, h.id, h.generation)
            if best_score is None or score < best_score:
                best_score = score
                best_idx = i
        return best_idx
