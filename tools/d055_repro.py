"""Minimal D055 reproduction: 2 wolves + corpse → check pack-share applies cleanly."""

from hadar import TickScheduler, World
from hadar.entity import EntityHandle
from hadar.sim import (
    AttackSystem,
    Corpse,
    DEFAULT_BITE_SIZE,
    DeathSystem,
    EatingSystem,
    Edible,
    Hunger,
    PACK_SHARE_RADIUS,
    Position,
    Predator,
    PredatorSystem,
    SpeciesId,
    SpeciesTraits,
    SPECIES_TEMPLATES,
    Vitality,
    spawn_creature,
)
from hadar.terrain import Tile, TerrainGrid


def _flat_grid(w: int, h: int) -> TerrainGrid:
    tiles = [
        Tile(humidity=5000, temperature=0, fertility=5000,
             terrain_hazard=0, elevation=0, traversable=True)
        for _ in range(w * h)
    ]
    return TerrainGrid(w, h, tiles)


def main():
    world = World(master_seed=1)
    world.set_resource(_flat_grid(20, 20))
    sched = TickScheduler(world)
    sched.register(EatingSystem())

    # Spawn corpse manually
    handle = world.entities.create()
    world.components.setdefault(Position, {})[handle] = Position(5, 5)
    world.components.setdefault(Corpse, {})[handle] = Corpse(
        former_entity=handle,  # placeholder
        decay=10000,
        species_label="deer",
        killed_at_tick=0,
    )
    world.components.setdefault(Edible, {})[handle] = Edible(
        biomass=2000,
        nutrition_per_biomass=10,
        edible_by=("scavenger", "carnivore"),
    )

    # Spawn many wolves co-located with corpse, hungry — exceed biomass capacity
    wolves = [
        spawn_creature(world, "wolf", Position(5, 5), initial_hunger=8000)
        for _ in range(15)
    ]
    print(f"Setup: corpse {handle}, {len(wolves)} wolves co-located")

    print(f"Before tick: corpse biomass = {world.get_component(handle, Edible).biomass}")
    sched.step()
    print("Tick 1 done.")
    eats = [e for e in world.ledger if e.kind == "ate"]
    psc = [e for e in world.ledger if e.kind == "pack_share_consumed"]
    print(f"  ate events: {len(eats)}; pack_share_consumed: {len(psc)}")
    for e in eats:
        print(f"    ate by {e.actor}, payload={dict(e.payload)}")
    for e in psc:
        print(f"    pack_share_consumed: payload={dict(e.payload)}")
    edible_after = world.get_component(handle, Edible)
    print(f"  corpse Edible after: {edible_after}")

    # Tick 2 — corpse should still have biomass (started 2000, 2 wolves × 200 = 400 consumed, 1600 remaining)
    print(f"Before tick 2: hungers = {world.get_component(w1, Hunger)}, {world.get_component(w2, Hunger)}")
    sched.step()
    eats2 = [e for e in world.ledger if e.kind == "ate" and e.tick == world.tick - 0]
    print(f"Tick 2 done. corpse Edible: {world.get_component(handle, Edible)}")


if __name__ == "__main__":
    main()
