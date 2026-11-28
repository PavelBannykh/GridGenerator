import math

import pytest

pp = pytest.importorskip("pandapower")

from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from GridGenerator.model import Bus, BusType, Grid, Line
from GridGenerator.power_flow import PowerFlowError, PowerFlowSettings, solve_power_flow


@pytest.mark.parametrize("scale", [0, -1, math.nan, math.inf, -math.inf])
def test_invalid_power_scale_is_rejected(scale):
    with pytest.raises(ValueError):
        PowerFlowSettings(scale)


@pytest.mark.parametrize("profile", sorted(PROFILE_CATALOG))
def test_power_flow_scales_copy_and_reports_every_branch(profile):
    grid = generate_grid(24, get_profile(profile), seed=42)
    original = [vars(bus).copy() for bus in grid.bus_list]
    result = solve_power_flow(grid, PowerFlowSettings(0.1))
    net = result.net
    assert net.converged
    assert len(result.mapping.bus_to_pp) == 24
    assert len(result.mapping.line_to_pp) == len(grid.line_list)
    assert net.load.p_mw.sum() == pytest.approx(sum(bus.p_load for bus in grid.bus_list) * 0.1)
    assert net.load.q_mvar.sum() == pytest.approx(sum(bus.q_load for bus in grid.bus_list) * 0.1)
    assert net.gen.p_mw.sum() + net.sgen.p_mw.sum() == pytest.approx(
        sum(bus.p_gen for bus in grid.bus_list if bus.type is not BusType.VD) * 0.1
    )
    losses = sum(result.branch(line).p_loss for line in grid.line_list)
    supply = net.res_ext_grid.p_mw.sum() + net.res_gen.p_mw.sum() + net.res_sgen.p_mw.sum()
    assert supply == pytest.approx(net.res_load.p_mw.sum() + losses, abs=1e-6)
    assert original == [vars(bus) for bus in grid.bus_list]


def test_q_limits_are_scaled_and_enforced():
    grid = generate_grid(24, get_profile("simple_110"), seed=42)
    result = solve_power_flow(grid, PowerFlowSettings(0.1, enforce_q_limits=True))
    assert len(result.net.gen)
    for index, generator in result.net.gen.iterrows():
        bus = result.mapping.pp_to_bus[int(generator.bus)]
        assert generator.min_q_mvar == pytest.approx(bus.q_min * 0.1)
        assert generator.max_q_mvar == pytest.approx(bus.q_max * 0.1)
        q = result.net.res_gen.at[index, "q_mvar"]
        assert generator.min_q_mvar - 1e-7 <= q <= generator.max_q_mvar + 1e-7


@pytest.mark.parametrize("start_kv,end_kv", [(110, 110), (110, 10), (10, 110)])
def test_result_terminals_keep_original_orientation_and_transformer_shunt(start_kv, end_kv):
    def bus(number, voltage, kind, p=0, q=0):
        return Bus(number, voltage, kind, p, q, 0, 0, -10, 10, voltage, 0, 0)
    start = bus(42, start_kv, BusType.VD)
    end = bus(99, end_kv, BusType.PQ, 5, 2)
    scale = (start_kv / 110)**2
    line = Line(start, end, 2 * scale, 10 * scale, 1e-5 / scale, -1e-4 / scale, end_kv / start_kv)
    result = solve_power_flow(Grid([start, end], [line]), PowerFlowSettings())
    branch = result.branch(line)
    assert branch.p_start == pytest.approx(result.net.res_ext_grid.p_mw.sum(), abs=1e-7)
    assert branch.q_start == pytest.approx(result.net.res_ext_grid.q_mvar.sum(), abs=1e-7)
    assert branch.p_end == pytest.approx(-5, abs=1e-7)
    assert branch.q_end == pytest.approx(-2, abs=1e-7)
    assert branch.i_start == pytest.approx(math.hypot(branch.p_start, branch.q_start) / (math.sqrt(3) * start_kv))


def test_nonconvergence_is_reported_without_modifying_source(monkeypatch):
    grid = generate_grid(6, get_profile("simple_110"), seed=42)
    before = [vars(bus).copy() for bus in grid.bus_list]
    def fail(*args, **kwargs):
        raise pp.LoadflowNotConverged("test")
    monkeypatch.setattr(pp, "runpp", fail)
    with pytest.raises(PowerFlowError, match="не сошёлся"):
        solve_power_flow(grid, PowerFlowSettings())
    assert before == [vars(bus) for bus in grid.bus_list]


def test_disconnected_buses_are_not_reported_as_a_complete_result():
    grid = generate_grid(6, get_profile("simple_110"), seed=42)
    disconnected = Grid(grid.bus_list, [
        line for line in grid.line_list if grid.bus_list[-1] not in (line.start_bus, line.end_bus)
    ])
    with pytest.raises(PowerFlowError, match="неполные"):
        solve_power_flow(disconnected, PowerFlowSettings(0.1))
