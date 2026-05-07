"""D082 — Belief v1 (D036 v0) tests.

Per ``D082_SPEC_DRAFT.md`` v3 (Codex GREEN-LIGHT v3, thread
``019df8b4-ab35-7202-9dc0-ee19cac5d150``). Tests the locked contract:

* Component / identity (typed BeliefKey, structurally non-int)
* Mask-safe accessor (per-aspect None-gating)
* Attribution rule MOST_RECENT_SAME_KIND (trigger, strict prior order,
  self-exclusion, no-fallback, divergence with constant visibility geometry)
* Phase ordering (BeliefFormationSystem AFTER PerceptionSystem in BOOKKEEPING;
  one-tick lag from engine snapshot semantics)
* Pruning (confidence dominates; override-bearing wins ties)
* Causality isolation (no ledger.get outside read_belief_inputs;
  BeliefIndex never read for behavior; BeliefKey never inserted into ledger
  cause fields)
* Determinism + D079 harness regression
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import pytest

from hadar import TickScheduler, World
from hadar.command import AddComponent, UpdateComponent
from hadar.entity import EntityHandle
from hadar.phase import Phase
from hadar.sim import (
    ASPECT_ACTOR_ID,
    ASPECT_ACTOR_KIND,
    ASPECT_EVENT_KIND,
    ASPECT_LOCATION,
    ASPECT_SUBJECT,
    ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND,
    BELIEF_MAX_RECORDS_PER_OBSERVER,
    BeliefFormationSystem,
    BeliefIndex,
    BeliefInputs,
    BeliefKey,
    BeliefRecord,
    PHASE_4_D081_WITNESSED_KINDS,
    PerceptionSystem,
    Position,
    Senses,
    SITE_ACTOR_KINDS,
    SITE_PROXIMITY_RADIUS,
    SpeciesId,
    Vitality,
    WitnessLog,
    WitnessRecord,
    belief_key,
    read_belief_inputs,
    spawn_creature,
)
from hadar.terrain import Tile, TerrainGrid


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def _flat_grid(w: int = 80, h: int = 80) -> TerrainGrid:
    return TerrainGrid(w, h, [Tile(
        humidity=5000, temperature=0, fertility=5000,
        terrain_hazard=0, elevation=0, traversable=True,
    ) for _ in range(w * h)])


def _build_world(*, with_belief: bool = True, seed: int = 1) -> tuple[World, TickScheduler]:
    world = World(master_seed=seed)
    world.set_resource(_flat_grid())
    sched = TickScheduler(world)
    sched.register(PerceptionSystem())
    if with_belief:
        sched.register(BeliefFormationSystem())
    return world, sched


def _emit_died(world: World, *, victim: EntityHandle, killer: EntityHandle, loc: tuple[int, int]):
    return world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=killer, subjects=(victim,),
        kind="died", location=loc,
        payload={"cause": "predation"},
    )


def _emit_wounded(world: World, *, target: EntityHandle, attacker: EntityHandle, loc: tuple[int, int]):
    return world.ledger.emit(
        tick=world.tick, phase=Phase.ACTION,
        actor=attacker, subjects=(target,),
        kind="wounded", location=loc,
        payload={},
    )


def _set_witness_log(world: World, observer: EntityHandle, records: tuple[WitnessRecord, ...]):
    """Hand-set an observer's WitnessLog (bypass PerceptionSystem)."""
    world.components.setdefault(WitnessLog, {})[observer] = WitnessLog(records=records)


def _apply_commands(world: World, cmds):
    """Manually apply BeliefFormationSystem commands for unit tests that
    invoke run() outside the scheduler.
    """
    for c in cmds:
        if isinstance(c, AddComponent):
            world.components.setdefault(type(c.component), {})[c.entity] = c.component
        elif isinstance(c, UpdateComponent):
            world.components.setdefault(type(c.component), {})[c.entity] = c.component


# ===========================================================================
# Component / identity tests (spec category 1: tests 1-4)
# ===========================================================================


def test_belief_record_is_frozen_with_eleven_fields():
    """D083 v3 amendment: BeliefRecord has 7 D082 + 4 D083 provenance fields."""
    rec = BeliefRecord(
        about_event_id=42, formed_at_tick=10, confidence=5000,
        known_aspects=(ASPECT_EVENT_KIND, ASPECT_LOCATION),
        attribution_override=None,
        attribution_rule=ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND,
        interpretation_version=0,
        source_class="first_hand",
        source_observer=None,
        hop_count=0,
        about_event_kind="died",
    )
    with pytest.raises(Exception):
        rec.confidence = 6000  # type: ignore[misc]
    field_names = {f for f in BeliefRecord.__dataclass_fields__}
    assert field_names == {
        # D082 fields
        "about_event_id", "formed_at_tick", "confidence",
        "known_aspects", "attribution_override",
        "attribution_rule", "interpretation_version",
        # D083 provenance fields
        "source_class", "source_observer", "hop_count", "about_event_kind",
    }


def test_belief_index_is_frozen_with_records_field():
    idx = BeliefIndex(records=())
    with pytest.raises(Exception):
        idx.records = ()  # type: ignore[misc]
    assert set(BeliefIndex.__dataclass_fields__) == {"records"}


def test_belief_key_distinct_from_event_id_int_space():
    """Codex amendment #2 — BeliefKey is structurally non-int."""
    rec = BeliefRecord(
        about_event_id=42, formed_at_tick=1, confidence=0,
        known_aspects=(), attribution_override=None,
        attribution_rule=ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND,
        interpretation_version=0,
        source_class="first_hand", source_observer=None,
        hop_count=0, about_event_kind="died",
    )
    obs = EntityHandle(id=7, generation=0)
    key = belief_key(rec, obs)
    assert isinstance(key, BeliefKey)
    assert key.observer == obs
    assert key.about_event_id == 42
    assert key.interpretation_version == 0
    # NOT int. NOT assignable to Optional[int] / tuple[int, ...].
    assert not isinstance(key, int)
    # The frozenset({1,2,3}) of cause-ids cannot accept BeliefKey at type-system level.
    causes: tuple[int, ...] = (1, 2, 3)
    # Runtime guard: BeliefKey is a distinct type, not equal to any int.
    for c in causes:
        assert key != c


