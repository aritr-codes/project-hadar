"""Ingest CSVs from data/raw/ -> seed JSON in data/seeds/.

Stub for phase 1. Real ingestion will:
- Read CSVs reference-only (Elden Ring + D&D in world_building_ideas/)
- Extract patterns/shapes (creature stat distributions, item categories,
  location archetypes) — NOT copy literal entries as canonical Hadar entities.
- D&D monsters reserved for possible starting-bestiary use; Elden Ring is
  inspiration only.

Do not implement until phase 1 is underway and we know what shapes the sim
actually consumes.
"""

from __future__ import annotations


def main() -> None:
    raise SystemExit(
        "tools/ingest.py is a phase-1 stub. Define the seed schema before implementing."
    )


if __name__ == "__main__":
    main()
