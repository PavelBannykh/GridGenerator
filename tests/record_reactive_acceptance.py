"""Записать регулируемую и контрольную серии AC для пункта 21 дорожной карты."""

import json
import platform
import subprocess
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from math import isfinite, sqrt
from pathlib import Path

import numpy as np
import pandapower as pp
import scipy
from record_baseline import PROFILES, ROOT, SEEDS, write_json

from GridGenerator import generate_grid, get_profile
from GridGenerator.power_flow import PowerFlowError, PowerFlowSettings, solve_power_flow


def number(value):
    return float(value) if isfinite(value) else None


def thermal_extents(result):
    worst = {"line": None, "transformer": None}
    for line, index in result.mapping.line_to_pp.items():
        branch = result.branch(line)
        if branch.loading_percent is None:
            continue
        terminals = [("start", branch.i_start), ("end", branch.i_end)]
        if line.is_transformer:
            kind = "transformer"
            row = result.net.trafo.loc[index]
            start, end = ("hv", "lv") if line.start_bus.u_nom >= line.end_bus.u_nom else ("lv", "hv")
            ratings = [line.rated_mva / (sqrt(3) * row[f"vn_{side}_kv"]) for side in (start, end)]
            if line.winding_index is not None:
                terminals = terminals[:1]
                ratings = ratings[:1]
        else:
            kind = "line"
            terminals = [(branch.peak_section_terminal, branch.i_section_max)]
            ratings = [line.ampacity_ka]
        if worst[kind] is None or branch.loading_percent > worst[kind]["loading_percent"]:
            (side, current), rating = max(zip(terminals, ratings, strict=True), key=lambda x: x[0][1] / x[1])
            worst[kind] = dict(
                bus_ids=[line.start_bus.id, line.end_bus.id],
                terminal=side,
                circuit_id=line.circuit_id,
                equipment_id=line.equipment_id,
                winding_index=line.winding_index,
                section=branch.peak_section,
                current_ka=current,
                rated_current_ka=rating,
                rated_mva=line.rated_mva,
                loading_percent=branch.loading_percent,
            )
    return worst


def record_case(job):
    (name, size, seed, scale, enforce_q_limits, reactive_control) = job
    settings = PowerFlowSettings(
        load_scale=scale,
        generation_scale=1.0,
        enforce_q_limits=enforce_q_limits,
        reactive_control=reactive_control,
    )
    grid = generate_grid(size, get_profile(name), seed=seed)
    case = dict(profile=name, bus_count=size, seed=seed, settings=asdict(settings))
    try:
        result = solve_power_flow(grid, settings)
    except PowerFlowError as error:
        return {**case, "status": "solver_error", "error_type": type(error).__name__, "detail": str(error)}

    net, mapping = result.net, result.mapping
    voltages = [float(value) for value in result.physical_bus_voltages_pu if isfinite(value)]
    dispatch = result.dispatch
    boundary = [
        dict(
            bus_id=mapping.pp_to_bus[row.bus].id,
            p_mw=number(net.res_ext_grid.at[i, "p_mw"]),
            q_mvar=number(net.res_ext_grid.at[i, "q_mvar"]),
            setpoint_pu=float(row.vm_pu),
        )
        for i, row in net.ext_grid.iterrows()
        if row.in_service
    ]
    stations = [
        dict(
            bus_id=mapping.pp_to_bus[row.bus].id,
            p_mw=number(net.res_gen.at[i, "p_mw"]),
            q_mvar=number(net.res_gen.at[i, "q_mvar"]),
            q_min_mvar=float(row.min_q_mvar),
            q_max_mvar=float(row.max_q_mvar),
            setpoint_pu=float(row.vm_pu),
            voltage_pu=number(net.res_bus.at[row.bus, "vm_pu"]),
        )
        for i, row in net.gen.iterrows()
        if row.in_service
    ]
    shunts = [
        dict(
            bus_id=bus_id,
            kind=kind,
            q_mvar=number(net.res_shunt.at[i, "q_mvar"]),
            step_mvar=float(net.shunt.at[i, "q_mvar"]),
            max_steps=int(net.shunt.at[i, "max_step"]),
        )
        for kind, registry in (("reactor", mapping.reactor_to_pp), ("capacitor", mapping.capacitor_to_pp))
        for bus_id, i in registry.items()
    ]
    q_supply = sum(float(table.q_mvar.sum()) for table in (net.res_ext_grid, net.res_gen, net.res_sgen))
    q_demand = float((net.load.q_mvar * net.load.scaling).sum())
    q_served = float(net.res_load.q_mvar.sum())
    q_shunts = float(net.res_shunt.q_mvar.sum())
    q_branches = float(net.res_line.ql_mvar.sum() + net.res_trafo.ql_mvar.sum())
    return {
        **case,
        "status": "admissible" if result.admissible else "inadmissible",
        "iterations": result.iterations,
        "voltage_pu_extent": [min(voltages), max(voltages)],
        "boundary": boundary,
        "stations": stations,
        "dispatch": asdict(dispatch),
        "served_load_mw": result.power_balance.served_load_mw,
        "external_p_ratio": boundary[0]["p_mw"] / dispatch.requested_load_mw,
        "external_q_ratio": boundary[0]["q_mvar"] / dispatch.requested_load_mw,
        "controls": asdict(result.reactive),
        "shunts": shunts,
        "active_balance": {**asdict(result.power_balance), "residual_mw": result.power_balance.residual_mw},
        "reactive_balance": dict(
            supply_mvar=q_supply,
            requested_load_mvar=q_demand,
            served_load_mvar=q_served,
            branch_net_mvar=q_branches,
            shunt_mvar=q_shunts,
            residual_mvar=q_supply - q_served - q_branches - q_shunts,
        ),
        "worst_loading": thermal_extents(result),
        "violations": [asdict(violation) for violation in result.violations],
    }


