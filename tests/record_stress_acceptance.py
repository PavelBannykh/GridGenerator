"""Predeclared regional stress controls, independent of nominal acceptance."""

from __future__ import annotations

from copy import copy
from dataclasses import asdict, replace
from math import fsum, isclose, isfinite
from pathlib import Path
import platform
import subprocess

from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from GridGenerator.contingencies import catalog_contingencies
from GridGenerator.line_catalog import OVERHEAD_330_KV
from GridGenerator.line_equivalents import passport_pi
from GridGenerator.model import Bus, BusType, Grid, Line, Route, RouteRole, Site, SiteRole
from GridGenerator.power_flow import PowerFlowError, PowerFlowSettings, solve_power_flow
from record_baseline import ROOT, write_json


BASE_SETTINGS = PowerFlowSettings(enforce_q_limits=True)
SEED_BY_PROFILE = {name: 0 if name == "A" else 42 for name in PROFILE_CATALOG}
M5_EXPECTED_LOST_BUSES = (9, 10, 11, 12, 13, 15, 17, 18, 20, 21, 22, 23, 24)
M5_EXPECTED_LOSS_MW = 44.45315284453371
M4_TAIL_MW = 60.0


def _result_summary(result):
    net = result.net
    return {
        "converged": result.converged,
        "admissible": result.admissible,
        "iterations": result.iterations,
        "settings": asdict(result.settings),
        "requested_load_mw": float((net.load.p_mw * net.load.scaling).sum()),
        "local_generation_mw": float(net.res_gen.p_mw.sum() + net.res_sgen.p_mw.sum()),
        "external_p_mw": float(net.res_ext_grid.p_mw.sum()),
        "external_q_mvar": float(net.res_ext_grid.q_mvar.sum()),
        "served_load_mw": result.power_balance.served_load_mw,
        "active_losses_mw": result.power_balance.series_losses_mw + result.power_balance.shunt_mw,
        "voltage_pu_extent": [
            float(result.physical_bus_voltages_pu.min()),
            float(result.physical_bus_voltages_pu.max()),
        ],
        "controls": asdict(result.reactive) if result.reactive is not None else None,
        "violations": [asdict(violation) for violation in result.violations],
    }


def _error_summary(error):
    return {
        "converged": False,
        "error_type": type(error).__name__,
        "message": str(error),
        "iterations": getattr(error, "iterations", None),
    }


def _copy_controls(net, base_net):
    for table, columns in (
        ("gen", ("p_mw", "vm_pu")),
        ("sgen", ("p_mw", "q_mvar")),
        ("ext_grid", ("vm_pu",)),
        ("shunt", ("step",)),
        ("trafo", ("tap_pos",)),
    ):
        for column in columns:
            if column in base_net[table]:
                net[table].loc[:, column] = base_net[table][column]


def external_p_control(name):
    seed = SEED_BY_PROFILE[name]
    case = {"profile": name, "bus_count": 24, "seed": seed, "kind": "tight_external_p_ceiling"}
    grid = generate_grid(24, get_profile(name), seed=seed)
    try:
        base = solve_power_flow(grid, BASE_SETTINGS)
    except PowerFlowError as error:
        return {**case, "passed": False, "base": _error_summary(error)}
    case["base"] = _result_summary(base)
    if not base.admissible:
        return {**case, "passed": False}
    demand = case["base"]["requested_load_mw"]
    local = case["base"]["local_generation_mw"]
    ceiling = demand - local - 0.05 * demand
    stress = copy(grid)
    scenario = grid.operating_scenario
    stress.operating_scenario = replace(
        scenario,
        external_p_ratio=(scenario.external_p_ratio[0], ceiling / demand),
    )
    case["expectation"] = {
        "code": "external_p_limit",
        "bound": "upper",
        "limit_mw": ceiling,
        "lossless_need_mw": demand - local,
        "ceiling_reduction_fraction_of_demand": 0.05,
        "fixed_local_generation_mw": local,
    }
    settings = replace(BASE_SETTINGS, dispatch_enabled=False, reactive_control=False)

    try:
        solved = solve_power_flow(stress, settings, configure_net=lambda net, _: _copy_controls(net, base.net))
    except PowerFlowError as error:
        return {**case, "passed": False, "actual": _error_summary(error)}
    actual = _result_summary(solved)
    expected_excess = 0.05 * demand + actual["active_losses_mw"]
    actual_excess = actual["external_p_mw"] - ceiling
    passed = (
        demand > 0
        and isclose(actual["requested_load_mw"], demand, abs_tol=1e-8)
        and isclose(actual["local_generation_mw"], local, abs_tol=1e-8)
        and isclose(actual_excess, expected_excess, abs_tol=max(1e-6, 1e-8 * demand))
        and any(
            v.code == "external_p_limit" and v.bound == "upper" and isclose(v.limit, ceiling, abs_tol=1e-8)
            for v in solved.violations
        )
    )
    return {
        **case,
        "passed": passed,
        "actual": actual,
        "calculated_excess_mw": expected_excess,
        "observed_excess_mw": actual_excess,
    }


