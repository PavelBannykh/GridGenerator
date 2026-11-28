from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

import networkx as nx

from GridGenerator.model.Bus import Bus
from GridGenerator.model.Line import Line
from GridGenerator.model.InterfaceSet import IEqvProvider
from GridGenerator.model.EnumSet import EqvProviderType


@dataclass
class BusConnections:
    """Связи узла с линиями."""

    connected: List[Line] = field(default_factory=list)
    start: List[Line] = field(default_factory=list)
    end: List[Line] = field(default_factory=list)


class Grid:
    def __init__(self, bus_list: List[Bus], line_list: List[Line]):
        self._bus_list: List[Bus] = list(bus_list)
        self._line_list: List[Line] = list(line_list)

        # Словарь топологии: ключ — узел, значение — связи с линиями.
        # Заполняется автоматически при создании Grid.
        self._topology: Dict[Bus, BusConnections] = {}
        self._rebuild_topology()

        self.graph: nx.Graph = self._install_grid_graph()
        self.cycle_list = self.create_cycle_list()

    # ------------------------------------------------------------------
    # Публичный доступ к спискам (только чтение)
    # ------------------------------------------------------------------

    @property
    def bus_list(self) -> List[Bus]:
        """Список узлов (только для чтения)."""
        return self._bus_list

    @property
    def line_list(self) -> List[Line]:
        """Список линий (только для чтения)."""
        return self._line_list

    # ------------------------------------------------------------------
    # Методы мутации — единственный способ добавить узел/линию
    # ------------------------------------------------------------------

    def add_bus(self, bus: Bus) -> None:
        """Добавляет узел в сеть и регистрирует его в топологии."""
        self._bus_list.append(bus)
        self._topology[bus] = BusConnections()

    def add_line(self, line: Line) -> None:
        """Добавляет линию в сеть и обновляет топологию для обоих узлов."""
        self._line_list.append(line)
        self._register_line(line)

    # ------------------------------------------------------------------
    # Доступ к топологии
    # ------------------------------------------------------------------

    def connected_lines(self, bus: Bus) -> List[Line]:
        """Все линии, инцидентные узлу."""
        return self._topology[bus].connected

    def start_connected_lines(self, bus: Bus) -> List[Line]:
        """Линии, для которых *bus* — начальный узел."""
        return self._topology[bus].start

    def end_connected_lines(self, bus: Bus) -> List[Line]:
        """Линии, для которых *bus* — конечный узел."""
        return self._topology[bus].end

    # ------------------------------------------------------------------
    # Внутренние методы
    # ------------------------------------------------------------------

    def _rebuild_topology(self) -> None:
        """Перестраивает словарь топологии по текущим спискам."""
        self._topology.clear()
        for bus in self._bus_list:
            self._topology[bus] = BusConnections()
        for line in self._line_list:
            self._register_line(line)

    def _register_line(self, line: Line) -> None:
        """Регистрирует одну линию в словаре топологии."""
        start = line.start_bus
        end = line.end_bus

        self._topology[start].connected.append(line)
        self._topology[start].start.append(line)

        self._topology[end].connected.append(line)
        self._topology[end].end.append(line)

    def _install_grid_graph(self) -> nx.Graph:
        graph = nx.Graph()
        for bus in self._bus_list:
            graph.add_node(bus)

        for line in self._line_list:
            start_bus = line.start_bus
            end_bus = line.end_bus
            #graph.add_edge(start_bus.id,end_bus.id)
            graph.add_edge(start_bus,end_bus)

        return graph

    def create_cycle_list(self):
        nx_cycle_list =nx.cycle_basis(self.graph)
        cycle_list=[]
        for i in range(len(nx_cycle_list)):
            one_cycle=[]
            for j in range(len(nx_cycle_list[i])-1):
                start_bus = nx_cycle_list[i][j]
                end_bus = nx_cycle_list[i][j+1]
                one_cycle.append(self.find_cycle_line(start_bus,end_bus))
            start_bus = nx_cycle_list[i][len(nx_cycle_list[i])-1]
            end_bus = nx_cycle_list[i][0]
            one_cycle.append(self.find_cycle_line(start_bus,end_bus))
            cycle_list.append(Cycle(one_cycle))
        return cycle_list

    def find_cycle_line(self,start_bus,end_bus):
        for line in self.line_list:
            if line.start_bus.id == start_bus.id and line.end_bus.id == end_bus.id:
                return (1, line)
            elif line.start_bus.id == end_bus.id and line.end_bus.id == start_bus.id:
                return (-1,line)
        # на случай если ничего не найдено
        return (1, self.line_list[0])

    def transfer_shunt_to_buses(self) -> None:
        """Переносит шунтовые проводимости линий на узлы.

        .. deprecated::
            Солвер теперь учитывает шунты линий и узлов раздельно.
            Метод оставлен только для обратной совместимости.
        """
        warnings.warn(
            "transfer_shunt_to_buses is deprecated; "
            "solver now handles line and bus shunts separately",
            DeprecationWarning,
            stacklevel=2,
        )
        for line in self.line_list:
            start_bus = line.start_bus
            end_bus = line.end_bus
            if line.kt == 1:
                start_bus.g_sh += line.g / 2
                end_bus.g_sh += line.g / 2

                start_bus.b_sh += line.b / 2
                end_bus.b_sh += line.b / 2
            else:
                start_bus.g_sh += line.g
                start_bus.b_sh += line.b

            line.g = 0
            line.b = 0


class Cycle(IEqvProvider):
    def __init__(self,sign_line_list: List[Tuple[int, Line]]):
        self.sign_line_list = sign_line_list
        self.eqvn = 0

    @property
    def obj_eqv_type(self) -> EqvProviderType:
        return EqvProviderType.Cycle

    def get_sign_by_line(self, line: Line):
        for sign, l in self.sign_line_list:
            if l == line:
                return sign
        raise ValueError("Line not found in cycle")
