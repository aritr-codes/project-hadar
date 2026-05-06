"""Empirical floor test: can ONE wolf kill+eat ONE deer per repro_feed_window?

Diagnostic for phase-2 smoke homogeneity (all 3 seeds wolf-extinct). Removes
pack dynamics and kill-site memory to isolate escape mechanic cost. If a lone
wolf cannot sustain itself across multiple seeds, escape costing is broken at
the floor and pack/memory effects are downstream noise.

Setup per seed:
  - flat 30x30 grid
  - 1 wolf, mature, hunger ~3500 (well below repro_hunger_max=room to act)
  - 8 deer scattered, mature, varied initial state
  - run repro_feed_window ticks (200 for wolf)
  - count: kills by wolf, eat events by wolf, final hunger, final fatigue,
    wolf alive at end?

Pass criteria (operational, not absolute): on >=2 of 3 seeds, wolf eats >=1
prey within window. Below that, escape mechanic is structurally fatal to
solo predators.
"""

from hadar import TickScheduler, World, generate_terrain, keyed_rng
from hadar.sim import (
    DEATH_KIND,
    AttackSystem,
    DecaySystem,
    DeathSystem,
    EatingSystem,
    FleeReactionSystem,
    Fatigue,
    ForageGrowthSystem,
    Hunger,
    MetabolismSystem,
    PerceptionSystem,
    Position,
    PredatorSystem,
    PursuitMovementSystem,
    SiteMarkDecaySystem,
    SPECIES_TEMPLATES,
    SpeciesId,
    Vitality,
    WanderSystem,
    spawn_creature,
    spawn_forage_patches,
)


def _build(seed: int):
    world = World(master_seed=seed)
    world.set_resource(generate_terrain(seed=seed, width=30, height=30))
    spawn_forage_patches(world, seed=seed)
    sched = TickScheduler(world)
    # Note: NO MemorySearchMovementSystem, NO KillSiteMemoryWriterSystem,
    # NO SpawnSystem. Isolating raw hunt cost.
    sched.register(PredatorSystem())
    sched.register(EatingSystem())
    sched.register(AttackSystem())
    sched.register(PursuitMovementSystem())
    sched.register(WanderSystem())
    sched.register(DeathSystem())
    sched.register(FleeReactionSystem())
    sched.register(MetabolismSystem())
    sched.register(ForageGrowthSystem())
    sched.register(DecaySystem())
    sched.register(SiteMarkDecaySystem())
    sched.register(PerceptionSystem())

    deer_traits = SPECIES_TEMPLATES["deer"]
    wolf_traits = SPECIES_TEMPLATES["wolf"]

    rng = keyed_rng(seed, "lonefloor.wolf", 0, 0)
    wolf = spawn_creature(
        world, "wolf", Position(15, 15),
        initial_hunger=3500,
        initial_vitality=9000,
        initial_age=wolf_traits.maturity_age,
    )

    for i in range(8):
        rng = keyed_rng(seed, "lonefloor.deer", 0, i)
        x = rng.randint(2, 27)
        y = rng.randint(2, 27)
        spawn_creature(
            world, "deer", Position(x, y),
            initial_hunger=rng.randint(1500, 4000),
            initial_vitality=rng.randint(8000, 10000),
            initial_age=deer_traits.maturity_age + rng.randint(0, 500),
        )
    return world, sched, wolf


