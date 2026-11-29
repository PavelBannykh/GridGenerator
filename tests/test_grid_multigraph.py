import json
from pathlib import Path

import networkx as nx
import pytest
from conftest import make_bus

from GridGenerator.model import BranchKind, Bus, BusType, Grid, Line


def line(start, end, **kwargs):
    return Line(start, end, 1.0, 2.0, 0.0, 0.0, 1.0, **kwargs)


def historical_m4():
    source = Path(__file__).with_name("baselines") / "m4_24_seed42.json"
    parameters = json.loads(source.read_text(encoding="utf-8"))
    bus_fields = ("p_load", "q_load", "p_gen", "q_gen", "q_min", "q_max", "v_inst", "g_sh", "b_sh")
    buses = {
        row["id"]: Bus(row["id"], row["u_nom"], BusType[row["type"]], *(row[name] for name in bus_fields))
        for row in parameters["buses"]
    }
    branches = [
        Line(buses[row["start_bus"]], buses[row["end_bus"]], *(row[name] for name in ("r", "x", "g", "b", "kt")))
        for row in parameters["lines"]
    ]
    return Grid(list(buses.values()), branches)


def cycle_basis_rank(grid):
    """Проверить замкнутость ориентированных контуров и найти их ранг над GF(2)."""
    branch_index = {branch: index for index, branch in enumerate(grid.line_list)}
    pivots = {}
    for cycle in grid.cycle_list:
        directed = []
        row = 0
        branches = cycle.sign_line_list
        assert len({branch for _, branch in branches}) == len(branches)
        for sign, branch in branches:
            assert sign in (-1, 1)
            start, end = branch.start_bus, branch.end_bus
            directed.append((start, end) if sign == 1 else (end, start))
            row ^= 1 << branch_index[branch]
        for (_, end), (next_start, _) in zip(directed, directed[1:] + directed[:1], strict=True):
            assert end is next_start
        while row:
            column = row.bit_length() - 1
            if column not in pivots:
                pivots[column] = row
                break
            row ^= pivots[column]
    return len(pivots)


def test_historical_m4_preserves_57_branches_and_34_independent_cycles():
    grid = historical_m4()
    graph = grid.graph

    assert isinstance(graph, nx.MultiGraph)
    assert graph.number_of_nodes() == 24
    assert graph.number_of_edges() == 57
    assert nx.Graph(graph).number_of_edges() == 39
    assert len(nx.cycle_basis(nx.Graph(graph))) == 16
    rank = graph.number_of_edges() - graph.number_of_nodes() + nx.number_connected_components(graph)
    assert len(grid.cycle_list) == cycle_basis_rank(grid) == rank == 34
    assert sum(len(cycle.sign_line_list) == 2 for cycle in grid.cycle_list) == 18
    assert {data["line"] for _, _, _, data in graph.edges(keys=True, data=True)} == set(grid.line_list)
    assert all(key == grid.branch_key(data["line"]) for _, _, key, data in graph.edges(keys=True, data=True))


def test_cycle_basis_handles_parallel_branches_disconnected_components_and_an_isolate():
    first, second, third, fourth, fifth, isolated = [make_bus(i, 110.0, BusType.PQ) for i in range(1, 7)]
    branches = [line(first, second), line(second, first), line(third, fourth), line(fourth, fifth), line(fifth, third)]
    grid = Grid([first, second, third, fourth, fifth, isolated], branches)

    components = nx.number_connected_components(grid.graph)
    assert components == 3
    assert len(grid.cycle_list) == cycle_basis_rank(grid) == len(branches) - len(grid.bus_list) + components == 2
    assert sorted(len(cycle.sign_line_list) for cycle in grid.cycle_list) == [2, 3]


def test_directed_incidence_and_keyed_or_legacy_branch_lookup():
    west, east, other = [make_bus(i, 110.0, BusType.PQ) for i in range(1, 4)]
    incoming = line(east, west, circuit_id=12)
    outgoing = line(west, east, circuit_id=13)
    grid = Grid([west, east, other], [incoming, outgoing])

    assert grid.connected_lines(west) == [incoming, outgoing]
    assert grid.start_connected_lines(west) == [outgoing]
    assert grid.end_connected_lines(west) == [incoming]
    assert grid.start_connected_lines(east) == [incoming]
    assert grid.end_connected_lines(east) == [outgoing]

    assert grid.find_cycle_line(west, east) == (-1, incoming)
    assert grid.find_cycle_line(east, west) == (1, incoming)
    key = grid.branch_key(outgoing)
    assert key == ("circuit", 13)
    assert grid.graph[west][east][key]["line"] is outgoing
    assert grid.find_cycle_line(west, east, key) == (1, outgoing)
    assert grid.find_cycle_line(east, west, key) == (-1, outgoing)
    with pytest.raises(ValueError, match=r"(?=.*1)(?=.*3)"):
        grid.find_cycle_line(west, other)
    with pytest.raises(ValueError, match=r"(?=.*1)(?=.*2)"):
        grid.find_cycle_line(west, east, ("circuit", 999))

    duplicate_id = line(east, west, circuit_id=13)
    grid.add_line(duplicate_id)
    other_key = grid.branch_key(duplicate_id)
    assert other_key != key
    assert grid.find_cycle_line(west, east, key) == (1, outgoing)
    assert grid.find_cycle_line(west, east, other_key) == (-1, duplicate_id)


