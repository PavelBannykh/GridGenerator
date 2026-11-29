import cmath
import math
from random import Random

import pandapower as pp
import pytest
from conftest import make_bus

from GridGenerator import GridProfile, TransformerConfig, VoltageLevelConfig, generate_grid
from GridGenerator.model import BusType, Grid, Line
from GridGenerator.pandapower_converter import grid_to_pandapower
from GridGenerator.pandapower_export import export_grid_pandapower
from GridGenerator.parameters import create_transformer_line
from GridGenerator.power_flow import PowerFlowResult, PowerFlowSettings
from GridGenerator.transformer_catalog import THREE_WINDING_220_110_11, transformer_passport_for


def run_power_flow(net, mapping):
    pp.runpp(net, tolerance_mva=1e-10, max_iteration=100, numba=False)
    assert net.converged
    return PowerFlowResult(net, mapping, PowerFlowSettings())


def equipment_observables(result, lines):
    return [
        value
        for line in lines
        for value in (
            result.branch(line).i_start,
            result.branch(line).i_end,
            result.branch(line).loading_percent,
            result.net.res_trafo.at[result.mapping.line_to_pp[line], "loading_percent"],
        )
    ]


def assert_equipment_base_invariance(grid, lines):
    observed = []
    for sn_mva in (10, 100, 1000):
        net, mapping = grid_to_pandapower(grid, sn_mva=sn_mva)
        assert net.trafo.sn_mva.tolist() == [line.rated_mva for line in lines]
        observed.append(equipment_observables(run_power_flow(net, mapping), lines))
    assert all(math.isfinite(value) and value > 0 for value in observed[0])
    for values in observed[1:]:
        assert values == pytest.approx(observed[0], rel=1e-8, abs=1e-10)


def assert_branch_equations(result, line):
    def voltage(bus):
        row = result.net.res_bus.loc[result.mapping.bus_to_pp[bus]]
        return cmath.rect(bus.u_nom * row.vm_pu, math.radians(row.va_degree))

    start, end = voltage(line.start_bus), voltage(line.end_bus)
    current = (start - end / line.kt) / complex(line.r, line.x)
    expected_start = start * current.conjugate() + abs(start) ** 2 * complex(line.g, line.b)
    expected_end = -end * (current / line.kt).conjugate()
    branch = result.branch(line)
    assert complex(branch.p_start, branch.q_start) == pytest.approx(expected_start, abs=1e-7)
    assert complex(branch.p_end, branch.q_end) == pytest.approx(expected_end, abs=1e-7)


def assert_no_load_passport_results(net, mapping, equipment_id, line, expected_mva):
    net.load.loc[:, "in_service"] = False
    result = run_power_flow(net, mapping)
    assert complex(net.res_ext_grid.p_mw.sum(), net.res_ext_grid.q_mvar.sum()) == pytest.approx(
        expected_mva,
        abs=1e-9,
    )
    assert result.branch(line).i_start == pytest.approx(
        abs(expected_mva) / (math.sqrt(3) * line.start_bus.u_nom),
        abs=1e-9,
    )
    expected_loading = 100 * abs(expected_mva) / line.rated_mva
    assert result.transformer_loading_percent(equipment_id) == pytest.approx(expected_loading, abs=1e-8)
    net.load.loc[:, "in_service"] = True


def assert_switching_removes_equivalent(grid, equipment_id, lines, high, *, star_bus=None):
    high.g_sh, high.b_sh = 1e-6, 2e-6
    net, mapping = grid_to_pandapower(grid)
    before = equipment_observables(run_power_flow(net, mapping), lines)
    rows = [mapping.line_to_pp[line] for line in lines]
    shunts = [mapping.line_shunt_to_pp[line] for line in lines if line in mapping.line_shunt_to_pp]
    assert shunts
    mapping.set_transformer_in_service(net, equipment_id, False)
    assert not net.trafo.loc[rows, "in_service"].any()
    assert not net.shunt.loc[shunts, "in_service"].any()
    if star_bus is not None:
        assert not net.bus.at[mapping.bus_to_pp[star_bus], "in_service"]
    switched = run_power_flow(net, mapping)
    assert [switched.branch(line).i_start for line in lines] == [0.0] * len(lines)
    assert switched.transformer_loading_percent(equipment_id) == 0.0
    assert net.res_shunt.loc[shunts, ["p_mw", "q_mvar"]].to_numpy().tolist() == [[0.0, 0.0]] * len(shunts)
    expected = complex(high.g_sh, high.b_sh) * high.u_nom**2
    assert complex(net.res_ext_grid.p_mw.sum(), net.res_ext_grid.q_mvar.sum()) == pytest.approx(expected, abs=1e-9)

    disconnected = grid.without_equipment(equipment_id)
    removed_net, removed_mapping = grid_to_pandapower(disconnected)
    run_power_flow(removed_net, removed_mapping)
    assert removed_net.trafo.empty
    assert len(removed_net.shunt) == 1
    if star_bus is not None:
        assert star_bus not in removed_mapping.bus_to_pp
    assert complex(removed_net.res_ext_grid.p_mw.sum(), removed_net.res_ext_grid.q_mvar.sum()) == pytest.approx(
        expected,
        abs=1e-9,
    )

    mapping.set_transformer_in_service(net, equipment_id, True)
    assert net.trafo.loc[rows, "in_service"].all()
    assert net.shunt.loc[shunts, "in_service"].all()
    if star_bus is not None:
        assert net.bus.at[mapping.bus_to_pp[star_bus], "in_service"]
    assert equipment_observables(run_power_flow(net, mapping), lines) == pytest.approx(before, rel=1e-8, abs=1e-10)


