"""Выполнить фиксированную серию приёмки с атомарной записью по каждой сети."""

import hashlib
import json
import os
import platform
import subprocess
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from math import isfinite
from pathlib import Path

import pandapower as pp
from record_baseline import ROOT, SEEDS, write_json
from record_contingency_acceptance import write_report
from record_regional_metrics import measure_grid, structural_checks

from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from GridGenerator.contingencies import InadmissibleBaseCaseError, study_contingencies
from GridGenerator.power_flow import PowerFlowError, PowerFlowSettings, solve_power_flow

SIZES = (24, 48)
REGIONAL_EXTREMES = {"M3", "M4"}
NOMINAL = PowerFlowSettings(enforce_q_limits=True)
DIAGNOSTIC = PowerFlowSettings(power_scale=0.1, enforce_q_limits=True)
FORMAT = "grid-profile-acceptance-24-v1"


def git(*args):
    return subprocess.check_output(("git", *args), cwd=ROOT, text=True).strip()


def provenance():
    if git("status", "--porcelain", "--", "src"):
        raise RuntimeError("Commit model and solver changes before running acceptance.")
    files = (
        "record_acceptance.py",
        "record_baseline.py",
        "record_regional_metrics.py",
        "record_contingency_acceptance.py",
    )
    method = {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in files}
    return dict(
        commit=git("rev-parse", "HEAD"),
        source_tree=git("rev-parse", "HEAD:src"),
        method=method,
        python=platform.python_version(),
        platform=platform.platform(),
        pandapower=pp.__version__,
    )


def flow_record(result=None, *, error=None):
    if error is not None:
        return dict(
            converged=False,
            admissible=False,
            error_type=type(error).__name__,
            error=str(error),
            iterations=getattr(error, "iterations", None),
            violations=[],
        )
    net = result.net
    voltages = result.physical_bus_voltages_pu
    dispatch = result.dispatch
    demand = float((net.load.p_mw * net.load.scaling).sum())
    external_p, external_q = float(net.res_ext_grid.p_mw.sum()), float(net.res_ext_grid.q_mvar.sum())
    balance = result.power_balance
    line_loadings = [float(value) for value in net.res_line.loading_percent if isfinite(value)]
    transformer_loadings = [
        result.branch(line).loading_percent for line in result.mapping.line_to_pp if line.is_transformer
    ]
    return dict(
        converged=result.converged,
        admissible=result.admissible,
        iterations=result.iterations,
        voltage_pu=[float(voltages.min()), float(voltages.max())],
        requested_load_mw=demand,
        requested_load_mvar=float((net.load.q_mvar * net.load.scaling).sum()),
        served_load_mw=balance.served_load_mw,
        series_losses_mw=balance.series_losses_mw,
        active_balance_residual_mw=balance.residual_mw,
        external_p_mw=external_p,
        external_q_mvar=external_q,
        external_p_ratio=external_p / demand if demand else None,
        external_q_ratio=external_q / demand if demand else None,
        worst_line_loading_percent=max(line_loadings, default=None),
        worst_transformer_loading_percent=max(
            (value for value in transformer_loadings if value is not None), default=None
        ),
        dispatch=asdict(dispatch) if dispatch else None,
        reactive=asdict(result.reactive) if result.reactive else None,
        violations=[asdict(violation) for violation in result.violations],
    )


def solve(grid, settings):
    try:
        return flow_record(solve_power_flow(grid, settings))
    except PowerFlowError as error:
        return flow_record(error=error)


def outage_record(outage):
    case = outage.case
    return dict(
        key=case.key,
        protected=case.protected,
        accepted=outage.accepted,
        affected_buses=case.affected_bus_ids,
        affected_sites=case.affected_site_ids,
        expected_unserved_buses=case.expected_unserved_bus_ids,
        unserved_buses=outage.unserved_bus_ids,
        unserved_load_mw=outage.unserved_load_mw,
        matches_expected=outage.matches_expected_outage,
        **flow_record(outage.power_flow, error=outage.error),
    )


def checkpoint_path(folder, phase, key):
    profile, count, seed = key
    return folder / f"{phase}-{profile}-{count}-{seed}.json"


