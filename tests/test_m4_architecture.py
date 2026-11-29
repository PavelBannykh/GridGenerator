from collections import Counter

import networkx as nx
import pytest

from GridGenerator import GridArchitecture, generate_grid, get_profile
from GridGenerator.grid_profile import ProfileValidationError, Topology
from GridGenerator.model import RouteRole


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 4, 42, 101, 123, 2024, 2026])
@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (6, (2, 2, 2)),
        (24, (4, 9, 11)),
        (48, (4, 20, 24)),
        (100, (4, 43, 53)),
        (1000, (4, 443, 553)),
    ],
)
def test_m4_backbone_and_lower_level_growth(size, expected, seed):
    profile = get_profile("M4")
    assert profile.architecture == GridArchitecture.M4_EHV_INTERCONNECT
    assert profile.acceptance_bus_counts == (24, 48)
    assert profile.min_bus_count == 6

    grid = generate_grid(size, profile, seed=seed)
    buses = Counter(bus.u_nom for bus in grid.bus_list)
    assert buses == dict(zip((750, 500, 330), expected, strict=True))
    assert nx.is_connected(grid.graph)

    circuits = [line for line in grid.line_list if line.start_bus.u_nom == 750 and not line.is_transformer]
    routes = [route for route in grid.routes.values() if route.role == RouteRole.BACKBONE]
    assert {route.route_id for route in routes} == {line.route_id for line in circuits}
    assert 1 <= len(routes) <= 6
    assert len(circuits) > len(routes)
    assert len({line.circuit_id for line in circuits}) == len(circuits)
    assert all(150 - 1e-9 <= route.length_km <= 600 + 1e-9 for route in routes)

    lengths = {level.voltage_kv: level.line_length_km for level in profile.voltage_levels}
    for line in grid.line_list:
        if not line.is_transformer:
            lower, upper = lengths[line.start_bus.u_nom]
            assert lower - 1e-9 <= line.length_km <= upper + 1e-9

    if size == 24:
        cascade = [line for line in grid.line_list if line.is_transformer and line.start_bus.u_nom == 500]
        assert len({line.start_bus for line in cascade}) == 6
        assert len(cascade) == 12


def test_m4_incremental_growth_keeps_existing_level_counts():
    profile = get_profile("M4")
    previous = profile._bus_counts(profile.min_bus_count)
    for size in range(profile.min_bus_count + 1, 101):
        counts = profile._bus_counts(size)
        assert sum(counts.values()) == size
        assert all(counts[kv] >= previous[kv] for kv in counts)
        previous = counts


@pytest.mark.parametrize("topology", [Topology.MESH, Topology.RING])
def test_m4_limits_routes_before_expanding_parallel_circuits(topology):
    profile = get_profile("M4")
    backbone = profile.voltage_levels[0]
    backbone.bus_fraction = 0.9
    backbone.topology = topology
    backbone.ring_density = 1.0
    backbone.parallel_line_fraction = 1.0
    grid = generate_grid(48, profile, seed=42)
    assert sum(bus.u_nom == 750 for bus in grid.bus_list) == 6
    routes = {route.route_id for route in grid.routes.values() if route.role == RouteRole.BACKBONE}
    assert len(routes) == 6
    circuits_per_route = Counter(line.route_id for line in grid.line_list if line.route_id in routes)
    assert circuits_per_route == dict.fromkeys(routes, 2)


def test_m4_requires_a_positive_combined_lower_bus_share():
    profile = get_profile("M4")
    for level in profile.voltage_levels[1:]:
        level.bus_fraction = 0
    with pytest.raises(ProfileValidationError, match="positive bus_fraction at 500 or 330 kV"):
        generate_grid(24, profile, seed=42)