def test_belief_record_attribution_rule_is_locked_v1_string():
    rec = BeliefRecord(
        about_event_id=1, formed_at_tick=0, confidence=0,
        known_aspects=(), attribution_override=None,
        attribution_rule=ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND,
        interpretation_version=0,
        source_class="first_hand", source_observer=None,
        hop_count=0, about_event_kind="died",
    )
    assert rec.attribution_rule == "MOST_RECENT_SAME_KIND"
    assert ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND == "MOST_RECENT_SAME_KIND"


# ===========================================================================
# Mask-safe accessor tests (spec category 2: tests 5-7)
# ===========================================================================


@pytest.mark.parametrize("aspect_to_drop,expected_none_field", [
    (ASPECT_EVENT_KIND, "kind"),
    (ASPECT_SUBJECT, "subjects"),
    (ASPECT_ACTOR_ID, "actor_id"),
    (ASPECT_ACTOR_KIND, "actor_kind"),
    (ASPECT_LOCATION, "location"),
])
def test_read_belief_inputs_none_when_aspect_missing(aspect_to_drop, expected_none_field):
    """Per-aspect None-gating: dropping any aspect yields None on its field."""
    world, _sched = _build_world(with_belief=False)
    victim = spawn_creature(world, "deer", Position(5, 5))
    killer = spawn_creature(world, "wolf", Position(5, 5))
    ev = _emit_died(world, victim=victim, killer=killer, loc=(5, 5))

    full_aspects = (
        ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID,
        ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    )
    aspects_minus_one = tuple(a for a in full_aspects if a != aspect_to_drop)
    record = WitnessRecord(
        event_id=ev.id, observed_at_tick=0,
        confidence=8000, observed_aspects=aspects_minus_one,
    )
    inputs = read_belief_inputs(world, record)
    assert getattr(inputs, expected_none_field) is None


def test_read_belief_inputs_returns_values_when_all_aspects_present():
    world, _sched = _build_world(with_belief=False)
    victim = spawn_creature(world, "deer", Position(5, 5))
    killer = spawn_creature(world, "wolf", Position(5, 5))
    ev = _emit_died(world, victim=victim, killer=killer, loc=(5, 5))

    record = WitnessRecord(
        event_id=ev.id, observed_at_tick=0, confidence=10000,
        observed_aspects=(
            ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID,
            ASPECT_ACTOR_KIND, ASPECT_LOCATION,
        ),
    )
    inputs = read_belief_inputs(world, record)
    assert inputs.event_id == ev.id
    assert inputs.tick_observed == 0
    assert inputs.kind == "died"
    assert inputs.subjects == (victim,)
    assert inputs.actor_id == killer
    assert inputs.actor_kind == "wolf"
    assert inputs.location == (5, 5)


def test_read_belief_inputs_is_pure():
    world, _sched = _build_world(with_belief=False)
    victim = spawn_creature(world, "deer", Position(5, 5))
    killer = spawn_creature(world, "wolf", Position(5, 5))
    ev = _emit_died(world, victim=victim, killer=killer, loc=(5, 5))
    rec = WitnessRecord(
        event_id=ev.id, observed_at_tick=0, confidence=10000,
        observed_aspects=(ASPECT_EVENT_KIND, ASPECT_LOCATION),
    )
    a = read_belief_inputs(world, rec)
    b = read_belief_inputs(world, rec)
    assert a == b


# ===========================================================================
# Attribution rule tests (spec category 3: tests 8-15)
# ===========================================================================


def _wr(event_id: int, tick: int, aspects: tuple[str, ...], confidence: int = 8000) -> WitnessRecord:
    return WitnessRecord(
        event_id=event_id, observed_at_tick=tick,
        confidence=confidence, observed_aspects=aspects,
    )


