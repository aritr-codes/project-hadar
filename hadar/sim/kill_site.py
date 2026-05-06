"""Kill-site memory (D040, D048, D049, D050, D051).

Three pieces:

- `KillSiteMemoryWriterSystem` (BOOKKEEPING): walks this-tick `died` events,
  follows `direct_causes` to find all `wounded` events that contributed (D031
  aggregation), and credits ALL contributors named in each wounded event's
  `contributors` payload — not only the primary `actor`. This is the D040
  pack-attack faithfulness rule: a wolf that contributed 30% of damage gets
  the same kill-site memory entry as the wolf that landed the killing blow.

- `kill_site_score(...)`: pure function over a candidate position. Per D049,
  recency-weighted density with reinforcement: each `KillRecord` contributes
  weight that decays by age and stacks within a zone (D050: zone, not exact
  tile). Per D051, conspecific crowding subtracts a penalty so D031 pack
  credit does not amplify clustering.

- `MemorySearchMovementSystem` (ACTION, D048 priority slot 4): hungry, untargeted
  predators with no immediate prey in sight nudge one tile toward the highest-
  scoring 8-neighbor. PursuitTarget semantics are preserved — coordinates are
  NEVER valid targets (D048). Sated predators ignore memory entirely (D028
  satiation gate extended to memory consultation).
"""

from dataclasses import replace
from typing import TYPE_CHECKING, Iterable

from ..command import (
    AddComponent,
    Command,
    EmitEvent,
    LinkedAction,
    UpdateComponent,
)
from ..entity import EntityHandle
from ..phase import Phase
from ..system import System, SystemContext
from ..terrain import TerrainGrid
from .components import (
    FATIGUE_MAX,
    Fatigue,
    Hunger,
    KillRecord,
    KillSiteMemory,
    Position,
    Predator,
    PursuitTarget,
    Senses,
    SpeciesId,
    SpeciesTraits,
    Vitality,
)
from .movement import DEFAULT_FATIGUE_COST_PER_STEP
from .perception import can_perceive, is_prey_candidate
from .spatial import any_eligible_food_at_tile, build_index, neighbors_within
from .templates import is_sated

if TYPE_CHECKING:
    from ..world import World

# D049 tunable constants — starting numbers for phase 2 smoke testing.
DEFAULT_RECENCY_HALF_LIFE: int = 4320  # ~6 months at 1 tick/hour; record fully
                                       # decays by 2× this (1 year)
DEFAULT_KILL_ZONE_RADIUS: int = 3       # D050: concentric pull within Chebyshev 3
DEFAULT_CROWDING_RADIUS: int = 4        # D051: count conspecifics within
DEFAULT_CROWDING_WEIGHT: int = 200      # per conspecific; tunable; see D051
DEFAULT_KILLS_MAX: int = 16             # D040 schema cap


