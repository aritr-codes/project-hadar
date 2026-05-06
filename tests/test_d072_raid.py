"""D072 raid tests (TDD-first, lapse tests written BEFORE systems exist).

D072 ships the first inter-settlement ACTION (raids) and folds in the first
faction primitive (binary `is_hostile`). Phase ordering (PASS 1 lock):

    ACTION (raid initiation, atomic raider flip)
      → RESOLUTION (existing membership-settling unchanged: emigration,
        absorption, founding, DeathSystem)
        → REACTION subpass 0 (combat lands; defenders selected FRESH;
          `wounded` + Vitality(0) + PendingFatalWound(EventRef(), ...) atomic)
          → BOOKKEEPING same tick (KillSiteMemory amplification reads
            committed evidence; raid-cohort return queued)

Next-tick T+1 RESOLUTION: DeathSystem detects Vitality<=0, reads
PendingFatalWound.source_event_id, emits `died` with direct_causes carrying
the wounded event id. Single death authority preserved (PASS 2 lock).

TDD ORDER (mandatory per user 2026-05-02): lapse unit tests FIRST, then
control smoke, then positive smoke, then implementation. Lapse tests for
D072 protect:
  1. Single-death-authority — orphan PendingFatalWound MUST still kill on
     next tick regardless of raid lifecycle (user-flagged most important).
  2. Cohort lifecycle decoupling — destroyed RaidCohort doesn't invalidate
     pending deaths.
  3. Membership-settling barrier — defenders / hostility predicates must
     read POST-RESOLUTION state, not stale ACTION-time state.
  4. Faction-via-current-membership — is_hostile reads current ResidentOf,
     not AbsorbedFrom.
  5. Idempotency of fatal wounds — second strike on a doomed subject
     doesn't stack a second death chain.
  6. Aftermath stability — KillSiteMemory keys off raid/kill-site context,
     not the subject's settlement membership at death (Codex add).

Lapse tests preseed component state directly and exercise narrow systems
(usually just DeathSystem). Control / positive smokes exercise the full
RaidInitiationSystem + CombatSystem + DeathSystem chain — those run AFTER
lapse tests are passing AND the systems are implemented.
"""

from dataclasses import replace

from hadar import TickScheduler, World, generate_terrain
from hadar.command import EventRef
from hadar.ledger import Event
from hadar.phase import Phase
from hadar.sim import (
    DEFAULT_FIRE_LOSS_FRACTION,
    DEFAULT_GRANARY_CAPACITY,
    DEFAULT_GRANARY_INTEGRITY,
    DeathSystem,
    Emigrating,
    SettlementFaction,
    CombatSystem,
    GranaryStorage,
    MIN_RAID_COHORT,
    PartOfSettlement,
    PendingFatalWound,
    Position,
    RaidCohort,
    RaidInitiationSystem,
    RaidParticipant,
    RaidReturnSystem,
    ResidentOf,
    STRESS_THRESHOLD,
    SettlementEmigrationSystem,
    SettlementLifecycle,
    SettlementStatus,
    SettlementStress,
    Stockpile,
    Structure,
    Vitality,
    granaries_for_settlement,
    is_hostile,
    settlement_faction_for_creature,
    spawn_creature,
    spawn_settlement,
    structures_by_status,
    structures_for_settlement,
)


# --------------------------- helpers ---------------------------------------


def _build_minimal_world(seed: int):
    """Tiny 20x20 world. Fast cold-cache start."""
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=20, height=20))
    return world


def _spawn_human(world: World, pos: Position, *, vitality: int = 10000,
                 hunger: int = 0, age: int = 3000):
    return spawn_creature(
        world, "human", pos,
        initial_hunger=hunger,
        initial_vitality=vitality,
        initial_age=age,
        as_predator=False,
    )


def _emit_wounded(
    world: World,
    *,
    actor,
    subject,
    pos: Position | None = None,
    payload: dict | None = None,
) -> Event:
    """Manually emit a `wounded` event into the ledger for lapse-test setup.
    Bypasses TickScheduler — the test wants a real ledger event id without
    the cost of running CombatSystem (which doesn't exist yet at TDD time)."""
    return world.ledger.emit(
        tick=world.tick,
        phase=Phase.REACTION,
        actor=actor,
        kind="wounded",
        outcome_kind="wounded",
        subjects=(subject,),
        location=(pos.x, pos.y) if pos else None,
        payload=payload or {},
    )


def _attach_pending_fatal(
    world: World,
    subject,
    *,
    source_event_id: int,
    raid_id: int,
    attacker_id: int,
    inflicted_tick: int,
):
    world.components.setdefault(PendingFatalWound, {})[subject] = PendingFatalWound(
        source_event_id=source_event_id,
        raid_id=raid_id,
        attacker_id=attacker_id,
        inflicted_tick=inflicted_tick,
    )


def _set_vitality(world: World, subject, value: int) -> None:
    store = world.components.setdefault(Vitality, {})
    if subject in store:
        store[subject] = replace(store[subject], value=value)
    else:
        store[subject] = Vitality(value=value)


def _died_events(world: World) -> list[Event]:
    return [e for e in world.ledger if e.kind == "died"]


# ===================== LAPSE UNIT TESTS (TDD-first) =======================