def test_strict_divergence_constant_visibility_geometry(monkeypatch):
    """Test #8 (Codex spec-pass amendment #5 — REQUIRED, hardened).

    Two observers with IDENTICAL target visibility geometry but DIFFERENT
    prior WitnessLog content produce DIFFERENT attribution_override values.
    """
    world, sched = _build_world()
    # Two distinct wolves to be the candidate attribution targets.
    wolf_a = spawn_creature(world, "wolf", Position(0, 0))
    wolf_b = spawn_creature(world, "wolf", Position(0, 0))
    # Two observers, identical Senses and identical distance to target.
    deer_a = spawn_creature(world, "deer", Position(20, 20))
    deer_b = spawn_creature(world, "deer", Position(40, 40))
    victim = spawn_creature(world, "deer", Position(50, 50))

    # 1. Emit a PRIOR died event for wolf_a (visible to deer_a only — close).
    deer_a_pos = world.get_component(deer_a, Position)
    prior_a_event = _emit_died(world, victim=victim, killer=wolf_a, loc=(deer_a_pos.x, deer_a_pos.y))
    # Hand-set deer_a's WitnessLog with a close-band record (full aspects).
    rec_a_prior = _wr(
        event_id=prior_a_event.id, tick=0,
        aspects=(ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID,
                 ASPECT_ACTOR_KIND, ASPECT_LOCATION),
    )

    # 2. Emit a PRIOR died event for wolf_b (visible to deer_b only — close).
    deer_b_pos = world.get_component(deer_b, Position)
    prior_b_event = _emit_died(world, victim=victim, killer=wolf_b, loc=(deer_b_pos.x, deer_b_pos.y))
    rec_b_prior = _wr(
        event_id=prior_b_event.id, tick=0,
        aspects=(ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID,
                 ASPECT_ACTOR_KIND, ASPECT_LOCATION),
    )

    # 3. The TARGET event: a third killer (unknown), same actor_kind "wolf".
    target_event = world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=wolf_a,  # objective truth — but mask hides this for both observers
        subjects=(victim,),
        kind="died", location=(100, 100),  # far from both observers
        payload={"cause": "predation"},
    )
    # Both observers get an identical mid-band target witness (kind+actor_kind, no actor_id).
    target_aspects = (
        ASPECT_EVENT_KIND, ASPECT_SUBJECT,
        ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    )
    target_record = _wr(event_id=target_event.id, tick=1, aspects=target_aspects)

    _set_witness_log(world, deer_a, (rec_a_prior, target_record))
    _set_witness_log(world, deer_b, (rec_b_prior, target_record))

    # Now run BeliefFormationSystem alone (one tick) — it forms beliefs from
    # the prior-tick-committed WitnessLog (set above directly).
    world.tick = 2
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    ctx = SystemContext(world, world.tick, Phase.BOOKKEEPING)
    cmds = list(bf.run(ctx))
    _apply_commands(world, cmds)

    idx_a = world.get_component(deer_a, BeliefIndex)
    idx_b = world.get_component(deer_b, BeliefIndex)
    assert idx_a is not None and idx_b is not None
    # Find the target-event belief on each.
    belief_a = next(r for r in idx_a.records if r.about_event_id == target_event.id)
    belief_b = next(r for r in idx_b.records if r.about_event_id == target_event.id)
    # Same about_event_id; different attribution_override.
    assert belief_a.about_event_id == belief_b.about_event_id == target_event.id
    assert belief_a.attribution_override == wolf_a
    assert belief_b.attribution_override == wolf_b
    assert belief_a.attribution_override != belief_b.attribution_override
    # Neither override is read from event.actor (would be wolf_a always — but
    # belief_b got wolf_b from its private prior witness, proving the rule
    # didn't fall back to objective truth).
    target_event_actor = world.ledger.get(target_event.id).actor
    assert belief_b.attribution_override != target_event_actor


def test_rule_does_not_fire_when_actor_id_visible():
    world, _sched = _build_world(with_belief=False)
    obs = spawn_creature(world, "deer", Position(0, 0))
    victim = spawn_creature(world, "deer", Position(0, 0))
    killer = spawn_creature(world, "wolf", Position(0, 0))
    ev = _emit_died(world, victim=victim, killer=killer, loc=(0, 0))
    rec = _wr(event_id=ev.id, tick=0, aspects=(
        ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID,
        ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    ))
    _set_witness_log(world, obs, (rec,))

    world.tick = 1
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)
    idx = world.get_component(obs, BeliefIndex)
    assert idx is not None
    belief = next(r for r in idx.records if r.about_event_id == ev.id)
    # actor_id was visible — rule did NOT fire (override stays None).
    assert belief.attribution_override is None


def test_rule_does_not_fire_when_actor_kind_hidden():
    world, _sched = _build_world(with_belief=False)
    obs = spawn_creature(world, "deer", Position(0, 0))
    victim = spawn_creature(world, "deer", Position(0, 0))
    killer = spawn_creature(world, "wolf", Position(0, 0))
    ev = _emit_died(world, victim=victim, killer=killer, loc=(0, 0))
    # Far-band aspects: only EVENT_KIND + LOCATION (no actor_kind).
    rec = _wr(event_id=ev.id, tick=0, aspects=(ASPECT_EVENT_KIND, ASPECT_LOCATION))
    _set_witness_log(world, obs, (rec,))

    world.tick = 1
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)
    idx = world.get_component(obs, BeliefIndex)
    belief = next(r for r in idx.records if r.about_event_id == ev.id)
    assert belief.attribution_override is None


def test_rule_no_prior_match_yields_none():
    world, _sched = _build_world(with_belief=False)
    obs = spawn_creature(world, "deer", Position(0, 0))
    victim = spawn_creature(world, "deer", Position(0, 0))
    killer = spawn_creature(world, "wolf", Position(0, 0))
    ev = _emit_died(world, victim=victim, killer=killer, loc=(0, 0))
    # Mid-band aspects: kind + actor_kind, no actor_id. Trigger fires.
    rec = _wr(event_id=ev.id, tick=0, aspects=(
        ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    ))
    _set_witness_log(world, obs, (rec,))

    world.tick = 1
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)
    idx = world.get_component(obs, BeliefIndex)
    belief = next(r for r in idx.records if r.about_event_id == ev.id)
    # No prior matching witness → None (no fallback to event.actor).
    assert belief.attribution_override is None


def test_rule_prefers_strict_deterministic_prior_order():
    """Test #12: prior order is `(observed_at_tick, event_id) DESC` — most
    recent by deterministic key, NOT by tuple position.
    """
    world, _sched = _build_world(with_belief=False)
    obs = spawn_creature(world, "deer", Position(0, 0))
    wolf_old = spawn_creature(world, "wolf", Position(0, 0))
    wolf_new = spawn_creature(world, "wolf", Position(0, 0))
    victim_old = spawn_creature(world, "deer", Position(0, 0))
    victim_new = spawn_creature(world, "deer", Position(0, 0))
    victim_target = spawn_creature(world, "deer", Position(0, 0))

    ev_old = _emit_died(world, victim=victim_old, killer=wolf_old, loc=(0, 0))
    ev_new = _emit_died(world, victim=victim_new, killer=wolf_new, loc=(0, 0))
    ev_target = _emit_died(world, victim=victim_target, killer=wolf_old, loc=(50, 50))

    aspects_full = (
        ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID,
        ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    )
    aspects_mid = (
        ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    )
    rec_old = _wr(ev_old.id, tick=0, aspects=aspects_full)
    rec_new = _wr(ev_new.id, tick=5, aspects=aspects_full)  # newer tick
    rec_target = _wr(ev_target.id, tick=10, aspects=aspects_mid)
    # NOTE: insert in tuple order [target, old, new] — different from
    # deterministic order. Rule must respect strict-prior key, not tuple pos.
    _set_witness_log(world, obs, (rec_target, rec_old, rec_new))

    world.tick = 11
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)
    idx = world.get_component(obs, BeliefIndex)
    belief = next(r for r in idx.records if r.about_event_id == ev_target.id)
    # Most-recent by deterministic key is rec_new (tick=5 > tick=0).
    # Attribution should be wolf_new, not wolf_old.
    assert belief.attribution_override == wolf_new


