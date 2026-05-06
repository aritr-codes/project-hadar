"""Death and decay: vitality<=0 -> corpse; corpse decay -> SiteMark."""

from hadar import TickScheduler, World
from hadar.sim import (
    Corpse,
    DEATH_KIND,
    DecaySystem,
    DeathSystem,
    Edible,
    Position,
    SiteMark,
    Vitality,
    spawn_creature,
)
from hadar.sim.components import HUNGER_MAX
from hadar.sim.death import DEFAULT_DECAY_RATE


def test_zero_vitality_creature_becomes_corpse():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    h = spawn_creature(world, "deer", Position(5, 5), initial_vitality=0)

    sched.step()

    assert not world.entities.is_alive(h), "creature entity should be destroyed"
    corpses = list(world.query(Corpse))
    assert len(corpses) == 1
    corpse_handle, corpse = corpses[0]
    assert corpse.former_entity == h
    assert corpse.species_label == "deer"
    assert corpse.killed_at_tick == 0


def test_corpse_carries_position_and_edible():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    h = spawn_creature(world, "deer", Position(7, 9), initial_vitality=0)

    sched.step()

    corpse_handle = next(iter(world.components[Corpse].keys()))
    pos = world.get_component(corpse_handle, Position)
    edible = world.get_component(corpse_handle, Edible)
    assert pos == Position(7, 9)
    assert edible is not None
    assert edible.biomass > 0
    assert "scavenger" in edible.edible_by


def test_died_event_emitted_with_cause():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    spawn_creature(world, "deer", Position(0, 0), initial_vitality=0, initial_hunger=HUNGER_MAX)

    sched.step()

    deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
    assert len(deaths) == 1
    payload = dict(deaths[0].payload)
    assert payload["cause"] == "starved"
    assert payload["species"] == "deer"


def test_died_event_cause_is_wound_when_not_starved():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    spawn_creature(world, "deer", Position(0, 0), initial_vitality=0, initial_hunger=2000)

    sched.step()

    deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
    payload = dict(deaths[0].payload)
    assert payload["cause"] == "wound"


def test_corpse_decays_each_tick():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    sched.register(DecaySystem())
    h = spawn_creature(world, "deer", Position(5, 5), initial_vitality=0)

    sched.step()  # creature dies, becomes corpse; decay system also runs this tick

    corpse_handle = next(iter(world.components[Corpse].keys()))
    decay = world.get_component(corpse_handle, Corpse).decay
    assert decay < 10000, "decay should have ticked down once on the death tick"


def test_corpse_decays_to_sitemark():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    sched.register(DecaySystem())
    spawn_creature(world, "deer", Position(5, 5), initial_vitality=0)

    # Run long enough for full decay.
    ticks_needed = (10000 // DEFAULT_DECAY_RATE) + 5
    for _ in range(ticks_needed):
        sched.step()

    assert len(list(world.query(Corpse))) == 0, "corpse should be gone after full decay"
    sitemarks = list(world.query(SiteMark))
    assert len(sitemarks) == 1
    sm_handle, mark = sitemarks[0]
    assert mark.kind == "corpse_decay"
    assert world.get_component(sm_handle, Position) == Position(5, 5)


def test_decayed_event_emitted():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(DeathSystem())
    sched.register(DecaySystem())
    spawn_creature(world, "deer", Position(5, 5), initial_vitality=0)
    for _ in range((10000 // DEFAULT_DECAY_RATE) + 5):
        sched.step()
    decayed = [e for e in world.ledger if e.kind == "decayed"]
    assert len(decayed) == 1
    assert decayed[0].location == (5, 5)
