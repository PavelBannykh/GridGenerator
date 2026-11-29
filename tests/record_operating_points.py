"""Записать штатную серию M1–M5 для пункта 20 дорожной карты."""

import platform
import subprocess
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandapower as pp
import scipy
from record_baseline import PROFILES, ROOT, SEEDS, write_json

from GridGenerator import generate_grid, get_profile
from GridGenerator.power_flow import (
    PowerFlowIncompleteResultError,
    PowerFlowInvalidVoltageError,
    PowerFlowNonConvergenceError,
    PowerFlowSettings,
    solve_power_flow,
)


def record_case(profile, size, seed, settings):
    grid = generate_grid(size, profile, seed=seed)
    scenario = grid.operating_scenario
    case = {
        "profile": profile.name,
        "bus_count": size,
        "seed": seed,
        "scenario": asdict(scenario),
    }
    try:
        result = solve_power_flow(grid, settings)
    except PowerFlowNonConvergenceError as error:
        return {**case, "status": "nonconvergence", "iterations": error.iterations}
    except PowerFlowIncompleteResultError as error:
        return {**case, "status": "incomplete", "table": error.table, "indices": error.indices}
    except PowerFlowInvalidVoltageError as error:
        return {**case, "status": "invalid_voltage", "voltages_pu": error.voltages_pu}

    net = result.net
    mapping = result.mapping
    demand = result.dispatch.requested_load_mw
    boundary = [
        {
            "bus_id": mapping.pp_to_bus[row.bus].id,
            "p_mw": float(net.res_ext_grid.at[index, "p_mw"]),
            "q_mvar": float(net.res_ext_grid.at[index, "q_mvar"]),
        }
        for index, row in net.ext_grid.iterrows()
        if row.in_service
    ]
    stations = [
        {
            "bus_id": mapping.pp_to_bus[row.bus].id,
            "p_mw": float(net.res_gen.at[index, "p_mw"]),
            "q_mvar": float(net.res_gen.at[index, "q_mvar"]),
        }
        for index, row in net.gen.iterrows()
        if row.in_service
    ]
    balance = result.power_balance
    return {
        **case,
        "status": "admissible" if result.admissible else "inadmissible",
        "iterations": result.iterations,
        "dispatch": asdict(result.dispatch),
        "boundary": boundary,
        "external_p_ratio": sum(row["p_mw"] for row in boundary) / demand if demand else None,
        "external_q_ratio": sum(row["q_mvar"] for row in boundary) / demand if demand else None,
        "stations": stations,
        "power_balance": {**asdict(balance), "residual_mw": balance.residual_mw},
        "voltage_pu_extent": [float(net.res_bus.vm_pu.min()), float(net.res_bus.vm_pu.max())],
        "violations": [asdict(violation) for violation in result.violations],
    }


def main():
    settings = PowerFlowSettings(power_scale=1.0, enforce_q_limits=True)
    sizes = (24, 48)
    report = {
        "format": "grid-operating-points-20-v1",
        "source": {
            "commit": subprocess.check_output(
                ("git", "rev-parse", "HEAD"),
                cwd=ROOT,
                text=True,
            ).strip(),
            "dirty": bool(
                subprocess.check_output(
                    ("git", "status", "--porcelain", "--", "src", "tests/record_operating_points.py"),
                    cwd=ROOT,
                    text=True,
                ).strip()
            ),
            "dirty_scope": ["src", "tests/record_operating_points.py"],
        },
        "platform": platform.platform(),
        "python": platform.python_version(),
        "pandapower": pp.__version__,
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "settings": asdict(settings),
        "seeds": SEEDS,
        "series": [],
    }
    for name in PROFILES:
        profile = get_profile(name)
        for size in sizes:
            cases = [record_case(profile, size, seed, settings) for seed in SEEDS]
            statuses = Counter(case["status"] for case in cases)
            codes = Counter(code for case in cases for code in {issue["code"] for issue in case.get("violations", ())})
            report["series"].append(
                {
                    "profile": name,
                    "bus_count": size,
                    "statuses": dict(statuses),
                    "cases_by_violation_code": dict(sorted(codes.items())),
                    "cases": cases,
                }
            )
            print(name, size, dict(statuses), dict(sorted(codes.items())), flush=True)
    write_json(Path(__file__).parent / "baselines" / "operating_points_20.json", report)


if __name__ == "__main__":
    main()