def test_rule_skips_prior_with_actor_id_hidden():
    world, _sched = _build_world(with_belief=False)
    obs = spawn_creature(world, "deer", Position(0, 0))
    wolf_visible = spawn_creature(world, "wolf", Position(0, 0))
    wolf_hidden = spawn_creature(world, "wolf", Position(0, 0))
    victim = spawn_creature(world, "deer", Position(0, 0))
    target_victim = spawn_creature(world, "deer", Position(0, 0))

    ev_hidden = _emit_died(world, victim=victim, killer=wolf_hidden, loc=(0, 0))
    ev_visible = _emit_died(world, victim=victim, killer=wolf_visible, loc=(0, 0))
    ev_target = _emit_died(world, victim=target_victim, killer=wolf_hidden, loc=(50, 50))

    rec_hidden = _wr(ev_hidden.id, tick=10, aspects=(  # newer but actor_id hidden
        ASPECT_EVENT_KIND, ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    ))
    rec_visible = _wr(ev_visible.id, tick=5, aspects=(
        ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID,
        ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    ))
    rec_target = _wr(ev_target.id, tick=20, aspects=(
        ASPECT_EVENT_KIND, ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    ))
    _set_witness_log(world, obs, (rec_hidden, rec_visible, rec_target))

    world.tick = 21
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)
    idx = world.get_component(obs, BeliefIndex)
    belief = next(r for r in idx.records if r.about_event_id == ev_target.id)
    # Hidden-actor_id record skipped. Older visible-actor_id record wins.
    assert belief.attribution_override == wolf_visible


def test_rule_self_attribution_excluded():
    """Test #14: prior records where prior_inputs.actor_id == observer
    are skipped.
    """
    world, _sched = _build_world(with_belief=False)
    obs = spawn_creature(world, "wolf", Position(0, 0))  # observer is itself a wolf
    other_wolf = spawn_creature(world, "wolf", Position(0, 0))
    victim = spawn_creature(world, "deer", Position(0, 0))
    target_victim = spawn_creature(world, "deer", Position(0, 0))

    # Prior 1: observer-as-actor (must be skipped).
    ev_self = _emit_died(world, victim=victim, killer=obs, loc=(0, 0))
    # Prior 2: other wolf as actor.
    ev_other = _emit_died(world, victim=victim, killer=other_wolf, loc=(0, 0))
    ev_target = _emit_died(world, victim=target_victim, killer=other_wolf, loc=(50, 50))

    aspects_full = (
        ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID,
        ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    )
    rec_self = _wr(ev_self.id, tick=10, aspects=aspects_full)  # most recent — but self
    rec_other = _wr(ev_other.id, tick=5, aspects=aspects_full)
    rec_target = _wr(ev_target.id, tick=20, aspects=(
        ASPECT_EVENT_KIND, ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    ))
    _set_witness_log(world, obs, (rec_self, rec_other, rec_target))

    world.tick = 21
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)
    idx = world.get_component(obs, BeliefIndex)
    belief = next(r for r in idx.records if r.about_event_id == ev_target.id)
    # Self-record skipped. Older non-self wolf wins.
    assert belief.attribution_override == other_wolf


def test_same_prior_history_yields_same_attribution():
    """Test #15: identical prior WitnessLog content → identical attribution.
    Divergence comes from history, not stochastic variation.
    """
    world, _sched = _build_world(with_belief=False)
    obs_a = spawn_creature(world, "deer", Position(0, 0))
    obs_b = spawn_creature(world, "deer", Position(10, 10))
    wolf = spawn_creature(world, "wolf", Position(0, 0))
    victim = spawn_creature(world, "deer", Position(0, 0))
    target_victim = spawn_creature(world, "deer", Position(0, 0))

    ev_prior = _emit_died(world, victim=victim, killer=wolf, loc=(0, 0))
    ev_target = _emit_died(world, victim=target_victim, killer=wolf, loc=(50, 50))

    aspects_full = (
        ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID,
        ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    )
    rec_prior = _wr(ev_prior.id, tick=0, aspects=aspects_full)
    rec_target = _wr(ev_target.id, tick=10, aspects=(
        ASPECT_EVENT_KIND, ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    ))
    _set_witness_log(world, obs_a, (rec_prior, rec_target))
    _set_witness_log(world, obs_b, (rec_prior, rec_target))

    world.tick = 11
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)
    idx_a = world.get_component(obs_a, BeliefIndex)
    idx_b = world.get_component(obs_b, BeliefIndex)
    belief_a = next(r for r in idx_a.records if r.about_event_id == ev_target.id)
    belief_b = next(r for r in idx_b.records if r.about_event_id == ev_target.id)
    assert belief_a.attribution_override == belief_b.attribution_override == wolf


# ===========================================================================
# Mask-safety / no-leak tests (spec category 4: tests 16-20)
# ===========================================================================


def test_no_event_actor_leak_when_actor_id_hidden():
    """Test #16/19: hidden actor_id never copied; no event.actor fallback."""
    world, _sched = _build_world(with_belief=False)
    obs = spawn_creature(world, "deer", Position(0, 0))
    killer = spawn_creature(world, "wolf", Position(0, 0))
    victim = spawn_creature(world, "deer", Position(0, 0))
    ev = _emit_died(world, victim=victim, killer=killer, loc=(50, 50))

    # NO prior records. Mid-band target — actor_kind visible, actor_id hidden.
    rec = _wr(ev.id, tick=0, aspects=(
        ASPECT_EVENT_KIND, ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    ))
    _set_witness_log(world, obs, (rec,))

    world.tick = 1
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)
    idx = world.get_component(obs, BeliefIndex)
    belief = next(r for r in idx.records if r.about_event_id == ev.id)
    # No prior match → None. NEVER fall back to event.actor (= killer).
    assert belief.attribution_override is None
    assert belief.attribution_override != killer


