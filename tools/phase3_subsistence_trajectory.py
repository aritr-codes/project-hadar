"""Per-seed trajectory diagnostic for phase-3 subsistence entry.

Logs forage availability in the harvest radius and stockpile trajectory at
fixed intervals across all seeds. Used to read the calibration state when
the entry test fails to produce divergence.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hadar.sim import Edible, Forage, Position, Stockpile
from tests.test_phase3_subsistence_smoke import (
    _build,
    _grid_local_biomass_median,
    _local_biomass_within,
    SMOKE_SEEDS,
    SMOKE_TICKS,
)


def _local_forage_stats(world, site_pos: Position, radius: int) -> tuple[int, int, int]:
    """Returns (patch_count, total_biomass, total_max_biomass) within radius."""
    n = 0
    biomass = 0
    max_biomass = 0
    for _h, pos, forage, edible in world.query(Position, Forage, Edible):
        if abs(pos.x - site_pos.x) > radius or abs(pos.y - site_pos.y) > radius:
            continue
        n += 1
        biomass += edible.biomass
        max_biomass += forage.max_biomass
    return n, biomass, max_biomass


def main() -> None:
    log_every = 100
    for seed in SMOKE_SEEDS:
        world, sched, site = _build(seed=seed)
        site_pos = world.get_component(site, Position)
        n0, bio0, maxbio0 = _local_forage_stats(world, site_pos, radius=4)
        median = _grid_local_biomass_median(world, w=40, h=40, margin=4, radius=4)
        threshold = (median * 80) // 100
        print(f"\n=== seed {seed}  site=({site_pos.x},{site_pos.y}) ===")
        print(f"  grid_median_local={median}  threshold={threshold}  picked_local={bio0}  passes={bio0 < threshold}")
        print(f"  initial: patches={n0}  biomass={bio0}  max_biomass={maxbio0}  regen_capacity~{maxbio0//100}/tick")
        for t in range(SMOKE_TICKS):
            sched.step()
            if t % log_every == 0 or t == SMOKE_TICKS - 1:
                n, bio, maxbio = _local_forage_stats(world, site_pos, radius=4)
                stockpile_qty = 0
                for _h, sp in world.query(Stockpile):
                    stockpile_qty = sp.quantity
                    break
                print(
                    f"  t={world.tick:5d}  patches_with_food={sum(1 for _h, _p, _f, e in world.query(Position, Forage, Edible) if abs(_p.x-site_pos.x)<=4 and abs(_p.y-site_pos.y)<=4 and e.biomass>0):2d}  biomass={bio:5d}  stockpile={stockpile_qty}"
                )


if __name__ == "__main__":
    main()
