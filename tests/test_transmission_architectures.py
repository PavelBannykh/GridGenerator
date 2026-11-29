import math

import networkx as nx
import pytest

from conftest import snapshot
from GridGenerator import generate_grid, get_profile
from GridGenerator.model import BusType, RouteRole, SiteRole


def voltage_routes(grid, voltage_kv):
    """Count each physical route once, even when it carries several circuits."""
    routes = {
        line.route_id: grid.routes[line.route_id]
        for line in grid.line_list
        if not line.is_transformer and line.start_bus.u_nom == line.end_bus.u_nom == voltage_kv
    }
    graph = nx.MultiGraph()
    graph.add_nodes_from(bus.site_id for bus in grid.bus_list if bus.u_nom == voltage_kv)
    for route in routes.values():
        graph.add_edge(route.start_site_id, route.end_site_id, key=route.route_id, route=route)
    return graph


def routes_with_role(graph, role):
    return graph.edge_subgraph(
        [
            (start, end, route_id)
            for start, end, route_id, route in graph.edges(keys=True, data="route")
            if route.role is role
        ]
    )


def assert_all_routes_have_stable_labels(grid, profile, count, seed):
    original = snapshot(grid)
    replay = snapshot(generate_grid(count, profile, seed=seed))
    assert replay["routes"] == original["routes"]
    assert replay["sites"] == original["sites"]


def slack_reachable_without_route(grid, slack, route_id):
    electrical = grid.graph.copy()
    for start, end, key, branch in grid.graph.edges(keys=True, data="line"):
        if branch.route_id == route_id:
            electrical.remove_edge(start, end, key)
    return nx.node_connected_component(electrical, slack)


@pytest.mark.parametrize("count", [24, 48])
@pytest.mark.parametrize("seed", [1, 7, 42])
def test_m1_has_a_fed_110_kv_ring_and_radial_load_ends(count, seed):
    profile = get_profile("M1")
    grid = generate_grid(count, profile, seed=seed)
    upper, lower = voltage_routes(grid, 220), voltage_routes(grid, 110)
    ring = routes_with_role(lower, RouteRole.BACKBONE)
    tails = routes_with_role(lower, RouteRole.BRANCH)

    assert {bus.u_nom for bus in grid.bus_list} == {110, 220}
    assert nx.is_connected(ring)
    assert 1 <= ring.number_of_edges() - ring.number_of_nodes() + 1 <= 3
    assert all(degree >= 2 for _, degree in ring.degree())
    assert ring.number_of_edges() + tails.number_of_edges() == lower.number_of_edges()
    assert nx.is_forest(tails)
    assert all(len(set(ring) & component) == 1 for component in nx.connected_components(tails))
    tail_ends = {site for site, degree in lower.degree() if degree == 1 and site not in ring}
    assert tail_ends
    assert all(SiteRole.LOAD in grid.sites[site].roles for site in tail_ends)
    assert all(route.role is RouteRole.SUPPLY for *_, route in upper.edges(data="route"))

    (slack,) = (bus for bus in grid.bus_list if bus.type is BusType.VD)
    assert slack.u_nom == 220
    feeders = [line for line in grid.line_list if line.is_transformer]
    assert feeders
    for feeder in feeders:
        assert (feeder.start_bus.u_nom, feeder.end_bus.u_nom, feeder.kt) == (220, 110, 0.5)
        assert feeder.end_bus.site_id in ring
        assert SiteRole.SUBSTATION in grid.sites[feeder.end_bus.site_id].roles
    for bus in grid.bus_list:
        if bus.site_id in tail_ends:
            assert nx.has_path(grid.graph, slack, bus)
    assert_all_routes_have_stable_labels(grid, profile, count, seed)