def run(seed: int, *, verbose: bool = False):
    world, sched, wolf = _build(seed)
    wolf_traits = SPECIES_TEMPLATES["wolf"]
    window = wolf_traits.repro_feed_window  # 200
    initial_hunger = world.get_component(wolf, Hunger).value
    # Per-tick wolf state trace.
    trace = []
    death_tick = None
    for t in range(window):
        sched.step()
        h = world.get_component(wolf, Hunger)
        f = world.get_component(wolf, Fatigue)
        v = world.get_component(wolf, Vitality)
        trace.append((world.tick, h.value if h else None,
                      f.value if f else None, v.value if v else None))
        if v is None or v.value <= 0:
            if death_tick is None:
                death_tick = world.tick
            break
    deaths = [e for e in world.ledger if e.kind == DEATH_KIND]
    deer_kills_by_wolf = sum(
        1 for d in deaths
        if d.outcome_kind == "predation" and d.actor == wolf
    )
    wolf_eats = [
        e for e in world.ledger
        if e.kind == "ate" and e.actor == wolf
    ]
    def _pl(e):
        return dict(e.payload) if e.payload else {}
    total_nutrition = sum(_pl(e).get("nutrition_gained", 0) for e in wolf_eats)
    # First wolf-kill tick (if any).
    wolf_kill_events = [
        d for d in deaths
        if d.outcome_kind == "predation" and d.actor == wolf
    ]
    first_kill_tick = wolf_kill_events[0].tick if wolf_kill_events else None
    last_eat_tick = wolf_eats[-1].tick if wolf_eats else None
    # Pursuit cost summary: hunger drained directly per tick by metabolism =
    # metabolic_rate × ticks_run. Pursuit cost layered on top in PredatorSystem
    # (DEFAULT_PURSUIT_HUNGER_COST=20 per tick of active pursuit).
    ticks_run = trace[-1][0] - trace[0][0] if trace else 0
    metabolic_burn = wolf_traits.metabolic_rate * len(trace)
    wolf_alive = world.get_component(wolf, Vitality) is not None and \
        world.get_component(wolf, Vitality).value > 0
    if verbose:
        print(f"\n=== seed {seed} trace (every 10 ticks + key events) ===")
        eat_ticks = {e.tick for e in wolf_eats}
        kill_ticks = {d.tick for d in wolf_kill_events}
        for i, (tk, h, f, v) in enumerate(trace):
            mark = ""
            if tk in kill_ticks: mark += " KILL"
            if tk in eat_ticks: mark += " EAT"
            if i % 10 == 0 or mark or i == len(trace) - 1:
                print(f"  t={tk:4d} h={h:5d} f={f:5d} v={v:5d}{mark}")
    return {
        "seed": seed,
        "wolf_alive": wolf_alive,
        "kills_by_wolf": deer_kills_by_wolf,
        "wolf_eats": len(wolf_eats),
        "total_nutrition_gained": total_nutrition,
        "metabolic_burn": metabolic_burn,
        "ticks_run": len(trace),
        "first_kill_tick": first_kill_tick,
        "last_eat_tick": last_eat_tick,
        "death_tick": death_tick,
        "initial_hunger": initial_hunger,
    }


if __name__ == "__main__":
    print(f"{'seed':>6} {'kills':>6} {'eats':>5} {'nutr':>7} {'burn':>6} "
          f"{'kill@':>6} {'lastE@':>7} {'died@':>7} {'ticks':>6}")
    print("-" * 75)
    rows = []
    for seed in (2026, 2027, 2028):
        r = run(seed)
        rows.append(r)
        print(
            f"{r['seed']:>6} {r['kills_by_wolf']:>6} {r['wolf_eats']:>5} "
            f"{r['total_nutrition_gained']:>7} {r['metabolic_burn']:>6} "
            f"{str(r['first_kill_tick']):>6} {str(r['last_eat_tick']):>7} "
            f"{str(r['death_tick']):>7} {r['ticks_run']:>6}"
        )
    # Net energy ledger for seeds where wolf killed.
    print("\nEnergy ledger (only kill-success seeds):")
    for r in rows:
        if r["kills_by_wolf"] == 0:
            continue
        # net = nutrition_gained - metabolic_burn (pursuit cost extra, see below)
        net = r["total_nutrition_gained"] - r["metabolic_burn"]
        print(
            f"  seed {r['seed']}: nutrition={r['total_nutrition_gained']} "
            f"- metabolism={r['metabolic_burn']} = net {net:+d} hunger units "
            f"(over {r['ticks_run']} ticks; wolf died t={r['death_tick']})"
        )
    print("\nVerbose trace seed 2026:")
    run(2026, verbose=True)
