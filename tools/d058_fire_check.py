"""Verify D058 broadcast actually fires in smoke conditions."""

import sys
sys.path.insert(0, ".")

from tests.test_phase2_smoke import _build, _run_with_log
from hadar.sim import KillSiteMemory, SpeciesId


def analyze(seed: int):
    world, sched = _build(seed=seed)
    _run_with_log(world, sched, ticks=600)  # mid-run, founders still alive
    # Count KillRecords across all wolves
    total_records = 0
    n_wolves_with_memory = 0
    n_wolves = 0
    record_counts = []
    for handle, sid in world.query(SpeciesId):
        if sid.name != "wolf":
            continue
        n_wolves += 1
        mem = world.get_component(handle, KillSiteMemory)
        if mem is None or not mem.records:
            continue
        n_wolves_with_memory += 1
        total_records += len(mem.records)
        record_counts.append(len(mem.records))
    # Total kills (wolves + non-wolves)
    pred_kills = sum(
        1 for e in world.ledger
        if e.kind == "died" and e.outcome_kind == "predation"
    )
    print(f"seed {seed}: t<=600, {n_wolves} wolves alive, "
          f"{n_wolves_with_memory} have memory, total records={total_records}, "
          f"predation kills={pred_kills}")
    if pred_kills > 0:
        print(f"  records / kill ratio: {total_records / pred_kills:.2f}")
        print(f"  per-wolf record counts: {sorted(record_counts)}")


if __name__ == "__main__":
    for s in (2026, 2027, 2028):
        analyze(s)
