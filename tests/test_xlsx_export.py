import pytest
from conftest import snapshot

from GridGenerator import generate_grid, get_profile
from GridGenerator.model import Grid
from GridGenerator.xlsx_export import export_grid_xlsx

openpyxl = pytest.importorskip("openpyxl")


def test_xlsx_with_no_model_elements_keeps_both_header_tables(tmp_path):
    destination = tmp_path / "empty.xlsx"
    assert export_grid_xlsx(Grid([], []), destination) == destination
    workbook = openpyxl.load_workbook(destination)
    try:
        assert workbook.sheetnames == ["Узлы", "Ветви"]
        for name, first_header in (("Узлы", "№ узла"), ("Ветви", "№ ветви")):
            sheet = workbook[name]
            assert sheet.max_row == 1
            assert sheet.cell(1, 1).value == first_header
            assert sheet.auto_filter.ref == sheet.dimensions
    finally:
        workbook.close()


def test_export_preserves_all_parameters_parallel_branches_and_numeric_values(tmp_path):
    grid = generate_grid(24, get_profile("M1"), seed=42)
    grid.bus_list[0].g_sh = 1.23456789e-7
    grid.bus_list[0].b_sh = -2.34567891e-8
    original = snapshot(grid)
    output = tmp_path / "сеть с пробелами.xlsx"
    assert export_grid_xlsx(grid, output) == output
    workbook = openpyxl.load_workbook(output)
    try:
        assert workbook.sheetnames == ["Узлы", "Ветви"]
        buses, branches = workbook["Узлы"], workbook["Ветви"]
        assert buses.max_row == len(grid.bus_list) + 1
        assert branches.max_row == len(grid.line_list) + 1
        for row, bus in zip(buses.iter_rows(min_row=2), grid.bus_list, strict=True):
            values = [cell.value for cell in row]
            assert values[:2] == [bus.id, bus.type.name]
            assert values[2:] == pytest.approx(
                [
                    bus.u_nom,
                    bus.p_load,
                    bus.q_load,
                    bus.p_gen,
                    bus.q_gen,
                    bus.q_min,
                    bus.q_max,
                    bus.v_inst,
                    bus.g_sh,
                    bus.b_sh,
                ],
                rel=1e-14,
                abs=0,
            )
            assert all(cell.data_type == "n" for cell in row if cell.column != 2)
        for number, (row, line) in enumerate(zip(branches.iter_rows(min_row=2), grid.line_list, strict=True), 1):
            values = [cell.value for cell in row]
            assert values[:3] == [number, line.start_bus.id, line.end_bus.id]
            assert values[3] == ("Трансформатор" if line.is_transformer else "Линия")
            assert values[4:] == pytest.approx([line.r, line.x, line.g, line.b, line.kt], rel=1e-14, abs=0)
        assert len({(line.start_bus.id, line.end_bus.id) for line in grid.line_list}) < len(grid.line_list)
        assert buses.freeze_panes == "B2"
        assert branches.freeze_panes == "D2"
        assert buses.tables["Buses"].ref == f"A1:L{len(grid.bus_list) + 1}"
        assert branches.tables["Branches"].ref == f"A1:I{len(grid.line_list) + 1}"
        assert buses["K2"].number_format == "0.000000E+00"
    finally:
        workbook.close()
    assert original == snapshot(grid)


def test_failed_export_preserves_existing_file_and_removes_temporary_file(tmp_path, monkeypatch):
    grid = generate_grid(4, get_profile("simple_110"), seed=42)
    output = tmp_path / "network.xlsx"
    export_grid_xlsx(grid, output)
    before = output.read_bytes()

    def fail(self):
        self._archive.writestr("partial.xml", b"incomplete workbook")
        raise OSError("Disk full")

    monkeypatch.setattr(openpyxl.writer.excel.ExcelWriter, "write_data", fail)
    with pytest.raises(OSError, match="Disk full"):
        export_grid_xlsx(grid, output)
    assert output.read_bytes() == before
    assert list(tmp_path.iterdir()) == [output]


def test_export_rejects_non_xlsx_destination(tmp_path):
    grid = generate_grid(4, get_profile("simple_110"), seed=42)
    with pytest.raises(ValueError, match=r"\.xlsx"):
        export_grid_xlsx(grid, tmp_path / "network.csv")
    assert not list(tmp_path.iterdir())
