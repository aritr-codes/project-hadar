"""D067 unit tests: overharvest as path-dependent forage damage.

Pinned in this file:
- Both extractors (`SettlementSubsistenceSystem._harvest` and `EatingSystem`
  forage path) emit per-patch `forage_extracted` events.
- `ForagePressureSystem` reads this-tick `forage_extracted`, accumulates
  per-patch debt, and writes `ForageDamage` when debt crosses threshold.
- `ForageGrowthSystem` reads `ForageDamage.severity` and reduces growth.
- Recovery: when extraction stops, severity decays linearly.

Constants used in test thresholds:
- `DAMAGE_DEBT_THRESHOLD_PCT_OF_MAX = 50`
- `SEVERITY_INCREMENT = 100` per over-threshold tick
- `SEVERITY_DECAY = 50` per zero-debt tick
- `SEVERITY_CAP = 10000`
"""

from hadar import TickScheduler, World, generate_terrain
from hadar.phase import Phase
from hadar.sim import (
    DAMAGE_DEBT_THRESHOLD_PCT_OF_MAX,
    EatingSystem,
    Edible,
    Forage,
    ForageDamage,
    ForageGrowthSystem,
    ForagePressureSystem,
    Hunger,
    Position,
    SEVERITY_CAP,
    SEVERITY_DECAY,
    SEVERITY_INCREMENT,
    SettlementSubsistenceSystem,
    Vitality,
    spawn_creature,
    spawn_settlement,
)


# ----- Event emission --------------------------------------------------------


def _seed_patch_at(world: World, x: int, y: int, biomass: int = 4000, max_b: int = 5000):
    """Drop a single forage patch at (x, y). Returns the patch handle."""
    patch = world.entities.create()
    world.components.setdefault(Position, {})[patch] = Position(x, y)
    world.components.setdefault(Forage, {})[patch] = Forage(
        max_biomass=max_b,
        regrow_rate=50,
        season_modifier_winter=100,
    )
    world.components.setdefault(Edible, {})[patch] = Edible(
        biomass=biomass,
        nutrition_per_biomass=10,
        edible_by=("herbivore", "omnivore"),
    )
    return patch


def test_d067_settlement_harvest_emits_forage_extracted():
    """SettlementSubsistenceSystem._harvest emits a per-patch forage_extracted
    event for each non-zero take."""
    world = World(master_seed=1)
    world.set_resource(generate_terrain(seed=1, width=20, height=20))

    handles = [
        spawn_creature(
            world, "human", Position(10, 10),
            initial_hunger=2000, initial_vitality=10000, initial_age=3000,
            as_predator=False,
        )
    ]
    site, _sp = spawn_settlement(
        world, name="t1", position=Position(10, 10),
        residents=handles, initial_stockpile_biomass=0,
    )
    patch = _seed_patch_at(world, x=10, y=10, biomass=3000)

    sched = TickScheduler(world)
    sched.register(SettlementSubsistenceSystem())

    sched.step()

    extracted = [e for e in world.ledger.by_tick(0) if e.kind == "forage_extracted"]
    assert len(extracted) == 1, (
        f"expected 1 forage_extracted event, got {len(extracted)}"
    )
    ev = extracted[0]
    payload = dict(ev.payload)
    assert payload["source_kind"] == "settlement"
    assert payload["amount"] > 0
    assert ev.actor == site
    assert ev.subjects == (patch,)
    assert ev.location == (10, 10)


