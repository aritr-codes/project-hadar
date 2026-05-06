"""StockpileDecaySystem unit tests (D064).

Decay is a bounding/hygiene mechanic, NOT the cause of collapse. Tests
verify the per-tick spoilage rate, the integer-floor behavior on small
piles, the empty-pile no-op, and that decay is determinism-respecting.
"""

from hadar import TickScheduler, World
from hadar.command import UpdateComponent
from hadar.phase import Phase
from hadar.system import SystemContext
from hadar.sim import (
    DEFAULT_STOCKPILE_DECAY_PER_THOUSAND,
    PartOfSettlement,
    Position,
    SettlementIdentity,
    SettlementLifecycle,
    SettlementStatus,
    Stockpile,
    StockpileDecaySystem,
    spawn_settlement,
)


def _world_with_stockpile(seed: int, qty: int) -> tuple[World, object]:
    """Build a minimal world with one settlement and a stockpile of `qty`.

    D068: this fixture deliberately spawns WITHOUT a granary so the bare
    decay-rate math (D064) is exercised. D068's protected/exposed split
    is tested separately in tests/test_d068_granary.py.
    """
    world = World(master_seed=seed)
    site, sp_handle = spawn_settlement(
        world,
        name="testville",
        position=Position(x=10, y=10),
        residents=(),
        initial_stockpile_biomass=qty,
        with_granary=False,
    )
    return world, sp_handle


def test_decay_reduces_quantity_by_per_thousand_rate():
    world, sp_handle = _world_with_stockpile(seed=1, qty=10000)
    sched = TickScheduler(world)
    sched.register(StockpileDecaySystem())  # default rate 5/1000 = 0.5%

    sched.step()

    sp = world.get_component(sp_handle, Stockpile)
    # 10000 * 5 / 1000 = 50 lost.
    assert sp.quantity == 9950, f"expected 9950 after one decay tick, got {sp.quantity}"


def test_decay_drains_to_integer_floor():
    """Aggressive decay drains to a small residue determined by integer math.

    With decay_per_thousand=500, the floor is `1000/500 = 2` — piles of
    quantity 1 lose `1*500//1000 = 0` per tick. So a 10-unit pile drains
    fast but settles at quantity=1, not zero. Real-world stockpiles never
    hit this regime (rationing depletes them first).
    """
    world, sp_handle = _world_with_stockpile(seed=2, qty=10)
    sched = TickScheduler(world)
    sched.register(StockpileDecaySystem(decay_per_thousand=500))

    for _ in range(20):
        sched.step()

    sp = world.get_component(sp_handle, Stockpile)
    assert sp.quantity <= 1, f"stockpile should drain near zero, got {sp.quantity}"


def test_decay_no_op_on_empty_pile():
    world, sp_handle = _world_with_stockpile(seed=3, qty=0)
    sched = TickScheduler(world)
    sched.register(StockpileDecaySystem())

    sched.step()

    sp = world.get_component(sp_handle, Stockpile)
    assert sp.quantity == 0


def test_decay_integer_floor_on_small_piles():
    """Piles below `1000 / decay_per_thousand` lose nothing per tick."""
    world, sp_handle = _world_with_stockpile(seed=4, qty=199)  # 199 * 5 / 1000 = 0
    sched = TickScheduler(world)
    sched.register(StockpileDecaySystem())  # default 5/1000

    sched.step()

    sp = world.get_component(sp_handle, Stockpile)
    assert sp.quantity == 199, "small pile should not decay below integer floor"


def test_decay_is_deterministic():
    """Same seed + same initial → same decay trajectory."""
    a, sp_a = _world_with_stockpile(seed=5, qty=50000)
    b, sp_b = _world_with_stockpile(seed=5, qty=50000)
    sched_a = TickScheduler(a)
    sched_b = TickScheduler(b)
    sched_a.register(StockpileDecaySystem())
    sched_b.register(StockpileDecaySystem())

    for _ in range(50):
        sched_a.step()
        sched_b.step()

    qty_a = a.get_component(sp_a, Stockpile).quantity
    qty_b = b.get_component(sp_b, Stockpile).quantity
    assert qty_a == qty_b, f"decay is non-deterministic: {qty_a} vs {qty_b}"


def test_decay_phase_is_bookkeeping():
    """D064 contract: decay runs in BOOKKEEPING (after ACTION-phase ration)."""
    sys = StockpileDecaySystem()
    assert sys.phase == Phase.BOOKKEEPING


def test_decay_default_rate_constant():
    """Sanity: the published default is 5 per thousand (0.5%/tick)."""
    assert DEFAULT_STOCKPILE_DECAY_PER_THOUSAND == 5
