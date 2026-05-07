"""System base class. Systems declare their data contract for audit and
future safe parallelization within a phase.

Each subclass must set:
  phase     — when in the tick this system runs
  reads     — component types it queries
  writes    — component types it mutates
  emits     — event kinds it emits
  consumes  — event kinds it reads from the ledger this tick

Run signature:  run(world, ctx) -> Iterable[Command]

Systems do NOT mutate world directly. They return commands; the phase commit
applies them. This is what keeps the phase contract honest.
"""

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Iterable

from .command import Command
from .errors import SystemContractError
from .phase import Phase

if TYPE_CHECKING:
    from .world import World


class SystemContext:
    """Read-only context passed to System.run.

    Holds the current tick, current phase, and references to the world's
    ledger and resources. Systems pull RNG via ctx.rng(scope, *keys) so they
    do not need to know the master seed.
    """
    __slots__ = ("world", "tick", "phase", "_subpass")

    def __init__(self, world: "World", tick: int, phase: Phase, subpass: int = 0):
        self.world = world
        self.tick = tick
        self.phase = phase
        self._subpass = subpass

    @property
    def subpass(self) -> int:
        return self._subpass

    def rng(self, scope: str, *keys):
        from .rng import keyed_rng
        return keyed_rng(self.world.master_seed, scope, self.tick, *keys)


class System(ABC):
    phase: Phase = Phase.BOOKKEEPING
    reads: frozenset[type] = frozenset()
    writes: frozenset[type] = frozenset()
    emits: frozenset[str] = frozenset()
    consumes: frozenset[str] = frozenset()

    name: str = ""  # set at registration if blank

    @abstractmethod
    def run(self, ctx: SystemContext) -> Iterable[Command]:
        """Read world state via ctx.world.query(...), return commands."""

    def validate_contract(self) -> None:
        if not isinstance(self.phase, Phase):
            raise SystemContractError(
                f"{type(self).__qualname__}.phase must be a Phase, got {type(self.phase)}"
            )
        for attr in ("reads", "writes", "emits", "consumes"):
            value = getattr(self, attr)
            if not isinstance(value, frozenset):
                raise SystemContractError(
                    f"{type(self).__qualname__}.{attr} must be a frozenset"
                )

    def validate_registration(self, existing_systems: Iterable["System"]) -> None:
        """Optional system-level registration hook. Default: no-op.

        Called by ``TickScheduler.register`` BEFORE the new system is added
        to the registry, with ``existing_systems`` being all currently-
        registered systems across all phases. Subclasses override this to
        enforce singleton invariants, mutual-exclusion rules, or any other
        cross-system registration constraint that cannot be expressed by
        the per-system contract fields (phase / reads / writes / emits /
        consumes).

        Raise ``SystemContractError`` to reject registration. Default
        implementation is a no-op so existing systems continue to register
        without changes (D083 amendment v3-3 — generic hook, not a
        per-domain carve-out in core).
        """
        return None
