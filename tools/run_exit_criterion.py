"""Phase-3 exit-criterion harness.

ROADMAP exit criterion (verbatim): "A settlement collapses from causes
the developers did not script (e.g., ecology shift cuts off prey ->
hunger -> emigration -> depopulation -> ruins)."

This harness operationalizes that test for three named seeds. Each seed
is a multi-system, multi-settlement scenario. We run 2000 ticks (or
early-stop on full collapse), snapshot trajectories, then classify each
collapsed settlement against two complementary signals — both required:

  (1) STRICT DAG depth: walk `direct_causes` backward from each death
      and emigration leading into the collapse. The longest backward
      path is the chain depth.

  (2) DOMAIN BREADTH: for each event in the site's activity window
      (last 500 ticks before collapse), bucket by simulation domain
      (ECOLOGY / SUBSISTENCE / EMIGRATION / PREDATION / RAID / DEATH).
      Distinct domains touched = system-boundary count.

VERDICT per settlement:
  EMERGENT       - chain_depth >= 2 AND distinct_domains >= 2
  ENGINEERED     - collapsed but failed one or both thresholds
  NO_COLLAPSE    - settlement still OCCUPIED at end of run

SUITE VERDICT: >=2 of 3 seeds with at least one EMERGENT collapse -> met.

CHAIN-DEPTH ANCHOR (post-Gate-2, 2026-05-04). The DAG walk anchors on
the site's `settlement_abandoned` event. Gate-2 (2026-05-03) wired
`settlement_abandoned.direct_causes` to the resident `died` events
accumulated since the OCCUPIED period began, which raised reachable
depths to:
  raid path:       settlement_abandoned -> died -> wounded -> raid_initiated  (3)
  predation path:  settlement_abandoned -> died -> wounded                    (2; design ceiling)
  starvation path: settlement_abandoned -> died                               (1)
chain_depth >= 2 means at least one resident-death is itself causally
linked to an upstream cross-system event (predation `wounded` or raid
`raid_initiated`). chain_depth = 1 means the only chain present is
`settlement_abandoned -> died` for starvation (no upstream wiring on
starvation `died`; deferred D-decision). chain_depth = 0 means the
abandonment event has empty `direct_causes` (no resident deaths in the
lifecycle window — engineered by definition).

This is a TOOL, not a TEST. Outputs a structured report to stdout.
Mandatory companion check before declaring phase-3 CLOSED:
  `pytest -m slow tests/`
(per CLAUDE.md "Slow-Tier Smoke Tests" rule). The harness alone does
NOT gate phase-3 exit; the slow-tier suite + this harness together do.
"""
from __future__ import annotations

import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hadar import TickScheduler, World, generate_terrain
from hadar.entity import EntityHandle
from hadar.ledger import Event
from hadar.sim import (
    AbsorptionSystem,
    AttackSystem,
    CombatSystem,
    DecaySystem,
    DeathSystem,
    EatingSystem,
    FleeReactionSystem,
    ForageGrowthSystem,
    ForagePressureSystem,
    FoundingSystem,
    MetabolismSystem,
    PartOfSettlement,
    PerceptionSystem,
    Position,
    PredatorSystem,
    PursuitMovementSystem,
    RaidInitiationSystem,
    RaidReturnSystem,
    ResidentOf,
    SettlementEmigrationSystem,
    SettlementFaction,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStressAccumulatorSystem,
    SettlementSubsistenceSystem,
    SiteMarkDecaySystem,
    SpawnSystem,
    Stockpile,
    StockpileDecaySystem,
    WanderSystem,
    spawn_creature,
    spawn_forage_patches,
    spawn_settlement,
)


# ---------------------------------------------------------------------
# Domain mapping (Layer-2 classifier)
# ---------------------------------------------------------------------

