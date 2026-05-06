"""Metabolism: hunger drift, fatigue recovery, starvation damage.

Phase: BOOKKEEPING. Runs once per tick at the end. Hunger increases by the
creature's `SpeciesTraits.metabolic_rate`; if hunger reaches max, vitality
decreases by `starvation_rate` per tick. Fatigue recovers slowly while moving
is handled by the movement system, not here.

Deaths from starvation are NOT processed here. This system only adjusts state.
DeathSystem in RESOLUTION (next tick) reads vitality<=0 and ends life.

D075 (starvation causal-chain lift): when starvation damage is being applied
AND no `PendingStarvationDeath` is currently attached, MetabolismSystem
emits a `hunger_critical` event AND attaches the bridge in one LinkedAction
(via `EventRef()` for source_event_id). On recovery (new hunger drops below
HUNGER_MAX) the bridge is removed. On re-crossing, a new event + bridge
attaches. Mirrors D072's `PendingFatalWound` cross-tick pattern with a
distinct component name — same shape, different cause, different downstream
filtering.
"""

from dataclasses import dataclass, replace
from typing import Iterable

from ..command import (
    AddComponent,
    Command,
    EmitEvent,
    EventRef,
    LinkedAction,
    RemoveComponent,
    UpdateComponent,
)
from ..phase import Phase
from ..system import System, SystemContext
from .components import (
    FATIGUE_MAX,
    HUNGER_MAX,
    VITAL_MAX,
    Fatigue,
    Hunger,
    SpeciesTraits,
    Vitality,
)

DEFAULT_FATIGUE_RECOVERY: int = 30
HUNGER_CRITICAL_KIND: str = "hunger_critical"


@dataclass(frozen=True, slots=True)
class PendingStarvationDeath:
    """Cross-tick causal-chain bridge for starvation-induced fatalities (D075).

    MetabolismSystem in BOOKKEEPING of tick T:
    - When starvation damage is being applied AND no bridge currently attached,
      emits `hunger_critical` event + AddComponent(handle, PendingStarvationDeath(
      source_event_id=EventRef(), crossed_at_tick=T)) in a single LinkedAction.

    Next-tick (or any later tick) RESOLUTION:
    - DeathSystem detects `Vitality.value <= 0`. If `PendingStarvationDeath` is
      present, reads `source_event_id` and populates
      `died.direct_causes = (source_event_id,)`. Same D034 chain shape as
      D072's PendingFatalWound, distinct cause label.

    Recovery semantics: when MetabolismSystem sees `new_hunger_value < HUNGER_MAX`
    AND the bridge is attached, the bridge is removed (RemoveComponent). On
    re-crossing, a fresh `hunger_critical` event + new bridge is attached.

    Distinct from D072's `PendingFatalWound` — the two are NOT unified. Combat
    mortality and metabolic mortality are distinct causes with distinct
    downstream filtering (witness, narrative, faction memory). Keep the
    PATTERN, NOT the COMPONENT (per session 2026-05-04 lock).

    Narrow bridge (D072 PASS 2 generalizable rule): only the two fields needed
    to thread the causal chain through tick boundaries plus narrative context.
    Wider hunger modelling (deficit severity, days-without-food, organ damage)
    is deferred to a future D-decision when consumers emerge.
    """
    source_event_id: int   # the `hunger_critical` event that started this watch
    crossed_at_tick: int   # tick the creature first started taking starvation damage


class MetabolismSystem(System):
    phase = Phase.BOOKKEEPING
    reads = frozenset({Vitality, Hunger, Fatigue, SpeciesTraits, PendingStarvationDeath})
    writes = frozenset({Vitality, Hunger, Fatigue, PendingStarvationDeath})
    emits = frozenset({HUNGER_CRITICAL_KIND})
    consumes = frozenset()

    def __init__(self, fatigue_recovery: int = DEFAULT_FATIGUE_RECOVERY) -> None:
        self.fatigue_recovery = fatigue_recovery

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []
        for handle, vitality, hunger, fatigue, traits in ctx.world.query(
            Vitality, Hunger, Fatigue, SpeciesTraits
        ):
            if vitality.value <= 0:
                continue
            new_hunger_value = min(HUNGER_MAX, hunger.value + traits.metabolic_rate)
            new_fatigue_value = max(0, fatigue.value - self.fatigue_recovery)

            new_vitality_value = vitality.value
            if new_hunger_value >= HUNGER_MAX:
                new_vitality_value = max(0, vitality.value - traits.starvation_rate)
                new_vitality_value = min(VITAL_MAX, new_vitality_value)

            if new_hunger_value != hunger.value:
                out.append(UpdateComponent(handle, replace(hunger, value=new_hunger_value)))
            if new_fatigue_value != fatigue.value:
                out.append(UpdateComponent(handle, replace(fatigue, value=new_fatigue_value)))
            if new_vitality_value != vitality.value:
                out.append(UpdateComponent(handle, replace(vitality, value=new_vitality_value)))

            # D075: starvation causal-chain bridge lifecycle.
            # D078: hunger_critical.direct_causes wired to most recent
            # rationing_failed event affecting this resident (ledger walker
            # pattern; second formal use after D072/D077). Empty fallback
            # preserved for hand-constructed test fixtures (backward compat).
            existing_bridge = ctx.world.get_component(handle, PendingStarvationDeath)
            if new_hunger_value >= HUNGER_MAX and existing_bridge is None:
                from .supply import (
                    _most_recent_rationing_failed_event_id_affecting_resident_since,
                )
                rationing_event_id = (
                    _most_recent_rationing_failed_event_id_affecting_resident_since(
                        ctx.world, handle, 0,
                    )
                )
                direct_causes = (
                    (rationing_event_id,) if rationing_event_id is not None else ()
                )
                # First-crossing OR spawn-at-max — emit + attach in one LinkedAction.
                out.append(
                    LinkedAction(
                        event=EmitEvent(
                            kind=HUNGER_CRITICAL_KIND,
                            actor=handle,
                            subjects=(handle,),
                            outcome_kind="starving",
                            direct_causes=direct_causes,
                        ),
                        mutations=(
                            AddComponent(
                                handle,
                                PendingStarvationDeath(
                                    source_event_id=EventRef(),
                                    crossed_at_tick=ctx.tick,
                                ),
                            ),
                        ),
                    )
                )
            elif new_hunger_value < HUNGER_MAX and existing_bridge is not None:
                out.append(RemoveComponent(handle, PendingStarvationDeath))
        return out
