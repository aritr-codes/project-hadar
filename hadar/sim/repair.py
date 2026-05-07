"""D084 v1: in-place granary repair.

Lifts a ruined granary back to intact via a per-structure ``RepairProgress``
accumulator. Single-system, ``Phase.REACTION`` subpass-1 only. No off-site
work, no new resource kind, no Belief / Witness coupling, no causal walk
inclusion.

Locked surfaces (D084 v1.4):
- ``Structure.status`` enum unchanged: ``{"intact", "damaged", "ruined"}``.
- ``RepairProgress`` is the only in-progress marker.
- Granary capacity remains binary: ruined or in-progress ruined = 0;
  intact = full ``GranaryStorage.capacity``. Existing D068 helpers
  (``granaries_for_settlement`` / ``total_granary_capacity`` /
  ``effective_storage_protection``) deliver this purely off
  ``Structure.status`` — no change required.
- Same-tick burn -> repair-start under Policy A: CombatSystem self-gates
  ``subpass == 0`` (raid_system.py); RepairSystem self-gates
  ``subpass == 1`` here. Subpass-disjointness is the runtime discharge
  for the shared Structure / Stockpile write surface.
- Shape S1 drain-on-start: ``materials_invested = MATERIAL_COST_PER_
  INTEGRITY_TICK`` and ``accumulated_labor = 0`` at start tick.
  ``accumulated_labor=0`` at start IS the structural completion-timing
  guard — same-tick burn + start cannot complete regardless of labor.
- Completion eligibility branches on ``world.get_component(granary,
  RepairProgress) is None``, i.e. PRE-EXISTING progress at phase-start.
  Progress added in this same subpass-1 run cannot complete in the same
  run.
- Singleton enforced via ``isinstance()`` (catches subclasses) at
  registration through ``System.validate_registration``.
- ``consumes = frozenset()`` — no ledger deref.
"""

from dataclasses import dataclass, replace
from typing import Iterable

from ..command import (
    AddComponent,
    Command,
    EmitEvent,
    LinkedAction,
    RemoveComponent,
    UpdateComponent,
)
from ..errors import SystemContractError
from ..phase import Phase
from ..system import System, SystemContext

from .components import Age, Hunger, SpeciesTraits, Vitality
from .settlement import (
    GranaryStorage,
    PartOfSettlement,
    ResidentOf,
    Stockpile,
    Structure,
)
from .settlement_query import labor_force


# ---------------------------------------------------------------------------
# Locked constants (D084 v1, Appendix A)
# ---------------------------------------------------------------------------

LABOR_PER_WORKER_PER_TICK: int = 10
MATERIAL_COST_PER_INTEGRITY_TICK: int = 5
MIN_LABOR_FOR_REPAIR: int = 1
REPAIR_LAPSE_TICKS: int = 5
REPAIR_COMPLETION_THRESHOLD: int = 1000
GRANARY_RESTORED_INTEGRITY: int = 10000


# ---------------------------------------------------------------------------
# Component (D084 v1, Appendix C)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RepairProgress:
    """D084 v1: per-structure repair lifecycle accumulator.

    Lives on the Structure entity. ``AddComponent`` when ``RepairSystem``
    starts repair on a ruined granary in subpass 1; ``UpdateComponent`` each
    subsequent accrual tick; ``RemoveComponent`` atomically with the
    ``Structure.status`` flip to ``"intact"`` on completion (single
    ``LinkedAction``).

    Field set is locked at v1 — D084-O trigger fires on extension.
    """

    accumulated_labor: int       # 0..REPAIR_COMPLETION_THRESHOLD
    materials_invested: int      # cumulative Stockpile.quantity drained
    started_tick: int            # tick on which RepairProgress was added
    last_accrual_tick: int       # tick of most recent active accrual (lapse detection)


# ---------------------------------------------------------------------------
# Singleton guard (D084 v1, §5.5; mirrors D083 ``assert_singleton_testimony_system``)
# ---------------------------------------------------------------------------


def assert_singleton_repair_system(systems: Iterable["System"]) -> None:
    """Raise ``SystemContractError`` if more than one ``RepairSystem``
    instance (or subclass thereof) is in ``systems``.

    Uses ``isinstance()`` so subclasses cannot bypass via
    ``type(s) is RepairSystem`` equality. A future
    ``GranaryRepairSystem(RepairSystem)`` would still trip the guard.
    """
    count = sum(1 for s in systems if isinstance(s, RepairSystem))
    if count > 1:
        raise SystemContractError(
            f"At most one RepairSystem (or subclass) permitted; found {count}. "
            f"D084 singleton invariant: whole-component UpdateComponent(Structure) "
            f"writes would clobber if multiple instances ran in the same phase."
        )


