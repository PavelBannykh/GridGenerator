"""Головной модуль генератора случайных электрических сетей.

Содержит основную функцию :func:`generate_grid`, которая по числу
узлов и профилю параметров возвращает готовый объект :class:`Grid`.
"""

from __future__ import annotations

import random
from typing import Dict, List, Optional

from GridGenerator.model.Bus import Bus
from GridGenerator.model.EnumSet import BusType
from GridGenerator.model.Grid import Grid
from GridGenerator.model.Line import Line

from GridGenerator.grid_profile import (
    MIN_BUSES_PER_LEVEL,
    GridProfile,
    VoltageLevelConfig,
)
from GridGenerator.parameters import (
    assign_generation,
    assign_loads,
    create_line_from_edge,
    create_transformer_line,
)
from GridGenerator.topology import (
    build_level_topology,
    connect_voltage_levels,
    partition_and_connect_radial,
)


def _distribute_bus_counts(
    total: int,
    levels: List[VoltageLevelConfig],
) -> Dict[float, int]:
    """Распределяет общее число узлов по уровням напряжения.

    Каждый уровень получает минимум 2 узла (для связности).
    Остаток распределяется пропорционально ``bus_fraction``.

    Args:
        total: Общее число узлов сети.
        levels: Конфигурации уровней напряжения.

    Returns:
        Словарь ``{voltage_kv: count}``.

    """
    min_total = MIN_BUSES_PER_LEVEL * len(levels)

    # Нормализуем доли
    frac_sum = sum(lv.bus_fraction for lv in levels)
    fractions = [lv.bus_fraction / frac_sum for lv in levels]

    # Предварительное распределение
    remaining = total - min_total
    counts: Dict[float, int] = {}

    for i, lv in enumerate(levels):
        extra = round(fractions[i] * remaining)
        counts[lv.voltage_kv] = MIN_BUSES_PER_LEVEL + extra

    # Корректируем сумму (ошибки округления)
    diff = total - sum(counts.values())
    if diff > 0:
        largest_kv = max(counts, key=counts.__getitem__)
        counts[largest_kv] += diff
    elif diff < 0:
        # Убираем лишние узлы из крупнейших уровней, сохраняя минимум.
        excess = -diff
        for kv in sorted(counts, key=counts.__getitem__, reverse=True):
            removed = min(excess, counts[kv] - MIN_BUSES_PER_LEVEL)
            counts[kv] -= removed
            excess -= removed
            if excess == 0:
                break

    return counts


def _create_buses_for_level(
    voltage_kv: float,
    count: int,
    start_id: int,
) -> List[Bus]:
    """Создаёт узлы для одного уровня напряжения.

    Все узлы создаются как PQ с нулевой нагрузкой/генерацией.
    Тип и параметры назначаются позднее.

    Args:
        voltage_kv: Номинальное напряжение, кВ.
        count: Число узлов.
        start_id: Начальный id (нумерация с 1).

    Returns:
        Список узлов :class:`Bus`.
    """
    buses: List[Bus] = []
    for i in range(count):
        bus = Bus(
            id=start_id + i,
            u_nom=voltage_kv,
            bus_type=BusType.PQ,
            p_load=0.0,
            q_load=0.0,
            p_gen=0.0,
            q_gen=0.0,
            q_min=0.0,
            q_max=0.0,
            v_inst=0.0,
            g_sh=0.0,
            b_sh=0.0,
        )
        buses.append(bus)
    return buses


def _pick_slack_bus(
    level_buses: Dict[float, List[Bus]],
    slack_kv: float,
    slack_v_pu: float,
    *,
    rng: random.Random,
) -> Bus:
    """Выбирает балансирующий (VD) узел.

    VD-узел размещается на указанном уровне напряжения.

    Args:
        level_buses: Словарь ``{voltage_kv: [Bus, ...]}``.
        slack_kv: Напряжение уровня для балансирующего узла.
        slack_v_pu: Уставка напряжения VD-узла, о.е.
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Выбранный VD-узел.
    """
    slack = rng.choice(level_buses[slack_kv])
    slack.type = BusType.VD
    slack.v_inst = slack.u_nom * slack_v_pu
    slack.p_load = 0.0
    slack.q_load = 0.0
    slack.tg_fi_fix = 0.0

    return slack


def _create_parallel_lines(
    lines: List[Line],
    level_cfg: VoltageLevelConfig,
    *,
    rng: random.Random,
) -> List[Line]:
    """Создаёт параллельные копии части линий уровня.

    Каждая параллельная линия создаётся между теми же узлами,
    что и оригинал, с независимо сгенерированными параметрами.

    Args:
        lines: Список линий уровня напряжения.
        level_cfg: Конфигурация уровня.
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Список параллельных линий (может быть пустым).
    """
    fraction = level_cfg.parallel_line_fraction
    if fraction <= 0 or not lines:
        return []

    n_parallel = max(1, round(fraction * len(lines)))
    selected = rng.sample(lines, min(n_parallel, len(lines)))

    parallel: List[Line] = []
    for original in selected:
        copy = create_line_from_edge(
            original.start_bus, original.end_bus, level_cfg, rng=rng,
        )
        parallel.append(copy)

    return parallel


