import json
import math
import random
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations, pairwise
from pathlib import Path
from threading import Barrier

import networkx as nx
import pytest
from conftest import SNAPSHOT_FORMAT, snapshot, snapshot_sha256

from GridGenerator import PROFILE_CATALOG, GridProfile, generate_grid, get_profile, grid_generator
from GridGenerator.grid_profile import ProfileValidationError
from GridGenerator.model import Bus, BusType, Grid, Line

BASELINE = json.loads(
    (Path(__file__).parent / "baselines" / "current" / "grid_sha256.json").read_text(encoding="utf-8")
)


def voltage_subsets():
    for name in sorted(PROFILE_CATALOG):
        voltages = tuple(level.voltage_kv for level in get_profile(name).voltage_levels)
        for size in range(1, len(voltages)):
            for selected in combinations(voltages, size):
                yield pytest.param(name, selected, id=f"{name}-{'-'.join(map(str, selected))}")


@pytest.mark.parametrize("profile_name", sorted(PROFILE_CATALOG))
def test_profiles_produce_connected_electrical_grids(profile_name):
    profile = get_profile(profile_name)
    grid = generate_grid(24, profile, seed=42)

    assert isinstance(grid, Grid)
    assert len(grid.bus_list) == 24
    assert len({bus.id for bus in grid.bus_list}) == 24
    assert nx.is_connected(grid.graph)
    assert {bus.u_nom for bus in grid.bus_list} == {level.voltage_kv for level in profile.voltage_levels}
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


@pytest.mark.parametrize(("profile_name", "selected"), list(voltage_subsets()))
def test_voltage_subsets_produce_connected_grids(profile_name, selected):
    original = get_profile(profile_name)
    profile = get_profile(profile_name, voltage_classes=reversed(selected))
    grid = generate_grid(24, profile, seed=42)

    assert tuple(level.voltage_kv for level in profile.voltage_levels) == selected
    assert len(grid.bus_list) == 24
    assert {bus.u_nom for bus in grid.bus_list} == set(selected)
    assert nx.is_connected(grid.graph)
    [slack] = [bus for bus in grid.bus_list if bus.type is BusType.VD]
    expected_slack = original.slack_voltage_kv if original.slack_voltage_kv in selected else max(selected)
    assert slack.u_nom == expected_slack
    transformer_pairs = {(line.start_bus.u_nom, line.end_bus.u_nom) for line in grid.line_list if line.is_transformer}
    assert transformer_pairs == set(pairwise(selected))
    assert get_profile(profile_name) == original


@pytest.mark.parametrize("selected", [(), (220, 750), (float("nan"),), (True,)])
def test_invalid_voltage_subset_is_rejected(selected):
    with pytest.raises(ProfileValidationError) as error:
        get_profile("M1", voltage_classes=selected)
    assert "voltage_classes" in dict(error.value.errors)


@pytest.mark.parametrize("profile_name", sorted(PROFILE_CATALOG))
def test_seed_reproduces_control_grid(profile_name):
    assert BASELINE["format"] == SNAPSHOT_FORMAT
    count, seed = BASELINE["bus_count"], BASELINE["seed"]
    first = snapshot(generate_grid(count, get_profile(profile_name), seed=seed))
    profile = get_profile(profile_name)
    voltages = tuple(level.voltage_kv for level in reversed(profile.voltage_levels))
    selected = get_profile(profile_name, voltage_classes=(*voltages, voltages[0]))
    assert selected == profile
    second = snapshot(generate_grid(count, selected, seed=seed))
    assert first == second
    assert snapshot_sha256(first) == BASELINE["sha256"][profile_name], (
        "If this change is intentional, record the reason and update the control snapshot."
    )


@pytest.mark.parametrize("seed", [42, None])
def test_generate_grid_preserves_module_random_state(seed):
    before = random.getstate()

    generate_grid(24, get_profile("M4"), seed=seed)

    assert random.getstate() == before


def test_concurrent_generation_preserves_seeded_results(monkeypatch):
    profile = get_profile("M4")
    seeds = (42, 101, 42, 101)
    expected = {seed: snapshot(generate_grid(24, profile, seed=seed)) for seed in (42, 101)}

    # Все вызовы должны дойти до генерации топологии до первого обращения к ГСЧ.
    barrier = Barrier(len(seeds), timeout=10)
    build_topology = grid_generator.build_level_topology

    def synchronized_build_topology(*args, **kwargs):
        barrier.wait()
        return build_topology(*args, **kwargs)

    def generate_snapshot(seed):
        return snapshot(generate_grid(24, profile, seed=seed))

    monkeypatch.setattr(grid_generator, "build_level_topology", synchronized_build_topology)
    with ThreadPoolExecutor(max_workers=len(seeds)) as executor:
        actual = list(executor.map(generate_snapshot, seeds))

    assert actual == [expected[seed] for seed in seeds]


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