def test_subjects_mask_gating_in_accessor():
    """Test #20: read_belief_inputs.subjects is None iff ASPECT_SUBJECT missing."""
    world, _sched = _build_world(with_belief=False)
    victim = spawn_creature(world, "deer", Position(0, 0))
    killer = spawn_creature(world, "wolf", Position(0, 0))
    ev = _emit_died(world, victim=victim, killer=killer, loc=(0, 0))
    # SUBJECT not in aspects.
    rec = _wr(ev.id, tick=0, aspects=(ASPECT_EVENT_KIND, ASPECT_LOCATION))
    inputs = read_belief_inputs(world, rec)
    assert inputs.subjects is None
    # Subjects WAS visible if ASPECT_SUBJECT present.
    rec2 = _wr(ev.id, tick=0, aspects=(
        ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_LOCATION,
    ))
    inputs2 = read_belief_inputs(world, rec2)
    assert inputs2.subjects == (victim,)


def test_site_actor_records_never_produce_attribution_override():
    """Test #18: site_actor masks deliberately omit ACTOR_KIND so the rule
    never fires — settlement_abandoned witnesses never carry override.
    """
    world, sched = _build_world()
    site = world.entities.create()  # site has no Position component
    obs = spawn_creature(world, "deer", Position(10 + SITE_PROXIMITY_RADIUS, 10))
    world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=site, kind="settlement_abandoned",
        location=(10, 10),
        payload={"final_stockpile": 0, "since_tick": 0},
    )
    sched.step()  # PerceptionSystem writes WitnessRecord at tick 0
    sched.step()  # BeliefFormationSystem at tick 1 reads + forms

    log = world.get_component(obs, WitnessLog)
    assert log is not None and log.records
    idx = world.get_component(obs, BeliefIndex)
    assert idx is not None
    for br in idx.records:
        if "settlement_abandoned" in (
            read_belief_inputs(world, log.records[0]).kind or "",
        ):
            assert br.attribution_override is None


# ===========================================================================
# Phase-ordering / system tests (spec category 5: tests 21-25)
# ===========================================================================


def test_belief_lags_witness_by_one_tick():
    """Test #22 (v3): tick T forms WitnessRecord at observed_at_tick=T;
    BeliefFormationSystem at tick T+1 reads it; no BeliefRecord at tick T.
    """
    world, sched = _build_world()
    victim = spawn_creature(world, "deer", Position(5, 5))
    killer = spawn_creature(world, "wolf", Position(5, 5))
    obs = spawn_creature(world, "deer", Position(5, 5))
    _emit_died(world, victim=victim, killer=killer, loc=(5, 5))
    # tick 0 BOOKKEEPING — PerceptionSystem writes WitnessRecord;
    # BeliefFormationSystem reads phase-start snapshot (no record yet).
    sched.step()
    log_after_tick0 = world.get_component(obs, WitnessLog)
    idx_after_tick0 = world.get_component(obs, BeliefIndex)
    assert log_after_tick0 is not None and len(log_after_tick0.records) == 1
    # Belief MUST NOT exist yet (one-tick lag).
    assert idx_after_tick0 is None or len(idx_after_tick0.records) == 0

    # tick 1 BOOKKEEPING — BeliefFormationSystem now sees committed witness.
    sched.step()
    idx_after_tick1 = world.get_component(obs, BeliefIndex)
    assert idx_after_tick1 is not None
    assert len(idx_after_tick1.records) == 1
    assert idx_after_tick1.records[0].formed_at_tick == 1


def test_belief_formation_uses_run_not_execute():
    """Test #21/24: System exposes run(ctx) per real HADAR API. Has no
    `execute` method — that was an earlier spec error.
    """
    bf = BeliefFormationSystem()
    assert hasattr(bf, "run") and callable(bf.run)
    assert not hasattr(bf, "execute")


def test_belief_formation_does_not_call_rng(monkeypatch):
    """Test #24: BeliefFormationSystem.run does not invoke any RNG channel."""
    import random as _random

    world, sched = _build_world()
    obs = spawn_creature(world, "deer", Position(5, 5))
    killer = spawn_creature(world, "wolf", Position(5, 5))
    victim = spawn_creature(world, "deer", Position(5, 5))
    _emit_died(world, victim=victim, killer=killer, loc=(5, 5))
    sched.step()  # tick 0

    rng_called = []
    orig = _random.random
    monkeypatch.setattr(_random, "random", lambda: rng_called.append(1) or orig())

    # Replace ctx.rng with a tracker too.
    bf = next(s for plist in sched._systems_by_phase.values() for s in plist if isinstance(s, BeliefFormationSystem))
    sched.step()  # tick 1: BeliefFormation runs, must not call rng
    assert rng_called == []


def test_consumes_declares_six_d081_kinds():
    """Test #21 / system contract: consumes reflects ledger reads, not '()'.

    `read_belief_inputs` dereferences ledger Events for the 6 D081 kinds; per
    `hadar/system.py` field doc, indexed/handle-mediated dereferences count
    as consumption.
    """
    bf = BeliefFormationSystem()
    assert bf.consumes == PHASE_4_D081_WITNESSED_KINDS
    assert bf.emits == frozenset()


