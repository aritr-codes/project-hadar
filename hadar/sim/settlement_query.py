"""Settlement-relative population queries (D062 named helpers).

D062 lock: settlements have NO stored population truth. All population-like
values are derived via these named helpers. No system computes these inline.

If you find yourself writing `world.query(ResidentOf)` outside this module,
you are violating D062 — add a helper here instead. The named-hole rule from
D062: derived population is fine until five different systems each compute
"population" differently. Keep all population semantics in one file.

Phase-3 entry: `labor_force` and `defenders` have provisional definitions
(no Role / no combat-role components yet). Stub implementations stand so
phase-3 follow-on systems extend in one place rather than reinvent.

D069: `was_resident_of` is THE residency-snapshot helper. It must be called
BEFORE `DestroyEntity` removes the dying creature's components. After that,
the answer is structurally unrecoverable.
"""

from typing import Optional, TYPE_CHECKING

from ..entity import EntityHandle
from .components import Age, Hunger, Position, SpeciesTraits, Vitality
from .settlement import (
    DEFAULT_PRESENT_RADIUS,
    PartOfSettlement,
    ResidentOf,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    Stockpile,
)

if TYPE_CHECKING:
    from ..world import World


# D063 regime labels. Shared between production (stress accumulator,
# emigration) and tests (entry assertion). Strings for stable equality
# checks across modules without enum import gymnastics.
REGIME_THRIVING: str = "THRIVING"
REGIME_STRAINED: str = "STRAINED"
REGIME_MARGINAL: str = "MARGINAL"
REGIME_COLLAPSED: str = "COLLAPSED"

# Stress regimes that drive the D065 accumulator upward. Anything outside
# this set is "recovery" for accumulator purposes.
STRESS_REGIMES: frozenset = frozenset({REGIME_STRAINED, REGIME_MARGINAL, REGIME_COLLAPSED})


def was_resident_of(world: "World", creature: EntityHandle) -> Optional[EntityHandle]:
    """Return the settlement handle the creature is `ResidentOf`, or None.

    D069 helper: `DeathSystem` calls this BEFORE `DestroyEntity` commits so
    the `died` event payload can carry residency context for narrative
    consumers (witness, faction history, future raid mechanics). After
    destroy, the ResidentOf component is gone and the answer is
    structurally unrecoverable.

    Returns None for wild creatures (no ResidentOf), emigrants (D065
    removed ResidentOf), and any creature that was never a resident.
    """
    residency = world.get_component(creature, ResidentOf)
    if residency is None:
        return None
    return residency.settlement


def resident_population(world: "World", site: EntityHandle) -> list[EntityHandle]:
    """All alive creatures with `ResidentOf(site)`.

    Returns sorted handle list (deterministic). Does NOT filter by Vitality
    or any other state — `is_alive` is the single liveness gate.
    """
    out: list[EntityHandle] = []
    for handle, residency in world.query(ResidentOf):
        if residency.settlement != site:
            continue
        out.append(handle)
    out.sort(key=lambda h: (h.id, h.generation))
    return out


def present_population(
    world: "World",
    site: EntityHandle,
    *,
    radius: int = DEFAULT_PRESENT_RADIUS,
) -> list[EntityHandle]:
    """Alive residents currently within Chebyshev `radius` of the site's coord.

    For phase-3 entry, residents are stationary so present == resident. The
    distinction matters once residents become mobile — emigration, foraging
    parties, raiding bands all require this query.
    """
    site_pos = world.get_component(site, Position)
    if site_pos is None:
        return []
    out: list[EntityHandle] = []
    for handle in resident_population(world, site):
        pos = world.get_component(handle, Position)
        if pos is None:
            continue
        if abs(pos.x - site_pos.x) <= radius and abs(pos.y - site_pos.y) <= radius:
            out.append(handle)
    return out


