"""Kill-rate gap diagnosis: per-wolf nutrition vs metabolism over 1500 ticks.

Computes:
  - Total wolf-ticks alive across run
  - Total nutrition consumed by wolves (ate events on wolf actors, corpse only)
  - Total wolf metabolic burn (wolf-ticks × metabolic_rate=80)
  - Per-wolf avg nutrition vs avg metabolism
  - Kill-rate per wolf
"""

import sys
sys.path.insert(0, ".")

from tests.test_phase2_smoke import _build, _run_with_log
from hadar.sim import SpeciesId, SpeciesTraits, Vitality

WOLF_METABOLIC_RATE = 80  # per tick (templates.py)


def analyze(seed: int):
    world, sched = _build(seed=seed)
    log = _run_with_log(world, sched, ticks=1500)

    # Wolf-ticks alive: sample every tick from log (already sampled every 50)
    # — interpolate. Better: track via ledger born/died timestamps.
    born_events = [e for e in world.ledger if e.kind == "born"]
    died_events = [e for e in world.ledger if e.kind == "died"]
    # Identify wolf entities from initial spawns + born events.
    # spawn_creature doesn't emit an event so we must scan SpeciesId.
    # Final state: query all entities with SpeciesId.
    # For ticks-alive estimate, walk the sampled log.
    wolf_ticks = sum(1 for tick, counts in log for w in [counts.get("wolf", 0)] for _ in range(w))
    # Above: log entries are at every 50 ticks. Multiply by 50 for tick coverage.
    wolf_ticks = sum(counts.get("wolf", 0) * 50 for _t, counts in log)

    # Wolf "ate" events (corpse, since carnivore).
    wolf_ate = []
    for e in world.ledger:
        if e.kind != "ate":
            continue
        actor = e.actor
        sid = world.get_component(actor, SpeciesId)
        # If actor still alive, query SpeciesId. If dead, infer from payload (target_species not actor).
        # Defer to checking if actor was a wolf via initial spawn/born.
        # Simpler: check if any "ate" event has a wolf as actor by tracking actor's first-seen species.
        if sid is not None and sid.name == "wolf":
            wolf_ate.append(e)
    # Above only counts wolves currently alive. Use ledger born events to track wolf lineage.
    # Cheap approx: assume actor is wolf if payload target_species is "deer" (only carnivores eat deer).
    wolf_ate = [
        e for e in world.ledger
        if e.kind == "ate" and dict(e.payload).get("target_species") == "deer"
        and dict(e.payload).get("source_kind") == "corpse"
    ]
    total_nutrition = sum(dict(e.payload).get("nutrition_gained", 0) for e in wolf_ate)
    lethal_kills = sum(
        1 for e in world.ledger
        if e.kind == "wounded" and e.outcome_kind == "lethal"
    )
    pred_deaths = sum(
        1 for e in world.ledger
        if e.kind == "died" and e.outcome_kind == "predation"
    )

    metabolic_burn = wolf_ticks * WOLF_METABOLIC_RATE
    avg_wolves = wolf_ticks / 1500
    nutrition_per_wolf_tick = total_nutrition / max(1, wolf_ticks)
    deficit_per_wolf_tick = WOLF_METABOLIC_RATE - nutrition_per_wolf_tick
    kills_per_wolf = pred_deaths / max(1, avg_wolves)

    # Required kills to break even per wolf: 1500 ticks × 80 hunger / nutrition_per_kill_avg
    # If nutrition_per_kill = total_nutrition / pred_deaths
    if pred_deaths > 0:
        nutrition_per_kill = total_nutrition / pred_deaths
        # Per wolf: 1500 × 80 = 120000 metabolism
        # kills needed if wolf got ALL of one corpse: 120000 / nutrition_per_kill
        # but pack-share splits among ~avg_wolves at corpse, so wolf gets nutrition_per_kill / typical_pack_size
        # rough: wolf gets nutrition_per_wolf = total_nutrition / wolf_ticks_alive_avg
        # Actually simplest: wolves got total_nutrition / avg_wolves over the run
        nutrition_per_wolf = total_nutrition / max(1, avg_wolves)
        kills_eaten_per_wolf = nutrition_per_wolf / nutrition_per_kill
    else:
        nutrition_per_kill = 0
        kills_eaten_per_wolf = 0

    print(f"\n=== seed {seed} ===")
    print(f"  predation deaths      : {pred_deaths}")
    print(f"  lethal wounded events : {lethal_kills}")
    print(f"  wolf-ticks alive      : {wolf_ticks} (avg wolves {avg_wolves:.1f})")
    print(f"  wolf metabolic burn   : {metabolic_burn:,} hunger units")
    print(f"  total wolf nutrition  : {total_nutrition:,}")
    print(f"  net (nutr - metab)    : {total_nutrition - metabolic_burn:+,}")
    print(f"  nutrition per kill    : {nutrition_per_kill:,.0f}")
    print(f"  kills per avg wolf    : {kills_per_wolf:.1f}")
    print(f"  kills eaten per wolf  : {kills_eaten_per_wolf:.1f}")
    print(f"  required for survival : 1500 × 80 / {nutrition_per_kill:.0f} "
          f"= {1500*80 / max(1, nutrition_per_kill):.1f}")
    if pred_deaths > 0:
        gap = (1500*80 / nutrition_per_kill) / max(0.01, kills_eaten_per_wolf)
        print(f"  GAP                   : {gap:.2f}x (need {gap:.1f}x more eaten kills per wolf)")


if __name__ == "__main__":
    for s in (2026, 2027, 2028):
        analyze(s)
