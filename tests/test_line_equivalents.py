import cmath

import pytest

from conftest import make_bus
from GridGenerator.line_catalog import OVERHEAD_220_KV, OVERHEAD_500_KV, OVERHEAD_750_KV
from GridGenerator.line_equivalents import compare_pi, distributed_pi, passport_pi
from GridGenerator.model import BusType, Grid, Line


@pytest.mark.parametrize("voltage,length,catalogue,expected", [
    (220, 200, OVERHEAD_220_KV, True),
    (500, 350, OVERHEAD_500_KV, True),
    (750, 488, OVERHEAD_750_KV, True),
    (750, 489, OVERHEAD_750_KV, False),
    (750, 600, OVERHEAD_750_KV, False),
])
def test_nominal_pi_acceptance_at_physical_limits(voltage, length, catalogue, expected):
    for passport in catalogue:
        z, y = passport_pi(passport, length)
        assert compare_pi(z, y, voltage, passport.ampacity_ka).nominal_applicable == expected


@pytest.mark.parametrize("g0", [0., 2e-8])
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
    for end in (750 / a, cmath.rect(750 * .98, -.09), cmath.rect(750 * .98, .09)):
        outgoing = (750 - a * end) / b
        incoming = c * end + a * outgoing
        current = (750 - end) / effective_z
        assert 750 * (current + 750 * effective_y / 2).conjugate() == pytest.approx(
            750 * incoming.conjugate()
        )
        assert end * (-current + end * effective_y / 2).conjugate() == pytest.approx(
            -end * outgoing.conjugate()
        )


def test_converter_selects_exact_parameters_at_constant_physical_rating_and_length():
    pytest.importorskip("pandapower")
    from GridGenerator.pandapower_converter import grid_to_pandapower

    passport = OVERHEAD_750_KV[0]
    buses = [make_bus(1, 750, BusType.VD), make_bus(2, 750, BusType.PQ)]
    nominal_z, nominal_y = passport_pi(passport, 600)
    coherent = Line(*buses, nominal_z.real, nominal_z.imag, nominal_y.real, -nominal_y.imag, 1.,
                    length_km=600, passport=passport)
    manual = Line(*buses, 32., 170., 3e-5, -.0025, 1., length_km=600, passport=passport)
    raw = Line(*buses, nominal_z.real, nominal_z.imag, nominal_y.real, -nominal_y.imag, 1., length_km=600)
    net, mapping = grid_to_pandapower(Grid(buses, [coherent, manual, raw]))
    expected = distributed_pi(nominal_z, nominal_y)
    for line, (z, y) in (
        (coherent, expected), (manual, (32. + 170j, 3e-5 + .0025j)), (raw, (nominal_z, nominal_y)),
    ):
        row = net.line.loc[mapping.line_to_pp[line]]
        assert row.length_km == 600
        assert row.r_ohm_per_km * 600 == pytest.approx(z.real)
        assert row.x_ohm_per_km * 600 == pytest.approx(z.imag)
        assert row.g_us_per_km * 600 * 1e-6 == pytest.approx(y.real)
        assert row.c_nf_per_km * 600 * 1e-9 * 2 * cmath.pi * net.f_hz == pytest.approx(y.imag)
    assert net.line.loc[mapping.line_to_pp[coherent]].max_i_ka == passport.ampacity_ka
    assert (coherent.r, coherent.x, coherent.g, coherent.b) == (
        nominal_z.real, nominal_z.imag, nominal_y.real, -nominal_y.imag,
    )

    from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow

    result = solve_power_flow(Grid(buses, [coherent]), PowerFlowSettings())
    propagation = cmath.sqrt(nominal_z * nominal_y)
    open_end = 750 / cmath.cosh(propagation)
    start_current = cmath.sinh(propagation) * open_end / cmath.sqrt(nominal_z / nominal_y)
    start_power = 750 * start_current.conjugate()
    assert result.net.res_bus.at[result.mapping.bus_to_pp[buses[1]], "vm_pu"] == pytest.approx(
        abs(open_end) / 750
    )
    branch = result.branch(coherent)
    assert complex(branch.p_start, branch.q_start) == pytest.approx(start_power)
    assert complex(branch.p_end, branch.q_end) == pytest.approx(0j, abs=1e-6)
