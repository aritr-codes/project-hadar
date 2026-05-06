"""Same-tick causality: A kills B in RESOLUTION, C panics in REACTION, same tick.

This is the load-bearing test of D003 (multi-phase tick). If this fails, the
"two-phase tick is too coarse" critique from Codex was right and we have a
foundation hole.
"""

from dataclasses import dataclass, replace
from typing import Iterable

from hadar import (
    AddComponent,
    DestroyEntity,
    EmitEvent,
    LinkedAction,
    Phase,
    System,
    SystemContext,
    TickScheduler,
    UpdateComponent,
    World,
)
from hadar.command import Command, CreateEntity


@dataclass(frozen=True, slots=True)
class Predator:
    target_id: int  # entity slot id of intended victim


@dataclass(frozen=True, slots=True)
class Vitality:
    hp: int


@dataclass(frozen=True, slots=True)
class Panicker:
    """Marker: this entity flees if it witnesses any death this tick."""


@dataclass(frozen=True, slots=True)
class Fled:
    cause_event_id: int
    fled_on_tick: int


class Killer(System):
    """RESOLUTION: each predator kills its target this tick (one-shot)."""
    phase = Phase.RESOLUTION
    reads = frozenset({Predator, Vitality})
    writes = frozenset({Vitality})
    emits = frozenset({"death"})

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        out: list[Command] = []
        for predator_handle, predator in ctx.world.query(Predator):
            # Find target by slot id.
            for victim_handle, _vit in ctx.world.query(Vitality):
                if victim_handle.id == predator.target_id:
                    out.append(
                        LinkedAction(
                            event=EmitEvent(
                                kind="death",
                                actor=predator_handle,
                                subjects=(victim_handle,),
                                outcome_kind="killed",
                                payload={"reason": "predation"},
                            ),
                            mutations=(DestroyEntity(victim_handle),),
                        )
                    )
                    break
        return out


class PanicReaction(System):
    """REACTION: any Panicker that hasn't fled flees if a death occurred this tick.

    Reads ledger.by_tick(ctx.tick) — same-tick events committed in RESOLUTION
    must already be visible here.
    """
    phase = Phase.REACTION
    reads = frozenset({Panicker, Fled})
    writes = frozenset({Fled})
    emits = frozenset({"panicked"})
    consumes = frozenset({"death"})

    def run(self, ctx: SystemContext) -> Iterable[Command]:
        deaths = [e for e in ctx.world.ledger.by_tick(ctx.tick) if e.kind == "death"]
        if not deaths:
            return ()
        out: list[Command] = []
        for handle, _ in ctx.world.query(Panicker):
            if ctx.world.has_component(handle, Fled):
                continue
            cause_event = deaths[0].id
            out.append(
                LinkedAction(
                    event=EmitEvent(
                        kind="panicked",
                        actor=handle,
                        direct_causes=(cause_event,),
                        intent_ref=cause_event,
                    ),
                    mutations=(AddComponent(handle, Fled(cause_event_id=cause_event, fled_on_tick=ctx.tick)),),
                )
            )
        return out


def test_same_tick_kill_then_panic():
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(Killer())
    sched.register(PanicReaction())

    # Build cast: predator, victim, panicker witness.
    predator = world.entities.create()
    victim = world.entities.create()
    panicker = world.entities.create()

    # Hand-stage components (bypass scheduler for setup; this is fixture-level).
    world.components.setdefault(Predator, {})[predator] = Predator(target_id=victim.id)
    world.components.setdefault(Vitality, {})[victim] = Vitality(hp=10)
    world.components.setdefault(Panicker, {})[panicker] = Panicker()

    sched.step()

    # Tick advanced from 0 -> 1, so events live at tick=0.
    assert world.tick == 1
    assert not world.entities.is_alive(victim), "victim should be destroyed"
    assert world.has_component(panicker, Fled), "panicker should have fled"

    fled = world.get_component(panicker, Fled)
    assert fled.fled_on_tick == 0, "panic must occur on the same tick as the death"

    deaths = [e for e in world.ledger if e.kind == "death"]
    panics = [e for e in world.ledger if e.kind == "panicked"]
    assert len(deaths) == 1
    assert len(panics) == 1
    assert deaths[0].tick == 0
    assert panics[0].tick == 0
    assert panics[0].phase == Phase.REACTION
    assert deaths[0].phase == Phase.RESOLUTION
    # Causal link wired
    assert deaths[0].id in panics[0].direct_causes


