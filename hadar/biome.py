"""Named predicates over Tile traits. UI labels are derived; never persisted to lore.

Per D012:
- Predicates compose. Add new ones at any granularity; do not pile every threshold
  into a single "biome" enum.
- biome_label is for UI/narrative output ONLY. If a piece of generated text refers
  to "the tundra", the phrase is captured at the time of mention; do not re-derive
  the label for durable lore.

Add new predicates here as content rules need them. Keep them pure: trait dict
in, bool out. No world references.
"""

from .terrain import Tile

# Threshold tunables. Centralized so balance changes touch one file.
COLD_BAND: int = -3000  # below this is cold
HOT_BAND: int = 5000  # above this is hot
ARID_BAND: int = 2500
HUMID_BAND: int = 7000
FERTILE_BAND: int = 6000
INFERTILE_BAND: int = 2500
HAZARDOUS_BAND: int = 5000


def is_cold(t: Tile) -> bool:
    return t.temperature < COLD_BAND


def is_hot(t: Tile) -> bool:
    return t.temperature > HOT_BAND


def is_temperate(t: Tile) -> bool:
    return COLD_BAND <= t.temperature <= HOT_BAND


def is_arid(t: Tile) -> bool:
    return t.humidity < ARID_BAND


def is_humid(t: Tile) -> bool:
    return t.humidity > HUMID_BAND


def is_fertile(t: Tile) -> bool:
    return t.fertility > FERTILE_BAND


def is_barren(t: Tile) -> bool:
    return t.fertility < INFERTILE_BAND


def is_hazardous(t: Tile) -> bool:
    return t.terrain_hazard > HAZARDOUS_BAND


def is_tundra(t: Tile) -> bool:
    return is_cold(t) and is_arid(t)


def is_taiga(t: Tile) -> bool:
    return is_cold(t) and not is_arid(t)


def is_desert(t: Tile) -> bool:
    return is_hot(t) and is_arid(t)


def is_jungle(t: Tile) -> bool:
    return is_hot(t) and is_humid(t)


def is_marsh(t: Tile) -> bool:
    return is_temperate(t) and is_humid(t) and is_fertile(t)


def is_forest(t: Tile) -> bool:
    return is_temperate(t) and not is_arid(t) and is_fertile(t)


def is_plain(t: Tile) -> bool:
    return is_temperate(t) and not is_humid(t) and not is_barren(t)


def is_arable(t: Tile) -> bool:
    """Grows enough food to support agriculture. Used by future settlement systems."""
    return is_temperate(t) and t.humidity >= ARID_BAND and t.fertility >= INFERTILE_BAND and not is_hazardous(t)


def supports_arctic_predator(t: Tile) -> bool:
    return is_cold(t) and not is_hazardous(t)


def supports_grazing_herd(t: Tile) -> bool:
    return is_plain(t) or (is_temperate(t) and t.fertility >= INFERTILE_BAND)


def biome_label(t: Tile) -> str:
    """Human-readable label for UI/narrative output ONLY.

    Order matters: more specific predicates win. Hazardous overrides bands when
    extreme.
    """
    if is_hazardous(t):
        if is_hot(t):
            return "volcanic"
        if is_cold(t):
            return "glacier"
        return "badlands"
    if is_jungle(t):
        return "jungle"
    if is_desert(t):
        return "desert"
    if is_tundra(t):
        return "tundra"
    if is_taiga(t):
        return "taiga"
    if is_marsh(t):
        return "marsh"
    if is_forest(t):
        return "forest"
    if is_plain(t):
        return "plain"
    if is_barren(t):
        return "wasteland"
    return "wilderness"
