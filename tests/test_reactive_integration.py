from random import Random

import pytest
from conftest import make_bus

from GridGenerator import TransformerConfig, generate_grid, get_profile
from GridGenerator.model import BusType, Grid, Line
from GridGenerator.parameters import create_transformer_line
from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow
from GridGenerator.reactive import CapacitorBank, ReactivePlan, ReactorBank, TapChanger
from GridGenerator.transformer_catalog import THREE_WINDING_220_110_11, transformer_passport_for


def test_regulating_tap_preserves_fixed_nameplate_correction_and_outages():
    high = make_bus(1, 220, BusType.VD)
    low = make_bus(2, 110, BusType.PQ)
    passport = transformer_passport_for(220, 110)
    line = create_transformer_line(
        high,
        low,
        TransformerConfig(220, 110, transformer_passports=(passport,)),
        rng=Random(42),
    )
    line.equipment_id = 17
    plan = ReactivePlan(
        reactors=(ReactorBank(high.id, 3, 4, 0),),
        tap_changers=(TapChanger(17, "lv", 0, -4, 4, 1.25, 1),),
        capacitors=(CapacitorBank(high.id, 2, 3, 2),),
    )
    grid = Grid([high, low], [line], reactive_plan=plan)
    settings = PowerFlowSettings(reactive_control=False)
    result = solve_power_flow(grid, settings)
    net, mapping = result.net, result.mapping
    (index,) = mapping.tap_changer_to_pp[17]
    row = net.trafo.loc[index]
    assert row.vn_hv_kv / row.vn_lv_kv != pytest.approx(high.u_nom / low.u_nom)
    assert row.tap2_side == "lv"
    assert (row.tap_side, row.tap_neutral, row.tap_min, row.tap_max, row.tap_step_percent) == ("lv", 0, -4, 4, 1.25)
    assert net.res_bus.at[mapping.bus_to_pp[low], "vm_pu"] == pytest.approx(1.0125, abs=1e-8)
    assert dict(result.reactive.tap_positions) == {17: 1}
    assert net.shunt.at[mapping.reactor_to_pp[high.id], "in_service"]
    assert net.res_shunt.at[mapping.reactor_to_pp[high.id], "q_mvar"] == pytest.approx(0, abs=1e-10)
    assert net.res_shunt.at[mapping.capacitor_to_pp[high.id], "q_mvar"] == pytest.approx(-4)

    def switch_out(candidate, indices):
        indices.set_transformer_in_service(candidate, 17, False)
        candidate.shunt.at[indices.capacitor_to_pp[high.id], "in_service"] = False
        candidate.shunt.at[indices.reactor_to_pp[high.id], "step"] = 3

    outage = solve_power_flow(grid, settings, configure_net=switch_out)
    assert outage.converged
    assert outage.branch(line).q_start == 0
    assert outage.net.res_ext_grid.q_mvar.iloc[0] == pytest.approx(9)
    assert dict(outage.reactive.capacitor_steps) == {high.id: 0}
    assert dict(outage.reactive.reactor_steps) == {high.id: 3}


@pytest.mark.parametrize("scale", [0.6, 1.2])
def test_regional_control_reports_physical_settings_and_measured_reactive_power(scale):
    grid = generate_grid(24, get_profile("M4"), seed=42)
    settings = PowerFlowSettings(load_scale=scale, generation_scale=1, enforce_q_limits=True)
    result = solve_power_flow(grid, settings)
    assert result.admissible
    assert result.dispatch.requested_load_mw == pytest.approx(sum(bus.p_load for bus in grid.bus_list) * scale)
    assert result.power_balance.served_load_mw == pytest.approx(result.dispatch.requested_load_mw)
    assert result.reactive.attempts >= 1
    for bank in grid.reactive_plan.reactors:
        index = result.mapping.reactor_to_pp[bank.bus_id]
        bus = result.net.shunt.at[index, "bus"]
        steps = dict(result.reactive.reactor_steps)[bank.bus_id]
        vm_pu = result.net.res_bus.at[bus, "vm_pu"]
        assert 0 <= steps <= bank.max_steps
        assert result.net.res_shunt.at[index, "q_mvar"] == pytest.approx(bank.step_mvar * steps * vm_pu**2)
    for changer in grid.reactive_plan.tap_changers:
        position = dict(result.reactive.tap_positions)[changer.equipment_id]
        assert changer.min_position <= position <= changer.max_position
        assert (
            result.net.trafo.loc[list(result.mapping.tap_changer_to_pp[changer.equipment_id]), "tap_pos"] == position
        ).all()
    assert all(result.net.res_gen.q_mvar <= result.net.gen.max_q_mvar + 1e-7)
    assert all(result.net.res_gen.q_mvar >= result.net.gen.min_q_mvar - 1e-7)


def test_enforcing_station_q_limits_changes_the_ac_voltage():
    high = make_bus(1, 110, BusType.VD)
    station = make_bus(2, 110, BusType.PV, p_load=12, q_load=8)
    station.p_gen, station.v_inst = 3, 114.4
    station.q_min, station.q_max = -2, 2
    grid = Grid([high, station], [Line(high, station, r=1, x=20, g=0, b=0, kt=1)])

    free = solve_power_flow(grid, PowerFlowSettings(enforce_q_limits=False))
    limited = solve_power_flow(grid, PowerFlowSettings(enforce_q_limits=True))
    assert free.converged and limited.converged
    assert free.net.res_gen.q_mvar.iloc[0] > station.q_max
    assert limited.net.res_gen.q_mvar.iloc[0] == pytest.approx(station.q_max)
    assert free.net.res_bus.at[free.mapping.bus_to_pp[station], "vm_pu"] == pytest.approx(1.04)
    assert limited.net.res_bus.at[limited.mapping.bus_to_pp[station], "vm_pu"] < 1.0


def test_three_winding_regulator_targets_the_physical_middle_winding():
    buses = [make_bus(1, 220, BusType.VD), make_bus(2, 110, BusType.PQ), make_bus(3, 10, BusType.PQ)]
    for bus in buses:
        bus.site_id = 1
    settings = PowerFlowSettings(reactive_control=False)
    neutral = Grid(buses, [])
    neutral.add_three_winding_transformer(*buses, THREE_WINDING_220_110_11, equipment_id=17)
    base = solve_power_flow(neutral, settings)

    plan = ReactivePlan(tap_changers=(TapChanger(17, "lv", 0, -8, 8, 1.25, 1, winding_index=1),))
    regulated = Grid(buses, [], reactive_plan=plan)
    group = regulated.add_three_winding_transformer(
        *buses,
        THREE_WINDING_220_110_11,
        equipment_id=17,
    )
    changed = solve_power_flow(regulated, settings)
    assert changed.mapping.tap_changer_to_pp[17] == (changed.mapping.line_to_pp[group.branches[1]],)
    for bus, ratio in zip(buses, (1.0, 1.0125, 1.0), strict=True):
        base_voltage = base.net.res_bus.at[base.mapping.bus_to_pp[bus], "vm_pu"]
        actual_voltage = changed.net.res_bus.at[changed.mapping.bus_to_pp[bus], "vm_pu"]
        assert actual_voltage == pytest.approx(base_voltage * ratio, abs=1e-8)
