"""Settlement components, status enum, and spawn helper (D062).

D062 lock: settlement = site-entity + relation-derived population (hybrid).
- `SettlementSite` carries identity + lifecycle + position. Population is NEVER
  stored as aggregate truth — it is derived via `ResidentOf` on creatures.
- `Stockpile` is its own coord-anchored entity with `PartOfSettlement` pointing
  at the site. Lets a granary be looted, burn, or persist after depopulation.
- All population queries go through `settlement_query.py` named helpers.

Phase-3 entry: this module ships components, status enum, and an init-time
spawn helper. Lifecycle transitions and rationing live in
`settlement_system.py`.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Optional

from ..entity import EntityHandle
from ..world import World
from .components import Position


class SettlementStatus(str, Enum):
    OCCUPIED = "occupied"
    ABANDONED = "abandoned"
    RUINED = "ruined"


@dataclass(frozen=True, slots=True)
class SettlementIdentity:
    """Marker + naming for a settlement site (D062).

    Querying `SettlementIdentity` yields all sites; pair with
    `SettlementLifecycle` to filter by status. `founded_by_event` is the
    ledger event id that founded the site, or -1 for init-time spawns.

    `initial_residents` (D065) is the founding population count, the
    baseline `settlement_regime` reads against to compute population-loss.
    Set by `spawn_settlement` from `len(residents)`. Future founding-from-
    overflow paths set it from the founding event.
    """
    name: str
    founded_at_tick: int
    founded_by_event: int
    initial_residents: int = 0


@dataclass(frozen=True, slots=True)
class SettlementLifecycle:
    """Lifecycle status of a site (D062).

    `caused_by_event` is the ledger event id that caused the most recent
    transition, or -1 for the initial OCCUPIED state at spawn.
    """
    status: SettlementStatus
    since_tick: int
    caused_by_event: int


@dataclass(frozen=True, slots=True)
class ResidentOf:
    """Relation: this creature lives at the named settlement site (D062).

    Population is derived from this relation, never stored on the site.
    Faction is a separate axis — a creature may share a faction with
    creatures in other settlements; ResidentOf is strictly about place.
    """
    settlement: EntityHandle


@dataclass(frozen=True, slots=True)
class PartOfSettlement:
    """Relation: this entity (stockpile, structure) belongs to a site (D062).

    Coord-anchored child entities use this to point back at the site they
    belong to. The site itself does NOT carry a list of children — children
    are discovered by querying for this relation.
    """
    settlement: EntityHandle


@dataclass(frozen=True, slots=True)
class Stockpile:
    """Material reserve held by a settlement (D062).

    `resource_kind` is "forage" in phase-3 entry; later phases can add
    "meat", "wood", etc. by using the same component shape with different
    kinds. `quantity` is in biomass units (same as `Edible.biomass`) so
    nutrition conversion uses the same `nutrition_per_biomass` rate.
    """
    resource_kind: str
    quantity: int


@dataclass(frozen=True, slots=True)
class SettlementStress:
    """Per-site sustained-stress accumulator (D065).

    `level` is a saturated 0..STRESS_CAP integer that drifts up under
    stress regimes (STRAINED/MARGINAL/COLLAPSED) and down during recovery.
    Asymmetric: STRESS_INCREMENT > RECOVERY_DECREMENT, so oscillation at
    >33% stressed-tick fraction still drifts upward over time.

    Read by `SettlementEmigrationSystem` to gate departures. Debited on
    each emigration so post-threshold spam is impossible — repeated
    emigration only happens under continued stress.
    """
    level: int


@dataclass(frozen=True, slots=True)
class Emigrating:
    """Transient marker on a creature who has departed a settlement (D065).

    Distinguishes "former resident in transit" from "never had ResidentOf"
    — Codex's preserved-identity rule. Future absorption / settlement-
    seeking systems consume this state. Coexists with creature's own
    Position, Vitality, Hunger, etc. — the creature is otherwise normal.
    """
    origin_site: EntityHandle
    departed_tick: int


@dataclass(frozen=True, slots=True)
class AbsorbedFrom:
    """Provenance metadata: this resident was once an emigrant from another site.

    Reserved for D066's deferred multi-settlement absorption mechanic. When
    absorption ships, an emigrant's `Emigrating` is removed and `ResidentOf
    (destination)` is added in one atomic mutation; `AbsorbedFrom` records
    where they came from and when, for narrative/history purposes only.

    NEVER read by population queries. The five named helpers in
    `settlement_query.py` treat absorbed-residents identically to native-born
    residents. This component is identity/history, not population class.
    """
    origin_site: EntityHandle
    absorbed_tick: int


# ----- D071 founding-from-overflow ------------------------------------------


@dataclass(frozen=True, slots=True)
class FoundingCandidate:
    """Per-emigrant accumulator for D071 founding eligibility.

    Each tick `FoundingSystem` evaluates an eligibility predicate on every
    `Emigrating` creature (alive, NOT inside any OCCUPIED non-origin
    settlement absorption radius, past the depart-tick gate, AND ≥
    `FOUNDING_MIN_COHORT_SIZE - 1` other eligible emigrants within
    Chebyshev-`FOUNDING_CLUSTER_RADIUS`). Eligible → add or increment;
    ineligible → REMOVE (lapse). When `support_ticks` reaches
    `FOUNDING_DWELL_TICKS` and the candidate is still eligible, founding
    fires and the cohort flips into residents of the new settlement
    via a single atomic LinkedAction.

    NOT a fuzzy social object — the candidate IS the proxy for cluster
    identity. No persistent cluster handle anywhere in the system.

    `since_tick` records when the candidacy began; useful for narrative
    (history reads "this band wandered together for N days before
    founding the village") and for future stress-of-founding mechanics.
    """
    support_ticks: int
    since_tick: int


@dataclass(frozen=True, slots=True)
class FoundedBy:
    """Provenance metadata: this resident was a founder of a new settlement.

    Mirrors `AbsorbedFrom`'s role: identity/history only. NEVER read by
    population queries. Membership invariant extends `FoundedBy requires
    ResidentOf` — a creature carries `FoundedBy` only as long as they are
    a resident; if they emigrate again, founding history is preserved
    only in the ledger event, not in this component.
    """
    site: EntityHandle
    founded_tick: int


# ----- D068 structures (granary first) --------------------------------------


@dataclass(frozen=True, slots=True)
class Structure:
    """D068 marker for an entity that is a settlement structure.

    `kind` is "granary" in D068 first lock; future kinds add their own
    capability components (WallDefense, WorkshopProduction). The enum is
    for identity, ledger text, and generic queries — NEVER a behavior
    dispatch surface (no `if kind == ...` branches in systems).

    `integrity` is 0..10000; structures don't decay in D068 first lock
    (no system decrements it), but the field exists so phase-4 maintenance
    + raid mechanics have a target to write into.

    `status` is "intact" | "damaged" | "ruined". Phase-3 first lock only
    uses "intact" — the burn-event handler's seam writes "ruined" but no
    system emits the event yet (fire mechanic is phase-4).
    """
    kind: str
    integrity: int
    status: str


@dataclass(frozen=True, slots=True)
class GranaryStorage:
    """D068 capability component: granary-specific decay-protection math.

    `capacity` is the stockpile biomass amount this granary protects from
    full exposed decay. Stockpile up to total_granary_capacity decays at
    `protected_decay_per_thousand`; the rest decays at `exposed_decay_per_thousand`.
    Capacity is NOT a hard cap on stockpile — it's a decay-protection slice.

    `fire_loss_fraction` is in basis points (5000 = 50%). When the burn
    event fires (phase-4), this fraction of the protected slice is lost
    immediately in the same atomic mutation that destroys/ruins the granary.
    """
    capacity: int
    protected_decay_per_thousand: int
    exposed_decay_per_thousand: int
    fire_loss_fraction: int


# Phase-3 entry tuning. Tunable; smoke calls direction.
DEFAULT_SETTLEMENT_HARVEST_RADIUS: int = 4   # Chebyshev tiles
DEFAULT_SETTLEMENT_HARVEST_RATE: int = 600   # biomass per tick (max)
DEFAULT_RATION_NUTRITION: int = 250          # hunger reduction per mouth per tick
NUTRITION_PER_BIOMASS: int = 10              # forage's nutrition_per_biomass; relocated from
                                             # settlement_system.py 2026-05-03 to break a
                                             # potential trade.py <-> settlement_system.py
                                             # import cycle (Codex D074 third-pass finding;
                                             # see DECISIONS.md import-graph rule).
DEFAULT_PRESENT_RADIUS: int = 4              # for present_population query

# D065 stress accumulator + emigration calibration. See D065 in DECISIONS.md
# for the drift-threshold derivation: stressed_fraction > DEC/(INC+DEC) drifts up.
# At INC=100, DEC=50, the fire threshold is 33% stressed-tick fraction.
STRESS_INCREMENT: int = 100        # per stressed tick
RECOVERY_DECREMENT: int = 50       # per non-stressed tick
STRESS_THRESHOLD: int = 10000      # emigration eligibility floor
STRESS_CAP: int = 12000            # accumulator saturation (20% over threshold)
EMIGRATION_DISCHARGE: int = STRESS_THRESHOLD  # debit on departure (saturating at 0)

# D070 absorption tuning. Separate constant from harvest radius even though
# numeric value matches; semantics are deliberately distinct (Codex flag —
# "site influence radius / harvest radius / absorption radius should not
# casually collapse"). MIN_DEPART_TICKS gate prevents instant-absorption
# the same tick a creature emigrates.
DEFAULT_ABSORPTION_RADIUS: int = 4
MIN_DEPART_TICKS_BEFORE_ABSORPTION: int = 5

# D071 founding-from-overflow tuning. Soft — smoke calibrates. The
# absorption-eligibility check (anti-thrash gate 1) reuses
# DEFAULT_ABSORPTION_RADIUS and MIN_DEPART_TICKS_BEFORE_ABSORPTION
# above; semantics MUST stay aligned with D070 (if D070 retunes, D071
# follows). Cluster radius is deliberately smaller than the absorption
# radius so a barely-clustered cohort is more likely to be absorbed
# than to found.
FOUNDING_DWELL_TICKS: int = 10
FOUNDING_MIN_COHORT_SIZE: int = 3
FOUNDING_CLUSTER_RADIUS: int = 3

# D068 granary defaults. Soft — smoke calls direction.
# `capacity` chosen near seed-2028's pre-D068 stockpile equilibrium (39800)
# so the protected slice meaningfully changes the equilibrium without
# trivializing it. `protected_decay` is order-of-magnitude lower than the
# pre-D068 baseline (5/1000); `exposed_decay` matches the pre-D068 baseline
# so a no-granary settlement decays identically to before.
DEFAULT_GRANARY_CAPACITY: int = 30000
DEFAULT_PROTECTED_DECAY_PER_THOUSAND: int = 1
DEFAULT_EXPOSED_DECAY_PER_THOUSAND: int = 5
DEFAULT_FIRE_LOSS_FRACTION: int = 5000   # basis points; 50% of protected lost on burn
DEFAULT_GRANARY_INTEGRITY: int = 10000


def spawn_settlement(
    world: World,
    *,
    name: str,
    position: Position,
    residents: Iterable[EntityHandle] = (),
    stockpile_position: Optional[Position] = None,
    initial_stockpile_biomass: int = 0,
    with_granary: bool = True,
) -> tuple[EntityHandle, EntityHandle]:
    """Stage a settlement at world init. Returns (site_handle, stockpile_handle).

    Use only at world initialization (before tick 0). Bypasses the mutation
    log — mirrors `spawn_creature` and `spawn_forage_patches`.

    Creates a SettlementSite entity (Position + SettlementIdentity +
    SettlementLifecycle), a separate Stockpile entity (Position +
    PartOfSettlement + Stockpile), and adds `ResidentOf(site)` to each
    listed resident.

    D068: by default also creates a Granary entity (Position + PartOfSettlement
    + Structure(kind="granary") + GranaryStorage(default capacity)). Tests
    that need a no-granary control (e.g., D068 paired smoke) pass
    `with_granary=False`.
    """
    residents_list = list(residents)
    site = world.entities.create()
    world.components.setdefault(Position, {})[site] = position
    world.components.setdefault(SettlementIdentity, {})[site] = SettlementIdentity(
        name=name,
        founded_at_tick=world.tick,
        founded_by_event=-1,
        initial_residents=len(residents_list),
    )
    world.components.setdefault(SettlementLifecycle, {})[site] = SettlementLifecycle(
        status=SettlementStatus.OCCUPIED,
        since_tick=world.tick,
        caused_by_event=-1,
    )
    world.components.setdefault(SettlementStress, {})[site] = SettlementStress(level=0)

    stockpile = world.entities.create()
    sp_pos = stockpile_position if stockpile_position is not None else position
    world.components.setdefault(Position, {})[stockpile] = sp_pos
    world.components.setdefault(PartOfSettlement, {})[stockpile] = PartOfSettlement(
        settlement=site,
    )
    world.components.setdefault(Stockpile, {})[stockpile] = Stockpile(
        resource_kind="forage",
        quantity=initial_stockpile_biomass,
    )

    resident_store = world.components.setdefault(ResidentOf, {})
    for resident in residents_list:
        resident_store[resident] = ResidentOf(settlement=site)

    if with_granary:
        granary = world.entities.create()
        world.components.setdefault(Position, {})[granary] = position
        world.components.setdefault(PartOfSettlement, {})[granary] = PartOfSettlement(
            settlement=site,
        )
        world.components.setdefault(Structure, {})[granary] = Structure(
            kind="granary",
            integrity=DEFAULT_GRANARY_INTEGRITY,
            status="intact",
        )
        world.components.setdefault(GranaryStorage, {})[granary] = GranaryStorage(
            capacity=DEFAULT_GRANARY_CAPACITY,
            protected_decay_per_thousand=DEFAULT_PROTECTED_DECAY_PER_THOUSAND,
            exposed_decay_per_thousand=DEFAULT_EXPOSED_DECAY_PER_THOUSAND,
            fire_loss_fraction=DEFAULT_FIRE_LOSS_FRACTION,
        )

    return site, stockpile
