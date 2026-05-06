"""Wolf death-cause classifier — identifies what's killing wolves despite
positive net energy. Per CLAUDE.md protocol: classify, then Codex.

Death causes (from death.py): predation | starved | wound.
We also separate by AGE (founders vs newborn cohort) to test the
'pups-die-before-maturity' hypothesis.
"""

import sys
sys.path.insert(0, ".")

from tests.test_phase2_smoke import _build, _run_with_log
from hadar.sim import Age, SpeciesTraits


def analyze(seed: int):
    world, sched = _build(seed=seed)
    log = _run_with_log(world, sched, ticks=1500)
    wolf_traits_maturity = 1440  # from templates.py

    # Track each wolf's birth tick (founder = -1, born event tick otherwise).
    wolf_birth_tick: dict = {}
    for ev in world.ledger:
        if ev.kind == "born":
            payload = dict(ev.payload) if ev.payload else {}
            offspring_id = payload.get("offspring_id")
            species = payload.get("species")
            if species == "wolf" and offspring_id:
                wolf_birth_tick[offspring_id] = ev.tick

    # Founders: spawned before tick 0; their entity handles are 1..N (deer first, then wolves).
    # Identify wolves who died — query died events.
    counts: dict = {
        "predation_founder": 0,
        "predation_pup": 0,
        "starved_founder": 0,
        "starved_pup": 0,
        "wound_founder": 0,
        "wound_pup": 0,
    }
    pup_lifespans: list = []
    founder_lifespans: list = []
    for ev in world.ledger:
        if ev.kind != "died":
            continue
        payload = dict(ev.payload) if ev.payload else {}
        if payload.get("species") != "wolf":
            continue
        cause = ev.outcome_kind  # predation / starved / wound
        # Look up wolf's birth via subjects[0]
        subject = ev.subjects[0] if ev.subjects else None
        if subject is None:
            continue
        sub_key = (subject.id, subject.generation)
        birth_tick = wolf_birth_tick.get(sub_key, None)
        is_founder = birth_tick is None
        lifespan = ev.tick if is_founder else (ev.tick - birth_tick)
        if is_founder:
            founder_lifespans.append(lifespan)
            counts[f"{cause}_founder"] += 1
        else:
            pup_lifespans.append(lifespan)
            counts[f"{cause}_pup"] += 1

    print(f"\n=== seed {seed} ===")
    print(f"  founder deaths: predation={counts['predation_founder']} "
          f"starved={counts['starved_founder']} wound={counts['wound_founder']}")
    print(f"  pup deaths    : predation={counts['predation_pup']} "
          f"starved={counts['starved_pup']} wound={counts['wound_pup']}")
    n_pup = sum(1 for k, v in counts.items() if k.endswith("_pup") for _ in range(v))
    n_pup_pre_maturity = sum(1 for ls in pup_lifespans if ls < wolf_traits_maturity)
    print(f"  pup count             : {len(pup_lifespans)} (pre-maturity: {n_pup_pre_maturity})")
    if pup_lifespans:
        avg_pup = sum(pup_lifespans) / len(pup_lifespans)
        print(f"  avg pup lifespan     : {avg_pup:.0f} ticks (maturity at {wolf_traits_maturity})")
    if founder_lifespans:
        avg_founder = sum(founder_lifespans) / len(founder_lifespans)
        print(f"  avg founder lifespan : {avg_founder:.0f} ticks")
    # Total wolf births
    wolf_births = sum(
        1 for ev in world.ledger
        if ev.kind == "born" and dict(ev.payload).get("species") == "wolf"
    )
    print(f"  wolf births total     : {wolf_births}")
    print(f"  wolf founder deaths   : {sum(v for k,v in counts.items() if k.endswith('_founder'))} / 12")
    print(f"  wolf pup deaths       : {sum(v for k,v in counts.items() if k.endswith('_pup'))} / {wolf_births}")


if __name__ == "__main__":
    for s in (2026, 2027, 2028):
        analyze(s)
