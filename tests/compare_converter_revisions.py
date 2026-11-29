"""Сравнивает полные таблицы конвертера в двух изолированных ревизиях."""

import argparse
import gzip
import hashlib
import json
import math
import platform
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandapower as pp
import pandas as pd
from conftest import make_bus, snapshot

from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from GridGenerator.line_catalog import OVERHEAD_750_KV
from GridGenerator.line_equivalents import passport_pi
from GridGenerator.model import BusType, Grid, Line, Route, Site
from GridGenerator.pandapower_converter import grid_to_pandapower
from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow
from GridGenerator.reactive import ReactivePlan, TapChanger
from GridGenerator.transformer_catalog import THREE_WINDING_220_110_11

_ABS_TOL = 1e-10
_REL_TOL = 1e-10


def _three_winding():
    buses = [
        make_bus(10, 220, BusType.VD),
        make_bus(7, 110, BusType.PQ, p_load=18, q_load=3),
        make_bus(19, 10, BusType.PQ, p_load=5, q_load=2),
    ]
    for bus in buses:
        bus.site_id = 3
    plan = ReactivePlan(tap_changers=(TapChanger(17, "lv", 0, -8, 8, 1.25, 2, winding_index=1),))
    grid = Grid(buses, (), sites=(Site(3, 10, 20),), reactive_plan=plan)
    grid.add_three_winding_transformer(*buses, THREE_WINDING_220_110_11, equipment_id=17)
    return grid


def _manual_parallel():
    start = make_bus(41, 110, BusType.VD)
    end = make_bus(9, 110, BusType.PQ, p_load=5, q_load=2)
    start.site_id, end.site_id = 31, 43
    end.g_sh, end.b_sh, end.q_gen = 1e-6, -2e-6, 1.0
    route = Route(10, 31, 43, ((0.0, 0.0), (3.0, 4.0), (6.0, 0.0)))
    lines = (
        Line(start, end, r=2, x=8, g=1e-6, b=-2e-5, kt=1, route_id=10, circuit_id=8),
        Line(end, start, r=3, x=10, g=2e-6, b=-1e-5, kt=1, route_id=10),
    )
    return Grid((start, end), lines, routes=(route,), sites=(Site(31, 0, 0), Site(43, 6, 0)))


def _long_circuit(length):
    start = make_bus(4, 750, BusType.VD)
    end = make_bus(2, 750, BusType.PQ, p_load=80, q_load=10)
    passport = OVERHEAD_750_KV[0]
    z, y = passport_pi(passport, length, 2e-8)
    line = Line(
        start,
        end,
        z.real,
        z.imag,
        y.real,
        -y.imag,
        1.0,
        passport=passport,
        length_km=length,
        circuit_id=47,
    )
    return Grid((start, end), (line,))


def _cases():
    for name in PROFILE_CATALOG:
        yield f"{name}/24/42", generate_grid(24, get_profile(name), seed=42), True
    yield "M4/1000/42", generate_grid(1000, get_profile("M4"), seed=42), False
    yield "empty", Grid((), ()), False
    yield "singleton", Grid((make_bus(39, 110, BusType.VD),), ()), True
    yield "manual-reversed-parallel-unrated", _manual_parallel(), True
    yield "three-winding-with-middle-tap", _three_winding(), True
    for length in (600, 575):
        yield f"750kV/{length}km", _long_circuit(length), True


def _json_value(value):
    if isinstance(value, np.generic):
        return _json_value(value.item())
    if value is pd.NA or value is pd.NaT:
        return {"missing": str(value)}
    if isinstance(value, float) and not math.isfinite(value):
        return {"nonfinite": str(value)}
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def _axis(index):
    return dict(kind=type(index).__name__, dtype=str(index.dtype), names=index.names, values=index.tolist())


def _tables(net):
    return {
        name: dict(
            index=_axis(table.index),
            columns=_axis(table.columns),
            dtypes=[str(dtype) for dtype in table.dtypes],
            rows=list(table.itertuples(index=False, name=None)),
        )
        for name, table in net.items()
        if isinstance(table, pd.DataFrame)
    }


def _mapping(grid, mapping):
    lines = {line: number for number, line in enumerate(grid.line_list, start=1)}
    return dict(
        bus_to_pp=[(bus.id, i) for bus, i in mapping.bus_to_pp.items()],
        pp_to_bus=[(i, bus.id) for i, bus in mapping.pp_to_bus.items()],
        line_to_pp=[(lines[line], i) for line, i in mapping.line_to_pp.items()],
        line_shunt_to_pp=[(lines[line], i) for line, i in mapping.line_shunt_to_pp.items()],
        line_to_pp_sections=[(lines[line], indices) for line, indices in mapping.line_to_pp_sections.items()],
        pp_line_to_line=[(i, lines[line]) for i, line in mapping.pp_line_to_line.items()],
        section_bus_indices=sorted(mapping.section_bus_indices),
        reactor_to_pp=list(mapping.reactor_to_pp.items()),
        capacitor_to_pp=list(mapping.capacitor_to_pp.items()),
        tap_changer_to_pp=list(mapping.tap_changer_to_pp.items()),
        transformers=[
            (i, [lines[line] for line in mapping.transformer_branches(i)], elements.shunts, elements.star_bus)
            for i, elements in mapping._transformers.items()
        ],
    )


