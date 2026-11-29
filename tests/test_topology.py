import random

import networkx as nx
import pytest
from conftest import make_bus

from GridGenerator import Topology, get_profile
from GridGenerator.grid_profile import ProfileValidationError
from GridGenerator.model import BusType
from GridGenerator.topology import build_level_topology, connect_voltage_levels, plan_radial_feeders


def level_graph(bus_count, topology, density):
    buses = [make_bus(number, 110.0, BusType.PQ) for number in range(1, bus_count + 1)]
    edges = build_level_topology(buses, topology, density, rng=random.Random(42))
    graph = nx.Graph((start.id, end.id) for start, end in edges)
    graph.add_nodes_from(bus.id for bus in buses)
    assert graph.number_of_edges() == len(edges)
    assert nx.number_of_selfloops(graph) == 0
    return graph


def test_radial_level_is_a_tree():
    assert nx.is_tree(level_graph(20, Topology.RADIAL, 0.0))


@pytest.mark.parametrize("num_buses", [0, 1])
@pytest.mark.parametrize(("topology", "density"), [(Topology.RADIAL, 0.0), (Topology.RING, 0.0), (Topology.MESH, 0.3)])
def test_empty_or_single_bus_level_has_no_edges(num_buses, topology, density):
    buses = [make_bus(1, 110.0, BusType.PQ)] if num_buses else []
    random_source = random.Random(42)
    state = random_source.getstate()
    assert build_level_topology(buses, topology, density, rng=random_source) == []
    assert random_source.getstate() == state


def test_build_level_topology_rejects_unknown_kind():
    buses = [make_bus(number, 110.0, BusType.PQ) for number in (1, 2)]
    with pytest.raises(ValueError, match="unrecognized"):
        build_level_topology(buses, "unrecognized", 0.0, rng=random.Random(42))


@pytest.mark.parametrize(("has_high", "has_low"), [(False, False), (True, False), (False, True)])
def test_empty_voltage_level_cannot_supply_a_connection(has_high, has_low):
    high = [make_bus(1, 110.0, BusType.VD)] if has_high else []
    low = [make_bus(2, 10.0, BusType.PQ)] if has_low else []
    random_source = random.Random(42)
    state = random_source.getstate()
    assert connect_voltage_levels(high, low, 0.5, 1, rng=random_source) == []
    assert plan_radial_feeders(high, low, 0.5, rng=random_source) == []
    assert random_source.getstate() == state


@pytest.mark.parametrize("bus_count, density, ties", [(3, 1.0, 1), (20, 0.5, 10), (20, 0.05, 1)])
def test_mesh_adds_requested_ties_up_to_number_of_free_pairs(bus_count, density, ties):
    graph = level_graph(bus_count, Topology.MESH, density)
    assert nx.is_connected(graph)
    assert graph.number_of_edges() == bus_count - 1 + ties


@pytest.mark.parametrize("density", [0.0, 1.0])
def test_two_bus_ring_is_one_edge(density):
    assert level_graph(2, Topology.RING, density).number_of_edges() == 1


def test_ring_starts_with_a_cycle_and_adds_ties():
    ring = level_graph(5, Topology.RING, 0.0)
    assert nx.is_connected(ring)
    assert all(degree == 2 for _, degree in ring.degree())
    ring_with_ties = level_graph(5, Topology.RING, 0.4)
    assert set(map(frozenset, ring.edges)) <= set(map(frozenset, ring_with_ties.edges))
    assert ring_with_ties.number_of_edges() == 7


@pytest.mark.parametrize(
    "topology, density, radial_overall, field",
    [
        (Topology.RADIAL, 0.1, False, "ring_density"),
        (Topology.MESH, 0.0, False, "ring_density"),
        (Topology.RING, 0.0, True, "topology"),
    ],
)
def test_profile_rejects_conflicting_topology(topology, density, radial_overall, field):
    profile = get_profile("simple_110")
    profile.voltage_levels[0].topology = topology
    profile.voltage_levels[0].ring_density = density
    profile.radial_overall = radial_overall

    with pytest.raises(ProfileValidationError) as exc:
        profile.validate()

    assert f"voltage_levels[0].{field}" in dict(exc.value.errors)


@pytest.mark.parametrize("name, density", [("M2", 0.1), ("M5", 0.05)])
def test_transmission_110_kv_levels_use_mesh_at_original_density(name, density):
    level = next(level for level in get_profile(name).voltage_levels if level.voltage_kv == 110)
    assert level.topology is Topology.MESH
    assert level.ring_density == density


@pytest.mark.parametrize("name", ["A", "B", "C"])
def test_distribution_profiles_explicitly_request_radial_levels(name):
    profile = get_profile(name)
    assert profile.radial_overall
    assert all(level.topology is Topology.RADIAL and level.ring_density == 0 for level in profile.voltage_levels)
