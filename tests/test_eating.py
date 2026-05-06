"""EatingSystem: source-specific depletion, diet matching, range gating, payload."""

from hadar import TickScheduler, World
from hadar.entity import EntityHandle
from hadar.sim import (
    Corpse,
    Edible,
    EatingSystem,
    Forage,
    Hunger,
    Position,
    Vitality,
    spawn_creature,
)
from hadar.sim.components import HUNGER_MAX


def _make_forage(world, x, y, biomass=1000, max_biomass=2000):
    handle = world.entities.create()
    world.components.setdefault(Position, {})[handle] = Position(x, y)
    world.components.setdefault(Forage, {})[handle] = Forage(
        max_biomass=max_biomass, regrow_rate=10, season_modifier_winter=20
    )
    world.components.setdefault(Edible, {})[handle] = Edible(
        biomass=biomass,
        nutrition_per_biomass=10,
        edible_by=("herbivore", "omnivore"),
    )
    return handle


def _make_corpse(world, x, y, biomass=1000):
    handle = world.entities.create()
    world.components.setdefault(Position, {})[handle] = Position(x, y)
    world.components.setdefault(Corpse, {})[handle] = Corpse(
        former_entity=EntityHandle(0, 0),
        decay=10000,
        species_label="deer",
        killed_at_tick=0,
    )
    world.components.setdefault(Edible, {})[handle] = Edible(
        biomass=biomass,
        nutrition_per_biomass=10,
        edible_by=("scavenger", "carnivore"),
    )
    return handle


def test_deer_eats_forage_at_same_tile():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=1000))
    deer = spawn_creature(world, "deer", Position(0, 0), initial_hunger=8000)
    forage = _make_forage(world, 0, 0, biomass=1000)

    sched.step()

    deer_hunger = world.get_component(deer, Hunger).value
    forage_biomass = world.get_component(forage, Edible).biomass
    assert deer_hunger < 8000, "deer should be less hungry after eating"
    assert forage_biomass < 1000, "forage biomass should drop after grazing"


def test_deer_does_not_eat_forage_on_different_tile():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(eat_threshold=1000))
    deer = spawn_creature(world, "deer", Position(0, 0), initial_hunger=8000)
    forage = _make_forage(world, 5, 5)

    sched.step()

    assert world.get_component(deer, Hunger).value == 8000
    assert world.get_component(forage, Edible).biomass == 1000


def test_wolf_eats_corpse_at_same_tile():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(eat_threshold=1000))
    wolf = spawn_creature(world, "wolf", Position(0, 0), initial_hunger=8000)
    corpse = _make_corpse(world, 0, 0, biomass=500)

    sched.step()

    assert world.get_component(wolf, Hunger).value < 8000
    edible = world.get_component(corpse, Edible)
    if edible is not None:
        assert edible.biomass < 500


def test_wolf_cannot_eat_forage_diet_mismatch():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(eat_threshold=1000))
    wolf = spawn_creature(world, "wolf", Position(0, 0), initial_hunger=8000)
    _make_forage(world, 0, 0)

    sched.step()

    assert world.get_component(wolf, Hunger).value == 8000


def test_deer_cannot_eat_corpse_diet_mismatch():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(eat_threshold=1000))
    deer = spawn_creature(world, "deer", Position(0, 0), initial_hunger=8000)
    _make_corpse(world, 0, 0)

    sched.step()

    assert world.get_component(deer, Hunger).value == 8000


