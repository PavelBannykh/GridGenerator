import cmath
import math

import pytest

from conftest import make_bus
from GridGenerator.line_catalog import OVERHEAD_220_KV, OVERHEAD_500_KV, OVERHEAD_750_KV
from GridGenerator.line_equivalents import compare_pi, distributed_pi, line_sections_km, passport_pi
from GridGenerator.model import BusType, Grid, Line, Route, Site


@pytest.mark.parametrize(
    "voltage,length,catalogue,expected",
    [
        (220, 200, OVERHEAD_220_KV, True),
        (500, 350, OVERHEAD_500_KV, True),
        (750, 488, OVERHEAD_750_KV, True),
        (750, 489, OVERHEAD_750_KV, False),
        (750, 600, OVERHEAD_750_KV, False),
    ],
)
def test_nominal_pi_acceptance_at_physical_limits(voltage, length, catalogue, expected):
    for passport in catalogue:
        z, y = passport_pi(passport, length)
        assert compare_pi(z, y, voltage, passport.ampacity_ka).nominal_applicable == expected


@pytest.mark.parametrize("g0", [0.0, 2e-8])
def test_exact_pi_matches_independent_distributed_abcd(g0):
    passport = OVERHEAD_750_KV[0]
    nominal_z, nominal_y = passport_pi(passport, 600, g0)
    propagation = cmath.sqrt(nominal_z * nominal_y)
    characteristic_z = cmath.sqrt(nominal_z / nominal_y)
    a = cmath.cosh(propagation)
    b = characteristic_z * cmath.sinh(propagation)
    c = cmath.sinh(propagation) / characteristic_z
    effective_z, effective_y = distributed_pi(nominal_z, nominal_y)
    assert effective_z == pytest.approx(b)
    assert 1 + effective_z * effective_y / 2 == pytest.approx(a)
    assert effective_y * (1 + effective_z * effective_y / 4) == pytest.approx(c)
    for end in (750 / a, cmath.rect(750 * 0.98, -0.09), cmath.rect(750 * 0.98, 0.09)):
        outgoing = (750 - a * end) / b
        incoming = c * end + a * outgoing
        current = (750 - end) / effective_z
        assert 750 * (current + 750 * effective_y / 2).conjugate() == pytest.approx(750 * incoming.conjugate())
        assert end * (-current + end * effective_y / 2).conjugate() == pytest.approx(-end * outgoing.conjugate())


def _overhead_grid(length, *, parallel=False, controlled_end=False):
    passport = OVERHEAD_750_KV[0]
    buses = [make_bus(1, 750, BusType.VD), make_bus(2, 750, BusType.VD if controlled_end else BusType.PQ)]
    for bus in buses:
        bus.site_id = bus.id
    sites = (Site(1, 0, 0), Site(2, length, 0))
    route = Route(1, 1, 2, tuple(site.point_km for site in sites))
    z, y = passport_pi(passport, length, 2e-8)
    lines = [
        Line(
            *buses,
            z.real,
            z.imag,
            y.real,
            -y.imag,
            1.0,
            length_km=length,
            passport=passport,
            circuit_id=i,
            route_id=route.route_id,
        )
        for i in range(1, 3 if parallel else 2)
    ]
    return Grid(buses, lines, sites=sites, routes=(route,)), lines


@pytest.mark.parametrize(
    ("length", "sections"),
    [
        (200, (200,)),
        (488, (488,)),
        (550, (100, 100, 100, 100, 100, 50)),
        (600, (100, 100, 100, 100, 100, 100)),
    ],
)
def test_long_circuits_use_100_km_sections_with_only_positive_remainder(length, sections):
    _, (line,) = _overhead_grid(length)
    assert line_sections_km(line, length) == sections