def test_d067_creature_grazing_emits_forage_extracted():
    """EatingSystem emits forage_extracted with source_kind='creature' for
    forage bites WHEN a settlement exists in the world. Phase-3 worlds
    always have a settlement so this is the normal path. Phase-1/2
    worlds have no settlement → no emission (verified separately in
    test_d067_creature_grazing_skips_emit_without_settlement)."""
    world = World(master_seed=2)
    world.set_resource(generate_terrain(seed=2, width=20, height=20))

    eater = spawn_creature(
        world, "deer", Position(5, 5),
        initial_hunger=4000, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    patch = _seed_patch_at(world, x=5, y=5, biomass=3000)
    # Spawn a far-away settlement just to satisfy the emission gate.
    spawn_settlement(
        world, name="gate", position=Position(15, 15),
        residents=(), initial_stockpile_biomass=0,
        with_granary=False,
    )

    sched = TickScheduler(world)
    sched.register(EatingSystem())

    sched.step()

    extracted = [e for e in world.ledger.by_tick(0) if e.kind == "forage_extracted"]
    assert len(extracted) == 1, (
        f"expected 1 forage_extracted event, got {len(extracted)}"
    )
    ev = extracted[0]
    payload = dict(ev.payload)
    assert payload["source_kind"] == "creature"
    assert payload["amount"] > 0
    assert ev.actor == eater
    assert ev.subjects == (patch,)


def test_d067_creature_grazing_skips_emit_without_settlement():
    """Optimization: phase-1/2 worlds (no settlement) skip per-bite
    forage_extracted emission. EatingSystem still grazes (biomass drops);
    only the event allocation is skipped because there's no consumer."""
    world = World(master_seed=22)
    world.set_resource(generate_terrain(seed=22, width=20, height=20))

    spawn_creature(
        world, "deer", Position(5, 5),
        initial_hunger=4000, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    patch = _seed_patch_at(world, x=5, y=5, biomass=3000)

    sched = TickScheduler(world)
    sched.register(EatingSystem())

    sched.step()

    extracted = [e for e in world.ledger.by_tick(0) if e.kind == "forage_extracted"]
    assert extracted == [], (
        f"phase-1/2 worlds (no settlement) should not emit forage_extracted, "
        f"got {len(extracted)} events"
    )
    # Grazing still happened (biomass dropped).
    edible = world.get_component(patch, Edible)
    assert edible.biomass < 3000, (
        f"deer should have grazed even without forage_extracted emission, "
        f"got biomass {edible.biomass}"
    )


def test_d067_no_forage_extracted_without_extraction():
    """Sanity: empty patch + no eaters → no forage_extracted events."""
    world = World(master_seed=3)
    world.set_resource(generate_terrain(seed=3, width=20, height=20))
    _seed_patch_at(world, x=5, y=5, biomass=0)

    sched = TickScheduler(world)
    sched.register(EatingSystem())

    sched.step()

    extracted = [e for e in world.ledger.by_tick(0) if e.kind == "forage_extracted"]
    assert extracted == [], (
        f"expected zero forage_extracted, got {len(extracted)}"
    )


# ----- ForagePressureSystem: debt accumulation and damage -------------------


def _emit_forage_extracted(world: World, *, patch, amount: int, source_kind: str = "settlement"):
    """Manually inject a forage_extracted event at world.tick. Lets unit tests
    isolate ForagePressureSystem from real extractors."""
    world.ledger.emit(
        tick=world.tick,
        phase=Phase.ACTION,
        actor=patch,
        kind="forage_extracted",
        subjects=(patch,),
        location=(0, 0),
        payload={"amount": amount, "source_kind": source_kind},
    )


def test_d067_pressure_below_threshold_no_severity():
    """Extraction below sustainable accumulates no debt (delta negative).
    Extraction above sustainable but under threshold accumulates debt
    without severity climb."""
    world = World(master_seed=10)
    world.set_resource(generate_terrain(seed=10, width=10, height=10))
    patch = _seed_patch_at(world, x=5, y=5, biomass=4000, max_b=5000)

    sched = TickScheduler(world)
    sched.register(ForagePressureSystem())

    # max_biomass=5000, regrow_rate=50, threshold = 2500.
    # Inject 100 biomass extraction (delta = 100 - 50 = 50). Below threshold.
    _emit_forage_extracted(world, patch=patch, amount=100)
    sched.step()

    damage = world.get_component(patch, ForageDamage)
    assert damage is not None, "ForageDamage should be created on first extraction"
    assert damage.pressure_debt == 50
    assert damage.severity == 0, (
        f"severity should NOT climb below threshold, got {damage.severity}"
    )
    assert damage.caused_by_event == -1


def test_d067_pressure_above_threshold_severity_climbs():
    """Single tick of large extraction pushes debt over threshold;
    severity climbs by SEVERITY_INCREMENT."""
    world = World(master_seed=11)
    world.set_resource(generate_terrain(seed=11, width=10, height=10))
    patch = _seed_patch_at(world, x=5, y=5, biomass=4000, max_b=5000)

    sched = TickScheduler(world)
    sched.register(ForagePressureSystem())

    # threshold = max_biomass * 50 / 100 = 2500. Inject 3000 → delta = 2950.
    _emit_forage_extracted(world, patch=patch, amount=3000)
    sched.step()

    damage = world.get_component(patch, ForageDamage)
    assert damage.pressure_debt == 2950
    assert damage.severity == SEVERITY_INCREMENT, (
        f"severity should climb to {SEVERITY_INCREMENT}, got {damage.severity}"
    )


def test_d067_caused_by_event_captures_threshold_crossing():
    """When debt crosses threshold for the first time, caused_by_event is
    set to the largest-amount forage_extracted event in that tick."""
    world = World(master_seed=12)
    world.set_resource(generate_terrain(seed=12, width=10, height=10))
    patch = _seed_patch_at(world, x=5, y=5, biomass=4000, max_b=5000)

    sched = TickScheduler(world)
    sched.register(ForagePressureSystem())

    # Three events sum-extracted=3000. The largest single event should be
    # captured as caused_by_event.
    _emit_forage_extracted(world, patch=patch, amount=500, source_kind="creature")
    _emit_forage_extracted(world, patch=patch, amount=2000, source_kind="settlement")
    _emit_forage_extracted(world, patch=patch, amount=500, source_kind="creature")

    # Event ids are 0, 1, 2 in order. Largest amount is event_id=1.
    sched.step()
    damage = world.get_component(patch, ForageDamage)
    assert damage.severity > 0, "severity must climb for caused_by_event capture"
    assert damage.caused_by_event == 1, (
        f"expected caused_by_event=1 (largest amount), got {damage.caused_by_event}"
    )


def test_d067_recovery_decays_severity_when_debt_clears():
    """When debt is fully drained AND severity > 0, severity linearly
    decays by SEVERITY_DECAY per zero-debt tick."""
    world = World(master_seed=13)
    world.set_resource(generate_terrain(seed=13, width=10, height=10))
    patch = _seed_patch_at(world, x=5, y=5, biomass=4000, max_b=5000)

    # Pre-load damage state: severity high, debt zero. Equivalent to "patch
    # was scarred and pressure has stopped."
    world.components.setdefault(ForageDamage, {})[patch] = ForageDamage(
        severity=300,
        pressure_debt=0,
        last_pressure_tick=0,
        caused_by_event=42,
    )

    sched = TickScheduler(world)
    sched.register(ForagePressureSystem())

    # No extraction events. Recovery decay should fire.
    sched.step()

    damage = world.get_component(patch, ForageDamage)
    assert damage.severity == 300 - SEVERITY_DECAY, (
        f"severity should decay by {SEVERITY_DECAY}, got {300 - damage.severity} delta"
    )
    # caused_by_event preserved while severity > 0.
    assert damage.caused_by_event == 42


def test_d067_caused_by_event_resets_on_full_heal():
    """When recovery drives severity to 0, caused_by_event resets to -1."""
    world = World(master_seed=14)
    world.set_resource(generate_terrain(seed=14, width=10, height=10))
    patch = _seed_patch_at(world, x=5, y=5, biomass=4000, max_b=5000)

    # One decay-tick away from full heal.
    world.components.setdefault(ForageDamage, {})[patch] = ForageDamage(
        severity=SEVERITY_DECAY,
        pressure_debt=0,
        last_pressure_tick=0,
        caused_by_event=42,
    )

    sched = TickScheduler(world)
    sched.register(ForagePressureSystem())

    sched.step()

    damage = world.get_component(patch, ForageDamage)
    assert damage.severity == 0
    assert damage.caused_by_event == -1, (
        f"caused_by_event should reset on full heal, got {damage.caused_by_event}"
    )


def test_d067_pressure_skips_undamaged_unextracted_patches():
    """A patch with no damage component AND no extraction this tick gets
    no ForageDamage attached (lazy creation rule)."""
    world = World(master_seed=15)
    world.set_resource(generate_terrain(seed=15, width=10, height=10))
    patch_a = _seed_patch_at(world, x=3, y=3, biomass=4000)
    patch_b = _seed_patch_at(world, x=7, y=7, biomass=4000)

    sched = TickScheduler(world)
    sched.register(ForagePressureSystem())

    # Only patch_a gets extracted.
    _emit_forage_extracted(world, patch=patch_a, amount=100)
    sched.step()

    assert world.get_component(patch_a, ForageDamage) is not None
    assert world.get_component(patch_b, ForageDamage) is None, (
        "patch_b had no extraction; ForageDamage should NOT be attached"
    )


# ----- ForageGrowthSystem damage scaling ------------------------------------


def test_d067_growth_reduced_under_damage():
    """Damaged patch grows slower than undamaged patch with otherwise
    identical Forage parameters."""
    world_clean = World(master_seed=20)
    world_clean.set_resource(generate_terrain(seed=20, width=10, height=10))
    patch_clean = _seed_patch_at(world_clean, x=5, y=5, biomass=1000, max_b=5000)

    world_damaged = World(master_seed=20)  # same seed for terrain parity
    world_damaged.set_resource(generate_terrain(seed=20, width=10, height=10))
    patch_damaged = _seed_patch_at(world_damaged, x=5, y=5, biomass=1000, max_b=5000)
    world_damaged.components.setdefault(ForageDamage, {})[patch_damaged] = ForageDamage(
        severity=SEVERITY_CAP // 2,  # 50% damage → growth halved
        pressure_debt=0,
        last_pressure_tick=0,
        caused_by_event=99,
    )

    for w in (world_clean, world_damaged):
        sched = TickScheduler(w)
        sched.register(ForageGrowthSystem())
        for _ in range(20):
            sched.step()

    biomass_clean = world_clean.get_component(patch_clean, Edible).biomass
    biomass_damaged = world_damaged.get_component(patch_damaged, Edible).biomass

    growth_clean = biomass_clean - 1000
    growth_damaged = biomass_damaged - 1000
    assert growth_clean > 0, "control patch should grow"
    assert growth_damaged > 0, "damaged patch should still grow (50% damage, not zero)"
    assert growth_damaged < growth_clean, (
        f"damaged growth {growth_damaged} should be less than clean {growth_clean}"
    )


def test_d067_full_damage_zero_growth():
    """Saturated severity (= SEVERITY_CAP) suppresses growth entirely."""
    world = World(master_seed=21)
    world.set_resource(generate_terrain(seed=21, width=10, height=10))
    patch = _seed_patch_at(world, x=5, y=5, biomass=1000, max_b=5000)
    world.components.setdefault(ForageDamage, {})[patch] = ForageDamage(
        severity=SEVERITY_CAP,
        pressure_debt=0,
        last_pressure_tick=0,
        caused_by_event=99,
    )

    sched = TickScheduler(world)
    sched.register(ForageGrowthSystem())
    for _ in range(20):
        sched.step()

    biomass = world.get_component(patch, Edible).biomass
    assert biomass == 1000, (
        f"fully-damaged patch should NOT grow, biomass {biomass} != 1000"
    )