def test_live_creature_with_edible_is_not_consumed():
    """Even if a live creature carries Edible, EatingSystem refuses (D025)."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(eat_threshold=1000))
    wolf = spawn_creature(world, "wolf", Position(0, 0), initial_hunger=8000)
    deer = spawn_creature(world, "deer", Position(0, 0))
    world.components.setdefault(Edible, {})[deer] = Edible(
        biomass=4000, nutrition_per_biomass=10, edible_by=("carnivore",)
    )

    sched.step()

    assert world.get_component(wolf, Hunger).value == 8000, (
        "wolf must not consume live deer; predation is a separate system"
    )
    assert world.get_component(deer, Edible).biomass == 4000


def test_below_threshold_eater_does_not_eat():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(eat_threshold=5000))
    deer = spawn_creature(world, "deer", Position(0, 0), initial_hunger=2000)
    forage = _make_forage(world, 0, 0, biomass=1000)

    sched.step()

    assert world.get_component(deer, Hunger).value == 2000
    assert world.get_component(forage, Edible).biomass == 1000


def test_dead_creature_does_not_eat():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(eat_threshold=1000))
    deer = spawn_creature(world, "deer", Position(0, 0), initial_hunger=8000, initial_vitality=0)
    forage = _make_forage(world, 0, 0, biomass=1000)

    sched.step()

    assert world.get_component(deer, Hunger).value == 8000
    assert world.get_component(forage, Edible).biomass == 1000


def test_forage_biomass_to_zero_keeps_entity_with_zero_edible():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=10000, eat_threshold=1000))
    deer = spawn_creature(world, "deer", Position(0, 0), initial_hunger=9000)
    forage = _make_forage(world, 0, 0, biomass=300)

    sched.step()

    assert world.entities.is_alive(forage)
    assert world.has_component(forage, Forage)
    assert world.get_component(forage, Edible).biomass == 0


def test_corpse_biomass_to_zero_removes_edible_keeps_corpse():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=10000, eat_threshold=1000))
    wolf = spawn_creature(world, "wolf", Position(0, 0), initial_hunger=9000)
    corpse = _make_corpse(world, 0, 0, biomass=300)

    sched.step()

    assert world.entities.is_alive(corpse)
    assert world.has_component(corpse, Corpse)
    assert not world.has_component(corpse, Edible), (
        "fully-eaten corpse must lose Edible so DecaySystem proceeds without re-eating"
    )


def test_ate_event_carries_rich_payload():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=1000))
    deer = spawn_creature(world, "deer", Position(2, 3), initial_hunger=8000)
    _make_forage(world, 2, 3, biomass=1000)

    sched.step()

    ate_events = [e for e in world.ledger if e.kind == "ate"]
    assert len(ate_events) == 1
    e = ate_events[0]
    assert e.outcome_kind == "grazed"
    assert e.location == (2, 3)
    payload = dict(e.payload)
    assert payload["source_kind"] == "forage"
    assert payload["biomass_consumed"] > 0
    assert payload["nutrition_gained"] > 0


def test_ate_event_distinguishes_corpse_from_forage():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(eat_threshold=1000))
    wolf = spawn_creature(world, "wolf", Position(0, 0), initial_hunger=8000)
    _make_corpse(world, 0, 0, biomass=1000)

    sched.step()

    ate_events = [e for e in world.ledger if e.kind == "ate"]
    assert len(ate_events) == 1
    payload = dict(ate_events[0].payload)
    assert payload["source_kind"] == "corpse"
    assert ate_events[0].outcome_kind == "scavenged"


def test_d055_pack_share_distributes_bites_to_multiple_wolves():
    """D055: ≥2 carnivores within PACK_SHARE_RADIUS of corpse all get a bite
    in one tick. Corpse biomass loses N × bite_size."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=500))
    w1 = spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
    w2 = spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
    w3 = spawn_creature(world, "wolf", Position(6, 5), initial_hunger=8000)
    corpse = _make_corpse(world, 5, 5, biomass=2000)
    sched.step()
    ate = [e for e in world.ledger if e.kind == "ate"]
    psc = [e for e in world.ledger if e.kind == "pack_share_consumed"]
    assert len(ate) == 3, f"all 3 wolves should eat in pack-share, got {len(ate)}"
    assert len(psc) == 1
    for e in ate:
        payload = dict(e.payload)
        assert payload.get("pack_size") == 3
        assert payload.get("biomass_consumed") == 200
    biomass_after = world.get_component(corpse, Edible).biomass
    assert biomass_after == 2000 - 3 * 200


def test_d055_solo_wolf_no_pack_share():
    """D055: 1 wolf at corpse — pack-share does NOT fire (need N≥2). Falls
    through to main-loop solo eating; no pack_size in payload."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=500))
    spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
    _make_corpse(world, 5, 5, biomass=2000)
    sched.step()
    ate = [e for e in world.ledger if e.kind == "ate"]
    psc = [e for e in world.ledger if e.kind == "pack_share_consumed"]
    assert len(ate) == 1
    assert len(psc) == 0
    payload = dict(ate[0].payload)
    assert "pack_size" not in payload


def test_d055_pack_capped_by_biomass():
    """D055: pack of 5 at corpse with biomass=400 (only 2 bites fit) — only
    2 wolves eat that tick. Lowest-handle wolves win deterministically."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=500))
    wolves = [
        spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
        for _ in range(5)
    ]
    corpse = _make_corpse(world, 5, 5, biomass=400)
    sched.step()
    ate = [e for e in world.ledger if e.kind == "ate"]
    assert len(ate) == 2, f"biomass=400 supports 2 bites; got {len(ate)} eats"
    actors = sorted([(e.actor.id, e.actor.generation) for e in ate])
    expected = sorted([(w.id, w.generation) for w in wolves])[:2]
    assert actors == expected, "lowest-handle wolves should eat first (determinism)"
    # Corpse Edible removed after exhaustion.
    assert world.get_component(corpse, Edible) is None