def test_converter_preserves_per_kilometre_data_ratings_and_circuit_identity():
    pytest.importorskip("pandapower")
    from GridGenerator.pandapower_converter import grid_to_pandapower

    grid, (coherent, sibling) = _overhead_grid(600, parallel=True)
    passport = coherent.passport
    net, mapping = grid_to_pandapower(grid)

    split_rows = mapping.line_to_pp_sections[coherent]
    sibling_rows = mapping.line_to_pp_sections[sibling]
    assert len(split_rows) == len(sibling_rows) == 6
    assert len(mapping.section_bus_indices) == 10
    assert len(grid.bus_list) == 2
    assert grid.routes[coherent.route_id].length_km == coherent.length_km == 600
    assert coherent.passport is passport
    for line, indices in ((coherent, split_rows), (sibling, sibling_rows)):
        assert all(mapping.pp_line_to_line[index] is line for index in indices)
        rows = net.line.loc[list(indices)]
        assert rows.length_km.tolist() == [100] * 6
        assert rows.section_index.tolist() == list(range(1, 7))
        assert rows.section_count.tolist() == [6] * 6
        assert rows.circuit_id.tolist() == [line.circuit_id] * 6
        assert rows.route_id.tolist() == [line.route_id] * 6
        assert rows.max_i_ka.tolist() == [passport.ampacity_ka] * 6
        assert rows.r_ohm_per_km.tolist() == pytest.approx([passport.r0_ohm_per_km] * 6)
        assert rows.x_ohm_per_km.tolist() == pytest.approx([passport.x0_ohm_per_km] * 6)
        assert rows.g_us_per_km.tolist() == pytest.approx([0.02] * 6)
        assert (rows.c_nf_per_km * 1e-9 * math.tau * net.f_hz).tolist() == pytest.approx(
            [-passport.b0_siemens_per_km] * 6,
        )

    original_z, original_y = passport_pi(passport, 600, 2e-8)
    assert complex(coherent.r, coherent.x) == original_z
    assert complex(coherent.g, -coherent.b) == original_y
    mapping.set_line_in_service(net, coherent, False)
    assert not net.line.loc[list(split_rows), "in_service"].any()
    assert net.line.loc[list(sibling_rows), "in_service"].all()
    mapping.set_line_in_service(net, coherent, True)
    assert net.line.loc[list(split_rows), "in_service"].all()


@pytest.mark.parametrize("length", [550, 600])
@pytest.mark.parametrize("angle_deg", [None, -5.0, 5.0])
def test_sectioned_power_flow_meets_both_terminal_and_open_end_tolerances(length, angle_deg):
    pytest.importorskip("pandapower")
    from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow

    grid, (line,) = _overhead_grid(length, controlled_end=angle_deg is not None)
    nominal_z, nominal_y = passport_pi(line.passport, length, 2e-8)
    start_kv = line.start_bus.u_nom
    propagation = cmath.sqrt(nominal_z * nominal_y)
    characteristic = cmath.sqrt(nominal_z / nominal_y)
    a = cmath.cosh(propagation)
    b = characteristic * cmath.sinh(propagation)
    c = cmath.sinh(propagation) / characteristic
    end_kv = (
        start_kv / a
        if angle_deg is None
        else cmath.rect(
            0.98 * start_kv,
            math.radians(angle_deg),
        )
    )
    receiving_current = (start_kv - a * end_kv) / b
    sending_current = c * end_kv + a * receiving_current
    expected_start = start_kv * sending_current.conjugate()
    expected_end = -end_kv * receiving_current.conjugate()

    def set_terminal_phasors(net, mapping):
        if angle_deg is not None:
            end_bus = mapping.bus_to_pp[line.end_bus]
            mask = net.ext_grid.bus == end_bus
            net.ext_grid.loc[mask, ["vm_pu", "va_degree"]] = [0.98, angle_deg]

    result = solve_power_flow(grid, PowerFlowSettings(), configure_net=set_terminal_phasors)
    if angle_deg is None:
        end = result.mapping.bus_to_pp[line.end_bus]
        observed_end = result.net.res_bus.at[end, "vm_pu"]
        assert observed_end == pytest.approx(abs(end_kv) / start_kv, abs=0.01)
        assert abs(observed_end - abs(end_kv) / start_kv) > 1e-6
    branch = result.branch(line)
    allowance = 0.01 * math.sqrt(3) * start_kv * line.passport.ampacity_ka
    assert branch.p_start == pytest.approx(expected_start.real, abs=allowance)
    assert branch.q_start == pytest.approx(expected_start.imag, abs=allowance)
    assert branch.p_end == pytest.approx(expected_end.real, abs=allowance)
    assert branch.q_end == pytest.approx(expected_end.imag, abs=allowance)


def test_opening_one_circuit_deenergizes_all_its_sections_only():
    pytest.importorskip("pandapower")
    from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow

    grid, (opened, parallel) = _overhead_grid(550, parallel=True)

    def open_circuit(net, mapping):
        mapping.set_line_in_service(net, opened, False)

    result = solve_power_flow(grid, PowerFlowSettings(), configure_net=open_circuit)
    assert result.branch(opened).i_start == result.branch(opened).i_end == 0
    assert result.branch(parallel).i_start > 0
