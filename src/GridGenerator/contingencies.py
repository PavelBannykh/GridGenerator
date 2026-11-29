"""Исследование одиночных отключений в синтетических сетях."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from math import fsum, isfinite

import networkx as nx

from GridGenerator.model import BusType, Grid, Line
from GridGenerator.power_flow import (
    BranchPowerFlow,
    PowerFlowError,
    PowerFlowResult,
    PowerFlowSettings,
    _prepare_power_flow,
    _solve_prepared_power_flow,
)

type ContingencyKey = tuple[str, int]


class ContingencyStudyError(RuntimeError):
    """Исходные данные непригодны для синтетического исследования N−1."""


class UnsupportedContingencyGridError(ContingencyStudyError):
    """Для сети не задан сценарий или однозначный каталог физических отключений."""


class InadmissibleBaseCaseError(ContingencyStudyError):
    """Для исследования требуется допустимое решение штатного режима."""

    def __init__(self, *, result: PowerFlowResult | None = None, error: PowerFlowError | None = None):
        self.result = result
        self.error = error
        detail = ", ".join(sorted({v.code for v in result.violations})) if result is not None else str(error)
        super().__init__(f"Nominal contingency base case is inadmissible: {detail}")


@dataclass(frozen=True, slots=True)
class ContingencyCase:
    """Отключение физического элемента и прогноз обесточивания по связности."""

    key: ContingencyKey
    protected: bool
    affected_bus_ids: tuple[int, ...]
    affected_site_ids: tuple[int, ...]
    expected_unserved_bus_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ContingencyResult:
    """Результат после отключения либо ошибка расчёта с потерей нагрузки по связности."""

    case: ContingencyCase
    power_flow: PowerFlowResult | None
    error: PowerFlowError | None
    requested_load_mw: float
    served_load_mw: float | None
    unserved_load_mw: float
    unserved_bus_ids: tuple[int, ...]

    @property
    def converged(self) -> bool:
        return self.power_flow is not None and self.power_flow.converged

    @property
    def matches_expected_outage(self) -> bool:
        return self.converged and self.unserved_bus_ids == self.case.expected_unserved_bus_ids

    @property
    def accepted(self) -> bool:
        result = self.power_flow
        if result is None or not self.matches_expected_outage:
            return False
        if self.case.protected:
            return not self.unserved_bus_ids and result.admissible
        # Для радиального отключения допустима прогнозируемая потеря нагрузки.
        return all(v.code == "unserved_load" and v.element_id in self.unserved_bus_ids for v in result.violations)

    @property
    def voltage_pu(self) -> tuple[tuple[int, float], ...]:
        if self.power_flow is None:
            return ()
        result = self.power_flow
        star_buses = {
            result.mapping.bus_to_pp[line.end_bus]
            for line in result.mapping.line_to_pp
            if line.winding_group_id is not None
        }
        return tuple(
            (result.mapping.pp_to_bus[index].id, float(value))
            for index, value in result.physical_bus_voltages_pu.items()
            if index not in star_buses and isfinite(value)
        )

    @property
    def branch_flows(self) -> tuple[tuple[Line, BranchPowerFlow], ...]:
        if self.power_flow is None:
            return ()
        return tuple((line, self.power_flow.branch(line)) for line in self.power_flow.mapping.line_to_pp)


@dataclass(frozen=True, slots=True)
class ContingencyStudy:
    """Штатный AC-режим и результаты независимых отключений."""

    base: PowerFlowResult
    results: tuple[ContingencyResult, ...]


def _catalog(grid: Grid) -> tuple[tuple[ContingencyCase, tuple[Line, ...]], ...]:
    scenario = grid.operating_scenario
    protection = getattr(grid, "contingency_protection", None)
    if scenario is None or protection is None:
        raise UnsupportedContingencyGridError("A synthetic scenario and explicit contingency protection are required.")
    sources = [bus for bus in grid.bus_list if bus.type is BusType.VD]
    if len(sources) != 1 or sources[0].id != scenario.boundary_bus_id:
        raise UnsupportedContingencyGridError("The scenario must identify the grid's single external boundary.")
    boundary = sources[0]
    groups = defaultdict(list)
    for line in grid.line_list:
        identity = line.equipment_id if line.is_transformer else line.circuit_id
        if type(identity) is not int or identity <= 0:
            raise UnsupportedContingencyGridError("Each physical circuit and apparatus must have a positive ID.")
        key = ("equipment" if line.is_transformer else "circuit", identity)
        groups[key].append(line)
    transformer_groups = grid.transformer_groups
    star_buses = {group.star_bus for group in transformer_groups.values()}
    for key, branches in groups.items():
        if len(branches) > 1 and (
            key[0] != "equipment"
            or key[1] not in transformer_groups
            or set(branches) != set(transformer_groups[key[1]].branches)
        ):
            raise UnsupportedContingencyGridError(f"Duplicate physical contingency key {key}.")
    if protection.difference(groups):
        raise UnsupportedContingencyGridError("Protection references a circuit or apparatus absent from the grid.")

    graph = grid.graph
    base_supplied = nx.node_connected_component(graph, boundary)
    result = []
    for key, branches in sorted(groups.items()):
        removed = set(branches)

        def keep_edge(start, end, key, excluded=removed):
            return graph.get_edge_data(start, end, key, {})["line"] not in excluded

        surviving = nx.subgraph_view(graph, filter_edge=keep_edge)
        isolated = base_supplied - nx.node_connected_component(surviving, boundary)
        affected = (isolated | {bus for line in branches for bus in (line.start_bus, line.end_bus)}) - star_buses
        case = ContingencyCase(
            key,
            key in protection,
            tuple(sorted(bus.id for bus in affected)),
            tuple(sorted({bus.site_id for bus in affected if bus.site_id is not None})),
            tuple(sorted(bus.id for bus in isolated if bus.p_load or bus.q_load)),
        )
        result.append((case, tuple(branches)))
    return tuple(result)


def catalog_contingencies(grid: Grid) -> tuple[ContingencyCase, ...]:
    """Перечисляет отключения и определяет непитаемые нагрузки до расчёта AC."""
    return tuple(case for case, _ in _catalog(grid))


def study_contingencies(
    grid: Grid,
    settings: PowerFlowSettings | None = None,
    *,
    on_result: Callable[[ContingencyResult], None] | None = None,
    retain_results: bool = True,
) -> ContingencyStudy:
    """Проверяет отключения на независимых копиях с общими штатными уставками.

    Обработчик получает результаты в порядке каталога.
    ``retain_results=False`` позволяет обработать серию без хранения
    всех расчётных сетей pandapower в результате.
    """
    catalog = _catalog(grid)
    settings = replace(settings or PowerFlowSettings(), contingency=False, enforce_q_limits=True)
    try:
        template, template_map = _prepare_power_flow(grid, settings)
        source_objects = {id(obj): obj for obj in (*template_map.bus_to_pp, *template_map.line_to_pp)}

        def fresh_case():
            return deepcopy(template), deepcopy(template_map, source_objects.copy())

        base = _solve_prepared_power_flow(grid, settings, *fresh_case())
    except PowerFlowError as error:
        raise InadmissibleBaseCaseError(error=error) from error
    if not base.admissible:
        raise InadmissibleBaseCaseError(result=base)

    outage_settings = replace(settings, contingency=True)
    demand = {
        bus.id: bus.p_load * settings.load_multiplier
        for bus in grid.bus_list
        if settings.load_multiplier and (bus.p_load or bus.q_load)
    }
    requested = fsum(demand.values())
    results = []
    controls = {
        (table, name): base.net[table][name].copy()
        for table, names in (
            ("gen", ("p_mw", "vm_pu")),
            ("ext_grid", ("vm_pu",)),
            ("shunt", ("step",)),
            ("trafo", ("tap_pos",)),
        )
        for name in names
    }
    for case, branches in catalog:
        if not demand and case.expected_unserved_bus_ids:
            case = replace(case, expected_unserved_bus_ids=())
        net, mapping = fresh_case()
        for (table, name), values in controls.items():
            net[table].loc[:, name] = values
        if case.key[0] == "circuit":
            mapping.set_line_in_service(net, branches[0], False)
        else:
            mapping.set_transformer_in_service(net, case.key[1], False)

        try:
            solved = _solve_prepared_power_flow(grid, outage_settings, net, mapping)
        except PowerFlowError as error:
            isolated = case.expected_unserved_bus_ids
            result = ContingencyResult(
                case,
                None,
                error,
                requested,
                None,
                fsum(demand[bus] for bus in isolated),
                isolated,
            )
        else:
            isolated = tuple(
                sorted(
                    bus.id
                    for bus, index in solved.mapping.bus_to_pp.items()
                    if bus.id in demand and not isfinite(solved.net.res_bus.at[index, "vm_pu"])
                )
            )
            assert solved.power_balance is not None
            served = solved.power_balance.served_load_mw
            result = ContingencyResult(case, solved, None, requested, served, max(0.0, requested - served), isolated)
        if on_result is not None:
            on_result(result)
        if retain_results:
            results.append(result)
    return ContingencyStudy(base, tuple(results))
