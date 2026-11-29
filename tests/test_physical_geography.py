from collections import defaultdict
import math
from random import Random

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
import pytest

from conftest import make_bus, snapshot, snapshot_sha256
from GridGenerator import PROFILE_CATALOG, Topology, generate_grid, get_profile, grid_generator
from GridGenerator.model import BusType, Grid, Line, Route, Site, SiteRole
from GridGenerator.topology import build_level_topology
from GridVisualization import draw_grid


@pytest.mark.parametrize("name", sorted(PROFILE_CATALOG))
def test_generated_routes_have_reproducible_geometry_and_electrical_totals(name):
    profile = get_profile(name)
    grid = generate_grid(24, profile, seed=42)
    second = generate_grid(24, profile, seed=42)
    assert grid.sites == second.sites
    assert grid.routes == second.routes
    assert set(grid.sites) == {bus.site_id for bus in grid.bus_list}
    assert all(math.isfinite(value) for site in grid.sites.values() for value in (site.x_km, site.y_km))
    assert len({(site.x_km, site.y_km) for site in grid.sites.values()}) == len(grid.sites)
    assert set(grid.routes) == {line.route_id for line in grid.line_list if not line.is_transformer}

    configs = {level.voltage_kv: level for level in profile.voltage_levels}
    for line in grid.line_list:
        if line.is_transformer:
            assert line.start_bus.site_id == line.end_bus.site_id == line.site_id
            continue
        route = grid.routes[line.route_id]
        assert {route.start_site_id, route.end_site_id} == {line.start_bus.site_id, line.end_bus.site_id}
        start, end = (grid.sites[site_id] for site_id in (route.start_site_id, route.end_site_id))
        assert route.points_km[0] == (start.x_km, start.y_km)
        assert route.points_km[-1] == (end.x_km, end.y_km)
        assert route.length_km == pytest.approx(
            sum(math.dist(a, b) for a, b in zip(route.points_km, route.points_km[1:]))
        )
        assert route.length_km > 0
        config = configs[line.start_bus.u_nom]
        minimum, maximum = config.line_length_km
        assert minimum - 1e-12 <= route.length_km <= maximum + 1e-12
        assert line.length_km == route.length_km
        passport = line.passport
        assert passport is not None
        assert passport in config.line_passports
        assert line.ampacity_ka == passport.ampacity_ka
        assert (line.r, line.x, line.b) == pytest.approx(
            (
                route.length_km * passport.r0_ohm_per_km,
                route.length_km * passport.x0_ohm_per_km,
                route.length_km * passport.b0_siemens_per_km,
            )
        )


def test_source_load_and_substation_roles_match_the_assigned_assets():
    grid = generate_grid(24, get_profile("M4"), seed=42)
    expected = defaultdict(set)
    (boundary,) = (bus for bus in grid.bus_list if bus.id == grid.operating_scenario.boundary_bus_id)
    assert boundary.type is BusType.VD
    expected[boundary.site_id].add(SiteRole.INTERTIE)
    for bus in grid.bus_list:
        if bus.type in (BusType.VD, BusType.PV):
            expected[bus.site_id].add(SiteRole.SOURCE)
        if bus.p_load or bus.q_load:
            expected[bus.site_id].add(SiteRole.LOAD)
    for line in grid.line_list:
        if line.is_transformer:
            expected[line.site_id].add(SiteRole.SUBSTATION)
    assert {role for roles in expected.values() for role in roles} == {
        SiteRole.SOURCE,
        SiteRole.LOAD,
        SiteRole.SUBSTATION,
        SiteRole.INTERTIE,
    }
    assert {key: site.roles for key, site in grid.sites.items()} == {
        key: expected[key] or {SiteRole.TRANSIT} for key in grid.sites
    }


def test_geographic_tree_changes_when_only_site_coordinates_change():
    buses = [make_bus(i, 110.0, BusType.PQ) for i in range(1, 5)]
    for bus in buses:
        bus.site_id = bus.id

    def pairs(coordinates):
        sites = {bus.id: Site(bus.id, x_km, 0.0) for bus, x_km in zip(buses, coordinates, strict=True)}
        edges = build_level_topology(
            buses,
            Topology.RADIAL,
            0.0,
            rng=Random(42),
            sites=sites,
            preferred_root=buses[0],
            length_km=(0.1, 10.0),
        )
        return {tuple(sorted((first.id, second.id))) for first, second in edges}

    assert pairs([0.0, 1.0, 2.0, 3.0]) == {(1, 2), (2, 3), (3, 4)}
    assert pairs([0.0, 2.0, 1.0, 3.0]) == {(1, 3), (2, 3), (2, 4)}


def test_normal_generator_passes_geography_to_topology_before_electrical_parameters(monkeypatch):
    stages = []
    topology = grid_generator.build_level_topology
    plan_route = grid_generator.plan_route
    electrical = grid_generator.create_line_from_edge
    transformer = grid_generator.create_transformer_line

    def observe_topology(*args, **kwargs):
        sites = kwargs["sites"]
        for bus in kwargs["buses"]:
            assert bus.site_id in sites
            if bus.type in (BusType.PV, BusType.VD):
                assert SiteRole.SOURCE in sites[bus.site_id].roles
            if bus.p_load or bus.q_load:
                assert SiteRole.LOAD in sites[bus.site_id].roles
        stages.append("topology")
        return topology(*args, **kwargs)

    def observe_route(*args, **kwargs):
        stages.append("route")
        return plan_route(*args, **kwargs)

    def observe_electrical(*args, **kwargs):
        assert kwargs["route"].length_km > 0
        stages.append("electrical")
        return electrical(*args, **kwargs)

    def observe_transformer(*args, **kwargs):
        stages.append("electrical")
        return transformer(*args, **kwargs)

    monkeypatch.setattr(grid_generator, "build_level_topology", observe_topology)
    monkeypatch.setattr(grid_generator, "plan_route", observe_route)
    monkeypatch.setattr(grid_generator, "create_line_from_edge", observe_electrical)
    monkeypatch.setattr(grid_generator, "create_transformer_line", observe_transformer)
    profile = get_profile("M4")
    grid = generate_grid(24, profile, seed=42)
    first_electrical = stages.index("electrical")
    assert stages[:first_electrical].count("topology") == len(profile.voltage_levels)
    assert stages[:first_electrical].count("route") == len(grid.routes)
    assert stages[first_electrical:] == ["electrical"] * len(grid.line_list)


