import pytest

pytest.importorskip("pandapower")

from record_acceptance import SEEDS, reasons, summarize_group


def _record(*codes, error=None, accepted=None, protected=False, isolated=()):
    converged = error is None
    row = dict(
        converged=converged,
        admissible=converged and not codes,
        violations=[{"code": code} for code in codes],
    )
    if error:
        row["error_type"] = error
    if accepted is not None:
        row.update(
            key=("circuit", 1),
            protected=protected,
            accepted=accepted,
            unserved_buses=isolated,
            matches_expected=converged,
        )
    return row


def test_acceptance_summary_uses_all_runs_and_counts_reason_once_per_run():
    screens = [{"seed": seed, "structure": {"connected": True}, "scenarios": {"nominal": _record()}} for seed in SEEDS]
    screens[2]["scenarios"]["nominal"] = _record("voltage_limit", "voltage_limit", "external_q_limit")
    screens[7]["scenarios"]["nominal"] = _record(error="PowerFlowNonConvergenceError")

    summary = summarize_group(screens, [])
    assert summary["scenarios"]["nominal"] == {
        "total": 10,
        "converged": 9,
        "admissible": 8,
        "expected_total": 10,
        "pending": 0,
        "converged_fraction_of_expected": 0.9,
        "admissible_fraction_of_expected": 0.8,
        "reasons": {"PowerFlowNonConvergenceError": 1, "external_q_limit": 1, "voltage_limit": 1},
        "not_converged_seeds": [SEEDS[7]],
        "not_admissible_seeds": [SEEDS[2], SEEDS[7]],
    }
    assert len(summary["structure"]) == 10
    unfinished = summarize_group(screens[:-1], [])["scenarios"]["nominal"]
    assert unfinished["expected_total"] == 10
    assert unfinished["pending"] == 1
    assert unfinished["admissible_fraction_of_expected"] == 0.7


def test_outage_summary_uses_eligible_catalog_and_leaves_diagnostics_separate():
    contingency = [
        {
            "seed": 1,
            "outages": [
                _record(accepted=True, protected=True),
                _record(error="PowerFlowNonConvergenceError", accepted=False, protected=True, isolated=(7,)),
                _record("unserved_load", accepted=True, isolated=(5,)),
            ],
        },
        {"seed": 42, "outages": None},
    ]
    summary = summarize_group([], contingency)["n1"]
    assert summary["screened_seeds"] == 2
    assert summary["eligible_seeds"] == [1]
    assert summary["ineligible_seeds"] == [42]
    assert summary["protected"] == {
        "total": 2,
        "converged": 1,
        "admissible": 1,
        "accepted": 1,
        "matches_expected": 1,
        "with_load_loss": 1,
        "reasons": {"PowerFlowNonConvergenceError": 1},
        "failures": [{"seed": 1, "key": ("circuit", 1), "reasons": {"PowerFlowNonConvergenceError": 1}}],
    }
    assert summary["diagnostic"]["total"] == summary["diagnostic"]["accepted"] == 1
    assert summary["diagnostic"]["admissible"] == 0
    assert reasons(contingency[0]["outages"]) == {"PowerFlowNonConvergenceError": 1, "unserved_load": 1}


def test_a_24_seed42_nominal_solves_inside_active_balance_floor():
    from GridGenerator import generate_grid, get_profile
    from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow

    result = solve_power_flow(generate_grid(24, get_profile("A"), seed=42), PowerFlowSettings(enforce_q_limits=True))
    assert abs(result.power_balance.residual_mw) <= 1e-6
    assert result.admissible


def test_stress_requires_the_planned_code_bound_and_numeric_limit(monkeypatch):
    from dataclasses import replace

    import record_stress_acceptance as stress

    results = []
    solve = stress.solve_power_flow

    def capture(*args, **kwargs):
        result = solve(*args, **kwargs)
        results.append(result)
        return result

    monkeypatch.setattr(stress, "solve_power_flow", capture)
    assert stress.external_p_control("M5")["passed"]
    base, outaged = results
    expected = next(v for v in outaged.violations if v.code == "external_p_limit" and v.bound == "upper")
    for other_violation in (
        replace(expected, code="external_q_limit"),
        replace(expected, bound="lower"),
        replace(expected, limit=expected.limit - 1),
    ):
        alternative = replace(outaged, violations=(other_violation,))
        replay = iter((base, alternative))
        monkeypatch.setattr(stress, "solve_power_flow", lambda *args, replay=replay, **kwargs: next(replay))
        report = stress.external_p_control("M5")
        assert report["actual"]["converged"]
        assert not report["passed"]
