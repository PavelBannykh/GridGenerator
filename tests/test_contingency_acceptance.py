import pytest
from conftest import snapshot
from record_contingency_acceptance import diagnostic_grid

from GridGenerator.contingencies import catalog_contingencies, study_contingencies


def test_parallel_circuits_operate_independently_and_maintain_the_full_load():
    grid = diagnostic_grid()
    original = snapshot(grid)
    study = study_contingencies(grid)
    assert study.base.admissible
    assert study.base.settings.enforce_q_limits
    protected = [item for item in study.results if item.case.protected]
    assert [item.case.key for item in protected] == [("circuit", 1), ("circuit", 2)]
    circuits = {line.circuit_id: line for line in grid.line_list if not line.is_transformer}
    assert circuits[1].route_id == circuits[2].route_id
    for outage in protected:
        circuit_id = outage.case.key[1]
        twin_id = 3 - circuit_id
        power = outage.power_flow
        assert outage.accepted and outage.unserved_load_mw == 0
        assert outage.requested_load_mw == outage.served_load_mw == 23
        assert not outage.case.expected_unserved_bus_ids
        assert power.settings.contingency
        assert power.branch(circuits[circuit_id]).i_start == 0
        twin = power.branch(circuits[twin_id])
        assert twin.i_start > study.base.branch(circuits[twin_id]).i_start
        assert twin.loading_percent < 100
        assert all(0.90 <= voltage <= 1.10 for _, voltage in outage.voltage_pu)
    assert original == snapshot(grid)


def test_radial_and_three_winding_interruptions_match_predicted_mw_and_buses():
    grid = diagnostic_grid()
    case_by_key = {case.key: case for case in catalog_contingencies(grid)}
    assert case_by_key["circuit", 3].expected_unserved_bus_ids == (5,)
    assert case_by_key["equipment", 1].expected_unserved_bus_ids == (3, 4)
    assert case_by_key["equipment", 1].affected_site_ids == (2,)
    study = study_contingencies(grid)
    by_key = {outage.case.key: outage for outage in study.results}
    for key, expected_mw, served_mw in ((("circuit", 3), 6, 17), (("equipment", 1), 17, 6)):
        outage = by_key[key]
        assert not outage.case.protected
        assert outage.accepted and outage.matches_expected_outage
        assert outage.unserved_bus_ids == case_by_key[key].expected_unserved_bus_ids
        assert outage.unserved_load_mw == expected_mw
        assert outage.served_load_mw == served_mw
        lost = [v for v in outage.power_flow.violations if v.code == "unserved_load" and v.unit == "MW"]
        assert sum(v.value for v in lost) == pytest.approx(expected_mw)

    group = grid.transformer_groups[1]
    power = by_key["equipment", 1].power_flow
    for line in group.branches:
        index = power.mapping.line_to_pp[line]
        assert not power.net.trafo.at[index, "in_service"]
        assert power.branch(line).loading_percent == 0
    assert not power.net.bus.at[power.mapping.bus_to_pp[group.star_bus], "in_service"]
    shunts = [power.mapping.line_shunt_to_pp[line] for line in group.branches if line in power.mapping.line_shunt_to_pp]
    assert shunts
    assert all(not power.net.shunt.at[index, "in_service"] for index in shunts)