def mouths_to_feed(world: "World", site: EntityHandle) -> list[EntityHandle]:
    """Alive residents eligible for rationing (alive + has Hunger).

    Used by `SettlementSubsistenceSystem` to decide ration distribution.
    Filters dead and stateless entities.
    """
    out: list[EntityHandle] = []
    for handle in resident_population(world, site):
        vit = world.get_component(handle, Vitality)
        if vit is None or vit.value <= 0:
            continue
        if not world.has_component(handle, Hunger):
            continue
        out.append(handle)
    return out


def labor_force(world: "World", site: EntityHandle) -> list[EntityHandle]:
    """Alive residents with work-capable role/state.

    Phase-3 entry: no Role component yet. Provisional rule — mature
    residents (Age >= maturity_age) qualify. Phase-3 follow-on systems with
    Role/Job components extend the filter here.
    """
    out: list[EntityHandle] = []
    for handle in mouths_to_feed(world, site):
        traits = world.get_component(handle, SpeciesTraits)
        age = world.get_component(handle, Age)
        if traits is None or age is None:
            continue
        if traits.maturity_age > 0 and age.ticks_alive < traits.maturity_age:
            continue
        out.append(handle)
    return out


def defenders(world: "World", site: EntityHandle) -> list[EntityHandle]:
    """Alive residents with combat capability.

    Phase-3 entry: no combat role component yet — returns empty.
    Phase-3 follow-on (raids, faction conflict) extends this filter when
    defender-eligibility becomes a real distinction.
    """
    return []


def site_stockpile_quantity(world: "World", site: EntityHandle) -> int:
    """Sum of stockpile quantities owned by this site (D062).

    Returns 0 if the site has no stockpile entity. First-found stockpile
    wins for phase-3 entry's single-stockpile assumption; later phases
    may aggregate across multiple stockpile types.
    """
    total = 0
    for _h, part, sp in world.query(PartOfSettlement, Stockpile):
        if part.settlement == site:
            total += sp.quantity
    return total


def site_stockpile_handle(
    world: "World", site: EntityHandle,
) -> Optional[EntityHandle]:
    """Deterministic stockpile-handle for a site (D074).

    Returns None if the site has no stockpile entity (abandoned, ruined,
    or pre-construction). First-found wins, mirroring
    `site_stockpile_quantity`'s single-stockpile assumption. Trade-side
    helpers (`settlement_surplus`, `shipment_dispatch_qty` in
    `hadar/sim/trade.py`) use this to find the source/destination
    stockpile entity by relation.

    Pure settlement-axis query; does NOT import trade-policy thresholds.
    Trade-side helpers that DO need thresholds live in `trade.py` (see
    DECISIONS.md import-graph rule, 2026-05-04 D074-impl finding).
    """
    for handle, part, _sp in world.query(PartOfSettlement, Stockpile):
        if part.settlement == site:
            return handle
    return None


def settlement_regime(world: "World", site: EntityHandle) -> str:
    """Per-tick regime classifier for a settlement (D063, D065).

    Reads BOTH population (current vs initial_residents) AND stockpile
    presence. Same four labels as the test classifier; production version
    drops the test-only `stockpile_growing` midpoint proxy (no midpoint
    at runtime).

    - COLLAPSED: living == 0
    - THRIVING:  living == initial AND stockpile > 0
    - STRAINED:  living > initial * 0.75 (otherwise — includes full-pop
                 with empty stockpile, which is "stress brewing")
    - MARGINAL:  living <= initial * 0.75 AND living > 0

    Used by `SettlementStressAccumulatorSystem` to drive the D065
    accumulator and by `SettlementEmigrationSystem` to record
    `regime_at_departure` in the ledger event.
    """
    ident = world.get_component(site, SettlementIdentity)
    if ident is None or ident.initial_residents <= 0:
        return REGIME_COLLAPSED
    living = sum(
        1 for h in resident_population(world, site)
        if (v := world.get_component(h, Vitality)) is not None and v.value > 0
    )
    if living == 0:
        return REGIME_COLLAPSED
    initial = ident.initial_residents
    stockpile_qty = site_stockpile_quantity(world, site)
    if living == initial and stockpile_qty > 0:
        return REGIME_THRIVING
    if living > (initial * 75) // 100:
        return REGIME_STRAINED
    return REGIME_MARGINAL