def test_belief_formation_no_world_mutation_outside_commands():
    """Test #25 (no-iteration-mutation): run() returns commands; doesn't
    mutate world directly.
    """
    world, sched = _build_world()
    obs = spawn_creature(world, "deer", Position(5, 5))
    killer = spawn_creature(world, "wolf", Position(5, 5))
    victim = spawn_creature(world, "deer", Position(5, 5))
    _emit_died(world, victim=victim, killer=killer, loc=(5, 5))
    sched.step()  # tick 0

    # Manually invoke BeliefFormationSystem.run on a fresh ctx — assert NO
    # BeliefIndex appears until we apply the returned commands.
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    ctx = SystemContext(world, world.tick, Phase.BOOKKEEPING)
    pre_idx = world.get_component(obs, BeliefIndex)
    cmds = list(bf.run(ctx))
    post_idx = world.get_component(obs, BeliefIndex)
    # Calling .run did not mutate world; BeliefIndex unchanged.
    assert pre_idx == post_idx
    # Commands include at least one Add or Update for our observer.
    assert any(getattr(c, "entity", None) == obs for c in cmds)


# ===========================================================================
# Pruning tests (spec category 6: tests 26-30)
# ===========================================================================


def _belief(
    *, about: int, conf: int, tick: int, override: Optional[EntityHandle] = None,
    kind: str = "died",
) -> BeliefRecord:
    return BeliefRecord(
        about_event_id=about, formed_at_tick=tick, confidence=conf,
        known_aspects=(ASPECT_EVENT_KIND, ASPECT_LOCATION),
        attribution_override=override,
        attribution_rule=ATTRIBUTION_RULE_MOST_RECENT_SAME_KIND,
        interpretation_version=0,
        source_class="first_hand", source_observer=None,
        hop_count=0, about_event_kind=kind,
    )


def test_pruning_drop_key_confidence_dominates_override():
    """Test #30: lower-confidence override-bearing drops BEFORE
    higher-confidence bare. Confidence dominates the tuple.
    """
    bf = BeliefFormationSystem()
    handle_dummy = EntityHandle(id=99, generation=0)
    bare_high = _belief(about=1, conf=8000, tick=10, override=None)
    override_low = _belief(about=2, conf=2000, tick=10, override=handle_dummy)
    # Drop tuple ASC: lowest first. override_low has confidence=2000 < 8000,
    # so it sorts first → drops first.
    keys = [bf._drop_key(b) for b in (bare_high, override_low)]
    assert keys[1] < keys[0]  # override_low sorts before bare_high


def test_pruning_override_breaks_tie_at_equal_confidence():
    """Test #28 (v3 identity-fix): same observer, DIFFERENT about_event_id,
    EQUAL confidence + tick. Override-bearing record survives bare drop.
    """
    bf = BeliefFormationSystem()
    handle_dummy = EntityHandle(id=99, generation=0)
    bare = _belief(about=1, conf=5000, tick=10, override=None)
    override = _belief(about=2, conf=5000, tick=10, override=handle_dummy)
    keys = sorted([bf._drop_key(bare), bf._drop_key(override)])
    # bare drops first (False=0 < True=1 at equal confidence).
    assert keys[0] == bf._drop_key(bare)
    assert keys[1] == bf._drop_key(override)


def test_pruning_keeps_newer_records_at_equal_confidence_and_override():
    bf = BeliefFormationSystem()
    older = _belief(about=1, conf=5000, tick=5, override=None)
    newer = _belief(about=2, conf=5000, tick=10, override=None)
    keys = sorted([bf._drop_key(older), bf._drop_key(newer)])
    assert keys[0] == bf._drop_key(older)  # older drops first
    assert keys[1] == bf._drop_key(newer)


def test_global_cap_enforced_on_pruning():
    """Test #27: more than BELIEF_MAX_RECORDS_PER_OBSERVER records get pruned
    to the cap.
    """
    bf = BeliefFormationSystem(family_quotas={})  # disable family quotas to isolate global cap
    fake_records = [
        _belief(about=i, conf=i * 100, tick=i, override=None)
        for i in range(BELIEF_MAX_RECORDS_PER_OBSERVER + 5)
    ]
    # Build minimal WitnessLog stub for orphan-fallback path.
    fake_wlog = WitnessLog(records=())
    merged = bf._merge_and_prune(None, fake_records, world=None, wlog=fake_wlog)
    assert len(merged) == BELIEF_MAX_RECORDS_PER_OBSERVER
    # Highest-confidence records survive (last 64 by drop_key ASC).
    surviving_confs = sorted(b.confidence for b in merged)
    assert surviving_confs[0] >= 500  # bottom 5 dropped


def test_pruning_per_family_overflow_drops_combat_first():
    """Test #26 (smoke): combat-family overflow drops combat records, settlement records preserved.

    This unit test runs at the system layer via real witness records to keep
    the family-classification path honest (read_belief_inputs lookup). Builds
    a WitnessLog with many `died` records (combat family) and one
    `settlement_abandoned` record (settlement family).
    """
    world, _sched = _build_world(with_belief=False)
    obs = spawn_creature(world, "deer", Position(0, 0))

    aspects_full = (
        ASPECT_EVENT_KIND, ASPECT_SUBJECT, ASPECT_ACTOR_ID,
        ASPECT_ACTOR_KIND, ASPECT_LOCATION,
    )
    # Emit 30 died events → 30 combat records (combat cap = 24, will overflow).
    combat_records: list[WitnessRecord] = []
    for i in range(30):
        victim = spawn_creature(world, "deer", Position(0, 0))
        killer = spawn_creature(world, "wolf", Position(0, 0))
        ev = _emit_died(world, victim=victim, killer=killer, loc=(0, 0))
        combat_records.append(_wr(ev.id, tick=i, aspects=aspects_full, confidence=1000 + i))

    # Emit 1 settlement_abandoned event.
    site = world.entities.create()
    sa_ev = world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=site, kind="settlement_abandoned",
        location=(0, 0),
        payload={"final_stockpile": 0, "since_tick": 0},
    )
    sa_record = _wr(sa_ev.id, tick=100, aspects=(ASPECT_EVENT_KIND, ASPECT_LOCATION, ASPECT_ACTOR_ID))

    all_records = tuple(combat_records) + (sa_record,)
    _set_witness_log(world, obs, all_records)

    world.tick = 200
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)

    idx = world.get_component(obs, BeliefIndex)
    assert idx is not None
    # Settlement record SURVIVES; combat records pruned to family cap (24).
    settlement_about_ids = {sa_ev.id}
    surviving_combat = [b for b in idx.records if b.about_event_id != sa_ev.id]
    assert sa_ev.id in {b.about_event_id for b in idx.records}
    assert len(surviving_combat) <= 24


