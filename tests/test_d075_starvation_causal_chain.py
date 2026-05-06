"""D075: starvation causal-chain lift.

Closes the last honest caveat in the phase-3 sealed D-decision.
STRONGHOLD's `chain_depth=0` verdict came from `died` events with
empty `direct_causes` when the cause was starvation. This module
mirrors D072's `PendingFatalWound` bridge pattern with a distinct
`PendingStarvationDeath` component (separate cause, separate
semantics, distinct ledger filtering downstream).

Pattern reuse — NOT component reuse:
- Sentinel event: `hunger_critical` (mirrors `wounded` from D072 —
  physical-state name, not mechanical-event name).
- Bridge component: `PendingStarvationDeath(source_event_id,
  crossed_at_tick)` — narrow, two fields, mirrors PendingFatalWound's
  source_event_id + inflicted_tick fields.
- Lifecycle: emit + attach when starvation damage is being applied
  AND no bridge currently attached (covers natural crossing AND
  spawn-at-max). Remove bridge on recovery (hunger drops below
  HUNGER_MAX). Re-emit + re-attach on re-crossing.
- DeathSystem precedence: PendingFatalWound > wounded events >
  PendingStarvationDeath > Hunger>=MAX(fallback). Bridge takes
  precedence over the existing Hunger>=MAX fallback path.
"""

from dataclasses import fields, is_dataclass

import pytest

from hadar import TickScheduler, World
from hadar.phase import Phase
from hadar.sim import (
    DeathSystem,
    Hunger,
    MetabolismSystem,
    PendingFatalWound,
    Position,
    Vitality,
    spawn_creature,
)
from hadar.sim.components import HUNGER_MAX
from hadar.sim.metabolism import HUNGER_CRITICAL_KIND, PendingStarvationDeath


# ----- Component shape -----------------------------------------------------


def test_pending_starvation_death_is_frozen_dataclass():
    assert is_dataclass(PendingStarvationDeath)
    instance = PendingStarvationDeath(source_event_id=7, crossed_at_tick=3)
    with pytest.raises((AttributeError, Exception)):
        instance.source_event_id = 99  # type: ignore[misc]


def test_pending_starvation_death_field_count_locked_narrow():
    field_names = {f.name for f in fields(PendingStarvationDeath)}
    assert field_names == {"source_event_id", "crossed_at_tick"}


def test_pending_starvation_death_has_int_fields():
    component = PendingStarvationDeath(source_event_id=42, crossed_at_tick=17)
    assert component.source_event_id == 42
    assert component.crossed_at_tick == 17


def test_hunger_critical_kind_constant():
    assert HUNGER_CRITICAL_KIND == "hunger_critical"


# ----- Helpers --------------------------------------------------------------


def _world_with_metabolism(seed: int = 1, **spawn_kwargs):
    world = World(master_seed=seed)
    sched = TickScheduler(world)
    sched.register(MetabolismSystem())
    handle = spawn_creature(world, "deer", Position(0, 0), **spawn_kwargs)
    return world, sched, handle


def _world_with_metabolism_and_death(seed: int = 1, **spawn_kwargs):
    world = World(master_seed=seed)
    sched = TickScheduler(world)
    sched.register(MetabolismSystem())
    sched.register(DeathSystem())
    handle = spawn_creature(world, "deer", Position(0, 0), **spawn_kwargs)
    return world, sched, handle


def _set_component(world, handle, component):
    """Tests-only sideways component poke — pattern from test_d068/d074."""
    world.components.setdefault(type(component), {})[handle] = component


def _add_component(world, handle, component):
    _set_component(world, handle, component)


# ----- Emission semantics ---------------------------------------------------


def test_first_natural_crossing_emits_hunger_critical():
    world, sched, h = _world_with_metabolism(initial_hunger=HUNGER_MAX - 50)
    sched.step()
    events = world.ledger.by_kind(HUNGER_CRITICAL_KIND)
    assert len(events) == 1
    assert events[0].subjects == (h,)