@pytest.mark.parametrize("count", [24, 48])
@pytest.mark.parametrize("seed", [1, 7, 42])
def test_m5_has_one_bounded_main_course_and_no_bypass_of_the_receiving_area(count, seed):
    profile = get_profile("M5")
    grid = generate_grid(count, profile, seed=seed)
    upper, lower = voltage_routes(grid, 220), voltage_routes(grid, 110)
    main = routes_with_role(upper, RouteRole.BACKBONE)
    spurs = routes_with_role(upper, RouteRole.BRANCH)
    (support,) = (site for site in grid.sites.values() if SiteRole.SUPPORT in site.roles)
    (terminal,) = (site for site in grid.sites.values() if SiteRole.TERMINAL in site.roles)
    (slack,) = (bus for bus in grid.bus_list if bus.type is BusType.VD)

    assert slack.u_nom == 220 and slack.site_id == support.site_id
    assert 3 <= upper.number_of_nodes() <= 12
    assert nx.is_tree(upper)
    assert nx.is_tree(main)
    assert {site for site, degree in main.degree() if degree == 1} == {support.site_id, terminal.site_id}
    assert all(degree <= 2 for _, degree in main.degree())
    main_lengths = [route.length_km for *_, route in main.edges(data="route")]
    assert len(main_lengths) >= 2
    assert 150 <= math.fsum(main_lengths) <= 500
    assert min(main_lengths) < 150
    segment_minimum, segment_maximum = next(
        level.line_length_km for level in profile.voltage_levels if level.voltage_kv == 220
    )
    assert all(segment_minimum - 1e-12 <= length <= segment_maximum + 1e-12 for length in main_lengths)
    assert main.number_of_edges() + spurs.number_of_edges() == upper.number_of_edges()
    spur_count = sum((start in main) != (end in main) for start, end in spurs.edges())
    assert 1 <= spur_count <= 3
    assert all(set(main) & component == {terminal.site_id} for component in nx.connected_components(spurs))
    assert all(route.role is RouteRole.LOCAL for *_, route in lower.edges(data="route"))

    feeders = [line for line in grid.line_list if line.is_transformer]
    assert all((line.start_bus.u_nom, line.end_bus.u_nom, line.kt) == (220, 110, 0.5) for line in feeders)
    receiving_feeds = {line.start_bus.site_id for line in feeders}
    assert terminal.site_id in receiving_feeds
    assert set(main) & receiving_feeds == {terminal.site_id}
    assert receiving_feeds <= set(spurs) | {terminal.site_id}
    hv_count = sum(bus.u_nom == 220 for bus in grid.bus_list)
    selected = max(1, round(profile.transformers[0].fraction * hv_count))
    assert len({line.start_bus for line in feeders}) == selected
    if count == 24:
        assert (hv_count, selected) == (8, 4)

    (previous_site,) = main.neighbors(terminal.site_id)
    (last_route_id,) = main[previous_site][terminal.site_id]
    assert nx.is_connected(grid.graph)
    reachable = slack_reachable_without_route(grid, slack, last_route_id)
    assert reachable.isdisjoint(bus for bus in grid.bus_list if bus.u_nom == 110)
    for site_id in lower:
        site = grid.sites[site_id]
        assert math.dist(site.point_km, terminal.point_km) <= 50
        assert math.dist(site.point_km, terminal.point_km) < math.dist(site.point_km, support.point_km)

    assert_all_routes_have_stable_labels(grid, profile, count, seed)


def test_m5_full_transformer_fraction_keeps_upstream_outlets_separate_from_served_loads():
    profile = get_profile("M5")
    profile.transformers[0].fraction = 1
    grid = generate_grid(24, profile, seed=42)
    feeds = [line for line in grid.line_list if line.is_transformer]
    upper_buses = {bus for bus in grid.bus_list if bus.u_nom == 220}
    assert len(upper_buses) == 8
    assert {line.start_bus for line in feeds} == upper_buses

    (slack,) = (bus for bus in grid.bus_list if bus.type is BusType.VD)
    (terminal,) = (site.site_id for site in grid.sites.values() if SiteRole.TERMINAL in site.roles)
    main = routes_with_role(voltage_routes(grid, 220), RouteRole.BACKBONE)
    (previous,) = main.neighbors(terminal)
    (last_route_id,) = main[previous][terminal]
    lower_buses = {bus for bus in grid.bus_list if bus.u_nom == 110}
    assert nx.is_connected(grid.graph)
    reachable = slack_reachable_without_route(grid, slack, last_route_id)
    outlets = lower_buses & reachable
    assert outlets
    assert all(bus.p_load == bus.q_load == bus.p_gen == bus.q_gen == 0 for bus in outlets)
    assert all(branch.is_transformer for bus in outlets for branch in grid.connected_lines(bus))
    protected = {bus for bus in lower_buses if bus.p_load > 0}
    assert protected and protected.isdisjoint(reachable)
