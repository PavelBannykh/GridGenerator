from pathlib import Path

import pytest
from conftest import snapshot

from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from GridGenerator.model import Grid
from GridGenerator.pandapower_converter import grid_to_pandapower
from GridGenerator.pandapower_export import export_grid_pandapower

pp = pytest.importorskip("pandapower")
assert_frame_equal = pytest.importorskip("pandas").testing.assert_frame_equal


def test_native_json_round_trip_preserves_empty_tables(tmp_path):
    destination = tmp_path / "empty.json"
    assert export_grid_pandapower(Grid([], []), destination) == destination
    restored = pp.from_json(str(destination))
    for name in ("bus", "line", "trafo", "load", "gen", "sgen", "shunt", "ext_grid"):
        assert restored[name].empty


@pytest.mark.parametrize("profile", sorted(PROFILE_CATALOG))
def test_native_json_round_trip_preserves_network_and_source(tmp_path, profile):
    grid = generate_grid(24, get_profile(profile), seed=42)
    grid.bus_list[0].g_sh, grid.bus_list[0].b_sh = 1e-7, -2e-7
    original = snapshot(grid)
    expected, _ = grid_to_pandapower(grid)
    output = tmp_path / f"сеть {profile}.json"
    assert export_grid_pandapower(grid, output) == output
    loaded = pp.from_json(str(output))
    assert isinstance(loaded, pp.pandapowerNet)
    for table in ("bus", "line", "trafo", "load", "gen", "sgen", "ext_grid", "shunt"):
        # Пустые необязательные ячейки JSON может представить как NaN.
        actual_table = loaded[table].where(loaded[table].notna(), float("nan"))
        expected_table = expected[table].where(expected[table].notna(), float("nan"))
        assert_frame_equal(actual_table, expected_table, check_exact=False, rtol=1e-12, atol=1e-14)
    assert len(loaded.line) + len(loaded.trafo) == len(grid.line_list)
    assert not loaded.converged
    assert original == snapshot(grid)


def test_exported_json_can_be_loaded_and_solved(tmp_path):
    profile = get_profile("simple_110").scaled_powers(0.1)
    grid = generate_grid(24, profile, seed=42)
    output = export_grid_pandapower(grid, tmp_path / "network.json")
    loaded = pp.from_json(str(output))
    pp.runpp(loaded, max_iteration=100, tolerance_mva=1e-8, numba=False)
    assert loaded.converged
    assert loaded.res_bus.vm_pu.notna().all()
    assert (loaded.res_bus.vm_pu > 0).all()


def test_failed_json_write_preserves_destination_and_removes_partial_file(tmp_path, monkeypatch):
    grid = generate_grid(6, get_profile("simple_110"), seed=42)
    output = export_grid_pandapower(grid, tmp_path / "network.json")
    original = output.read_bytes()

    def fail(net, filename):
        Path(filename).write_text("incomplete", encoding="utf-8")
        raise OSError("Disk full")

    monkeypatch.setattr(pp, "to_json", fail)
    with pytest.raises(OSError, match="Disk full"):
        export_grid_pandapower(grid, output)
    assert output.read_bytes() == original
    assert list(tmp_path.iterdir()) == [output]


def test_export_requires_json_extension(tmp_path):
    grid = generate_grid(6, get_profile("simple_110"), seed=42)
    with pytest.raises(ValueError, match=r"\.json"):
        export_grid_pandapower(grid, tmp_path / "network.xlsx")
    assert not list(tmp_path.iterdir())