def generate_grid(
    bus_count: int,
    profile: GridProfile,
    *,
    seed: Optional[int] = None,
) -> Grid:
    """Генерирует случайную электрическую сеть.

    Каждый вызов использует собственный генератор случайных чисел.

    Алгоритм:
        1. Распределяет узлы по уровням напряжения.
        2. Создаёт узлы (Bus) для каждого уровня.
        3. Строит внутреннюю топологию каждого уровня.
        4. Соединяет уровни по заданным парам трансформаторов
           в порядке убывания напряжений ВН, затем НН.
        5. Назначает балансирующий (VD) узел.
        6. Назначает нагрузки и генерацию.
        7. Собирает :class:`Grid`.

    Args:
        bus_count: Общее число узлов сети (>= 2 на уровень).
        profile: Профиль параметров сети (:class:`GridProfile`).
        seed: Зерно для генератора случайных чисел
            (``None`` — недетерминированная генерация).

    Returns:
        Готовый объект :class:`Grid`.

    Raises:
        ProfileValidationError: Если параметры запуска или профиля
            некорректны, включая несвязный граф уровней напряжения.

    Example:
        >>> from GridGenerator.profiles import get_profile
        >>> profile = get_profile("simple_110")
        >>> grid = generate_grid(bus_count=10, profile=profile, seed=42)
        >>> len(grid.bus_list)
        10
    """
    profile.validate(bus_count=bus_count, seed=seed)
    rng = random.Random(seed)

    # 1. Распределение узлов по уровням
    level_counts = _distribute_bus_counts(bus_count, profile.voltage_levels)

    # 2. Создание узлов
    level_buses: Dict[float, List[Bus]] = {}
    all_buses: List[Bus] = []
    current_id = 1

    level_cfg_map: Dict[float, VoltageLevelConfig] = {}

    for lv_cfg in profile.voltage_levels:
        kv = lv_cfg.voltage_kv
        count = level_counts[kv]
        buses = _create_buses_for_level(
            voltage_kv=kv,
            count=count,
            start_id=current_id,
        )
        level_buses[kv] = buses
        level_cfg_map[kv] = lv_cfg
        all_buses.extend(buses)
        current_id += count

    # Уровни НН, топология которых строится при межуровневом соединении
    # (используется только в режиме radial_overall)
    radial_lv_kv = {tr_cfg.to_kv for tr_cfg in profile.transformers} if profile.radial_overall else set()

    # 3. Построение внутренней топологии каждого уровня
    all_lines: List[Line] = []

    for kv, buses in level_buses.items():
        if kv in radial_lv_kv:
            # Топология НН-уровня будет построена в шаге 4
            # вместе с разбиением на группы по подстанциям
            continue
        cfg = level_cfg_map[kv]
        # В радиальном режиме ВН-уровень тоже должен быть деревом:
        # принудительно задаём топологию "radial" и плотность 0
        topology = cfg.topology
        ring_density = cfg.ring_density
        if profile.radial_overall:
            topology = "radial"
            ring_density = 0.0
        edges = build_level_topology(
            buses=buses,
            topology=topology,
            ring_density=ring_density,
            rng=rng,
        )
        level_lines: List[Line] = []
        for start, end in edges:
            line = create_line_from_edge(start, end, cfg, rng=rng)
            level_lines.append(line)

        # Параллельные линии
        parallel = _create_parallel_lines(level_lines, cfg, rng=rng)
        all_lines.extend(level_lines)
        all_lines.extend(parallel)

    # 4. Межуровневые трансформаторы
    for tr_cfg in sorted(profile.transformers, key=lambda cfg: (cfg.from_kv, cfg.to_kv), reverse=True):
        hv_kv, lv_kv = tr_cfg.from_kv, tr_cfg.to_kv

        if profile.radial_overall:
            # Радиальный режим: НН-узлы разбиваются на независимые
            # поддеревья (по одному на трансформаторную подстанцию).
            # Один трансформатор соединяет корень каждого поддерева
            # с соответствующим ВН-узлом.  Циклы через трансформаторы
            # не образуются.
            lv_internal, tr_edges = partition_and_connect_radial(
                hv_buses=level_buses[hv_kv],
                lv_buses=level_buses[lv_kv],
                fraction=tr_cfg.fraction,
                rng=rng,
            )
            lv_cfg = level_cfg_map[lv_kv]
            lv_level_lines: List[Line] = []
            for start, end in lv_internal:
                line = create_line_from_edge(start, end, lv_cfg, rng=rng)
                lv_level_lines.append(line)
            parallel_lv = _create_parallel_lines(lv_level_lines, lv_cfg, rng=rng)
            all_lines.extend(lv_level_lines)
            all_lines.extend(parallel_lv)
            for hv_bus, lv_bus in tr_edges:
                tr_line = create_transformer_line(hv_bus, lv_bus, tr_cfg, rng=rng)
                all_lines.append(tr_line)
        else:
            tr_edges_std = connect_voltage_levels(
                hv_buses=level_buses[hv_kv],
                lv_buses=level_buses[lv_kv],
                fraction=tr_cfg.fraction,
                count_per_node=tr_cfg.count_per_node,
                rng=rng,
            )
            for hv_bus, lv_bus in tr_edges_std:
                for _ in range(tr_cfg.parallel_count):
                    tr_line = create_transformer_line(hv_bus, lv_bus, tr_cfg, rng=rng)
                    all_lines.append(tr_line)

    # 5. Балансирующий узел
    slack = _pick_slack_bus(
        level_buses,
        slack_kv=profile.slack_voltage_kv,
        slack_v_pu=profile.slack_v_set_pu,
        rng=rng,
    )

    # 6. Нагрузка и генерация
    for kv, buses in level_buses.items():
        cfg = level_cfg_map[kv]
        assign_loads(buses, cfg, rng=rng)
        assign_generation(
            buses, cfg,
            exclude_ids={slack.id},
            rng=rng,
        )

    # 7. Сборка Grid
    grid = Grid(all_buses, all_lines)
    return grid
