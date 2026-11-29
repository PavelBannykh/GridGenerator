import math

import pandapower as pp
import pytest
from conftest import make_bus, snapshot

from GridGenerator.model import BusType, Grid, Line, LinePassport
from GridGenerator.operating_scenarios import GeneratorCapability, OperatingScenario
from GridGenerator.power_flow import (
    PowerFlowIncompleteResultError,
    PowerFlowInvalidVoltageError,
    PowerFlowNonConvergenceError,
    PowerFlowSettings,
    solve_power_flow,
)
from GridGenerator.transformer_catalog import THREE_WINDING_220_110_11


def rated_line(start, end, circuit_id=1, *, limit_ka=1.0):
    passport = LinePassport("Test", "single", 1, 0.2, 1.0, 0.0, limit_ka)
    return Line(start, end, 2.0, 10.0, 0.0, 0.0, 1.0, circuit_id=circuit_id, length_km=10.0, passport=passport)


def rated_test_grid():
    start = make_bus(11, 110.0, BusType.VD)
    end = make_bus(12, 110.0, BusType.PQ, p_load=10, q_load=3)
    return Grid([start, end], [rated_line(start, end)])


def test_balanced_rated_operating_point_is_admissible_and_accounts_for_shunts():
    grid = rated_test_grid()
    start = grid.bus_list[0]
    start.g_sh = 1e-6
    original = snapshot(grid)
    result = solve_power_flow(grid, PowerFlowSettings())

    assert result.converged and result.admissible
    assert result.violations == ()
    balance = result.power_balance
    assert balance.served_load_mw == 10.0
    assert balance.series_losses_mw > 0
    assert balance.shunt_mw == pytest.approx(start.g_sh * start.u_nom**2)
    assert balance.residual_mw == pytest.approx(0, abs=1e-7)
    assert snapshot(grid) == original


def test_fixed_schedule_reports_voltage_station_exchange_and_loading_limit_violations():
    source = make_bus(11, 110.0, BusType.VD)
    station = make_bus(12, 110.0, BusType.PV)
    station.p_gen, station.v_inst = 3.0, 114.4
    consumer = make_bus(13, 110.0, BusType.PQ, p_load=15, q_load=5)
    scenario = OperatingScenario(
        source.id,
        (0, 0.1),
        (0, 0),
        0.05,
        0,
        (GeneratorCapability(station.id, 0, 1, 0, 0.01),),
        voltage_pu=(1.01, 1.02),
    )
    grid = Grid(
        [source, station, consumer],
        [
            rated_line(source, station, 41),
            rated_line(station, consumer, 42, limit_ka=0.02),
        ],
        operating_scenario=scenario,
    )
    result = solve_power_flow(grid, PowerFlowSettings(dispatch_enabled=False))
    assert result.converged and not result.admissible
    violations = {(item.code, item.element_id): item for item in result.violations}
    voltage = violations["voltage_limit", source.id]
    assert (voltage.value, voltage.limit, voltage.unit, voltage.bound) == (1.0, 1.01, "pu", "lower")
    p_station = violations["station_p_limit", station.id]
    assert (p_station.value, p_station.limit, p_station.unit) == (3.0, 1.0, "MW")
    q_station = violations["station_q_limit", station.id]
    assert q_station.value > q_station.limit == 0.01
    assert q_station.unit == "Mvar"
    p_boundary = violations["external_p_limit", source.id]
    assert p_boundary.value > p_boundary.limit == 1.5
    assert p_boundary.value == pytest.approx(result.net.res_ext_grid.p_mw.sum())
    q_boundary = violations["external_q_limit", source.id]
    assert q_boundary.limit == 0.0
    assert q_boundary.value == pytest.approx(result.net.res_ext_grid.q_mvar.sum())
    overload = violations["loading_limit", 42]
    assert overload.value > overload.limit == 100.0
    assert (overload.element_type, overload.unit) == ("circuit", "%")


def test_outage_reports_unserved_load_without_calling_its_island_an_incomplete_solution():
    grid = rated_test_grid()
    line = grid.line_list[0]

    def switch_off(net, mapping):
        net.line.at[mapping.line_to_pp[line], "in_service"] = False

    result = solve_power_flow(grid, PowerFlowSettings(contingency=True), configure_net=switch_off)

    assert result.converged and not result.admissible
    assert result.branch(line).i_end == 0
    assert {
        (item.code, item.element_type, item.element_id, item.value, item.limit, item.unit) for item in result.violations
    } == {
        ("unserved_load", "bus", 12, 10.0, 0.0, "MW"),
        ("unserved_load", "bus", 12, 3.0, 0.0, "Mvar"),
    }
    assert result.power_balance.residual_mw == pytest.approx(0, abs=1e-7)


def test_unrated_branch_stays_solvable_and_reports_a_missing_passport():
    grid = rated_test_grid()
    start, end = grid.bus_list
    line = Line(start, end, 2.0, 10.0, 0.0, 0.0, 1.0, circuit_id=17)
    result = solve_power_flow(Grid([start, end], [line]), PowerFlowSettings())

    assert result.converged and not result.admissible
    (item,) = result.violations
    assert (item.code, item.element_type, item.element_id, item.value, item.limit) == (
        "unknown_passport",
        "circuit",
        17,
        None,
        None,
    )
    assert result.branch(line).i_start > 0


