from importlib import import_module

import pytest
from conftest import make_bus

from GridGenerator.model import BranchKind, BusType, Grid, Line


@pytest.mark.parametrize(
    "legacy, current, names",
    [
        ("Bus", "bus", ("Bus",)),
        ("Line", "line", ("BranchKind", "Line")),
        ("Grid", "grid", ("Grid", "Cycle", "BusConnections")),
        ("EnumSet", "enum_set", ("BusType",)),
        ("InterfaceSet", "interface_set", ()),
    ],
)
def test_legacy_model_imports_reexport_current_public_classes(legacy, current, names):
    package = import_module("GridGenerator.model")
    old_module = import_module(f"GridGenerator.model.{legacy}")
    new_module = import_module(f"GridGenerator.model.{current}")

    assert old_module is new_module
    for name in names:
        assert getattr(old_module, name) is getattr(new_module, name) is getattr(package, name)


def test_bus_and_branch_keep_network_parameters():
    start = make_bus(1, 110.0, BusType.PQ, p_load=3.0, q_load=4.0)
    end = make_bus(2, 10.0, BusType.PV)
    line = Line(start, end, r=3.0, x=4.0, g=0.0, b=0.0, kt=10 / 110)

    assert start.s_load == 3 + 4j
    assert start.s_load_abs == 5
    assert str(start) == repr(start) == "Узел = 1"
    assert line.square_z == 25
    assert line.is_transformer
    assert str(line) == repr(line) == "Ветвь = 1 - 2"
    assert not hasattr(start, "v_varn")
    assert not hasattr(start, "tg_fi_fix")
    assert not hasattr(line, "i_sq")
    assert not hasattr(line, "p_start")


def test_grid_registers_lines_by_endpoint_and_exposes_cycle_orientation():
    buses = [make_bus(number, 110.0, BusType.PQ) for number in range(1, 4)]
    first, second, third = buses
    first_line = Line(first, second, 1.0, 1.0, 0.0, 0.0, 1.0)
    second_line = Line(second, third, 1.0, 1.0, 0.0, 0.0, 1.0)
    third_line = Line(third, first, 1.0, 1.0, 0.0, 0.0, 1.0)
    grid = Grid(buses, [first_line, second_line, third_line])

    assert grid.connected_lines(first) == [first_line, third_line]
    assert grid.start_connected_lines(first) == [first_line]
    assert grid.end_connected_lines(first) == [third_line]
    assert grid.find_cycle_line(first, second) == (1, first_line)
    assert grid.find_cycle_line(second, first) == (-1, first_line)
    (cycle,) = grid.cycle_list
    assert not hasattr(cycle, "eqvn")
    assert set(line for _, line in cycle.sign_line_list) == set(grid.line_list)
    assert {sign for sign, _ in cycle.sign_line_list} == {cycle.get_sign_by_line(first_line)}

    fourth = make_bus(4, 110.0, BusType.PQ)
    branch = Line(first, fourth, 1.0, 1.0, 0.0, 0.0, 1.0)
    grid.add_bus(fourth)
    grid.add_line(branch)

    assert grid.bus_list[-1] is fourth
    assert grid.line_list[-1] is branch
    assert grid.end_connected_lines(fourth) == [branch]
    with pytest.raises(ValueError, match="Line not found in cycle"):
        cycle.get_sign_by_line(branch)


def test_isolated_registered_bus_has_no_incident_or_directed_lines():
    isolated = make_bus(15, 110.0, BusType.PQ)
    grid = Grid([isolated], [])

    assert grid.connected_lines(isolated) == []
    assert grid.start_connected_lines(isolated) == []
    assert grid.end_connected_lines(isolated) == []
    assert grid.cycle_list == []
    assert list(grid.graph.nodes) == [isolated]


def test_legacy_shunt_transfer_preserves_branch_placement():
    start = make_bus(1, 110.0, BusType.PQ)
    middle = make_bus(2, 110.0, BusType.PQ)
    end = make_bus(3, 110.0, BusType.PQ)
    ordinary = Line(start, middle, 1.0, 1.0, 0.2, -0.4, 1.0)
    transformer = Line(middle, end, 1.0, 1.0, 0.3, 0.2, 1.0, kind=BranchKind.TRANSFORMER)
    grid = Grid([start, middle, end], [ordinary, transformer])

    with pytest.warns(DeprecationWarning, match="transfer_shunt_to_buses"):
        grid.transfer_shunt_to_buses()

    assert (start.g_sh, start.b_sh) == pytest.approx((0.1, -0.2))
    assert (middle.g_sh, middle.b_sh) == pytest.approx((0.4, 0.0))
    assert (end.g_sh, end.b_sh) == (0.0, 0.0)
    assert (ordinary.g, ordinary.b, transformer.g, transformer.b) == (0.0, 0.0, 0.0, 0.0)