# Maps event.kind to a coarse simulation domain. "died" is split by
# payload.cause downstream. Unknown kinds count as their own domain
# UNKNOWN (still cross-cutting evidence; better than dropping).
DOMAIN_BY_KIND: dict[str, str] = {
    # Ecology — forage extraction, damage, decay
    "forage_extracted": "ECOLOGY",
    "forage_damaged": "ECOLOGY",
    "decayed": "ECOLOGY",
    "sitemark_decayed": "ECOLOGY",
    # Subsistence — settlement food cycle
    "settlement_harvested": "SUBSISTENCE",
    "settlement_rationed": "SUBSISTENCE",
    "stockpile_decay": "SUBSISTENCE",
    # Emigration / settlement membership
    "settlement_emigrant_departed": "EMIGRATION",
    "absorbed": "EMIGRATION",
    "founded_settlement": "EMIGRATION",
    "settlement_founded": "EMIGRATION",
    # Predation lifecycle (sighting -> pursuit -> attack -> kill -> eat)
    "sighted_prey": "PREDATION",
    "pursued": "PREDATION",
    "lost_target": "PREDATION",
    "fled": "PREDATION",
    "ate": "PREDATION",
    "attack": "PREDATION",
    "killed": "PREDATION",
    "pack_share_consumed": "PREDATION",
    # Raid (D072)
    "raid_initiated": "RAID",
    "wounded": "RAID",
    "structure_destroyed": "RAID",
    "raid_concluded": "RAID",
    # Lifecycle
    "settlement_abandoned": "LIFECYCLE",
    # Reproduction
    "born": "REPRODUCTION",
    # Movement (most events have it; usually noise but kept distinct
    # so we don't accidentally over-count it as a domain)
    "moved": "MOVEMENT",
}


def domain_of(event: Event) -> str:
    """Return the domain bucket for an event. `died` is split by cause."""
    if event.kind == "died":
        payload = dict(event.payload or ())
        cause = payload.get("cause", "unknown")
        if cause == "starved":
            return "DEATH_STARVATION"
        if cause == "predation":
            return "DEATH_PREDATION"
        if cause == "raid":
            return "DEATH_RAID"
        return "DEATH_OTHER"
    return DOMAIN_BY_KIND.get(event.kind, f"UNKNOWN[{event.kind}]")


# ---------------------------------------------------------------------
# Scenario definitions
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class Scenario:
    name: str
    seed: int
    description: str


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        name="ECO_PRESSURE",
        seed=3001,
        description=(
            "Single settlement near a wolf pack. Tight forage + active "
            "predation should pressure the settlement via deaths AND "
            "forage scars without raids."
        ),
    ),
    Scenario(
        name="RAID_PRESSURE",
        seed=3002,
        description=(
            "Two hostile settlements, no predators, ample forage. "
            "Repeated raids burn the granary and wound defenders -> "
            "stockpile loss + mortality -> emigration -> eventual collapse "
            "of the loser."
        ),
    ),
    Scenario(
        name="COMBINED",
        seed=3003,
        description=(
            "Both pressures. Hostile pair with predator pack between. "
            "Cross-system feedback loops are the test."
        ),
    ),
)


# ---------------------------------------------------------------------
# World builders
# ---------------------------------------------------------------------

