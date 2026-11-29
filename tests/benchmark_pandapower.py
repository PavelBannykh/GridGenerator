"""Измерить преобразование синтетической сети M4 в pandapower."""

import cProfile
import gc
import hashlib
import json
import os
import platform
import pstats
import statistics
import subprocess
from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter

_SIZES = (48, 1000)
_SEED = 42


def git(*arguments):
    return subprocess.check_output(("git", *arguments), text=True).strip()


def profile_conversion(convert, grid):
    profile = cProfile.Profile()
    profile.runcall(convert, grid)
    report = pstats.Stats(profile)
    creators = []
    entry_seconds = 0.0
    for (filename, _line, name), (_primitive, _calls, _own, _cumulative, callers) in report.stats.items():
        if "pandapower" not in Path(filename).parts:
            continue
        if name in ("_set_entries", "_set_multiple_entries"):
            entry_seconds += _cumulative
        if not name.startswith("create_"):
            continue
        direct = [
            data for (path, _line, _name), data in callers.items() if Path(path).name == "pandapower_converter.py"
        ]
        if direct:
            creators.append(
                {"api": name, "calls": sum(data[1] for data in direct), "inclusive_s": sum(data[3] for data in direct)}
            )
    creators.sort(key=lambda item: item["inclusive_s"], reverse=True)
    api_seconds = sum(item["inclusive_s"] for item in creators)
    return {
        "total_s": report.total_tt,
        "creator_s": api_seconds,
        "entry_s": entry_seconds,
        "other_s": report.total_tt - api_seconds,
        "creators": creators,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 3:
        parser.error("At least three repetitions are required.")
    if git("status", "--porcelain", "--", "src"):
        raise RuntimeError("Benchmark a clean source tree.")

    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[name] = "1"
    started = perf_counter()
    from GridGenerator import generate_grid, get_profile

    core_import = perf_counter() - started
    started = perf_counter()
    import pandapower as pp

    from GridGenerator.pandapower_converter import grid_to_pandapower

    converter_import = perf_counter() - started
    started = perf_counter()
    warmup = generate_grid(6, get_profile("M4"), seed=_SEED)
    warmup_generation = perf_counter() - started
    started = perf_counter()
    grid_to_pandapower(warmup)
    warmup_conversion = perf_counter() - started
    measurements = []
    for size in _SIZES:
        samples = []
        for repetition in range(1, args.repeats + 1):
            gc.collect()
            started = perf_counter()
            grid = generate_grid(size, get_profile("M4"), seed=_SEED)
            generation = perf_counter() - started
            started = perf_counter()
            net, mapping = grid_to_pandapower(grid)
            elapsed = perf_counter() - started
            samples.append({"generation_s": generation, "conversion_s": elapsed})
            print(f"M4 {size} {repetition}: generate {generation:.6f}s, convert {elapsed:.6f}s", flush=True)
            shape = {
                "physical_buses": len(mapping.bus_to_pp),
                "physical_branches": len(mapping.line_to_pp),
                "pandapower_buses": len(net.bus),
                "pandapower_lines": len(net.line),
                "pandapower_trafo": len(net.trafo),
            }
            del net, mapping
        measurements.append(
            {
                "bus_count": size,
                "shape": shape,
                "samples": samples,
                "median_generation_s": statistics.median(item["generation_s"] for item in samples),
                "median_conversion_s": statistics.median(item["conversion_s"] for item in samples),
            }
        )

    result_profile = profile_conversion(grid_to_pandapower, grid)
    import networkx as nx
    import numpy as np
    import pandas as pd
    import scipy

    cpu = subprocess.check_output(
        ("powershell.exe", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"),
        text=True,
    ).strip()
    report = {
        "source": git("rev-parse", "HEAD"),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "seed": _SEED,
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu": cpu,
            "pandapower": pp.__version__,
            "networkx": nx.__version__,
            "numpy": np.__version__,
            "scipy": scipy.__version__,
            "pandas": pd.__version__,
            "OMP_NUM_THREADS": os.environ["OMP_NUM_THREADS"],
            "OPENBLAS_NUM_THREADS": os.environ["OPENBLAS_NUM_THREADS"],
        },
        "core_import_s": core_import,
        "converter_import_s": converter_import,
        "warmup_generation_s": warmup_generation,
        "warmup_conversion_s": warmup_conversion,
        "measurements": measurements,
        "profile_1000": result_profile,
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
