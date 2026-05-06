"""Raid components, faction primitive, helper queries (D072 PASS 1 + PASS 2).

D072 ships the first inter-settlement ACTION (raids) and folds in the first
faction primitive (binary `is_hostile`). Per PASS 1 lock: faction is NOT a
separate D-decision — it's a minimal first-lock subsystem inside D072.

Components live here (mirrors `settlement.py` pattern of components +
helpers in one file). Systems live in `raid_system.py` (mirrors
`settlement.py` / `settlement_system.py` split). Per-tick logic and
phase placement details: see `raid_system.py` and DECISIONS.md D072.

PASS 2 narrowness: `PendingFatalWound` is a NARROW bridge component, NOT
a wider `Wound` (no severity / location / healing). Bridge components for
cross-tick causal chains stay narrow until a real wider use emerges
(generalizable rule, DECISIONS.md D072 PASS 2).
"""

from dataclasses import dataclass

from ..entity import EntityHandle
from ..world import World
from .settlement import ResidentOf


# ----- Faction primitive (D072 PASS 1, folded in) ---------------------------
#
# Component naming note: D072 PASS 1 lock referred to this as `Faction`, but
# the codebase already had a creature-side narrative-tag component named
# `Faction(id: str)` (e.g., `Faction(id="bandits")`) in components.py. To
# avoid a name collision, the D072 settlement-side component is named
# `SettlementFaction`. The two are different concepts on different axes:
# - Existing `Faction(id: str)` — narrative tag on creatures (placeholder).
# - D072 `SettlementFaction(faction_id: int, hostility_set)` — structured
#   hostility-graph primitive on settlements.
# A future D-decision may unify them (string id + hostility_set on either
# settlement OR creature) when that's actually needed; not in scope here.


@dataclass(frozen=True, slots=True)
class SettlementFaction:
    """Faction membership for a SETTLEMENT (D072 PASS 1).

    `faction_id` is an integer assigned at world init. `hostility_set` is
    the set of OTHER faction_ids THIS faction considers hostile. The
    `is_hostile` predicate is symmetric (returns True if A->B OR B->A
    declares hostility) so a one-sided declaration suffices.

    First-lock data shape: settlement-anchored only. Init-time hostility
    only — no runtime hostility changes (those would be a separate
    D-decision when raid-driven hostility shifts emerge). When raids
    accumulate reputation in phase-4, that's a separate D-decision; this
    component stays unchanged unless that future work needs to widen it.

    Distinct from creature-side `Faction(id: str)` in components.py — the
    two live on different axes; see module docstring above.
    """
    faction_id: int
    hostility_set: frozenset[int]


def is_hostile(world: World, settlement_a: EntityHandle, settlement_b: EntityHandle) -> bool:
    """Symmetric hostility predicate between two settlement handles.

    Returns True if A's `SettlementFaction.hostility_set` contains B's
    faction_id, OR B's contains A's. Returns False if either settlement
    lacks `SettlementFaction` (no faction = no hostility) or if
    `settlement_a == settlement_b` (a settlement is never hostile to itself).
    """
    if settlement_a == settlement_b:
        return False
    fa = world.get_component(settlement_a, SettlementFaction)
    fb = world.get_component(settlement_b, SettlementFaction)
    if fa is None or fb is None:
        return False
    return fb.faction_id in fa.hostility_set or fa.faction_id in fb.hostility_set


def settlement_faction_for_creature(
    world: World, creature: EntityHandle
) -> EntityHandle | None:
    """The settlement whose faction defines this creature's allegiance.

    Reads CURRENT `ResidentOf` — a creature's faction follows its current
    settlement membership, NOT origin (`AbsorbedFrom`). An absorbed-into-C
    emigrant from A is a member of C's faction, not A's. (Lapse-test 5a
    contract: "is_hostile reads from current ResidentOf"; the test exercises
    this function indirectly via raid-initiation predicate.)
    """
    res = world.get_component(creature, ResidentOf)
    if res is None:
        return None
    return res.settlement


# ----- Raid control entity + participation marker (D072 PASS 1) -------------


