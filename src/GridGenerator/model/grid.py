from __future__ import annotations

import warnings
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from math import isclose
from types import MappingProxyType
from typing import TYPE_CHECKING

import networkx as nx
from networkx.utils import UnionFind

from GridGenerator.model.bus import Bus
from GridGenerator.model.geography import Route, Site
from GridGenerator.model.line import Line
from GridGenerator.model.transformer import ThreeWindingTransformer, create_three_winding_transformer

if TYPE_CHECKING:
    from GridGenerator.operating_scenarios import OperatingScenario
    from GridGenerator.reactive import ReactivePlan
    from GridGenerator.transformer_catalog import TransformerPassport


type BranchKey = tuple[str, int] | tuple[str, int, int]
type _BusPair = frozenset[int]
type _RouteNode = int | Bus


@dataclass
class BusConnections:
    """Связи узла с линиями."""

    connected: list[Line] = field(default_factory=list)
    start: list[Line] = field(default_factory=list)
    end: list[Line] = field(default_factory=list)


class Grid:
    """Электрическая схема, физическая география и необязательный сценарий режима.

    Шины и ветви передаются в физических единицах. Ветви могут образовать
    параллельные цепи между одной парой шин. Вызовы `add_bus` и `add_line`
    изменяют состав сети и сбрасывают производные представления. Концы
    ветвей и идентификаторы шин, площадок и аппаратов задаются до добавления.

    `graph` представляет электрический мультиграф, включая внутренние шины
    трёхобмоточных аппаратов. `route_graph` представляет физические площадки
    и трассы. `branch_key` различает параллельные ветви, а поиск без ключа
    использует порядок вставки. Графы и базис контуров строятся по запросу.
    Свойства списков возвращают копии контейнеров. Шины и ветви остаются
    исходными объектами.

    Без данных о площадках и режиме схема подходит для ручных моделей.
    `operating_scenario`, `reactive_plan` и `contingency_protection`
    описывают входные данные расчёта для синтетического эксперимента.
    """

    _cycle_cache: tuple[Cycle, ...] | None
    _transformer_group_cache: dict[int, ThreeWindingTransformer] | None

    _DERIVED_FIELDS = (
        "_buses_by_id",
        "_topology",
        "_branches_by_pair",
        "_branch_keys",
        "_route_ends",
        "_graph_cache",
        "_route_graph_cache",
        "_transformer_group_cache",
        "_star_buses",
        "_winding_equipment_ids",
    )

    def __init__(
        self,
        bus_list: Iterable[Bus],
        line_list: Iterable[Line],
        *,
        sites: Iterable[Site] = (),
        routes: Iterable[Route] = (),
        operating_scenario: OperatingScenario | None = None,
        reactive_plan: ReactivePlan | None = None,
        contingency_protection: frozenset[tuple[str, int]] | None = None,
    ):
        self.operating_scenario = operating_scenario
        self.reactive_plan = reactive_plan
        self.contingency_protection = frozenset(contingency_protection) if contingency_protection is not None else None
        self._sites: dict[int, Site] = {}
        for site in sites:
            if site.site_id in self._sites:
                raise ValueError(f"Duplicate site ID {site.site_id}")
            self._sites[site.site_id] = site

        self._routes: dict[int, Route] = {}
        for route in routes:
            if route.route_id in self._routes:
                raise ValueError(f"Duplicate route ID {route.route_id}")
            start = self._sites.get(route.start_site_id)
            end = self._sites.get(route.end_site_id)
            if start is None or end is None:
                raise ValueError(f"Route {route.route_id} endpoints must reference known sites")
            if (route.points_km[0], route.points_km[-1]) != (start.point_km, end.point_km):
                raise ValueError(f"Route {route.route_id} geometry must end at its sites")
            self._routes[route.route_id] = route
        self._install_structure(bus_list, line_list)

    @property
    def transformer_groups(self) -> Mapping[int, ThreeWindingTransformer]:
        """Полные трёхобмоточные аппараты по номеру оборудования."""
        if self._transformer_group_cache is None:
            self._collect_transformer_groups()
        assert self._transformer_group_cache is not None
        return MappingProxyType(self._transformer_group_cache)

    def _collect_transformer_groups(self) -> None:
        grouped: dict[int, list[Line]] = {}
        for line in self._line_list:
            if line.winding_group_id is not None:
                grouped.setdefault(line.winding_group_id, []).append(line)
        for line in self._line_list:
            if line.equipment_id in grouped and line.winding_group_id != line.equipment_id:
                raise ValueError(f"Equipment ID {line.equipment_id} is shared by another branch")
        groups = {}
        for group_id, lines in grouped.items():
            branches = tuple(sorted(lines, key=lambda line: -1 if line.winding_index is None else line.winding_index))
            if [line.winding_index for line in branches] != [0, 1, 2]:
                raise ValueError(f"Incomplete three-winding transformer {group_id}")
            first, middle, last = branches
            star = first.end_bus
            terminals = (first.start_bus, middle.start_bus, last.start_bus)
            if (
                first.site_id is None
                or first.transformer_passport is None
                or star in terminals
                or len(set(terminals)) != 3
                or star.site_id != first.site_id
                or set(self._topology[star].connected) != set(branches)
                or any(
                    line.end_bus is not star
                    or line.start_bus.site_id != first.site_id
                    or line.site_id != first.site_id
                    or line.transformer_passport != first.transformer_passport
                    for line in branches
                )
            ):
                raise ValueError(f"Inconsistent three-winding transformer {group_id}")
            groups[group_id] = ThreeWindingTransformer(
                group_id,
                first.site_id,
                first.transformer_passport,
                star,
                terminals,
                (first, middle, last),
            )
        self._transformer_group_cache = groups

    def add_three_winding_transformer(
        self,
        high: Bus,
        medium: Bus,
        low: Bus,
        passport: TransformerPassport,
        *,
        equipment_id: int | None = None,
    ) -> ThreeWindingTransformer:
        """Добавляет аппарат между тремя шинами одной площадки."""
        if any(bus not in self._topology for bus in (high, medium, low)):
            raise ValueError("Three-winding terminals must belong to the grid")
        existing_ids = {line.equipment_id for line in self._line_list if line.equipment_id is not None}
        if equipment_id is None:
            equipment_id = max(existing_ids, default=0) + 1
        elif not isinstance(equipment_id, int) or isinstance(equipment_id, bool) or equipment_id <= 0:
            raise ValueError("Transformer equipment ID must be a positive integer")
        if equipment_id in existing_ids:
            raise ValueError(f"Duplicate transformer equipment ID {equipment_id}")
        group = create_three_winding_transformer(
            high,
            medium,
            low,
            passport,
            star_bus_id=max(self._buses_by_id, default=0) + 1,
            equipment_id=equipment_id,
        )
        groups = dict(self.transformer_groups)
        self._register_bus(group.star_bus)
        for line in group.branches:
            self._register_line(line)
        self._invalidate_views()
        groups[equipment_id] = group
        self._transformer_group_cache = groups
        return group

    def without_equipment(self, equipment_id: int) -> Grid:
        """Копирует топологию без указанных аппарата и его внутренней звезды."""
        removed = {line for line in self._line_list if line.is_transformer and line.equipment_id == equipment_id}
        if not removed:
            raise ValueError(f"Unknown transformer equipment ID {equipment_id}")
        group = self.transformer_groups.get(equipment_id)
        buses = self._bus_list
        if group is not None:
            if any(line not in removed for line in self._topology[group.star_bus].connected):
                raise ValueError(f"Unexpected connections to transformer star bus {group.star_bus.id}")
            buses = [bus for bus in buses if bus is not group.star_bus]
        remaining = [line for line in self._line_list if line not in removed]
        plan = self.reactive_plan
        if plan is not None:
            from GridGenerator.reactive import ReactivePlan

            plan = ReactivePlan(
                plan.reactors,
                tuple(tap for tap in plan.tap_changers if tap.equipment_id != equipment_id),
                plan.capacitors,
            )
        return Grid(
            buses,
            remaining,
            sites=self._sites.values(),
            routes=self._routes.values(),
            operating_scenario=self.operating_scenario,
            reactive_plan=plan,
            contingency_protection=(
                self.contingency_protection - {("equipment", equipment_id)}
                if self.contingency_protection is not None
                else None
            ),
        )

    @property
    def sites(self) -> Mapping[int, Site]:
        """Физические площадки по идентификатору."""
        return MappingProxyType(self._sites)

    @property
    def routes(self) -> Mapping[int, Route]:
        """Физические трассы по идентификатору."""
        return MappingProxyType(self._routes)

    def _install_structure(self, buses: Iterable[Bus], lines: Iterable[Line]) -> None:
        self._bus_list: list[Bus] = []
        self._line_list: list[Line] = []
        self._buses_by_id: dict[int, Bus] = {}
        self._topology: dict[Bus, BusConnections] = {}
        self._branches_by_pair: dict[_BusPair, dict[BranchKey, Line]] = {}
        self._branch_keys: dict[Line, BranchKey] = {}
        self._route_ends: dict[int, frozenset[_RouteNode]] = {}
        self._star_buses: set[Bus] = set()
        self._winding_equipment_ids: set[int] = set()
        self._invalidate_views()
        for bus in buses:
            self._register_bus(bus)
        for line in lines:
            self._register_line(line)
        if self._winding_equipment_ids:
            self._collect_transformer_groups()

    def __getstate__(self):
        # Графы и индексы производны. Контуры подклассов могут содержать
        # состояние решателя, поэтому сохраняем уже вычисленный базис.
        state = self.__dict__.copy()
        for field_name in self._DERIVED_FIELDS:
            state.pop(field_name, None)
        return state

    def __setstate__(self, state):
        state = state.copy()
        buses = state.pop("_bus_list")
        lines = state.pop("_line_list")
        cached_cycles = state.pop("_cycle_cache", None)
        state.pop("graph", None)
        state.pop("cycle_list", None)
        for field_name in self._DERIVED_FIELDS:
            state.pop(field_name, None)
        state.setdefault("operating_scenario", None)
        state.setdefault("reactive_plan", None)
        state.setdefault("contingency_protection", None)
        state.setdefault("_sites", {})
        state.setdefault("_routes", {})
        self.__dict__.update(state)
        self._install_structure(buses, lines)
        self._cycle_cache = cached_cycles

    def _invalidate_views(self) -> None:
        self._graph_cache: nx.MultiGraph | None = None
        self._route_graph_cache: nx.MultiGraph | None = None
        self._cycle_cache = None
        self._transformer_group_cache = None

    @property
    def bus_list(self) -> list[Bus]:
        """Поверхностная копия списка шин. Для добавления используйте ``add_bus``."""
        return self._bus_list.copy()

    @property
    def line_list(self) -> list[Line]:
        """Поверхностная копия ветвей. Для добавления используйте ``add_line``."""
        return self._line_list.copy()

    @property
    def graph(self) -> nx.MultiGraph:
        """Структурно неизменяемый электрический мультиграф."""
        if self._graph_cache is None:
            self._graph_cache = self._install_grid_graph()
        return self._graph_cache

    @property
    def route_graph(self) -> nx.MultiGraph:
        """Одна ветвь на трассу, узлы — площадки или шины без площадки."""
        if self._route_graph_cache is None:
            self._route_graph_cache = self._install_route_graph()
        return self._route_graph_cache

    @property
    def cycle_list(self) -> list[Cycle]:
        """Копия знакового базиса электрических контуров."""
        if self._cycle_cache is None:
            self._cycle_cache = tuple(self.create_cycle_list())
        return list(self._cycle_cache)

    def add_bus(self, bus: Bus) -> None:
        """Добавляет шину с уникальным идентификатором."""
        self._register_bus(bus)
        self._invalidate_views()

    def add_line(self, line: Line) -> None:
        """Добавляет ветвь между зарегистрированными шинами."""
        self._register_line(line)
        self._invalidate_views()

    def connected_lines(self, bus: Bus) -> list[Line]:
        """Все ветви, инцидентные шине."""
        return self._topology[bus].connected.copy()

    def start_connected_lines(self, bus: Bus) -> list[Line]:
        """Ветви, для которых шина начальная."""
        return self._topology[bus].start.copy()

    def end_connected_lines(self, bus: Bus) -> list[Line]:
        """Ветви, для которых шина конечная."""
        return self._topology[bus].end.copy()

    def branch_key(self, line: Line) -> BranchKey:
        """Ключ ветви в мультиграфе в пределах её пары шин."""
        return self._branch_keys[line]

    def find_cycle_line(
        self,
        start_bus: Bus,
        end_bus: Bus,
        key: BranchKey | None = None,
    ) -> tuple[int, Line]:
        """Ищет направленную ветвь, без ключа возвращает первую добавленную."""
        branches = self._branches_by_pair.get(self._bus_pair(start_bus, end_bus), {})
        line = next(iter(branches.values()), None) if key is None else branches.get(key)
        if line is None:
            suffix = f" with key {key!r}" if key is not None else ""
            raise ValueError(f"No branch between buses {start_bus.id} and {end_bus.id}{suffix}")
        return (1 if start_bus.id == line.start_bus.id else -1), line

    @staticmethod
    def _bus_pair(start: Bus, end: Bus) -> _BusPair:
        return frozenset((start.id, end.id))

    @staticmethod
    def _route_node(bus: Bus) -> _RouteNode:
        return bus if bus.site_id is None else bus.site_id

    def _register_bus(self, bus: Bus) -> None:
        if bus.id in self._buses_by_id:
            raise ValueError(f"Duplicate bus ID {bus.id}")
        hash(bus)
        hash(self._route_node(bus))
        self._bus_list.append(bus)
        self._buses_by_id[bus.id] = bus
        self._topology[bus] = BusConnections()

    def _register_line(self, line: Line) -> None:
        start, end = line.start_bus, line.end_bus
        if start not in self._topology or end not in self._topology:
            raise ValueError(f"Branch endpoints {start.id} and {end.id} must belong to the grid")
        if line in self._branch_keys:
            raise ValueError(f"Branch between buses {start.id} and {end.id} is already registered")

        pair = self._bus_pair(start, end)
        existing = self._branches_by_pair.get(pair, {})
        key = self._new_branch_key(line, existing)
        route_id = None if line.is_transformer else line.route_id
        if route_id is not None:
            route_ends = frozenset((self._route_node(start), self._route_node(end)))
            route = self._routes.get(route_id)
            if route is not None and route_ends != frozenset((route.start_site_id, route.end_site_id)):
                raise ValueError(f"Route {route_id} does not join the sites of buses {start.id} and {end.id}")
            if (
                route is not None
                and line.length_km is not None
                and not isclose(line.length_km, route.length_km, rel_tol=1e-12, abs_tol=0.0)
            ):
                raise ValueError(f"Branch circuit length does not match route {route_id}")
            existing_ends = self._route_ends.get(route_id)
            if existing_ends is not None and existing_ends != route_ends:
                raise ValueError(f"Route {route_id} has inconsistent endpoints at buses {start.id} and {end.id}")
            self._route_ends[route_id] = route_ends

        self._line_list.append(line)
        self._branch_keys[line] = key
        self._branches_by_pair.setdefault(pair, {})[key] = line
        self._topology[start].connected.append(line)
        self._topology[start].start.append(line)
        if end is not start:
            self._topology[end].connected.append(line)
        self._topology[end].end.append(line)
        if line.winding_group_id is not None:
            self._star_buses.add(end)
            self._winding_equipment_ids.add(line.winding_group_id)

    def _new_branch_key(self, line: Line, existing: dict[BranchKey, Line]) -> BranchKey:
        ordinal = len(self._line_list) + 1
        family, number = ("equipment", line.equipment_id) if line.is_transformer else ("circuit", line.circuit_id)
        if number is None:
            return ("branch", ordinal)
        key = (family, number)
        return (*key, ordinal) if key in existing else key

    def _install_grid_graph(self) -> nx.MultiGraph:
        graph: nx.MultiGraph[Bus] = nx.MultiGraph()
        graph.add_nodes_from(self._bus_list)
        for line in self._line_list:
            graph.add_edge(line.start_bus, line.end_bus, key=self._branch_keys[line], line=line)
        return nx.freeze(graph)

    def _install_route_graph(self) -> nx.MultiGraph:
        graph: nx.MultiGraph[_RouteNode] = nx.MultiGraph()
        graph.add_nodes_from(
            (node, {"site": self._sites.get(node) if isinstance(node, int) else None})
            for node in dict.fromkeys(self._route_node(bus) for bus in self._bus_list)
        )
        circuits: dict[int | tuple[str, int], tuple[_RouteNode, _RouteNode, list[Line]]] = {}
        for ordinal, line in enumerate(self._line_list, start=1):
            if line.is_transformer:
                continue
            start, end = map(self._route_node, (line.start_bus, line.end_bus))
            key = line.route_id if line.route_id is not None else ("branch", ordinal)
            if key not in circuits:
                circuits[key] = (start, end, [])
            circuits[key][2].append(line)
        for key, (start, end, lines) in circuits.items():
            route_id = lines[0].route_id
            graph.add_edge(
                start,
                end,
                key=key,
                route_id=route_id,
                route=self._routes.get(route_id) if route_id is not None else None,
                lines=tuple(lines),
            )
        return nx.freeze(graph)

    def create_cycle_list(self) -> list[Cycle]:
        """Дополняет фундаментальный базис пар шин двухветвевыми контурами.

        Первая ветвь каждой пары представляет её в остовном лесе.
        Каждая оставшаяся ветвь даёт отдельный контур с представителем
        пары, даже если представитель не входит в остов. Такая ветвь
        отсутствует во всех остальных контурах базиса.
        """
        components = UnionFind(self._bus_list)
        tree: dict[Bus, list[tuple[Bus, Line]]] = {bus: [] for bus in self._bus_list}
        chords: list[tuple[Line, Line | None]] = []
        for line in self._line_list:
            start, end = line.start_bus, line.end_bus
            branches = self._branches_by_pair[self._bus_pair(start, end)]
            representative = next(iter(branches.values()))
            if line is not representative:
                chords.append((line, representative))
            elif components[start] == components[end]:
                chords.append((line, None))
            else:
                components.union(start, end)
                tree[start].append((end, line))
                tree[end].append((start, line))

        parent: dict[Bus, tuple[Bus, Line]] = {}
        depth: dict[Bus, int] = {}
        for root in self._bus_list:
            if root in depth:
                continue
            depth[root] = 0
            pending = [root]
            while pending:
                bus = pending.pop()
                for neighbor, line in tree[bus]:
                    if neighbor in depth:
                        continue
                    parent[neighbor] = (bus, line)
                    depth[neighbor] = depth[bus] + 1
                    pending.append(neighbor)

        cycles = []
        for chord, paired_line in chords:
            if paired_line is not None:
                sign = -1 if paired_line.start_bus is chord.start_bus else 1
                cycles.append(self._make_cycle([(1, chord), (sign, paired_line)]))
                continue
            start, end = chord.end_bus, chord.start_bus
            path = [(1, chord)]
            tail = []
            while start is not end:
                if depth[start] >= depth[end]:
                    ancestor, line = parent[start]
                    path.append((1 if start is line.start_bus else -1, line))
                    start = ancestor
                else:
                    ancestor, line = parent[end]
                    tail.append((1 if ancestor is line.start_bus else -1, line))
                    end = ancestor
            path.extend(reversed(tail))
            cycles.append(self._make_cycle(path))
        return cycles

    def _make_cycle(self, sign_line_list: Iterable[tuple[int, Line]]) -> Cycle:
        """Создаёт контур, допускает расширение типом расчётного подкласса."""
        return Cycle(sign_line_list)

    def transfer_shunt_to_buses(self) -> None:
        """Переносит шунтовые проводимости линий на узлы.

        .. deprecated::
            Солвер теперь учитывает шунты линий и узлов раздельно.
            Метод оставлен только для обратной совместимости.
        """
        warnings.warn(
            "transfer_shunt_to_buses is deprecated; solver now handles line and bus shunts separately",
            DeprecationWarning,
            stacklevel=2,
        )
        for line in self.line_list:
            start_bus = line.start_bus
            end_bus = line.end_bus
            if not line.is_transformer:
                start_bus.g_sh += line.g / 2
                end_bus.g_sh += line.g / 2

                start_bus.b_sh += line.b / 2
                end_bus.b_sh += line.b / 2
            else:
                start_bus.g_sh += line.g
                start_bus.b_sh += line.b

            line.g = 0
            line.b = 0


class Cycle:
    """Упорядоченный замкнутый обход с направлением каждой ветви."""

    def __init__(self, sign_line_list: Iterable[tuple[int, Line]]):
        self._sign_line_list = tuple(sign_line_list)

    def __setstate__(self, state):
        state = state.copy()
        if "sign_line_list" in state:
            state["_sign_line_list"] = tuple(state.pop("sign_line_list"))
        self.__dict__.update(state)

    @property
    def sign_line_list(self) -> list[tuple[int, Line]]:
        return list(self._sign_line_list)

    def get_sign_by_line(self, line: Line) -> int:
        for sign, branch in self._sign_line_list:
            if branch is line:
                return sign
        raise ValueError("Line not found in cycle")
