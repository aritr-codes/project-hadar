"""Gate-1 invariant unit tests (2026-05-03).

The Gate-1 invariant `assert_no_undetached_resident_off_site` is the
regression guard that protects every session from STRONGHOLD-class bugs
— residents physically off-site without an explicit exemption.

The full Gate-1 D-decision (DetachedFrom component + named-helper
revision) lands LATER when supply lines or a similar off-site mechanic
provides a real consumer to constrain the component shape. The
invariant ships first per the "invariant before component"
generalizable rule.

Test coverage:
  - Resident within radius -> assert passes
  - Resident outside radius (no exemption) -> assert raises [off-site]
  - Resident outside radius WITH a test-local exempt marker -> passes
  - Living resident with no Position -> assert raises [corrupted]
  - Site with no Position -> assert raises [corrupted]
  - Resident with Vitality.value = 0 (dead-but-not-destroyed) far away
    -> passes (skip-dead rule)
  - Resident with no Vitality (destroyed mid-tick) -> passes
  - Empty world.query(ResidentOf) -> passes silently
  - Multi-violation: aggregates across categories, does not short-circuit
"""

from dataclasses import dataclass

import pytest

from hadar import World, generate_terrain
from hadar.entity import EntityHandle
from hadar.invariants import assert_no_undetached_resident_off_site
from hadar.sim import (
    Position,
    ResidentOf,
    Vitality,
    spawn_creature,
    spawn_settlement,
)


# Test-local exempt marker class used to verify the `exempt=` kwarg path
# without needing the future `DetachedFrom` component to exist.
@dataclass(frozen=True, slots=True)
class _TestExemptMarker:
    """Minimal marker for testing the Gate-1 exempt-kwarg path."""
    pass


# --------------------------- helpers ---------------------------------------


def _build_minimal_world(seed: int) -> World:
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=20, height=20))
    return world


def _spawn_human(world: World, pos: Position, *,
                 vitality: int = 10000, hunger: int = 0):
    return spawn_creature(
        world, "human", pos,
        initial_hunger=hunger,
        initial_vitality=vitality,
        as_predator=False,
    )


def _add_resident(world: World, site: EntityHandle, pos: Position):
    creature = _spawn_human(world, pos)
    world.components.setdefault(ResidentOf, {})[creature] = ResidentOf(
        settlement=site,
    )
    return creature


# ===================== passing cases =======================================


def test_invariant_passes_with_resident_at_site():
    """Single resident at the same tile as their settlement: assertion
    passes silently. Baseline."""
    world = _build_minimal_world(seed=500)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    _add_resident(world, site, Position(10, 10))
    assert_no_undetached_resident_off_site(world)


def test_invariant_passes_at_radius_boundary():
    """Resident exactly at chebyshev=radius: still within (boundary is
    inclusive, `<= radius`)."""
    world = _build_minimal_world(seed=501)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    # DEFAULT_PRESENT_RADIUS = 4; chebyshev 4 from (10,10) is (14,14).
    _add_resident(world, site, Position(14, 14))
    assert_no_undetached_resident_off_site(world)


def test_invariant_passes_with_empty_residents():
    """Empty `world.query(ResidentOf)` iteration: assertion passes."""
    world = _build_minimal_world(seed=502)
    spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    # Site spawned but no resident relations created.
    assert_no_undetached_resident_off_site(world)


def test_invariant_passes_for_dead_resident_off_site():
    """Resident with Vitality.value <= 0 (dead-but-not-destroyed) far
    from site: skipped by the dead-skip rule. Assertion passes."""
    world = _build_minimal_world(seed=503)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    creature = _add_resident(world, site, Position(0, 0))   # very far away
    world.components[Vitality][creature] = Vitality(value=0)
    assert_no_undetached_resident_off_site(world)