def test_d072_orphan_pending_fatal_wound_raid_dissolved_still_dies():
    """USER'S MOST IMPORTANT LAPSE.

    A creature carries `PendingFatalWound` from a wound landed in tick T,
    but its `RaidParticipant` was removed before next-tick `DeathSystem`
    runs (raid concluded mid-aftermath, raider returned home, etc.).
    The bridge component is anchored to the SUBJECT, not to the raid
    cohort — so the death MUST still fire next tick.

    This test is the proof that single-death-authority holds: combat
    delegated the kill to DeathSystem; nothing about raid lifecycle can
    cancel that delegation."""
    world = _build_minimal_world(seed=100)

    # Tick T: wound lands. Manually emit the wounded event.
    attacker = _spawn_human(world, Position(5, 5))
    victim = _spawn_human(world, Position(6, 6))
    wounded_ev = _emit_wounded(
        world, actor=attacker, subject=victim, pos=Position(6, 6),
    )
    _set_vitality(world, victim, 0)
    _attach_pending_fatal(
        world, victim,
        source_event_id=wounded_ev.id,
        raid_id=999,
        attacker_id=attacker.id,
        inflicted_tick=world.tick,
    )
    # Simulate "had RaidParticipant during combat, removed at raid
    # dissolution." We never add it — the lapse case is "no longer a
    # participant when DeathSystem runs."
    assert world.get_component(victim, RaidParticipant) is None

    # Tick T+1: DeathSystem runs.
    world.tick += 1
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    sched.step()

    # The victim died exactly once.
    died = [e for e in _died_events(world) if victim in e.subjects]
    assert len(died) == 1, (
        f"single-death-authority: victim should die exactly once next tick "
        f"despite RaidParticipant removal; got {len(died)} died events"
    )
    death_ev = died[0]

    # D034 chain preserved across tick boundary via PendingFatalWound.source_event_id.
    assert death_ev.direct_causes == (wounded_ev.id,), (
        f"died.direct_causes must carry the source wounded event id "
        f"({wounded_ev.id},); got {death_ev.direct_causes}"
    )
    # Cause = "raid" (D072 distinguished from "predation" / "starved" / "wound").
    payload = dict(death_ev.payload or {})
    assert payload.get("cause") == "raid", (
        f"PendingFatalWound path must yield cause='raid'; got {payload.get('cause')!r}"
    )
    # Raid metadata in payload.
    assert payload.get("raid_id") == 999
    assert payload.get("killer_id") == attacker.id

    # Entity destroyed (single death, not double-fired).
    assert not world.entities.is_alive(victim), (
        "victim entity should be destroyed by DeathSystem"
    )


def test_d072_orphan_pending_fatal_wound_cohort_destroyed_still_dies():
    """LAPSE 2: same as lapse-1 but with `RaidCohort` entity ALSO destroyed
    before next-tick DeathSystem. PendingFatalWound is subject-anchored,
    NOT cohort-anchored — destroying the control entity must not
    invalidate the death promise.

    This catches the failure mode where someone wires PendingFatalWound
    resolution to require a live RaidCohort (e.g., looking up the cohort
    by raid_id and skipping if absent)."""
    world = _build_minimal_world(seed=101)
    attacker = _spawn_human(world, Position(5, 5))
    victim = _spawn_human(world, Position(6, 6))

    # Create a RaidCohort entity, then destroy it — leave the raid_id
    # dangling. PendingFatalWound's raid_id field carries the int id
    # of the (now-destroyed) cohort.
    cohort_handle = world.entities.create()
    raid_id = cohort_handle.id
    world.components.setdefault(RaidCohort, {})[cohort_handle] = RaidCohort(
        origin_settlement=attacker,  # placeholder; not material to this lapse
        target_settlement=victim,
        stage="initiated",
    )
    # Destroy the cohort entity (simulates raid dissolution mid-flight).
    world.entities.destroy(cohort_handle)
    for store in world.components.values():
        store.pop(cohort_handle, None)
    assert world.get_component(cohort_handle, RaidCohort) is None

    wounded_ev = _emit_wounded(
        world, actor=attacker, subject=victim, pos=Position(6, 6),
    )
    _set_vitality(world, victim, 0)
    _attach_pending_fatal(
        world, victim,
        source_event_id=wounded_ev.id,
        raid_id=raid_id,
        attacker_id=attacker.id,
        inflicted_tick=world.tick,
    )

    world.tick += 1
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    sched.step()

    died = [e for e in _died_events(world) if victim in e.subjects]
    assert len(died) == 1, (
        f"PendingFatalWound is subject-anchored; destroyed RaidCohort must NOT "
        f"prevent death; got {len(died)} died events"
    )
    assert died[0].direct_causes == (wounded_ev.id,)
    payload = dict(died[0].payload or {})
    assert payload.get("raid_id") == raid_id, (
        "raid_id is preserved on the died event payload even when the cohort "
        "entity is gone (narrative consumers must still match deaths→raid)"
    )


