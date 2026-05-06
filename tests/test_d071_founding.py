"""D071 founding-from-overflow tests (TDD-first, failing until D071 build).

D071 closes the second multi-settlement seam from D070's deferred sequencing:
emigrants (creatures with `Emigrating`, no `ResidentOf`) who do NOT get absorbed
by an existing settlement and who DWELL near at least 2 other eligible emigrants
for `FOUNDING_DWELL_TICKS` ticks FOUND a new settlement at the cohort's
Chebyshev medoid. First settlement-count-changing mechanic in the simulation.

Locks (DECISIONS.md, D071):

- Founder-anchored dwell, NOT cluster-handle tracking. Per-emigrant
  `FoundingCandidate(support_ticks, since_tick)` component is the proxy for
  cluster identity.
- Single LinkedAction via the new `Ref(key)` symbolic-handle resolution
  in the mutation API. CreateEntity gets an optional `key`; subsequent
  AddComponents and event payloads use `Ref(key)` to reference the new
  handle without observable intermediate state.
- Cohort definition is **as-of-firing-tick**: founder + currently nearby
  eligible emigrants within Chebyshev-`FOUNDING_CLUSTER_RADIUS`. Late-joiners
  are included.
- Anti-thrash gates (three): (1) D070-eligibility exclusion (a candidate
  inside any OCCUPIED non-origin settlement's absorption radius and past
  the depart-tick gate is going to be absorbed; do NOT also fire founding);
  (2) disjoint cohort enforcement via local `claimed_emigrants` set per
  run(); (3) post-founding exclusion (the founded settlement is OCCUPIED
  immediately and excludes nearby emigrants on subsequent ticks).
- Lapse semantics: candidate dies → `DestroyEntity` cleans up the
  component naturally; candidate absorbed → next tick FoundingSystem
  removes the orphaned component; candidate moves out of cluster →
  same-tick FoundingSystem removes the component.
- `FoundedBy(site, founded_tick)` provenance attached to each founder;
  membership invariant extends `FoundedBy requires ResidentOf`.
- No granary at founding (D068 storage protection is construction history,
  not a free spawn reward).
- Initial stockpile = 0. `Hunger` is a deficit, NOT founding capital.
- Naming: `f"Founded_{founder.id}_t{tick}"`. Deterministic.
- Phase: RESOLUTION, registered AFTER `AbsorptionSystem`.

TDD ORDER (mandatory per user 2026-05-02): lapse unit tests FIRST, then
control smoke, then positive smoke, then implementation. The lapse
mechanic is the hardest invariant to protect and the easiest to
accidentally break during implementation.
"""

from dataclasses import replace

from hadar import TickScheduler, World, generate_terrain
from hadar.command import Ref  # NEW: symbolic-handle resolution sentinel
from hadar.sim import (
    AbsorbedFrom,
    AbsorptionSystem,
    DEFAULT_ABSORPTION_RADIUS,
    DeathSystem,
    Emigrating,
    FOUNDING_CLUSTER_RADIUS,
    FOUNDING_DWELL_TICKS,
    FOUNDING_MIN_COHORT_SIZE,
    FoundedBy,
    FoundingCandidate,
    FoundingSystem,
    GranaryStorage,
    MIN_DEPART_TICKS_BEFORE_ABSORPTION,
    PartOfSettlement,
    Position,
    ResidentOf,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    Stockpile,
    Structure,
    Vitality,
    spawn_creature,
    spawn_settlement,
)


# --------------------------- helpers ---------------------------------------


def _build_origin_world(seed: int, *, origin_pos=Position(5, 5)):
    """Minimal world: one origin settlement, deterministic terrain.

    Uses a tiny 20x20 grid (cheaper than D070's 40x40) and registers no
    ecology systems. D071 founding is exercised at the input boundary —
    we manually inject emigrants at known positions and step the
    FoundingSystem (plus DeathSystem / AbsorptionSystem when needed).
    """
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=20, height=20))
    site, _sp = spawn_settlement(
        world,
        name="ORIGIN",
        position=origin_pos,
        residents=(),
        initial_stockpile_biomass=0,
        with_granary=False,
    )
    return world, site


