"""Biome predicates and label derivation.

Predicates are pure functions of Tile traits. The label is for UI only —
content rules read predicates, not labels.
"""

from hadar import biome
from hadar.terrain import Tile


def make_tile(**overrides) -> Tile:
    base = dict(
        humidity=5000,
        temperature=0,
        fertility=5000,
        terrain_hazard=0,
        elevation=100,
        traversable=True,
    )
    base.update(overrides)
    return Tile(**base)


def test_temperature_predicates():
    cold = make_tile(temperature=-6000)
    hot = make_tile(temperature=8000)
    temperate = make_tile(temperature=0)
    assert biome.is_cold(cold)
    assert biome.is_hot(hot)
    assert biome.is_temperate(temperate)
    assert not biome.is_hot(cold)
    assert not biome.is_cold(hot)


def test_humidity_predicates():
    arid = make_tile(humidity=500)
    humid = make_tile(humidity=8000)
    assert biome.is_arid(arid)
    assert biome.is_humid(humid)


def test_fertility_predicates():
    barren = make_tile(fertility=1000)
    fertile = make_tile(fertility=8000)
    assert biome.is_barren(barren)
    assert biome.is_fertile(fertile)


def test_hazard_predicate():
    safe = make_tile(terrain_hazard=100)
    risky = make_tile(terrain_hazard=8000)
    assert not biome.is_hazardous(safe)
    assert biome.is_hazardous(risky)


def test_compound_biome_predicates():
    tundra = make_tile(temperature=-7000, humidity=1000, fertility=500)
    desert = make_tile(temperature=8000, humidity=500, fertility=200)
    jungle = make_tile(temperature=8000, humidity=9000, fertility=8500)
    forest = make_tile(temperature=2000, humidity=5500, fertility=7500)
    plain = make_tile(temperature=1000, humidity=4000, fertility=4000)
    assert biome.is_tundra(tundra)
    assert biome.is_desert(desert)
    assert biome.is_jungle(jungle)
    assert biome.is_forest(forest)
    assert biome.is_plain(plain)


def test_arable_requires_temperate_humid_fertile_safe():
    good = make_tile(temperature=1000, humidity=5000, fertility=5000, terrain_hazard=200)
    too_cold = make_tile(temperature=-6000, humidity=5000, fertility=5000)
    too_dry = make_tile(temperature=1000, humidity=500, fertility=5000)
    too_hazardous = make_tile(temperature=1000, humidity=5000, fertility=5000, terrain_hazard=8000)
    assert biome.is_arable(good)
    assert not biome.is_arable(too_cold)
    assert not biome.is_arable(too_dry)
    assert not biome.is_arable(too_hazardous)


def test_arctic_predator_support():
    cold_safe = make_tile(temperature=-7000, terrain_hazard=200)
    cold_lethal = make_tile(temperature=-7000, terrain_hazard=9000)
    warm = make_tile(temperature=2000, terrain_hazard=200)
    assert biome.supports_arctic_predator(cold_safe)
    assert not biome.supports_arctic_predator(cold_lethal)
    assert not biome.supports_arctic_predator(warm)


def test_biome_label_returns_strings():
    samples = [
        make_tile(temperature=-7000, humidity=1000, fertility=500),
        make_tile(temperature=8000, humidity=500, fertility=200),
        make_tile(temperature=8000, humidity=9000, fertility=8500),
        make_tile(temperature=2000, humidity=5500, fertility=7500),
        make_tile(temperature=1000, humidity=4000, fertility=4000),
        make_tile(terrain_hazard=9000),
        make_tile(temperature=-7000, terrain_hazard=9000),
        make_tile(temperature=8000, terrain_hazard=9000),
    ]
    for t in samples:
        label = biome.biome_label(t)
        assert isinstance(label, str)
        assert label  # non-empty


def test_hazardous_overrides_band_specific_label():
    volcanic = make_tile(temperature=8000, terrain_hazard=9000)
    glacier = make_tile(temperature=-7000, terrain_hazard=9000)
    assert biome.biome_label(volcanic) == "volcanic"
    assert biome.biome_label(glacier) == "glacier"