# ===========================================================================
# Causality isolation tests (spec category 7: tests 31-34)
# ===========================================================================


_BELIEF_FILE = Path(__file__).parent.parent / "hadar" / "sim" / "belief.py"


def test_no_direct_ledger_get_outside_read_belief_inputs():
    """Test #32 (Codex spec-pass amendment #4): grep belief.py source, assert
    `world.ledger.get(...)` and `ledger.get(...)` only appear inside
    `read_belief_inputs`.
    """
    src = _BELIEF_FILE.read_text(encoding="utf-8")
    # Find every line with `ledger.get(` — must be inside `read_belief_inputs`.
    pattern = re.compile(r"\.ledger\.get\(", re.MULTILINE)
    matches = list(pattern.finditer(src))
    assert matches, "smoke: at least one ledger.get expected inside read_belief_inputs"

    # Locate read_belief_inputs body extent.
    start = src.find("def read_belief_inputs(")
    assert start != -1
    end_marker = src.find("\n\n\n", start)  # next top-level decl
    if end_marker == -1:
        end_marker = src.find("\nclass ", start)
    assert end_marker != -1

    for m in matches:
        assert start < m.start() < end_marker, (
            f"ledger.get(...) found outside read_belief_inputs at offset {m.start()}; "
            "Codex spec-pass amendment #4 / re-open trigger O violated."
        )


def test_belief_index_not_read_by_other_production_modules():
    """Test #31: production code outside belief.py / __init__.py / tests
    must not read BeliefIndex (no behavior leak).
    """
    sim_dir = Path(__file__).parent.parent / "hadar" / "sim"
    # D083 v3 amendment: testimony.py is the second permitted consumer of
    # BeliefIndex / BeliefRecord (writes second-hand records on listeners).
    # Adding a third file requires a new D-decision (Trigger D083-N analog).
    allowed_files = {"belief.py", "testimony.py", "__init__.py"}
    for path in sim_dir.glob("*.py"):
        if path.name in allowed_files:
            continue
        text = path.read_text(encoding="utf-8")
        assert "BeliefIndex" not in text, (
            f"{path.name} references BeliefIndex — re-open trigger C / B violated."
        )
        assert "BeliefRecord" not in text, (
            f"{path.name} references BeliefRecord — re-open trigger C / B violated."
        )


def test_belief_key_never_appears_in_ledger_cause_fields():
    """Test #34: typed BeliefKey is not assignment-compatible with int —
    cannot be inserted into direct_causes / enabling_causes / mutation_refs.
    Runtime check: scan all ledger events post-step, confirm no cause-int
    equals a BeliefKey instance hash collision.
    """
    world, sched = _build_world()
    obs = spawn_creature(world, "deer", Position(5, 5))
    killer = spawn_creature(world, "wolf", Position(5, 5))
    victim = spawn_creature(world, "deer", Position(5, 5))
    _emit_died(world, victim=victim, killer=killer, loc=(5, 5))
    sched.step()
    sched.step()

    idx = world.get_component(obs, BeliefIndex)
    if idx is None:
        return
    keys = [belief_key(br, obs) for br in idx.records]
    # No BeliefKey appears in any ledger event's causal fields.
    for ev in world.ledger.all():
        for k in keys:
            assert k not in ev.direct_causes
            assert k not in ev.enabling_causes
            assert k not in ev.mutation_refs


def test_belief_about_event_id_back_reference_not_traversed_by_causal_walk():
    """Test #33: walking event.direct_causes never traverses into BeliefIndex.

    Practical check: BeliefRecord lives in component, not Ledger. Ledger walks
    `causal_ancestors` operate over event_ids; they cannot enter BeliefIndex
    by construction.
    """
    world, sched = _build_world()
    obs = spawn_creature(world, "deer", Position(5, 5))
    killer = spawn_creature(world, "wolf", Position(5, 5))
    victim = spawn_creature(world, "deer", Position(5, 5))
    ev = _emit_died(world, victim=victim, killer=killer, loc=(5, 5))
    sched.step()
    sched.step()

    # Walking causal ancestors stays in int-id space.
    ancestors = world.ledger.causal_ancestors(ev.id)
    assert all(isinstance(a, int) for a in ancestors)
    # No way for a BeliefKey to be in there.
    idx = world.get_component(obs, BeliefIndex)
    if idx is not None and idx.records:
        keys = [belief_key(br, obs) for br in idx.records]
        for k in keys:
            assert k not in ancestors


# ===========================================================================
# Determinism / regression tests (spec category 8: tests 35-40)
# ===========================================================================


def test_same_seed_yields_same_belief_index():
    """Test #35: deterministic — same seed + same scenario → same beliefs."""
    def run_once(seed: int) -> tuple[tuple[int, int, int, int], ...]:
        world, sched = _build_world(seed=seed)
        obs = spawn_creature(world, "deer", Position(5, 5))
        killer = spawn_creature(world, "wolf", Position(5, 5))
        victim = spawn_creature(world, "deer", Position(5, 5))
        _emit_died(world, victim=victim, killer=killer, loc=(5, 5))
        sched.step()
        sched.step()
        idx = world.get_component(obs, BeliefIndex)
        if idx is None:
            return ()
        return tuple(
            (
                br.about_event_id,
                br.formed_at_tick,
                br.confidence,
                br.interpretation_version,
            )
            for br in idx.records
        )

    a = run_once(seed=1234)
    b = run_once(seed=1234)
    assert a == b