def _m4_with_radial_tap():
    grid = generate_grid(24, get_profile("M4"), seed=42)
    supply = min((bus for bus in grid.bus_list if bus.u_nom == 330), key=lambda bus: bus.id)
    anchor = grid.sites[supply.site_id]
    new_site = Site(max(grid.sites) + 1, anchor.x_km + 65, anchor.y_km, frozenset({SiteRole.LOAD}))
    tail = Bus(25, 330, BusType.PQ, M4_TAIL_MW, 17.5, 0, 0, 0, 0, 330, 0, 0, site_id=new_site.site_id)
    route = Route(
        max(grid.routes) + 1, anchor.site_id, new_site.site_id, (anchor.point_km, new_site.point_km), RouteRole.BRANCH
    )
    passport = OVERHEAD_330_KV[-1]
    z, y = passport_pi(passport, route.length_km)
    circuit = max(line.circuit_id or 0 for line in grid.line_list) + 1
    branch = Line(
        supply,
        tail,
        z.real,
        z.imag,
        y.real,
        -y.imag,
        1.0,
        length_km=route.length_km,
        passport=passport,
        circuit_id=circuit,
        route_id=route.route_id,
    )
    return Grid(
        [*grid.bus_list, tail],
        [*grid.line_list, branch],
        sites=[*grid.sites.values(), new_site],
        routes=[*grid.routes.values(), route],
        operating_scenario=grid.operating_scenario,
        reactive_plan=grid.reactive_plan,
        contingency_protection=grid.contingency_protection,
    ), branch


def radial_feed_control(name):
    if name == "M4":
        grid, opening = _m4_with_radial_tap()
        expected_buses, expected_mw = (25,), M4_TAIL_MW
        fixture = "M4 with one synthetic 330 kV radial 60 MW bus"
    elif name == "M5":
        grid = generate_grid(24, get_profile("M5"), seed=42)
        opening = next(line for line in grid.line_list if line.circuit_id == 1)
        expected_buses, expected_mw = M5_EXPECTED_LOST_BUSES, M5_EXPECTED_LOSS_MW
        fixture = "M5 first circuit of the main supply route"
    else:
        raise ValueError(f"No predeclared radial control for {name}")
    case = {
        "profile": name,
        "seed": 42,
        "bus_count": len(grid.bus_list),
        "fixture": fixture,
        "kind": "lose_only_radial_feed",
        "expectation": {
            "code": "unserved_load",
            "circuit_id": opening.circuit_id,
            "bus_ids": expected_buses,
            "unserved_load_mw": expected_mw,
        },
    }
    catalogue = next(item for item in catalog_contingencies(grid) if item.key == ("circuit", opening.circuit_id))
    case["predicted_bus_ids"] = catalogue.expected_unserved_bus_ids
    try:
        base = solve_power_flow(grid, BASE_SETTINGS)
    except PowerFlowError as error:
        return {**case, "passed": False, "base": _error_summary(error)}
    case["base"] = _result_summary(base)
    if not base.admissible:
        return {**case, "passed": False}

    def configure(net, mapping):
        _copy_controls(net, base.net)
        mapping.set_line_in_service(net, opening, False)

    try:
        solved = solve_power_flow(grid, replace(BASE_SETTINGS, contingency=True), configure_net=configure)
    except PowerFlowError as error:
        return {**case, "passed": False, "actual": _error_summary(error)}
    actual = _result_summary(solved)
    unserved = actual["requested_load_mw"] - actual["served_load_mw"]
    outaged_buses = tuple(
        sorted(
            bus.id
            for bus, index in solved.mapping.bus_to_pp.items()
            if (bus.p_load or bus.q_load) and not isfinite(solved.net.res_bus.at[index, "vm_pu"])
        )
    )
    reported_mw = fsum(item.value for item in solved.violations if item.code == "unserved_load" and item.unit == "MW")
    passed = (
        outaged_buses == catalogue.expected_unserved_bus_ids == expected_buses
        and not catalogue.protected
        and expected_mw > 0
        and isclose(unserved, expected_mw, abs_tol=1e-6)
        and isclose(reported_mw, expected_mw, abs_tol=1e-6)
        and solved.branch(opening).i_start == solved.branch(opening).i_end == 0
    )
    return {
        **case,
        "passed": passed,
        "actual": actual,
        "unserved_bus_ids": outaged_buses,
        "unserved_load_mw": unserved,
        "recorded_unserved_load_mw": reported_mw,
    }


