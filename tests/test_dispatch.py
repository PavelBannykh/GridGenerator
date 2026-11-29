import pytest

from GridGenerator.dispatch import solve_dispatch
from GridGenerator.model import Bus, BusType, Grid, Line
from GridGenerator.operating_scenarios import GeneratorCapability, OperatingScenario

pp = pytest.importorskip("pandapower")
from GridGenerator.pandapower_converter import grid_to_pandapower


def _dispatch_grid(maximum_mw):
    boundary = Bus(1, 110, BusType.VD, 0, 0, 0, 0, 0, 0, 110, 0, 0)
    plant = Bus(2, 110, BusType.PV, 20, 1, 3, 0, -10, 10, 110, 0, 0)
    line = Line(boundary, plant, 1.2, 2.0, 0, 0, 1)
    scenario = OperatingScenario(
        boundary.id,
        (0, 1),
        (-1, 1),
        0.5,
        0,
        (GeneratorCapability(plant.id, 0, maximum_mw, -10, 10),),
    )
    return Grid([boundary, plant], [line]), plant, scenario


def _run_ac(net):
    pp.runpp(net, enforce_q_lims=True, numba=False, lightsim2grid=False)


def test_ac_dispatch_covers_solved_losses_without_changing_source_grid():
    grid, plant, scenario = _dispatch_grid(30)
    net, mapping = grid_to_pandapower(grid)
    net, dispatch = solve_dispatch(net, mapping, scenario, _run_ac)
    assert dispatch.target_reached
    assert dispatch.ac_solves >= 2
    assert dispatch.external_p_mw == pytest.approx(10, abs=1e-6)
    loss = net.res_line.pl_mw.sum()
    assert loss > 0
    assert dispatch.local_p_mw == pytest.approx(10 + loss, abs=1e-6)
    assert plant.p_gen == 3


def test_dispatch_stops_at_capacity_and_retains_actual_boundary_exchange():
    grid, _, scenario = _dispatch_grid(7)
    net, mapping = grid_to_pandapower(grid)
    net, dispatch = solve_dispatch(net, mapping, scenario, _run_ac)
    assert dispatch.active_limit_reached
    assert not dispatch.target_reached
    assert dispatch.local_p_mw == pytest.approx(7)
    assert dispatch.external_p_mw > 13
    assert net.res_gen.q_mvar.between(-10, 10).all()


def test_fixed_station_dispatch_keeps_initial_active_setpoint():
    grid, _, scenario = _dispatch_grid(30)
    net, mapping = grid_to_pandapower(grid)
    _, dispatch = solve_dispatch(net, mapping, scenario, _run_ac, dispatch_enabled=False)
    assert dispatch.ac_solves == 1
    assert dispatch.local_p_mw == pytest.approx(3)
    assert dispatch.external_p_mw > 17


@pytest.mark.parametrize("element", ["line", "bus"])
def test_dispatch_excludes_unserved_generators_following_switching(element):
    grid, plant, scenario = _dispatch_grid(30)
    net, mapping = grid_to_pandapower(grid)
    index = mapping.bus_to_pp[plant] if element == "bus" else net.line.index[0]
    net[element].at[index, "in_service"] = False
    _, dispatch = solve_dispatch(net, mapping, scenario, _run_ac)
    assert dispatch.ac_solves == 1
    assert dispatch.requested_load_mw == 20
    assert dispatch.local_p_mw == 0
    assert dispatch.external_p_mw == 0
