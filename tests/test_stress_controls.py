import pytest
import record_stress_acceptance as stress

from GridGenerator import PROFILE_CATALOG
from GridGenerator.power_flow import PowerFlowNonConvergenceError


@pytest.fixture(autouse=True)
def require_pandapower():
    pytest.importorskip("pandapower")


@pytest.mark.parametrize("name", PROFILE_CATALOG)
def test_fixed_dispatch_exceeds_the_planned_external_p_ceiling(name):
    case = stress.external_p_control(name)
    assert case["passed"], case
    assert case["base"]["admissible"] and case["actual"]["converged"]
    assert case["observed_excess_mw"] > 0
    assert case["expectation"]["ceiling_reduction_fraction_of_demand"] == 0.05


@pytest.mark.parametrize("name", ["M4", "M5"])
def test_opening_a_radial_feed_loses_the_independently_specified_demand(name):
    case = stress.radial_feed_control(name)
    assert case["passed"], case
    assert case["actual"]["converged"]
    assert case["unserved_load_mw"] > 0
    assert case["unserved_bus_ids"] == case["expectation"]["bus_ids"]


@pytest.mark.parametrize("name", ["M3", "M4"])
def test_missing_inductive_compensation_breaks_the_q_floor_at_minimum_load(name):
    case = stress.insufficient_compensation_control(name)
    assert case["passed"], case
    assert case["actual"]["converged"]
    assert case["external_q_deficit_mvar"] > 0


def test_nonconvergence_cannot_match_a_planned_stress_violation(monkeypatch):
    solve = stress.solve_power_flow

    def fail_only_stressed_state(grid, settings, **kwargs):
        if not settings.dispatch_enabled:
            raise PowerFlowNonConvergenceError(settings.max_iterations, 8)
        return solve(grid, settings, **kwargs)

    monkeypatch.setattr(stress, "solve_power_flow", fail_only_stressed_state)
    case = stress.external_p_control("M1")
    assert case["expectation"]["code"] == "external_p_limit"
    assert case["actual"]["error_type"] == "PowerFlowNonConvergenceError"
    assert case["actual"]["iterations"] == 8
    assert not case["passed"]
