from dataclasses import replace

import pytest

from conftest import make_bus
from GridGenerator import OperatingScenario
from GridGenerator import contingencies
from GridGenerator.contingencies import (
    InadmissibleBaseCaseError, UnsupportedContingencyGridError, catalog_contingencies, study_contingencies,
)
from GridGenerator.line_catalog import OVERHEAD_110_KV
from GridGenerator.model import BusType, Grid, Line
from GridGenerator.power_flow import PowerFlowNonConvergenceError, PowerFlowSettings


def _radial_case():
    source = make_bus(1, 110, BusType.VD)
    midpoint = make_bus(2, 110, BusType.PQ, p_load=5, q_load=1)
    end = make_bus(3, 110, BusType.PQ, p_load=11, q_load=2)
    passport = OVERHEAD_110_KV[0]
    branches = [
        Line(
            start, stop, passport.r0_ohm_per_km * 10, passport.x0_ohm_per_km * 10,
            0, passport.b0_siemens_per_km * 10, 1, circuit_id=index,
            passport=passport, length_km=10,
        )
        for index, (start, stop) in enumerate(((source, midpoint), (midpoint, end)), 1)
    ]
    scenario = OperatingScenario(source.id, (0., 1.1), (-1., 1.), 1., 0.)
    return Grid([source, midpoint, end], branches, operating_scenario=scenario,
                contingency_protection=frozenset())


def test_contingency_catalog_rejects_unmarked_grid_and_predicts_distinct_islands():
    with pytest.raises(UnsupportedContingencyGridError):
        catalog_contingencies(Grid([], []))
    grid = _radial_case()
    first, second = catalog_contingencies(grid)
    assert first.key == ("circuit", 1)
    assert first.expected_unserved_bus_ids == (2, 3)
    assert first.affected_bus_ids == (1, 2, 3)
    assert second.key == ("circuit", 2)
    assert second.expected_unserved_bus_ids == (3,)
    assert second.affected_bus_ids == (2, 3)


def test_contingency_study_retains_structural_loss_on_typed_solver_error(monkeypatch):
    pytest.importorskip("pandapower")
    grid = _radial_case()
    original = contingencies.solve_power_flow

    def simulated_numerical_failure(grid, settings, **kwargs):
        if settings.contingency and not failures:
            failures.append(True)
            raise PowerFlowNonConvergenceError(100)
        return original(grid, settings, **kwargs)

    failures = []
    monkeypatch.setattr(contingencies, "solve_power_flow", simulated_numerical_failure)
    study = study_contingencies(grid)
    assert study.base.admissible
    first, second = study.results
    assert isinstance(first.error, PowerFlowNonConvergenceError)
    assert first.unserved_bus_ids == (2, 3)
    assert first.unserved_load_mw == 16
    assert first.served_load_mw is None
    assert not first.accepted
    assert second.power_flow.settings.contingency and second.power_flow.settings.enforce_q_limits
    assert second.matches_expected_outage and second.accepted
    assert second.served_load_mw == pytest.approx(5)
    assert second.unserved_load_mw == pytest.approx(11)
    assert dict(second.voltage_pu).keys() == {1, 2}
    assert all(study.base.net.line.in_service)
    assert list(second.power_flow.net.line.in_service) == [True, False]


def test_contingency_study_requires_admissible_nominal_solution():
    pytest.importorskip("pandapower")
    grid = _radial_case()
    grid.operating_scenario = replace(grid.operating_scenario, external_p_ratio=(0., .5))
    with pytest.raises(InadmissibleBaseCaseError) as caught:
        study_contingencies(grid, PowerFlowSettings(contingency=True))
    result = caught.value.result
    assert result is not None and not result.settings.contingency
    assert {violation.code for violation in result.violations} == {"external_p_limit"}
