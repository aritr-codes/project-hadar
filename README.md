# PROJECT HADAR

Living-world RPG simulation engine. Python ECS, deterministic, causal DAG ledger.

This is **not** a terminal toy or a roguelike prototype. It is the simulation
proving ground for a future painterly pixel-art RPG of unusual scope — a
contiguous, authored, morally dense world with deep-time simulation,
consequential narrative, and exploration that rewards observation rather than
UI guidance. The terminal renderer is temporary; the world model is the
destination.

> See `VISION.md` for the canonical north star. When implementation choices
> are unclear, `VISION.md` outranks convenience.

---

## Phase status

| Phase | Status | Exit criterion |
|---|---|---|
| 0 — Foundation | CLOSED | empty world + 2 stub systems → 1000 deterministic ticks. |
| 1 — Minimum living world | CLOSED | 239 tests; full ecology loop, witness substrate (D035). |
| 2 — Memory + generational ecology | CLOSED | ≥2 of 3 seeds produce distinct ecological regimes (D039). |
| 3 — Settlements + economy + raids | CLOSED 2026-05-03 | A settlement collapses from causes the developers did not script (D072). |
| 4 — Inter-settlement economy + observer-relative knowledge | IN FLIGHT | D076 MET via D079; D080/D081/D082 SHIPPED. |
| 5+ — Pixel-art renderer + player entry | DEFERRED | Player gate prerequisites pending. |

Phase 4 milestones shipped so far: D076 (exit criterion), D077 (emigration
causal lift), D078 (SupplyDependency v1), D079 (3 named seeds, 2/3 EMERGENT,
exit criterion MET), D080 (faction reputation v1), D081 (witness layer
expansion v1), D082 (Belief v1 / D036 v0).

---

## Architecture pillars (locked)

- **ECS** — entities + components + systems. No system owns entities. No
  system holds private world state.
- **Determinism** — same seed → same outcome, always. `test_determinism.py`
  is the first regression that matters.
- **Causal DAG ledger** — every event has actor, cause, location, material
  aftermath. Events form a DAG, not a flat log.
- **Separable layers** — simulation, rendering, narrative are decoupled.
- **Player not privileged** — modeled as an actor under the same rules as
  NPCs wherever feasible.
- **Tile-as-data** — tiles are passive geography; history at coordinates
  lives in coord-anchored entities.
- **Lore is world-state** — nothing is flavor text. If it can't be derived
  from or stored in world state, it doesn't exist yet.
- **Index, not mirror** — the Witness substrate (D035 / D081) indexes
  events; it never copies payload. Belief (D036 / D082) interprets; it
  never becomes objective truth.

---

## Repository layout

```
hadar/                  Core ECS + geographic substrate.
hadar/sim/              Simulation systems and creature/world components.
tools/                  CLI runners, harnesses, diagnostics.
tests/                  Test suite (default + slow tier).
data/raw/               Original CSV seeds (never modified).
data/seeds/             Processed JSON seeds.
world_building_ideas/   Source CSVs (pre-ingest reference data).
VISION.md               Canonical north star (read-only).
CLAUDE.md               Session operating context for Claude / agents.
DECISIONS.md            Append-only architectural decision log.
ROADMAP.md              Phase tracker.
HANDOFF.md              Session state. Rewritten each session end.
```

---

## Running

```bash
# Default tier (fast). ~1 minute warm cache.
.venv/Scripts/python -m pytest tests/

# Slow tier (phase-exit smokes — MANDATORY before declaring any phase exit).
.venv/Scripts/python -m pytest -m slow tests/

# Phase-4 exit-criterion harness (D079).
.venv/Scripts/python tools/run_phase4_exit_criterion.py
```

Test suite has an **8-minute hard ceiling** (CLAUDE.md). Default + slow
combined currently land well under it. See CLAUDE.md "Slow-Tier Smoke
Tests" for marker discipline.

---

## License

TBD.
