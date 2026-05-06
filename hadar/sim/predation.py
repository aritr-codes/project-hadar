"""Predation: target acquisition, pursuit, attack, escape.

Four systems:
- PredatorSystem (INTENT): for each unsated predator, validate or acquire a
  PursuitTarget. Per D032, do not acquire a new target if the predator is
  already on a tile with eligible Edible food.
- PursuitMovementSystem (ACTION): move predators toward their PursuitTarget;
  stay put if already same-tile. Costs Fatigue (per D032 — pursuit is not
  magic) and Hunger (per D015's unified scarce-resource framing).
- AttackSystem (ACTION): aggregate damage per prey across all attackers on
  the same tile (D031), emit one "wounded" event per prey, write one Vitality
  mutation per prey. Killing-blow attribution is derived deterministically
  from sorted contributors for the event payload only. Per D052, the wounded
  outcome_kind is one of `lethal | escaped | fatigue_aborted`. Attackers above
  ATTACK_ABORT_FATIGUE_THRESHOLD give up — they emit no damage and clear
  their own PursuitTarget.
- FleeReactionSystem (REACTION): prey that survived an `escaped` wound this
  tick moves one tile away from the attack location. Mechanical escape only;
  no prey-side memory writes (D052 reserves ExperienceMemory for phase 2.5+).

DeathSystem in RESOLUTION processes Vitality<=0 prey unchanged.
"""

from dataclasses import replace
from typing import Iterable

from ..command import (
    AddComponent,
    Command,
    EmitEvent,
    LinkedAction,
    RemoveComponent,
    UpdateComponent,
)
from ..phase import Phase
from ..system import System, SystemContext
from ..terrain import TerrainGrid
from .components import (
    FATIGUE_MAX,
    HUNGER_MAX,
    Edible,
    Fatigue,
    Hunger,
    Position,
    Predator,
    PursuitTarget,
    Senses,
    SpeciesTraits,
    Vitality,
)
from .movement import DEFAULT_FATIGUE_COST_PER_STEP
from .perception import can_perceive, is_prey_candidate
from .spatial import any_eligible_food_at_tile, build_index
from .templates import is_sated

DEFAULT_PURSUIT_HUNGER_COST: int = 20

# D052: attackers at or above this fatigue level fail their bite — no damage,
# they emit a `wounded` event with outcome `fatigue_aborted`, and they clear
# their own PursuitTarget (give up the chase). Tunable.
ATTACK_ABORT_FATIGUE_THRESHOLD: int = 8500

# D053: wounded prey whose CURRENT vitality (post-damage, this same tick) is
# below this threshold cannot displace via FleeReactionSystem — they "limp"
# in place, exposing themselves to next-tick same-tile bites without an
# interceding pursuit cycle. The `wounded` event fires with
# outcome="escape_blocked" (D056 unifies the no-displacement vocabulary).
# Independent dial from SATED_OVERRIDE_THRESHOLD (D054) and
# PACK_COORDINATION_THRESHOLD (D056). Smoke test calls direction.
LIMPING_VITALITY_THRESHOLD: int = 4000

# D056: when this many or more attackers land active hits on the same prey in
# a single tick, the prey's wounded outcome becomes "escape_blocked" instead
# of "escaped" (regardless of vitality). FleeReactionSystem skips displacement
# on escape_blocked; pursuit cycle does not reset. Lethal outcomes unchanged.
# Independent dial from D053 and D055.
PACK_COORDINATION_THRESHOLD: int = 2


