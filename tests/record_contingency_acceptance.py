"""Record one synthetic single-contingency study for each required size and profile."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
import gzip
import json
from math import fsum
from pathlib import Path
import platform
import subprocess
from tempfile import NamedTemporaryFile

import numpy as np
import pandapower as pp
import scipy

from GridGenerator import generate_grid, get_profile
from GridGenerator.contingencies import study_contingencies
from GridGenerator.line_catalog import OVERHEAD_220_KV
from GridGenerator.line_equivalents import passport_pi
from GridGenerator.model import BusType, Grid, Line
from GridGenerator.operating_scenarios import OperatingScenario
from GridGenerator.power_flow import PowerFlowSettings
from GridGenerator.transformer_catalog import THREE_WINDING_220_110_11
from conftest import make_bus
from record_baseline import ROOT, write_json
from record_reactive_acceptance import thermal_extents


def write_report(path, data):
    if path.suffix != ".gz":
        write_json(path, data)
        return
    plain = (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    compressed = gzip.compress(plain, mtime=0)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        target = Path(stream.name)
        stream.write(compressed)
    try:
        target.replace(path)
    finally:
        target.unlink(missing_ok=True)


def record_flow(result, voltages):
    net, mapping = result.net, result.mapping
    balance = result.power_balance
    currents = []
    for line in mapping.line_to_pp:
        flow = result.branch(line)
        currents.append(
            dict(
                circuit_id=line.circuit_id,
                equipment_id=line.equipment_id,
                winding_index=line.winding_index,
                terminal_current_ka=[flow.i_start, flow.i_end],
                section_peak_ka=flow.i_section_max,
                loading_percent=flow.loading_percent,
            )
        )
    return {
        "admissible": result.admissible,
        "iterations": result.iterations,
        "requested_load_mw": float((net.load.p_mw * net.load.scaling).sum()),
        "requested_load_mvar": float((net.load.q_mvar * net.load.scaling).sum()),
        "voltage_pu": voltages,
        "boundary": [
            dict(
                bus_id=mapping.pp_to_bus[row.bus].id,
                p_mw=float(net.res_ext_grid.at[i, "p_mw"]),
                q_mvar=float(net.res_ext_grid.at[i, "q_mvar"]),
            )
            for i, row in net.ext_grid.iterrows()
            if row.in_service
        ],
        "active_balance": {**asdict(balance), "residual_mw": balance.residual_mw},
        "reactive_controls": asdict(result.reactive) if result.reactive is not None else None,
        "worst_loading": thermal_extents(result),
        "branch_currents": currents,
        "violations": [asdict(issue) for issue in result.violations],
    }


def record_outage(outage):
    case = outage.case
    data = {
        "key": case.key,
        "protected": case.protected,
        "expected_unserved_bus_ids": case.expected_unserved_bus_ids,
        "affected_bus_ids": case.affected_bus_ids,
        "affected_site_ids": case.affected_site_ids,
        "requested_load_mw": outage.requested_load_mw,
        "served_load_mw": outage.served_load_mw,
        "unserved_load_mw": outage.unserved_load_mw,
        "unserved_bus_ids": outage.unserved_bus_ids,
        "matches_expected_outage": outage.matches_expected_outage,
        "accepted": outage.accepted,
        "converged": outage.converged,
    }
    if outage.error is not None:
        return {**data, "error_type": type(outage.error).__name__, "detail": str(outage.error)}
    return {**data, **record_flow(outage.power_flow, outage.voltage_pu)}


def record_study(grid, settings):
    study = study_contingencies(grid, settings)
    rows = [record_outage(outage) for outage in study.results]
    groups = {"protected": [c for c in rows if c["protected"]], "diagnostic": [c for c in rows if not c["protected"]]}
    counts = {
        label: dict(
            total=len(cases),
            converged=sum(c["converged"] for c in cases),
            accepted=sum(c["accepted"] for c in cases),
            matches_expected=sum(c["matches_expected_outage"] for c in cases),
            by_violation_code=dict(
                Counter(code for c in cases for code in sorted({issue["code"] for issue in c.get("violations", ())}))
            ),
        )
        for label, cases in groups.items()
    }
    star_buses = {group.star_bus for group in grid.transformer_groups.values()}
    nominal_voltage = [
        (bus.id, float(study.base.net.res_bus.at[i, "vm_pu"]))
        for i, bus in study.base.mapping.pp_to_bus.items()
        if bus not in star_buses
    ]
    return {
        "base": record_flow(study.base, nominal_voltage),
        "settings": asdict(settings),
        "counts": counts,
        "outages": rows,
    }


def record_regional(job):
    name, count, seed, reference_mw = job
    grid = generate_grid(count, get_profile(name), seed=seed)
    installed_demand_mw = fsum(bus.p_load for bus in grid.bus_list)
    settings = PowerFlowSettings(
        enforce_q_limits=True,
        load_scale=reference_mw / installed_demand_mw if reference_mw is not None else None,
        generation_scale=1.0,
    )
    result = record_study(grid, settings)
    print(name, count, seed, result["counts"], flush=True)
    return dict(
        profile=name,
        bus_count=count,
        seed=seed,
        raw_load_mw=installed_demand_mw,
        reference_load_mw=reference_mw,
        scenario=asdict(grid.operating_scenario),
        **result,
    )


def diagnostic_grid():
    source = make_bus(1, 220, BusType.VD)
    high = make_bus(2, 220, BusType.PQ)
    middle = make_bus(3, 110, BusType.PQ, p_load=13, q_load=3)
    low = make_bus(4, 10, BusType.PQ, p_load=4, q_load=1)
    tail = make_bus(5, 220, BusType.PQ, p_load=6, q_load=1.5)
    for bus, site in ((source, 1), (high, 2), (middle, 2), (low, 2), (tail, 3)):
        bus.site_id = site
    passport = OVERHEAD_220_KV[0]
    length_km = 12.0
    z, y = passport_pi(passport, length_km)
    lines = [
        Line(
            source,
            end,
            z.real,
            z.imag,
            y.real,
            -y.imag,
            1.0,
            circuit_id=circuit_id,
            route_id=route_id,
            length_km=length_km,
            passport=passport,
        )
        for end, circuit_id, route_id in ((high, 1, 10), (high, 2, 10), (tail, 3, 11))
    ]
    scenario = OperatingScenario(source.id, (0.0, 1.10), (-1.0, 1.0), 1.0, 0.0)
    grid = Grid(
        [source, high, middle, low, tail],
        lines,
        operating_scenario=scenario,
        contingency_protection=frozenset({("circuit", 1), ("circuit", 2)}),
    )
    grid.add_three_winding_transformer(high, middle, low, THREE_WINDING_220_110_11, equipment_id=1)
    return grid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument(
        "--case",
        action="append",
        nargs=3,
        metavar=("PROFILE", "BUSES", "SEED"),
        help="Run only specified cases. Repeat for several networks.",
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "tests" / "baselines" / "contingency_acceptance_22.json.gz"
    )
    parser.add_argument(
        "--reference-load",
        type=Path,
        metavar="POINT_21_JSON",
        help="Use each matching nominal case's absolute requested load in MW",
    )
    args = parser.parse_args()
    scope = ("src", "tests/record_contingency_acceptance.py")
    report = {
        "format": "grid-contingency-acceptance-22-v1",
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
    }
    reference_loads = {}
    if args.reference_load is not None:
        with args.reference_load.open(encoding="utf-8") as source:
            prior = json.load(source)
        reference_loads = {
            (series["profile"], series["bus_count"], case["seed"]): case["dispatch"]["requested_load_mw"]
            for series in prior["series"]
            if series["load_scale"] == 1
            for case in series["cases"]
            if "dispatch" in case
        }
        report["reference_load"] = dict(report=args.reference_load.name, source=prior["source"])
    job_keys = (
        [(name, int(count), int(seed)) for name, count, seed in args.case]
        if args.case
        else [(name, count, args.seed) for name in ("M2", "M3") for count in (24, 48)]
    )
    jobs = [(*key, reference_loads[key] if args.reference_load is not None else None) for key in job_keys]
    with ProcessPoolExecutor(max_workers=args.workers) as workers:
        report["regional_studies"] = list(workers.map(record_regional, jobs))
    manual_grid = diagnostic_grid()
    report["diagnostic_study"] = dict(
        description="Parallel 220 kV circuits, radial 220 kV load, and a three-winding transformer",
        scenario=asdict(manual_grid.operating_scenario),
        **record_study(manual_grid, PowerFlowSettings(enforce_q_limits=True)),
    )
    write_report(args.output, report)


if __name__ == "__main__":
    main()