@dataclass(frozen=True, slots=True)
class RaidCohort:
    """Control entity for a raid in flight.

    One `RaidCohort` entity per active raid. Created at ACTION via
    `CreateEntity(key="cohort", components=(RaidCohort(...),))`. Raiders'
    `RaidParticipant.cohort` field is filled with `Ref("cohort")` in the
    same `LinkedAction`; the resolver substitutes the EntityHandle at
    commit. `stage` advances: "initiated" (ACTION) → "engaged"
    (REACTION combat begins) → "concluded" (BOOKKEEPING aftermath/return).

    Identity = the RaidCohort entity itself. Where consumers need an int
    raid id (e.g., `PendingFatalWound.raid_id`), use `cohort_handle.id`.
    PASS 1 lock said RaidParticipant.raid_id is int with TBD on whether
    to use the entity id; PASS 2 implementation confirms EntityHandle is
    the canonical identifier and int is read off via `.id` at consumer
    sites. No redundant int-id field on RaidCohort.

    Anchoring decision: `RaidCohort` lives until the raid concludes; the
    `RaidParticipant` markers on raiders/defenders dissolve on return /
    death. `PendingFatalWound` is anchored to the SUBJECT (wounded
    creature), NOT to the cohort — so cohort destruction does NOT
    invalidate pending deaths (lapse-test 2 contract).

    `initiated_event_id` (Gate-2, 2026-05-03 engine causality pass):
    raw int captured at cohort creation via `EventRef()` resolution in
    this component-field. Used by `CombatSystem` when emitting `wounded`
    events so the causal chain reads `wounded.direct_causes ->
    raid_initiated`. Default -1 is a sentinel for "no event id known"
    used by test fixtures that build cohorts directly without going
    through `RaidInitiationSystem`. Production code paths set this via
    `EventRef()` so the resolver substitutes the actual event id at
    LinkedAction commit.
    """
    origin_settlement: EntityHandle
    target_settlement: EntityHandle
    stage: str
    initiated_event_id: int = -1


@dataclass(frozen=True, slots=True)
class RaidParticipant:
    """Per-raider / per-defender component marking active raid involvement.

    `role` enum: "raider" | "defender". `cohort` is the EntityHandle of
    the controlling RaidCohort — set via `Ref("cohort")` at LinkedAction
    commit (D071 mutation-API extension). Consumers needing the integer
    raid id read `participant.cohort.id`. Set in:
    - ACTION for raiders (atomic flip from `ResidentOf(origin)` → `RaidParticipant`)
    - REACTION subpass 0 for defenders (added to fresh-selected defenders
      at combat time; defenders RETAIN `ResidentOf(target)` because they
      are defending their home, not migrating)

    Removed in:
    - BOOKKEEPING aftermath at raid return (raider regains `ResidentOf(origin)`)
    - DeathSystem destroy (component dies with the entity)

    Decoupled from `PendingFatalWound`: a creature with PendingFatalWound
    must die next tick whether or not RaidParticipant is still attached
    (lapse-test 1 contract — single-death-authority).
    """
    cohort: EntityHandle
    role: str


# ----- Bridge component: cross-tick causal chain (D072 PASS 2) --------------


@dataclass(frozen=True, slots=True)
class PendingFatalWound:
    """Cross-tick causal-chain bridge for combat-induced fatalities.

    Combat in REACTION subpass 0 of tick T:
    - Emits `wounded` event (LinkedAction).
    - UpdateComponent(target, Vitality(value=0))  via same LinkedAction.
    - AddComponent(target, PendingFatalWound(source_event_id=EventRef(),
      raid_id=raid_id, attacker_id=attacker.id, inflicted_tick=T))  same LinkedAction.

    Next-tick T+1 RESOLUTION:
    - DeathSystem detects `Vitality.value <= 0` exactly as for predation /
      starvation. If `PendingFatalWound` is present, reads
      `source_event_id` and populates `died.direct_causes = (source_event_id,)`
      — D034 chain preserved across the tick boundary.
    - DestroyEntity removes the creature; PendingFatalWound dies with it.

    NARROW bridge (PASS 2 lock): only the four fields needed to thread the
    causal chain through the boundary. Wider damage modelling (severity,
    location, healing curves, infection, scarring) is deferred to a future
    D-decision when non-fatal wounds emerge. Combat is binary in first lock.

    Subject-anchored, NOT raid-anchored: the creature carries its own death
    promise. If `RaidCohort` is destroyed mid-tick (raid concluded /
    dissolved), or `RaidParticipant` is removed (creature returned home
    before death registered), `PendingFatalWound` STILL fires next tick.
    Lapse-tests 1 + 2 prove this contract holds (single-death-authority).
    """
    source_event_id: int   # the `wounded` event that caused this — D034 chain
    raid_id: int           # the raid this fatality belongs to (cohort accounting)
    attacker_id: int       # creature that struck the killing blow (id only;
                           # may be a stale handle id by next tick if the
                           # attacker also died — int form is durable)
    inflicted_tick: int    # tick the wound was inflicted; payload narrative