class PredatorSystem(System):
    """INTENT: each unsated predator validates or acquires a PursuitTarget.

    Corpse-eating priority (D032): if the predator is on a tile with eligible
    Edible food, no new PursuitTarget is set; the predator will eat next ACTION.
    """
    phase = Phase.INTENT
    reads = frozenset({
        Position, Predator, PursuitTarget, Senses, SpeciesTraits, Vitality, Edible, Hunger,
    })
    writes = frozenset({PursuitTarget})
    emits = frozenset({"sighted_prey", "lost_target"})
    consumes = frozenset()

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        index = build_index(ctx.world)
        out: list[Command] = []

        for handle, predator, pos, senses, vit in ctx.world.query(
            Predator, Position, Senses, Vitality
        ):
            if vit.value <= 0:
                continue
            current = ctx.world.get_component(handle, PursuitTarget)
            hunger = ctx.world.get_component(handle, Hunger)

            if is_sated(ctx.tick, predator, hunger):
                if current is not None:
                    out.append(RemoveComponent(handle, PursuitTarget))
                continue

            # Validate existing target
            if current is not None:
                if (
                    not is_prey_candidate(ctx.world, handle, current.target_eid)
                    or not can_perceive(ctx.world, handle, current.target_eid)
                ):
                    out.append(
                        LinkedAction(
                            event=EmitEvent(
                                kind="lost_target",
                                actor=handle,
                                subjects=(current.target_eid,),
                                location=(pos.x, pos.y),
                            ),
                            mutations=(RemoveComponent(handle, PursuitTarget),),
                        )
                    )
                else:
                    continue  # keep current target
            # Corpse-eating priority — D032
            if any_eligible_food_at_tile(ctx.world, handle, pos, index):
                continue

            # Scan within sight_radius for nearest prey candidate.
            # Same-tile cells included — `is_prey_candidate` filters self.
            best: tuple[int, "EntityHandle"] | None = None  # (distance, handle)
            r = senses.sight_radius
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    cell = index.get((pos.x + dx, pos.y + dy), ())
                    for cand in cell:
                        if not is_prey_candidate(ctx.world, handle, cand):
                            continue
                        if not can_perceive(ctx.world, handle, cand):
                            continue
                        d = max(abs(dx), abs(dy))
                        if best is None or d < best[0] or (
                            d == best[0]
                            and (cand.id, cand.generation) < (best[1].id, best[1].generation)
                        ):
                            best = (d, cand)

            if best is not None:
                _, prey = best
                out.append(
                    LinkedAction(
                        event=EmitEvent(
                            kind="sighted_prey",
                            actor=handle,
                            subjects=(prey,),
                            location=(pos.x, pos.y),
                            payload={"distance": best[0]},
                        ),
                        mutations=(AddComponent(handle, PursuitTarget(prey, ctx.tick)),),
                    )
                )
        return out


class PursuitMovementSystem(System):
    """ACTION: predators with PursuitTarget step toward their target.

    Skips if already same-tile (AttackSystem handles). Costs Fatigue (per D032,
    pursuit is not magic) and `pursuit_hunger_cost` (per D015 unified framing).
    """
    phase = Phase.ACTION
    reads = frozenset({Position, PursuitTarget, Vitality, Fatigue, Hunger, SpeciesTraits})
    writes = frozenset({Position, Fatigue, Hunger})
    emits = frozenset({"pursued"})
    consumes = frozenset()

    def __init__(
        self,
        fatigue_cost: int = DEFAULT_FATIGUE_COST_PER_STEP,
        pursuit_hunger_cost: int = DEFAULT_PURSUIT_HUNGER_COST,
    ) -> None:
        self.fatigue_cost = fatigue_cost
        self.pursuit_hunger_cost = pursuit_hunger_cost

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        terrain: TerrainGrid | None = ctx.world.get_resource(TerrainGrid)
        if terrain is None:
            return ()
        out: list[Command] = []
        for handle, pos, target, vit, fat, hunger in ctx.world.query(
            Position, PursuitTarget, Vitality, Fatigue, Hunger
        ):
            if vit.value <= 0:
                continue
            if fat.value >= FATIGUE_MAX:
                continue
            target_pos = ctx.world.get_component(target.target_eid, Position)
            if target_pos is None:
                continue
            if pos.x == target_pos.x and pos.y == target_pos.y:
                continue  # same tile — let AttackSystem fire
            dx = 0 if target_pos.x == pos.x else (1 if target_pos.x > pos.x else -1)
            dy = 0 if target_pos.y == pos.y else (1 if target_pos.y > pos.y else -1)
            nx, ny = pos.x + dx, pos.y + dy
            if not terrain.in_bounds(nx, ny):
                continue
            tile = terrain.tile_at(nx, ny)
            if not tile.traversable:
                continue
            new_pos = replace(pos, x=nx, y=ny)
            new_fat = replace(fat, value=min(FATIGUE_MAX, fat.value + self.fatigue_cost))
            new_hunger = replace(
                hunger, value=min(HUNGER_MAX, hunger.value + self.pursuit_hunger_cost)
            )
            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="pursued",
                        actor=handle,
                        subjects=(target.target_eid,),
                        location=(nx, ny),
                    ),
                    mutations=(
                        UpdateComponent(handle, new_pos),
                        UpdateComponent(handle, new_fat),
                        UpdateComponent(handle, new_hunger),
                    ),
                )
            )
        return out


