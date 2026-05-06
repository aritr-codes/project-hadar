"""Forage patches and regrowth (D024) + overharvest damage (D067).

ForagePatch entities are aggregate plant cover at one productive tile, not
individual plants. The patch persists; biomass=0 is "fully grazed", and
ForageGrowthSystem regrows it. Phase 1 forage cannot die from over-grazing.

D067: per-patch overharvest is tracked in a separate `ForageDamage` component.
`ForagePressureSystem` (RESOLUTION) reads this-tick `forage_extracted` events
from both extractors (settlement harvest + creature grazing), accumulates
`pressure_debt` per patch, and climbs `severity` past a debt threshold.
`ForageGrowthSystem` (BOOKKEEPING) multiplies its computed growth by
`(SEVERITY_CAP - severity) / SEVERITY_CAP`, so a damaged patch regrows slower.
Recovery is linear: zero-debt ticks decay severity back toward zero.

Spawn rule: at world init, walk the terrain grid; for any tile where
`is_arable(tile)` or `is_fertile(tile)`, spawn one ForagePatch. Per-tile keyed
RNG provides D023 individual variation (different starting biomass / regrow
phase per patch).
"""

from dataclasses import dataclass, replace
from typing import Iterable

from .. import biome
from ..command import AddComponent, Command, UpdateComponent
from ..clock import Season, season_of, clock_at
from ..entity import EntityHandle
from ..phase import Phase
from ..rng import keyed_rng
from ..system import System, SystemContext
from ..terrain import NONNEG_TRAIT_MAX, TerrainGrid
from ..world import World
from .components import Edible, Forage, Position, SiteMark

# Soil enrichment tuning. SiteMark.strength contributes to a regrowth
# multiplier on the underlying tile. Tunable; not locked as a decision.
ENRICHMENT_DIVISOR: int = 80      # strength/divisor → percentage points added
ENRICHMENT_CAP_PERCENT: int = 50  # max added percentage (+50% regrow at saturation)

# D067 overharvest damage tuning. Soft constants — smoke calls direction.
# Threshold: when accumulated pressure_debt exceeds this percentage of the
# patch's max_biomass, severity climbs. Recovery: when debt is at zero,
# severity decays. Saturation cap is 10000 (basis points scale; 10000 = full
# damage = zero growth).
DAMAGE_DEBT_THRESHOLD_PCT_OF_MAX: int = 50  # debt > 50% of max_biomass climbs severity
SEVERITY_INCREMENT: int = 100               # per over-threshold tick
SEVERITY_DECAY: int = 50                    # per zero-debt tick
SEVERITY_CAP: int = 10000                   # saturation; multiplies growth as (CAP-severity)/CAP


@dataclass(frozen=True, slots=True)
class ForageDamage:
    """D067 per-patch overharvest state.

    Component is truth, ledger is proof: current damage state lives on the
    patch entity; the ledger is the historical record of `forage_extracted`
    events. ForageGrowthSystem multiplies its growth rate by
    (SEVERITY_CAP - severity) / SEVERITY_CAP. severity=0 → no penalty;
    severity=SEVERITY_CAP → zero growth this tick.

    `pressure_debt` accumulates biomass extracted above the patch's
    sustainable rate (= forage.regrow_rate at first lock). When debt
    exceeds `DAMAGE_DEBT_THRESHOLD_PCT_OF_MAX` of max_biomass, severity
    climbs by SEVERITY_INCREMENT per tick. When debt is zero AND severity
    is positive, severity decays by SEVERITY_DECAY per tick (linear
    recovery, no permanent floor).

    `caused_by_event` references the `forage_extracted` ledger event that
    pushed debt over threshold for the first time in the current damage
    period. Reset to -1 when severity returns to zero. Used by narrative
    consumers (witness, faction history) to walk back to a cause; not read
    by ForagePressureSystem itself.

    `last_pressure_tick` is diagnostic only — last tick that any extraction
    landed on this patch. Useful for debugging stale damage state.
    """
    severity: int
    pressure_debt: int
    last_pressure_tick: int
    caused_by_event: int


