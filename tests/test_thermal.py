from factory_test.tests.thermal import read_thermal_zones


def test_read_thermal_zones(tmp_path):
    zone = tmp_path / "thermal_zone0"
    zone.mkdir()
    (zone / "type").write_text("CPU-therm\n", encoding="utf-8")
    (zone / "temp").write_text("42500\n", encoding="utf-8")
    assert read_thermal_zones(tmp_path) == {"CPU-therm": 42.5}

