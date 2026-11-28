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
