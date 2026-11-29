from dataclasses import replace

import pytest
from record_stress_acceptance import _copy_controls

from GridGenerator import generate_grid, get_profile
from GridGenerator.model import RouteRole
from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow


@pytest.mark.parametrize(
    ("size", "seed", "outages", "bypass_id"),
    [
        (24, 2024, (("circuit", 4),), 15),
        (48, 3, (("circuit", 21), ("circuit", 22), ("circuit", 23), ("equipment", 13), ("equipment", 14)), 28),
    ],
)
def test_m1_ring_transfer_and_reactive_supply_after_protected_outages(size, seed, outages, bypass_id):
    pytest.importorskip("pandapower")
    grid = generate_grid(size, get_profile("M1"), seed=seed)
    bypass = next(line for line in grid.line_list if line.circuit_id == bypass_id)
    assert grid.routes[bypass.route_id].role is RouteRole.BACKBONE
    assert bypass.ampacity_ka >= 0.390
    capacitor = next(
        bank for bank in grid.reactive_plan.capacitors if bank.bus_id == grid.operating_scenario.boundary_bus_id
    )
    assert capacitor.initial_steps * capacitor.step_mvar >= 15

    settings = PowerFlowSettings(enforce_q_limits=True)
    base = solve_power_flow(grid, settings)
    assert base.admissible

    for key in outages:
        assert key in grid.contingency_protection
        kind, identifier = key
        opened = next((line for line in grid.line_list if line.circuit_id == identifier), None)

        def open_asset(net, mapping, kind=kind, opened=opened, identifier=identifier):
            _copy_controls(net, base.net)
            if kind == "circuit":
                mapping.set_line_in_service(net, opened, False)
            else:
                mapping.set_transformer_in_service(net, identifier, False)

        result = solve_power_flow(grid, replace(settings, contingency=True), configure_net=open_asset)
        assert result.admissible, (key, result.violations)
        assert result.power_balance.served_load_mw == pytest.approx(base.power_balance.served_load_mw)
        assert result.branch(bypass).loading_percent <= 100
