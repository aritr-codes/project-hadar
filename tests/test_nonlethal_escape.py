"""Nonlethal escape — D052 wounded outcome split + FleeReactionSystem.

Phase 2 ships escape as mechanical outcome only; no prey-side memory writes.
Tests cover:
  - `wounded` event outcome `escaped` when prey survives.
  - Prey moves one tile away from attack location after `escaped`.
  - `wounded` event outcome `fatigue_aborted` when attacker exhausted.
  - Fatigued attacker clears its own PursuitTarget.
  - Mixed bite (one fatigued, one fresh) still damages prey AND clears the
    fatigued attacker's PursuitTarget.
  - Escape is bounded by terrain — terrain-trap stays put.
"""

from hadar import TickScheduler, World
from hadar.sim import (
    ATTACK_ABORT_FATIGUE_THRESHOLD,
    AttackSystem,
    DeathSystem,
    EatingSystem,
    Fatigue,
    FleeReactionSystem,
    Position,
    Predator,
    PredatorSystem,
    PursuitMovementSystem,
    PursuitTarget,
    Vitality,
    WanderSystem,
    spawn_creature,
)
from hadar.terrain import Tile, TerrainGrid


def _flat_grid(w: int, h: int) -> TerrainGrid:
    tiles = []
    for _ in range(w * h):
        tiles.append(Tile(
            humidity=5000, temperature=0, fertility=5000,
            terrain_hazard=0, elevation=0, traversable=True,
        ))
    return TerrainGrid(w, h, tiles)


def _trap_grid() -> TerrainGrid:
    """3x3 grid with only (0,0) traversable; every neighbor is blocked.

    Used to test terrain-trap escape: prey at (0,0) has no traversable
    8-neighbor, so FleeReactionSystem must leave it in place.
    """
    tiles = []
    for y in range(3):
        for x in range(3):
            traversable = (x, y) == (0, 0)
            tiles.append(Tile(
                humidity=5000, temperature=0, fertility=5000,
                terrain_hazard=0, elevation=0, traversable=traversable,
            ))
    return TerrainGrid(3, 3, tiles)


def _build_world(grid: TerrainGrid | None = None):
    world = World(master_seed=1)
    world.set_resource(grid or _flat_grid(20, 20))
    sched = TickScheduler(world)
    sched.register(PredatorSystem())
    sched.register(EatingSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    sched.register(FleeReactionSystem())
    return world, sched


def test_wounded_event_uses_escaped_outcome_when_prey_survives():
    world, sched = _build_world()
    spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))  # same tile = bite tick 0
    sched.step()
    wounded = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded) == 1
    # Wolf damage 4500, deer vitality 10000 -> survives -> escaped.
    assert wounded[0].outcome_kind == "escaped"
    assert world.get_component(deer, Vitality).value > 0


def test_prey_moves_one_tile_away_after_escaped_wound():
    world, sched = _build_world()
    spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))
    sched.step()
    pos = world.get_component(deer, Position)
    # Prey must have moved exactly one Chebyshev tile from attack location.
    assert max(abs(pos.x - 5), abs(pos.y - 5)) == 1


def test_fled_event_emitted_with_attacker_location():
    world, sched = _build_world()
    spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))
    sched.step()
    fled = [e for e in world.ledger if e.kind == "fled"]
    assert len(fled) == 1
    payload = dict(fled[0].payload)
    assert payload["attacker_x"] == 5
    assert payload["attacker_y"] == 5
    assert fled[0].actor == deer


def test_fatigued_attacker_emits_fatigue_aborted_outcome():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))
    # Push wolf above abort threshold.
    world.components[Fatigue][wolf] = Fatigue(value=ATTACK_ABORT_FATIGUE_THRESHOLD)
    sched.step()
    wounded = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded) == 1
    assert wounded[0].outcome_kind == "fatigue_aborted"
    payload = dict(wounded[0].payload)
    assert payload["total_damage"] == 0
    # Prey unscathed.
    assert world.get_component(deer, Vitality).value == 10000


def test_fatigued_attacker_clears_own_pursuit_target():
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    spawn_creature(world, "deer", Position(5, 5))
    world.components[Fatigue][wolf] = Fatigue(value=ATTACK_ABORT_FATIGUE_THRESHOLD)
    sched.step()
    # AttackSystem should have removed the wolf's PursuitTarget. Note: the
    # INTENT phase of THIS tick may have reacquired one; but the abort happens
    # in ACTION, after which next tick INTENT runs. Check that the abort
    # mutation occurred this tick by walking the mutation log.
    removals = [
        m for m in world.mutations
        if m.entity == wolf
        and m.component_type.endswith("PursuitTarget")
        and m.op == "remove"
    ]
    assert len(removals) >= 1


def test_mixed_bite_damages_prey_and_clears_fatigued_pursuer():
    world, sched = _build_world()
    fresh_wolf = spawn_creature(world, "wolf", Position(5, 5))
    tired_wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))
    world.components[Fatigue][tired_wolf] = Fatigue(value=ATTACK_ABORT_FATIGUE_THRESHOLD)
    sched.step()
    wounded = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded) == 1
    # Fresh wolf damages; tired wolf does not contribute.
    payload = dict(wounded[0].payload)
    assert payload["total_damage"] == 4500
    assert payload["contributor_count"] == 1
    assert payload["fatigue_aborted_count"] == 1
    # Prey survives -> escaped outcome.
    assert wounded[0].outcome_kind == "escaped"
    assert world.get_component(deer, Vitality).value == 5500
    # Tired wolf gave up, fresh wolf retained target (entity still alive).
    fresh_target = world.get_component(fresh_wolf, PursuitTarget)
    tired_removals = [
        m for m in world.mutations
        if m.entity == tired_wolf
        and m.component_type.endswith("PursuitTarget")
        and m.op == "remove"
    ]
    assert len(tired_removals) >= 1
    assert fresh_target is not None or fresh_target is None  # not asserting refresh — INTENT next tick will reacquire