def _register_phase3_systems(sched: TickScheduler) -> None:
    """Register the full phase-3 system cast in the canonical order."""
    # ACTION
    sched.register(PredatorSystem())
    sched.register(EatingSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(WanderSystem())
    sched.register(SettlementSubsistenceSystem())
    sched.register(RaidInitiationSystem())
    # RESOLUTION
    sched.register(DeathSystem())
    sched.register(SpawnSystem())
    sched.register(FleeReactionSystem())
    sched.register(SettlementEmigrationSystem())
    sched.register(AbsorptionSystem())
    sched.register(FoundingSystem())
    sched.register(ForagePressureSystem())
    # REACTION
    sched.register(CombatSystem())
    # BOOKKEEPING
    sched.register(MetabolismSystem())
    sched.register(ForageGrowthSystem())
    sched.register(DecaySystem())
    sched.register(SiteMarkDecaySystem())
    sched.register(StockpileDecaySystem())
    sched.register(SettlementStressAccumulatorSystem())
    sched.register(PerceptionSystem())
    sched.register(RaidReturnSystem())


def _spawn_human(world: World, pos: Position, *, hunger: int = 0,
                 vitality: int = 10000, age: int = 3000) -> EntityHandle:
    return spawn_creature(
        world, "human", pos,
        initial_hunger=hunger,
        initial_vitality=vitality,
        initial_age=age,
        as_predator=False,
    )


def _spawn_wolf(world: World, pos: Position, *, hunger: int = 0,
                vitality: int = 10000, age: int = 3000) -> EntityHandle:
    return spawn_creature(
        world, "wolf", pos,
        initial_hunger=hunger,
        initial_vitality=vitality,
        initial_age=age,
        as_predator=True,
    )


def _spawn_deer(world: World, pos: Position, *, hunger: int = 0) -> EntityHandle:
    return spawn_creature(
        world, "deer", pos,
        initial_hunger=hunger,
        initial_vitality=8000,
        initial_age=3000,
        as_predator=False,
    )


def build_eco_pressure(seed: int) -> tuple[World, list[EntityHandle]]:
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=40, height=40))
    spawn_forage_patches(world, seed=seed)

    # Spawn the residents FIRST — required so spawn_settlement can record
    # initial_residents=len(residents); else regime classifier treats the
    # site as permanently COLLAPSED (settlement_query line 188).
    residents = [
        _spawn_human(world, Position(10 + dx, 10 + dy), hunger=2000)
        for dx, dy in [
            (0, 0), (1, 0), (-1, 0), (0, 1), (0, -1),
            (1, 1), (-1, -1), (2, 0),
        ]
    ]
    site, _ = spawn_settlement(
        world, name="HAMLET_A", position=Position(10, 10),
        residents=residents,
        initial_stockpile_biomass=2000,
        with_granary=True,
    )

    # Wolf pack (3) within sight of the settlement.
    for dx, dy in [(0, 0), (1, 0), (0, 1)]:
        _spawn_wolf(world, Position(20 + dx, 20 + dy), hunger=4000)

    # Deer scattered (so wolves aren't *guaranteed* to hunt humans first).
    for dx, dy in [(15, 25), (25, 15), (30, 30), (5, 30), (35, 5)]:
        _spawn_deer(world, Position(dx, dy), hunger=0)

    return world, [site]


def build_raid_pressure(seed: int) -> tuple[World, list[EntityHandle]]:
    """A is far from B in *site coordinate*, but A's residents are
    forward-deployed near B (within RAID_RANGE of B's site). B's
    residents are stuck at B and are NOT within RAID_RANGE of A's site,
    so B cannot reciprocate. Asymmetry breaks the mutual-raid deadlock
    where both sides flip to raiders simultaneously and leave nobody
    home to defend."""
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=50, height=50))
    spawn_forage_patches(world, seed=seed)

    # Spawn ALL creatures first; pass them via spawn_settlement(residents=...)
    # so initial_residents is set correctly (regime classifier requires it).
    a_residents: list[EntityHandle] = []
    # Home garrison at A's site (5,5) — prevents A's auto-abandonment
    # when forward camp flips to raiders each tick.
    for dx, dy in [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)]:
        a_residents.append(_spawn_human(world, Position(5 + dx, 5 + dy), hunger=1000))
    # Forward camp near B's site (within RAID_RANGE=6 of B at (35,25)).
    for dx, dy in [(-1, 0), (0, 0), (1, 0), (-1, 1)]:
        a_residents.append(_spawn_human(world, Position(31 + dx, 25 + dy), hunger=1000))

    b_residents: list[EntityHandle] = []
    # B's residents stay at B's site. Chebyshev to A(5,5) is 30 — way
    # outside RAID_RANGE — so they can't reciprocate raids.
    for dx, dy in [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)]:
        b_residents.append(_spawn_human(world, Position(35 + dx, 25 + dy), hunger=1500))

    # Now create the settlements with the residents already in place.
    site_a, _ = spawn_settlement(
        world, name="STRONGHOLD", position=Position(5, 5),
        residents=a_residents,
        initial_stockpile_biomass=15000,
        with_granary=True,
    )
    site_b, _ = spawn_settlement(
        world, name="HAMLET", position=Position(35, 25),
        residents=b_residents,
        initial_stockpile_biomass=15000,
        with_granary=True,
    )
    # Hostile pair (symmetric is_hostile; one-way declaration suffices).
    world.components.setdefault(SettlementFaction, {})[site_a] = SettlementFaction(
        faction_id=1, hostility_set=frozenset({2}),
    )
    world.components[SettlementFaction][site_b] = SettlementFaction(
        faction_id=2, hostility_set=frozenset({1}),
    )

    return world, [site_a, site_b]