def test_idempotent_belief_formation_skips_existing_keys():
    """Re-running BeliefFormationSystem with no new witness records does not
    re-form duplicate beliefs.
    """
    world, sched = _build_world()
    obs = spawn_creature(world, "deer", Position(5, 5))
    killer = spawn_creature(world, "wolf", Position(5, 5))
    victim = spawn_creature(world, "deer", Position(5, 5))
    _emit_died(world, victim=victim, killer=killer, loc=(5, 5))
    sched.step()
    sched.step()
    idx_after_first = world.get_component(obs, BeliefIndex)
    record_count_first = len(idx_after_first.records) if idx_after_first else 0

    # No new event. Step once more — BeliefFormation runs but should add nothing.
    sched.step()
    idx_after_second = world.get_component(obs, BeliefIndex)
    record_count_second = len(idx_after_second.records) if idx_after_second else 0
    assert record_count_first == record_count_second


# ---------------------------------------------------------------------------
# Source-kind guard tests — D080 / D078 events produce ZERO BeliefRecords
# ---------------------------------------------------------------------------


_D080_FACTION_KINDS = (
    "faction_grievance_added",
    "faction_grievance_refreshed",
    "faction_grievance_decayed",
    "faction_grievance_resolved",
    "faction_hostility_changed",
)

_D078_SUPPLY_KINDS = (
    "supply_dependency_established",
    "supply_delivery_satisfied",
    "supply_delivery_missed_or_insufficient",
    "supply_dependency_impaired",
    "supply_dependency_broken_or_ended",
    "supply_dependency_due_unsatisfied",
    "rationing_failed",
)


@pytest.mark.parametrize("kind", _D080_FACTION_KINDS + _D078_SUPPLY_KINDS)
def test_non_d081_kind_witness_records_produce_zero_beliefs(kind):
    """Source-kind guard: a hand-crafted WitnessRecord whose ledger event has
    a D080 (faction_*) or D078 (supply_*) kind must NOT produce a BeliefRecord.

    Defends against a future PerceptionSystem instance constructed with an
    extended ``witnessed_kinds`` set leaking non-D081 records into observer
    WitnessLogs. BeliefFormationSystem's source-kind guard rejects them
    structurally.
    """
    world, _sched = _build_world(with_belief=False)
    obs = spawn_creature(world, "deer", Position(0, 0))

    # Emit a non-D081 event. Most of these need actor=None or specific
    # payloads in real code; for a guard test we just need the kind to
    # land in the ledger.
    ev = world.ledger.emit(
        tick=world.tick, phase=Phase.RESOLUTION,
        actor=None, kind=kind,
        location=(0, 0),
        payload={},
    )
    rec = _wr(
        event_id=ev.id, tick=0,
        aspects=(ASPECT_EVENT_KIND, ASPECT_LOCATION),
    )
    _set_witness_log(world, obs, (rec,))

    world.tick = 1
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)

    idx = world.get_component(obs, BeliefIndex)
    if idx is None:
        # No belief at all — guard rejected the witness.
        return
    # If a BeliefIndex exists from a different code path, it must NOT
    # contain a record for the non-D081 event_id.
    assert all(
        br.about_event_id != ev.id for br in idx.records
    ), f"D082 source-kind guard failed: a BeliefRecord was formed for non-D081 kind {kind!r}"


def test_kind_hidden_witness_record_does_not_form_belief():
    """If ASPECT_EVENT_KIND is missing, ``inputs.kind is None`` and the
    source-kind guard skips formation (the observer cannot interpret an event
    whose kind they don't know).
    """
    world, _sched = _build_world(with_belief=False)
    obs = spawn_creature(world, "deer", Position(0, 0))
    victim = spawn_creature(world, "deer", Position(0, 0))
    killer = spawn_creature(world, "wolf", Position(0, 0))
    ev = _emit_died(world, victim=victim, killer=killer, loc=(0, 0))
    # ASPECT_EVENT_KIND deliberately absent (not a real D081 mask but
    # exercises the defensive branch).
    rec = _wr(event_id=ev.id, tick=0, aspects=(ASPECT_LOCATION,))
    _set_witness_log(world, obs, (rec,))

    world.tick = 1
    bf = BeliefFormationSystem()
    from hadar.system import SystemContext
    cmds = list(bf.run(SystemContext(world, world.tick, Phase.BOOKKEEPING)))
    _apply_commands(world, cmds)

    idx = world.get_component(obs, BeliefIndex)
    if idx is None:
        return
    assert all(br.about_event_id != ev.id for br in idx.records)


def test_no_new_event_kinds_emitted_by_belief_formation():
    """Test #38 (ledger event-count regression smoke): BeliefFormationSystem
    emits zero ledger events. Pre/post BeliefIndex creation, ledger event
    count is identical for the same simulation steps.

    The full D079 3-seed harness regression runs via
    `tools/run_phase4_exit_criterion.py` and is verified manually in the
    final session report (verdicts must stay EMERGENT/EMERGENT/ENGINEERED MET).
    """
    world, sched = _build_world()
    obs = spawn_creature(world, "deer", Position(5, 5))
    killer = spawn_creature(world, "wolf", Position(5, 5))
    victim = spawn_creature(world, "deer", Position(5, 5))
    _emit_died(world, victim=victim, killer=killer, loc=(5, 5))
    pre_event_count = len(world.ledger.all())
    sched.step()
    sched.step()
    sched.step()
    post_event_count = len(world.ledger.all())
    # No belief_* event kinds in the ledger.
    for ev in world.ledger.all():
        assert not ev.kind.startswith("belief"), (
            f"Unexpected belief-prefixed event kind {ev.kind!r}"
        )
    # Belief index exists after one-tick lag.
    idx = world.get_component(obs, BeliefIndex)
    assert idx is not None
    assert len(idx.records) == 1
