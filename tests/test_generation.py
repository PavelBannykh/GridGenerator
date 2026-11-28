import json
import math
from pathlib import Path

import networkx as nx
import pytest

from conftest import SNAPSHOT_FORMAT, snapshot, snapshot_sha256
from GridGenerator import PROFILE_CATALOG, GridProfile, generate_grid, get_profile
from GridGenerator.model import Bus, BusType, Grid, Line


BASELINE = json.loads(
    (Path(__file__).parent / "baselines" / "grid_sha256.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("profile_name", sorted(PROFILE_CATALOG))
def test_profiles_produce_connected_electrical_grids(profile_name):
    profile = get_profile(profile_name)
    grid = generate_grid(24, profile, seed=42)

    assert isinstance(grid, Grid)
    assert len(grid.bus_list) == 24
    assert len({bus.id for bus in grid.bus_list}) == 24
    assert nx.is_connected(grid.graph)
    assert {bus.u_nom for bus in grid.bus_list} == {
        level.voltage_kv for level in profile.voltage_levels
    }
    assert sum(bus.type is BusType.VD for bus in grid.bus_list) == 1
    for bus in grid.bus_list:
        assert isinstance(bus, Bus)
        assert math.isfinite(bus.p_load)
        assert math.isfinite(bus.q_load)
    for line in grid.line_list:
        assert isinstance(line, Line)
        assert line.start_bus in grid.bus_list
        assert line.end_bus in grid.bus_list
        assert line.start_bus is not line.end_bus
        assert line.r > 0
        assert line.x > 0
        assert line.kt > 0
        assert line in grid.connected_lines(line.start_bus)
        assert line in grid.connected_lines(line.end_bus)
    if profile.radial_overall:
        assert nx.is_tree(grid.graph)


@pytest.mark.parametrize("profile_name", sorted(PROFILE_CATALOG))
def test_seed_reproduces_control_grid(profile_name):
    assert BASELINE["format"] == SNAPSHOT_FORMAT
    count, seed = BASELINE["bus_count"], BASELINE["seed"]
    first = snapshot(generate_grid(count, get_profile(profile_name), seed=seed))
    second = snapshot(generate_grid(count, get_profile(profile_name), seed=seed))
    assert first == second
    assert snapshot_sha256(first) == BASELINE["sha256"][profile_name], (
        "If this change is intentional, record the reason and update the control snapshot."
    )


def test_profiles_are_independent_instances():
    profile = get_profile("M1")
    profile.voltage_levels[0].voltage_kv = -1
    assert get_profile("M1").voltage_levels[0].voltage_kv > 0


def test_empty_profile_is_rejected():
    with pytest.raises(ValueError, match="at least one voltage level"):
        generate_grid(10, GridProfile())


def test_too_few_buses_are_rejected():
    with pytest.raises(ValueError, match="Total bus count"):
        generate_grid(1, get_profile("M1"))


def test_unknown_profile_is_rejected():
    with pytest.raises(KeyError, match="Unknown profile"):
        get_profile("missing")