def build_combined(seed: int) -> tuple[World, list[EntityHandle]]:
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=48, height=48))
    spawn_forage_patches(world, seed=seed)

    a_residents = [
        _spawn_human(world, Position(10 + dx, 10 + dy), hunger=1500)
        for dx, dy in [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1)]
    ]
    b_residents = [
        _spawn_human(world, Position(20 + dx, 10 + dy), hunger=2000)
        for dx, dy in [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)]
    ]
    site_a, _ = spawn_settlement(
        world, name="REDSTONE", position=Position(10, 10),
        residents=a_residents,
        initial_stockpile_biomass=12000,
        with_granary=True,
    )
    site_b, _ = spawn_settlement(
        world, name="GREYHOLD", position=Position(20, 10),
        residents=b_residents,
        initial_stockpile_biomass=12000,
        with_granary=True,
    )
    world.components.setdefault(SettlementFaction, {})[site_a] = SettlementFaction(
        faction_id=1, hostility_set=frozenset({2}),
    )
    world.components[SettlementFaction][site_b] = SettlementFaction(
        faction_id=2, hostility_set=frozenset({1}),
    )

    # Wolves between the two settlements — predator pressure on raiders too.
    for dx, dy in [(0, 0), (1, 1), (-1, 1)]:
        _spawn_wolf(world, Position(15 + dx, 18 + dy), hunger=4000)

    # Deer scattered for ecology stability.
    for dx, dy in [(8, 30), (28, 30), (35, 20), (5, 5), (35, 5), (3, 15)]:
        _spawn_deer(world, Position(dx, dy), hunger=0)

    return world, [site_a, site_b]


# ---------------------------------------------------------------------
# Causal-chain classifier
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class SiteVerdict:
    site: EntityHandle
    name: str
    final_status: SettlementStatus
    chain_depth: int
    direct_causes_set: frozenset[tuple[str, str]]   # (phase_name, kind) tuples in DAG
    domains_touched: frozenset[str]
    abandonment_event_id: int | None
    nearby_event_count: int
    verdict: str   # "EMERGENT" | "ENGINEERED" | "NO_COLLAPSE"


def _ledger_chain_depth_and_boundaries(
    world: World, root_event_id: int,
) -> tuple[int, frozenset[tuple[str, str]]]:
    """BFS backward via direct_causes from root_event_id.

    Returns (longest_path_depth, distinct (phase_name, kind) tuples seen
    in the ancestor set).
    """
    visited: dict[int, int] = {}    # event_id -> max depth from root
    boundaries: set[tuple[str, str]] = set()
    # DFS that memoizes max depth from each event back through its causes.
    def depth_from(eid: int) -> int:
        if eid in visited:
            return visited[eid]
        try:
            ev = world.ledger.get(eid)
        except (IndexError, KeyError):
            visited[eid] = 0
            return 0
        boundaries.add((ev.phase.name, ev.kind))
        if not ev.direct_causes:
            visited[eid] = 0
            return 0
        best = 0
        for cause_id in ev.direct_causes:
            sub = 1 + depth_from(cause_id)
            if sub > best:
                best = sub
        visited[eid] = best
        return best

    depth = depth_from(root_event_id)
    return depth, frozenset(boundaries)


def _events_near_site(
    world: World, site_pos: Position, *, radius: int, since_tick: int, until_tick: int,
) -> list[Event]:
    """Site-activity log. Filter by location proximity (Chebyshev) OR
    actor==site (the lifecycle event itself)."""
    out: list[Event] = []
    for ev in world.ledger:
        if ev.tick < since_tick or ev.tick > until_tick:
            continue
        if ev.location is not None:
            x, y = ev.location
            if max(abs(x - site_pos.x), abs(y - site_pos.y)) <= radius:
                out.append(ev)
                continue
        # Lifecycle events on the site itself have actor=site.
        # We can't compare EntityHandle to Position; we look at the kind.
        if ev.kind in {
            "settlement_abandoned", "absorbed", "founded_settlement",
            "raid_initiated", "raid_concluded",
        }:
            # These were emitted with actor=site or cohort. Include
            # as plausibly-relevant; final filter is best-effort.
            out.append(ev)
    return out


