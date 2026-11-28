"""Генерация топологии электрической сети.

Модуль содержит функции для построения графовой структуры сети:
случайные остовные деревья, кольца и меш-структуры с перемычками.
"""

from __future__ import annotations

import random
from typing import List, Set, Tuple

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

    Узлы перемешиваются и соединяются последовательно,
    последний замыкается на первый.

    Args:
        buses: Список узлов (минимум 3 для кольца).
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

    Количество добавляемых рёбер: ``max(1, round(density * n_buses))``.
    Ребро добавляется только если его ещё нет в графе.

    Args:
        buses: Список узлов.
        existing_edges: Уже существующие рёбра.
        density: Плотность перемычек (0.0 — без перемычек).
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Список только новых рёбер-перемычек.
    """
    if density <= 0 or len(buses) < 3:
        return []

    edge_set: Set[Tuple[int, int]] = set()
    for a, b in existing_edges:
        pair = (min(a.id, b.id), max(a.id, b.id))
        edge_set.add(pair)

    n_chords = max(1, round(density * len(buses)))
    new_edges: List[Tuple[Bus, Bus]] = []
    attempts = 0
    max_attempts = n_chords * 20

    while len(new_edges) < n_chords and attempts < max_attempts:
        attempts += 1
        a = rng.choice(buses)
        b = rng.choice(buses)
        if a.id == b.id:
            continue
        pair = (min(a.id, b.id), max(a.id, b.id))
        if pair in edge_set:
            continue
        edge_set.add(pair)
        new_edges.append((a, b))

    return new_edges


def build_level_topology(
    buses: List[Bus],
    topology: str,
    ring_density: float,
    *,
    rng: random.Random,
) -> List[Tuple[Bus, Bus]]:
    """Строит топологию для одного уровня напряжения.

    Args:
        buses: Узлы данного уровня.
        topology: Тип топологии: ``"radial"``, ``"ring"``
            или ``"mesh"``.
        ring_density: Плотность дополнительных перемычек.
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Список рёбер ``(bus_a, bus_b)`` уровня.

    Raises:
        ValueError: Если ``topology`` имеет неизвестное значение.
    """
    if len(buses) < 2:
        return []

    if topology == "radial":
        base_edges = _build_random_tree(buses, rng=rng)
    elif topology == "ring":
        base_edges = _build_ring(buses, rng=rng)
    elif topology == "mesh":
        base_edges = _build_random_tree(buses, rng=rng)
        # Для меш-а базовая плотность перемычек выше
        ring_density = max(ring_density, 0.15)
    else:
        raise ValueError(
            f"Unknown topology type '{topology}'. "
            f"Use 'radial', 'ring' or 'mesh'."
        )

    chords = _add_chords(buses, base_edges, density=ring_density, rng=rng)
    return base_edges + chords


def connect_voltage_levels(
    hv_buses: List[Bus],
    lv_buses: List[Bus],
    fraction: float,
    count_per_node: int,
    *,
    rng: random.Random,
) -> List[Tuple[Bus, Bus]]:
    """Создаёт связи (будущие трансформаторы) между уровнями.

    Для каждого выбранного узла ВН случайным образом выбирается
    ``count_per_node`` узлов НН (без повтора), к которым он
    присоединяется через трансформатор.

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

    n_hv_connected = max(1, round(fraction * len(hv_buses)))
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

    # Гарантируем, что каждый узел НН достижим: сироты
    # подключаются только к ВН-узлам без существующей связи.
    # Если свободных ВН-узлов нет — сирота останется без
    # прямого трансформатора, но будет достижим через
    # внутриуровневую топологию.
    connected_lv = {lv.id for _, lv in edges}
    used_hv = {hv.id for hv, _ in edges}
    orphans = [b for b in lv_buses if b.id not in connected_lv]

    if orphans:
        free_hv = [b for b in hv_buses if b.id not in used_hv]
        for orphan in orphans:
            if not free_hv:
                break
            hv = free_hv.pop(rng.randrange(len(free_hv)))
            edges.append((hv, orphan))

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

    Число групп (подстанций): ``max(1, round(fraction * len(hv_buses)))``.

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

    n_substations = max(1, round(fraction * len(hv_buses)))
    n_substations = min(n_substations, len(lv_buses))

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
