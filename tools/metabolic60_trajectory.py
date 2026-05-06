"""Wolf trajectory across seeds with metabolic_rate=60.

Question: are wolves at tick 1500 sustained or fragile-end-state?
Logs (deer, wolf) every 50 ticks for each seed.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.test_phase2_smoke import _build, _run_with_log, SMOKE_SEEDS, SMOKE_TICKS


def main() -> None:
    for seed in SMOKE_SEEDS:
        world, sched = _build(seed=seed)
        log = _run_with_log(world, sched, ticks=SMOKE_TICKS)
        print(f"\n=== seed {seed} ===")
        for tick, counts in log:
            d = counts.get("deer", 0)
            w = counts.get("wolf", 0)
            print(f"  t={tick:5d}  deer={d:3d}  wolf={w:2d}")


if __name__ == "__main__":
    main()