class AttackSystem(System):
    """ACTION: predators on same tile as their PursuitTarget deal damage.

    Gate-2 note (2026-05-03): predator-induced `wounded` events have empty
    `direct_causes` by design — the wounded event IS the originating attack
    in the predation pipeline (no separate `attack` event precedes it).
    Downstream `died.direct_causes -> wounded` chain (depth 1) is the natural
    causality depth for predator-induced deaths. Raid-induced wounds, by
    contrast, chain `wounded -> raid_initiated` (depth 2) because
    `RaidInitiationSystem` is the upstream INTENT-phase event that begets
    the REACTION-phase combat. The asymmetry is structural, not a wiring gap.

    Aggregates damage per prey across all attackers (D031). Emits one `wounded`
    event per prey with contributors list; commits one Vitality mutation per
    prey. Damage source is `SpeciesTraits.attack_damage` (D033).

    D052 outcome vocabulary on `wounded`:
    - `lethal`: aggregated damage drops Vitality to 0.
    - `escaped`: prey survives with Vitality > 0. FleeReactionSystem moves it.
    - `fatigue_aborted`: every co-located attacker has Fatigue at or above
      ATTACK_ABORT_FATIGUE_THRESHOLD; no damage is applied and the fatigued
      attackers clear their own PursuitTarget (give up the chase).
    Mixed bites — some attackers fatigued, some active — produce a single
    `lethal` or `escaped` wounded event for the active damage AND clear the
    fatigued attackers' PursuitTargets in the same LinkedAction.
    """
    phase = Phase.ACTION
    reads = frozenset({Position, PursuitTarget, Vitality, Fatigue, SpeciesTraits, Predator})
    writes = frozenset({Vitality, PursuitTarget})
    emits = frozenset({"wounded"})
    consumes = frozenset()

    def __init__(
        self,
        fatigue_abort_threshold: int = ATTACK_ABORT_FATIGUE_THRESHOLD,
    ) -> None:
        self.fatigue_abort_threshold = fatigue_abort_threshold

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        from ..entity import EntityHandle as _EH

        # Pass 1: separate co-located attackers by prey into active vs fatigued.
        active_by_prey: dict[_EH, list[tuple[_EH, int]]] = {}
        fatigued_by_prey: dict[_EH, list[_EH]] = {}
        for handle, pos, target, vit, traits in ctx.world.query(
            Position, PursuitTarget, Vitality, SpeciesTraits
        ):
            if vit.value <= 0:
                continue
            if traits.attack_damage <= 0:
                continue
            target_pos = ctx.world.get_component(target.target_eid, Position)
            if target_pos is None:
                continue
            if pos.x != target_pos.x or pos.y != target_pos.y:
                continue
            target_vit = ctx.world.get_component(target.target_eid, Vitality)
            if target_vit is None or target_vit.value <= 0:
                continue
            fat = ctx.world.get_component(handle, Fatigue)
            if fat is not None and fat.value >= self.fatigue_abort_threshold:
                fatigued_by_prey.setdefault(target.target_eid, []).append(handle)
                continue
            active_by_prey.setdefault(target.target_eid, []).append(
                (handle, traits.attack_damage)
            )

        # Pass 2: aggregate and emit
        out: list[Command] = []
        all_prey = sorted(
            set(active_by_prey) | set(fatigued_by_prey),
            key=lambda h: (h.id, h.generation),
        )
        for prey in all_prey:
            target_vit = ctx.world.get_component(prey, Vitality)
            if target_vit is None:
                continue
            prey_pos = ctx.world.get_component(prey, Position)
            location = (prey_pos.x, prey_pos.y) if prey_pos else None

            active = active_by_prey.get(prey, [])
            fatigued = sorted(
                fatigued_by_prey.get(prey, []),
                key=lambda h: (h.id, h.generation),
            )

            # Pursuit-clear mutations for fatigued attackers (deduped — the
            # same predator never appears in both active and fatigued).
            clear_targets: list[Command] = [
                RemoveComponent(a, PursuitTarget)
                for a in fatigued
                if ctx.world.get_component(a, PursuitTarget) is not None
            ]

            if not active:
                # Fatigue-only encounter: prey takes no damage, all attackers
                # give up. One `wounded` event with outcome `fatigue_aborted`.
                primary = fatigued[0]
                out.append(
                    LinkedAction(
                        event=EmitEvent(
                            kind="wounded",
                            actor=primary,
                            subjects=(prey,),
                            outcome_kind="fatigue_aborted",
                            location=location,
                            payload={
                                "total_damage": 0,
                                "contributor_count": len(fatigued),
                                "killing_blow_id": None,
                            },
                        ),
                        mutations=tuple(clear_targets),
                    )
                )
                continue

            active.sort(key=lambda t: (t[0].id, t[0].generation))
            total_damage = sum(d for _, d in active)
            new_value = max(0, target_vit.value - total_damage)
            killing_blow = None
            cumulative = 0
            for attacker, dmg in active:
                cumulative += dmg
                if cumulative >= target_vit.value and killing_blow is None:
                    killing_blow = attacker
                    break
            # D056 outcome resolution: lethal > escape_blocked > escaped.
            # escape_blocked covers BOTH the pack-coord case (≥2 attackers) AND
            # the D053 limping case (post-damage vitality below threshold).
            # FleeReactionSystem skips displacement on escape_blocked.
            if new_value <= 0:
                outcome = "lethal"
            elif (
                len(active) >= PACK_COORDINATION_THRESHOLD
                or new_value < LIMPING_VITALITY_THRESHOLD
            ):
                outcome = "escape_blocked"
            else:
                outcome = "escaped"
            mutations: list[Command] = [
                UpdateComponent(prey, replace(target_vit, value=new_value))
            ]
            mutations.extend(clear_targets)
            # D031/D040: contributors list in payload lets kill-site memory
            # credit every wounder, not only the primary actor. Sorted handle
            # tuples for deterministic serialization.
            contributors_payload = tuple(
                (a.id, a.generation) for a, _ in active
            )
            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="wounded",
                        actor=active[0][0],
                        subjects=(prey,),
                        outcome_kind=outcome,
                        location=location,
                        payload={
                            "total_damage": total_damage,
                            "contributor_count": len(active),
                            "contributors": contributors_payload,
                            "killing_blow_id": killing_blow.id if killing_blow else None,
                            "fatigue_aborted_count": len(fatigued),
                        },
                    ),
                    mutations=tuple(mutations),
                )
            )
        return out


