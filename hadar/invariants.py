"""Cross-system invariant assertions.

These are NOT assertions in the Python `assert` sense — they are explicit
post-tick guards that smoke fixtures call to surface entire CLASSES of bug
as failures the moment they happen, rather than as silent corruption that
manifests two phases later as unexpected world state.

Pattern: each invariant function takes the world (and optional kwargs)
and either returns silently (invariant holds) or raises AssertionError
with a rich diagnostic message naming creature/site handles, distances,
named-helper views, and a category label. The invariants live in a
dedicated module so smoke fixtures can opt in via a single import.

Generalizable rule (DECISIONS.md 2026-05-03): "invariant before component"
— when a future component's job is to make a class of bug into intentional
state, the invariant ships first. The component (e.g., DetachedFrom)
lands later, when a real consumer constrains its shape.

Current invariants:
- `assert_no_undetached_resident_off_site` (Gate-1, 2026-05-03)
"""

from typing import Iterable

from .entity import EntityHandle
from .world import World
from .sim.components import Position, Vitality
from .sim.settlement import DEFAULT_PRESENT_RADIUS, ResidentOf
from .sim.settlement_query import present_population, resident_population


EXEMPT_FROM_RATION_RADIUS: tuple[type, ...] = ()
"""Pre-Gate-1-full: empty tuple — no exemption components exist yet because
no off-site mechanic has shipped. Post-Gate-1-full: extends to
`(DetachedFrom, ...)` per the eventual D-decision when supply lines or
similar provide a real consumer for the off-site marker. Tests pass
test-local marker classes via the `exempt=` kwarg on the assertion
function to verify the exemption code path without xfail/skip."""


def assert_no_undetached_resident_off_site(
    world: World,
    *,
    radius: int = DEFAULT_PRESENT_RADIUS,
    exempt: Iterable[type] = EXEMPT_FROM_RATION_RADIUS,
) -> None:
    """Gate-1 invariant.

    For every creature with ResidentOf(site) AND Vitality.value > 0:
      - the creature MUST have Position
      - the site MUST have Position
      - chebyshev(creature.Position, site.Position) <= radius
        OR the creature carries an exempt marker component

    Pre-Gate-1-full state: `exempt=()` — strict "all living residents
    are within ration radius of their site." Post-Gate-1-full:
    `exempt=(DetachedFrom, ...)` per the future D-decision, with the
    exemption marker representing intentional off-site state (e.g.,
    a resident on a supply caravan).

    Tests can pass a test-local marker via `exempt=(MyTestMarker,)` to
    verify the exemption path without xfail or skipping.

    Failure modes surfaced as AssertionError with category labels:
      - "off_site_without_exemption": living resident outside ration
        radius and not carrying an exempt marker. STRONGHOLD-class bug
        — a system has moved a resident off-site without flagging it.
      - "missing_position_on_living_resident": living resident lacks
        Position component. Corrupted entity.
      - "missing_position_on_site": resident's settlement site lacks
        Position component. Corrupted entity.

    O(N) where N = total ResidentOf relation count. Sub-millisecond at
    current populations (16 residents per smoke fixture).
    """
    exempt_t = tuple(exempt)
    violations: list[tuple] = []

    # Single-component query yields (handle, residency_component) tuples.
    # Verified pattern: hadar/sim/raid_system.py:125, 297;
    # hadar/sim/settlement_query.py:76.
    for creature, residency in world.query(ResidentOf):
        # Skip creatures missing Vitality entirely (destroyed mid-tick;
        # registry will clean these up between phases).
        if not world.has_component(creature, Vitality):
            continue

        # Skip dead-but-not-yet-destroyed creatures: DeathSystem may have
        # written Vitality(value=0) but not yet committed DestroyEntity
        # in the same tick (single-authority pattern, D072 mortality
        # PASS 2). The invariant is about LIVING residents.
        vit = world.get_component(creature, Vitality)
        if vit.value <= 0:
            continue

        # Exemption check (post-Gate-1-full). Pre-Gate-1-full: exempt_t is ().
        if any(world.has_component(creature, t) for t in exempt_t):
            continue

        site = residency.settlement   # field is `.settlement`, NOT `.site`

        # Corrupted-entity checks: missing Position on a living
        # resident is a violation, not a silent skip.
        if not world.has_component(creature, Position):
            violations.append((
                creature, site, None, None, None,
                "missing_position_on_living_resident",
            ))
            continue
        if not world.has_component(site, Position):
            violations.append((
                creature, site, None, None, None,
                "missing_position_on_site",
            ))
            continue

        creature_pos = world.get_component(creature, Position)
        site_pos = world.get_component(site, Position)
        # chebyshev — inlined; no helper exists in codebase
        dist = max(
            abs(creature_pos.x - site_pos.x),
            abs(creature_pos.y - site_pos.y),
        )
        if dist > radius:
            violations.append((
                creature, site, dist, creature_pos, site_pos,
                "off_site_without_exemption",
            ))

    if violations:
        lines = ["Gate-1 invariant violated:"]
        for creature, site, dist, c_pos, s_pos, category in violations:
            if category == "off_site_without_exemption":
                lines.append(
                    f"  [off-site] creature={creature} at ({c_pos.x},{c_pos.y}) "
                    f"-> site={site} at ({s_pos.x},{s_pos.y}), "
                    f"chebyshev={dist} (>{radius})"
                )
                lines.append(
                    f"    site view: "
                    f"resident_population={len(resident_population(world, site))}, "
                    f"present_population="
                    f"{len(present_population(world, site, radius=radius))}"
                )
            elif category == "missing_position_on_living_resident":
                lines.append(
                    f"  [corrupted] living creature={creature} (ResidentOf) "
                    f"has NO Position component"
                )
            elif category == "missing_position_on_site":
                lines.append(
                    f"  [corrupted] site={site} (resident={creature}) "
                    f"has NO Position component"
                )
        raise AssertionError("\n".join(lines))
