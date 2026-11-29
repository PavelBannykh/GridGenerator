import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pytest
from conftest import make_bus
from matplotlib.patches import FancyArrowPatch

from GridGenerator import GridProfile, VoltageLevelConfig, generate_grid
from GridGenerator.model import BranchKind, BusType, Grid, Line
from GridVisualization import draw_grid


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

    monkeypatch.setattr("GridVisualization.grid_visualizer._compute_layout", fail_if_called)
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
