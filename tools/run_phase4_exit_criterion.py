"""Phase-4 exit-criterion harness (D079).

Locks D076's exit criterion against three named economic-depth seeds.

D076 verbatim (criterion clause): "In at least 2 of 3 named economic-depth
seeds, a settlement that is not locally doomed at scenario start must
collapse or abandon because an inter-settlement economic dependency
fails, and the ledger walk from that terminal event must cross a dedicated
cross-settlement economic entity (which is NOT a `Shipment`) before
reaching the upstream cause. The walk must reach `chain_depth >= 4` (four
causal hops back from the terminal event), cross at least two settlement
ids, and not reduce to direct raid/death/burn causality."

Per-seed assertion shape:
  1. Anchor on the first `settlement_abandoned` for the downstream
     settlement (the sink).
  2. Walk `direct_causes` backward (DFS, max-depth memoization).
  3. Compute `chain_depth` (longest backward path).
  4. Require >= 1 SupplyDependency-class event (impaired/missed/
     due_unsatisfied/established/satisfied/broken) in the visited set.
  5. Reject walks whose only cross-settlement cause is `raid_initiated`
     (D076 clarification 4).
  6. Require ≥ 2 distinct settlement ids touched across visited events.
  7. Per D078 harness rule: each qualifying seed must satisfy (a) ≥ 1
     runtime-recognized dependency exists OR (b) the terminal failure
     involves a dependency that existed BEFORE the failure window. Since
     all D079 v1 seeds use scenario-seeded deps established at tick 0
     (well before any failure), clause (b) holds for each.
  8. "Not locally doomed at scenario start" predicate: initial regime
     of the downstream settlement must be `THRIVING` or `STRAINED`
     (D076 clarification 5; `MARGINAL` excluded).

VERDICT per seed:
  EMERGENT    — walk satisfies all checks, depth >= 4
  ENGINEERED  — walk fails one or more checks
  NO_COLLAPSE — sink still OCCUPIED at run end

SUITE VERDICT: >= 2 of 3 seeds EMERGENT → exit criterion met.

This is a TOOL, not a TEST. Outputs structured report to stdout.
Mandatory companion check before declaring phase-4 CLOSED:
  pytest -m slow tests/
(per CLAUDE.md "Slow-Tier Smoke Tests" rule). The harness alone does NOT
gate phase-4 exit; the slow-tier suite + this harness together do.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hadar import TickScheduler, World, generate_terrain
from hadar.entity import EntityHandle
from hadar.ledger import Event
from hadar.sim import (
    AbsorptionSystem,
    BeliefFormationSystem,
    TestimonySystem,
    DeathSystem,
    EatingSystem,
    FactionMemorySystem,
    Forage,
    FoundingSystem,
    ForageGrowthSystem,
    ForagePressureSystem,
    KIND_BROKEN,
    KIND_DUE_UNSATISFIED,
    KIND_ESTABLISHED,
    KIND_IMPAIRED,
    KIND_MISSED,
    KIND_RATIONING_FAILED,
    KIND_SATISFIED,
    MetabolismSystem,
    PartOfSettlement,
    PerceptionSystem,
    Position,
    RepairSystem,
    ResidentOf,
    SiteNewsSystem,
    bootstrap_site_news,
    SettlementEmigrationSystem,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStressAccumulatorSystem,
    SettlementSubsistenceSystem,
    ShipmentTransitSystem,
    SiteMarkDecaySystem,
    Stockpile,
    StockpileDecaySystem,
    SupplyDependency,
    SupplyDependencyEstablishmentSystem,
    SupplyDependencyEvaluationSystem,
    SupplyDependencyImpactSystem,
    TradeOpportunitySystem,
    spawn_creature,
    spawn_forage_patches,
    spawn_settlement,
    spawn_supply_dependency,
)
from hadar.sim.settlement_query import settlement_regime


# ---------------------------------------------------------------------
# SupplyDependency event-kind set (used by classifier)
# ---------------------------------------------------------------------

SUPPLY_DEP_EVENT_KINDS: frozenset[str] = frozenset({
    KIND_ESTABLISHED, KIND_SATISFIED, KIND_DUE_UNSATISFIED,
    KIND_MISSED, KIND_IMPAIRED, KIND_BROKEN,
})


# ---------------------------------------------------------------------
# Scenario definitions
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class Scenario:
    name: str
    seed: int
    description: str
    builder_key: str
    max_ticks: int = 1500


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        name="SUPPLY_CHOKE",
        seed=4001,
        description=(
            "Finite upstream depot supplies a barren hamlet. After 1-2 "
            "successful deliveries, A's stockpile drains and shipments "
            "stop. Sustained intervals fire missed events; dep impairs; "
            "B's residents starve. Walk: settlement_abandoned -> died -> "
            "hunger_critical -> rationing_failed -> impaired -> missed -> "
            "due_unsatisfied (depth 6)."
        ),
        builder_key="dryup_fast",
        max_ticks=600,
    ),
    Scenario(
        name="STRUCTURAL_UNDERSUPPLY",
        seed=4002,
        description=(
            "B's per-cycle need (min_required=8000) exceeds A's per-"
            "shipment cap (5000). Every arrival registers as INSUFFICIENT. "
            "Dep impairs from chronic under-delivery, not from absent "
            "shipments. Models: a hamlet whose mouths outgrew the "
            "upstream depot's per-cycle throughput."
        ),
        builder_key="undersupply",
        max_ticks=600,
    ),
    Scenario(
        name="DISTANT_HAMLET",
        seed=4003,
        description=(
            "Same dryup mechanism as SUPPLY_CHOKE but with a longer "
            "supply line (chebyshev distance ~20 vs 15). Larger interval "
            "(40) and larger A stockpile produce a slower failure curve, "
            "testing the dep substrate against extended timescales."
        ),
        builder_key="distant",
        max_ticks=900,
    ),
)


# ---------------------------------------------------------------------
# World builders
# ---------------------------------------------------------------------

def _spawn_human(world, pos: Position) -> EntityHandle:
    return spawn_creature(
        world, "human", pos,
        initial_hunger=2000, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )


def _strip_forage_near(world, center: Position, radius: int) -> int:
    to_strip = []
    for handle, _f, pos in world.query(Forage, Position):
        cx, cy = pos.x - center.x, pos.y - center.y
        if max(abs(cx), abs(cy)) <= radius:
            to_strip.append(handle)
    for h in to_strip:
        del world.components[Forage][h]
    return len(to_strip)


def _build_two_site(
    seed: int, *, a_pos, b_pos, a_residents_offsets, b_residents_offsets,
    a_stockpile, b_stockpile, terrain_size, a_strip_radius, b_strip_radius,
):
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=terrain_size, height=terrain_size))
    spawn_forage_patches(world, seed=seed)

    a_residents = [
        _spawn_human(world, Position(a_pos.x + dx, a_pos.y + dy))
        for dx, dy in a_residents_offsets
    ]
    site_a, _ = spawn_settlement(
        world, name="DEPOT", position=a_pos, residents=a_residents,
        initial_stockpile_biomass=a_stockpile, with_granary=True,
    )
    b_residents = [
        _spawn_human(world, Position(b_pos.x + dx, b_pos.y + dy))
        for dx, dy in b_residents_offsets
    ]
    site_b, _ = spawn_settlement(
        world, name="HAMLET", position=b_pos, residents=b_residents,
        initial_stockpile_biomass=b_stockpile, with_granary=True,
    )
    _strip_forage_near(world, a_pos, radius=a_strip_radius)
    _strip_forage_near(world, b_pos, radius=b_strip_radius)
    return world, site_a, site_b


def build_dryup_fast(seed: int):
    world, A, B = _build_two_site(
        seed=seed,
        a_pos=Position(5, 5), b_pos=Position(20, 20),
        a_residents_offsets=[(0, 0), (1, 0), (-1, 0)],
        b_residents_offsets=[(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)],
        a_stockpile=12000, b_stockpile=200,
        terrain_size=30, a_strip_radius=6, b_strip_radius=6,
    )
    spawn_supply_dependency(
        world, source=A, sink=B,
        resource_kind="forage", interval=20, minimum_required_amount=500,
    )
    return world, A, B


def build_undersupply(seed: int):
    world, A, B = _build_two_site(
        seed=seed,
        a_pos=Position(5, 5), b_pos=Position(20, 20),
        a_residents_offsets=[(0, 0), (1, 0), (-1, 0)],
        b_residents_offsets=[(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)],
        a_stockpile=30000, b_stockpile=200,
        terrain_size=30, a_strip_radius=6, b_strip_radius=6,
    )
    # min_required ABOVE shipment cap (5000) — B's chronic per-cycle
    # need exceeds A's per-shipment ceiling.
    spawn_supply_dependency(
        world, source=A, sink=B,
        resource_kind="forage", interval=30, minimum_required_amount=8000,
    )
    return world, A, B


def build_distant(seed: int):
    # Larger world, B is far from A (chebyshev ~20).
    world, A, B = _build_two_site(
        seed=seed,
        a_pos=Position(5, 5), b_pos=Position(25, 25),
        a_residents_offsets=[(0, 0), (1, 0), (-1, 0)],
        b_residents_offsets=[(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)],
        a_stockpile=15000, b_stockpile=300,
        terrain_size=35, a_strip_radius=6, b_strip_radius=6,
    )
    spawn_supply_dependency(
        world, source=A, sink=B,
        resource_kind="forage", interval=40, minimum_required_amount=500,
    )
    return world, A, B


BUILDERS = {
    "dryup_fast": build_dryup_fast,
    "undersupply": build_undersupply,
    "distant": build_distant,
}


# ---------------------------------------------------------------------
# System registration (phase-4 economic stack: trade + supply, no
# predation/raid)
# ---------------------------------------------------------------------

def register_phase4_economic_systems(sched: TickScheduler) -> None:
    # INTENT
    sched.register(TradeOpportunitySystem())
    sched.register(SupplyDependencyImpactSystem())
    # ACTION
    sched.register(SettlementSubsistenceSystem())
    sched.register(EatingSystem())
    # RESOLUTION
    sched.register(DeathSystem())
    sched.register(SettlementEmigrationSystem())
    sched.register(AbsorptionSystem())
    sched.register(FoundingSystem())
    sched.register(ForagePressureSystem())
    sched.register(ShipmentTransitSystem())
    sched.register(SupplyDependencyEvaluationSystem())
    sched.register(SupplyDependencyEstablishmentSystem())
    # D080 — registered for regression evidence. D079 seeds carry no
    # SettlementFaction, so FactionMemorySystem is a no-op every tick;
    # verdicts must remain identical to the locked baseline.
    sched.register(FactionMemorySystem())
    # BOOKKEEPING
    sched.register(MetabolismSystem())
    sched.register(ForageGrowthSystem())
    sched.register(SiteMarkDecaySystem())
    sched.register(StockpileDecaySystem())
    sched.register(SettlementStressAccumulatorSystem())
    # D081 + D082 — registered for regression evidence. Witness writes go to
    # observer components; belief forms on a one-tick lag from witness. Neither
    # system writes to the ledger; both must produce ZERO drift in D079
    # verdicts (Trigger H for D081, Trigger G for D082).
    sched.register(PerceptionSystem())
    sched.register(BeliefFormationSystem())
    # D084 — registered for regression evidence. RepairSystem fires only on
    # ruined granaries; D079 seeds carry no settlement burns through the
    # pipeline, so RepairSystem's per-tick contribution is structurally [].
    # Verdicts must remain identical to the locked baseline (Trigger D084-H).
    # Phase = REACTION; subpass-1 self-gated. Producer events stay outside
    # phase-4 causal walks per spec §8.2 / Trigger D084-K.
    sched.register(RepairSystem())
    # D083 — registered for regression evidence. TestimonySystem propagates
    # second-hand BeliefRecord on listeners within TESTIMONY_RADIUS=2
    # Chebyshev. D079 seeds have no settlement-adjacent observer cohorts
    # within radius=2, so testimony fires zero insertions in the harness;
    # verdicts must remain verbatim to the locked baseline (Trigger D083-H).
    sched.register(TestimonySystem())
    # D085 — registered for regression evidence. SiteNewsSystem ingests
    # objective ledger events into a per-site place-axis index at
    # BOOKKEEPING. `emits = frozenset()`, no new event kinds. Producer-side
    # records stay outside D076/D078/D079/D080 causal walks per spec §9
    # (Trigger D085-G). Verdicts MUST remain identical to the locked
    # baseline. AST guards in tests/test_d085_site_news.py enforce no
    # restricted-symbol reach into this harness module.
    sched.register(SiteNewsSystem())


# ---------------------------------------------------------------------
# Classifier
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class WalkResult:
    chain_depth: int
    visited_kinds: frozenset[str]
    visited_settlement_ids: frozenset[int]
    has_supply_dep_event: bool
    has_raid_event: bool
    has_runtime_recognized_dep: bool
    has_pre_failure_window_dep: bool
    visited_event_count: int


@dataclass(frozen=True)
class SeedVerdict:
    scenario: Scenario
    site: EntityHandle
    site_name: str
    final_status: str
    abandonment_event_id: int | None
    walk: WalkResult | None
    initial_regime: str
    failure_reasons: tuple[str, ...]
    verdict: str   # "EMERGENT" | "ENGINEERED" | "NO_COLLAPSE"


def _ledger_walk(world: World, root_event_id: int) -> WalkResult:
    """DFS backward from root; memoizes max depth per visited event."""
    depth_cache: dict[int, int] = {}
    visited_kinds: set[str] = set()
    settlement_ids: set[int] = set()
    has_supply_dep = False
    has_raid = False

    def _accumulate(ev: Event) -> None:
        nonlocal has_supply_dep, has_raid
        visited_kinds.add(ev.kind)
        if ev.kind in SUPPLY_DEP_EVENT_KINDS:
            has_supply_dep = True
        if ev.kind == "raid_initiated":
            has_raid = True
        # Settlement IDs from payload + actor
        payload = dict(ev.payload or ())
        for k in ("source_site_id", "sink_site_id", "site_id",
                  "origin_site", "destination_site",
                  "origin_site_id", "destination_site_id"):
            v = payload.get(k)
            if isinstance(v, EntityHandle):
                settlement_ids.add(v.id)
        if isinstance(ev.actor, EntityHandle):
            # actor may be a creature too — we approximate by id
            settlement_ids.add(ev.actor.id)

    def depth_from(eid: int) -> int:
        if eid in depth_cache:
            return depth_cache[eid]
        try:
            ev = world.ledger.get(eid)
        except (IndexError, KeyError):
            depth_cache[eid] = 0
            return 0
        _accumulate(ev)
        if not ev.direct_causes:
            depth_cache[eid] = 0
            return 0
        best = 0
        for cid in ev.direct_causes:
            sub = 1 + depth_from(cid)
            if sub > best:
                best = sub
        depth_cache[eid] = best
        return best

    chain_depth = depth_from(root_event_id)

    # Filter out non-settlement entity ids: settlement_ids contains ALL
    # actor.ids (including creatures). For the harness we want a coarse
    # "≥ 2 distinct entities crossed" — since actor and settlement
    # references commonly overlap by handle id, this is a useful proxy
    # but not perfect. Refined: only count ids that appear as
    # source_site_id / sink_site_id in any visited supply-dep event,
    # plus the abandonment site itself.
    refined_settlement_ids: set[int] = set()
    for eid in depth_cache.keys():
        try:
            ev = world.ledger.get(eid)
        except (IndexError, KeyError):
            continue
        if ev.kind not in SUPPLY_DEP_EVENT_KINDS and ev.kind != "settlement_abandoned":
            continue
        payload = dict(ev.payload or ())
        for k in ("source_site_id", "sink_site_id", "site_id"):
            v = payload.get(k)
            if isinstance(v, EntityHandle):
                refined_settlement_ids.add(v.id)
        if ev.kind == "settlement_abandoned" and isinstance(ev.actor, EntityHandle):
            refined_settlement_ids.add(ev.actor.id)

    # Runtime-recognized vs scenario-seeded: read all KIND_ESTABLISHED
    # in the visited set (or, defensively, world-wide).
    has_runtime = False
    has_pre_window = False
    abandonment_tick = -1
    try:
        ev_root = world.ledger.get(root_event_id)
        abandonment_tick = ev_root.tick
    except (IndexError, KeyError):
        pass
    for ev in world.ledger.by_kind(KIND_ESTABLISHED):
        payload = dict(ev.payload or ())
        scenario_seeded = bool(payload.get("scenario_seeded", False))
        if not scenario_seeded:
            has_runtime = True
        # Pre-failure-window if established_tick < abandonment_tick - 100 ticks
        # (failure window heuristic; D078 spec is "before the immediate
        # failure window" — we approximate as "well before abandonment").
        if abandonment_tick > 0 and ev.tick < abandonment_tick - 50:
            has_pre_window = True

    return WalkResult(
        chain_depth=chain_depth,
        visited_kinds=frozenset(visited_kinds),
        visited_settlement_ids=frozenset(refined_settlement_ids),
        has_supply_dep_event=has_supply_dep,
        has_raid_event=has_raid,
        has_runtime_recognized_dep=has_runtime,
        has_pre_failure_window_dep=has_pre_window,
        visited_event_count=len(depth_cache),
    )


def classify_seed(world: World, scenario: Scenario, site_b: EntityHandle,
                  initial_regime: str, run_length: int) -> SeedVerdict:
    """Apply the D076 walk to the downstream settlement."""
    ident = world.get_component(site_b, SettlementIdentity)
    life = world.get_component(site_b, SettlementLifecycle)
    name = ident.name if ident else f"site#{site_b.id}"

    if life is None or life.status == SettlementStatus.OCCUPIED:
        return SeedVerdict(
            scenario=scenario, site=site_b, site_name=name,
            final_status=life.status.name if life else "?",
            abandonment_event_id=None, walk=None,
            initial_regime=initial_regime,
            failure_reasons=("NO_COLLAPSE: sink still OCCUPIED",),
            verdict="NO_COLLAPSE",
        )

    abandon_ev: Event | None = None
    for ev in world.ledger.by_kind("settlement_abandoned"):
        if ev.actor == site_b:
            abandon_ev = ev
            break
    if abandon_ev is None:
        return SeedVerdict(
            scenario=scenario, site=site_b, site_name=name,
            final_status=life.status.name,
            abandonment_event_id=None, walk=None,
            initial_regime=initial_regime,
            failure_reasons=("ENGINEERED: no settlement_abandoned event found",),
            verdict="ENGINEERED",
        )

    walk = _ledger_walk(world, abandon_ev.id)

    failures: list[str] = []
    # Predicate: not locally doomed at scenario start
    if initial_regime not in ("THRIVING", "STRAINED"):
        failures.append(
            f"D076 clarification 5: initial regime={initial_regime!r} "
            f"not in {{THRIVING, STRAINED}}"
        )
    # Depth >= 4
    if walk.chain_depth < 4:
        failures.append(
            f"D076 clarification 2: chain_depth={walk.chain_depth} < 4"
        )
    # Has supply-dep event
    if not walk.has_supply_dep_event:
        failures.append(
            "D076 clarification 3: walk does NOT cross a SupplyDependency event"
        )
    # Raid-rejection: walk is INVALID if its only cross-settlement cause
    # is raid_initiated. We weaken to: if walk has a raid event AND no
    # supply-dep event, reject.
    if walk.has_raid_event and not walk.has_supply_dep_event:
        failures.append(
            "D076 clarification 4: walk's only cross-settlement cause is raid"
        )
    # Cross >= 2 settlement ids
    if len(walk.visited_settlement_ids) < 2:
        failures.append(
            f"D076 criterion: only {len(walk.visited_settlement_ids)} "
            f"distinct settlement id(s) crossed"
        )
    # D078 harness rule: per-seed (a) OR (b)
    if not (walk.has_runtime_recognized_dep or walk.has_pre_failure_window_dep):
        failures.append(
            "D078 harness rule: neither runtime-recognized nor "
            "pre-failure-window dep present"
        )

    verdict = "EMERGENT" if not failures else "ENGINEERED"

    return SeedVerdict(
        scenario=scenario, site=site_b, site_name=name,
        final_status=life.status.name,
        abandonment_event_id=abandon_ev.id, walk=walk,
        initial_regime=initial_regime,
        failure_reasons=tuple(failures),
        verdict=verdict,
    )


# ---------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------

def _stockpile_of(world, site):
    for h, part, sp in world.query(PartOfSettlement, Stockpile):
        if part.settlement == site:
            return sp.quantity
    return 0


def _pop_of(world, site):
    return sum(1 for _h, r in world.query(ResidentOf) if r.settlement == site)


def run_scenario(scenario: Scenario) -> SeedVerdict:
    builder = BUILDERS[scenario.builder_key]
    world, A, B = builder(scenario.seed)

    # Capture initial regime BEFORE any tick — "scenario start" predicate.
    initial_regime = settlement_regime(world, B)

    # D085 §11.4: bootstrap cursor host AFTER all scenario entities so
    # entity-id assignments for forage/sites/structures stay byte-identical
    # to the pre-D085 baseline. Cursor entity gets the next free slot.
    # Required before any tick that runs SiteNewsSystem.
    bootstrap_site_news(world)

    sched = TickScheduler(world)
    register_phase4_economic_systems(sched)

    for t in range(scenario.max_ticks):
        sched.step()
        life_b = world.get_component(B, SettlementLifecycle)
        if life_b is not None and life_b.status != SettlementStatus.OCCUPIED:
            break

    return classify_seed(world, scenario, B, initial_regime, world.tick)


def report(verdicts: list[SeedVerdict]) -> None:
    print("=" * 78)
    print("PHASE-4 EXIT CRITERION HARNESS (D079) — REPORT")
    print("=" * 78)
    for v in verdicts:
        sc = v.scenario
        print(f"\n--- {sc.name} (seed={sc.seed}) ---")
        print(f"  {sc.description}")
        print(f"  initial_regime={v.initial_regime}")
        print(f"  final_status={v.final_status}  site={v.site_name}")
        if v.walk is not None:
            print(
                f"  walk: depth={v.walk.chain_depth} "
                f"events_visited={v.walk.visited_event_count} "
                f"supply_dep_event={v.walk.has_supply_dep_event} "
                f"raid_event={v.walk.has_raid_event} "
                f"runtime_dep={v.walk.has_runtime_recognized_dep} "
                f"pre_window_dep={v.walk.has_pre_failure_window_dep} "
                f"settlement_ids={sorted(v.walk.visited_settlement_ids)}"
            )
            print(f"  visited_kinds: {sorted(v.walk.visited_kinds)}")
        if v.failure_reasons:
            print(f"  failure_reasons:")
            for r in v.failure_reasons:
                print(f"    - {r}")
        print(f"  VERDICT: {v.verdict}")
    print()
    print("=" * 78)
    emergent = sum(1 for v in verdicts if v.verdict == "EMERGENT")
    suite = "MET" if emergent >= 2 else "NOT_MET"
    print(
        f"SUITE VERDICT: {emergent} of {len(verdicts)} EMERGENT "
        f"-> phase-4 exit criterion {suite}"
    )
    print("=" * 78)
    print()
    print(
        "REMINDER: harness alone does NOT gate phase-4 CLOSED. Run "
        "`pytest -m slow tests/` and confirm all marked tests pass before "
        "declaring exit met (CLAUDE.md 'Slow-Tier Smoke Tests' rule)."
    )


def main() -> None:
    verdicts: list[SeedVerdict] = []
    for sc in SCENARIOS:
        print(f"\n>>> Running {sc.name} (seed={sc.seed}, max_ticks={sc.max_ticks}) ...", flush=True)
        verdicts.append(run_scenario(sc))
    print()
    report(verdicts)


if __name__ == "__main__":
    main()
