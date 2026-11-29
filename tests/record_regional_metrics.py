"""Measure physical grid samples for roadmap item 23 without running AC solves."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
import hashlib
from math import dist, fsum
from pathlib import Path
import platform
import subprocess

import networkx as nx

from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from record_baseline import ROOT, write_json


_REGIONAL_LINE_KM = {
    "M1": {110: (5, 40), 220: (20, 120)},
    "M2": {110: (10, 80), 220: (30, 180)},
    "M3": {220: (30, 200), 500: (80, 350)},
    "M4": {750: (150, 600)},
}


def distribution(observations):
    values = sorted(observations)
    if not values:
        return {"n": 0}

    def percentile(p):
        index = (len(values) - 1) * p
        lower = int(index)
        return values[lower] + (values[min(lower + 1, len(values) - 1)] - values[lower]) * (index - lower)

    return {
        "n": len(values),
        "min": values[0],
        "p10": percentile(0.1),
        "median": percentile(0.5),
        "p90": percentile(0.9),
        "max": values[-1],
    }


def measure_grid(grid):
    """Count circuits, routes, physical sites and apparatus in a single realization."""
    layers = defaultdict(lambda: {"counts": Counter(), "samples": defaultdict(list)})
    buses_by_site = defaultdict(list)
    devices = defaultdict(list)
    for bus in grid.bus_list:
        buses_by_site[bus.site_id].append(bus)
    for line in grid.line_list:
        if line.is_transformer:
            devices[line.equipment_id].append(line)

    physical = grid.graph
    stars = {group.star_bus for group in grid.transformer_groups.values()}
    branch_bridges = set(nx.bridges(physical))
    paired = sum(len(keys) - 1 for u, neighbors in physical.adj.items() for v, keys in neighbors.items() if u.id < v.id)
    cycle_rank = physical.number_of_edges() - len(physical) + nx.number_connected_components(physical)
    graph = {
        "components": nx.number_connected_components(physical),
        "cycle_rank": cycle_rank,
        "circuit_bridges": sum(
            (line.start_bus, line.end_bus) in branch_bridges or (line.end_bus, line.start_bus) in branch_bridges
            for line in grid.line_list
            if not line.is_transformer
        ),
        "two_branch_basis_cycles": paired,
        "buses": len(physical) - len(stars),
        "sites": len(grid.sites),
        "circuits": sum(not line.is_transformer for line in grid.line_list),
        "routes": len(grid.routes),
        "apparatus": len(devices),
        "requested_p_mw": fsum(bus.p_load for bus in physical if bus not in stars),
        "requested_q_mvar": fsum(bus.q_load for bus in physical if bus not in stars),
        "scheduled_local_p_mw": fsum(bus.p_gen for bus in physical if bus not in stars),
    }
    station_devices = defaultdict(list)
    for equipment_id, branches in devices.items():
        group = grid.transformer_groups.get(equipment_id)
        if group is None:
            (line,) = branches
            terminals = (line.start_bus, line.end_bus)
            rated_mva = line.rated_mva
        else:
            terminals = group.terminals
            rated_mva = group.passport.rated_mva[0]
        site_ids = {bus.site_id for bus in terminals}
        if len(site_ids) != 1 or None in site_ids:
            raise ValueError(f"Apparatus {equipment_id} has no single physical site")
        classes = tuple(sorted((bus.u_nom for bus in terminals), reverse=True))
        station_devices[site_ids.pop()].append((classes, rated_mva))

    substations = defaultdict(lambda: {"counts": Counter(), "samples": defaultdict(list), "combinations": Counter()})
    for site_id, equipment in station_devices.items():
        voltage = max(bus.u_nom for bus in buses_by_site[site_id] if bus not in stars)
        target = substations[voltage]
        ratings = [mva for _, mva in equipment if mva is not None]
        target["counts"].update(sites=1, apparatus=len(equipment), rated_apparatus=len(ratings))
        target["combinations"].update("/".join(f"{kv:g}" for kv in classes) for classes, _ in equipment)
        target["samples"]["apparatus_per_site"].append(len(equipment))
        target["samples"]["apparatus_mva"].extend(ratings)
        if len(ratings) == len(equipment):
            target["samples"]["installed_mva_per_site"].append(fsum(ratings))

    fragments = defaultdict(nx.MultiGraph)
    for start, end, data in grid.route_graph.edges(data=True):
        route = data["route"]
        lines = data["lines"]
        if route is None:
            raise ValueError("A circuit has no physical route")
        voltage = lines[0].start_bus.u_nom
        kinds = {line.passport.construction.split()[0] for line in lines if line.passport is not None}
        if len(kinds) != 1 or any(line.passport is None for line in lines):
            raise ValueError(f"Route {route.route_id} has no unique construction medium")
        (medium,) = kinds
        cell = layers[voltage, medium]
        cell["counts"].update(circuits=len(lines), routes=1, multichain_routes=len(lines) > 1)
        cell["samples"]["circuit_km"].extend(line.length_km for line in lines)
        cell["samples"]["route_km"].append(route.length_km)
        direct = dist(route.points_km[0], route.points_km[-1])
        if direct > 0:
            cell["samples"]["route_to_direct_ratio"].append(route.length_km / direct)
        role = route.role.value if route.role is not None else "unmarked"
        fragments[voltage, medium, role].add_edge(start, end, km=route.length_km, direct=direct, circuits=len(lines))

    fragment_rows = {}
    for identity, fragment in fragments.items():
        edges = [values for _, _, values in fragment.edges(data=True)]
        degrees = [degree for _, degree in fragment.degree]
        components = nx.number_connected_components(fragment)
        fragment_rows[identity] = {
            "counts": Counter(
                routes=len(edges),
                sites=len(degrees),
                degree_one_sites=degrees.count(1),
                multichain_routes=sum(row["circuits"] > 1 for row in edges),
            ),
            "samples": {
                "route_km": [row["km"] for row in edges],
                "route_to_direct_ratio": [row["km"] / row["direct"] for row in edges if row["direct"] > 0],
                "site_degree": degrees,
                "components": [components],
                "route_bridges": [len(list(nx.bridges(fragment)))],
                "route_cycle_rank": [len(edges) - len(fragment) + components],
                "fragment_km": [fsum(row["km"] for row in edges)],
                "branches_at_backbone_sites": [],
            },
        }
    if (220, "overhead", "backbone") in fragments and (220, "overhead", "branch") in fragments:
        main_nodes = fragments[220, "overhead", "backbone"]
        branches = fragments[220, "overhead", "branch"]
        fragment_rows[220, "overhead", "branch"]["samples"]["branches_at_backbone_sites"].append(
            sum(branches.degree[site] for site in main_nodes if site in branches)
        )

    graph["installed_transformer_mva"] = fsum(
        mva for equipment in station_devices.values() for _, mva in equipment if mva is not None
    )
    graph["circuit_km"] = fsum(value for layer in layers.values() for value in layer["samples"]["circuit_km"])
    graph["route_km"] = fsum(route.length_km for route in grid.routes.values())
    graph["substations"] = len(station_devices)
    components = graph["components"]
    graph["apparatus_bridges"] = 0
    for equipment_id, lines in devices.items():
        if len(lines) == 1:
            (line,) = lines
            separates = (line.start_bus, line.end_bus) in branch_bridges or (
                line.end_bus,
                line.start_bus,
            ) in branch_bridges
        else:
            group = grid.transformer_groups[equipment_id]
            without_group = nx.subgraph_view(physical, filter_node=lambda bus: bus != group.star_bus)
            separates = nx.number_connected_components(without_group) > components
        graph["apparatus_bridges"] += separates

    physical_bus_classes = Counter(bus.u_nom for bus in physical if bus not in stars)
    return {
        "grid": graph,
        "layers": layers,
        "substations": substations,
        "fragments": fragment_rows,
        "buses_by_voltage": physical_bus_classes,
    }


def ratio(numerator, denominator):
    return {
        "numerator": numerator,
        "denominator": denominator,
        "fraction": numerator / denominator if denominator else None,
    }


def aggregate_rows(grids, key):
    combined = defaultdict(lambda: {"counts": Counter(), "samples": defaultdict(list), "combinations": Counter()})
    for grid in grids:
        for identity, row in grid[key].items():
            cell = combined[identity]
            cell["counts"].update(row["counts"])
            cell["combinations"].update(row.get("combinations", {}))
            for name, samples in row["samples"].items():
                cell["samples"][name].extend(samples)
    rows = []
    for identity, cell in sorted(combined.items()):
        names = ("kv", "medium", "role") if key == "fragments" else ("kv", "medium")
        dimensions = identity if isinstance(identity, tuple) else (identity,)
        row = dict(zip(names[: len(dimensions)], dimensions, strict=True))
        counts, samples = cell["counts"], cell["samples"]
        row["counts"] = dict(counts)
        row["distribution"] = {name: distribution(values) for name, values in samples.items() if values}
        if key == "layers":
            row["circuit_km"] = fsum(samples["circuit_km"])
            row["route_km"] = fsum(samples["route_km"])
        if key == "substations":
            row["known_installed_mva"] = fsum(samples["apparatus_mva"])
            row["apparatus_by_voltage_combination"] = dict(cell["combinations"])
        if key in ("layers", "fragments"):
            row["multichain_route_share"] = ratio(counts["multichain_routes"], counts["routes"])
        if key == "fragments":
            row["degree_one_site_share"] = ratio(counts["degree_one_sites"], counts["sites"])
        rows.append(row)
    return rows


def aggregate_series(grids):
    overall = {name: distribution(grid["grid"][name] for grid in grids) for name in grids[0]["grid"]}
    overall["two_branch_basis_share"] = ratio(
        sum(g["grid"]["two_branch_basis_cycles"] for g in grids), sum(g["grid"]["cycle_rank"] for g in grids)
    )
    layers = aggregate_rows(grids, "layers")
    medium_totals = defaultdict(list)
    for layer in layers:
        medium_totals[layer["medium"]].append(layer["circuit_km"])
    for layer in layers:
        layer["circuit_km_share_within_medium"] = ratio(layer["circuit_km"], fsum(medium_totals[layer["medium"]]))
    total_km = fsum(layer["circuit_km"] for layer in layers)
    length_by_medium = {medium: ratio(fsum(lengths), total_km) for medium, lengths in sorted(medium_totals.items())}
    classes = sorted({voltage for grid in grids for voltage in grid["buses_by_voltage"]})
    buses_by_voltage = [
        {"kv": voltage, **distribution(grid["buses_by_voltage"][voltage] for grid in grids)} for voltage in classes
    ]
    return {
        "overall": overall,
        "layers": layers,
        "buses_by_voltage": buses_by_voltage,
        "circuit_km_share_by_medium": length_by_medium,
        "substations": aggregate_rows(grids, "substations"),
        "fragments": aggregate_rows(grids, "fragments"),
    }


def _lengths_valid(grid, voltage, bounds):
    layer = grid["layers"].get((voltage, "overhead"))
    if layer is None:
        return False
    lower, upper = bounds
    return all(lower - 1e-8 <= length <= upper + 1e-8 for length in layer["samples"]["route_km"])


def structural_checks(grid, profile, size):
    buses = grid["buses_by_voltage"]
    fragments = grid["fragments"]
    graph = grid["grid"]
    checks = {"physical_bus_count": graph["buses"] == size, "connected": graph["components"] == 1}
    checks.update(
        {
            f"route_length_{voltage}_kv": _lengths_valid(grid, voltage, bounds)
            for voltage, bounds in _REGIONAL_LINE_KM.get(profile, {}).items()
        }
    )
    if profile == "M1":
        backbone = fragments[110, "overhead", "backbone"]
        checks.update(
            backbone_cycles=1 <= backbone["samples"]["route_cycle_rank"][0] <= 3,
            lower_voltage_tail=(110, "overhead", "branch") in fragments,
        )
    elif profile == "M2":
        backbone = fragments[220, "overhead", "backbone"]
        checks.update(
            backbone_cycles=1 <= backbone["samples"]["route_cycle_rank"][0] <= 2,
            voltage_allocation=(6 <= buses[220] <= 30 and buses[110] >= (18 if size == 24 else 20)),
        )
    elif profile == "M3":
        checks["voltage_allocation"] = 4 <= buses[500] <= 20 and buses[220] >= 15
    elif profile == "M4":
        upper_routes = grid["layers"][750, "overhead"]["counts"]["routes"]
        checks["upper_buses_and_routes"] = 2 <= buses[750] <= 6 and 1 <= upper_routes <= 6
    elif profile == "M5":
        main = fragments[220, "overhead", "backbone"]["samples"]
        forks = fragments[220, "overhead", "branch"]["samples"]
        checks.update(
            voltage_allocation=3 <= buses[220] <= 12,
            backbone_path=main["components"] == [1]
            and main["route_cycle_rank"] == [0]
            and max(main["site_degree"]) <= 2
            and 150 <= main["fragment_km"][0] <= 500,
            backbone_branches=1 <= forks["branches_at_backbone_sites"][0] <= 3,
        )
    elif profile in ("A", "B", "C"):
        expected = {"A": {"underground"}, "B": {"overhead"}, "C": {"overhead", "underground"}}
        checks["distribution_voltage_and_medium"] = (
            set(buses) == {0.4, 10} and {medium for _, medium in grid["layers"]} == expected[profile]
        )
    return checks


def m3_length_share(grids):
    lengths = [
        (
            fsum(grid["layers"][500, "overhead"]["samples"]["circuit_km"]),
            fsum(grid["layers"][220, "overhead"]["samples"]["circuit_km"]),
        )
        for grid in grids
    ]
    overhead_500, overhead_220 = map(fsum, zip(*lengths, strict=True))
    share = ratio(overhead_500, overhead_500 + overhead_220)
    return {
        **share,
        "circuit_km_220": overhead_220,
        "per_grid_fraction": distribution(upper / (upper + lower) for upper, lower in lengths),
        "target_fraction": [0.31, 0.38],
        "kegoc_reference_fraction": 0.3444,
        "kegoc_delta_pp": (share["fraction"] - 0.3444) * 100,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILE_CATALOG, action="append")
    parser.add_argument("--output", type=Path, default=ROOT / "tests" / "baselines" / "regional_metrics_23.json")
    args = parser.parse_args()
    scope = ("src",)
    report = {
        "format": "grid-regional-metrics-23-v1",
        "seed_range_inclusive": [0, 99],
        "source": {
            "commit": subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=ROOT, text=True).strip(),
            "dirty": bool(subprocess.check_output(("git", "status", "--porcelain", "--", *scope), cwd=ROOT)),
            "dirty_scope": scope,
        },
        "measurement_script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "environment": dict(platform=platform.platform(), python=platform.python_version(), networkx=nx.__version__),
        "series": [],
    }
    for name in args.profile or PROFILE_CATALOG:
        for size in (24, 48):
            grids = [measure_grid(generate_grid(size, get_profile(name), seed=seed)) for seed in range(100)]
            row = dict(profile=name, bus_count=size, count=len(grids), **aggregate_series(grids))
            if name == "M3":
                row["overhead_500_share"] = m3_length_share(grids)
                upper = next(layer for layer in row["layers"] if layer["kv"] == 500 and layer["medium"] == "overhead")
                share = upper["multichain_route_share"]["fraction"]
                row["overhead_500_multichain_target"] = {
                    "fraction": share,
                    "target_fraction": [0.30, 0.70],
                    "inside_target": 0.30 <= share <= 0.70,
                }
            totals = Counter()
            for grid in grids:
                totals.update({name: int(not passed) for name, passed in structural_checks(grid, name, size).items()})
            row["structural_violations_by_check"] = dict(sorted(totals.items()))
            report["series"].append(row)
            print(name, size, len(grids), flush=True)
    write_json(args.output, report)


if __name__ == "__main__":
    main()