def test_physical_routes_group_circuits_but_keep_distinct_routes_to_the_same_site():
    first, second, third = [make_bus(i, 110.0, BusType.PQ) for i in range(1, 4)]
    first.site_id, second.site_id, third.site_id = 80, 90, 90
    first_circuit = line(first, second, route_id=5, circuit_id=12)
    parallel = line(second, first, route_id=5, circuit_id=13)
    other_route = line(first, third, route_id=6, circuit_id=14)
    transformer = line(second, third, kind=BranchKind.TRANSFORMER, equipment_id=12, site_id=90)
    grid = Grid([first, second, third], [first_circuit, parallel, other_route, transformer])

    graph = grid.route_graph
    assert set(graph) == {80, 90}
    assert graph.number_of_edges() == 2
    assert graph[80][90][5]["lines"] == (first_circuit, parallel)
    assert graph[80][90][6]["lines"] == (other_route,)
    assert grid.branch_key(transformer) == ("equipment", 12)


def test_invalid_mutations_leave_lists_indexes_and_cached_views_intact():
    start, end, other, foreign = [make_bus(i, 110.0, BusType.PQ) for i in range(1, 5)]
    branch = line(start, end, route_id=11)
    grid = Grid([start, end, other], [branch])
    graph, routes = grid.graph, grid.route_graph

    with pytest.raises(ValueError, match="4"):
        grid.add_line(line(start, foreign))
    with pytest.raises(ValueError):
        grid.add_line(line(start, other, route_id=11))
    with pytest.raises(ValueError):
        grid.add_line(branch)
    with pytest.raises(ValueError):
        grid.add_bus(make_bus(start.id, start.u_nom, BusType.PQ))

    assert grid.bus_list == [start, end, other]
    assert grid.line_list == [branch]
    assert grid.connected_lines(start) == grid.start_connected_lines(start) == [branch]
    assert grid.end_connected_lines(end) == [branch]
    assert grid.connected_lines(other) == []
    assert grid.find_cycle_line(start, end) == (1, branch)
    assert grid.graph is graph
    assert grid.route_graph is routes


def test_grid_collection_copies_and_graphs_cannot_change_topology():
    start, end = [make_bus(i, 110.0, BusType.PQ) for i in range(1, 3)]
    first, second = line(start, end), line(end, start)
    buses, branches = [start, end], [first, second]
    grid = Grid(buses, branches)
    buses.clear()
    branches.clear()

    grid.bus_list.clear()
    grid.line_list.clear()
    grid.connected_lines(start).clear()
    grid.start_connected_lines(start).clear()
    grid.end_connected_lines(start).clear()
    grid.cycle_list.clear()
    grid.cycle_list[0].sign_line_list.clear()
    for graph in (grid.graph, grid.route_graph):
        with pytest.raises(nx.NetworkXError):
            graph.clear()

    assert grid.bus_list == [start, end]
    assert grid.line_list == grid.connected_lines(start) == [first, second]
    assert grid.start_connected_lines(start) == [first]
    assert grid.end_connected_lines(start) == [second]
    assert len(grid.cycle_list[0].sign_line_list) == 2


def test_graph_and_cycle_views_are_lazy_cached_and_invalidated(monkeypatch):
    calls = []

    def observe(name, build):
        def observed(grid):
            calls.append(name)
            return build(grid)

        return observed

    builders = ["_install_grid_graph", "_install_route_graph", "create_cycle_list"]
    for name in builders:
        monkeypatch.setattr(Grid, name, observe(name, getattr(Grid, name)))

    start, end, extra = [make_bus(i, 110.0, BusType.PQ) for i in range(1, 4)]
    first, second = line(start, end), line(end, start)
    grid = Grid([start, end], [first, second])
    assert calls == []

    graph, routes, (cycle,) = grid.graph, grid.route_graph, grid.cycle_list
    assert grid.graph is graph and grid.route_graph is routes
    assert grid.cycle_list[0] is cycle
    assert calls == builders

    grid.add_bus(extra)
    assert calls == builders
    graph_after_bus, routes_after_bus = grid.graph, grid.route_graph
    assert graph_after_bus is not graph and routes_after_bus is not routes
    assert extra in graph_after_bus and extra in routes_after_bus
    assert grid.cycle_list[0] is not cycle
    assert calls == builders * 2

    grid.add_line(line(start, end))
    assert calls == builders * 2
    assert grid.graph is not graph_after_bus
    assert grid.route_graph is not routes_after_bus
    assert grid.graph.number_of_edges() == grid.route_graph.number_of_edges() == 3
    assert len(grid.cycle_list) == 2
    assert calls == builders * 3