def main():
    main_jobs = [
        (name, size, seed, scale, True, True)
        for name in PROFILES
        for size in (24, 48)
        for seed in SEEDS
        for scale in ((0.6, 1.0, 1.2) if name in ("M3", "M4") else (1.0,))
    ]
    paired_jobs = [
        (name, 24, 42, scale, q_limits, control)
        for name in ("M3", "M4")
        for scale in (0.6, 1.2)
        for q_limits, control in ((False, True), (True, False), (False, False))
    ]
    scope = ("src", "tests/record_reactive_acceptance.py")
    report = {
        "format": "grid-reactive-acceptance-21-v1",
        "source": {
            "commit": subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=ROOT, text=True).strip(),
            "dirty": bool(subprocess.check_output(("git", "status", "--porcelain", "--", *scope), cwd=ROOT)),
            "dirty_scope": scope,
        },
        "environment": dict(
            platform=platform.platform(),
            python=platform.python_version(),
            pandapower=pp.__version__,
            numpy=np.__version__,
            scipy=scipy.__version__,
        ),
        "reference": "operating_points_20.json",
        "seeds": SEEDS,
        "series": [],
    }
    total = len(main_jobs) + len(paired_jobs)
    with ProcessPoolExecutor(max_workers=3) as workers:
        cases = []
        for case in workers.map(record_case, main_jobs + paired_jobs):
            cases.append(case)
            if len(cases) % 10 == 0 or len(cases) == total:
                print(f"{len(cases)}/{total}", flush=True)
    for name in PROFILES:
        for size in (24, 48):
            for scale in (0.6, 1.0, 1.2):
                group = [
                    case
                    for case in cases[: len(main_jobs)]
                    if (case["profile"], case["bus_count"], case["settings"]["load_scale"]) == (name, size, scale)
                ]
                if group:
                    report["series"].append(
                        dict(
                            profile=name,
                            bus_count=size,
                            load_scale=scale,
                            cases=group,
                            statuses=dict(Counter(case["status"] for case in group)),
                            cases_by_violation_code=dict(
                                Counter(
                                    code
                                    for case in group
                                    for code in sorted({issue["code"] for issue in case.get("violations", ())})
                                )
                            ),
                        )
                    )
    report["paired_diagnostics"] = cases[len(main_jobs) :]
    reference = Path(__file__).parent / "baselines" / report["reference"]
    with reference.open(encoding="utf-8") as saved:
        historical = json.load(saved)["series"]
    before = {(s["profile"], s["bus_count"]): s for s in historical}
    report["nominal_comparison"] = [
        dict(
            profile=s["profile"],
            bus_count=s["bus_count"],
            transitions=[
                dict(seed=new["seed"], before=old["status"], after=new["status"])
                for old, new in zip(before[s["profile"], s["bus_count"]]["cases"], s["cases"], strict=True)
            ],
        )
        for s in report["series"]
        if s["load_scale"] == 1
    ]
    write_json(Path(__file__).parent / "baselines" / "reactive_acceptance_21.json", report)


if __name__ == "__main__":
    main()
