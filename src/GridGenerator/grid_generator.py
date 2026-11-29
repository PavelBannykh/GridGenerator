"""Головной модуль генератора случайных электрических сетей.

Содержит основную функцию :func:`generate_grid`, которая по числу
узлов и профилю параметров возвращает готовый объект :class:`Grid`.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import replace
from itertools import count
from typing import cast

import networkx as nx
from networkx.utils import UnionFind

from GridGenerator.geography import place_sites, plan_route, space_m3_gateways
from GridGenerator.grid_profile import (
    M4_MAX_BACKBONE_ROUTES,
    GridArchitecture,
    GridProfile,
    ProfileValidationError,
    Topology,
    TransformerConfig,
    VoltageLevelConfig,
    _transformer_hv_count,
)
from GridGenerator.m1_topology import plan_m1
from GridGenerator.m5_topology import m5_receiving_count, plan_m5, select_m5_connections
from GridGenerator.model import (
    Bus,
    BusType,
    Grid,
    Route,
    RouteRole,
    Site,
    SiteRole,
    create_three_winding_transformer,
)
from GridGenerator.operating_scenarios import apply_nominal_scenario
from GridGenerator.parameters import (
    assign_generation,
    assign_loads,
    choose_transformer_passport,
    create_line_from_edge,
    create_transformer_line,
)
from GridGenerator.reactive import plan_reactive_devices
from GridGenerator.topology import (
    build_level_topology,
    connect_voltage_levels,
    plan_radial_feeders,
)

type _TransformerConnection = tuple[Bus, Bus, Bus | None, int]


def _create_buses_for_level(
    voltage_kv: float,
    count: int,
    start_id: int,
) -> list[Bus]:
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
    buses: list[Bus] = []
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
    level_buses: dict[float, list[Bus]],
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
    route_specs: dict[tuple[Bus, Bus], tuple[RouteRole, float | None]],
) -> list[tuple[Bus, Bus, Route]]:
    """Прокладывает трассы уровня и намечает параллельные цепи резерва."""
    planned = []
    for start, end in edges:
        pair = (
            min(start._require_site_id(), end._require_site_id()),
            max(start._require_site_id(), end._require_site_id()),
        )
        role, target = route_specs.get((start, end), (None, None))
        route = plan_route(
            len(routes) + 1,
            sites[start._require_site_id()],
            sites[end._require_site_id()],
            cfg.line_length_km,
            rng,
            alternative=alternatives[pair],
            role=role,
            target_length_km=target,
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
            roles = sites[start._require_site_id()].roles | sites[end._require_site_id()].roles
            return bool(roles & supply), start.p_load + end.p_load, route.length_km

        planned.extend(sorted(planned, key=reserve_priority, reverse=True)[:n_parallel])
    return planned


def _plan_physical_sites(
    level_buses: dict[float, list[Bus]],
    transformers: list[TransformerConfig],
    rng: random.Random,
) -> dict[tuple[float, float], list[_TransformerConnection]]:
    """Согласует площадки разных пар уровней до выбора конкретных шин.

    Метки площадок образуют общий порядок. Пара с меньшим числом
    площадок занимает начало этого порядка; это позволяет ей использовать
    шины уже общих площадок без слияния различных площадок другой пары.
    """
    plans = []
    site_counts: Counter[float] = Counter()
    for index, cfg in enumerate(transformers):
        terminal_levels: tuple[float, ...] = (cfg.from_kv, cfg.to_kv)
        if cfg.third_kv is not None:
            terminal_levels += (cfg.third_kv,)
        lv_count = min(len(level_buses[voltage]) for voltage in terminal_levels[1:])
        selected, sites = cfg._physical_counts(len(level_buses[cfg.from_kv]), lv_count, radial=False)
        plans.append((index, cfg, selected, sites))
        for voltage in terminal_levels:
            site_counts[voltage] = max(site_counts[voltage], sites)

    capacities = {voltage: [1] * size for voltage, size in site_counts.items()}
    for index, cfg, selected, sites in sorted(plans, key=lambda plan: plan[3]):
        high = capacities[cfg.from_kv]
        max_units = cfg.units_per_site or selected
        available = sum(min(max_units, size) for size in high[:sites])
        remaining = len(level_buses[cfg.from_kv]) - sum(high)
        required = max(0, selected - available)
        if required > remaining:
            raise ProfileValidationError(
                [
                    (
                        f"transformers[{index}].site_count",
                        f"Cannot place {selected} selected {cfg.from_kv:g} kV buses at {sites} sites "
                        f"while keeping {len(high)} distinct sites for all pairs at this voltage.",
                    )
                ]
            )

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
            groups.append(buses[start : start + size])
            start += size
        members[voltage] = groups

    connections = {}
    for _, cfg, selected, sites in plans:
        high_groups = members[cfg.from_kv][:sites]
        low = members[cfg.to_kv][:sites]
        limit = cfg.units_per_site or selected
        selected_at_site = [1] * sites
        for _ in range(selected - sites):
            site = min(
                (i for i, group in enumerate(high_groups) if selected_at_site[i] < min(limit, len(group))),
                key=selected_at_site.__getitem__,
            )
            selected_at_site[site] += 1

        third = members[cfg.third_kv][:sites] if cfg.third_kv is not None else [None] * sites
        edges: list[_TransformerConnection] = []
        for hv_group, lv_group, third_group, hv_count in zip(high_groups, low, third, selected_at_site, strict=True):
            if cfg._uses_physical_sites:
                units = cfg.units_per_site or hv_count
                per_bus, remainder = divmod(units, hv_count)
                edges.extend(
                    (hv_bus, lv_group[0], third_group[0] if third_group else None, per_bus + (index < remainder))
                    for index, hv_bus in enumerate(hv_group[:hv_count])
                )
            elif third_group is not None:
                edges.extend(
                    (hv_bus, lv_group[0], third_group[0], cfg.parallel_count) for hv_bus in hv_group[:hv_count]
                )
            else:
                available_buses = lv_group.copy()
                for hv_bus in hv_group[:hv_count]:
                    if not available_buses:
                        available_buses = lv_group.copy()
                    targets = available_buses[: cfg.count_per_node]
                    del available_buses[: len(targets)]
                    edges.extend((hv_bus, lv_bus, None, cfg.parallel_count) for lv_bus in targets)
        connections[cfg.from_kv, cfg.to_kv] = edges
    return connections


def _assign_transformer_sites(
    buses: list[Bus],
    transformer_plans: list[tuple[TransformerConfig, list[_TransformerConnection]]],
    profile: GridProfile,
) -> set[int]:
    """Связывает концы будущих аппаратов до размещения площадок."""
    sites = UnionFind(buses)
    for _, connections in transformer_plans:
        for high, low, third, _ in connections:
            if third is None:
                sites.union(high, low)
            else:
                sites.union(high, low, third)
    for group in sites.to_sets():
        site_id = min(bus.id for bus in group)
        for bus in group:
            bus.site_id = site_id

    transformer_sites: set[int] = set()
    equipment_by_pair: defaultdict[tuple[float, float], Counter[int]] = defaultdict(Counter)
    for cfg, connections in transformer_plans:
        for high, _, _, units in connections:
            transformer_sites.add(high._require_site_id())
            equipment_by_pair[cfg.from_kv, cfg.to_kv][high._require_site_id()] += units

    counts_by_voltage = Counter(bus.u_nom for bus in buses)
    errors = []
    for index, cfg in enumerate(profile.transformers):
        if not cfg._uses_physical_sites:
            continue
        actual = equipment_by_pair[cfg.from_kv, cfg.to_kv]
        lv_count = counts_by_voltage[cfg.to_kv]
        if cfg.third_kv is not None:
            lv_count = min(lv_count, counts_by_voltage[cfg.third_kv])
        _, expected_sites = cfg._physical_counts(counts_by_voltage[cfg.from_kv], lv_count, profile.radial_overall)
        path = f"transformers[{index}]"
        if len(actual) != expected_sites:
            errors.append(
                (
                    f"{path}.site_count",
                    f"Transformer pairs merge into {len(actual)} sites, expected {expected_sites}.",
                )
            )
        if cfg.units_per_site is not None and any(units != cfg.units_per_site for units in actual.values()):
            errors.append(
                (
                    f"{path}.units_per_site",
                    f"Merged sites do not have {cfg.units_per_site} units per site for this pair.",
                )
            )
    if errors:
        raise ProfileValidationError(errors)
    return transformer_sites


def generate_grid(
    bus_count: int,
    profile: GridProfile,
    *,
    seed: int | None = None,
) -> Grid:
    """Генерирует случайную электрическую сеть.

    Каждый вызов использует собственный генератор случайных чисел.

    Сначала назначает источники и нагрузки, выбирает узлы ввода
    и размещает площадки. Затем строит топологию с учётом расстояний,
    прокладывает физические трассы и рассчитывает параметры цепей.

    Args:
        bus_count: Число внешних шин сети (>= 2 на уровень).
            Полный трёхобмоточный аппарат добавляет внутреннюю шину звезды.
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
    level_counts = profile._bus_counts(bus_count)

    # 2. Создание узлов
    level_buses: dict[float, list[Bus]] = {}
    all_buses: list[Bus] = []
    current_id = 1

    level_cfg_map: dict[float, VoltageLevelConfig] = {}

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
    is_m1 = profile.architecture == GridArchitecture.M1_URBAN_RING
    is_m5 = profile.architecture == GridArchitecture.M5_LONG_RADIAL
    regional_backbone = (
        {
            GridArchitecture.M2_REGIONAL_RING: 220,
            GridArchitecture.M3_INTERREGIONAL_RING: 500,
        }.get(profile.architecture)
        if profile.architecture is not None
        else None
    )
    separate_inlets = False
    if is_m5:
        hv_count = level_counts[220]
        fraction = profile.transformers[0].fraction
        separate_inlets = _transformer_hv_count(hv_count, fraction) > m5_receiving_count(hv_count, fraction)

    slack = _pick_slack_bus(
        level_buses,
        slack_kv=profile.slack_voltage_kv,
        slack_v_pu=profile.slack_v_set_pu,
        rng=rng,
    )
    for kv, buses in level_buses.items():
        if separate_inlets and kv == 110:
            continue
        cfg = level_cfg_map[kv]
        assign_loads(buses, cfg, rng=rng)
        assign_generation(buses, cfg, exclude_ids={slack.id}, rng=rng)

    # Планируем вводы фидеров и взаимное расположение уровней.
    feeder_groups = {}
    planned_connections = {}
    receiving = []
    auxiliary_inlets = set()
    transformer_plans: list[tuple[TransformerConfig, list[_TransformerConnection]]] = []
    if (
        not profile.radial_overall
        and not is_m5
        and any(cfg._uses_physical_sites or cfg.third_kv is not None for cfg in profile.transformers)
    ):
        planned_connections = _plan_physical_sites(level_buses, profile.transformers, rng)
    for transformer in sorted(
        profile.transformers, key=lambda transformer: (transformer.from_kv, transformer.to_kv), reverse=True
    ):
        hv, lv = transformer.from_kv, transformer.to_kv
        connections: list[_TransformerConnection]
        if is_m5:
            connections = list(
                select_m5_connections(
                    level_buses[hv],
                    level_buses[lv],
                    slack,
                    fraction=transformer.fraction,
                    units_per_pair=transformer.units_per_site or transformer.parallel_count,
                    rng=rng,
                )
            )
            district_count = m5_receiving_count(len(level_buses[hv]), transformer.fraction)
            receiving = [start for start, _, _, _ in connections[:district_count]]
            auxiliary_inlets = {end for _, end, _, _ in connections[district_count:]}
        elif profile.radial_overall:
            feeders = plan_radial_feeders(level_buses[hv], level_buses[lv], transformer.fraction, rng=rng)
            feeder_groups[lv] = [(root, group) for _, root, group in feeders]
            connections = [(start, root, None, transformer.units_per_site or 1) for start, root, _ in feeders]
        elif planned_connections:
            connections = planned_connections[hv, lv]
        else:
            pairs = connect_voltage_levels(
                hv_buses=level_buses[hv],
                lv_buses=level_buses[lv],
                fraction=transformer.fraction,
                count_per_node=transformer.count_per_node,
                rng=rng,
            )
            connections = [(start, end, None, transformer.parallel_count) for start, end in pairs]
        transformer_plans.append((transformer, connections))

    district_lv = [bus for bus in level_buses[110] if bus not in auxiliary_inlets] if is_m5 else []
    if auxiliary_inlets:
        # Нагрузка и генерация относятся только к приёмному району.
        # Вводы 110 кВ вдоль главного хода остаются без нагрузки.
        cfg = level_cfg_map[110]
        assign_loads(district_lv, cfg, rng=rng)
        assign_generation(district_lv, cfg, exclude_ids={slack.id}, rng=rng)

    transformer_sites = _assign_transformer_sites(all_buses, transformer_plans, profile)
    gateway_sites = None
    reach_factors = None
    if profile.architecture == GridArchitecture.M3_INTERREGIONAL_RING:
        gateway_sites = {bus._require_site_id() for bus in level_buses[500]}
        reach_factors = {bus._require_site_id(): 1.0 if bus.site_id in gateway_sites else 2.07 for bus in all_buses}
    sites = place_sites(
        level_buses,
        level_cfg_map,
        feeder_groups,
        transformer_sites,
        profile.radial_overall,
        rng,
        reach_factors=reach_factors,
    )
    if gateway_sites is not None:
        space_m3_gateways(
            sites,
            gateway_sites,
            level_cfg_map[500].line_length_km[0],
            level_cfg_map[220].line_length_km[1],
        )

    # Пары шин выбираются на основе расположения площадок.
    planned_edges: dict[float, list[tuple[Bus, Bus]]] = {}
    route_specs: dict[tuple[Bus, Bus], tuple[RouteRole, float | None]] = {}
    if is_m5:
        sites, hv_edges, lv_edges, route_specs = plan_m5(
            level_buses[220],
            district_lv,
            sites,
            origin=slack,
            receiving=receiving,
            hv_cfg=level_cfg_map[220],
            lv_cfg=level_cfg_map[110],
            rng=rng,
        )
        planned_edges = {220: hv_edges, 110: lv_edges}
    elif is_m1:
        feeds = {end for _, connections in transformer_plans for _, end, _, _ in connections}
        planned_edges[110], route_specs = plan_m1(level_buses[110], sites, feeds, level_cfg_map[110], rng)

    level_edges = []
    for kv, buses in level_buses.items():
        cfg = level_cfg_map[kv]
        m4_backbone = profile.architecture == GridArchitecture.M4_EHV_INTERCONNECT and kv == 750
        ring_density = cfg.ring_density
        if regional_backbone == 220 and kv == regional_backbone:
            ring_density = min(ring_density, 1 / len(buses))
        if m4_backbone:
            base_routes = len(buses) - 1
            if cfg.topology == Topology.RING and len(buses) > 2:
                base_routes += 1
            chord_budget = M4_MAX_BACKBONE_ROUTES - base_routes
            ring_density = min(ring_density, chord_budget / len(buses))
        edges = planned_edges.get(kv)
        if edges is None:
            edges = []
            for root, group in feeder_groups.get(kv, [(None, buses)]):
                edges.extend(
                    build_level_topology(
                        buses=group,
                        topology=cfg.topology,
                        ring_density=ring_density,
                        rng=rng,
                        sites=sites,
                        preferred_root=root,
                        length_km=cfg.line_length_km,
                    )
                )
        if is_m1 and kv == 220:
            route_specs.update((edge, (RouteRole.SUPPLY, None)) for edge in edges)
        if m4_backbone:
            route_specs.update((edge, (RouteRole.BACKBONE, None)) for edge in edges)
        if kv == regional_backbone:
            route_specs.update((edge, (RouteRole.BACKBONE, None)) for edge in edges)
        level_edges.append((cfg, edges))

    if regional_backbone is not None:
        # Ищем радиальные хвосты в полном графе с путями через трансформаторы.
        route_graph: nx.Graph[Bus] = nx.Graph()
        route_graph.add_edges_from(edge for _, edges in level_edges for edge in edges)
        for _, connections in transformer_plans:
            for start, end, third, _ in connections:
                route_graph.add_edge(start, end)
                if third is not None:
                    route_graph.add_edge(start, third)
        tails = {frozenset(edge) for edge in cast(Iterator[tuple[Bus, Bus]], nx.bridges(route_graph))}
        for cfg, edges in level_edges:
            if cfg.voltage_kv == regional_backbone:
                continue
            for edge in edges:
                role = RouteRole.BRANCH if frozenset(edge) in tails else RouteRole.LOCAL
                route_specs[edge] = role, None

    routes: dict[int, Route] = {}
    alternatives: Counter[tuple[int, int]] = Counter()
    route_plans = [
        (cfg, _plan_level_routes(edges, cfg, rng, sites, routes, alternatives, route_specs))
        for cfg, edges in level_edges
    ]

    # Параметры цепей рассчитываются после выбора всех трасс.
    all_lines = []
    for cfg, route_connections in route_plans:
        for start, end, route in route_connections:
            # Путь 110 кВ у площадки трансформации несёт переток после отключения.
            regional_bypass = (
                regional_backbone == 220
                and cfg.voltage_kv == 110
                and route.role is RouteRole.LOCAL
                and any(SiteRole.SUBSTATION in sites[bus._require_site_id()].roles for bus in (start, end))
            )
            urban_backbone = is_m1 and cfg.voltage_kv == 110 and route.role is RouteRole.BACKBONE
            all_lines.append(
                create_line_from_edge(
                    start,
                    end,
                    cfg,
                    rng=rng,
                    route=route,
                    min_ampacity_ka=0.390 if regional_bypass or urban_backbone else None,
                )
            )
    for index, line in enumerate(all_lines, start=1):
        line.circuit_id = index

    equipment_ids = count(1)
    for transformer, connections in transformer_plans:
        for start, end, third, unit_count in connections:
            for _ in range(unit_count):
                equipment_id = next(equipment_ids)
                if third is None:
                    line = create_transformer_line(start, end, transformer, rng=rng)
                    line.equipment_id = equipment_id
                    line.site_id = start.site_id
                    all_lines.append(line)
                else:
                    passport = choose_transformer_passport(transformer, rng)
                    assert passport is not None
                    apparatus = create_three_winding_transformer(
                        start,
                        end,
                        third,
                        passport,
                        star_bus_id=len(all_buses) + 1,
                        equipment_id=equipment_id,
                    )
                    all_buses.append(apparatus.star_bus)
                    all_lines.extend(apparatus.branches)

    scenario = None
    reactive_plan = None
    contingency_protection = None
    if profile.operating_scenario is not None:
        scenario = apply_nominal_scenario(
            profile.operating_scenario,
            all_buses,
            all_lines,
            slack,
            profile._power_scale,
        )
        reactive_plan = plan_reactive_devices(
            all_buses,
            all_lines,
            slack,
            radial_transfer=is_m5,
            urban_supply=is_m1,
        )
        boundary_role = SiteRole.SUPPLY if is_m1 else SiteRole.SUPPORT if is_m5 else SiteRole.INTERTIE
        site = sites[slack._require_site_id()]
        sites[slack._require_site_id()] = replace(site, roles=site.roles | {boundary_role, SiteRole.SOURCE})
        protected: set[tuple[str, int]] = set()
        if is_m1 or regional_backbone is not None or profile.architecture == GridArchitecture.M4_EHV_INTERCONNECT:
            for line in all_lines:
                if line.is_transformer:
                    assert line.equipment_id is not None
                    protected.add(("equipment", line.equipment_id))
                elif line.route_id is not None and routes[line.route_id].role in (RouteRole.BACKBONE, RouteRole.SUPPLY):
                    assert line.circuit_id is not None
                    protected.add(("circuit", line.circuit_id))
        contingency_protection = frozenset(protected)
    return Grid(
        all_buses,
        all_lines,
        sites=sites.values(),
        routes=routes.values(),
        operating_scenario=scenario,
        reactive_plan=reactive_plan,
        contingency_protection=contingency_protection,
    )
