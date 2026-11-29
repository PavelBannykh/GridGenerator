import pytest
from conftest import make_bus
from record_regional_metrics import aggregate_series, distribution, m3_length_share, measure_grid

from GridGenerator.line_catalog import OVERHEAD_220_KV
from GridGenerator.model import BusType, Grid, Line, Route, Site
from GridGenerator.transformer_catalog import THREE_WINDING_220_110_11


def test_physical_routes_and_three_winding_apparatus_have_separate_denominators():
    buses = [
        make_bus(1, 220, BusType.VD),
        make_bus(2, 220, BusType.PQ),
        make_bus(3, 110, BusType.PQ, p_load=10),
        make_bus(4, 10, BusType.PQ, q_load=4),
    ]
    buses[0].site_id = 1
    for bus in buses[1:]:
        bus.site_id = 2
    start, end = buses[:2]
    route = Route(7, 1, 2, ((0, 0), (0, 3), (4, 3)))
    lines = [
        Line(start, end, 1, 2, 0, 0, 1, circuit_id=id_, route_id=7, length_km=7, passport=OVERHEAD_220_KV[0])
        for id_ in (1, 2)
    ]
    grid = Grid(buses, lines, sites=(Site(1, 0, 0), Site(2, 4, 3)), routes=(route,))
    grid.add_three_winding_transformer(*buses[1:], THREE_WINDING_220_110_11, equipment_id=2)
    measurements = measure_grid(grid)
    report = aggregate_series([measurements])
    overall = report["overall"]
    assert overall["buses"]["median"] == 4
    assert overall["sites"]["median"] == 2
    assert overall["substations"]["median"] == overall["apparatus"]["median"] == 1
    assert overall["installed_transformer_mva"]["median"] == THREE_WINDING_220_110_11.rated_mva[0]
    assert overall["requested_p_mw"]["median"] == 10
    assert overall["requested_q_mvar"]["median"] == 4
    assert overall["cycle_rank"]["median"] == 1
    assert overall["two_branch_basis_share"]["fraction"] == 1
    assert overall["circuit_bridges"]["median"] == 0
    assert overall["apparatus_bridges"]["median"] == 1
    (station,) = report["substations"]
    assert station["apparatus_by_voltage_combination"] == {"220/110/10": 1}
    assert station["distribution"]["installed_mva_per_site"]["median"] == 125
    (layer,) = report["layers"]
    assert layer["circuit_km"] == 14 and layer["route_km"] == 7
    assert layer["distribution"]["route_to_direct_ratio"]["median"] == pytest.approx(7 / 5)
    assert layer["multichain_route_share"] == {"numerator": 1, "denominator": 1, "fraction": 1}


def test_series_length_share_uses_total_km_and_interpolates_reported_quantiles():
    def lengths(top, bottom):
        return {
            "layers": {
                (500, "overhead"): {"samples": {"circuit_km": top}},
                (220, "overhead"): {"samples": {"circuit_km": bottom}},
                (500, "underground"): {"samples": {"circuit_km": [1000]}},
            }
        }

    result = m3_length_share([lengths([2, 2], [6]), lengths([9], [1, 100])])
    assert result["numerator"] == 13
    assert result["denominator"] == 120
    assert result["fraction"] == pytest.approx(13 / 120)
    assert result["per_grid_fraction"]["median"] == pytest.approx((4 / 10 + 9 / 110) / 2)
    assert distribution([50, 10, 40, 20, 30]) == {"n": 5, "min": 10, "p10": 14, "median": 30, "p90": 46, "max": 50}