def run_job(job):
    key, phase, folder, fingerprint = job
    profile, count, seed = key
    grid = generate_grid(count, get_profile(profile), seed=seed)
    record = dict(profile=profile, bus_count=count, seed=seed, fingerprint=fingerprint)
    if phase == "screen":
        record["structure"] = structural_checks(measure_grid(grid), profile, count)
        record["scenarios"] = {"nominal": solve(grid, NOMINAL), "diagnostic_10_percent": solve(grid, DIAGNOSTIC)}
        if profile in REGIONAL_EXTREMES:
            for label, scale in (("minimum_60_percent", 0.6), ("maximum_120_percent", 1.2)):
                record["scenarios"][label] = solve(grid, PowerFlowSettings(load_scale=scale, enforce_q_limits=True))
    else:
        rows = []
        try:
            study = study_contingencies(
                grid, NOMINAL, on_result=lambda result: rows.append(outage_record(result)), retain_results=False
            )
        except InadmissibleBaseCaseError as failure:
            record["nominal"] = flow_record(failure.result, error=failure.error)
            record["outages"] = None
        else:
            record["nominal"] = flow_record(study.base)
            record["outages"] = rows
    write_json(checkpoint_path(folder, phase, key), record)
    return key, phase


def reasons(records):
    totals = Counter()
    for row in records:
        codes = {violation["code"] for violation in row["violations"]}
        if row.get("error_type"):
            codes.add(row["error_type"])
        totals.update(codes)
    return dict(sorted(totals.items()))


def summarized(records):
    return dict(
        total=len(records),
        converged=sum(row["converged"] for row in records),
        admissible=sum(row["admissible"] for row in records),
        reasons=reasons(records),
    )