class FleeReactionSystem(System):
    """REACTION: prey survives an `escaped` wound and moves one tile away.

    Reads this-tick `wounded` events with outcome_kind="escaped"; for each
    prey subject, picks an 8-neighbor tile that maximizes distance from the
    attack location, gated by terrain (in_bounds + traversable). If no
    traversable escape tile exists, the prey stays put — terrain trap.

    Idempotent across REACTION subpasses: gated on `prey_pos == event.location`,
    which is true only before the prey has moved (D031 colocation invariant).
    Once the prey has fled, subsequent subpasses skip the same event.

    No prey-side memory writes (D052 — ExperienceMemory reserved for phase 2.5+).
    Phase 2 ships escape as mechanical outcome only.
    """
    phase = Phase.REACTION
    reads = frozenset({Position, Vitality})
    writes = frozenset({Position})
    emits = frozenset({"fled"})
    consumes = frozenset({"wounded"})

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        terrain: TerrainGrid | None = ctx.world.get_resource(TerrainGrid)
        if terrain is None:
            return ()
        out: list[Command] = []
        for ev in ctx.world.ledger.by_tick(ctx.tick):
            if ev.kind != "wounded":
                continue
            if ev.outcome_kind != "escaped":
                continue
            if ev.location is None:
                continue
            ax, ay = ev.location
            for prey in ev.subjects:
                if not ctx.world.entities.is_alive(prey):
                    continue
                vit = ctx.world.get_component(prey, Vitality)
                if vit is None or vit.value <= 0:
                    continue
                pos = ctx.world.get_component(prey, Position)
                if pos is None:
                    continue
                # Cross-subpass dedupe: prey was co-located with attacker at
                # attack time (D031). If position differs, this prey already
                # fled in an earlier subpass.
                if (pos.x, pos.y) != (ax, ay):
                    continue
                # D053 limping is now expressed as outcome=escape_blocked at
                # AttackSystem emit time (D056 vocabulary unification); this
                # filter only sees outcome=escaped events, so a vitality
                # check here is redundant — kept commented for clarity.
                escape = self._pick_escape(terrain, pos, ax, ay)
                if escape is None:
                    continue
                nx, ny = escape
                out.append(
                    LinkedAction(
                        event=EmitEvent(
                            kind="fled",
                            actor=prey,
                            location=(nx, ny),
                            payload={
                                "from_x": pos.x,
                                "from_y": pos.y,
                                "attacker_x": ax,
                                "attacker_y": ay,
                            },
                        ),
                        mutations=(UpdateComponent(prey, replace(pos, x=nx, y=ny)),),
                    )
                )
        return out

    @staticmethod
    def _pick_escape(
        terrain: TerrainGrid, pos: Position, ax: int, ay: int
    ) -> tuple[int, int] | None:
        """Pick an 8-neighbor that maximizes Chebyshev distance from (ax, ay).

        Deterministic tiebreak: prefers diagonal escape, then axis, then
        retreat-along, then back-toward as last resort. Returns None if no
        traversable neighbor exists (rare — terrain-trap or full corner).
        """
        def sign(v: int) -> int:
            return 0 if v == 0 else (1 if v > 0 else -1)

        # When prey is co-located with attacker, prefer (+1, +1) deterministically.
        dx_pref = sign(pos.x - ax) or 1
        dy_pref = sign(pos.y - ay) or 1
        # Order by escape preference: diagonal away, axes away, mixed, then
        # toward as last resort.
        candidates = [
            (dx_pref, dy_pref),
            (dx_pref, 0),
            (0, dy_pref),
            (dx_pref, -dy_pref),
            (-dx_pref, dy_pref),
            (0, -dy_pref),
            (-dx_pref, 0),
            (-dx_pref, -dy_pref),
        ]
        for ddx, ddy in candidates:
            nx, ny = pos.x + ddx, pos.y + ddy
            if not terrain.in_bounds(nx, ny):
                continue
            if not terrain.tile_at(nx, ny).traversable:
                continue
            return (nx, ny)
        return None
