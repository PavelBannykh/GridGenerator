"""Генерация топологии электрической сети.

Модуль содержит функции для построения графовой структуры сети:
случайные остовные деревья, кольца и меш-структуры с перемычками.
"""

from __future__ import annotations

from bisect import bisect_right
import random
from typing import List, Set, Tuple

from GridGenerator.grid_profile import Topology, _topology_density_error
from GridGenerator.model.Bus import Bus


def _build_random_tree(buses: List[Bus], *, rng: random.Random) -> List[Tuple[Bus, Bus]]:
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

    edges: List[Tuple[Bus, Bus]] = []
    connected: List[Bus] = [shuffled[0]]

    for bus in shuffled[1:]:
        parent = rng.choice(connected)
        edges.append((parent, bus))
        connected.append(bus)

    return edges


def _build_ring(buses: List[Bus], *, rng: random.Random) -> List[Tuple[Bus, Bus]]:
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

    edges: List[Tuple[Bus, Bus]] = []
    for i in range(len(shuffled) - 1):
        edges.append((shuffled[i], shuffled[i + 1]))

    # Замыкаем кольцо
    if len(shuffled) >= 3:
        edges.append((shuffled[-1], shuffled[0]))

    return edges


def _add_chords(
    buses: List[Bus],
    existing_edges: List[Tuple[Bus, Bus]],
    density: float,
    *,
    rng: random.Random,
) -> List[Tuple[Bus, Bus]]:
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
    new_edges: List[Tuple[Bus, Bus]] = []
    for free_rank in rng.sample(range(free_pairs), n_chords):
        rank = free_rank + bisect_right(free_before_occupied, free_rank)
        i = bisect_right(row_starts, rank) - 1
        j = i + 1 + rank - row_starts[i]
        new_edges.append((buses[i], buses[j]))

    return new_edges


def build_level_topology(
    buses: List[Bus],
    topology: Topology | str,
    ring_density: float,
    *,
    rng: random.Random,
) -> List[Tuple[Bus, Bus]]:
    """Строит топологию для одного уровня напряжения.

    Args:
        buses: Узлы данного уровня.
        topology: Тип топологии или соответствующая строка.
        ring_density: Плотность дополнительных перемычек.
        rng: Генератор случайных чисел текущей сети.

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

    if topology == Topology.RING:
        base_edges = _build_ring(buses, rng=rng)
    else:
        base_edges = _build_random_tree(buses, rng=rng)

    chords = _add_chords(buses, base_edges, density=ring_density, rng=rng)
    return base_edges + chords


def _transformer_hv_count(hv_count: int, fraction: float) -> int:
    return max(1, round(fraction * hv_count))


def connect_voltage_levels(
    hv_buses: List[Bus],
    lv_buses: List[Bus],
    fraction: float,
    count_per_node: int,
    *,
    rng: random.Random,
) -> List[Tuple[Bus, Bus]]:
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
    selected_hv = rng.sample(hv_buses, min(n_hv_connected, len(hv_buses)))

    edges: List[Tuple[Bus, Bus]] = []
    used_lv: Set[int] = set()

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


def partition_and_connect_radial(
    hv_buses: List[Bus],
    lv_buses: List[Bus],
    fraction: float,
    *,
    rng: random.Random,
) -> Tuple[List[Tuple[Bus, Bus]], List[Tuple[Bus, Bus]]]:
    """Разбивает НН-узлы на группы и строит радиальную топологию.

    Каждая группа образует независимое радиальное дерево (фидер
    0,4 кВ), корень которого соединяется с одним ВН-узлом через
    трансформаторную связь.  При условии, что ВН-уровень тоже
    является деревом, итоговая межуровневая топология радиальна:
    циклы через трансформаторы не образуются.

    Число групп и подключённых шин ВН равно
    ``min(n_lv, max(1, round(fraction * n_hv)))``. При нулевой доле
    сохраняется одна группа, половины округляются к ближайшему чётному.
    Каждую группу подключает один аппарат.

    Args:
        hv_buses: Узлы высшего напряжения.
        lv_buses: Узлы низшего напряжения.
        fraction: Доля ВН-узлов, от которых идут трансформаторы.
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Кортеж ``(lv_edges, trafo_edges)``:
        - ``lv_edges`` — рёбра внутри НН-уровня (лес деревьев);
        - ``trafo_edges`` — трансформаторные рёбра
          ``(hv_bus, lv_root)``, по одному на группу.
    """
    if not hv_buses or not lv_buses:
        return [], []

    n_substations = min(len(lv_buses), _transformer_hv_count(len(hv_buses), fraction))

    # Перемешиваем НН-узлы и равномерно распределяем по группам
    shuffled_lv = list(lv_buses)
    rng.shuffle(shuffled_lv)

    groups: List[List[Bus]] = [[] for _ in range(n_substations)]
    for idx, bus in enumerate(shuffled_lv):
        groups[idx % n_substations].append(bus)

    # Строим радиальное дерево внутри каждой группы
    lv_edges: List[Tuple[Bus, Bus]] = []
    group_roots: List[Bus] = []
    for group in groups:
        if not group:
            continue
        tree_edges = _build_random_tree(group, rng=rng)
        lv_edges.extend(tree_edges)
        group_roots.append(group[0])

    # Каждой группе назначаем уникальный ВН-узел
    n_pick = min(len(group_roots), len(hv_buses))
    selected_hv = rng.sample(hv_buses, n_pick)
    trafo_edges: List[Tuple[Bus, Bus]] = [
        (hv, root) for hv, root in zip(selected_hv, group_roots)
    ]

    return lv_edges, trafo_edges