def classify_site(world: World, site: EntityHandle, run_length: int) -> SiteVerdict:
    ident = world.get_component(site, SettlementIdentity)
    life = world.get_component(site, SettlementLifecycle)
    pos = world.get_component(site, Position)
    name = ident.name if ident else f"site#{site.id}"

    if life is None or life.status == SettlementStatus.OCCUPIED:
        return SiteVerdict(
            site=site, name=name, final_status=SettlementStatus.OCCUPIED,
            chain_depth=0, direct_causes_set=frozenset(),
            domains_touched=frozenset(), abandonment_event_id=None,
            nearby_event_count=0, verdict="NO_COLLAPSE",
        )

    # Find the abandonment event for this site. Gate-2 (2026-05-03) wired
    # `settlement_abandoned.direct_causes` to the resident `died` events
    # accumulated since the OCCUPIED period began, so we anchor the DAG
    # walk HERE — the abandonment is the structural collapse-event, and
    # walking backward from it captures the full chain depth:
    #   raid:       settlement_abandoned -> died -> wounded -> raid_initiated  (3)
    #   predation:  settlement_abandoned -> died -> wounded                    (2)
    #   starvation: settlement_abandoned -> died                               (1)
    # (Pre-Gate-2, this anchor was `died` because abandon_ev.direct_causes
    # was structurally empty. The harness was updated 2026-05-04 to take
    # advantage of Gate-2's wiring; threshold restored to >= 2 per spec.)
    abandon_ev: Event | None = None
    for ev in world.ledger.by_kind("settlement_abandoned"):
        if ev.actor == site:
            abandon_ev = ev
            break
    abandon_tick = abandon_ev.tick if abandon_ev else run_length

    # Layer 1: STRICT DAG depth — anchor on the site's settlement_abandoned
    # event and walk backward through direct_causes. Boundary set is the
    # union of (phase, kind) tuples seen along all backward paths.
    chain_depth = 0
    direct_causes_set: set[tuple[str, str]] = set()
    if abandon_ev is not None:
        chain_depth, b = _ledger_chain_depth_and_boundaries(world, abandon_ev.id)
        direct_causes_set.update(b)

    # Layer 2: DOMAIN BREADTH in site-activity window. Excluding
    # MOVEMENT (omnipresent noise) so a site whose only "activity"
    # was creatures wandering through doesn't trip the threshold.
    if pos is not None:
        window_start = max(0, abandon_tick - 500)
        window_end = abandon_tick
        nearby = _events_near_site(
            world, pos, radius=8, since_tick=window_start, until_tick=window_end,
        )
    else:
        nearby = []

    domains: set[str] = set()
    for ev in nearby:
        d = domain_of(ev)
        if d == "MOVEMENT":
            continue
        domains.add(d)

    # Threshold per spec: depth >= 2 means the chain reaches at least
    # `settlement_abandoned -> died -> wounded` (predation design ceiling)
    # or deeper for raid-driven collapses. Pre-Gate-2 the engine couldn't
    # produce depth >= 2 from the `died` anchor, so the harness ran at
    # >= 1 with an ENGINE-LIMIT NOTE. Gate-2 (2026-05-03) wired
    # `settlement_abandoned.direct_causes`; anchor moved here, threshold
    # restored to spec (2026-05-04).
    is_emergent = (chain_depth >= 2) and (len(domains) >= 2)
    verdict = "EMERGENT" if is_emergent else "ENGINEERED"

    return SiteVerdict(
        site=site, name=name, final_status=life.status,
        chain_depth=chain_depth, direct_causes_set=frozenset(direct_causes_set),
        domains_touched=frozenset(domains),
        abandonment_event_id=abandon_ev.id if abandon_ev else None,
        nearby_event_count=len(nearby), verdict=verdict,
    )


# ---------------------------------------------------------------------
# Trajectory snapshots & reporter
# ---------------------------------------------------------------------

def _trajectory_summary(world: World) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for ev in world.ledger:
        counts[ev.kind] += 1
    return dict(counts)