# ---------------------------------------------------------------------------
# RepairSystem
# ---------------------------------------------------------------------------


class RepairSystem(System):
    """D084 v1: in-place granary repair.

    Phase: ``REACTION``, self-gated to ``ctx.subpass == 1``.
    Reads: D068/D072 structure substrate + D062 settlement substrate +
    D084 lifecycle + ``labor_force`` transitive component types
    (``ResidentOf`` / ``Vitality`` / ``Hunger`` / ``SpeciesTraits`` / ``Age``).
    Writes: ``Stockpile`` (drain), ``Structure`` (status flip on
    completion), ``RepairProgress`` (lifecycle).
    Emits: ``structure_repair_started`` (start tick),
    ``structure_repaired`` (completion tick).
    Consumes: nothing (no ledger deref).

    Two branches keyed off ``existing_progress = world.get_component(
    granary, RepairProgress)``:

    - ``None``  -> start branch. If ``stockpile.quantity >=
      MATERIAL_COST_PER_INTEGRITY_TICK`` AND ``len(labor_force) >=
      MIN_LABOR_FOR_REPAIR``, ``AddComponent(RepairProgress)`` with
      Shape S1 initial values + drain one tick of materials + emit
      ``structure_repair_started``. ``accumulated_labor=0`` at start IS
      the structural completion-timing guard.
    - non-``None`` -> accrue branch. If labor and material both
      available this tick, accrue ``LABOR_PER_WORKER_PER_TICK *
      labor_count`` and drain one ``MATERIAL_COST_PER_INTEGRITY_TICK``;
      complete (atomic ``UpdateComponent(Structure status=intact) +
      RemoveComponent(RepairProgress) + EmitEvent("structure_repaired")``)
      iff post-accrual ``accumulated_labor >= REPAIR_COMPLETION_
      THRESHOLD``. Otherwise neither labor nor material moved this tick;
      check lapse via ``ctx.tick - last_accrual_tick >= REPAIR_LAPSE_
      TICKS`` and ``RemoveComponent(RepairProgress)`` if elapsed.
    """

    phase = Phase.REACTION
    reads = frozenset({
        # D068/D072 structure substrate
        Structure,
        GranaryStorage,
        # D062 settlement substrate
        Stockpile,
        PartOfSettlement,
        # D084 lifecycle
        RepairProgress,
        # labor_force() transitive reads (v1.4 amendment v1.4-1)
        ResidentOf,        # via resident_population
        Vitality,          # via mouths_to_feed
        Hunger,            # via mouths_to_feed
        SpeciesTraits,     # via labor_force (maturity check)
        Age,               # via labor_force (maturity check)
    })
    writes = frozenset({Stockpile, Structure, RepairProgress})
    emits = frozenset({"structure_repair_started", "structure_repaired"})
    consumes = frozenset()  # NO ledger deref — D084-B trigger guard

    def validate_registration(self, existing_systems) -> None:
        """D084 singleton invariant: enforce at TickScheduler registration
        time. Without this guard, the scheduler would accept
        ``RepairSystem + RepairSystem``-subclass pairs and clobber
        whole-component ``UpdateComponent(Structure)`` writes.

        Mirrors D083 ``TestimonySystem.validate_registration``.
        """
        assert_singleton_repair_system([*existing_systems, self])

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        # Subpass self-gate. CombatSystem owns subpass 0; RepairSystem owns
        # subpass 1. REACTION subpass >= 2 returns [] so no
        # `reaction_cap_hit` is caused by repair.
        if ctx.subpass != 1:
            return []

        out: list[Command] = []
        world = ctx.world

        # Iterate ruined granaries directly. PartOfSettlement is in reads;
        # SettlementLifecycle deliberately is NOT (per v1.4 reads contract).
        # Site abandonment naturally cuts off repair via empty labor_force.
        ruined_granaries: list[tuple] = []
        for handle, struct in world.query(Structure):
            if struct.kind != "granary" or struct.status != "ruined":
                continue
            ruined_granaries.append((handle, struct))
        ruined_granaries.sort(key=lambda pair: (pair[0].id, pair[0].generation))

        # Cache per-site stockpile + labor_count + running stockpile remainder.
        # The remainder tracking is structurally redundant under D068 first-lock
        # (one-granary-per-settlement) but keeps the system correct if a future
        # site ever holds multiple ruined granaries.
        site_cache: dict = {}

        for granary, struct in ruined_granaries:
            part = world.get_component(granary, PartOfSettlement)
            if part is None:
                continue
            site = part.settlement

            granary_storage = world.get_component(granary, GranaryStorage)
            if granary_storage is None:
                continue

            cache = site_cache.get(site)
            if cache is None:
                sp_handle = None
                sp = None
                for h, p, stock in world.query(PartOfSettlement, Stockpile):
                    if p.settlement == site:
                        sp_handle = h
                        sp = stock
                        break
                if sp_handle is None or sp is None:
                    site_cache[site] = None
                    continue
                workers = labor_force(world, site)
                cache = {
                    "sp_handle": sp_handle,
                    "sp": sp,
                    "remaining": sp.quantity,
                    "labor_count": len(workers),
                }
                site_cache[site] = cache
            elif cache is None:
                continue

            sp_handle = cache["sp_handle"]
            sp = cache["sp"]
            sp_remaining = cache["remaining"]
            labor_count = cache["labor_count"]

            existing = world.get_component(granary, RepairProgress)

            if existing is None:
                # Start branch — Shape S1 drain-on-start, accumulated_labor=0.
                if (sp_remaining >= MATERIAL_COST_PER_INTEGRITY_TICK
                        and labor_count >= MIN_LABOR_FOR_REPAIR):
                    new_progress = RepairProgress(
                        accumulated_labor=0,
                        materials_invested=MATERIAL_COST_PER_INTEGRITY_TICK,
                        started_tick=ctx.tick,
                        last_accrual_tick=ctx.tick,
                    )
                    sp_remaining -= MATERIAL_COST_PER_INTEGRITY_TICK
                    cache["remaining"] = sp_remaining
                    out.append(LinkedAction(
                        event=EmitEvent(
                            kind="structure_repair_started",
                            actor=None,
                            subjects=(granary,),
                            payload={
                                "structure_id": granary.id,
                                "site_id": site.id,
                                "kind": struct.kind,
                                "started_tick": ctx.tick,
                                "initial_labor_count": labor_count,
                            },
                        ),
                        mutations=(
                            AddComponent(granary, new_progress),
                            UpdateComponent(
                                sp_handle,
                                replace(sp, quantity=sp_remaining),
                            ),
                        ),
                    ))
                # else: preconditions not met — no start this tick.
                continue

            # Accrue branch — pre-existing RepairProgress at phase-start.
            has_labor = labor_count >= MIN_LABOR_FOR_REPAIR
            has_material = sp_remaining >= MATERIAL_COST_PER_INTEGRITY_TICK
            if has_labor and has_material:
                new_labor = (
                    existing.accumulated_labor
                    + LABOR_PER_WORKER_PER_TICK * labor_count
                )
                new_materials = (
                    existing.materials_invested + MATERIAL_COST_PER_INTEGRITY_TICK
                )
                sp_remaining -= MATERIAL_COST_PER_INTEGRITY_TICK
                cache["remaining"] = sp_remaining

                if new_labor >= REPAIR_COMPLETION_THRESHOLD:
                    # Completion: atomic flip + remove + emit.
                    out.append(LinkedAction(
                        event=EmitEvent(
                            kind="structure_repaired",
                            actor=None,
                            subjects=(granary,),
                            payload={
                                "structure_id": granary.id,
                                "site_id": site.id,
                                "kind": struct.kind,
                                "started_tick": existing.started_tick,
                                "completed_tick": ctx.tick,
                                "total_labor_invested": new_labor,
                                "total_material_invested": new_materials,
                            },
                        ),
                        mutations=(
                            UpdateComponent(
                                granary,
                                Structure(
                                    kind=struct.kind,
                                    integrity=GRANARY_RESTORED_INTEGRITY,
                                    status="intact",
                                ),
                            ),
                            RemoveComponent(granary, RepairProgress),
                            UpdateComponent(
                                sp_handle,
                                replace(sp, quantity=sp_remaining),
                            ),
                        ),
                    ))
                else:
                    # Accrue, not yet complete. UpdateComponent RepairProgress
                    # + standalone Stockpile drain. Two separate commands
                    # (NOT a LinkedAction): repair accrual is non-emitting.
                    out.append(UpdateComponent(
                        granary,
                        RepairProgress(
                            accumulated_labor=new_labor,
                            materials_invested=new_materials,
                            started_tick=existing.started_tick,
                            last_accrual_tick=ctx.tick,
                        ),
                    ))
                    out.append(UpdateComponent(
                        sp_handle,
                        replace(sp, quantity=sp_remaining),
                    ))
            else:
                # No labor or no material this tick. Lapse check:
                # consecutive-zero ticks since last_accrual_tick. Start tick
                # counts as the first accrual tick (Shape S1), so a granary
                # that starts at T with zero labor since lapses at T+5.
                if ctx.tick - existing.last_accrual_tick >= REPAIR_LAPSE_TICKS:
                    out.append(RemoveComponent(granary, RepairProgress))
                # else: silent — no UpdateComponent / no Stockpile drain /
                # no last_accrual_tick refresh. Lapse counter advances.

        return out
