"""Генерация топологии электрической сети.

Модуль содержит функции для построения графовой структуры сети:
случайные остовные деревья, кольца и меш-структуры с перемычками.
"""

from __future__ import annotations

import itertools
import math
import random
from bisect import bisect_right
from collections.abc import Callable, Mapping

from GridGenerator.grid_profile import Topology, _topology_density_error, _transformer_hv_count
from GridGenerator.model import Bus, BusType, Site, SiteRole


def _build_random_tree(buses: list[Bus], *, rng: random.Random) -> list[tuple[Bus, Bus]]:
    """Строит случайное остовное дерево на списке узлов.

    Алгоритм: каждый узел (начиная с второго) присоединяется к
    случайному уже подключённому узлу.  Гарантирует связность.

    Args:
        buses: Список узлов (минимум 2).
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Список рёбер ``(bus_a, bus_b)`` остовного дерева.
    """
    if len(buses) < 2:
        return []

    shuffled = list(buses)
    rng.shuffle(shuffled)

    edges: list[tuple[Bus, Bus]] = []
    connected: list[Bus] = [shuffled[0]]

    for bus in shuffled[1:]:
        parent = rng.choice(connected)
        edges.append((parent, bus))
        connected.append(bus)

    return edges


def _build_ring(buses: list[Bus], *, rng: random.Random) -> list[tuple[Bus, Bus]]:
    """Строит кольцевую топологию (гамильтонов цикл).

    Узлы перемешиваются и соединяются последовательно. При трёх
    и более узлах последний замыкается на первый, при двух
    создаётся одно ребро.

    Args:
        buses: Список узлов.
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Список рёбер кольца.
    """
    if len(buses) < 2:
        return []

    shuffled = list(buses)
    rng.shuffle(shuffled)

    edges: list[tuple[Bus, Bus]] = []
    for i in range(len(shuffled) - 1):
        edges.append((shuffled[i], shuffled[i + 1]))

    # Замыкаем кольцо
    if len(shuffled) >= 3:
        edges.append((shuffled[-1], shuffled[0]))

    return edges