def spawn_forage_patches(world: World, seed: int) -> int:
    """Stage forage patches at world init. Returns count spawned.

    Use only before tick 0 (bypasses the mutation log; same rule as
    spawn_creature in templates.py).
    """
    terrain = world.get_resource(TerrainGrid)
    if terrain is None:
        return 0
    count = 0
    for x, y, tile in terrain.iter_tiles():
        if not (biome.is_arable(tile) or biome.is_fertile(tile)):
            continue
        rng = keyed_rng(seed, "forage.spawn", 0, x, y)
        # max_biomass scales with tile fertility: a richer tile sustains more grass.
        max_biomass = (rng.randint(2000, 5000) * tile.fertility) // NONNEG_TRAIT_MAX
        if max_biomass < 200:
            continue  # not productive enough to bother modeling
        initial_biomass = rng.randint(0, max_biomass)
        regrow_rate = max(5, max_biomass // 100)
        season_winter = rng.randint(10, 40)

        handle = world.entities.create()
        position = Position(x=x, y=y)
        forage = Forage(
            max_biomass=max_biomass,
            regrow_rate=regrow_rate,
            season_modifier_winter=season_winter,
        )
        edible = Edible(
            biomass=initial_biomass,
            nutrition_per_biomass=10,
            edible_by=("herbivore", "omnivore"),
            consume_range=0,
        )
        world.components.setdefault(Position, {})[handle] = position
        world.components.setdefault(Forage, {})[handle] = forage
        world.components.setdefault(Edible, {})[handle] = edible
        count += 1
    return count


class ForageGrowthSystem(System):
    """Regrow biomass on each ForagePatch (D024 + D067 damage scaling).

    Effective regrowth = base_rate × fertility_factor × season_factor ×
    enrichment_factor × damage_factor. fertility_factor reads the tile
    beneath the patch. season_factor is 100 in spring/summer/autumn and
    `forage.season_modifier_winter` in winter. enrichment_factor scales by
    total SiteMark.strength on the same tile, capped at +ENRICHMENT_CAP_PERCENT.
    damage_factor (D067): if patch has `ForageDamage`, growth is multiplied
    by (SEVERITY_CAP - severity) / SEVERITY_CAP. severity=10000 → zero growth.

    Phase: BOOKKEEPING. Two-pass commit means damage written by
    `ForagePressureSystem` (RESOLUTION) on this tick is visible here.
    """
    phase = Phase.BOOKKEEPING
    reads = frozenset({Position, Forage, Edible, SiteMark})
    writes = frozenset({Edible})
    emits = frozenset()
    consumes = frozenset()

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        terrain: TerrainGrid | None = ctx.world.get_resource(TerrainGrid)
        if terrain is None:
            return ()
        season = season_of(clock_at(ctx.tick).day)

        # Precompute total SiteMark.strength per tile for soil enrichment lookup.
        enrichment_at: dict[tuple[int, int], int] = {}
        for h, mark in ctx.world.query(SiteMark):
            mark_pos = ctx.world.get_component(h, Position)
            if mark_pos is None:
                continue
            key = (mark_pos.x, mark_pos.y)
            enrichment_at[key] = enrichment_at.get(key, 0) + mark.strength

        out: list[Command] = []
        for handle, pos, forage, edible in ctx.world.query(Position, Forage, Edible):
            if edible.biomass >= forage.max_biomass:
                continue
            if not terrain.in_bounds(pos.x, pos.y):
                continue
            tile = terrain.tile_at(pos.x, pos.y)
            fertility_factor = tile.fertility  # 0..10000
            season_factor = forage.season_modifier_winter if season is Season.WINTER else 100
            enrichment_strength = enrichment_at.get((pos.x, pos.y), 0)
            enrichment_bonus = min(
                ENRICHMENT_CAP_PERCENT,
                enrichment_strength // ENRICHMENT_DIVISOR,
            )
            enrichment_factor = 100 + enrichment_bonus
            grew = (
                forage.regrow_rate
                * fertility_factor
                * season_factor
                * enrichment_factor
            ) // (10000 * 100 * 100)
            if grew <= 0:
                continue
            damage = ctx.world.get_component(handle, ForageDamage)
            if damage is not None and damage.severity > 0:
                grew = (grew * (SEVERITY_CAP - damage.severity)) // SEVERITY_CAP
                if grew <= 0:
                    continue
            new_biomass = min(forage.max_biomass, edible.biomass + grew)
            if new_biomass == edible.biomass:
                continue
            out.append(UpdateComponent(handle, replace(edible, biomass=new_biomass)))
        return out


class ForagePressureSystem(System):
    """D067: per-patch overharvest accumulator and recovery.

    Reads this-tick `forage_extracted` events from BOTH extractors
    (`SettlementSubsistenceSystem._harvest`, `EatingSystem` forage path),
    aggregates extraction per patch, and updates `ForageDamage`:

    - delta = extracted_total - sustainable; sustainable = forage.regrow_rate.
    - pressure_debt += delta (clamped to [0, max_biomass]).
    - If pressure_debt > threshold (DAMAGE_DEBT_THRESHOLD_PCT_OF_MAX of max):
      severity climbs by SEVERITY_INCREMENT (saturated at SEVERITY_CAP).
    - If pressure_debt == 0 AND severity > 0: severity decays by SEVERITY_DECAY.
    - Else (debt > 0 but ≤ threshold): severity holds. Hysteresis is by
      design — extraction continuing at sub-threshold means scar persists
      but doesn't worsen.

    Phase: RESOLUTION. ACTION (extraction emits) → RESOLUTION (this writes
    damage) → BOOKKEEPING (ForageGrowthSystem reads damage). If this ran
    in BOOKKEEPING alongside growth, growth would see phase-start
    undamaged state — same-phase systems all read phase-start (Codex flag).

    Lazy component creation: patches without extraction this tick AND
    without existing ForageDamage are skipped. Patches with damage but no
    new extraction get recovery applied. Net: only patches that have ever
    been extracted carry a damage component.

    Determinism: per-patch aggregate iterates relevant patch handles in
    sorted order. Tie-breaking inside cause selection uses (-amount, -event_id)
    for largest-amount-first, latest-commit-first.
    """

    phase = Phase.RESOLUTION
    reads = frozenset({Forage, ForageDamage})
    writes = frozenset({ForageDamage})
    emits = frozenset()
    consumes = frozenset({"forage_extracted"})

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        # Aggregate per-patch extraction this tick.
        per_patch_total: dict = {}
        per_patch_events: dict = {}
        for ev in ctx.world.ledger.by_tick(ctx.tick):
            if ev.kind != "forage_extracted":
                continue
            if not ev.subjects:
                continue
            patch = ev.subjects[0]
            payload = dict(ev.payload)
            amt = payload.get("amount", 0)
            if amt <= 0:
                continue
            per_patch_total[patch] = per_patch_total.get(patch, 0) + amt
            per_patch_events.setdefault(patch, []).append((ev.id, amt))

        damage_store = ctx.world.components.get(ForageDamage, {}) or {}
        forage_store = ctx.world.components.get(Forage, {}) or {}

        # Relevant patches: those touched this tick OR carrying existing damage.
        relevant: set = set()
        relevant.update(per_patch_total.keys())
        relevant.update(damage_store.keys())

        out: list[Command] = []
        for ph in sorted(relevant, key=lambda h: (h.id, h.generation)):
            forage = forage_store.get(ph)
            if forage is None:
                continue  # patch entity may have been destroyed; defensive skip
            damage = damage_store.get(ph)
            extracted = per_patch_total.get(ph, 0)
            sustainable = forage.regrow_rate
            delta = extracted - sustainable

            if damage is None:
                old_debt = 0
                old_severity = 0
                old_caused = -1
                old_last_tick = -1
            else:
                old_debt = damage.pressure_debt
                old_severity = damage.severity
                old_caused = damage.caused_by_event
                old_last_tick = damage.last_pressure_tick

            new_debt = max(0, min(forage.max_biomass, old_debt + delta))
            threshold = (forage.max_biomass * DAMAGE_DEBT_THRESHOLD_PCT_OF_MAX) // 100

            if new_debt > threshold:
                new_severity = min(SEVERITY_CAP, old_severity + SEVERITY_INCREMENT)
            elif new_debt == 0 and old_severity > 0:
                new_severity = max(0, old_severity - SEVERITY_DECAY)
            else:
                new_severity = old_severity

            new_caused = old_caused
            if old_severity == 0 and new_severity > 0:
                events_this_tick = per_patch_events.get(ph, [])
                if events_this_tick:
                    events_this_tick.sort(key=lambda x: (-x[1], -x[0]))
                    new_caused = events_this_tick[0][0]
            elif old_severity > 0 and new_severity == 0:
                new_caused = -1

            new_last_tick = ctx.tick if extracted > 0 else old_last_tick

            if damage is None:
                if new_debt == 0 and new_severity == 0:
                    continue
                out.append(AddComponent(ph, ForageDamage(
                    severity=new_severity,
                    pressure_debt=new_debt,
                    last_pressure_tick=new_last_tick,
                    caused_by_event=new_caused,
                )))
            else:
                if (new_debt == old_debt
                        and new_severity == old_severity
                        and new_caused == old_caused
                        and new_last_tick == old_last_tick):
                    continue
                out.append(UpdateComponent(ph, ForageDamage(
                    severity=new_severity,
                    pressure_debt=new_debt,
                    last_pressure_tick=new_last_tick,
                    caused_by_event=new_caused,
                )))
        return out


def count_forage_patches(world: World) -> int:
    """Diagnostic helper. Counts alive ForagePatch entities."""
    n = 0
    for handle, _ in world.query(Forage):
        n += 1
    return n


def forage_patch_handles_at(
    world: World, x: int, y: int
) -> list[EntityHandle]:
    """Return forage handles at this tile (typically 0 or 1)."""
    out: list[EntityHandle] = []
    for handle, pos in world.query(Position):
        if pos.x == x and pos.y == y and world.has_component(handle, Forage):
            out.append(handle)
    return out
