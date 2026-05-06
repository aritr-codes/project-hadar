"""SettlementStressAccumulatorSystem + SettlementEmigrationSystem (D065).

Stress accumulator tests verify the asymmetric drift behavior, saturation
at both ends, and ABANDONED-skip. Emigration tests verify eligibility,
highest-hunger selection, atomic departure (ResidentOf removed, Emigrating
added, ledger event, stress debit), discharge spam-prevention, and
player-not-privileged.
"""

import pytest

from hadar import TickScheduler, World, generate_terrain
from hadar.sim import (
    DeathSystem,
    EMIGRATION_DISCHARGE,
    Emigrating,
    Hunger,
    MetabolismSystem,
    Position,
    RECOVERY_DECREMENT,
    REGIME_COLLAPSED,
    REGIME_MARGINAL,
    REGIME_STRAINED,
    REGIME_THRIVING,
    ResidentOf,
    STRESS_CAP,
    STRESS_INCREMENT,
    STRESS_THRESHOLD,
    SettlementEmigrationSystem,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStress,
    SettlementStressAccumulatorSystem,
    SettlementSubsistenceSystem,
    SiteMarkDecaySystem,
    Stockpile,
    Vitality,
    settlement_regime,
    spawn_creature,
    spawn_forage_patches,
    spawn_settlement,
)


def _bare_world(seed: int = 1, w: int = 20, h: int = 20):
    """Minimal world: terrain, no forage, no creatures yet."""
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=w, height=h))
    return world


def _settlement_with_residents(world: World, n: int, *, hungers=None):
    """Spawn n residents at (10, 10) with optional per-resident hunger values."""
    handles = []
    for i in range(n):
        h = spawn_creature(
            world,
            "human",
            Position(x=10, y=10),
            initial_hunger=(hungers[i] if hungers else 0),
            initial_vitality=10000,
            initial_age=3000,
            as_predator=False,
        )
        handles.append(h)
    site, sp = spawn_settlement(
        world,
        name="testville",
        position=Position(x=10, y=10),
        residents=handles,
        initial_stockpile_biomass=0,
    )
    return site, sp, handles


# ----- Stress accumulator -----


def test_stress_increments_under_stress_regime():
    """Settlement with population loss accumulates stress."""
    world = _bare_world()
    # 4 residents + identity says initial=4. Kill 3 → living=1, regime=MARGINAL.
    site, _sp, handles = _settlement_with_residents(world, 4)
    for dead in handles[:3]:
        v = world.get_component(dead, Vitality)
        world.components[Vitality][dead] = type(v)(value=0)

    sched = TickScheduler(world)
    sched.register(SettlementStressAccumulatorSystem())

    sched.step()

    stress = world.get_component(site, SettlementStress)
    assert stress.level == STRESS_INCREMENT, (
        f"expected stress to climb to {STRESS_INCREMENT} after one stressed tick, got {stress.level}"
    )


def test_stress_decrements_in_recovery():
    """Settlement in THRIVING regime drains stress."""
    world = _bare_world()
    # 4 healthy residents + non-zero stockpile = THRIVING.
    site, sp, _handles = _settlement_with_residents(world, 4)
    world.components[Stockpile][sp] = Stockpile(resource_kind="forage", quantity=1000)
    # Pre-load stress.
    world.components[SettlementStress][site] = SettlementStress(level=5000)

    sched = TickScheduler(world)
    sched.register(SettlementStressAccumulatorSystem())

    sched.step()

    stress = world.get_component(site, SettlementStress)
    assert stress.level == 5000 - RECOVERY_DECREMENT, (
        f"expected recovery decrement {RECOVERY_DECREMENT}, got level {stress.level}"
    )


def test_stress_saturates_at_cap():
    """Stress saturates at STRESS_CAP, doesn't climb past it."""
    world = _bare_world()
    site, _sp, handles = _settlement_with_residents(world, 4)
    for dead in handles[:3]:
        world.components[Vitality][dead] = Vitality(value=0)
    world.components[SettlementStress][site] = SettlementStress(level=STRESS_CAP)

    sched = TickScheduler(world)
    sched.register(SettlementStressAccumulatorSystem())

    sched.step()

    stress = world.get_component(site, SettlementStress)
    assert stress.level == STRESS_CAP, "stress should saturate at STRESS_CAP"


