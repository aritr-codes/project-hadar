"""D080: production-path slow-tier smoke (≤30s budget).

Two settlements; init hostility A→B (one-way faction setup); migration spawns
A→B decaying grievance. NO raid activity (geographic isolation: residents
positioned outside RAID_RANGE → RaidInitiationSystem cannot find an eligible
cohort). Trade blocked while grievance is alive. After ~initial_severity
ticks, grievance decays to zero → destroyed → hostility_set drains →
TradeOpportunitySystem dispatches.

Asserts on the production path: shipment_dispatched event fires AFTER
the grievance is destroyed, with no synthetic helper between.

Override calibration (initial_severity=100, decay_per_tick=1) to fit the
30s slow-tier budget. Production defaults (1000, 1) would require ~1000
ticks of stepping.
"""

import pytest

from hadar import TickScheduler, World
from hadar.sim import (
    AbsorptionSystem,
    DeathSystem,
    EatingSystem,
    FactionGrievance,
    FactionMemorySystem,
    ForageGrowthSystem,
    ForagePressureSystem,
    FoundingSystem,
    MetabolismSystem,
    PartOfSettlement,
    Position,
    RaidInitiationSystem,
    RaidReturnSystem,
    ResidentOf,
    SettlementEmigrationSystem,
    SettlementFaction,
    SettlementStressAccumulatorSystem,
    SettlementSubsistenceSystem,
    ShipmentTransitSystem,
    SiteMarkDecaySystem,
    Stockpile,
    StockpileDecaySystem,
    is_hostile,
    migrate_init_time_hostility_to_grievances,
    spawn_creature,
    spawn_settlement,
    TradeOpportunitySystem,
)
from hadar.sim.raid import SettlementFaction as _SF


def _spawn_human(world, pos):
    return spawn_creature(
        world, "human", pos,
        initial_hunger=1000, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )


def _build_isolated_pair(seed):
    """A and B placed CHEBYSHEV>RAID_RANGE apart so RaidInitiationSystem
    cannot fire (no eligible cohort within range). A has fat stockpile;
    B is STRAINED so trade fires once unblocked."""
    world = World(master_seed=seed)
    # Far-apart settlements: chebyshev = 50 (well past RAID_RANGE=6).
    a_residents = [_spawn_human(world, Position(5 + dx, 5)) for dx in (0, 1, -1)]
    A, _ = spawn_settlement(
        world, name="A", position=Position(5, 5),
        residents=a_residents,
        initial_stockpile_biomass=20000,
        with_granary=True,
    )
    b_residents = [_spawn_human(world, Position(55 + dx, 55)) for dx in (0, 1, -1, 2, -2)]
    B, _ = spawn_settlement(
        world, name="B", position=Position(55, 55),
        residents=b_residents,
        initial_stockpile_biomass=0,  # STRAINED — trade target eligibility
        with_granary=False,
    )
    # Init hostility: A: {B's faction=2}; B: {} — one-way.
    world.components.setdefault(_SF, {})[A] = _SF(faction_id=1, hostility_set=frozenset({2}))
    world.components[_SF][B] = _SF(faction_id=2, hostility_set=frozenset())
    return world, A, B


@pytest.mark.slow
def test_d080_production_path_grievance_decay_then_trade_resumes():
    """Grievance decays without raid refresh → hostility_set drains → trade
    fires. Production path; no synthetic helper between."""
    world, A, B = _build_isolated_pair(seed=8001)
    # Migration spawns A→B grievance with severity=INITIAL_SEVERITY (1000 prod
    # default). Override severity post-migration to fit the 30s smoke budget;
    # production semantics unchanged. Test-only calibration tweak per D080
    # constructor-override discipline.
    spawned = migrate_init_time_hostility_to_grievances(world)
    assert spawned == 1
    from dataclasses import replace
    h, g = next(iter(world.query(FactionGrievance)))
    world.components[FactionGrievance][h] = replace(g, severity=100)

    # Minimal stack — keep B STRAINED across the smoke (no subsistence/
    # metabolism = no rationing/hunger churn). Only the systems whose
    # interactions D080 needs to demonstrate.
    sched = TickScheduler(world)
    sched.register(TradeOpportunitySystem())                              # INTENT
    sched.register(FactionMemorySystem(initial_severity=100,
                                        decay_per_tick=1))                # RESOLUTION
    sched.register(ShipmentTransitSystem())                                # RESOLUTION
    # Raid systems registered to confirm no raid fires (chebyshev > RAID_RANGE).
    sched.register(RaidInitiationSystem())                                 # ACTION
    sched.register(RaidReturnSystem())                                     # BOOKKEEPING

    # Phase 1: trade BLOCKED while grievance alive.
    # Step a few ticks; assert is_hostile remains True and no shipment dispatched yet.
    for _ in range(20):
        sched.step()
    assert is_hostile(world, A, B) is True
    dispatched_early = [e for e in world.ledger.all() if e.kind == "shipment_dispatched"]
    assert len(dispatched_early) == 0, (
        f"trade should be blocked while grievance alive; got "
        f"{len(dispatched_early)} dispatches at tick {world.tick}"
    )

    # Phase 2: run until grievance destroyed.
    grievance_destroyed_tick = None
    for _ in range(150):
        sched.step()
        active = list(world.query(FactionGrievance))
        if len(active) == 0:
            grievance_destroyed_tick = world.tick
            break
    assert grievance_destroyed_tick is not None, (
        "grievance never destroyed within 170 ticks (init=100, decay=1)"
    )
    # Hostility drained.
    fa = world.get_component(A, SettlementFaction)
    assert fa.hostility_set == frozenset()
    assert is_hostile(world, A, B) is False

    # Phase 3: trade RESUMES through the production path.
    # Run until shipment_dispatched fires (A has surplus, B is STRAINED).
    for _ in range(10):
        sched.step()
        dispatched = [e for e in world.ledger.all() if e.kind == "shipment_dispatched"]
        if dispatched:
            break

    dispatched = [e for e in world.ledger.all() if e.kind == "shipment_dispatched"]
    assert len(dispatched) >= 1, (
        f"trade should resume after grievance destroyed; got 0 dispatches "
        f"at tick {world.tick} (grievance destroyed at tick {grievance_destroyed_tick})"
    )
    first_dispatch = dispatched[0]
    # Note: world.tick increments at step end, so the destruction step
    # (run() at ctx.tick=N, world.tick=N→N+1) and the next-step dispatch
    # (run() at ctx.tick=N+1) BOTH report world.tick=N+1 in our tracking.
    # Per the locked phase-lag contract: hostility commits end of T+1,
    # trade observes at T+2. dispatch.tick must be >= grievance_destroyed_tick.
    assert first_dispatch.tick >= grievance_destroyed_tick, (
        f"first dispatch tick={first_dispatch.tick} should be >= grievance "
        f"destruction tick={grievance_destroyed_tick}"
    )

    # Confirm no raids fired throughout (geographic isolation contract).
    raids = [e for e in world.ledger.all() if e.kind == "raid_initiated"]
    assert len(raids) == 0, (
        f"isolation contract violated: {len(raids)} raids fired "
        f"(should be 0 with chebyshev > RAID_RANGE)"
    )
