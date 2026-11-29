import pandapower as pp
import pytest

from conftest import make_bus
from GridGenerator.line_catalog import OVERHEAD_750_KV
from GridGenerator.line_equivalents import passport_pi
from GridGenerator.model import BusType, Grid, Line
from GridGenerator.power_flow import PowerFlowInvalidVoltageError, PowerFlowSettings, solve_power_flow
from GridGenerator.power_flow_checks import check_operating_point


@pytest.fixture
def long_circuit():
    start = make_bus(1, 750, BusType.VD)
    end = make_bus(2, 750, BusType.PQ, p_load=80, q_load=10)
    passport = OVERHEAD_750_KV[0]
    z, y = passport_pi(passport, 575)
    line = Line(start, end, z.real, z.imag, y.real, -y.imag, 1.0, passport=passport, length_km=575)
    return Grid([start, end], [line]), line


def test_sectioned_results_keep_physical_terminals_and_include_every_loss(long_circuit):
    grid, line = long_circuit
    result = solve_power_flow(grid, PowerFlowSettings())
    net, mapping = result.net, result.mapping
    sections = mapping.line_to_pp_sections[line]
    assert len(sections) == 6
    rows = net.res_line.loc[list(sections)]
    first, last = rows.iloc[0], rows.iloc[-1]
    branch = result.branch(line)
    assert (branch.p_start, branch.q_start, branch.i_start) == pytest.approx(
        (first.p_from_mw, first.q_from_mvar, first.i_from_ka),
    )
    assert (branch.p_end, branch.q_end, branch.i_end) == pytest.approx(
        (last.p_to_mw, last.q_to_mvar, last.i_to_ka),
    )
    assert (branch.p_loss, branch.q_loss) == pytest.approx((rows.pl_mw.sum(), rows.ql_mvar.sum()))
    assert result.power_balance.series_losses_mw == pytest.approx(rows.pl_mw.sum())
    assert result.power_balance.residual_mw == pytest.approx(0, abs=1e-6)
    assert set(result.physical_bus_voltages_pu.index) == set(mapping.bus_to_pp.values())

    # A high internal current must trigger one violation on the physical circuit.
    net.res_line.at[sections[2], "i_to_ka"] = 1.1 * line.ampacity_ka
    junction = next(iter(mapping.section_bus_indices))
    net.res_bus.at[junction, "vm_pu"] = 1.3
    branch = result.branch(line)
    assert branch.loading_percent == pytest.approx(110)
    assert branch.peak_section == 3
    assert branch.peak_section_terminal == "to"
    _, violations = check_operating_point(grid, result, set(net.bus.index))
    overloads = [v for v in violations if v.code == "loading_limit"]
    assert len(overloads) == 1
    assert overloads[0].element_id == "1-2"
    assert overloads[0].value == pytest.approx(110)
    assert all(v.element_id in ("1-2", 1, 2) for v in violations)


def test_sectioned_circuit_outage_opens_all_sections(long_circuit):
    grid, line = long_circuit

    def switch_out(net, mapping):
        mapping.set_line_in_service(net, line, False)

    result = solve_power_flow(grid, PowerFlowSettings(), configure_net=switch_out)
    assert result.converged and not result.admissible
    assert set(result.net.line.in_service) == {False}
    assert result.branch(line).p_loss == result.branch(line).q_loss == result.branch(line).loading_percent == 0
    assert {v.value for v in result.violations if v.code == "unserved_load"} == {80, 10}


def test_nonpositive_section_voltage_is_diagnosed_without_fabricating_a_bus_id(long_circuit, monkeypatch):
    grid, _ = long_circuit
    runpp = pp.runpp

    def damage_result(net, **kwargs):
        runpp(net, **kwargs)
        net.res_bus.at[net.bus.index[-1], "vm_pu"] = 0

    monkeypatch.setattr(pp, "runpp", damage_result)
    with pytest.raises(PowerFlowInvalidVoltageError, match="section junction") as error:
        solve_power_flow(grid, PowerFlowSettings())
    assert error.value.voltages_pu == ()
    assert len(error.value.section_voltages_pu) == 1