def test_three_winding_overload_identifies_the_physical_winding():
    terminals = [
        make_bus(1, 230, BusType.VD),
        make_bus(2, 121, BusType.PQ),
        make_bus(3, 11, BusType.PQ, p_load=62),
    ]
    for bus in terminals:
        bus.site_id = 9
    grid = Grid(terminals, [])
    equipment = grid.add_three_winding_transformer(*terminals, THREE_WINDING_220_110_11, equipment_id=18)
    result = solve_power_flow(grid, PowerFlowSettings())

    assert result.converged and not result.admissible
    (item,) = result.violations
    assert (item.code, item.element_type, item.element_id, item.limit, item.unit) == (
        "loading_limit",
        "winding",
        "18/LV",
        100.0,
        "%",
    )
    low_side = result.branch(equipment.branches[-1])
    assert item.value == pytest.approx(100 * math.sqrt(3) * 11 * low_side.i_start / 63)
    assert item.value == pytest.approx(result.transformer_loading_percent(18))


def test_active_balance_uses_solver_values_independently_of_its_convergence(monkeypatch):
    actual_runpp = pp.runpp

    def biased_result(net, **kwargs):
        actual_runpp(net, **kwargs)
        net.res_ext_grid.loc[:, "p_mw"] += 0.25

    monkeypatch.setattr(pp, "runpp", biased_result)
    result = solve_power_flow(rated_test_grid(), PowerFlowSettings())

    assert result.converged and not result.admissible
    (item,) = result.violations
    assert (item.code, item.element_type, item.unit) == ("active_power_balance", "network", "MW")
    assert item.value == pytest.approx(0.25, abs=1e-7)
    assert abs(item.value) > item.limit


@pytest.mark.parametrize("value", [0, -5, True, 2.0, None, math.inf])
def test_iteration_budget_requires_a_positive_integer(value):
    with pytest.raises(ValueError, match="positive integer"):
        PowerFlowSettings(max_iterations=value)


def test_real_ac_attempt_reports_exhausted_iteration_budget():
    with pytest.raises(PowerFlowNonConvergenceError) as exc:
        solve_power_flow(rated_test_grid(), PowerFlowSettings(max_iterations=1))
    assert exc.value.max_iterations == 1
    assert exc.value.iterations in (None, 1)


def test_nonconverged_backend_return_is_rejected_without_exposing_results(monkeypatch):
    original_runpp = pp.runpp

    def mark_unsolved(net, **kwargs):
        original_runpp(net, **kwargs)
        net.converged = False

    monkeypatch.setattr(pp, "runpp", mark_unsolved)
    with pytest.raises(PowerFlowNonConvergenceError) as caught:
        solve_power_flow(rated_test_grid(), PowerFlowSettings())
    assert caught.value.iterations > 0
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("corruption,indices", [("row", (0,)), ("column", ())])
def test_incomplete_active_line_result_reports_table_and_index(monkeypatch, corruption, indices):
    original_runpp = pp.runpp

    def corrupt(net, **kwargs):
        original_runpp(net, **kwargs)
        if corruption == "row":
            net.res_line.drop(index=0, inplace=True)
        else:
            net.res_line.drop(columns="i_from_ka", inplace=True)

    monkeypatch.setattr(pp, "runpp", corrupt)
    with pytest.raises(PowerFlowIncompleteResultError) as caught:
        solve_power_flow(rated_test_grid(), PowerFlowSettings())
    assert (caught.value.table, caught.value.indices) == ("res_line", indices)


@pytest.mark.parametrize("voltage", [math.nan, 0.0, -1.0])
def test_corrupted_energized_bus_results_have_specific_failure_types(monkeypatch, voltage):
    actual_runpp = pp.runpp

    def corrupt(net, **kwargs):
        actual_runpp(net, **kwargs)
        net.res_bus.at[1, "vm_pu"] = voltage

    monkeypatch.setattr(pp, "runpp", corrupt)
    if math.isnan(voltage):
        with pytest.raises(PowerFlowIncompleteResultError) as exc:
            solve_power_flow(rated_test_grid(), PowerFlowSettings())
        assert (exc.value.table, exc.value.indices) == ("res_bus", (1,))
    else:
        with pytest.raises(PowerFlowInvalidVoltageError) as exc:
            solve_power_flow(rated_test_grid(), PowerFlowSettings())
        assert exc.value.voltages_pu == ((12, voltage),)


def test_load_and_generation_scales_can_be_overridden_independently():
    grid = rated_test_grid()
    source, consumer = grid.bus_list
    consumer.p_gen, consumer.q_gen = 2, 1
    settings = PowerFlowSettings(0.1, load_scale=0.6, generation_scale=1.2)
    result = solve_power_flow(grid, settings)

    assert result.net.load.p_mw.sum() == pytest.approx(6)
    assert result.net.sgen.p_mw.sum() == pytest.approx(2.4)
    assert result.net.sgen.q_mvar.sum() == pytest.approx(1.2)
    assert source.type is BusType.VD and consumer.p_gen == 2
