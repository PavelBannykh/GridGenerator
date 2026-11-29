"""Record control grids and power-flow results using the public entry points."""

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

from conftest import SNAPSHOT_FORMAT, snapshot, snapshot_sha256
from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from GridGenerator.power_flow import PowerFlowError, PowerFlowSettings, solve_power_flow


ROOT = Path(__file__).resolve().parents[1]
CURRENT_HASHES = ROOT / "tests" / "baselines" / "current" / "grid_sha256.json"
BUS_COUNT = 24
CONTROL_SEED = 42
PROFILES = ("M1", "M2", "M3", "M4", "M5")
SEEDS = (0, 1, 2, 3, 4, 42, 101, 123, 2024, 2026)
POWER_SCALE = 1.0
Q_TOLERANCE_MVAR = 1e-6
VOLTAGE_BAND_PU = (0.90, 1.10)
Q_MODES = (("q_limits_off", False), ("q_limits_on", True))


def write_json(path, data):
    """Replace the destination only after the new report has been flushed."""
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", newline="\n", delete=False) as stream:
        temporary_path = Path(stream.name)
        try:
            json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary_path.unlink()
            raise
    try:
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def attempt(grid, enforce_q_limits):
    try:
        result = solve_power_flow(grid, PowerFlowSettings(POWER_SCALE, enforce_q_limits))
    except PowerFlowError as error:
        from pandapower import LoadflowNotConverged

        status = "not_converged" if isinstance(error.__cause__, LoadflowNotConverged) else "rejected"
        return {"status": status, "error": str(error)}

    net, mapping = result.net, result.mapping
    buses = []
    for bus in grid.bus_list:
        row = net.res_bus.loc[mapping.bus_to_pp[bus]]
        buses.append(
            {
                "id": bus.id,
                "vm_pu": float(row.vm_pu),
                "va_degree": float(row.va_degree),
                "p_mw": float(row.p_mw),
                "q_mvar": float(row.q_mvar),
            }
        )

    branches = []
    for line in grid.line_list:
        flow = result.branch(line)
        branches.append(
            {
                "start_bus": line.start_bus.id,
                "end_bus": line.end_bus.id,
                **asdict(flow),
                "p_loss_mw": flow.p_loss,
                "q_loss_mvar": flow.q_loss,
            }
        )

    generators = []
    q_violation_bus_ids = []
    for index, generator in net.gen.iterrows():
        bus_id = mapping.pp_to_bus[int(generator.bus)].id
        q_min, q_max = float(generator.min_q_mvar), float(generator.max_q_mvar)
        row = net.res_gen.loc[index]
        q = float(row.q_mvar)
        if q < q_min - Q_TOLERANCE_MVAR or q > q_max + Q_TOLERANCE_MVAR:
            q_violation_bus_ids.append(bus_id)
        generators.append(
            {
                "bus_id": bus_id,
                "p_mw": float(row.p_mw),
                "q_mvar": q,
                "min_q_mvar": q_min,
                "max_q_mvar": q_max,
            }
        )

    slack = []
    for index, source in net.ext_grid.iterrows():
        row = net.res_ext_grid.loc[index]
        slack.append(
            {
                "bus_id": mapping.pp_to_bus[int(source.bus)].id,
                "p_mw": float(row.p_mw),
                "q_mvar": float(row.q_mvar),
            }
        )

    v_min, v_max = VOLTAGE_BAND_PU
    return {
        "status": "converged",
        "min_vm_pu": min(bus["vm_pu"] for bus in buses),
        "max_vm_pu": max(bus["vm_pu"] for bus in buses),
        "voltage_violation_bus_ids": [bus["id"] for bus in buses if not v_min <= bus["vm_pu"] <= v_max],
        "q_violation_bus_ids": q_violation_bus_ids,
        "buses": buses,
        "branches": branches,
        "generators": generators,
        "slack": slack,
    }


def summarize(cases):
    summary = {}
    for mode, _ in Q_MODES:
        successes = [case[mode] for case in cases if case[mode]["status"] == "converged"]
        summary[mode] = {
            "converged": len(successes),
            "with_q_violation": sum(bool(run["q_violation_bus_ids"]) for run in successes),
            "with_voltage_violation": sum(bool(run["voltage_violation_bus_ids"]) for run in successes),
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output-dir", type=Path, help="Write a full baseline run to this directory.")
    mode.add_argument(
        "--current-hashes",
        action="store_true",
        help="Refresh only the current generation hashes.",
    )
    args = parser.parse_args()

    snapshots = {}
    for profile in sorted(PROFILE_CATALOG):
        snapshots[profile] = snapshot(generate_grid(BUS_COUNT, get_profile(profile), seed=CONTROL_SEED))
    control = {
        "format": SNAPSHOT_FORMAT,
        "bus_count": BUS_COUNT,
        "seed": CONTROL_SEED,
        "sha256": {profile: snapshot_sha256(data) for profile, data in snapshots.items()},
    }
    if args.current_hashes:
        CURRENT_HASHES.parent.mkdir(parents=True, exist_ok=True)
        write_json(CURRENT_HASHES, control)
        return

    import networkx
    import numpy
    import pandapower
    import pandas
    import scipy

    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    tracked_changes = subprocess.check_output(
        ["git", "status", "--porcelain", "--", "src"], cwd=ROOT, text=True
    ).strip()
    source_dirty = bool(tracked_changes)

    write_json(
        output_dir / "grid_sha256.json",
        {
            "revision": revision,
            "source_dirty": source_dirty,
            **control,
        },
    )
    write_json(output_dir / "m4_24_seed42.json", snapshots["M4"])

    cases = {}
    for profile in PROFILES:
        cases[profile] = []
        for seed in SEEDS:
            grid = generate_grid(BUS_COUNT, get_profile(profile), seed=seed)
            case = {"seed": seed, "grid_sha256": snapshot_sha256(snapshot(grid))}
            for mode, enforce_q_limits in Q_MODES:
                case[mode] = attempt(grid, enforce_q_limits)
            cases[profile].append(case)
        print(f"{profile}: {summarize(cases[profile])}", flush=True)

    write_json(
        output_dir / "power_flow.json",
        {
            "revision": revision,
            "source_dirty": source_dirty,
            "versions": {
                "platform": platform.platform(),
                "python": platform.python_version(),
                "networkx": networkx.__version__,
                "pandapower": pandapower.__version__,
                "numpy": numpy.__version__,
                "pandas": pandas.__version__,
                "scipy": scipy.__version__,
            },
            "parameters": {
                "bus_count": BUS_COUNT,
                "seeds": SEEDS,
                "power_scale": POWER_SCALE,
                "f_hz": 50.0,
                "sn_mva": 100.0,
                "enforce_q_limits": dict(Q_MODES),
                "algorithm": "nr",
                "max_iteration": 100,
                "tolerance_mva": 1e-8,
                "numba": False,
                "lightsim2grid": False,
                "q_tolerance_mvar": Q_TOLERANCE_MVAR,
                "voltage_band_pu": VOLTAGE_BAND_PU,
                "snapshot_format": SNAPSHOT_FORMAT,
            },
            "summary": {profile: summarize(runs) for profile, runs in cases.items()},
            "cases": cases,
        },
    )


if __name__ == "__main__":
    main()