def summarize_group(screens, contingency):
    modes = sorted({mode for item in screens for mode in item["scenarios"]})
    structure = {
        str(item["seed"]): sorted(name for name, ok in item["structure"].items() if not ok) for item in screens
    }
    by_mode = {}
    for mode in modes:
        records = [(item["seed"], item["scenarios"][mode]) for item in screens if mode in item["scenarios"]]
        counts = summarized([row for _, row in records])
        by_mode[mode] = {
            **counts,
            "expected_total": len(SEEDS),
            "pending": len(SEEDS) - len(records),
            "converged_fraction_of_expected": counts["converged"] / len(SEEDS),
            "admissible_fraction_of_expected": counts["admissible"] / len(SEEDS),
            "not_converged_seeds": [seed for seed, row in records if not row["converged"]],
            "not_admissible_seeds": [seed for seed, row in records if not row["admissible"]],
        }
    outage_rows = [(item["seed"], outage) for item in contingency for outage in item["outages"] or ()]
    by_type = {}
    for protected, name in ((True, "protected"), (False, "diagnostic")):
        selected = [(seed, row) for seed, row in outage_rows if row["protected"] == protected]
        rows = [row for _, row in selected]
        by_type[name] = {
            **summarized(rows),
            "accepted": sum(row["accepted"] for row in rows),
            "matches_expected": sum(row["matches_expected"] for row in rows),
            "with_load_loss": sum(bool(row["unserved_buses"]) for row in rows),
            "failures": [
                dict(seed=seed, key=row["key"], reasons=reasons([row])) for seed, row in selected if not row["accepted"]
            ],
        }
    nominal_eligible = {item["seed"] for item in screens if item["scenarios"]["nominal"]["admissible"]}
    completed_screens = {item["seed"] for item in screens}
    eligibility_mismatch = [
        item["seed"]
        for item in contingency
        if item["seed"] in completed_screens and ((item["outages"] is not None) != (item["seed"] in nominal_eligible))
    ]
    return dict(
        structure=structure,
        scenarios=by_mode,
        n1={
            "screened_seeds": len(contingency),
            "eligible_seeds": [item["seed"] for item in contingency if item["outages"] is not None],
            "ineligible_seeds": [item["seed"] for item in contingency if item["outages"] is None],
            "eligibility_mismatch": eligibility_mismatch,
            **by_type,
        },
    )


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path(os.environ["TEMP"]) / "gridgenerator-acceptance-24")
    parser.add_argument(
        "--phase",
        choices=("screen", "n1", "all", "report"),
        default="all",
        help="Use report to summarize existing checkpoints without solving new cases",
    )
    parser.add_argument("--profile", choices=PROFILE_CATALOG, action="append")
    parser.add_argument("--seed", choices=SEEDS, type=int, action="append")
    parser.add_argument("--bus-count", choices=SIZES, type=int, action="append")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--raw", type=Path, help="Optional detailed JSON or deterministic .json.gz export")
    args = parser.parse_args()
    origin = provenance()
    signature = {key: val for key, val in origin.items() if key != "commit"}
    fingerprint = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
    folder = args.workspace / fingerprint[:20]
    folder.mkdir(parents=True, exist_ok=True)
    profiles, sizes, seeds = args.profile or PROFILE_CATALOG, args.bus_count or SIZES, args.seed or SEEDS
    keys = [(profile, size, seed) for profile in profiles for size in sizes for seed in seeds]
    phases = {"all": ("screen", "n1"), "report": ()}.get(args.phase, (args.phase,))
    print(f"{origin['commit']} {folder}", flush=True)
    for phase in phases:
        jobs = [(key, phase, folder, fingerprint) for key in keys if not checkpoint_path(folder, phase, key).is_file()]
        print(f"{phase}: {len(jobs)} of {len(keys)} checkpoints pending", flush=True)
        if jobs:
            with ProcessPoolExecutor(max_workers=args.workers) as workers:
                tasks = [workers.submit(run_job, job) for job in jobs]
                for index, future in enumerate(as_completed(tasks), 1):
                    key, _ = future.result()
                    print(f"{phase} {index}/{len(tasks)} {' '.join(map(str, key))}", flush=True)

    def load(phase, key):
        path = checkpoint_path(folder, phase, key)
        if not path.exists():
            return None
        with path.open(encoding="utf-8") as stream:
            record = json.load(stream)
        if record["fingerprint"] != fingerprint:
            raise RuntimeError(f"Checkpoint provenance mismatch in {path}")
        return record

    summary = dict(
        format=FORMAT,
        source=origin,
        complete=False,
        expected_seeds=SEEDS,
        settings={
            "nominal": asdict(NOMINAL),
            "diagnostic_10_percent": asdict(DIAGNOSTIC),
            "minimum_60_percent": asdict(PowerFlowSettings(load_scale=0.6, enforce_q_limits=True)),
            "maximum_120_percent": asdict(PowerFlowSettings(load_scale=1.2, enforce_q_limits=True)),
        },
        series=[],
    )
    raw = []
    for profile in profiles:
        for size in sizes:
            screens = [row for seed in seeds if (row := load("screen", (profile, size, seed))) is not None]
            contingency = [row for seed in seeds if (row := load("n1", (profile, size, seed))) is not None]
            reused = {
                phase: Counter(row["reused_from"]["source"]["commit"] for row in records if "reused_from" in row)
                for phase, records in (("screen", screens), ("n1", contingency))
            }
            summary["series"].append(
                dict(profile=profile, bus_count=size, reused=reused, **summarize_group(screens, contingency))
            )
            if args.raw:
                raw.append(dict(profile=profile, bus_count=size, screens=screens, contingencies=contingency))
    summary["complete"] = len(summary["series"]) == 18 and all(
        len(row["structure"]) == len(SEEDS) and row["n1"]["screened_seeds"] == len(SEEDS) for row in summary["series"]
    )
    summary["profile_criteria_met"] = summary["complete"] and all(
        all(not failures for failures in row["structure"].values())
        and all(
            result["admissible"] >= 9 for mode, result in row["scenarios"].items() if mode != "diagnostic_10_percent"
        )
        and not row["n1"]["eligibility_mismatch"]
        and row["n1"]["protected"]["accepted"] == row["n1"]["protected"]["total"]
        for row in summary["series"]
    )
    write_json(args.output or folder / "summary.json", summary)
    if args.raw:
        write_report(args.raw, dict(summary=summary, cases=raw))


if __name__ == "__main__":
    main()
