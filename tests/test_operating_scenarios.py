import pickle
from dataclasses import replace

import pytest

from GridGenerator import generate_grid
from GridGenerator.model import BusType, Grid, SiteRole
from GridGenerator.profiles import get_profile


@pytest.mark.parametrize(
    ("name", "p_ratio", "q_ratio", "boundary_role"),
    [
        ("M1", (0.0, 0.60), (-0.20, 0.30), SiteRole.SUPPLY),
        ("M2", (-0.25, 0.40), (-0.20, 0.30), SiteRole.INTERTIE),
        ("M3", (-0.35, 0.35), (-0.25, 0.25), SiteRole.INTERTIE),
        ("M4", (-0.40, 0.40), (-0.25, 0.25), SiteRole.INTERTIE),
        ("M5", (0.80, 1.10), (-0.20, 0.45), SiteRole.SUPPORT),
        ("A", (0.80, 1.10), (-0.20, 0.45), SiteRole.INTERTIE),
        ("B", (0.80, 1.10), (-0.20, 0.45), SiteRole.INTERTIE),
        ("C", (0.80, 1.10), (-0.20, 0.45), SiteRole.INTERTIE),
        ("simple_110", (0.80, 1.10), (-0.20, 0.45), SiteRole.INTERTIE),
    ],
)
def test_generated_nominal_scenario_preserves_load_sites(name, p_ratio, q_ratio, boundary_role):
    profile = get_profile(name)
    grid = generate_grid(24, profile, seed=42)
    legacy = generate_grid(24, replace(profile, operating_scenario=None), seed=42)
    scenario = grid.operating_scenario
    assert scenario.external_p_ratio == p_ratio
    assert scenario.external_q_ratio == q_ratio
    assert legacy.operating_scenario is None
    assert grid.routes == legacy.routes
    buses = {bus.id: bus for bus in grid.bus_list}
    active = {bus.id for bus in grid.bus_list if bus.p_load > 0}
    assert active == {bus.id for bus in legacy.bus_list if bus.p_load > 0}
    assert all(SiteRole.LOAD in grid.sites[buses[id].site_id].roles for id in active)
    boundary = buses[scenario.boundary_bus_id]
    assert boundary.type == BusType.VD
    assert grid.sites[boundary.site_id].roles.issuperset({boundary_role, SiteRole.SOURCE})
    assert sum(bus.p_load for bus in grid.bus_list) <= sum(bus.p_load for bus in legacy.bus_list)
    for capability in scenario.generators:
        bus = buses[capability.bus_id]
        assert bus.type == BusType.PV
        assert bus.id != boundary.id
        assert 0 <= bus.p_gen <= capability.p_max_mw
        assert (bus.q_min, bus.q_max) == (capability.q_min_mvar, capability.q_max_mvar)
        assert SiteRole.SOURCE in grid.sites[bus.site_id].roles
    if name == "M5":
        assert scenario.generators == ()
        assert all(buses[id].u_nom == 110 for id in active)


def test_scenario_explicit_scaling_and_pickle():
    assert Grid([], []).operating_scenario is None
    profile = get_profile("M1")
    grid = generate_grid(24, profile, seed=13)
    scaled = generate_grid(24, profile.scaled_powers(0.45).scaled_powers(0.5), seed=13)
    assert sum(bus.p_load for bus in scaled.bus_list) == pytest.approx(0.225 * sum(bus.p_load for bus in grid.bus_list))
    assert sum(item.p_max_mw for item in scaled.operating_scenario.generators) == pytest.approx(
        0.225 * sum(item.p_max_mw for item in grid.operating_scenario.generators)
    )
    assert pickle.loads(pickle.dumps(grid)).operating_scenario == grid.operating_scenario
    assert grid.without_equipment(grid.line_list[-1].equipment_id).operating_scenario == grid.operating_scenario
    idle = generate_grid(24, profile.scaled_powers(0), seed=13)
    assert all(bus.p_load == bus.q_load == bus.p_gen == 0 for bus in idle.bus_list)
    assert idle.operating_scenario.generators == ()
