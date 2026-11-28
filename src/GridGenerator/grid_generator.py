"""Головной модуль генератора случайных электрических сетей.

Содержит основную функцию :func:`generate_grid`, которая по числу
узлов и профилю параметров возвращает готовый объект :class:`Grid`.
"""

from __future__ import annotations

import random
from typing import Dict, List, Optional, Set

from GridGenerator.model.Bus import Bus
from GridGenerator.model.EnumSet import BusType
from GridGenerator.model.Grid import Grid
from GridGenerator.model.Line import Line

from GridGenerator.grid_profile import GridProfile, TransformerConfig, VoltageLevelConfig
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

    Raises:
        ValueError: Если ``total`` меньше ``2 * len(levels)``.
    """
    n_levels = len(levels)
    min_per_level = 2
    min_total = min_per_level * n_levels

    if total < min_total:
        raise ValueError(
            f"Total bus count ({total}) must be >= "
            f"{min_total} for {n_levels} voltage levels."
        )

    # Нормализуем доли
    frac_sum = sum(lv.bus_fraction for lv in levels)
    fractions = [lv.bus_fraction / frac_sum for lv in levels]

    # Предварительное распределение
    remaining = total - min_per_level * n_levels
    counts: Dict[float, int] = {}

    for i, lv in enumerate(levels):
        extra = round(fractions[i] * remaining)
        counts[lv.voltage_kv] = min_per_level + extra

    # Корректируем сумму (ошибки округления)
    diff = total - sum(counts.values())
    if diff != 0:
        # Добавляем/убираем из уровня с наибольшим числом узлов
        largest_kv = max(counts, key=lambda k: counts[k])
        counts[largest_kv] += diff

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
    # Ищем уровень, ближайший к slack_kv
    best_kv = min(level_buses.keys(), key=lambda kv: abs(kv - slack_kv))
    buses = level_buses[best_kv]

    slack = rng.choice(buses)
    slack.type = BusType.VD
    slack.v_inst = slack.u_nom * slack_v_pu
    slack.p_load = 0.0
    slack.q_load = 0.0
    slack.tg_fi_fix = 0.0

    return slack


def _find_transformer_config(
    transformers: List[TransformerConfig],
    from_kv: float,
    to_kv: float,
) -> Optional[TransformerConfig]:
    """Ищет конфигурацию трансформатора для пары уровней.

    Args:
        transformers: Список конфигураций трансформаторов.
        from_kv: Напряжение ВН.
        to_kv: Напряжение НН.

    Returns:
        Конфигурация или ``None``, если не найдена.
    """
    for tc in transformers:
        if abs(tc.from_kv - from_kv) < 0.1 and abs(tc.to_kv - to_kv) < 0.1:
            return tc
    return None


def _ensure_connectivity(
    level_buses: Dict[float, List[Bus]],
    all_lines: List[Line],
    profile: GridProfile,
    *,
    rng: random.Random,
) -> None:
    """Гарантирует связность между уровнями напряжения.

    Если уровни не связаны трансформаторами (нет подходящей
    конфигурации), создаёт «аварийную» связь с усреднёнными
    параметрами.

    Args:
        level_buses: Словарь узлов по уровням.
        all_lines: Общий список линий (будет дополнен).
        profile: Профиль сети.
        rng: Генератор случайных чисел текущей сети.
    """
    voltages = sorted(level_buses.keys(), reverse=True)

    for i in range(len(voltages) - 1):
        hv_kv = voltages[i]
        lv_kv = voltages[i + 1]

        # Проверяем, есть ли уже трансформатор между уровнями
        has_link = any(
            (abs(ln.start_bus.u_nom - hv_kv) < 0.1
             and abs(ln.end_bus.u_nom - lv_kv) < 0.1)
            or
            (abs(ln.start_bus.u_nom - lv_kv) < 0.1
             and abs(ln.end_bus.u_nom - hv_kv) < 0.1)
            for ln in all_lines
        )
        if has_link:
            continue

        # Добавляем аварийную связь с условными параметрами:
        # r ≈ 1 Ом, x ≈ 20 Ом — порядок величин для
        # автотрансформатора 220/110 кВ, 125 МВА.
        hv_bus = rng.choice(level_buses[hv_kv])
        lv_bus = rng.choice(level_buses[lv_kv])
        kt = hv_kv / lv_kv

        line = Line(
            start_bus=hv_bus,
            end_bus=lv_bus,
            r=1.0,
            x=20.0,
            g=0.0,
            b=0.0,
            kt=kt,
        )
        all_lines.append(line)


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
        4. Соединяет уровни межуровневыми трансформаторами.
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
        ValueError: Если параметры профиля некорректны
            (недостаточно узлов, пустой список уровней).

    Example:
        >>> from GridGenerator.profiles import get_profile
        >>> profile = get_profile("simple_110")
        >>> grid = generate_grid(bus_count=10, profile=profile, seed=42)
        >>> len(grid.bus_list)
        10
    """
    rng = random.Random(seed)

    if not profile.voltage_levels:
        raise ValueError("Profile must have at least one voltage level.")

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
    radial_lv_kv: Set[float] = set()
    if profile.radial_overall:
        for tr_cfg in profile.transformers:
            radial_lv_kv.add(tr_cfg.to_kv)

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
    voltages_sorted = sorted(level_buses.keys(), reverse=True)

    for i in range(len(voltages_sorted) - 1):
        hv_kv = voltages_sorted[i]
        lv_kv = voltages_sorted[i + 1]

        tr_cfg_or_none: Optional[TransformerConfig] = _find_transformer_config(
            profile.transformers, from_kv=hv_kv, to_kv=lv_kv,
        )
        if tr_cfg_or_none is None:
            continue
        tr_cfg = tr_cfg_or_none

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

    # 4а. Гарантируем связность
    _ensure_connectivity(level_buses, all_lines, profile, rng=rng)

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