def _site_states(world: World, sites: Iterable[EntityHandle]) -> list[dict]:
    out: list[dict] = []
    for site in sites:
        ident = world.get_component(site, SettlementIdentity)
        life = world.get_component(site, SettlementLifecycle)
        # Stockpile (first matching).
        sp_qty = 0
        for sp_handle, part in world.query(PartOfSettlement):
            if part.settlement != site:
                continue
            sp = world.get_component(sp_handle, Stockpile)
            if sp is not None:
                sp_qty = sp.quantity
                break
        # Population.
        pop = sum(
            1 for _h, r in world.query(ResidentOf) if r.settlement == site
        )
        out.append({
            "name": ident.name if ident else f"site#{site.id}",
            "status": life.status.name if life else "?",
            "population": pop,
            "stockpile": sp_qty,
        })
    return out


def run_scenario(scenario: Scenario, build_fn, *, max_ticks: int = 2000) -> dict:
    world, sites = build_fn(scenario.seed)
    sched = TickScheduler(world)
    _register_phase3_systems(sched)

    # Tick loop with early-stop on full collapse.
    for t in range(max_ticks):
        sched.step()
        # Early stop: every settlement has been ABANDONED.
        all_done = all(
            (life := world.get_component(s, SettlementLifecycle)) is not None
            and life.status != SettlementStatus.OCCUPIED
            for s in sites
        )
        if all_done:
            break

    final_states = _site_states(world, sites)
    summary = _trajectory_summary(world)
    verdicts = [classify_site(world, s, run_length=world.tick) for s in sites]

    return {
        "scenario": scenario,
        "final_tick": world.tick,
        "site_states": final_states,
        "event_summary": summary,
        "verdicts": verdicts,
    }


def report(results: list[dict]) -> None:
    print("=" * 78)
    print("PHASE-3 EXIT CRITERION HARNESS — REPORT")
    print("=" * 78)
    for r in results:
        sc: Scenario = r["scenario"]
        print(f"\n--- {sc.name} (seed={sc.seed}, ran to tick {r['final_tick']}) ---")
        print(f"    {sc.description}")
        print("\n  Final settlement states:")
        for s in r["site_states"]:
            print(
                f"    {s['name']:>14}  status={s['status']:<10} "
                f"pop={s['population']:<3d} stockpile={s['stockpile']}"
            )
        print("\n  Event summary (top 12 by count):")
        sorted_kinds = sorted(
            r["event_summary"].items(), key=lambda kv: -kv[1]
        )[:12]
        for kind, count in sorted_kinds:
            print(f"    {kind:>30}  {count}")
        print("\n  Per-site verdicts:")
        for v in r["verdicts"]:
            print(
                f"    {v.name:>14}  {v.verdict:<11} "
                f"final_status={v.final_status.name:<10} "
                f"chain_depth={v.chain_depth} "
                f"domains={len(v.domains_touched)} "
                f"site_events_nearby={v.nearby_event_count}"
            )
            if v.verdict != "NO_COLLAPSE":
                print(f"      domains_touched: {sorted(v.domains_touched)}")
                print(f"      DAG (phase,kind): {sorted(v.direct_causes_set)}")
    print()
    print("=" * 78)
    # Suite verdict.
    seeds_with_emergent = sum(
        1 for r in results if any(v.verdict == "EMERGENT" for v in r["verdicts"])
    )
    suite_verdict = "MET" if seeds_with_emergent >= 2 else "NOT_MET"
    print(
        f"SUITE VERDICT: {seeds_with_emergent} of {len(results)} seeds produced "
        f">= 1 EMERGENT collapse -> exit criterion {suite_verdict}"
    )
    print("=" * 78)
    print()
    print(
        "REMINDER: harness alone does NOT gate phase-3 CLOSED. Run "
        "`pytest -m slow tests/` and confirm all marked tests pass before "
        "declaring exit met (CLAUDE.md 'Slow-Tier Smoke Tests' rule)."
    )


def main() -> None:
    builders = {
        "ECO_PRESSURE": build_eco_pressure,
        "RAID_PRESSURE": build_raid_pressure,
        "COMBINED": build_combined,
    }
    results: list[dict] = []
    for sc in SCENARIOS:
        print(f"\n>>> Running {sc.name} (seed={sc.seed}) ...", flush=True)
        results.append(run_scenario(sc, builders[sc.name]))
    print()
    report(results)


if __name__ == "__main__":
    main()