def _make_emigrant(world, *, origin_site, pos, departed_tick=0,
                   vitality=10000, hunger=500, age=3000):
    e = spawn_creature(
        world, "human", pos,
        initial_hunger=hunger,
        initial_vitality=vitality,
        initial_age=age,
        as_predator=False,
    )
    world.components.setdefault(Emigrating, {})[e] = Emigrating(
        origin_site=origin_site,
        departed_tick=departed_tick,
    )
    return e


def _preseed_candidate(world, emigrant, *, support_ticks, since_tick=0):
    world.components.setdefault(FoundingCandidate, {})[emigrant] = FoundingCandidate(
        support_ticks=support_ticks,
        since_tick=since_tick,
    )


def _founded_events(world):
    return [e for e in world.ledger if e.kind == "settlement_founded"]


def _new_sites(world, before_tick: int):
    """Return SettlementSite handles created at or after `before_tick`."""
    out = []
    for site, ident in world.query(SettlementIdentity):
        if ident.founded_at_tick >= before_tick:
            out.append(site)
    return out


def _assert_membership_invariant(world):
    """Mutual exclusion: no entity holds both ResidentOf AND Emigrating.
    Implications: AbsorbedFrom requires ResidentOf; FoundedBy requires
    ResidentOf."""
    resident_store = world.components.get(ResidentOf, {}) or {}
    emigrating_store = world.components.get(Emigrating, {}) or {}
    absorbed_store = world.components.get(AbsorbedFrom, {}) or {}
    founded_store = world.components.get(FoundedBy, {}) or {}

    overlapping = set(resident_store.keys()) & set(emigrating_store.keys())
    assert not overlapping, (
        f"D070/D071 membership invariant: entities hold both "
        f"ResidentOf AND Emigrating: {overlapping}"
    )

    orphan_absorbed = set(absorbed_store.keys()) - set(resident_store.keys())
    assert not orphan_absorbed, (
        f"D070 membership invariant: AbsorbedFrom WITHOUT ResidentOf: "
        f"{orphan_absorbed}"
    )

    orphan_founded = set(founded_store.keys()) - set(resident_store.keys())
    assert not orphan_founded, (
        f"D071 membership invariant: FoundedBy WITHOUT ResidentOf: "
        f"{orphan_founded}"
    )


# =================== LAPSE UNIT TESTS (TDD-first) =========================
#
# Per user 2026-05-02: lapse mechanics are written and asserted FIRST.
# These are the hardest invariant to protect during implementation —
# silent regressions on the eligibility-fails branches are easy to
# introduce. Catching them here protects the rest of the build.
#
# ===========================================================================


def test_d071_candidate_dies_before_threshold_no_founding():
    """Candidate at support_ticks=9 dies before stepping. DeathSystem
    destroys the entity in RESOLUTION; FoundingSystem (registered after)
    sees vitality=0 at phase-start and does NOT fire founding. The
    nearby emigrants remain emigrants. No `settlement_founded` event."""
    world, origin = _build_origin_world(seed=1, origin_pos=Position(5, 5))
    # Three emigrants outside any settlement absorption radius. Origin
    # at (5,5), absorption radius 4. Place cluster at (15,15) — cheb
    # distance 10 from origin, well outside.
    e1 = _make_emigrant(world, origin_site=origin, pos=Position(15, 15))
    e2 = _make_emigrant(world, origin_site=origin, pos=Position(15, 16))
    e3 = _make_emigrant(world, origin_site=origin, pos=Position(16, 15))
    # Past depart-tick gate.
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1
    # e1 is the founder candidate, near threshold.
    _preseed_candidate(world, e1, support_ticks=FOUNDING_DWELL_TICKS - 1)
    # Kill e1 at phase-start.
    world.components[Vitality][e1] = replace(
        world.components[Vitality][e1], value=0
    )

    sched = TickScheduler(world)
    sched.register(DeathSystem())
    sched.register(FoundingSystem())
    sched.step()

    # No founding fired.
    assert _founded_events(world) == [], (
        "candidate that died before threshold should NOT fire founding"
    )
    # The two surviving emigrants remain emigrants.
    for e in (e2, e3):
        assert world.get_component(e, Emigrating) is not None, (
            f"surviving emigrant {e} should still hold Emigrating"
        )
        assert world.get_component(e, ResidentOf) is None, (
            f"surviving emigrant {e} should NOT have ResidentOf"
        )
    _assert_membership_invariant(world)