def test_no_panic_without_witness_event():
    """If no death event, panickers do not flee. Sanity check on ledger filter."""
    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(PanicReaction())  # no Killer

    panicker = world.entities.create()
    world.components.setdefault(Panicker, {})[panicker] = Panicker()

    for _ in range(5):
        sched.step()

    assert not world.has_component(panicker, Fled)
    assert all(e.kind != "panicked" for e in world.ledger)


def test_reaction_does_not_cascade_unboundedly():
    """A reaction system that always emits should be capped at MAX_REACTION_SUBPASSES.

    Verifies the bounded-depth contract from D003. No assertion error means we
    completed the tick despite a system that would otherwise loop forever.
    """
    from hadar import MAX_REACTION_SUBPASSES

    @dataclass(frozen=True, slots=True)
    class Counter:
        n: int

    class AlwaysReact(System):
        phase = Phase.REACTION
        reads = frozenset({Counter})
        writes = frozenset({Counter})
        emits = frozenset({"react"})

        def run(self, ctx: SystemContext):
            out = []
            for handle, c in ctx.world.query(Counter):
                out.append(
                    LinkedAction(
                        event=EmitEvent(kind="react", actor=handle),
                        mutations=(UpdateComponent(handle, replace(c, n=c.n + 1)),),
                    )
                )
            return out

    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(AlwaysReact())
    e = world.entities.create()
    world.components.setdefault(Counter, {})[e] = Counter(n=0)

    sched.step()

    final = world.get_component(e, Counter)
    assert final.n == MAX_REACTION_SUBPASSES, (
        f"expected exactly {MAX_REACTION_SUBPASSES} sub-passes, got {final.n}"
    )


def test_reaction_cap_emits_audit_event():
    """D042: cap exhaustion emits a `reaction_cap_hit` ledger event.

    The event records final_subpass_count, last_emit_count, and by_system —
    enough for tests/tooling to detect runaway feedback loops without the
    scheduler raising in production.
    """
    from hadar import MAX_REACTION_SUBPASSES

    @dataclass(frozen=True, slots=True)
    class Counter:
        n: int

    class AlwaysReact(System):
        phase = Phase.REACTION
        reads = frozenset({Counter})
        writes = frozenset({Counter})
        emits = frozenset({"react"})

        def run(self, ctx: SystemContext):
            out = []
            for handle, c in ctx.world.query(Counter):
                out.append(
                    LinkedAction(
                        event=EmitEvent(kind="react", actor=handle),
                        mutations=(UpdateComponent(handle, replace(c, n=c.n + 1)),),
                    )
                )
            return out

    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(AlwaysReact())
    e = world.entities.create()
    world.components.setdefault(Counter, {})[e] = Counter(n=0)

    sched.step()

    cap_hits = [ev for ev in world.ledger if ev.kind == "reaction_cap_hit"]
    assert len(cap_hits) == 1, f"expected 1 reaction_cap_hit event, got {len(cap_hits)}"

    payload = dict(cap_hits[0].payload)
    assert payload["final_subpass_count"] == MAX_REACTION_SUBPASSES
    assert payload["last_emit_count"] >= 1
    assert any("AlwaysReact" in name for name in payload["by_system"])
    assert cap_hits[0].phase == Phase.REACTION


def test_no_cap_event_when_reactions_quiesce():
    """A reaction system that emits once then stops must NOT trigger cap-hit."""
    @dataclass(frozen=True, slots=True)
    class OneShot:
        fired: bool

    class FireOnce(System):
        phase = Phase.REACTION
        reads = frozenset({OneShot})
        writes = frozenset({OneShot})
        emits = frozenset({"once"})

        def run(self, ctx: SystemContext):
            out = []
            for handle, s in ctx.world.query(OneShot):
                if s.fired:
                    continue
                out.append(
                    LinkedAction(
                        event=EmitEvent(kind="once", actor=handle),
                        mutations=(UpdateComponent(handle, replace(s, fired=True)),),
                    )
                )
            return out

    world = World(master_seed=1)
    sched = TickScheduler(world)
    sched.register(FireOnce())
    e = world.entities.create()
    world.components.setdefault(OneShot, {})[e] = OneShot(fired=False)

    sched.step()

    cap_hits = [ev for ev in world.ledger if ev.kind == "reaction_cap_hit"]
    assert cap_hits == [], "quiescing reactions should not trigger cap-hit"