def insufficient_compensation_control(name):
    grid = generate_grid(24, get_profile(name), seed=42)
    case = {
        "profile": name,
        "bus_count": 24,
        "seed": 42,
        "kind": "minimum_without_inductive_compensation",
        "expectation": {"code": "external_q_limit", "bound": "lower", "load_scale": 0.6},
    }
    settings = replace(BASE_SETTINGS, load_scale=0.6, generation_scale=1.0)
    try:
        base = solve_power_flow(grid, settings)
    except PowerFlowError as error:
        return {**case, "passed": False, "base": _error_summary(error)}
    case["base"] = _result_summary(base)
    if not base.admissible:
        return {**case, "passed": False}

    def configure(net, mapping):
        _copy_controls(net, base.net)
        net.shunt.loc[list(mapping.reactor_to_pp.values()), "in_service"] = False

    try:
        solved = solve_power_flow(
            grid,
            replace(settings, reactive_control=False, dispatch_enabled=False),
            configure_net=configure,
        )
    except PowerFlowError as error:
        return {**case, "passed": False, "actual": _error_summary(error)}
    actual = _result_summary(solved)
    floor = grid.operating_scenario.external_q_ratio[0] * actual["requested_load_mw"]
    deficit = floor - actual["external_q_mvar"]
    passed = (
        deficit > 0
        and all(steps == 0 for _, steps in solved.reactive.reactor_steps)
        and any(
            v.code == "external_q_limit" and v.bound == "lower" and isclose(v.limit, floor, abs_tol=1e-8)
            for v in solved.violations
        )
    )
    return {
        **case,
        "passed": passed,
        "actual": actual,
        "external_q_deficit_mvar": deficit,
        "external_q_floor_mvar": floor,
    }


def main():
    import numpy
    import pandapower
    import scipy

    path = Path(__file__).resolve().relative_to(ROOT)
    source_scope = ("src", path.as_posix())
    report = {
        "format": "grid-stress-acceptance-24-v1",
        "source": {
            "commit": subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=ROOT, text=True).strip(),
            "dirty": bool(
                subprocess.check_output(
                    ("git", "status", "--porcelain", "--", *source_scope),
                    cwd=ROOT,
                    text=True,
                ).strip()
            ),
            "dirty_scope": source_scope,
        },
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "pandapower": pandapower.__version__,
            "numpy": numpy.__version__,
            "scipy": scipy.__version__,
        },
        "cases": [
            *(external_p_control(name) for name in PROFILE_CATALOG),
            *(radial_feed_control(name) for name in ("M4", "M5")),
            *(insufficient_compensation_control(name) for name in ("M3", "M4")),
        ],
    }
    report["passed"] = sum(case["passed"] for case in report["cases"])
    report["total"] = len(report["cases"])
    for case in report["cases"]:
        print(case["profile"], case["kind"], "pass" if case["passed"] else "fail")
    write_json(Path(__file__).parent / "baselines" / "stress_acceptance_24.json", report)
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