def test_spawned_at_hunger_max_emits_hunger_critical_on_first_metabolism():
    """Pragmatic semantics: emit + attach when starvation damage is being
    applied AND no bridge attached. Covers spawn-at-max uniformly with
    natural crossing."""
    world, sched, h = _world_with_metabolism(initial_hunger=HUNGER_MAX)
    sched.step()
    events = world.ledger.by_kind(HUNGER_CRITICAL_KIND)
    assert len(events) == 1


def test_no_re_emit_while_pending_starvation_attached():
    world, sched, h = _world_with_metabolism(initial_hunger=HUNGER_MAX)
    sched.step()
    sched.step()
    sched.step()
    events = world.ledger.by_kind(HUNGER_CRITICAL_KIND)
    assert len(events) == 1


def test_starvation_does_not_emit_for_dead_creature():
    world, sched, h = _world_with_metabolism(
        initial_hunger=HUNGER_MAX, initial_vitality=0,
    )
    sched.step()
    assert world.ledger.by_kind(HUNGER_CRITICAL_KIND) == []


# ----- Bridge attach + recovery + re-cross ---------------------------------


def test_bridge_attached_after_first_crossing():
    world, sched, h = _world_with_metabolism(initial_hunger=HUNGER_MAX)
    sched.step()
    bridge = world.get_component(h, PendingStarvationDeath)
    assert bridge is not None
    assert bridge.crossed_at_tick == 0


def test_bridge_source_event_id_matches_emitted_event():
    world, sched, h = _world_with_metabolism(initial_hunger=HUNGER_MAX)
    sched.step()
    bridge = world.get_component(h, PendingStarvationDeath)
    [event] = world.ledger.by_kind(HUNGER_CRITICAL_KIND)
    assert bridge.source_event_id == event.id


def test_bridge_persists_across_ticks_while_starving():
    world, sched, h = _world_with_metabolism(initial_hunger=HUNGER_MAX)
    sched.step()
    first = world.get_component(h, PendingStarvationDeath)
    sched.step()
    sched.step()
    later = world.get_component(h, PendingStarvationDeath)
    assert later is not None
    assert later.source_event_id == first.source_event_id