class KillSiteMemoryWriterSystem(System):
    """BOOKKEEPING: append a KillRecord to every contributor for each kill.

    Walks `died` events emitted this tick. For each, follows `direct_causes`
    to the wounded event(s); reads the wounded event's `contributors` payload
    list (D031 aggregation makes one wounded event with N contributors); and
    appends a KillRecord on each contributor's `KillSiteMemory`.

    Pruning per D040 cap: when records exceed max_records, drop entries with
    the lowest `kill_site_score` contribution (currently approximated by
    oldest-tick — phase-3 may refine when memory pressure is observed).
    """
    phase = Phase.BOOKKEEPING
    reads = frozenset({Predator, KillSiteMemory, SpeciesId, SpeciesTraits, Position, Senses})
    writes = frozenset({KillSiteMemory})
    emits = frozenset()
    consumes = frozenset({"died", "wounded"})

    def __init__(self, max_records: int = DEFAULT_KILLS_MAX) -> None:
        self.max_records = max_records

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        # Group new KillRecords by actor so multiple kills in the same tick
        # all land in one merged update.
        new_by_actor: dict[EntityHandle, list[KillRecord]] = {}
        for died_ev in ctx.world.ledger.by_tick(ctx.tick):
            if died_ev.kind != "died":
                continue
            if not died_ev.direct_causes:
                continue  # non-predation deaths have no wounded events
            location = died_ev.location or (0, 0)
            payload = dict(died_ev.payload)
            subject_kind = str(payload.get("species", "unknown"))
            for cause_id in died_ev.direct_causes:
                wounded = ctx.world.ledger.get(cause_id)
                if wounded.kind != "wounded":
                    continue
                wounded_payload = dict(wounded.payload)
                contributors = wounded_payload.get("contributors", ())
                # `contributors` is a tuple of (id, generation) tuples.
                contributor_keys: set = set()
                for raw in contributors:
                    contributor = EntityHandle(raw[0], raw[1])
                    contributor_keys.add((raw[0], raw[1]))
                    if not ctx.world.entities.is_alive(contributor):
                        continue
                    if not ctx.world.has_component(contributor, Predator):
                        continue
                    record = KillRecord(
                        event_id=died_ev.id,
                        kill_tick=ctx.tick,
                        location=location,
                        subject_kind=subject_kind,
                    )
                    new_by_actor.setdefault(contributor, []).append(record)
                # D058: pack-audible kill broadcast. Pack carnivores of same
                # species, alive, within their own hearing_radius of the kill
                # site, hear the takedown and gain a KillRecord. D040 pack
                # faithfulness preserved (contributors still credited above);
                # D058 adds the non-attacking pack peers as listeners. Routes
                # them toward productive carcass zones via D048's
                # MemorySearchMovementSystem. D051 still spaces them out at
                # the score level so this does not become a convoy.
                if not contributors:
                    continue
                killer_handle = EntityHandle(contributors[0][0], contributors[0][1])
                killer_traits = ctx.world.get_component(killer_handle, SpeciesTraits)
                killer_species = ctx.world.get_component(killer_handle, SpeciesId)
                if killer_traits is None or killer_species is None:
                    continue
                if killer_traits.sociality != "pack":
                    continue
                kx, ky = location
                for listener, sid in ctx.world.query(SpeciesId):
                    if sid.name != killer_species.name:
                        continue
                    if (listener.id, listener.generation) in contributor_keys:
                        continue
                    if not ctx.world.entities.is_alive(listener):
                        continue
                    if not ctx.world.has_component(listener, Predator):
                        continue
                    listener_traits = ctx.world.get_component(listener, SpeciesTraits)
                    listener_senses = ctx.world.get_component(listener, Senses)
                    listener_pos = ctx.world.get_component(listener, Position)
                    if (
                        listener_traits is None
                        or listener_senses is None
                        or listener_pos is None
                    ):
                        continue
                    if listener_traits.sociality != "pack":
                        continue
                    d = max(abs(listener_pos.x - kx), abs(listener_pos.y - ky))
                    if d > listener_senses.hearing_radius:
                        continue
                    record = KillRecord(
                        event_id=died_ev.id,
                        kill_tick=ctx.tick,
                        location=location,
                        subject_kind=subject_kind,
                    )
                    new_by_actor.setdefault(listener, []).append(record)

        out: list[Command] = []
        for actor in sorted(new_by_actor.keys(), key=lambda h: (h.id, h.generation)):
            new_records = new_by_actor[actor]
            existing = ctx.world.get_component(actor, KillSiteMemory)
            if existing is None:
                merged_records = self._prune(new_records)
                out.append(AddComponent(actor, KillSiteMemory(records=merged_records)))
            else:
                combined = list(existing.records) + new_records
                merged_records = self._prune(combined)
                out.append(UpdateComponent(actor, KillSiteMemory(records=merged_records)))
        return out

    def _prune(self, records: list[KillRecord]) -> tuple[KillRecord, ...]:
        if len(records) <= self.max_records:
            ordered = sorted(records, key=lambda r: r.kill_tick)
            return tuple(ordered)
        # Keep the most recent max_records; oldest first stable order kept.
        ordered = sorted(records, key=lambda r: r.kill_tick, reverse=True)
        kept = ordered[: self.max_records]
        kept.sort(key=lambda r: r.kill_tick)
        return tuple(kept)


def kill_site_score(
    world: "World",
    predator: EntityHandle,
    candidate_pos: tuple[int, int],
    *,
    half_life_ticks: int = DEFAULT_RECENCY_HALF_LIFE,
    zone_radius: int = DEFAULT_KILL_ZONE_RADIUS,
    crowding_radius: int = DEFAULT_CROWDING_RADIUS,
    crowding_weight: int = DEFAULT_CROWDING_WEIGHT,
) -> int:
    """D049 + D050 + D051: positive score for memory-attractive moves.

    Returns 0 if the predator has no KillSiteMemory or if every contribution
    is below floor. Higher score = more attractive next tile.

    Recency: `recency_weight = max(0, 2 * half_life - age_ticks)`; linear
    decay so a freshly-recorded kill contributes `2 * half_life` and fades to
    zero by `2 * half_life` ticks of age.

    Zone: concentric kernel within `zone_radius` (Chebyshev). Contribution
    is `(zone_radius + 1 - chebyshev_distance)` so center-of-zone scores
    higher than zone edge.

    Crowding (D051): subtract `crowding_weight × N_conspecifics` within
    `crowding_radius` of the candidate. Same-species check via SpeciesId,
    so the rule generalizes correctly when phase 3 adds bear etc.
    """
    memory = world.get_component(predator, KillSiteMemory)
    if memory is None or not memory.records:
        return 0
    score = 0
    cx, cy = candidate_pos
    for record in memory.records:
        age = world.tick - record.kill_tick
        recency = 2 * half_life_ticks - age
        if recency <= 0:
            continue
        kx, ky = record.location
        d = max(abs(cx - kx), abs(cy - ky))
        if d > zone_radius:
            continue
        zone_weight = zone_radius + 1 - d  # in [1, zone_radius+1]
        score += recency * zone_weight
    if score <= 0:
        return 0
    # D051: subtract conspecific crowding. Sample only when score > 0 — saves
    # the cost on creatures that wouldn't move via memory anyway.
    pred_species = world.get_component(predator, SpeciesId)
    if pred_species is not None:
        index = build_index(world)
        crowd = 0
        for nbr in neighbors_within(world, index, cx, cy, crowding_radius):
            if nbr == predator:
                continue
            sid = world.get_component(nbr, SpeciesId)
            if sid is None or sid.name != pred_species.name:
                continue
            crowd += 1
        score -= crowding_weight * crowd
    return max(0, score)