def test_parallel_circuits_share_a_route_with_a_bend():
    grid = generate_grid(24, get_profile("M4"), seed=42)
    shared = [data for *_, data in grid.route_graph.edges(keys=True, data=True) if len(data["lines"]) > 1]
    assert shared
    assert all(data["route"] is grid.routes[data["lines"][0].route_id] for data in shared)
    assert any(
        len(route.points_km) > 2 and route.length_km > math.dist(route.points_km[0], route.points_km[-1])
        for route in (data["route"] for data in shared)
    )
    for data in shared:
        assert {line.route_id for line in data["lines"]} == {data["route"].route_id}


def test_generated_alternative_routes_have_distinct_geometry_between_shared_sites():
    grid = generate_grid(24, get_profile("M4"), seed=42)
    paths_by_pair = defaultdict(list)
    for route in grid.routes.values():
        start, end = route.start_site_id, route.end_site_id
        pair = min(start, end), max(start, end)
        path = route.points_km if start <= end else route.points_km[::-1]
        paths_by_pair[pair].append(path)

    alternatives = [paths for paths in paths_by_pair.values() if len(paths) > 1]
    assert alternatives
    assert all(len(set(paths)) == len(paths) for paths in alternatives)


def test_distinct_routes_between_the_same_sites_keep_distinct_polylines():
    start = make_bus(1, 110.0, BusType.VD)
    end = make_bus(2, 110.0, BusType.PQ)
    start.site_id, end.site_id = 1, 2
    sites = [Site(1, 0.0, 0.0, frozenset({SiteRole.SOURCE})), Site(2, 6.0, 0.0, frozenset({SiteRole.TRANSIT}))]
    straight = Route(1, 1, 2, ((0.0, 0.0), (6.0, 0.0)))
    bent = Route(2, 1, 2, ((0.0, 0.0), (3.0, 4.0), (6.0, 0.0)))
    lines = [
        Line(start, end, 1.0, 1.0, 0.0, 0.0, 1.0, route_id=route, circuit_id=circuit)
        for route, circuit in [(1, 101), (1, 102), (2, 103)]
    ]
    grid = Grid([start, end], lines, sites=sites, routes=[straight, bent])

    assert grid.routes[1].length_km == 6.0
    assert grid.routes[2].length_km == 10.0
    assert grid.route_graph[1][2][1]["route"] is straight
    assert grid.route_graph[1][2][1]["lines"] == tuple(lines[:2])
    assert grid.route_graph[1][2][2]["route"] is bent
    assert grid.route_graph[1][2][2]["lines"] == (lines[2],)

    close_bend = Route(2, 1, 2, ((0.0, 0.0), (3.0, 4.0 + 1e-13), (6.0, 0.0)))
    reordered = Grid([start, end], lines, sites=reversed(sites), routes=[close_bend, straight])
    assert snapshot_sha256(snapshot(grid)) == snapshot_sha256(snapshot(reordered))

    with pytest.raises(TypeError):
        grid.sites[1] = sites[1]
    with pytest.raises(TypeError):
        grid.routes[1] = bent


def test_manual_grid_rejects_inconsistent_physical_metadata():
    start = make_bus(1, 110.0, BusType.VD)
    end = make_bus(2, 110.0, BusType.PQ)
    start.site_id, end.site_id = 1, 2
    sites = [Site(1, 0, 0), Site(2, 6, 0), Site(3, 3, 4)]
    route = Route(10, 1, 2, ((0, 0), (6, 0)))
    grid_args = ([start, end], [])

    with pytest.raises(ValueError, match="Duplicate site ID 1"):
        Grid(*grid_args, sites=[*sites, sites[0]])
    with pytest.raises(ValueError, match="Duplicate route ID 10"):
        Grid(*grid_args, sites=sites, routes=[route, route])
    with pytest.raises(ValueError, match="known sites"):
        Grid(*grid_args, sites=sites[:1], routes=[route])
    with pytest.raises(ValueError, match="geometry must end at its sites"):
        Grid(*grid_args, sites=sites, routes=[Route(10, 1, 2, ((0, 0), (5, 0)))])
    different_ends = Route(10, 1, 3, ((0, 0), (3, 4)))
    branch = Line(start, end, 1, 1, 0, 0, 1, route_id=10)
    with pytest.raises(ValueError, match="does not join the sites"):
        Grid([start, end], [branch], sites=sites, routes=[different_ends])


def test_changing_display_layout_keeps_full_physical_and_electrical_snapshot():
    grid = generate_grid(24, get_profile("M4"), seed=42)
    before = snapshot(grid)
    positions = []
    for layout in ("shell", "spectral"):
        figure = Figure()
        FigureCanvasAgg(figure)
        _, axes = draw_grid(grid, ax=figure.subplots(), layout=layout)
        positions.append([label.get_position() for label in axes.texts])
        assert snapshot(grid) == before

    assert positions[0] != positions[1]
