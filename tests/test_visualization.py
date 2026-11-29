import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pytest
from conftest import make_bus
from matplotlib.patches import FancyArrowPatch

from GridGenerator import GridProfile, VoltageLevelConfig, generate_grid
from GridGenerator.model import BranchKind, BusType, Grid, Line
from GridVisualization import compute_layout, draw_grid, show_grid
from GridVisualization.grid_visualizer import network_plot_style


@pytest.mark.parametrize("layout", ["kamada_kawai", "spring", "spectral", "planar", "shell"])
def test_draw_grid_saves_png_with_all_bus_labels(tmp_path, layout):
    profile = GridProfile(voltage_levels=[VoltageLevelConfig(voltage_kv=110)])
    grid = generate_grid(6, profile, seed=42)
    fig, ax = draw_grid(grid, layout=layout, title="Test grid")
    try:
        assert ax.get_title() == "Test grid"
        assert len(ax.texts) == len(grid.bus_list)
        output = tmp_path / "grid.png"
        fig.savefig(output)
        assert output.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert output.stat().st_size > 1000
    finally:
        plt.close(fig)


def test_precomputed_positions_skip_layout(monkeypatch):
    profile = GridProfile(voltage_levels=[VoltageLevelConfig(voltage_kv=110)])
    grid = generate_grid(4, profile, seed=42)
    positions = {bus: (index % 2, index // 2) for index, bus in enumerate(grid.bus_list)}

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Layout should not be recomputed")

    monkeypatch.setattr("GridVisualization.grid_visualizer.compute_layout", fail_if_called)
    fig, ax = draw_grid(grid, pos=positions)
    try:
        assert [label.get_position() for label in ax.texts] == list(positions.values())
    finally:
        plt.close(fig)


def test_draw_grid_uses_explicit_transformer_style_at_unity_ratio():
    start = make_bus(1, 110.0, BusType.VD)
    end = make_bus(2, 110.0, BusType.PQ)
    ordinary = Line(start, end, 1, 2, 0, 0, 1 + 1e-12)
    transformer = Line(start, end, 3, 4, 0, 0, 1, kind=BranchKind.TRANSFORMER)
    grid = Grid([start, end], [ordinary, transformer])
    fig, ax = draw_grid(grid, pos={start: (0, 0), end: (1, 0)})
    try:
        styles = [patch.get_linestyle() for patch in ax.patches if isinstance(patch, FancyArrowPatch)]
        assert styles == ["-", "--"]
    finally:
        plt.close(fig)


def test_draw_grid_keeps_oppositely_oriented_parallel_curves_separate():
    start = make_bus(1, 110.0, BusType.VD)
    end = make_bus(2, 110.0, BusType.PQ)
    branches = [Line(start, end, 1, 2, 0, 0, 1), Line(end, start, 3, 4, 0, 0, 1)]
    fig, ax = draw_grid(Grid([start, end], branches), pos={start: (0, 0), end: (1, 0)})
    try:
        fig.canvas.draw()
        patches = [patch for patch in ax.patches if isinstance(patch, FancyArrowPatch)]
        assert len(patches) == 2
        control_heights = sorted(patch.get_path().vertices[1][1] for patch in patches)
        assert control_heights[0] < 0 < control_heights[1]
    finally:
        plt.close(fig)


def test_show_grid_uses_selected_layout_and_exposes_figure_to_backend(monkeypatch):
    grid = Grid([make_bus(1, 110.0, BusType.VD)], [])
    observed = []

    def capture_show():
        figure = plt.gcf()
        observed.append(figure)
        axes = figure.axes[0]
        assert axes.get_title() == "Проверка окна"
        assert [label.get_text() for label in axes.texts] == ["1 (110 кВ)"]
        assert axes.texts[0].get_fontsize() == 11

    monkeypatch.setattr(plt, "show", capture_show)
    try:
        assert show_grid(grid, layout="shell", title="Проверка окна", font_size=11) is None
        assert len(observed) == 1
    finally:
        for figure in observed:
            plt.close(figure)


def test_unknown_layout_lists_available_algorithms():
    grid = Grid([make_bus(1, 110.0, BusType.VD)], [])
    with pytest.raises(ValueError, match="Unknown layout 'unknown'") as error:
        compute_layout(grid.graph, layout="unknown")
    assert "kamada_kawai" in str(error.value)
    assert "shell" in str(error.value)


def test_fractional_voltage_labels_are_distinct_in_subfigure():
    first = make_bus(1, 0.38, BusType.PQ)
    second = make_bus(2, 0.4, BusType.PQ)
    grid = Grid([first, second], [])
    figure = plt.figure()
    try:
        axes = figure.subfigures().add_subplot(111)
        parent, drawn_axes = draw_grid(grid, ax=axes, pos={first: (0, 0), second: (1, 0)})
        assert (parent, drawn_axes) == (figure, axes)
        assert [label.get_text() for label in axes.texts] == ["1 (0.38 кВ)", "2 (0.4 кВ)"]
        assert [label.get_text() for label in axes.get_legend().get_texts()] == ["0.38 кВ", "0.4 кВ"]
    finally:
        plt.close(figure)


def test_axes_removed_from_figure_are_rejected():
    figure, axes = plt.subplots()
    try:
        axes.remove()
        with pytest.raises(ValueError, match="Axes must belong to a Matplotlib figure"):
            draw_grid(Grid([], []), ax=axes, pos={})
    finally:
        plt.close(figure)


def test_dense_grid_uses_smaller_markers_and_labels():
    ordinary = network_plot_style(60)
    compact = network_plot_style(61)
    assert compact["node_size"] < ordinary["node_size"]
    assert compact["font_size"] < ordinary["font_size"]
