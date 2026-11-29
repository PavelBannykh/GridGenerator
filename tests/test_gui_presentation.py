from math import isfinite

from openpyxl import load_workbook
import pytest

from GridGenerator import generate_grid, get_profile
from GridGenerator.xlsx_export import export_grid_xlsx
from GridVisualization import LAYOUTS, compute_layout
from test_gui import app, generated_app, finish_generation, tk_root


def test_public_layout_registry_supports_multigraph_without_changing_source():
    grid = generate_grid(24, get_profile("M1"), seed=42)
    graph = grid.graph
    original_edges = tuple(graph.edges(keys=True))
    assert graph.is_multigraph()
    assert {"kamada_kawai", "spring", "spectral", "planar", "shell"} == set(LAYOUTS)
    positions = compute_layout(graph, layout="shell")
    assert set(positions) == set(grid.bus_list)
    assert all(len(point) == 2 and all(isfinite(value) for value in point) for point in positions.values())
    assert tuple(graph.edges(keys=True)) == original_edges
    with pytest.raises(ValueError, match="Unknown layout"):
        compute_layout(graph, layout="not-a-layout")


def test_actual_tk_legend_shows_only_present_levels_and_transformers(app):
    app.layout_var.set("По окружностям")
    app.profile_var.set("simple_110")
    app.generate()
    finish_generation(app)
    legend = app.figure.axes[0].get_legend()
    assert [text.get_text() for text in legend.get_texts()] == ["110 кВ"]

    app.profile_var.set("M1")
    app.generate()
    finish_generation(app)
    legend = app.figure.axes[0].get_legend()
    assert [text.get_text() for text in legend.get_texts()] == ["110 кВ", "220 кВ", "Трансформатор"]
    transformer_handle = legend.get_lines()[0]
    assert transformer_handle.is_dashed()


def test_tk_table_and_xlsx_keep_physical_order_orientation_and_formats(generated_app, tmp_path):
    app = generated_app
    grid = app.grid_model
    bus_rows = [app.bus_table.item(item, "values") for item in app.bus_table.get_children()]
    branch_rows = [app.line_table.item(item, "values") for item in app.line_table.get_children()]
    assert [int(row[0]) for row in bus_rows] == [bus.id for bus in grid.bus_list]
    assert [tuple(map(int, row[:3])) for row in branch_rows] == [
        (number, line.start_bus.id, line.end_bus.id) for number, line in enumerate(grid.line_list, 1)
    ]
    assert [row[3] for row in branch_rows] == [
        "Трансформатор" if line.is_transformer else "Линия" for line in grid.line_list
    ]
    for row, line in zip(branch_rows, grid.line_list, strict=True):
        assert row[4:] == tuple(
            format(value, spec)
            for value, spec in zip(
                (line.r, line.x, line.g, line.b, line.kt),
                (".5g", ".5g", ".5g", ".5g", ".6g"),
                strict=True,
            )
        )

    out = export_grid_xlsx(grid, tmp_path / "displayed.xlsx")
    workbook = load_workbook(out, read_only=True)
    try:
        branches = workbook["Ветви"]
        for gui_row, row, line in zip(branch_rows, branches.iter_rows(min_row=2), grid.line_list, strict=True):
            assert tuple(cell.value for cell in row[:4]) == (*map(int, gui_row[:3]), gui_row[3])
            assert [cell.value for cell in row[4:]] == pytest.approx([line.r, line.x, line.g, line.b, line.kt])
            assert [cell.number_format for cell in row[4:]] == [
                "0.000000",
                "0.000000",
                "0.000000E+00",
                "0.000000E+00",
                "0.000000000",
            ]
    finally:
        workbook.close()