def test_stress_floors_at_zero():
    """Recovery cannot drive stress below 0."""
    world = _bare_world()
    site, sp, _handles = _settlement_with_residents(world, 4)
    world.components[Stockpile][sp] = Stockpile(resource_kind="forage", quantity=1000)
    world.components[SettlementStress][site] = SettlementStress(level=10)

    sched = TickScheduler(world)
    sched.register(SettlementStressAccumulatorSystem())

    sched.step()

    stress = world.get_component(site, SettlementStress)
    assert stress.level == 0


def test_stress_skips_abandoned_sites():
    """ABANDONED settlements don't accumulate or decrement stress."""
    world = _bare_world()
    site, sp, _handles = _settlement_with_residents(world, 4)
    # Force ABANDONED. Pre-load some stress.
    life = world.get_component(site, SettlementLifecycle)
    world.components[SettlementLifecycle][site] = SettlementLifecycle(
        status=SettlementStatus.ABANDONED, since_tick=0, caused_by_event=-1,
    )
    world.components[SettlementStress][site] = SettlementStress(level=5000)

    sched = TickScheduler(world)
    sched.register(SettlementStressAccumulatorSystem())

    sched.step()

    stress = world.get_component(site, SettlementStress)
    assert stress.level == 5000, "ABANDONED sites should not change stress"


# ----- Emigration -----


def test_emigration_does_not_fire_below_threshold():
    """Stress below STRESS_THRESHOLD → no emigration."""
    world = _bare_world()
    site, _sp, handles = _settlement_with_residents(world, 4)
    world.components[SettlementStress][site] = SettlementStress(level=STRESS_THRESHOLD - 1)

    sched = TickScheduler(world)
    sched.register(SettlementEmigrationSystem())

    sched.step()

    departures = [e for e in world.ledger if e.kind == "settlement_emigrant_departed"]
    assert len(departures) == 0


def test_emigration_fires_at_threshold():
    """Stress at threshold fires exactly one emigration."""
    world = _bare_world()
    site, _sp, handles = _settlement_with_residents(world, 4)
    world.components[SettlementStress][site] = SettlementStress(level=STRESS_THRESHOLD)

    sched = TickScheduler(world)
    sched.register(SettlementEmigrationSystem())

    sched.step()

    departures = [e for e in world.ledger if e.kind == "settlement_emigrant_departed"]
    assert len(departures) == 1, f"expected 1 departure, got {len(departures)}"


def test_emigration_picks_highest_hunger():
    """Selection: highest-hunger resident leaves first."""
    world = _bare_world()
    # 4 residents with distinct hungers; index 2 is hungriest.
    site, _sp, handles = _settlement_with_residents(
        world, 4, hungers=[1000, 2000, 9000, 3000]
    )
    world.components[SettlementStress][site] = SettlementStress(level=STRESS_THRESHOLD)

    sched = TickScheduler(world)
    sched.register(SettlementEmigrationSystem())

    sched.step()

    expected = handles[2]
    assert world.get_component(expected, Emigrating) is not None, (
        "highest-hunger resident should have departed"
    )
    assert world.get_component(expected, ResidentOf) is None, (
        "departed resident should no longer have ResidentOf"
    )


def test_emigration_debits_stress():
    """Departure subtracts EMIGRATION_DISCHARGE from stress (saturating at 0)."""
    world = _bare_world()
    site, _sp, _handles = _settlement_with_residents(world, 4)
    world.components[SettlementStress][site] = SettlementStress(level=STRESS_THRESHOLD)

    sched = TickScheduler(world)
    sched.register(SettlementEmigrationSystem())

    sched.step()

    stress = world.get_component(site, SettlementStress)
    expected = max(0, STRESS_THRESHOLD - EMIGRATION_DISCHARGE)
    assert stress.level == expected


