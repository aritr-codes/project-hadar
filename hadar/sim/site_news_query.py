"""D085 v1: SiteNewsLog query helper.

Authoritative spec: ``D085_SPEC_DRAFT.md`` v1.1.

Module-private to the place-axis layer: returns SiteNewsRecord tuples.
Callers wanting the underlying ledger event must dereference by event id
via the ledger surface, mirroring D082's deref-by-id discipline.
"""

from __future__ import annotations

from ..entity import EntityHandle
from .site_news import SiteNewsLog, SiteNewsRecord


def news_for_site(
    world,
    site: EntityHandle,
    *,
    since_tick: int | None = None,
    kind_filter: frozenset[str] | None = None,
) -> tuple[SiteNewsRecord, ...]:
    """Return the SiteNewsLog records for ``site``, optionally filtered.

    Parameters
    ----------
    world : World
        World handle.
    site : EntityHandle
        Site entity (must carry SettlementIdentity for v1).
    since_tick : int | None
        If set, returns only records with ``recorded_at_tick >= since_tick``.
    kind_filter : frozenset[str] | None
        If set, returns only records whose ``event_kind`` is in the filter.

    Returns
    -------
    tuple[SiteNewsRecord, ...]
        Records in storage order (oldest-first). Empty tuple if site has
        no SiteNewsLog or no records match.
    """
    log = world.get_component(site, SiteNewsLog)
    if log is None:
        return ()
    out = log.records
    if since_tick is not None:
        out = tuple(r for r in out if r.recorded_at_tick >= since_tick)
    if kind_filter is not None:
        out = tuple(r for r in out if r.event_kind in kind_filter)
    return out
