import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pytest

from GridGenerator import GridProfile, VoltageLevelConfig, generate_grid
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