def test_d072_orphan_raid_participant_survivor_no_death():
    """LAPSE 3: a creature has `RaidParticipant` but NO `PendingFatalWound`
    (combat hit them, but no fatal wound landed — combat is binary in
    first lock, so 'partial damage' is reframed as 'survivor'). On raid
    conclusion their RaidParticipant is removed and ResidentOf is restored.
    DeathSystem MUST NOT kill them.

    Codex: 'damage is binary in first lock — partial damage doesn't exist
    yet. Reframe: raider survived combat with no wound at all.'"""
    world = _build_minimal_world(seed=102)
    site, _ = spawn_settlement(
        world, name="HOME", position=Position(5, 5),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    survivor = _spawn_human(world, Position(8, 8), vitality=10000)
    # Survivor was a raider during combat. Use a placeholder cohort handle
    # (this test just exercises DeathSystem; the cohort identity isn't
    # material to single-death-authority).
    placeholder_cohort = world.entities.create()
    world.components.setdefault(RaidParticipant, {})[survivor] = RaidParticipant(
        cohort=placeholder_cohort, role="raider",
    )
    # Survivor has NO PendingFatalWound. Vitality is full.
    assert world.get_component(survivor, PendingFatalWound) is None
    assert world.components[Vitality][survivor].value > 0

    sched = TickScheduler(world)
    sched.register(DeathSystem())
    sched.step()

    # No died event for the survivor.
    died = [e for e in _died_events(world) if survivor in e.subjects]
    assert died == [], (
        f"survivor with no PendingFatalWound must NOT die regardless of "
        f"RaidParticipant; got {len(died)} died events"
    )
    assert world.entities.is_alive(survivor)
    # RaidParticipant is unchanged by DeathSystem (cleanup is the
    # raid-return system's job, not death's).
    assert world.get_component(survivor, RaidParticipant) is not None


def test_d072_post_wound_pre_death_membership_drift_still_dies():
    """LAPSE 6 (Codex add): a creature receives `wounded` + `PendingFatalWound`
    in tick T, then before next-tick `DeathSystem` runs, its `ResidentOf`
    is removed or reassigned by existing membership logic (emigration,
    absorption to a third party, etc.). The death MUST still fire and
    KillSiteMemory aftermath MUST key off raid/kill-site context, not
    current settlement membership at death time.

    This covers Codex's example: 'absorbed by another settlement before
    death must not redirect or suppress the raid death memory.'"""
    world = _build_minimal_world(seed=103)
    site_origin, _ = spawn_settlement(
        world, name="A", position=Position(5, 5),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    site_other, _ = spawn_settlement(
        world, name="C", position=Position(15, 15),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    attacker = _spawn_human(world, Position(7, 5))
    # Victim was a resident of A when wounded.
    victim = _spawn_human(world, Position(6, 5))
    world.components.setdefault(ResidentOf, {})[victim] = ResidentOf(
        settlement=site_origin,
    )
    wounded_ev = _emit_wounded(
        world, actor=attacker, subject=victim, pos=Position(6, 5),
    )
    _set_vitality(world, victim, 0)
    _attach_pending_fatal(
        world, victim,
        source_event_id=wounded_ev.id,
        raid_id=777,
        attacker_id=attacker.id,
        inflicted_tick=world.tick,
    )
    # MID-TICK MEMBERSHIP DRIFT: victim absorbed into C before next-tick death.
    # (Reassignment of ResidentOf simulates a membership-mutating system
    # writing between wound and death.)
    world.components[ResidentOf][victim] = ResidentOf(settlement=site_other)

    world.tick += 1
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    sched.step()

    died = [e for e in _died_events(world) if victim in e.subjects]
    assert len(died) == 1, (
        "membership drift must NOT prevent death; PendingFatalWound is "
        "subject-anchored and outranks current ResidentOf"
    )
    death_ev = died[0]
    assert death_ev.direct_causes == (wounded_ev.id,), (
        "D034 chain preserved across membership drift"
    )
    payload = dict(death_ev.payload or {})
    # raid_id preserved — KillSiteMemory aftermath can still match this
    # death to the raid that caused it, regardless of where the victim
    # was a resident at death time.
    assert payload.get("raid_id") == 777, (
        "raid_id on died event preserves the raid→death linkage even when "
        "victim's settlement membership shifted between wound and death"
    )
    # was_resident_of is captured AT death time (D069 contract). Drift means
    # the snapshot reflects the current (post-drift) state — site_other.
    # That's OK; the raid linkage lives in raid_id, not was_resident_of.
    # KillSiteMemory aftermath should NOT use was_resident_of to attribute
    # the kill to a settlement; it should use raid metadata.
    assert payload.get("was_resident_of") == site_other, (
        "was_resident_of snapshots current state at destroy time (D069); "
        "this is membership truth, NOT raid attribution"
    )


def test_d072_idempotency_of_fatal_wounds_no_double_chain():
    """LAPSE 7 (Codex add): a creature already holding `PendingFatalWound`
    receives a SECOND wound within the same tick (e.g., two raiders both
    landing simultaneous lethal hits). The second wound must NOT stack a
    second `PendingFatalWound` component or create two death chains.

    First lock semantic: AddComponent on an entity that already has the
    component-type raises `ComponentAlreadyPresentError` (per
    `_apply_mutation` in tick.py). The CombatSystem must check
    `has_component(target, PendingFatalWound)` before emitting the
    AddComponent — first wound wins, second wound is a no-op on the
    pending-wound bridge. We assert the structural property here: a
    creature with PendingFatalWound dies EXACTLY ONCE."""
    world = _build_minimal_world(seed=104)
    attacker_a = _spawn_human(world, Position(5, 5))
    attacker_b = _spawn_human(world, Position(7, 7))
    victim = _spawn_human(world, Position(6, 6))

    # Two wounded events from different attackers, same tick. First wins.
    wounded_a = _emit_wounded(world, actor=attacker_a, subject=victim,
                              pos=Position(6, 6))
    wounded_b = _emit_wounded(world, actor=attacker_b, subject=victim,
                              pos=Position(6, 6))

    _set_vitality(world, victim, 0)
    _attach_pending_fatal(
        world, victim,
        source_event_id=wounded_a.id,  # only the first attaches
        raid_id=42,
        attacker_id=attacker_a.id,
        inflicted_tick=world.tick,
    )
    # Second attempt to attach is rejected at CombatSystem level — we
    # don't even simulate it here; the contract is "first wound wins."
    # Verify: only one PendingFatalWound on victim.
    pending_store = world.components.get(PendingFatalWound, {})
    assert len([h for h in pending_store if h == victim]) == 1, (
        "exactly one PendingFatalWound per victim — never stack"
    )

    world.tick += 1
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    sched.step()

    died = [e for e in _died_events(world) if victim in e.subjects]
    assert len(died) == 1, (
        f"victim must die EXACTLY ONCE despite multiple wounding sources; "
        f"got {len(died)} died events"
    )
    # The first wound wins the chain — direct_causes points only at wounded_a.
    assert died[0].direct_causes == (wounded_a.id,), (
        f"first wound wins; direct_causes should be ({wounded_a.id},); "
        f"got {died[0].direct_causes}"
    )
    payload = dict(died[0].payload or {})
    assert payload.get("killer_id") == attacker_a.id, (
        "killer_id should be the first attacker (idempotency: first wound wins)"
    )


# ============== FACTION-VIA-CURRENT-MEMBERSHIP LAPSES =====================


def test_d072_lapse_5a_is_hostile_reads_current_residentof():
    """LAPSE 5a (Codex split): `is_hostile` predicate operates on settlement
    handles, and creature-level hostility is determined by reading the
    creature's CURRENT `ResidentOf`, NOT origin (`AbsorbedFrom`) or any
    historical membership.

    Setup: A is hostile to B; C is NOT hostile to B. A creature absorbed
    from A into C must read its faction via C, not A. So
    `settlement_faction_for_creature(world, creature)` returns C (current
    membership), and `is_hostile(world, C, B)` is False — meaning the
    creature is no longer hostile to B."""
    world = _build_minimal_world(seed=105)
    site_a, _ = spawn_settlement(
        world, name="A", position=Position(2, 2),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    site_b, _ = spawn_settlement(
        world, name="B", position=Position(15, 2),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    site_c, _ = spawn_settlement(
        world, name="C", position=Position(2, 15),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    # A hates B; C is neutral to B.
    world.components.setdefault(SettlementFaction, {})[site_a] = SettlementFaction(
        faction_id=1, hostility_set=frozenset({2}),
    )
    world.components[SettlementFaction][site_b] = SettlementFaction(
        faction_id=2, hostility_set=frozenset({1}),
    )
    world.components[SettlementFaction][site_c] = SettlementFaction(
        faction_id=3, hostility_set=frozenset(),
    )
    # Creature was an A-resident, absorbed into C.
    creature = _spawn_human(world, Position(2, 15))
    world.components.setdefault(ResidentOf, {})[creature] = ResidentOf(
        settlement=site_c,
    )

    # Predicate truth at the settlement layer.
    assert is_hostile(world, site_a, site_b) is True, (
        "A and B are mutually hostile by setup"
    )
    assert is_hostile(world, site_c, site_b) is False, (
        "C is neutral to B by setup"
    )
    # Creature's current settlement is C.
    current = settlement_faction_for_creature(world, creature)
    assert current == site_c, (
        f"creature absorbed into C reads ResidentOf=C, NOT historical A; "
        f"got {current}"
    )
    # Composed: creature's hostility-to-B follows current membership.
    assert is_hostile(world, current, site_b) is False, (
        "absorbed creature inherits C's neutrality, not A's hostility"
    )


def test_d072_lapse_5a_is_hostile_self_and_missing_faction():
    """LAPSE 5a edge: `is_hostile(A, A) == False`; `is_hostile` returns
    False when either settlement has no Faction component (no faction =
    no hostility)."""
    world = _build_minimal_world(seed=106)
    site_a, _ = spawn_settlement(
        world, name="A", position=Position(2, 2),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    site_b, _ = spawn_settlement(
        world, name="B", position=Position(15, 2),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    world.components.setdefault(SettlementFaction, {})[site_a] = SettlementFaction(
        faction_id=1, hostility_set=frozenset({2}),
    )
    # site_b has no SettlementFaction.
    assert is_hostile(world, site_a, site_a) is False, (
        "a settlement is never hostile to itself"
    )
    assert is_hostile(world, site_a, site_b) is False, (
        "missing SettlementFaction on either side returns False (no faction = no hostility)"
    )


# ============== EVENTREF SANITY (mutation-API extension) ==================


def test_d072_event_ref_is_dataclass_no_fields():
    """Sanity check on the new mutation-API surface: `EventRef` is
    importable from `hadar.command`, is instantiable with no args, and
    instances compare equal. Cheap fail-fast for import-time regressions
    on the symbolic event-id pipeline extension (mirrors D071 Ref(key)
    sanity test)."""
    e1 = EventRef()
    e2 = EventRef()
    assert e1 == e2, "EventRef sentinel instances are equivalent (no fields)"
    # No accidental fields.
    import dataclasses as _dc
    assert _dc.is_dataclass(e1)
    assert _dc.fields(e1) == (), (
        "EventRef must have NO fields — it's a pure sentinel"
    )


def test_d072_event_ref_resolves_in_linked_action():
    """Integration: `EventRef()` placed in a component field and a payload
    value resolves at LinkedAction commit to the int id of the just-emitted
    event. Exercises the resolver end-to-end without going through a
    real CombatSystem (which doesn't exist yet at TDD time)."""
    from hadar.command import (
        AddComponent,
        CreateEntity,
        EmitEvent,
        LinkedAction,
    )

    world = _build_minimal_world(seed=107)
    attacker = _spawn_human(world, Position(5, 5))
    victim = _spawn_human(world, Position(6, 6))

    # Build a one-off System that emits a `wounded` event with a payload
    # containing EventRef and AddComponent of PendingFatalWound holding
    # EventRef in source_event_id. We register it ad-hoc as a closure-
    # carrying System subclass.
    from hadar.system import System

    class _StubCombat(System):
        phase = Phase.REACTION
        reads = frozenset()
        writes = frozenset()
        emits = frozenset({"wounded"})
        consumes = frozenset()

        def run(self, ctx):
            # Subpass-0-only: matches the locked D072 PASS 1 design ("no
            # REACTION cascade for first lock"). Without this gate the
            # REACTION loop fires the LinkedAction up to
            # MAX_REACTION_SUBPASSES times and the second pass collides
            # on AddComponent(PendingFatalWound) → ComponentAlreadyPresentError.
            if ctx.subpass != 0:
                return []
            return [
                LinkedAction(
                    event=EmitEvent(
                        kind="wounded",
                        actor=attacker,
                        subjects=(victim,),
                        outcome_kind="wounded",
                        payload={"my_event_id": EventRef()},
                    ),
                    mutations=(
                        AddComponent(
                            entity=victim,
                            component=PendingFatalWound(
                                source_event_id=EventRef(),
                                raid_id=1,
                                attacker_id=attacker.id,
                                inflicted_tick=ctx.tick,
                            ),
                        ),
                    ),
                ),
            ]

    sched = TickScheduler(world)
    sched.register(_StubCombat())
    sched.step()

    # Grab the wounded event.
    wounded = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded) == 1, f"expected 1 wounded event, got {len(wounded)}"
    wounded_ev = wounded[0]

    # Component EventRef resolved to the wounded event's id.
    pending = world.get_component(victim, PendingFatalWound)
    assert pending is not None, "PendingFatalWound should be attached"
    assert pending.source_event_id == wounded_ev.id, (
        f"EventRef in component field must resolve to ev.id={wounded_ev.id}; "
        f"got {pending.source_event_id}"
    )
    # Payload EventRef resolved.
    payload = dict(wounded_ev.payload or {})
    assert payload.get("my_event_id") == wounded_ev.id, (
        f"EventRef in payload must resolve to ev.id={wounded_ev.id}; got "
        f"{payload.get('my_event_id')}"
    )


# ============== STRUCTURES_BY_STATUS HELPER ==============================


def test_d072_structures_by_status_finds_ruined_and_intact():
    """`structures_by_status(site, status)` filters on `Structure.status`.
    Narrative consumers ('ruins of an old granary') must be able to find
    ruined structures without walking PartOfSettlement children directly.
    Same discipline as D062 named-helper rule, extended to the status axis."""
    world = _build_minimal_world(seed=108)
    site, _ = spawn_settlement(
        world, name="A", position=Position(5, 5),
        residents=(), initial_stockpile_biomass=0, with_granary=True,
    )
    # spawn_settlement makes one intact granary. Add a second ruined granary.
    ruined = world.entities.create()
    world.components.setdefault(Position, {})[ruined] = Position(5, 5)
    world.components.setdefault(PartOfSettlement, {})[ruined] = PartOfSettlement(
        settlement=site,
    )
    world.components.setdefault(Structure, {})[ruined] = Structure(
        kind="granary", integrity=0, status="ruined",
    )
    world.components.setdefault(GranaryStorage, {})[ruined] = GranaryStorage(
        capacity=DEFAULT_GRANARY_CAPACITY,
        protected_decay_per_thousand=1,
        exposed_decay_per_thousand=5,
        fire_loss_fraction=5000,
    )

    intact = structures_by_status(world, site, "intact")
    ruined_list = structures_by_status(world, site, "ruined")

    all_structs = structures_for_settlement(world, site)
    assert len(all_structs) == 2, f"expected 2 structures, got {len(all_structs)}"
    assert len(intact) == 1, f"expected 1 intact, got {len(intact)}"
    assert len(ruined_list) == 1, f"expected 1 ruined, got {len(ruined_list)}"
    assert ruined_list == [ruined], (
        f"ruined query must return the ruined granary; got {ruined_list}"
    )

    # Query for a status that doesn't exist on this site.
    assert structures_by_status(world, site, "damaged") == []


# ============== LAPSE 4 + 5b (require RaidInitiation/Combat systems) ======


def _hostile_pair_world(seed: int):
    """Two settlements A (origin) and B (target), mutually hostile.
    A at (4,4), B at (12,4). Adjacent enough that raiders at A can be
    placed within RAID_RANGE of B."""
    world = _build_minimal_world(seed)
    site_a, _ = spawn_settlement(
        world, name="A", position=Position(4, 4),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    site_b, _ = spawn_settlement(
        world, name="B", position=Position(12, 4),
        residents=(), initial_stockpile_biomass=0, with_granary=True,
    )
    world.components.setdefault(SettlementFaction, {})[site_a] = SettlementFaction(
        faction_id=1, hostility_set=frozenset({2}),
    )
    world.components[SettlementFaction][site_b] = SettlementFaction(
        faction_id=2, hostility_set=frozenset({1}),
    )
    return world, site_a, site_b


def _add_resident(world, site, pos):
    creature = _spawn_human(world, pos)
    world.components.setdefault(ResidentOf, {})[creature] = ResidentOf(settlement=site)
    return creature


def test_d072_lapse_4_emigrating_defender_not_targeted():
    """LAPSE 4 (membership-settling barrier): a defender candidate at the
    target settlement carries `Emigrating` (mid-departure during the
    same tick combat fires). CombatSystem MUST NOT include them in the
    defender pool. They take no wound and gain no PendingFatalWound."""
    world, site_a, site_b = _hostile_pair_world(seed=200)
    # Two raiders at A, placed adjacent to B (within RAID_RANGE=6).
    raider_a = _add_resident(world, site_a, Position(10, 4))
    raider_b = _add_resident(world, site_a, Position(10, 5))
    # Two defenders at B. defender_e is Emigrating (mid-departure).
    defender_normal = _add_resident(world, site_b, Position(12, 4))
    defender_emigrating = _add_resident(world, site_b, Position(12, 5))
    world.components.setdefault(Emigrating, {})[defender_emigrating] = Emigrating(
        origin_site=site_b, departed_tick=world.tick,
    )

    sched = TickScheduler(world)
    sched.register(RaidInitiationSystem())
    sched.register(CombatSystem())
    sched.register(RaidReturnSystem())
    sched.step()

    # Wounded events fire only against the non-emigrating defender.
    wounded_events = [e for e in world.ledger if e.kind == "wounded"]
    wounded_subjects = set()
    for ev in wounded_events:
        for s in ev.subjects:
            wounded_subjects.add(s)
    assert defender_normal in wounded_subjects, (
        "non-emigrating defender should take a wound from the raid"
    )
    assert defender_emigrating not in wounded_subjects, (
        f"emigrating defender must NOT be targeted (membership-settling "
        f"barrier breach if so); wounded subjects: {wounded_subjects}"
    )
    # Emigrating defender holds no PendingFatalWound.
    assert world.get_component(defender_emigrating, PendingFatalWound) is None
    # Vitality unchanged.
    vit = world.get_component(defender_emigrating, Vitality)
    assert vit is not None and vit.value > 0


def test_d072_lapse_5b_raid_initiation_skips_emigrants():
    """LAPSE 5b: emigrants are NEVER counted as raiders. Origin A has 1
    full resident + 1 emigrant. With MIN_RAID_COHORT=2, eligible raiders
    = 1 < threshold → NO raid fires. The emigrant is NOT pulled into
    the cohort despite physical proximity to target."""
    world, site_a, site_b = _hostile_pair_world(seed=201)
    # 1 normal resident at A (within RAID_RANGE of B).
    resident = _add_resident(world, site_a, Position(10, 4))
    # 1 ex-resident, currently emigrating, at A (also within RAID_RANGE).
    emigrant = _spawn_human(world, Position(10, 5))
    world.components.setdefault(Emigrating, {})[emigrant] = Emigrating(
        origin_site=site_a, departed_tick=world.tick,
    )
    # NB: emigrant has NO ResidentOf — that's the whole point.
    assert world.get_component(emigrant, ResidentOf) is None

    sched = TickScheduler(world)
    sched.register(RaidInitiationSystem())
    sched.step()

    raid_events = [e for e in world.ledger if e.kind == "raid_initiated"]
    assert raid_events == [], (
        f"raid must NOT fire when eligible raiders (1) < MIN_RAID_COHORT "
        f"({MIN_RAID_COHORT}); got {len(raid_events)} raids"
    )
    # Both subjects unchanged.
    assert world.get_component(resident, RaidParticipant) is None
    assert world.get_component(emigrant, RaidParticipant) is None
    # Resident still has ResidentOf; emigrant still has Emigrating.
    assert world.get_component(resident, ResidentOf) is not None
    assert world.get_component(emigrant, Emigrating) is not None


# ============== CONTROL SMOKE =============================================


def test_d072_control_no_hostility_no_raid():
    """Control: 2 OCCUPIED settlements with NO hostility. Several ticks of
    raid systems running. Assert: zero raid_initiated, zero wounded, zero
    PendingFatalWound, no structures ruined."""
    world = _build_minimal_world(seed=210)
    site_a, _ = spawn_settlement(
        world, name="A", position=Position(4, 4),
        residents=(), initial_stockpile_biomass=0, with_granary=False,
    )
    site_b, _ = spawn_settlement(
        world, name="B", position=Position(12, 4),
        residents=(), initial_stockpile_biomass=0, with_granary=True,
    )
    # Both have factions, but disjoint hostility sets.
    world.components.setdefault(SettlementFaction, {})[site_a] = SettlementFaction(
        faction_id=1, hostility_set=frozenset(),
    )
    world.components[SettlementFaction][site_b] = SettlementFaction(
        faction_id=2, hostility_set=frozenset(),
    )
    # Plenty of residents on both, in raid range of each other.
    for x in (10, 11):
        _add_resident(world, site_a, Position(x, 4))
        _add_resident(world, site_b, Position(x + 2, 4))

    sched = TickScheduler(world)
    sched.register(RaidInitiationSystem())
    sched.register(CombatSystem())
    sched.register(RaidReturnSystem())
    sched.register(DeathSystem())
    for _ in range(5):
        sched.step()

    assert [e for e in world.ledger if e.kind == "raid_initiated"] == []
    assert [e for e in world.ledger if e.kind == "wounded"] == []
    assert [e for e in world.ledger if e.kind == "structure_destroyed"] == []
    assert [e for e in world.ledger if e.kind == "died"] == []
    # No RaidCohort entities ever existed.
    cohorts = list(world.query(RaidCohort))
    assert cohorts == [], f"expected zero RaidCohorts, got {len(cohorts)}"


# ============== POSITIVE SMOKE (full pipeline, 2 ticks) ===================


def test_d072_positive_full_pipeline_two_ticks():
    """Positive smoke: hostile pair A, B. A has 2 raiders adjacent to B.
    B has 2 defenders + 1 granary at B's coord.

    Tick 1:
      - RaidInitiationSystem (ACTION): raid_initiated event; both
        raiders flip to RaidParticipant(role='raider'); RaidCohort
        entity created with stage='initiated'.
      - CombatSystem (REACTION subpass 0): wounded events on both
        defenders (paired deterministically), Vitality(0) +
        PendingFatalWound + RaidParticipant(role='defender'); granary
        ruined; cohort stage→'engaged'.
      - RaidReturnSystem (BOOKKEEPING): cohort stage→'concluded';
        raiders' RaidParticipant cleared; defenders dying so their
        RaidParticipant skipped (DeathSystem cleanup next tick).

    Tick 2:
      - DeathSystem (RESOLUTION): both defenders die; direct_causes
        carry the wounded event ids (D034 chain); died.payload has
        cause='raid', raid_id, killer_id.
      - RaidReturnSystem already concluded — no second-tick activity
        for this raid. (The raid is one-tick in first lock.)
    """
    world, site_a, site_b = _hostile_pair_world(seed=220)
    raider1 = _add_resident(world, site_a, Position(10, 4))
    raider2 = _add_resident(world, site_a, Position(10, 5))
    defender1 = _add_resident(world, site_b, Position(12, 4))
    defender2 = _add_resident(world, site_b, Position(12, 5))

    sched = TickScheduler(world)
    sched.register(RaidInitiationSystem())
    sched.register(CombatSystem())
    sched.register(RaidReturnSystem())
    sched.register(DeathSystem())

    # === Tick 1 ===
    sched.step()

    # raid_initiated fired.
    raids = [e for e in world.ledger if e.kind == "raid_initiated"]
    assert len(raids) == 1, f"expected 1 raid_initiated, got {len(raids)}"
    raid_payload = dict(raids[0].payload or {})
    assert raid_payload.get("raider_count") == 2
    cohort_id = raid_payload.get("cohort_id")
    assert isinstance(cohort_id, type(raider1)), (
        f"cohort_id payload should be the resolved EntityHandle (Ref-resolved); "
        f"got {type(cohort_id).__name__}"
    )

    # Wounded events fired on both defenders.
    wounded_events = [e for e in world.ledger if e.kind == "wounded"]
    assert len(wounded_events) == 2, (
        f"expected 2 wounded events (one per defender), got {len(wounded_events)}"
    )
    wounded_subjects = set()
    for ev in wounded_events:
        for s in ev.subjects:
            wounded_subjects.add(s)
    assert wounded_subjects == {defender1, defender2}, (
        f"both defenders must be wounded; got {wounded_subjects}"
    )

    # Both defenders have Vitality=0 + PendingFatalWound.
    for d in (defender1, defender2):
        vit = world.get_component(d, Vitality)
        assert vit is not None and vit.value == 0
        pending = world.get_component(d, PendingFatalWound)
        assert pending is not None, f"defender {d} should hold PendingFatalWound"
        # source_event_id resolved via EventRef to the wounded event id.
        assert pending.source_event_id in {ev.id for ev in wounded_events}
        assert pending.raid_id == cohort_id.id

    # Granary ruined.
    structure_destroyed = [e for e in world.ledger if e.kind == "structure_destroyed"]
    assert len(structure_destroyed) == 1, (
        f"expected 1 structure_destroyed, got {len(structure_destroyed)}"
    )
    intact_granaries = granaries_for_settlement(world, site_b)
    assert intact_granaries == [], (
        f"site_b's granary should be ruined (filtered out); got {intact_granaries}"
    )
    ruined = structures_by_status(world, site_b, "ruined")
    assert len(ruined) == 1, f"expected 1 ruined structure at B, got {len(ruined)}"

    # Cohort stage = "concluded" (RaidReturnSystem fired in BOOKKEEPING).
    cohort = world.get_component(cohort_id, RaidCohort)
    assert cohort is not None and cohort.stage == "concluded", (
        f"cohort should be concluded after tick 1 BOOKKEEPING; got stage={cohort.stage if cohort else None}"
    )
    # Both raiders flipped back to ResidentOf(A).
    for r in (raider1, raider2):
        residency = world.get_component(r, ResidentOf)
        assert residency is not None and residency.settlement == site_a, (
            f"raider {r} should be ResidentOf(A) after raid concluded; got {residency}"
        )
        assert world.get_component(r, RaidParticipant) is None

    # === Tick 2 ===
    sched.step()

    # Both defenders died next tick via DeathSystem.
    died_events = [e for e in world.ledger if e.kind == "died"]
    assert len(died_events) == 2, (
        f"expected 2 died events (one per defender), got {len(died_events)}"
    )
    for ev in died_events:
        payload = dict(ev.payload or {})
        assert payload.get("cause") == "raid", (
            f"died.payload.cause should be 'raid' for combat-induced fatalities; "
            f"got {payload.get('cause')!r}"
        )
        assert payload.get("raid_id") == cohort_id.id
        # D034 chain: direct_causes carries the wounded event id.
        assert len(ev.direct_causes) == 1
        assert ev.direct_causes[0] in {w.id for w in wounded_events}, (
            f"died.direct_causes[0] should be a wounded event id; got {ev.direct_causes}"
        )
    # Both defender entities destroyed.
    for d in (defender1, defender2):
        assert not world.entities.is_alive(d), (
            f"defender {d} should be destroyed by DeathSystem"
        )


# ============== Q3-b: REAL EMIGRATION DURING RESOLUTION (integration) =====


def test_d072_q3b_real_emigration_during_resolution_skipped_by_combat():
    """Q3-b (deferred from D072 PASS 2 lock; built 2026-05-03): the
    membership-settling barrier must hold against REAL emigration
    committed by `SettlementEmigrationSystem` during RESOLUTION — not
    just preseeded `Emigrating` state (lapse 4 covered that case).

    Setup forces emigration to fire ON THE SAME TICK as combat:
      - Site B's stress is preseeded to STRESS_THRESHOLD.
      - One defender at B has high Hunger; another has zero. The
        high-hunger defender will be the deterministic emigrant pick.
      - Site A has 2 raiders within RAID_RANGE of B.
      - Faction hostility A↔B set by `_hostile_pair_world`.

    Tick 1 phase ordering:
      ACTION       — RaidInitiationSystem fires raid_initiated
      RESOLUTION   — SettlementEmigrationSystem flips the high-hunger
                     defender ResidentOf→Emigrating, debits stress
      REACTION     — CombatSystem reads POST-RESOLUTION state; emigrant
                     is excluded by the Emigrating-skip; only the
                     non-emigrating defender takes a wound

    Strictly stronger than lapse 4: lapse 4 preseeds Emigrating at
    world-init; Q3-b proves the barrier holds when emigration arises
    naturally inside the same tick combat fires. If a future refactor
    shifts CombatSystem to read ACTION-time state, this test catches it.
    """
    world, site_a, site_b = _hostile_pair_world(seed=300)

    # Two raiders at A, within RAID_RANGE=6 of B at (12,4).
    _add_resident(world, site_a, Position(10, 4))
    _add_resident(world, site_a, Position(10, 5))

    # Two defenders at B. The high-hunger one is the would-be emigrant;
    # the zero-hunger one stays put and takes the wound.
    defender_emigrating = _spawn_human(
        world, Position(12, 4), hunger=5000,
    )
    world.components.setdefault(ResidentOf, {})[defender_emigrating] = ResidentOf(
        settlement=site_b,
    )
    defender_normal = _spawn_human(
        world, Position(12, 5), hunger=0,
    )
    world.components.setdefault(ResidentOf, {})[defender_normal] = ResidentOf(
        settlement=site_b,
    )

    # Preseed B's stress at the threshold so emigration fires this tick.
    world.components.setdefault(SettlementStress, {})[site_b] = SettlementStress(
        level=STRESS_THRESHOLD,
    )

    sched = TickScheduler(world)
    sched.register(RaidInitiationSystem())
    sched.register(SettlementEmigrationSystem())
    sched.register(CombatSystem())
    sched.register(RaidReturnSystem())
    sched.step()

    # === Emigration arose naturally during RESOLUTION ===
    departed = [e for e in world.ledger if e.kind == "settlement_emigrant_departed"]
    assert len(departed) == 1, (
        f"emigration should fire exactly once for site B at threshold; "
        f"got {len(departed)}"
    )
    assert defender_emigrating in departed[0].subjects, (
        f"highest-hunger defender should be the emigrant; "
        f"got subjects={departed[0].subjects}"
    )
    assert world.has_component(defender_emigrating, Emigrating), (
        "emigrant must carry Emigrating after RESOLUTION commit"
    )
    assert world.get_component(defender_emigrating, ResidentOf) is None, (
        "emigrant must have lost ResidentOf after RESOLUTION commit"
    )

    # === Combat skipped the emigrant ===
    wounded_events = [e for e in world.ledger if e.kind == "wounded"]
    wounded_subjects = {s for ev in wounded_events for s in ev.subjects}
    assert defender_emigrating not in wounded_subjects, (
        f"membership-settling barrier breach: emigrant defender was wounded "
        f"despite RESOLUTION committing the flip; wounded={wounded_subjects}"
    )
    assert defender_normal in wounded_subjects, (
        f"non-emigrating defender should still take a wound; "
        f"wounded={wounded_subjects}"
    )
    assert world.get_component(defender_emigrating, PendingFatalWound) is None, (
        "emigrant must NOT carry PendingFatalWound (was not targeted)"
    )
    emigrant_vit = world.get_component(defender_emigrating, Vitality)
    assert emigrant_vit is not None and emigrant_vit.value > 0, (
        "emigrant Vitality must be unchanged (combat did not land)"
    )


# ============== fire_loss_fraction wiring (D068 → D072) ===================


def test_d072_fire_loss_fraction_debits_protected_stockpile_on_burn():
    """When a granary is ruined by a raid, `fire_loss_fraction` of the
    protected stockpile slice must be debited from the site's Stockpile
    in the SAME atomic LinkedAction as the burn.

    Protected slice math: `min(stockpile.quantity, granary.capacity)`.
    Loss math: `(slice * fire_loss_fraction) // 10000` (basis points).

    Wires D068's `fire_loss_fraction` field to D072's structure-burn —
    a granary that holds nothing burns harmlessly; an over-capacity
    stockpile loses 50% of the protected slice on burn (default
    fire_loss_fraction=5000), and the exposed surplus is unaffected
    by the burn (it sits outside the granary's protection by definition).
    """
    world, site_a, site_b = _hostile_pair_world(seed=310)

    # B's stockpile starts ABOVE granary capacity so the slice math
    # exercises min(quantity, capacity), not raw quantity.
    pre_stockpile = 40000
    capacity = DEFAULT_GRANARY_CAPACITY      # 30000
    fraction = DEFAULT_FIRE_LOSS_FRACTION    # 5000 = 50%
    protected_slice = min(pre_stockpile, capacity)
    expected_loss = (protected_slice * fraction) // 10000   # 15000
    expected_post = pre_stockpile - expected_loss           # 25000

    # Find B's stockpile entity and override quantity.
    sp_handle = None
    for handle, part in world.query(PartOfSettlement):
        if part.settlement != site_b:
            continue
        sp = world.get_component(handle, Stockpile)
        if sp is not None:
            sp_handle = handle
            break
    assert sp_handle is not None, "test setup: B should have a Stockpile entity"
    world.components[Stockpile][sp_handle] = Stockpile(
        resource_kind="forage", quantity=pre_stockpile,
    )

    # Two raiders at A, two defenders at B (so the raid actually fires).
    _add_resident(world, site_a, Position(10, 4))
    _add_resident(world, site_a, Position(10, 5))
    _add_resident(world, site_b, Position(12, 4))
    _add_resident(world, site_b, Position(12, 5))

    sched = TickScheduler(world)
    sched.register(RaidInitiationSystem())
    sched.register(CombatSystem())
    sched.register(RaidReturnSystem())
    sched.step()

    burns = [e for e in world.ledger if e.kind == "structure_destroyed"]
    assert len(burns) == 1, f"expected 1 structure_destroyed event, got {len(burns)}"

    sp = world.get_component(sp_handle, Stockpile)
    assert sp is not None, "Stockpile entity should still exist (only granary ruined)"
    assert sp.quantity == expected_post, (
        f"expected stockpile quantity {expected_post} after burn "
        f"(pre={pre_stockpile} - loss={expected_loss}); got {sp.quantity}"
    )

    # The burn event payload should carry the loss for narrative consumers.
    burn_payload = dict(burns[0].payload or {})
    assert burn_payload.get("fire_loss") == expected_loss, (
        f"structure_destroyed.payload.fire_loss should be {expected_loss}; "
        f"got {burn_payload.get('fire_loss')!r}"
    )