def test_real_two_winding_passport_reproduces_rating_losses_and_current():
    passport = transformer_passport_for(10, 0.4, distribution="A")
    assert not passport.synthetic
    high = make_bus(1, 10, BusType.VD)
    low = make_bus(2, 0.4, BusType.PQ, p_load=0.3, q_load=0.12)
    config = TransformerConfig(10, 0.4, transformer_passports=(passport,))
    line = create_transformer_line(high, low, config, rng=Random(42))
    line.equipment_id = 17
    grid = Grid([high, low], [line])
    assert line.r == pytest.approx(1.05)
    assert line.x == pytest.approx(math.sqrt(5.5**2 - 1.05**2))
    net, mapping = grid_to_pandapower(grid, sn_mva=10)
    row = net.trafo.loc[mapping.line_to_pp[line]]
    assert (row.vn_hv_kv, row.vn_lv_kv, row.sn_mva) == (10, 0.4, 1)
    assert (row.vk_percent, row.vkr_percent) == pytest.approx((5.5, 1.05))
    assert net.shunt.at[mapping.line_shunt_to_pp[line], "p_mw"] == pytest.approx(0.0014)
    assert_no_load_passport_results(net, mapping, 17, line, 0.0014 + 0j)
    assert_branch_equations(run_power_flow(net, mapping), line)
    assert_equipment_base_invariance(grid, [line])
    assert_switching_removes_equivalent(grid, 17, [line], high)


def short_circuit_impedance(uk_percent, loss_kw, uk_base, loss_base):
    resistance = loss_kw / 1000 * (230 / loss_base) ** 2
    magnitude = uk_percent / 100 * 230**2 / uk_base
    return complex(resistance, math.sqrt(magnitude**2 - resistance**2))


def test_real_three_winding_sample_reproduces_every_pair_and_switches_the_complete_equivalent():
    passport = THREE_WINDING_220_110_11
    assert not passport.synthetic
    high = make_bus(1, 230, BusType.VD)
    medium = make_bus(2, 121, BusType.PQ, p_load=15, q_load=4)
    low = make_bus(3, 11, BusType.PQ, p_load=8, q_load=3)
    for bus in (high, medium, low):
        bus.site_id = 9
    grid = Grid([high, medium, low], [])
    group = grid.add_three_winding_transformer(high, medium, low, passport, equipment_id=18)
    net, mapping = grid_to_pandapower(grid, sn_mva=10)
    rows = net.trafo.loc[[mapping.line_to_pp[line] for line in group.branches]]
    assert rows.sn_mva.tolist() == [125, 125, 63]
    assert rows.vn_hv_kv.tolist() == [230, 230, 230]
    assert rows.vn_lv_kv.tolist() == [230, 121, 11]

    legs_hv = []
    for row in rows.itertuples():
        base_ohm = 230**2 / row.sn_mva
        resistance = row.vkr_percent / 100 * base_ohm
        magnitude = row.vk_percent / 100 * base_ohm
        reactance = math.copysign(math.sqrt(magnitude**2 - resistance**2), magnitude)
        legs_hv.append(complex(resistance, reactance))
    assert legs_hv[1].imag < 0
    for (first, second), expected, pk, loss_base in (
        ((0, 1), short_circuit_impedance(11, 315, 125, 125), 315, 125),
        ((0, 2), short_circuit_impedance(45, 280, 125, 63), 280, 63),
        ((1, 2), short_circuit_impedance(28, 275, 125, 63), 275, 63),
    ):
        impedance = legs_hv[first] + legs_hv[second]
        assert impedance == pytest.approx(expected, rel=1e-12)
        assert impedance.real * (loss_base / 230) ** 2 * 1000 == pytest.approx(pk)

    shunt = net.shunt.loc[mapping.line_shunt_to_pp[group.branches[0]]]
    assert shunt.bus == mapping.bus_to_pp[high]
    assert shunt.p_mw == pytest.approx(0.065)
    expected_q0 = math.sqrt((125 * 0.004) ** 2 - 0.065**2)
    assert shunt.q_mvar == pytest.approx(expected_q0)
    assert_no_load_passport_results(net, mapping, 18, group.branches[0], complex(0.065, expected_q0))
    result = run_power_flow(net, mapping)
    for line in group.branches:
        assert_branch_equations(result, line)
    for terminal, line in zip((medium, low), group.branches[1:], strict=True):
        branch = result.branch(line)
        assert (branch.p_start, branch.q_start) == pytest.approx((-terminal.p_load, -terminal.q_load), abs=1e-7)
    expected_loading = max(
        100 * math.sqrt(3) * result.branch(line).i_start * voltage / rating
        for line, voltage, rating in zip(group.branches, (230, 121, 11), (125, 125, 63), strict=True)
    )
    assert result.transformer_loading_percent(18) == pytest.approx(expected_loading)
    assert sum(result.branch(line).p_end for line in group.branches) == pytest.approx(0, abs=1e-8)
    assert sum(result.branch(line).q_end for line in group.branches) == pytest.approx(0, abs=1e-8)
    assert_equipment_base_invariance(grid, group.branches)
    assert_switching_removes_equivalent(grid, 18, group.branches, high, star_bus=group.star_bus)