def test_d071_candidate_absorbed_before_threshold_no_founding():
    """Candidate at support_ticks=9 is moved adjacent to a destination
    settlement so D070 absorbs them this tick. AbsorptionSystem
    (registered before FoundingSystem in RESOLUTION) flips them; D071's
    eligibility predicate excludes D070-eligible emigrants from the
    candidate pool, so founding does NOT fire. The orphan FoundingCandidate
    is cleared on this tick or the next via lapse."""
    world, origin = _build_origin_world(seed=2, origin_pos=Position(2, 2))
    # Add a destination settlement at (15,15). Emigrants at (15,15) are
    # inside its absorption radius.
    dest, _ = spawn_settlement(
        world, name="DEST", position=Position(15, 15),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    e1 = _make_emigrant(world, origin_site=origin, pos=Position(15, 15))
    e2 = _make_emigrant(world, origin_site=origin, pos=Position(15, 16))
    e3 = _make_emigrant(world, origin_site=origin, pos=Position(16, 15))
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1
    _preseed_candidate(world, e1, support_ticks=FOUNDING_DWELL_TICKS - 1)

    sched = TickScheduler(world)
    sched.register(AbsorptionSystem())
    sched.register(FoundingSystem())
    sched.step()

    # No founding fired.
    assert _founded_events(world) == [], (
        "candidate inside D070 absorption radius should be absorbed, NOT "
        "fire founding"
    )
    # e1 was absorbed into DEST.
    res = world.get_component(e1, ResidentOf)
    assert res is not None and res.settlement == dest, (
        f"e1 should be ResidentOf DEST, got {res}"
    )
    # FoundingCandidate is cleared (either by lapse this tick or by
    # subsequent eligibility — for the absorbed entity, D071 design is
    # to clean up on the next tick. Either way, after this tick the
    # entity holds ResidentOf and no Emigrating; the membership
    # invariant must hold and FoundedBy must be absent.)
    assert world.get_component(e1, FoundedBy) is None, (
        "absorbed emigrant must NOT also receive FoundedBy"
    )
    _assert_membership_invariant(world)


def test_d071_candidate_loses_cohort_before_threshold_no_founding():
    """Candidate at support_ticks=9 has its cohort dispersed (only 1
    nearby eligible peer remains). FoundingSystem's eligibility
    predicate fails (need ≥`FOUNDING_MIN_COHORT_SIZE - 1` peers). Lapse
    fires: FoundingCandidate is REMOVED and no founding event."""
    world, origin = _build_origin_world(seed=3, origin_pos=Position(2, 2))
    e1 = _make_emigrant(world, origin_site=origin, pos=Position(15, 15))
    e2 = _make_emigrant(world, origin_site=origin, pos=Position(15, 16))
    # e3 is far away — not within FOUNDING_CLUSTER_RADIUS of e1.
    far_x = 15 + FOUNDING_CLUSTER_RADIUS + 5
    e3 = _make_emigrant(world, origin_site=origin, pos=Position(far_x, 15))
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1
    _preseed_candidate(world, e1, support_ticks=FOUNDING_DWELL_TICKS - 1)

    sched = TickScheduler(world)
    sched.register(FoundingSystem())
    sched.step()

    # No founding fired.
    assert _founded_events(world) == [], (
        "candidate with too-few nearby peers should lapse, NOT found"
    )
    # The candidate's FoundingCandidate component is cleared.
    assert world.get_component(e1, FoundingCandidate) is None, (
        "lapsed candidate should have FoundingCandidate REMOVED"
    )
    # All three remain emigrants.
    for e in (e1, e2, e3):
        assert world.get_component(e, Emigrating) is not None
    _assert_membership_invariant(world)


def test_d071_orphan_founding_candidate_cleared_when_no_emigrating():
    """A FoundingCandidate left attached to a creature that no longer
    has Emigrating (e.g., absorbed last tick by a system that didn't
    clean up) is removed by FoundingSystem on the next tick — defense in
    depth against orphan state."""
    world, origin = _build_origin_world(seed=4, origin_pos=Position(2, 2))
    dest, _ = spawn_settlement(
        world, name="DEST", position=Position(15, 15),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    # An entity that is ResidentOf DEST (not Emigrating) but somehow
    # still carries a stale FoundingCandidate.
    creature = spawn_creature(
        world, "human", Position(15, 15),
        initial_hunger=0, initial_vitality=10000, initial_age=3000,
        as_predator=False,
    )
    world.components.setdefault(ResidentOf, {})[creature] = ResidentOf(
        settlement=dest,
    )
    _preseed_candidate(world, creature, support_ticks=5)

    sched = TickScheduler(world)
    sched.register(FoundingSystem())
    sched.step()

    assert world.get_component(creature, FoundingCandidate) is None, (
        "orphan FoundingCandidate (no Emigrating) must be cleared"
    )
    # And founding does NOT fire for an entity that isn't even an emigrant.
    assert _founded_events(world) == []
    _assert_membership_invariant(world)


# ============== LATE-JOINER UNIT TEST (per user 2026-05-02) ================


def test_d071_cohort_includes_late_joiner_at_firing_tick():
    """A cohort can include emigrants that weren't part of the original
    dwelling group, as long as they're nearby and eligible at the
    FIRING tick. Per Codex's "current nearby eligible emigrants" semantic.

    Setup: e1 (founder), e2 are dwelling near each other; e3 was far
    away the whole time. At tick T+1, e3 is moved adjacent to e1 right
    before stepping. At firing tick: founder e1 hits support_ticks=10,
    cohort is {e1, e2, e3} INCLUDING e3 even though e3 just arrived."""
    world, origin = _build_origin_world(seed=5, origin_pos=Position(2, 2))
    e1 = _make_emigrant(world, origin_site=origin, pos=Position(15, 15))
    e2 = _make_emigrant(world, origin_site=origin, pos=Position(15, 16))
    e3 = _make_emigrant(world, origin_site=origin, pos=Position(15, 14))  # newly arrived
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1
    # e1 at threshold; e2 already a candidate; e3 brand new (no candidate yet).
    _preseed_candidate(world, e1, support_ticks=FOUNDING_DWELL_TICKS - 1)
    _preseed_candidate(world, e2, support_ticks=2)
    # No FoundingCandidate on e3 to simulate "just arrived".

    sched = TickScheduler(world)
    sched.register(FoundingSystem())
    sched.step()

    founded = _founded_events(world)
    assert len(founded) == 1, (
        f"expected exactly one founding event, got {len(founded)}"
    )
    payload = dict(founded[0].payload or {})
    cohort_ids = set(payload.get("cohort_ids", []))
    expected = {(e1.id, e1.generation), (e2.id, e2.generation),
                (e3.id, e3.generation)}
    assert cohort_ids == expected, (
        f"cohort should be all three nearby eligible emigrants at firing "
        f"tick (including late-joiner e3); got {cohort_ids}, expected {expected}"
    )
    # All three flipped to ResidentOf the new site.
    for e in (e1, e2, e3):
        assert world.get_component(e, Emigrating) is None
        res = world.get_component(e, ResidentOf)
        assert res is not None
        fb = world.get_component(e, FoundedBy)
        assert fb is not None and fb.site == res.settlement
    _assert_membership_invariant(world)


# ===================== CONTROL SMOKES =====================================


def test_d071_control_undersized_cohort_no_founding():
    """Control: only 2 emigrants in cluster (below MIN_COHORT_SIZE=3).
    Founder candidate hits support_ticks=10 but cohort is too small;
    founding does NOT fire. Eligibility predicate rejects."""
    world, origin = _build_origin_world(seed=10, origin_pos=Position(2, 2))
    e1 = _make_emigrant(world, origin_site=origin, pos=Position(15, 15))
    e2 = _make_emigrant(world, origin_site=origin, pos=Position(15, 16))
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1
    _preseed_candidate(world, e1, support_ticks=FOUNDING_DWELL_TICKS - 1)

    sched = TickScheduler(world)
    sched.register(FoundingSystem())
    sched.step()

    assert _founded_events(world) == [], (
        f"undersized cohort (2 < {FOUNDING_MIN_COHORT_SIZE}) must NOT fire founding"
    )
    # Both remain emigrants; e1's lapsed candidate is removed.
    for e in (e1, e2):
        assert world.get_component(e, Emigrating) is not None
        assert world.get_component(e, ResidentOf) is None
    assert world.get_component(e1, FoundingCandidate) is None
    _assert_membership_invariant(world)


def test_d071_control_split_cohort_no_founding():
    """Control: 3 emigrants but split outside FOUNDING_CLUSTER_RADIUS.
    No founder ever has ≥2 nearby eligible peers; founding does NOT fire."""
    world, origin = _build_origin_world(seed=11, origin_pos=Position(2, 2))
    far = FOUNDING_CLUSTER_RADIUS + 3
    e1 = _make_emigrant(world, origin_site=origin, pos=Position(15, 15))
    e2 = _make_emigrant(world, origin_site=origin, pos=Position(15 + far, 15))
    e3 = _make_emigrant(world, origin_site=origin, pos=Position(15, 15 + far))
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1
    # Preseed all three near threshold; none have nearby peers.
    _preseed_candidate(world, e1, support_ticks=FOUNDING_DWELL_TICKS - 1)
    _preseed_candidate(world, e2, support_ticks=FOUNDING_DWELL_TICKS - 1)
    _preseed_candidate(world, e3, support_ticks=FOUNDING_DWELL_TICKS - 1)

    sched = TickScheduler(world)
    sched.register(FoundingSystem())
    sched.step()

    assert _founded_events(world) == [], (
        "split cohort (no nearby peers) must NOT fire founding"
    )
    for e in (e1, e2, e3):
        assert world.get_component(e, Emigrating) is not None
        # All three lapse since they have no nearby peers.
        assert world.get_component(e, FoundingCandidate) is None
    _assert_membership_invariant(world)


# ===================== POSITIVE SMOKE =====================================


def test_d071_positive_founding_fires_with_full_assertions():
    """The full positive smoke: 3 alive emigrants in Chebyshev-3 cluster,
    past the depart-tick gate, outside all absorption radii. Preseed
    `FoundingCandidate(support_ticks=9)` on the founder. Step once.

    Assertions:
    - Exactly one `settlement_founded` event in the ledger.
    - Event payload has resolved (non-Ref) site/stockpile IDs.
    - A new SettlementSite + Stockpile were created via mutations
      tied to this event.
    - NO Structure/GranaryStorage attached to the new site.
    - All founders lost Emigrating, gained ResidentOf(new_site) +
      FoundedBy(new_site).
    - Site coord is the Chebyshev medoid of the cohort.
    - Membership invariant holds.
    - SettlementIdentity.name follows the deterministic pattern."""
    world, origin = _build_origin_world(seed=20, origin_pos=Position(2, 2))
    # Cluster at (15,15). Chebyshev medoid of {(15,15),(15,16),(16,15)}
    # is (15,15) — minimizes max chebyshev distance (= 1) to all members.
    e1 = _make_emigrant(world, origin_site=origin, pos=Position(15, 15))
    e2 = _make_emigrant(world, origin_site=origin, pos=Position(15, 16))
    e3 = _make_emigrant(world, origin_site=origin, pos=Position(16, 15))
    world.tick = MIN_DEPART_TICKS_BEFORE_ABSORPTION + 1
    _preseed_candidate(world, e1, support_ticks=FOUNDING_DWELL_TICKS - 1)

    pre_tick = world.tick

    sched = TickScheduler(world)
    sched.register(FoundingSystem())
    sched.step()

    # Exactly one founding event.
    founded = _founded_events(world)
    assert len(founded) == 1, (
        f"expected exactly 1 settlement_founded event, got {len(founded)}"
    )
    ev = founded[0]
    payload = dict(ev.payload or {})

    # New site + stockpile entities.
    new_sites = _new_sites(world, before_tick=pre_tick)
    assert len(new_sites) == 1, (
        f"expected exactly 1 new settlement site, got {len(new_sites)}"
    )
    new_site = new_sites[0]
    new_lifecycle = world.get_component(new_site, SettlementLifecycle)
    assert new_lifecycle is not None
    assert new_lifecycle.status == SettlementStatus.OCCUPIED
    new_pos = world.get_component(new_site, Position)
    assert new_pos is not None
    # Medoid coord. Cohort positions: (15,15), (15,16), (16,15).
    # max-cheb to (15,15) = max(0,1,1) = 1
    # max-cheb to (15,16) = max(1,0,1) = 1
    # max-cheb to (16,15) = max(1,1,0) = 1
    # Three-way tie. Tiebreak by total distance:
    # total to (15,15) = 0+1+1 = 2
    # total to (15,16) = 1+0+2 = 3 (cheb (15,16)->(16,15) = max(1,1)=1, so 1+0+1=2)
    # total to (16,15) = 1+2+0 — wait, cheb (15,16)->(16,15) is max(1,1)=1, so 1+1+0=2
    # All total distances tie at 2. Final tiebreak: lowest entity id.
    # e1 was created first (lowest id among the three). e1's coord is (15,15).
    assert (new_pos.x, new_pos.y) == (15, 15), (
        f"medoid coord with all-cheb-tied cohort and lowest-id tiebreak "
        f"should be e1's (15,15); got ({new_pos.x},{new_pos.y})"
    )

    # Stockpile child of the new site.
    stockpile_handles = []
    for h, part in world.query(PartOfSettlement):
        if part.settlement == new_site:
            stockpile_handles.append(h)
    # Only stockpile attached (no granary in D071 first lock).
    sp_handles = [h for h in stockpile_handles
                  if world.get_component(h, Stockpile) is not None]
    assert len(sp_handles) == 1, (
        f"expected exactly one Stockpile child entity, got {len(sp_handles)}"
    )
    sp = world.get_component(sp_handles[0], Stockpile)
    assert sp.quantity == 0, (
        f"founded settlement initial stockpile must be 0 (D071 lock), got {sp.quantity}"
    )
    # NO granary/structure attached to the new site.
    structure_handles = [h for h in stockpile_handles
                         if world.get_component(h, Structure) is not None]
    assert structure_handles == [], (
        f"founded settlement must have NO Structure entities (no granary), "
        f"got {structure_handles}"
    )
    granary_handles = [h for h in stockpile_handles
                       if world.get_component(h, GranaryStorage) is not None]
    assert granary_handles == [], (
        f"founded settlement must have NO GranaryStorage, got {granary_handles}"
    )

    # Payload IDs were resolved (no Ref leaked through).
    site_id_in_payload = payload.get("site_id")
    sp_id_in_payload = payload.get("stockpile_id")
    assert site_id_in_payload == (new_site.id, new_site.generation), (
        f"event payload site_id should be the resolved new_site, got {site_id_in_payload}"
    )
    assert sp_id_in_payload == (sp_handles[0].id, sp_handles[0].generation), (
        f"event payload stockpile_id should be the resolved new stockpile, "
        f"got {sp_id_in_payload}"
    )
    assert payload.get("founder_id") == (e1.id, e1.generation)
    cohort_ids = set(payload.get("cohort_ids", []))
    assert cohort_ids == {
        (e1.id, e1.generation),
        (e2.id, e2.generation),
        (e3.id, e3.generation),
    }, f"cohort_ids should include all three founders, got {cohort_ids}"

    # All founders flipped: lost Emigrating, gained ResidentOf(new_site)
    # + FoundedBy(new_site).
    for e in (e1, e2, e3):
        assert world.get_component(e, Emigrating) is None, (
            f"founder {e} should no longer be Emigrating"
        )
        res = world.get_component(e, ResidentOf)
        assert res is not None and res.settlement == new_site, (
            f"founder {e} should be ResidentOf new_site, got {res}"
        )
        fb = world.get_component(e, FoundedBy)
        assert fb is not None, f"founder {e} should have FoundedBy"
        assert fb.site == new_site
        assert fb.founded_tick == pre_tick

    # Naming.
    new_ident = world.get_component(new_site, SettlementIdentity)
    assert new_ident is not None
    expected_name = f"Founded_{e1.id}_t{pre_tick}"
    assert new_ident.name == expected_name, (
        f"name should be '{expected_name}' (deterministic from founder + tick); "
        f"got '{new_ident.name}'"
    )

    _assert_membership_invariant(world)


# ===================== MUTATION-API EXTENSION CHECK =======================


def test_d071_ref_key_is_dataclass_with_key_field():
    """Sanity check on the new mutation-API surface: `Ref` is importable
    from `hadar.command` and has a `key` field. Cheap fail-fast for
    import-time regressions on the symbolic-handle pipeline extension."""
    r = Ref("site")
    assert getattr(r, "key", None) == "site"