def test_invariant_passes_for_resident_with_no_vitality():
    """Resident with NO Vitality component (destroyed mid-tick edge):
    skipped. Assertion passes."""
    world = _build_minimal_world(seed=504)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    creature = _add_resident(world, site, Position(0, 0))
    world.components[Vitality].pop(creature, None)
    assert_no_undetached_resident_off_site(world)


def test_invariant_passes_with_exempt_marker():
    """Living resident outside radius WITH a test-local exempt marker
    component: passes when the marker type is in the `exempt=` kwarg.

    Verifies the exempt-kwarg code path. After Gate-1-full lands, the
    EXEMPT_FROM_RATION_RADIUS module-level tuple grows to include
    DetachedFrom (or whatever the real D-decision pins); for now,
    test-local markers cover the same code path."""
    world = _build_minimal_world(seed=505)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    creature = _add_resident(world, site, Position(0, 0))   # off-site
    world.components.setdefault(_TestExemptMarker, {})[creature] = (
        _TestExemptMarker()
    )
    assert_no_undetached_resident_off_site(
        world, exempt=(_TestExemptMarker,),
    )


# ===================== failing cases =======================================


def test_invariant_raises_for_resident_off_site():
    """Living resident at chebyshev > radius from site, no exemption:
    AssertionError with [off-site] category in message."""
    world = _build_minimal_world(seed=510)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    _add_resident(world, site, Position(0, 0))   # chebyshev 10, far outside
    with pytest.raises(AssertionError) as excinfo:
        assert_no_undetached_resident_off_site(world)
    assert "[off-site]" in str(excinfo.value)
    assert "chebyshev=10" in str(excinfo.value)


def test_invariant_raises_for_living_resident_no_position():
    """Living resident missing Position: [corrupted] category in
    message; the bug is treated as violation, not silent skip."""
    world = _build_minimal_world(seed=511)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    creature = _add_resident(world, site, Position(10, 10))
    world.components[Position].pop(creature, None)
    with pytest.raises(AssertionError) as excinfo:
        assert_no_undetached_resident_off_site(world)
    assert "[corrupted]" in str(excinfo.value)
    assert "has NO Position component" in str(excinfo.value)


def test_invariant_raises_for_site_no_position():
    """Settlement site missing Position component: [corrupted]
    category. Edge case for entirely manually-constructed test
    fixtures; production sites always carry Position."""
    world = _build_minimal_world(seed=512)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    _add_resident(world, site, Position(10, 10))
    # Strip the site's Position to simulate corruption.
    world.components[Position].pop(site, None)
    with pytest.raises(AssertionError) as excinfo:
        assert_no_undetached_resident_off_site(world)
    assert "[corrupted]" in str(excinfo.value)


def test_invariant_aggregates_multiple_violations():
    """Multiple violations: assertion message lists ALL of them, does
    not short-circuit on first."""
    world = _build_minimal_world(seed=513)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    _add_resident(world, site, Position(0, 0))    # off-site #1
    _add_resident(world, site, Position(19, 19))  # off-site #2
    with pytest.raises(AssertionError) as excinfo:
        assert_no_undetached_resident_off_site(world)
    msg = str(excinfo.value)
    # Both off-site violations should appear.
    assert msg.count("[off-site]") == 2, (
        f"expected 2 [off-site] violations in message; got: {msg}"
    )


def test_invariant_radius_kwarg_overrides_default():
    """Per-call `radius=` override: a resident at chebyshev=6 is OFF-site
    at default radius=4 but ON-site at radius=8. Assertion respects the
    kwarg."""
    world = _build_minimal_world(seed=514)
    site, _ = spawn_settlement(
        world, name="X", position=Position(10, 10),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    _add_resident(world, site, Position(16, 10))   # chebyshev=6

    # Default radius=4: violation.
    with pytest.raises(AssertionError):
        assert_no_undetached_resident_off_site(world)

    # Per-call radius=8: passes.
    assert_no_undetached_resident_off_site(world, radius=8)