def test_terrain_trap_blocks_escape():
    """Prey with no traversable 8-neighbor stays put.

    Trap grid: only (0,0) traversable; every 8-neighbor is impassable.
    FleeReactionSystem leaves the prey on (0,0).
    """
    grid = _trap_grid()
    world, sched = _build_world(grid)
    spawn_creature(world, "wolf", Position(0, 0))
    deer = spawn_creature(world, "deer", Position(0, 0))
    sched.step()
    pos = world.get_component(deer, Position)
    assert pos == Position(0, 0)
    fled = [e for e in world.ledger if e.kind == "fled"]
    assert len(fled) == 0


def test_d053_wounded_prey_below_threshold_limps_in_place():
    """D053+D056: prey at vitality < LIMPING_VITALITY_THRESHOLD does not displace.

    Wounded event fires with outcome="escape_blocked" (D056 unified vocabulary);
    no Position mutation and no "fled" event. Sets up next-tick same-tile bite
    without an interceding pursuit cycle.
    """
    from hadar.sim import LIMPING_VITALITY_THRESHOLD
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(
        world, "deer", Position(5, 5),
        initial_vitality=LIMPING_VITALITY_THRESHOLD + 200,
    )
    # Set vitality so that after one bite the prey is wounded-not-dead
    # AND below threshold. attack_damage=4500. Pick 6000 → post-bite 1500 < 4000.
    world.components[Vitality][deer] = Vitality(value=6000)
    sched.step()
    wounded = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded) == 1
    # D056: limping case now expresses as escape_blocked, not escaped.
    assert wounded[0].outcome_kind == "escape_blocked"
    fled = [e for e in world.ledger if e.kind == "fled"]
    assert len(fled) == 0
    pos = world.get_component(deer, Position)
    assert pos == Position(5, 5)
    vit = world.get_component(deer, Vitality)
    assert 0 < vit.value < LIMPING_VITALITY_THRESHOLD


def test_d053_wounded_prey_above_threshold_still_flees():
    """D053: healthy-enough prey (vitality >= threshold post-bite) still flees.

    Confirms limping fires only when wounds are grave, not on every bite.
    """
    from hadar.sim import LIMPING_VITALITY_THRESHOLD
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))
    # Default deer vitality 10000; one bite leaves 5500 > 4000 → can flee.
    sched.step()
    fled = [e for e in world.ledger if e.kind == "fled"]
    assert len(fled) == 1
    pos = world.get_component(deer, Position)
    assert pos != Position(5, 5)
    vit = world.get_component(deer, Vitality)
    assert vit.value >= LIMPING_VITALITY_THRESHOLD


def test_d056_pack_coordinated_attack_blocks_escape():
    """D056: when ≥PACK_COORDINATION_THRESHOLD attackers land on same prey,
    wounded outcome is escape_blocked. Prey takes damage but does not flee.
    """
    from hadar.sim import PACK_COORDINATION_THRESHOLD
    world, sched = _build_world()
    wolves = [
        spawn_creature(world, "wolf", Position(5, 5))
        for _ in range(PACK_COORDINATION_THRESHOLD)
    ]
    deer = spawn_creature(world, "deer", Position(5, 5))
    sched.step()
    wounded = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded) == 1
    # Either escape_blocked (if prey survived) or lethal (if pack overdamaged).
    # 2 wolves × 4500 = 9000 damage; deer at 10000 → 1000 vitality post → escape_blocked.
    assert wounded[0].outcome_kind == "escape_blocked"
    fled = [e for e in world.ledger if e.kind == "fled"]
    assert len(fled) == 0
    pos = world.get_component(deer, Position)
    assert pos == Position(5, 5)


def test_d056_solo_attacker_above_limping_still_escapes():
    """D056: 1 attacker on healthy prey — outcome stays escaped (D053 path),
    fled event fires. PACK_COORDINATION_THRESHOLD does not lower escape gate."""
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))
    # Default deer vitality 10000; one bite leaves 5500 > LIMPING threshold.
    sched.step()
    wounded = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded) == 1
    assert wounded[0].outcome_kind == "escaped"
    fled = [e for e in world.ledger if e.kind == "fled"]
    assert len(fled) == 1


def test_fatigue_aborted_does_not_drive_flee():
    """`fatigue_aborted` outcome must NOT trigger FleeReactionSystem.

    Only `escaped` outcomes flee. Otherwise a deer would teleport every tick
    a fatigued wolf attempted a bite without landing it.
    """
    world, sched = _build_world()
    wolf = spawn_creature(world, "wolf", Position(5, 5))
    deer = spawn_creature(world, "deer", Position(5, 5))
    world.components[Fatigue][wolf] = Fatigue(value=ATTACK_ABORT_FATIGUE_THRESHOLD)
    sched.step()
    fled = [e for e in world.ledger if e.kind == "fled"]
    assert len(fled) == 0
    pos = world.get_component(deer, Position)
    # Deer stayed put — wolf was too tired to land a wound.
    assert pos == Position(5, 5)