def test_recovery_below_hunger_max_removes_bridge():
    world, sched, h = _world_with_metabolism(initial_hunger=HUNGER_MAX)
    sched.step()
    assert world.get_component(h, PendingStarvationDeath) is not None
    # Externally drop hunger below MAX (simulating eating).
    _set_component(world, h, Hunger(value=HUNGER_MAX // 2))
    sched.step()
    assert world.get_component(h, PendingStarvationDeath) is None


def test_re_cross_after_recovery_emits_new_hunger_critical():
    world, sched, h = _world_with_metabolism(initial_hunger=HUNGER_MAX)
    sched.step()
    first_event = world.ledger.by_kind(HUNGER_CRITICAL_KIND)[0]
    # Recover.
    _set_component(world, h, Hunger(value=HUNGER_MAX // 2))
    sched.step()
    # Re-cross.
    _set_component(world, h, Hunger(value=HUNGER_MAX))
    sched.step()
    events = world.ledger.by_kind(HUNGER_CRITICAL_KIND)
    assert len(events) == 2
    assert events[1].id != first_event.id
    bridge = world.get_component(h, PendingStarvationDeath)
    assert bridge is not None
    assert bridge.source_event_id == events[1].id


# ----- DeathSystem precedence ----------------------------------------------


def test_death_with_bridge_carries_direct_causes():
    """Sustain starvation until natural death so MetabolismSystem
    attaches the bridge; DeathSystem next tick consumes it."""
    world, sched, h = _world_with_metabolism_and_death(
        initial_hunger=HUNGER_MAX, initial_vitality=400,
    )
    for _ in range(5):
        sched.step()
        if world.get_component(h, Vitality) is None:
            break
    deaths = world.ledger.by_kind("died")
    assert len(deaths) == 1
    [death] = deaths
    payload_dict = dict(death.payload)
    assert payload_dict["cause"] == "starved"
    assert len(death.direct_causes) == 1
    [hunger_event] = world.ledger.by_kind(HUNGER_CRITICAL_KIND)
    assert death.direct_causes == (hunger_event.id,)


def test_death_starved_fallback_without_bridge_has_empty_causes():
    """Manually constructed Vitality<=0 + Hunger>=MAX with NO bridge —
    fallback path preserves backward compatibility."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    h = spawn_creature(
        world, "deer", Position(0, 0),
        initial_hunger=HUNGER_MAX, initial_vitality=0,
    )
    sched.step()
    deaths = world.ledger.by_kind("died")
    assert len(deaths) == 1
    [death] = deaths
    payload_dict = dict(death.payload)
    assert payload_dict["cause"] == "starved"
    assert death.direct_causes == ()


def test_pending_fatal_wound_takes_priority_over_starvation_bridge():
    """If both bridges attached (raid wound + starvation), raid wins."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    h = spawn_creature(
        world, "deer", Position(0, 0),
        initial_hunger=HUNGER_MAX, initial_vitality=0,
    )
    # Inject a wounded event so PendingFatalWound has a source to point at.
    wounded_ev = world.ledger.emit(
        tick=0, phase=Phase.REACTION, actor=None,
        kind="wounded", subjects=(h,),
    )
    _add_component(world, h, PendingFatalWound(
        source_event_id=wounded_ev.id, raid_id=99,
        attacker_id=-1, inflicted_tick=0,
    ))
    starv_ev = world.ledger.emit(
        tick=0, phase=Phase.BOOKKEEPING, actor=h,
        kind=HUNGER_CRITICAL_KIND, subjects=(h,),
    )
    _add_component(world, h, PendingStarvationDeath(
        source_event_id=starv_ev.id, crossed_at_tick=0,
    ))
    sched.step()
    deaths = world.ledger.by_kind("died")
    assert len(deaths) == 1
    payload_dict = dict(deaths[0].payload)
    assert payload_dict["cause"] == "raid"
    assert deaths[0].direct_causes == (wounded_ev.id,)


def test_predation_takes_priority_over_starvation_bridge():
    """Same-tick wounded event wins over starvation bridge."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    h = spawn_creature(
        world, "deer", Position(0, 0),
        initial_hunger=HUNGER_MAX, initial_vitality=0,
    )
    wounded_ev = world.ledger.emit(
        tick=0, phase=Phase.REACTION, actor=None,
        kind="wounded", subjects=(h,),
    )
    starv_ev = world.ledger.emit(
        tick=0, phase=Phase.BOOKKEEPING, actor=h,
        kind=HUNGER_CRITICAL_KIND, subjects=(h,),
    )
    _add_component(world, h, PendingStarvationDeath(
        source_event_id=starv_ev.id, crossed_at_tick=0,
    ))
    sched.step()
    deaths = world.ledger.by_kind("died")
    assert len(deaths) == 1
    payload_dict = dict(deaths[0].payload)
    assert payload_dict["cause"] == "predation"
    assert wounded_ev.id in deaths[0].direct_causes


# ----- Cross-tick causal walk ----------------------------------------------


def test_died_walks_back_to_hunger_critical_via_direct_causes():
    world, sched, h = _world_with_metabolism_and_death(
        initial_hunger=HUNGER_MAX, initial_vitality=400,
    )
    for _ in range(10):
        sched.step()
        if world.get_component(h, Vitality) is None:
            break
    [death] = world.ledger.by_kind("died")
    assert len(death.direct_causes) == 1
    parent = world.ledger.get(death.direct_causes[0])
    assert parent.kind == HUNGER_CRITICAL_KIND
    assert parent.subjects == (h,)


# ----- Determinism ----------------------------------------------------------


def test_starvation_chain_is_deterministic():
    def run(seed: int):
        world, sched, h = _world_with_metabolism_and_death(
            seed=seed, initial_hunger=HUNGER_MAX, initial_vitality=400,
        )
        for _ in range(10):
            sched.step()
        deaths = world.ledger.by_kind("died")
        criticals = world.ledger.by_kind(HUNGER_CRITICAL_KIND)
        return (
            len(deaths), len(criticals),
            tuple(d.direct_causes for d in deaths),
        )
    assert run(987) == run(987)
