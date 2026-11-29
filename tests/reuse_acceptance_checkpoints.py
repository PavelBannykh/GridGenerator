"""Reuse completed AC studies only after proving exact preserved inputs and solver code."""

from argparse import ArgumentParser
import ast
from dataclasses import asdict
import hashlib
from inspect import getsource
import json
from pathlib import Path
import subprocess

import networkx as nx
import numpy as np
import scipy

from conftest import snapshot
from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from record_acceptance import (
    DIAGNOSTIC,
    NOMINAL,
    SIZES,
    checkpoint_path,
    flow_record,
    git,
    outage_record,
    provenance,
    run_job,
    solve,
)
from record_baseline import ROOT, SEEDS, write_json


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def fingerprint(origin):
    return digest({key: value for key, value in origin.items() if key != "commit"})


def checkpoint_manifest():
    """Pin exact full-precision input data and the measurement functions."""
    inputs = []
    for profile in PROFILE_CATALOG:
        for size in SIZES:
            for seed in SEEDS:
                grid = generate_grid(size, get_profile(profile), seed=seed)
                inputs.append([profile, size, seed, digest(snapshot(grid))])
    functions = (flow_record, solve, outage_record, run_job)
    return {
        "origin": provenance(),
        "inputs": inputs,
        "case_measurement": digest({function.__name__: getsource(function) for function in functions}),
        "input_measurement": hashlib.sha256(Path(__file__).with_name("conftest.py").read_bytes()).hexdigest(),
        "numerics": {"numpy": np.__version__, "scipy": scipy.__version__, "networkx": nx.__version__},
        "settings": {"nominal": asdict(NOMINAL), "diagnostic": asdict(DIAGNOSTIC)},
    }


_GENERATION_FILES = {
    "geography.py",
    "grid_generator.py",
    "grid_profile.py",
    "line_catalog.py",
    "parameters.py",
    "profiles.py",
    "m1_topology.py",
    "m5_topology.py",
    "topology.py",
    "transformer_catalog.py",
}
_REACTIVE = "src/GridGenerator/reactive.py"


def _reactive_without_generation(commit):
    source = subprocess.check_output(("git", "show", f"{commit}:{_REACTIVE}"), cwd=ROOT)
    tree = ast.parse(source.decode("utf-8"))
    tree.body = [
        item for item in tree.body if not (isinstance(item, ast.FunctionDef) and item.name == "plan_reactive_devices")
    ]
    return ast.dump(tree)


def check_same_solver(before, after):
    old_commit, new_commit = (record["origin"]["commit"] for record in (before, after))
    changed = set(git("diff", "--name-only", old_commit, new_commit, "--", "src").splitlines())
    allowed = {f"src/GridGenerator/{name}" for name in _GENERATION_FILES}
    if _REACTIVE in changed and _reactive_without_generation(old_commit) == _reactive_without_generation(new_commit):
        allowed.add(_REACTIVE)
    if difference := changed - allowed:
        raise ValueError(f"Calculation dependencies changed: {', '.join(sorted(difference))}")
    for name in ("case_measurement", "input_measurement", "numerics", "settings"):
        if before[name] != after[name]:
            raise ValueError(f"Measurement code or settings changed: {name}")
    for name in ("python", "platform", "pandapower"):
        if before["origin"][name] != after["origin"][name]:
            raise ValueError(f"Calculation environment changed: {name}")
    for name, sha in before["origin"]["method"].items():
        if name != "record_acceptance.py" and sha != after["origin"]["method"].get(name):
            raise ValueError(f"Measurement dependency changed: {name}")


def reuse_checkpoints(before, after, workspace):
    check_same_solver(before, after)
    source = workspace / fingerprint(before["origin"])[:20]
    destination_signature = fingerprint(after["origin"])
    destination = workspace / destination_signature[:20]
    destination.mkdir(parents=True, exist_ok=True)
    old_inputs = {tuple(entry[:3]): entry[3] for entry in before["inputs"]}
    moved = 0
    for profile, size, seed, input_sha in after["inputs"]:
        key = profile, size, seed
        if old_inputs.get(key) != input_sha:
            continue
        for phase in ("screen", "n1"):
            old_path = checkpoint_path(source, phase, key)
            new_path = checkpoint_path(destination, phase, key)
            if not old_path.is_file() or new_path.is_file():
                continue
            with old_path.open(encoding="utf-8") as stream:
                checkpoint = json.load(stream)
            if checkpoint["fingerprint"] != fingerprint(before["origin"]):
                raise ValueError(f"Checkpoint source changed: {old_path}")
            checkpoint.setdefault("reused_from", dict(source=before["origin"], exact_input_sha256=input_sha))
            checkpoint["fingerprint"] = destination_signature
            write_json(new_path, checkpoint)
            moved += 1
    print(f"Reused {moved} checkpoints in {destination}")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    args = parser.parse_args()
    if args.capture is not None:
        write_json(args.capture, checkpoint_manifest())
        return
    if any(path is None for path in (args.workspace, args.before, args.after)):
        parser.error("Provide --capture or all of --workspace, --before and --after")
    with args.before.open(encoding="utf-8") as old, args.after.open(encoding="utf-8") as new:
        reuse_checkpoints(json.load(old), json.load(new), args.workspace)


if __name__ == "__main__":
    main()
