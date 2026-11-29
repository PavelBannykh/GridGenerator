import networkx as nx
import pytest

from GridGenerator import (
    GridProfile,
    TransformerConfig,
    VoltageLevelConfig,
    generate_grid,
    get_profile,
)


def _pair_branches(grid, hv_kv, lv_kv):
    return [line for line in grid.line_list if (line.start_bus.u_nom, line.end_bus.u_nom) == (hv_kv, lv_kv)]


@pytest.mark.parametrize("radial_overall", [False, True])
@pytest.mark.parametrize(
    ("fraction", "selected"),
    [
        (0.0, 1),
        (0.25, 2),
        (0.35, 4),
        (0.5, 5),
    ],
)
def test_fraction_selects_hv_buses_and_preserves_connectivity(radial_overall, fraction, selected):
    profile = GridProfile(
        voltage_levels=[
            VoltageLevelConfig(110, bus_fraction=0.3),
            VoltageLevelConfig(10, bus_fraction=0.7),
        ],
        transformers=[TransformerConfig(110, 10, fraction=fraction)],
        radial_overall=radial_overall,
    )

    grid = generate_grid(30, profile, seed=42)
    branches = _pair_branches(grid, 110, 10)

    assert sum(bus.u_nom == 110 for bus in grid.bus_list) == 10
    assert sum(bus.u_nom == 10 for bus in grid.bus_list) == 20
    assert len({branch.start_bus for branch in branches}) == len(branches) == selected
    assert nx.is_connected(grid.graph)
    if radial_overall:
        assert nx.is_tree(grid.graph)


@pytest.mark.parametrize("seed", [42, 1, 7])
@pytest.mark.parametrize(
    ("name", "hv", "lv", "total_hv", "selected"),
    [
        ("M2", 220, 110, 6, 5),
        ("M4", 500, 330, 9, 6),
        ("M5", 220, 110, 8, 4),
    ],
)
def test_catalog_selects_the_expected_number_of_hv_buses(name, hv, lv, total_hv, selected, seed):
    grid = generate_grid(24, get_profile(name), seed=seed)
    branches = _pair_branches(grid, hv, lv)

    assert sum(bus.u_nom == hv for bus in grid.bus_list) == total_hv
    assert len({branch.start_bus for branch in branches}) == selected
    assert len(branches) == 2 * selected


@pytest.mark.parametrize(("fraction", "selected"), [(0, 1), (0.25, 2), (0.5, 4), (1, 8)])
def test_m5_transformer_fraction_is_applied(fraction, selected):
    profile = get_profile("M5")
    profile.transformers[0].fraction = fraction
    grid = generate_grid(24, profile, seed=42)

    branches = _pair_branches(grid, 220, 110)
    assert len({branch.start_bus for branch in branches}) == selected
    assert len(branches) == 2 * selected


@pytest.mark.parametrize(
    ("radial_overall", "selected", "pair_count", "equipment_count"),
    [
        (False, 8, 16, 48),
        (True, 4, 4, 4),
    ],
)
def test_hv_buses_are_distinct_from_transformer_counts(radial_overall, selected, pair_count, equipment_count):
    profile = GridProfile(
        voltage_levels=[
            VoltageLevelConfig(110, bus_fraction=0.8),
            VoltageLevelConfig(10, bus_fraction=0.2),
        ],
        transformers=[
            TransformerConfig(110, 10, fraction=1, count_per_node=2, parallel_count=3),
        ],
        radial_overall=radial_overall,
    )

    grid = generate_grid(12, profile, seed=42)
    branches = _pair_branches(grid, 110, 10)

    assert sum(bus.u_nom == 110 for bus in grid.bus_list) == 8
    assert sum(bus.u_nom == 10 for bus in grid.bus_list) == 4
    assert len({branch.start_bus for branch in branches}) == selected
    assert len({(branch.start_bus, branch.end_bus) for branch in branches}) == pair_count
    assert len(branches) == equipment_count
