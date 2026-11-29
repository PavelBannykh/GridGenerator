import pickle

import pytest

from GridGenerator import generate_grid, get_profile
from GridGenerator.line_equivalents import line_pi_parameters


@pytest.mark.parametrize("name", ["M3", "M4", "M5"])
def test_reactive_plan_installed_from_local_charging_and_preserved(name):
    grid = generate_grid(24, get_profile(name), seed=42)
    plan = grid.reactive_plan
    assert pickle.loads(pickle.dumps(grid)).reactive_plan == plan
    by_bus = {bank.bus_id: bank for bank in plan.reactors}
    for line in grid.line_list:
        if line.is_transformer or line.start_bus.u_nom < 500:
            continue
        _, admittance = line_pi_parameters(line)
        local_mvar = admittance.imag * line.start_bus.u_nom**2 / 2
        for bus in (line.start_bus, line.end_bus):
            bank = by_bus[bus.id]
            assert bank.max_steps * bank.step_mvar >= local_mvar
    for tap in plan.tap_changers:
        assert tap.min_position < tap.neutral < tap.max_position
        assert tap.initial_position == tap.neutral

    equipment_id = plan.tap_changers[0].equipment_id
    changed_grid = grid.without_equipment(equipment_id)
    assert all(tap.equipment_id != equipment_id for tap in changed_grid.reactive_plan.tap_changers)
    assert changed_grid.reactive_plan.reactors == plan.reactors
    assert grid.reactive_plan == plan
