import math
from collections import Counter

import pytest

from GridGenerator import generate_grid, get_profile


@pytest.mark.parametrize("bus_count", [24, 48])
def test_m3_overhead_circuit_kilometres_match_prespecified_series_band(bus_count):
    profile = get_profile("M3")
    bounds = {level.voltage_kv: level.line_length_km for level in profile.voltage_levels}
    circuit_km = Counter()
    route_km = Counter()
    route_count = Counter()
    double_route_count = Counter()

    for seed in range(100):
        grid = generate_grid(bus_count, profile, seed=seed)
        circuits_per_route = Counter()
        route_voltage = {}
        for line in grid.line_list:
            if line.is_transformer:
                continue
            assert line.passport.construction.startswith("overhead")
            voltage = line.start_bus.u_nom
            route = grid.routes[line.route_id]
            assert math.isclose(line.length_km, route.length_km, rel_tol=1e-12)
            if voltage == 500:
                direct_distance = math.dist(route.points_km[0], route.points_km[-1])
                assert line.length_km / direct_distance <= 1.5
            lower, upper = bounds[voltage]
            assert lower - 1e-8 <= line.length_km <= upper + 1e-8
            circuits_per_route[line.route_id] += 1
            route_voltage[line.route_id] = voltage
            circuit_km[voltage] += line.length_km
        for route_id, count in circuits_per_route.items():
            voltage = route_voltage[route_id]
            route_km[voltage] += grid.routes[route_id].length_km
            route_count[voltage] += 1
            double_route_count[voltage] += count > 1

    assert set(circuit_km) == {220, 500}
    assert circuit_km[500] > route_km[500]
    assert 0.31 <= circuit_km[500] / (circuit_km[500] + circuit_km[220]) <= 0.38
    assert 0.30 <= double_route_count[500] / route_count[500] <= 0.70
