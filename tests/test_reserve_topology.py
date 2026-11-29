from collections import Counter
import pickle

import networkx as nx
import pytest

from GridGenerator import generate_grid, get_profile
from GridGenerator.model import RouteRole, SiteRole


@pytest.mark.parametrize(("name", "upper"), [("M2", 220), ("M3", 500)])
@pytest.mark.parametrize("size", [24, 48])
@pytest.mark.parametrize("seed", [0, 1, 2, 3, 4, 42, 101, 123, 2024, 2026])
def test_regional_backbone_survives_each_protected_circuit_and_apparatus(name, upper, size, seed):
    profile = get_profile(name)
    grid = generate_grid(size, profile, seed=seed)
    counts = Counter(bus.u_nom for bus in grid.bus_list)
    physical = nx.Graph()
    circuit_count = Counter()
    for line in grid.line_list:
        if line.is_transformer:
            continue
        route = grid.routes[line.route_id]
        if line.start_bus.u_nom == upper:
            assert route.role is RouteRole.BACKBONE
            physical.add_edge(line.start_bus, line.end_bus)
            circuit_count[line.route_id] += 1
        else:
            assert route.role in {RouteRole.BRANCH, RouteRole.LOCAL}
            if (
                name == "M2"
                and route.role is RouteRole.LOCAL
                and any(SiteRole.SUBSTATION in grid.sites[bus.site_id].roles for bus in (line.start_bus, line.end_bus))
            ):
                assert line.ampacity_ka >= 0.390
        low, high = next(cfg.line_length_km for cfg in profile.voltage_levels if cfg.voltage_kv == line.start_bus.u_nom)
        assert low - 1e-8 <= route.length_km <= high + 1e-8

    assert nx.is_connected(physical)
    assert len(physical) == counts[upper]
    assert not list(nx.bridges(physical))
    assert 1 <= len(nx.cycle_basis(physical)) <= 2
    assert len(circuit_count) == physical.number_of_edges()
    assert any(count == 1 for count in circuit_count.values())
    if name == "M3":
        assert 0.30 <= sum(count > 1 for count in circuit_count.values()) / len(circuit_count) <= 0.70

    removals = {}
    for line in grid.line_list:
        key = ("equipment", line.equipment_id) if line.is_transformer else ("circuit", line.circuit_id)
        if line.is_transformer or line.route_id in circuit_count:
            removals.setdefault(key, []).append((line.start_bus, line.end_bus, grid.branch_key(line)))
    assert grid.contingency_protection == removals.keys()
    for edges in removals.values():
        graph = nx.MultiGraph(grid.graph)
        graph.remove_edges_from(edges)
        assert nx.is_connected(graph)

    # A lower radial tail is marked from full-grid route connectivity, before outages.
    route_graph = nx.Graph(grid.graph)
    full_physical_bridges = {frozenset(edge) for edge in nx.bridges(route_graph)}
    for line in grid.line_list:
        if not line.is_transformer and line.start_bus.u_nom != upper:
            is_tail = frozenset((line.start_bus, line.end_bus)) in full_physical_bridges
            assert (grid.routes[line.route_id].role is RouteRole.BRANCH) == is_tail


@pytest.mark.parametrize("name", ["M5", "A", "B", "C", "simple_110"])
def test_radial_profiles_declare_diagnostics_without_protected_circuits(name):
    grid = generate_grid(24, get_profile(name), seed=42)
    assert grid.contingency_protection == frozenset()


@pytest.mark.parametrize("name", ["M1", "M2", "M3", "M4"])
def test_protected_assets_survive_serialization_and_equipment_removal_updates_scope(name):
    grid = generate_grid(24, get_profile(name), seed=42)
    assert grid.contingency_protection
    assert pickle.loads(pickle.dumps(grid)).contingency_protection == grid.contingency_protection
    equipment = next(key for key in grid.contingency_protection if key[0] == "equipment")
    reduced = grid.without_equipment(equipment[1])
    assert reduced.contingency_protection == grid.contingency_protection - {equipment}


@pytest.mark.parametrize(
    ("seed", "circuit", "archived_load_mw"),
    [
        (2, 8, 300.19142741229666),
        (42, 3, 310.3080124746057),
    ],
)
def test_m2_substation_bypass_carries_archived_load_after_loss_of_circuit(seed, circuit, archived_load_mw):
    pytest.importorskip("pandapower")
    from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow

    grid = generate_grid(48, get_profile("M2"), seed=seed)
    outage = next(line for line in grid.line_list if line.circuit_id == circuit)
    settings = PowerFlowSettings(
        enforce_q_limits=True,
        contingency=True,
        load_scale=archived_load_mw / sum(bus.p_load for bus in grid.bus_list),
    )

    def open_circuit(net, mapping):
        mapping.set_line_in_service(net, outage, False)

    result = solve_power_flow(grid, settings, configure_net=open_circuit)
    assert result.admissible
    assert result.power_balance.served_load_mw == pytest.approx(archived_load_mw)