def _nullable_dataclass(value):
    return asdict(value) if value is not None else None


def _solve(grid):
    result = solve_power_flow(grid, PowerFlowSettings(enforce_q_limits=True))
    return dict(
        converged=result.converged,
        admissible=result.admissible,
        iterations=result.iterations,
        settings=asdict(result.settings),
        dispatch=_nullable_dataclass(result.dispatch),
        controls=_nullable_dataclass(result.reactive),
        balance=_nullable_dataclass(result.power_balance),
        violations=[asdict(violation) for violation in result.violations],
        voltages_pu=list(result.physical_bus_voltages_pu.items()),
        branches=[
            dict(**asdict(flow), p_loss=flow.p_loss, q_loss=flow.q_loss)
            for line in grid.line_list
            if (flow := result.branch(line)) is not None
        ],
        apparatus_loading=[(i, result.transformer_loading_percent(i)) for i in result.mapping._transformers],
        tables=_tables(result.net),
        mapping=_mapping(grid, result.mapping),
    )


def capture(path: Path, revision: str) -> None:
    cases = {}
    for name, grid, solve in _cases():
        model = snapshot(grid)
        net, mapping = grid_to_pandapower(grid, f_hz=50, sn_mva=100)
        cases[name] = dict(
            physical=model,
            tables=_tables(net),
            mapping=_mapping(grid, mapping),
            metadata={key: net[key] for key in ("name", "f_hz", "sn_mva", "version", "format_version", "converged")},
            ac=_solve(grid) if solve else None,
        )
        if name.startswith("750kV"):
            length = grid.line_list[0].length_km
            assert list(net.line.length_km) == [100] * 5 + [length - 500]
        assert snapshot(grid) == model, name
        print(name, flush=True)
    data = dict(
        revision=revision,
        python=platform.python_version(),
        platform=platform.platform(),
        pandapower=pp.__version__,
        pandas=pd.__version__,
        numpy=np.__version__,
        cases=cases,
    )
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        json.dump(_json_value(data), stream, allow_nan=False, separators=(",", ":"), sort_keys=True)


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def _compare(left, right, *, path, tolerant):
    if type(left) is not type(right):
        raise AssertionError(f"{path}: {type(left).__name__} != {type(right).__name__}")
    if isinstance(left, dict):
        if set(left) != set(right):
            raise AssertionError(f"{path}: {set(left) ^ set(right)}")
        return max(
            (_compare(value, right[key], path=f"{path}/{key}", tolerant=tolerant) for key, value in left.items()),
            default=0.0,
        )
    if isinstance(left, list):
        if len(left) != len(right):
            raise AssertionError(f"{path}: {len(left)} != {len(right)}")
        return max(
            (
                _compare(x, y, path=f"{path}/{i}", tolerant=tolerant)
                for i, (x, y) in enumerate(zip(left, right, strict=True))
            ),
            default=0.0,
        )
    if tolerant and isinstance(left, float):
        if not math.isclose(left, right, rel_tol=_REL_TOL, abs_tol=_ABS_TOL):
            raise AssertionError(f"{path}: {left!r} != {right!r} within tolerance")
        return abs(left - right)
    if left != right:
        raise AssertionError(f"{path}: {left!r} != {right!r}")
    return 0.0


def compare(before_path: Path, after_path: Path, out_path: Path) -> None:
    with gzip.open(before_path, "rt", encoding="utf-8") as stream:
        before = json.load(stream)
    with gzip.open(after_path, "rt", encoding="utf-8") as stream:
        after = json.load(stream)
    environment = {key: before[key] for key in ("python", "platform", "pandapower", "pandas", "numpy")}
    assert environment == {key: after[key] for key in environment}
    assert before["cases"].keys() == after["cases"].keys()
    cases = []
    for name, old in before["cases"].items():
        new = after["cases"][name]
        for key in ("physical", "tables", "mapping", "metadata"):
            _compare(old[key], new[key], path=f"{name}/{key}", tolerant=False)
        maximum = _compare(old["ac"], new["ac"], path=f"{name}/ac", tolerant=True)
        cases.append(
            dict(
                name=name,
                physical_sha256=_digest(old["physical"]),
                input_tables_sha256=_digest(old["tables"]),
                mapping_sha256=_digest(old["mapping"]),
                input_table_count=len(old["tables"]),
                input_bus_rows=len(old["tables"]["bus"]["rows"]),
                input_line_rows=len(old["tables"]["line"]["rows"]),
                ac_tables=len(old["ac"]["tables"]) if old["ac"] else 0,
                ac_max_absolute_difference=maximum if old["ac"] else None,
                admissible=old["ac"]["admissible"] if old["ac"] else None,
            )
        )
    report = dict(
        baseline=before["revision"],
        candidate=after["revision"],
        environment=environment,
        input_comparison="exact",
        ac_tolerances=dict(absolute=_ABS_TOL, relative=_REL_TOL),
        cases=cases,
    )
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("capture")
    collect.add_argument("output", type=Path)
    collect.add_argument("--revision", required=True)
    comparison = commands.add_parser("compare")
    for argument in ("before", "after", "output"):
        comparison.add_argument(argument, type=Path)
    args = parser.parse_args()
    if args.command == "capture":
        capture(args.output, args.revision)
    else:
        compare(args.before, args.after, args.output)


if __name__ == "__main__":
    main()
