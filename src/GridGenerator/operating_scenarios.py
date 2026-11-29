"""Profile-level operating rules and generated physical boundary metadata."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite, sqrt
from typing import TYPE_CHECKING

import networkx as nx

if TYPE_CHECKING:
    from GridGenerator.model import Bus, Line


@dataclass(frozen=True, slots=True)
class ScenarioConfig:
    """Synthetic operating targets as fractions of total active demand."""

    external_p_ratio: tuple[float, float]
    external_q_ratio: tuple[float, float]
    target_external_p_ratio: float
    target_external_q_ratio: float
    # Fractions of nameplate current or MVA and linearized voltage-drop budget.
    equipment_utilization: float
    voltage_drop_budget: float
    nominal_power_factor: float

    def __post_init__(self):
        for limits, target in (
            (self.external_p_ratio, self.target_external_p_ratio),
            (self.external_q_ratio, self.target_external_q_ratio),
        ):
            lower, upper = limits
            if not (isfinite(lower) and isfinite(upper) and lower <= target <= upper):
                raise ValueError("Exchange target must be within finite, ordered limits")
        for parameter in (self.equipment_utilization, self.voltage_drop_budget, self.nominal_power_factor):
            if not 0 < parameter <= 1:
                raise ValueError("Equipment utilization, voltage budget and power factor must be in (0, 1]")


@dataclass(frozen=True, slots=True)
class GeneratorCapability:
    """Available local bus injection range in MW and Mvar."""

    bus_id: int
    p_min_mw: float
    p_max_mw: float
    q_min_mvar: float
    q_max_mvar: float


@dataclass(frozen=True, slots=True)
class OperatingScenario:
    """Nominal dispatch metadata. Positive external exchange is import."""

    boundary_bus_id: int
    external_p_ratio: tuple[float, float]
    external_q_ratio: tuple[float, float]
    target_external_p_ratio: float
    target_external_q_ratio: float
    generators: tuple[GeneratorCapability, ...] = ()
    voltage_pu: tuple[float, float] = (0.95, 1.05)
    contingency_voltage_pu: tuple[float, float] = (0.90, 1.10)


M1_SCENARIO = ScenarioConfig((0.0, 0.60), (-0.20, 0.30), 0.35, 0.05, 0.56, 0.042, 0.96)
M2_SCENARIO = ScenarioConfig((-0.25, 0.40), (-0.20, 0.30), 0.16, 0.02, 0.56, 0.041, 0.96)
M3_SCENARIO = ScenarioConfig((-0.35, 0.35), (-0.25, 0.25), 0.13, 0.01, 0.58, 0.044, 0.96)
M4_SCENARIO = ScenarioConfig((-0.40, 0.40), (-0.25, 0.25), 0.10, 0.01, 0.57, 0.044, 0.96)
M5_SCENARIO = ScenarioConfig((0.80, 1.10), (-0.20, 0.45), 1.0, 0.05, 0.56, 0.095, 0.96)
DISTRIBUTION_SCENARIO = ScenarioConfig((0.80, 1.10), (-0.20, 0.45), 0.97, 0.10, 0.66, 0.048, 0.97)
SIMPLE_SCENARIO = ScenarioConfig((0.80, 1.10), (-0.20, 0.45), 0.96, 0.06, 0.57, 0.048, 0.97)


def _parallel(left: float, right: float) -> float:
    return left * (right / (left + right)) if left + right else 0.0


def _nominal_load_multiplier(
    config: ScenarioConfig,
    buses: Sequence[Bus],
    lines: Sequence[Line],
    boundary: Bus,
    scale: float,
) -> float:
    """Derate regional demand against the coincident equipment and drop budget."""
    path_graph = nx.Graph()
    path_graph.add_nodes_from(buses)
    for line in lines:
        start, end = line.start_bus, line.end_bus
        nominal_kv = start.u_nom
        resistance_pu_mw = abs(line.r) / nominal_kv**2
        reactance_pu_mw = abs(line.x) / nominal_kv**2
        if line.is_transformer:
            rating = line.rated_mva
        else:
            rating = sqrt(3) * nominal_kv * line.ampacity_ka if line.ampacity_ka else None
        rating = rating if rating is not None else float("inf")
        if existing := path_graph.get_edge_data(start, end):
            rating += existing["rating"]
            resistance_pu_mw = _parallel(resistance_pu_mw, existing["r"])
            reactance_pu_mw = _parallel(reactance_pu_mw, existing["x"])
        path_graph.add_edge(start, end, rating=rating, r=resistance_pu_mw, x=reactance_pu_mw)

    tan_phi = sqrt(1 / config.nominal_power_factor**2 - 1)
    predecessors, distance = nx.dijkstra_predecessor_and_distance(
        path_graph,
        boundary,
        weight=lambda _, __, edge: max(edge["x"], 1e-15),
    )
    by_distance = sorted(distance, key=distance.__getitem__)
    parent = {bus: predecessors[bus][0] for bus in by_distance[1:]}
    transfer = {bus: bus.p_load / scale for bus in by_distance}
    for bus in reversed(by_distance[1:]):
        transfer[parent[bus]] += transfer[bus]

    asset_limit = 1.0
    drop = {boundary: 0.0}
    for bus in by_distance[1:]:
        start = parent[bus]
        edge = path_graph[start][bus]
        mw = transfer[bus]
        if mw:
            asset_limit = min(
                asset_limit, config.equipment_utilization * config.nominal_power_factor * edge["rating"] / mw
            )
        drop[bus] = drop[start] + (edge["r"] + tan_phi * edge["x"]) * mw
    max_drop = max((drop[bus] for bus in by_distance if bus.p_load > 0), default=0.0)
    voltage_limit = config.voltage_drop_budget / max_drop if max_drop else 1.0
    return min(1.0, asset_limit, voltage_limit)


def apply_nominal_scenario(
    config: ScenarioConfig,
    buses: Sequence[Bus],
    lines: Sequence[Line],
    boundary: Bus,
    scale: float,
) -> OperatingScenario:
    """Size scheduled demand before solving and set the local station dispatch."""
    load_multiplier = _nominal_load_multiplier(config, buses, lines, boundary, scale) if scale else 1.0
    tan_phi = sqrt(1 / config.nominal_power_factor**2 - 1)
    for bus in buses:
        bus.p_load *= load_multiplier
        bus.q_load = bus.p_load * tan_phi

    total_load = sum(bus.p_load for bus in buses)
    participants = [bus for bus in buses if bus.p_gen > 0]
    available = sum(bus.p_gen for bus in participants)
    local_target = min(available, max(0.0, (1.0 - config.target_external_p_ratio) * total_load))
    generators = []
    for bus in participants:
        p_max = bus.p_gen
        bus.p_gen = local_target * p_max / available
        generators.append(GeneratorCapability(bus.id, 0.0, p_max, bus.q_min, bus.q_max))

    return OperatingScenario(
        boundary.id,
        config.external_p_ratio,
        config.external_q_ratio,
        config.target_external_p_ratio,
        config.target_external_q_ratio,
        tuple(generators),
    )