def test_d059_pack_provisioning_fires_for_remote_pack_peer():
    """D059: hungry pack peer with fresh KillSiteMemory in feeder's hearing range
    receives hunger reduction when feeder eats from a corpse."""
    from hadar.sim import (
        KillRecord,
        KillSiteMemory,
        REMOTE_PROVISION_NUTRITION,
    )
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=500))
    feeder = spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
    listener = spawn_creature(world, "wolf", Position(10, 5), initial_hunger=8000)
    # Listener needs fresh KillSiteMemory.
    world.components.setdefault(KillSiteMemory, {})[listener] = KillSiteMemory(
        records=(KillRecord(event_id=1, kill_tick=0, location=(5, 5), subject_kind="deer"),)
    )
    _make_corpse(world, 5, 5, biomass=2000)
    listener_hunger_before = world.get_component(listener, Hunger).value
    sched.step()
    listener_hunger_after = world.get_component(listener, Hunger).value
    assert listener_hunger_after == listener_hunger_before - REMOTE_PROVISION_NUTRITION
    pack_prov = [e for e in world.ledger if e.kind == "pack_provisioned"]
    assert len(pack_prov) == 1
    assert pack_prov[0].subjects == (listener,)


def test_d059_skips_listener_outside_hearing():
    """D059: listener outside feeder's hearing_radius gets no provision."""
    from hadar.sim import KillRecord, KillSiteMemory
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=500))
    feeder = spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
    # wolf hearing_radius=12; place listener at Chebyshev 13.
    listener = spawn_creature(world, "wolf", Position(18, 5), initial_hunger=8000)
    world.components.setdefault(KillSiteMemory, {})[listener] = KillSiteMemory(
        records=(KillRecord(event_id=1, kill_tick=0, location=(5, 5), subject_kind="deer"),)
    )
    _make_corpse(world, 5, 5, biomass=2000)
    listener_hunger_before = world.get_component(listener, Hunger).value
    sched.step()
    assert world.get_component(listener, Hunger).value == listener_hunger_before
    assert not [e for e in world.ledger if e.kind == "pack_provisioned"]


def test_d059_skips_listener_without_fresh_memory():
    """D059: listener without KillSiteMemory.records gets no provision."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=500))
    feeder = spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
    listener = spawn_creature(world, "wolf", Position(10, 5), initial_hunger=8000)
    # No KillSiteMemory at all.
    _make_corpse(world, 5, 5, biomass=2000)
    listener_hunger_before = world.get_component(listener, Hunger).value
    sched.step()
    assert world.get_component(listener, Hunger).value == listener_hunger_before


def test_d059_skips_solitary_species():
    """D059: solitary species does not provision peers."""
    from hadar.sim import KillRecord, KillSiteMemory
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=500))
    feeder = spawn_creature(world, "raven", Position(5, 5), initial_hunger=8000)
    listener = spawn_creature(world, "raven", Position(7, 5), initial_hunger=8000)
    world.components.setdefault(KillSiteMemory, {})[listener] = KillSiteMemory(
        records=(KillRecord(event_id=1, kill_tick=0, location=(5, 5), subject_kind="deer"),)
    )
    _make_corpse(world, 5, 5, biomass=2000)
    listener_hunger_before = world.get_component(listener, Hunger).value
    sched.step()
    # Raven CAN eat corpse (scavenger), but D059 sociality filter blocks provisioning.
    assert world.get_component(listener, Hunger).value == listener_hunger_before


def test_d059_caps_at_one_provision_per_listener_per_tick():
    """D059: when 2 wolves both eat at corpse same tick (pack-share), the
    remote listener receives only ONE provision, not two."""
    from hadar.sim import (
        KillRecord,
        KillSiteMemory,
        REMOTE_PROVISION_NUTRITION,
    )
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=500))
    f1 = spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
    f2 = spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
    listener = spawn_creature(world, "wolf", Position(10, 5), initial_hunger=8000)
    world.components.setdefault(KillSiteMemory, {})[listener] = KillSiteMemory(
        records=(KillRecord(event_id=1, kill_tick=0, location=(5, 5), subject_kind="deer"),)
    )
    _make_corpse(world, 5, 5, biomass=2000)
    listener_hunger_before = world.get_component(listener, Hunger).value
    sched.step()
    # Cap: one provision regardless of feeder count.
    assert world.get_component(listener, Hunger).value == \
        listener_hunger_before - REMOTE_PROVISION_NUTRITION
    pack_prov = [e for e in world.ledger if e.kind == "pack_provisioned"]
    assert len(pack_prov) == 1


def test_d055_only_carnivores_share():
    """D055: deer near a corpse don't pack-share — herbivore filter holds."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(EatingSystem(bite_size=200, eat_threshold=500))
    wolf = spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
    spawn_creature(world, "deer", Position(5, 5), initial_hunger=8000)
    _make_corpse(world, 5, 5, biomass=2000)
    sched.step()
    ate = [e for e in world.ledger if e.kind == "ate"]
    psc = [e for e in world.ledger if e.kind == "pack_share_consumed"]
    assert len(psc) == 0, "pack-share should not fire with only 1 carnivore"
    assert len(ate) == 1
    assert ate[0].actor == wolf
