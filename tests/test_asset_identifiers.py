from collections import Counter, defaultdict
from dataclasses import is_dataclass

import pytest

from conftest import make_bus, snapshot
from GridGenerator import GridProfile, Topology, TransformerConfig, VoltageLevelConfig, generate_grid
from GridGenerator.grid_profile import ProfileValidationError
from GridGenerator.model import BranchKind, Bus, BusType, Grid, Line


def test_bus_preserves_positional_input_and_snapshots_slot_fields():
    bus = Bus(1, 110.0, BusType.PQ, 3.0, 4.0, 0.0, 0.0, -1.0, 1.0, 110.0, 0.0, 0.0, site_id=17)

    assert is_dataclass(bus)
    assert not hasattr(bus, "__dict__")
    assert snapshot(Grid([bus], []))["buses"] == [
        {
            "id": 1,
            "u_nom": 110.0,
            "type": "PQ",
            "p_load": 3.0,
            "q_load": 4.0,
            "p_gen": 0.0,
            "q_gen": 0.0,
            "q_min": -1.0,
            "q_max": 1.0,
            "v_inst": 110.0,
            "g_sh": 0.0,
            "b_sh": 0.0,
            "site_id": 17,
        }
    ]


def test_two_routes_between_the_same_endpoints_keep_independent_circuits():
    start = make_bus(1, 110.0, BusType.VD)
    end = make_bus(2, 110.0, BusType.PQ)
    start.site_id, end.site_id = 10, 20
    lines = [
        Line(start, end, 1, 2, 0, 0, 1, kind=BranchKind.LINE, route_id=route, circuit_id=circuit)
        for route, circuit in [(11, 101), (11, 102), (12, 103)]
    ]
    grid = Grid([start, end], lines)

    assert [(row["route_id"], row["circuit_id"]) for row in snapshot(grid)["lines"]] == [
        (11, 101),
        (11, 102),
        (12, 103),
    ]
    assert grid.connected_lines(start) == lines
    assert grid.connected_lines(end) == lines
    assert {(line.start_bus.site_id, line.end_bus.site_id) for line in lines} == {(10, 20)}


def test_generated_parallel_circuits_share_routes_but_keep_unique_ids():
    profile = GridProfile(
        voltage_levels=[
            VoltageLevelConfig(voltage_kv=110, topology=Topology.RING, parallel_line_fraction=1.0),
        ]
    )
    grid = generate_grid(6, profile, seed=42)

    assert len({bus.site_id for bus in grid.bus_list}) == 6
    by_route = defaultdict(list)
    for line in grid.line_list:
        assert line.kind is BranchKind.LINE
        assert line.route_id > 0
        assert line.circuit_id > 0
        by_route[line.route_id].append(line)

    assert len(by_route) == 6
    assert {len(group) for group in by_route.values()} == {2}
    assert len({line.circuit_id for line in grid.line_list}) == len(grid.line_list)
    for group in by_route.values():
        assert len({frozenset((line.start_bus, line.end_bus)) for line in group}) == 1


def test_generated_transformers_keep_independent_site_unit_and_connected_hv_counts():
    profile = GridProfile(
        voltage_levels=[VoltageLevelConfig(voltage_kv=110), VoltageLevelConfig(voltage_kv=10)],
        transformers=[TransformerConfig(110, 10, fraction=0.5, site_count=2, units_per_site=3)],
    )
    grid = generate_grid(12, profile, seed=42)
    transformers = [line for line in grid.line_list if line.is_transformer]

    assert len([bus for bus in grid.bus_list if bus.u_nom == 110]) == 6
    assert len({line.start_bus for line in transformers}) == 3
    assert len({line.end_bus for line in transformers}) == 2
    assert sorted(Counter(line.site_id for line in transformers).values()) == [3, 3]
    assert len({line.equipment_id for line in transformers}) == 6
    for line in transformers:
        assert line.kind is BranchKind.TRANSFORMER
        assert line.site_id > 0
        assert line.equipment_id > 0
        assert line.start_bus.site_id == line.end_bus.site_id == line.site_id


def test_profile_rejects_too_few_transformers_for_selected_hv_buses():
    profile = GridProfile(
        voltage_levels=[VoltageLevelConfig(voltage_kv=110), VoltageLevelConfig(voltage_kv=10)],
        transformers=[TransformerConfig(110, 10, fraction=0.5, site_count=2, units_per_site=1)],
    )

    with pytest.raises(ProfileValidationError) as exc:
        profile.validate(bus_count=12)

    assert "transformers[0].units_per_site" in dict(exc.value.errors)


def test_profile_rejects_incompatible_site_counts_across_voltage_pairs():
    profile = GridProfile(
        voltage_levels=[VoltageLevelConfig(voltage_kv=kv) for kv in (220, 110, 10)],
        slack_voltage_kv=220,
        transformers=[
            TransformerConfig(220, 110, fraction=0.5, site_count=2, units_per_site=2),
            TransformerConfig(110, 10, fraction=1.0, site_count=1, units_per_site=4),
        ],
    )

    with pytest.raises(ProfileValidationError) as exc:
        generate_grid(12, profile, seed=42)

    assert set(dict(exc.value.errors)) == {"transformers[1].site_count"}


def test_three_voltage_pairs_share_the_same_two_sites():
    pairs = [(110, 35), (110, 10), (35, 10)]
    profile = GridProfile(
        voltage_levels=[VoltageLevelConfig(voltage_kv=kv) for kv in (110, 35, 10)],
        transformers=[TransformerConfig(*pair, site_count=2, units_per_site=1) for pair in pairs],
    )
    grid = generate_grid(6, profile, seed=1)
    transformers = [line for line in grid.line_list if line.is_transformer]
    sites = {line.site_id for line in transformers}

    assert len(sites) == 2
    assert Counter((line.start_bus.u_nom, line.end_bus.u_nom, line.site_id) for line in transformers) == {
        (*pair, site): 1 for pair in pairs for site in sites
    }
    assert all(line.start_bus.site_id == line.end_bus.site_id == line.site_id for line in transformers)
