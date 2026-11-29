from math import pi

import pytest
from conftest import make_bus
from test_rg2_export import read_rg2

from GridGenerator._rg2_schema import write_rg2
from GridGenerator.model import BusType, Grid, Line
from GridGenerator.rg2_export import export_grid_to_rg2


@pytest.mark.parametrize("kind", [BusType.PVMIN, BusType.PVMAX])
def test_rg2_reports_both_unsupported_limit_types_without_replacing_destination(tmp_path, kind):
    source = make_bus(1, 110, BusType.VD)
    generator = make_bus(17, 110, BusType.PV)
    generator.p_gen = 10
    generator.q_gen = generator.q_min if kind == BusType.PVMIN else generator.q_max
    grid = Grid([source, generator], [Line(source, generator, 1, 2, 0, 0, 1)])
    out = export_grid_to_rg2(grid, tmp_path / "existing.rg2")
    before = out.read_bytes()
    generator.type = kind

    with pytest.raises(ValueError) as error:
        export_grid_to_rg2(grid, out)
    assert kind.name in str(error.value)
    assert str(generator.id) in str(error.value)
    assert "unsupported as an input bus type" in str(error.value)
    assert out.read_bytes() == before
    assert list(tmp_path.iterdir()) == [out]
    tables, _ = read_rg2(out)
    assert tables["node"][1]["tip"] == 2


def test_rg2_schema_round_trip_keeps_signed_radian_node_values(tmp_path):
    path = tmp_path / "signed.rg2"
    rows = [{"ny": 10, "delta": pi / 6}, {"ny": 20, "delta": -pi / 3}]
    path.write_bytes(write_rg2(rows, []))
    tables, descriptors = read_rg2(path)
    stored = [row["delta"] for row in tables["node"]]
    scale = next(field["mash"] for field in descriptors["node"]["fields"] if field["name"] == "delta")
    assert stored == pytest.approx([pi / 6, -pi / 3])
    assert [radians * scale for radians in stored] == pytest.approx([30, -60])


def test_rg2_declares_degrees_for_both_radian_columns(tmp_path):
    source = make_bus(1, 110, BusType.VD)
    generator = make_bus(2, 110, BusType.PV)
    consumer = make_bus(3, 10, BusType.PQ)
    grid = Grid(
        [source, generator, consumer],
        [
            Line(source, generator, 1, 2, 0, 0, 1),
            Line(generator, consumer, 1, 2, 0, 0, 10 / 110),
        ],
    )
    out = export_grid_to_rg2(grid, tmp_path / "angles.RG2")
    tables, descriptors = read_rg2(out)
    assert [row["tip"] for row in tables["node"]] == [0, 2, 1]
    for table, column in (("node", "delta"), ("com_regim", "dd_max")):
        field = next(item for item in descriptors[table]["fields"] if item["name"] == column)
        assert field["unit"] == "град"
        assert field["mash"] == pytest.approx(180 / pi)
        assert (pi / 6) * field["mash"] == pytest.approx(30)

    assert [row["delta"] for row in tables["node"]] == [0, 0, 0]
    (settings,) = tables["com_regim"]
    assert settings["dd_max"] == pytest.approx(pi / 2, abs=2e-8)
    assert settings["dd_max"] * (180 / pi) == pytest.approx(90, abs=1e-6)
    # Мнимая часть коэффициента трансформации безразмерна.
    kti = next(item for item in descriptors["vetv"]["fields"] if item["name"] == "kti")
    assert kti["unit"] == "" and kti["mash"] == 1
