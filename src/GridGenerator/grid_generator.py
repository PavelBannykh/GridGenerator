"""Головной модуль генератора случайных электрических сетей.

Содержит основную функцию :func:`generate_grid`, которая по числу
узлов и профилю параметров возвращает готовый объект :class:`Grid`.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from itertools import count
import random
from typing import Dict, Iterable, List, Optional

from networkx.utils import UnionFind

from GridGenerator.geography import place_sites, plan_route
from GridGenerator.model import Bus, BusType, Grid, Line, Route, Site, SiteRole

from GridGenerator.grid_profile import (
    GridProfile,
    ProfileValidationError,
    TransformerConfig,
    VoltageLevelConfig,
    _distribute_bus_counts,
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
    plan_radial_feeders,
)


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

    return slack


def _plan_level_routes(
    edges: Iterable[tuple[Bus, Bus]],
    cfg: VoltageLevelConfig,
    rng: random.Random,
    sites: dict[int, Site],
    routes: dict[int, Route],
    alternatives: Counter[tuple[int, int]],
) -> list[tuple[Bus, Bus, Route]]:
    """Прокладывает трассы уровня и намечает параллельные цепи резерва."""
    planned = []
    for start, end in edges:
        pair = min(start.site_id, end.site_id), max(start.site_id, end.site_id)
        route = plan_route(
            len(routes) + 1, sites[start.site_id], sites[end.site_id], cfg.line_length_km,
            rng, alternative=alternatives[pair],
        )
        routes[route.route_id] = route
        alternatives[pair] += 1
        planned.append((start, end, route))

    fraction = cfg.parallel_line_fraction
    if fraction > 0 and planned:
        n_parallel = max(1, round(fraction * len(planned)))
        supply = {SiteRole.SOURCE, SiteRole.SUBSTATION}

        def reserve_priority(connection: tuple[Bus, Bus, Route]) -> tuple[bool, float, float]:
            start, end, route = connection
            roles = sites[start.site_id].roles | sites[end.site_id].roles
            return bool(roles & supply), start.p_load + end.p_load, route.length_km

        planned.extend(sorted(planned, key=reserve_priority, reverse=True)[:n_parallel])
    return planned


def _plan_physical_sites(
    level_buses: Dict[float, List[Bus]],
    transformers: List[TransformerConfig],
    rng: random.Random,
) -> dict[tuple[float, float], list[tuple[Bus, Bus, int]]]:
    """Согласует площадки разных пар уровней до выбора конкретных шин.

    Метки площадок образуют общий порядок. Пара с меньшим числом
    площадок занимает начало этого порядка; это позволяет ей использовать
    шины уже общих площадок без слияния различных площадок другой пары.
    """
    plans = []
    site_counts = Counter()
    for index, cfg in enumerate(transformers):
        selected, sites = cfg._physical_counts(
            len(level_buses[cfg.from_kv]), len(level_buses[cfg.to_kv]), radial=False
        )
        plans.append((index, cfg, selected, sites))
        for voltage in (cfg.from_kv, cfg.to_kv):
            site_counts[voltage] = max(site_counts[voltage], sites)

    capacities = {voltage: [1] * size for voltage, size in site_counts.items()}
    for index, cfg, selected, sites in sorted(plans, key=lambda plan: plan[3]):
        high = capacities[cfg.from_kv]
        max_units = cfg.units_per_site or selected
        available = sum(min(max_units, size) for size in high[:sites])
        remaining = len(level_buses[cfg.from_kv]) - sum(high)
        required = max(0, selected - available)
        if required > remaining:
            raise ProfileValidationError([(
                f"transformers[{index}].site_count",
                f"Cannot place {selected} selected {cfg.from_kv:g} kV buses at {sites} sites "
                f"while keeping {len(high)} distinct sites for all pairs at this voltage.",
            )])

        for _ in range(required):
            site = min(
                (site for site in range(sites) if high[site] < max_units),
                key=high.__getitem__,
            )
            high[site] += 1

    # Дополнительные шины доступны для связей с count_per_node > 1.
    for voltage, sizes in capacities.items():
        remaining = len(level_buses[voltage]) - sum(sizes)
        for index in range(remaining):
            sizes[index % len(sizes)] += 1

    members = {}
    for voltage, sizes in capacities.items():
        buses = rng.sample(level_buses[voltage], len(level_buses[voltage]))
        start = 0
        groups = []
        for size in sizes:
            groups.append(buses[start:start + size])
            start += size
        members[voltage] = groups

    connections = {}
    for _, cfg, selected, sites in plans:
        high = members[cfg.from_kv][:sites]
        low = members[cfg.to_kv][:sites]
        limit = cfg.units_per_site or selected
        selected_at_site = [1] * sites
        for _ in range(selected - sites):
            site = min(
                (i for i, group in enumerate(high) if selected_at_site[i] < min(limit, len(group))),
                key=selected_at_site.__getitem__,
            )
            selected_at_site[site] += 1

        edges = []
        for hv_group, lv_group, hv_count in zip(high, low, selected_at_site, strict=True):
            if cfg._uses_physical_sites:
                units = cfg.units_per_site or hv_count
                per_bus, remainder = divmod(units, hv_count)
                edges.extend(
                    (hv_bus, lv_group[0], per_bus + (index < remainder))
                    for index, hv_bus in enumerate(hv_group[:hv_count])
                )
            else:
                available = lv_group.copy()
                for hv_bus in hv_group[:hv_count]:
                    if not available:
                        available = lv_group.copy()
                    targets = available[:cfg.count_per_node]
                    del available[:len(targets)]
                    edges.extend((hv_bus, lv_bus, cfg.parallel_count) for lv_bus in targets)
        connections[cfg.from_kv, cfg.to_kv] = edges
    return connections


def _assign_transformer_sites(
    buses: List[Bus],
    transformer_plans: list[tuple[TransformerConfig, list[tuple[Bus, Bus, int]]]],
    profile: GridProfile,
) -> set[int]:
    """Связывает концы будущих аппаратов до размещения площадок."""
    sites = UnionFind(buses)
    for _, connections in transformer_plans:
        for high, low, _ in connections:
            sites.union(high, low)
    for group in sites.to_sets():
        site_id = min(bus.id for bus in group)
        for bus in group:
            bus.site_id = site_id

    transformer_sites = set()
    equipment_by_pair = defaultdict(Counter)
    for cfg, connections in transformer_plans:
        for high, _, units in connections:
            transformer_sites.add(high.site_id)
            equipment_by_pair[cfg.from_kv, cfg.to_kv][high.site_id] += units

    counts_by_voltage = Counter(bus.u_nom for bus in buses)
    errors = []
    for index, cfg in enumerate(profile.transformers):
        if not cfg._uses_physical_sites:
            continue
        actual = equipment_by_pair[cfg.from_kv, cfg.to_kv]
        _, expected_sites = cfg._physical_counts(
            counts_by_voltage[cfg.from_kv], counts_by_voltage[cfg.to_kv], profile.radial_overall
        )
        path = f"transformers[{index}]"
        if len(actual) != expected_sites:
            errors.append((
                f"{path}.site_count",
                f"Transformer pairs merge into {len(actual)} sites, expected {expected_sites}.",
            ))
        if cfg.units_per_site is not None and any(
            units != cfg.units_per_site for units in actual.values()
        ):
            errors.append((
                f"{path}.units_per_site",
                f"Merged sites do not have {cfg.units_per_site} units per site for this pair.",
            ))
    if errors:
        raise ProfileValidationError(errors)
    return transformer_sites


def generate_grid(
    bus_count: int,
    profile: GridProfile,
    *,
    seed: Optional[int] = None,
) -> Grid:
    """Генерирует случайную электрическую сеть.

    Каждый вызов использует собственный генератор случайных чисел.

    Сначала назначает источники и нагрузки, выбирает узлы ввода
    и размещает площадки. Затем строит топологию с учётом расстояний,
    прокладывает физические трассы и рассчитывает параметры цепей.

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
        level_count = level_counts[kv]
        buses = _create_buses_for_level(
            voltage_kv=kv,
            count=level_count,
            start_id=current_id,
        )
        level_buses[kv] = buses
        level_cfg_map[kv] = lv_cfg
        all_buses.extend(buses)
        current_id += level_count

    # Назначаем источники и потребителей до выбора географических связей.
    slack = _pick_slack_bus(
        level_buses,
        slack_kv=profile.slack_voltage_kv,
        slack_v_pu=profile.slack_v_set_pu,
        rng=rng,
    )
    for kv, buses in level_buses.items():
        cfg = level_cfg_map[kv]
        assign_loads(buses, cfg, rng=rng)
        assign_generation(buses, cfg, exclude_ids={slack.id}, rng=rng)

    # Планируем вводы фидеров и взаимное расположение уровней.
    feeder_groups = {}
    planned_connections = {}
    transformer_plans = []
    if not profile.radial_overall and any(cfg._uses_physical_sites for cfg in profile.transformers):
        planned_connections = _plan_physical_sites(level_buses, profile.transformers, rng)
    for cfg in sorted(profile.transformers, key=lambda cfg: (cfg.from_kv, cfg.to_kv), reverse=True):
        hv, lv = cfg.from_kv, cfg.to_kv
        if profile.radial_overall:
            feeders = plan_radial_feeders(level_buses[hv], level_buses[lv], cfg.fraction, rng=rng)
            feeder_groups[lv] = [(root, group) for _, root, group in feeders]
            connections = [(start, root, cfg.units_per_site or 1) for start, root, _ in feeders]
        elif planned_connections:
            connections = planned_connections[hv, lv]
        else:
            pairs = connect_voltage_levels(
                hv_buses=level_buses[hv],
                lv_buses=level_buses[lv],
                fraction=cfg.fraction,
                count_per_node=cfg.count_per_node,
                rng=rng,
            )
            connections = [(start, end, cfg.parallel_count) for start, end in pairs]
        transformer_plans.append((cfg, connections))

    transformer_sites = _assign_transformer_sites(all_buses, transformer_plans, profile)
    sites = place_sites(
        level_buses, level_cfg_map, feeder_groups, transformer_sites, profile.radial_overall, rng,
    )

    # Пары шин выбираются на основе расположения площадок.
    level_edges = []
    for kv, buses in level_buses.items():
        cfg = level_cfg_map[kv]
        edges = []
        for root, group in feeder_groups.get(kv, [(None, buses)]):
            edges.extend(build_level_topology(
                buses=group,
                topology=cfg.topology,
                ring_density=cfg.ring_density,
                rng=rng,
                sites=sites,
                preferred_root=root,
                length_km=cfg.line_length_km,
            ))
        level_edges.append((cfg, edges))

    routes: dict[int, Route] = {}
    alternatives: Counter[tuple[int, int]] = Counter()
    route_plans = [
        (cfg, _plan_level_routes(edges, cfg, rng, sites, routes, alternatives))
        for cfg, edges in level_edges
    ]

    # Параметры цепей рассчитываются после выбора всех трасс.
    all_lines = [
        create_line_from_edge(start, end, cfg, rng=rng, route=route)
        for cfg, connections in route_plans
        for start, end, route in connections
    ]
    for index, line in enumerate(all_lines, start=1):
        line.circuit_id = index

    equipment_ids = count(1)
    for cfg, connections in transformer_plans:
        for start, end, unit_count in connections:
            for _ in range(unit_count):
                line = create_transformer_line(start, end, cfg, rng=rng)
                line.equipment_id = next(equipment_ids)
                line.site_id = start.site_id
                all_lines.append(line)

    return Grid(all_buses, all_lines, sites=sites.values(), routes=routes.values())