def test_nameplate_voltages_and_network_neutral_ratio_are_independent():
    passport = transformer_passport_for(220, 110)
    high = make_bus(1, 220, BusType.VD)
    low = make_bus(2, 110, BusType.PQ)
    config = TransformerConfig(220, 110, transformer_passports=(passport,))
    line = create_transformer_line(high, low, config, rng=Random(42))
    assert line.kt == 110 / 220
    assert line.r == pytest.approx((0.315 / 125) * 220**2 / 125)
    net, mapping = grid_to_pandapower(Grid([high, low], [line]))
    row = net.trafo.loc[mapping.line_to_pp[line]]
    assert (row.vn_hv_kv, row.vn_lv_kv, row.sn_mva) == (230, 121, 125)
    result = run_power_flow(net, mapping)
    assert net.res_bus.at[mapping.bus_to_pp[low], "vm_pu"] == pytest.approx(1, abs=1e-9)
    assert_branch_equations(result, line)

    line.kt *= 1.025
    net, mapping = grid_to_pandapower(Grid([high, low], [line]))
    run_power_flow(net, mapping)
    assert net.res_bus.at[mapping.bus_to_pp[low], "vm_pu"] == pytest.approx(1.025, abs=1e-9)
    low.p_load, low.q_load = 20, 5
    net, mapping = grid_to_pandapower(Grid([high, low], [line]))
    assert_branch_equations(run_power_flow(net, mapping), line)


def test_generator_builds_complete_catalogue_apparatus_for_a_three_winding_profile():
    profile = GridProfile(
        voltage_levels=[VoltageLevelConfig(voltage_kv=kv, load_p_mw=(0.3, 0.3)) for kv in (220, 110, 10)],
        slack_voltage_kv=220,
        transformers=[
            TransformerConfig(
                220,
                110,
                third_kv=10,
                fraction=0.5,
                transformer_passports=(THREE_WINDING_220_110_11,),
            )
        ],
    )
    grid = generate_grid(12, profile, seed=42)
    assert len(grid.transformer_groups) == 2
    assert len(grid.bus_list) == 14
    net, mapping = grid_to_pandapower(grid)
    result = run_power_flow(net, mapping)
    for equipment_id, group in grid.transformer_groups.items():
        assert {terminal.site_id for terminal in group.terminals} == {group.site_id}
        assert group.star_bus.site_id == group.site_id
        assert mapping.transformer_branches(equipment_id) == group.branches
        assert [net.trafo.at[mapping.line_to_pp[line], "sn_mva"] for line in group.branches] == [125, 125, 63]
        assert result.transformer_loading_percent(equipment_id) > 0


def test_legacy_transformer_json_keeps_undefined_loading_and_solvable_ac(tmp_path):
    start = make_bus(1, 110, BusType.VD)
    end = make_bus(2, 10, BusType.PQ, p_load=5, q_load=2)
    line = Line(start, end, 1, 5, 0, 0, 10 / 110, equipment_id=99)
    grid = Grid([start, end], [line])
    result = run_power_flow(*grid_to_pandapower(grid))
    assert result.branch(line).loading_percent is None
    assert result.transformer_loading_percent(99) is None
    path = export_grid_pandapower(grid, tmp_path / "unrated.json")
    net = pp.from_json(str(path))
    pp.runpp(net, tolerance_mva=1e-10, numba=False)

    assert net.converged
    (row,) = net.res_trafo.itertuples()
    assert row.i_hv_ka > 0 and row.i_lv_ka > 0
    assert math.isnan(row.loading_percent)