class MemorySearchMovementSystem(System):
    """ACTION (priority slot 4 per D048): hungry-only kill-site memory bias.

    Runs AFTER PursuitMovementSystem and BEFORE WanderSystem. Skip a creature
    that:
      - is dead / fatigue-pinned,
      - has no Predator component (no kills_made → no memory),
      - is sated (D028 → D048 sated gate),
      - has a PursuitTarget (immediate prey wins),
      - has eligible prey within sight (D027 perception predicate; immediate
        sighting overrides memory),
      - or is on a tile with eligible food (let EatingSystem handle).

    For survivors, scores each 8-neighbor + the current tile via
    `kill_site_score`. Picks the highest-scoring move; deterministic tiebreak
    by direction order. Does nothing if max score is 0 (WanderSystem then
    handles).

    Per D048, this is a one-step nudge per tick, never a committed coord-target.
    """
    phase = Phase.ACTION
    reads = frozenset({
        Position,
        Vitality,
        Fatigue,
        Predator,
        PursuitTarget,
        Senses,
        SpeciesTraits,
        SpeciesId,
        KillSiteMemory,
        Hunger,
    })
    writes = frozenset({Position, Fatigue})
    emits = frozenset({"memory_search_step"})
    consumes = frozenset()

    def __init__(self, fatigue_cost: int = DEFAULT_FATIGUE_COST_PER_STEP) -> None:
        self.fatigue_cost = fatigue_cost

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        terrain: TerrainGrid | None = ctx.world.get_resource(TerrainGrid)
        if terrain is None:
            return ()
        index = build_index(ctx.world)
        out: list[Command] = []
        for handle, pos, vit, fat, pred, senses in ctx.world.query(
            Position, Vitality, Fatigue, Predator, Senses
        ):
            if vit.value <= 0:
                continue
            if fat.value >= FATIGUE_MAX:
                continue
            hunger = ctx.world.get_component(handle, Hunger)
            if is_sated(ctx.tick, pred, hunger):
                continue
            if ctx.world.has_component(handle, PursuitTarget):
                continue
            if any_eligible_food_at_tile(ctx.world, handle, pos, index):
                continue
            if self._has_prey_in_sight(ctx.world, handle, pos, senses, index):
                continue
            memory = ctx.world.get_component(handle, KillSiteMemory)
            if memory is None or not memory.records:
                continue

            best_score = 0
            best_move: tuple[int, int] | None = None
            # Deterministic neighbor iteration: 8-neighbors in (dx, dy) order.
            # Same tile not considered — staying put scores zero benefit.
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nx, ny = pos.x + dx, pos.y + dy
                    if not terrain.in_bounds(nx, ny):
                        continue
                    if not terrain.tile_at(nx, ny).traversable:
                        continue
                    score = kill_site_score(ctx.world, handle, (nx, ny))
                    if score > best_score:
                        best_score = score
                        best_move = (nx, ny)
            if best_move is None or best_score == 0:
                continue
            nx, ny = best_move
            new_pos = replace(pos, x=nx, y=ny)
            new_fat = replace(fat, value=min(FATIGUE_MAX, fat.value + self.fatigue_cost))
            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="memory_search_step",
                        actor=handle,
                        location=(nx, ny),
                        payload={
                            "from_x": pos.x,
                            "from_y": pos.y,
                            "score": best_score,
                        },
                    ),
                    mutations=(
                        UpdateComponent(handle, new_pos),
                        UpdateComponent(handle, new_fat),
                    ),
                )
            )
        return out

    @staticmethod
    def _has_prey_in_sight(
        world: "World",
        predator: EntityHandle,
        pos: Position,
        senses: Senses,
        index: dict,
    ) -> bool:
        r = senses.sight_radius
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                cell = index.get((pos.x + dx, pos.y + dy), ())
                for cand in cell:
                    if not is_prey_candidate(world, predator, cand):
                        continue
                    if not can_perceive(world, predator, cand):
                        continue
                    return True
        return False
