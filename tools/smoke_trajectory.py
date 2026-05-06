"""Phase-2 smoke trajectory diagnostic — one seed, every 25 ticks.

Tells us WHEN wolves go extinct in the smoke run. Wolf extinction shape:
  - "wolves die early, never replaced" → reproduction never fires
  - "wolves grow then crash" → over-reproduction + prey scarcity
  - "wolves attrition slowly" → marginal energy economy still negative
"""

import sys
sys.path.insert(0, ".")

from tests.test_phase2_smoke import _build, _count_by_species


def trajectory(seed: int, ticks: int = 1500, sample_every: int = 25):
    world, sched = _build(seed=seed)
    print(f"\n=== seed {seed} ===")
    print(f"{'tick':>6} {'deer':>5} {'wolf':>5} {'born':>5} {'died':>5} {'pred':>5} {'esc':>4} {'blk':>4} {'pkc':>4}")
    last_born = 0
    last_died = 0
    last_pred = 0
    last_esc = 0
    last_blk = 0
    last_pkc = 0
    for t in range(ticks):
        sched.step()
        if t == 0 or (t + 1) % sample_every == 0:
            counts = _count_by_species(world)
            born = sum(1 for e in world.ledger if e.kind == "born")
            died = sum(1 for e in world.ledger if e.kind == "died")
            pred_died = sum(
                1 for e in world.ledger
                if e.kind == "died" and e.outcome_kind == "predation"
            )
            esc = sum(1 for e in world.ledger if e.kind == "wounded" and e.outcome_kind == "escaped")
            blk = sum(1 for e in world.ledger if e.kind == "wounded" and e.outcome_kind == "escape_blocked")
            pkc = sum(1 for e in world.ledger if e.kind == "pack_share_consumed")
            db = born - last_born
            dd = died - last_died
            dp = pred_died - last_pred
            de = esc - last_esc
            dblk = blk - last_blk
            dpkc = pkc - last_pkc
            last_born, last_died, last_pred = born, died, pred_died
            last_esc, last_blk, last_pkc = esc, blk, pkc
            print(
                f"{world.tick:>6} {counts.get('deer', 0):>5} {counts.get('wolf', 0):>5} "
                f"+{db:<4d} +{dd:<4d} +{dp:<4d} +{de:<3d} +{dblk:<3d} +{dpkc:<3d}"
            )


if __name__ == "__main__":
    trajectory(2026)
    trajectory(2027)