def test_emigration_emits_departed_event_with_payload():
    """Ledger payload carries origin, emigrant, tick, regime, pre-departure stress."""
    world = _bare_world()
    site, _sp, handles = _settlement_with_residents(world, 4)
    # Force stressed regime: kill 3 of 4 residents → MARGINAL.
    for dead in handles[:3]:
        world.components[Vitality][dead] = Vitality(value=0)
    world.components[SettlementStress][site] = SettlementStress(level=STRESS_THRESHOLD)

    sched = TickScheduler(world)
    sched.register(SettlementEmigrationSystem())

    sched.step()

    departures = [e for e in world.ledger if e.kind == "settlement_emigrant_departed"]
    assert len(departures) == 1
    payload = dict(departures[0].payload)  # canonical tuple → dict for lookup
    assert payload["origin_site_id"] == (site.id, site.generation)
    assert payload["departed_tick"] == 0
    assert payload["regime_at_departure"] == REGIME_MARGINAL
    assert payload["stress_level_pre_departure"] == STRESS_THRESHOLD
    # Emigrant id matches the surviving resident (handles[3]).
    assert payload["emigrant_id"] == (handles[3].id, handles[3].generation)


def test_emigration_does_not_pick_dead_residents():
    """Eligibility filter: dead residents are not picked."""
    world = _bare_world()
    site, _sp, handles = _settlement_with_residents(
        world, 3, hungers=[5000, 9000, 3000]
    )
    # Kill the highest-hunger resident BEFORE emigration runs.
    world.components[Vitality][handles[1]] = Vitality(value=0)
    world.components[SettlementStress][site] = SettlementStress(level=STRESS_THRESHOLD)

    sched = TickScheduler(world)
    sched.register(SettlementEmigrationSystem())

    sched.step()

    # Should pick handles[0] (hunger 5000), not the dead handles[1].
    assert world.get_component(handles[0], Emigrating) is not None
    assert world.get_component(handles[1], Emigrating) is None


def test_emigration_no_op_on_abandoned_site():
    """ABANDONED sites do not emit emigrants regardless of stress level."""
    world = _bare_world()
    site, _sp, _handles = _settlement_with_residents(world, 4)
    world.components[SettlementLifecycle][site] = SettlementLifecycle(
        status=SettlementStatus.ABANDONED, since_tick=0, caused_by_event=-1,
    )
    world.components[SettlementStress][site] = SettlementStress(level=STRESS_CAP)

    sched = TickScheduler(world)
    sched.register(SettlementEmigrationSystem())

    sched.step()

    departures = [e for e in world.ledger if e.kind == "settlement_emigrant_departed"]
    assert len(departures) == 0


def test_emigration_player_not_privileged():
    """A player creature with ResidentOf is eligible by exactly the same rule.

    Phase-3 has no player-marker component yet, but the contract is: if a
    creature has ResidentOf and Vitality > 0 and Hunger and is highest-hunger,
    it gets selected regardless of any other component. Verify by giving the
    "player" the highest hunger and confirming it departs.
    """
    world = _bare_world()
    site, _sp, handles = _settlement_with_residents(
        world, 3, hungers=[2000, 9999, 3000]
    )
    # Designate handles[1] as "player" (no privileged component, just a label
    # in test commentary). Highest hunger → must be selected.
    world.components[SettlementStress][site] = SettlementStress(level=STRESS_THRESHOLD)

    sched = TickScheduler(world)
    sched.register(SettlementEmigrationSystem())

    sched.step()

    assert world.get_component(handles[1], Emigrating) is not None, (
        "player creature with highest hunger should depart by the same rule"
    )


def test_emigration_determinism():
    """Same world state → same emigrant selection across runs."""
    a = _bare_world(seed=42)
    site_a, _sp, _h = _settlement_with_residents(a, 4, hungers=[1000, 5000, 3000, 5000])
    a.components[SettlementStress][site_a] = SettlementStress(level=STRESS_THRESHOLD)

    b = _bare_world(seed=42)
    site_b, _sp_b, _h_b = _settlement_with_residents(b, 4, hungers=[1000, 5000, 3000, 5000])
    b.components[SettlementStress][site_b] = SettlementStress(level=STRESS_THRESHOLD)

    for sched in (TickScheduler(a), TickScheduler(b)):
        pass  # placeholder; reset below

    sa = TickScheduler(a)
    sb = TickScheduler(b)
    sa.register(SettlementEmigrationSystem())
    sb.register(SettlementEmigrationSystem())
    sa.step()
    sb.step()

    dep_a = [e for e in a.ledger if e.kind == "settlement_emigrant_departed"][0]
    dep_b = [e for e in b.ledger if e.kind == "settlement_emigrant_departed"][0]
    assert dict(dep_a.payload)["emigrant_id"] == dict(dep_b.payload)["emigrant_id"]