def _add_chords(
    buses: list[Bus],
    existing_edges: list[tuple[Bus, Bus]],
    density: float,
    *,
    rng: random.Random,
    priority: Callable[[Bus, Bus], tuple[float, float]] | None = None,
) -> list[tuple[Bus, Bus]]:
    """Добавляет перемычки (хорды) к существующей топологии.

    При положительной плотности выбирает ``max(1, round(density * n_buses))``
    свободных пар либо все свободные пары, если их меньше.

    Args:
        buses: Список узлов.
        existing_edges: Уже существующие рёбра.
        density: Плотность перемычек (0.0 — без перемычек).
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Список только новых рёбер-перемычек.
    """
    if density <= 0 or len(buses) < 2:
        return []

    n_buses = len(buses)
    indices = {bus: index for index, bus in enumerate(buses)}
    # В строке i идут пары (i, j) для всех j > i. Храним только
    # начала строк и ранги занятых пар, чтобы не перечислять все пары.
    row_starts = [i * (2 * n_buses - i - 1) // 2 for i in range(n_buses)]
    occupied = set()
    for a, b in existing_edges:
        i, j = sorted((indices[a], indices[b]))
        if i != j:
            occupied.add(row_starts[i] + j - i - 1)

    free_pairs = row_starts[-1] - len(occupied)
    n_chords = min(max(1, round(density * n_buses)), free_pairs)
    # Из ранга занятой пары вычитаем число занятых пар перед ней.
    # Получаем число свободных пар, предшествующих каждой занятой.
    free_before_occupied = [rank - index for index, rank in enumerate(sorted(occupied))]
    new_edges: list[tuple[Bus, Bus]] = []
    pool_size = min(free_pairs, 8 * n_chords) if priority else n_chords
    for free_rank in rng.sample(range(free_pairs), pool_size):
        rank = free_rank + bisect_right(free_before_occupied, free_rank)
        i = bisect_right(row_starts, rank) - 1
        j = i + 1 + rank - row_starts[i]
        new_edges.append((buses[i], buses[j]))

    if priority is not None:
        new_edges.sort(key=lambda edge: priority(*edge))
    return new_edges[:n_chords]


def _geographic_tree(
    buses: list[Bus],
    root: Bus,
    point: Callable[[Bus], tuple[float, float]],
    priority: Callable[[Bus, Bus], tuple[float, float]],
    rng: random.Random,
) -> list[tuple[Bus, Bus]]:
    connected = [root]
    edges = []
    origin = point(root)
    for bus in sorted((bus for bus in buses if bus is not root), key=lambda bus: math.dist(origin, point(bus))):
        # Для крупного уровня выбираем из локального предыдущего участка
        # и выборки остального дерева. Не храним матрицу расстояний.
        candidates = connected
        if len(connected) > 64:
            earlier = rng.sample(range(len(connected) - 32), 32)
            candidates = connected[-32:] + [connected[index] for index in earlier]
        parent = min(candidates, key=lambda other: priority(other, bus))
        edges.append((parent, bus))
        connected.append(bus)
    return edges


def _geographic_ring(
    buses: list[Bus],
    root: Bus,
    point: Callable[[Bus], tuple[float, float]],
) -> list[tuple[Bus, Bus]]:
    positions = {bus: point(bus) for bus in buses}
    cx = math.fsum(x for x, _ in positions.values()) / len(buses)
    cy = math.fsum(y for _, y in positions.values()) / len(buses)

    def bearing(bus: Bus) -> tuple[float, float]:
        x, y = positions[bus]
        return math.atan2(y - cy, x - cx), math.hypot(x - cx, y - cy)

    ring = sorted(buses, key=bearing)
    pivot = ring.index(root)
    ring = ring[pivot:] + ring[:pivot]
    edges = list(itertools.pairwise(ring))
    if len(ring) > 2:
        edges.append((ring[-1], ring[0]))
    return edges


def build_level_topology(
    buses: list[Bus],
    topology: Topology | str,
    ring_density: float,
    *,
    rng: random.Random,
    sites: Mapping[int, Site] | None = None,
    preferred_root: Bus | None = None,
    length_km: tuple[float, float] = (0.0, math.inf),
) -> list[tuple[Bus, Bus]]:
    """Строит топологию для одного уровня напряжения.

    Args:
        buses: Узлы данного уровня.
        topology: Тип топологии или соответствующая строка.
        ring_density: Плотность дополнительных перемычек.
        rng: Генератор случайных чисел текущей сети.
        sites: Физические площадки, если геометрия уже запланирована.
        preferred_root: Точка питания уровня или корень фидера.
        length_km: Целевой диапазон физических длин ветвей.

    Returns:
        Список рёбер ``(bus_a, bus_b)`` уровня.

    Raises:
        ValueError: Если тип неизвестен или несовместим с плотностью.
    """
    topology = Topology(topology)
    if reason := _topology_density_error(topology, ring_density):
        raise ValueError(reason)
    if len(buses) < 2:
        return []

    if sites is None:
        base = _build_ring(buses, rng=rng) if topology == Topology.RING else _build_random_tree(buses, rng=rng)
        return base + _add_chords(buses, base, density=ring_density, rng=rng)

    positions = {bus: sites[bus._require_site_id()].point_km for bus in buses}
    point = positions.__getitem__
    supply_roles = {SiteRole.SOURCE, SiteRole.SUBSTATION}
    supplying = {bus for bus in buses if sites[bus._require_site_id()].roles & supply_roles}
    lower, upper = length_km

    def priority(start: Bus, end: Bus) -> tuple[float, float]:
        distance = math.dist(point(start), point(end))
        # Локальные связи предпочтительны; при близких длинах узлы
        # с источником или трансформацией дают более полезные пути питания.
        benefit = 0.85 if start in supplying or end in supplying else 1.0
        return max(0.0, distance - upper), max(distance, lower) * benefit

    root = (
        preferred_root
        if preferred_root is not None
        else max(
            buses,
            key=lambda bus: (
                bus.type == BusType.VD,
                bus.type == BusType.PV,
                SiteRole.SUBSTATION in sites[bus._require_site_id()].roles,
                bus.p_load,
            ),
        )
    )
    if topology == Topology.RING:
        base = _geographic_ring(buses, root, point)
    else:
        base = _geographic_tree(buses, root, point, priority, rng)

    degree = {bus: 0 for bus in buses}
    for start, end in base:
        degree[start] += 1
        degree[end] += 1

    def reserve_priority(start: Bus, end: Bus) -> tuple[float, float]:
        overflow, cost = priority(start, end)
        # Резерв в первую очередь получают слабо связанные узлы.
        return overflow, cost * (1.0 + 0.1 * min(degree[start], degree[end]))

    return base + _add_chords(buses, base, density=ring_density, rng=rng, priority=reserve_priority)


def _select_supply_buses(buses: list[Bus], size: int, rng: random.Random) -> list[Bus]:
    sources = [bus for bus in buses if bus.type in (BusType.VD, BusType.PV)]
    if len(sources) >= size:
        return rng.sample(sources, size)
    other_buses = [bus for bus in buses if bus.type not in (BusType.VD, BusType.PV)]
    return rng.sample(sources, len(sources)) + rng.sample(other_buses, size - len(sources))


def connect_voltage_levels(
    hv_buses: list[Bus],
    lv_buses: list[Bus],
    fraction: float,
    count_per_node: int,
    *,
    rng: random.Random,
) -> list[tuple[Bus, Bus]]:
    """Создаёт связи (будущие трансформаторы) между уровнями.

    Число выбранных шин ВН равно ``max(1, round(fraction * n_hv))``.
    ``round`` округляет половины к ближайшему чётному. Даже при нулевой
    доле между заданными уровнями остаётся одна связь.

    Для каждой выбранной шины ВН берётся до ``count_per_node`` различных
    шин НН с приоритетом ещё не подключённых. Внутриуровневые ветви
    обеспечивают связность остальных шин НН.

    Args:
        hv_buses: Узлы высшего напряжения.
        lv_buses: Узлы низшего напряжения.
        fraction: Доля узлов ВН, от которых идут трансформаторы.
        count_per_node: Число трансформаторов от одного узла ВН.
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Список рёбер ``(hv_bus, lv_bus)``.
    """
    if not hv_buses or not lv_buses:
        return []

    n_hv_connected = _transformer_hv_count(len(hv_buses), fraction)
    selected_hv = _select_supply_buses(hv_buses, min(n_hv_connected, len(hv_buses)), rng)

    edges: list[tuple[Bus, Bus]] = []
    used_lv: set[int] = set()

    for hv in selected_hv:
        available = [b for b in lv_buses if b.id not in used_lv]
        if not available:
            available = list(lv_buses)

        n_pick = min(count_per_node, len(available))
        targets = rng.sample(available, n_pick)

        for lv in targets:
            edges.append((hv, lv))
            used_lv.add(lv.id)

    return edges


def plan_radial_feeders(
    hv_buses: list[Bus],
    lv_buses: list[Bus],
    fraction: float,
    *,
    rng: random.Random,
) -> list[tuple[Bus, Bus, list[Bus]]]:
    """Распределяет шины НН по фидерам и выбирает трансформаторные вводы.

    Число вводов ограничено числом шин НН. В каждом фидере шина с
    источником или наибольшим спросом соседствует с питающей шиной ВН.
    Геометрия и внутригрупповые линии будут построены после этого.
    """
    if not hv_buses or not lv_buses:
        return []

    n_feeders = min(len(lv_buses), _transformer_hv_count(len(hv_buses), fraction))
    shuffled_lv = rng.sample(lv_buses, len(lv_buses))
    selected_hv = _select_supply_buses(hv_buses, n_feeders, rng)
    feeders = []
    for index, hv_bus in enumerate(selected_hv):
        members = shuffled_lv[index::n_feeders]
        root = max(
            members,
            key=lambda bus: (
                bus.type in (BusType.VD, BusType.PV),
                bus.p_load,
            ),
        )
        feeders.append((hv_bus, root, members))
    return feeders
