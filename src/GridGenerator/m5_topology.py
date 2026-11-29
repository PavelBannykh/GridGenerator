"""Длинный радиальный ввод M5 и локальная сеть приёмного района."""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Sequence
from dataclasses import replace

from GridGenerator.grid_profile import VoltageLevelConfig
from GridGenerator.model import Bus, RouteRole, Site, SiteRole
from GridGenerator.topology import _transformer_hv_count, build_level_topology

MAIN_TRUNK_MIN_KM = 150.0
MAIN_TRUNK_MAX_KM = 500.0

type RouteSpec = tuple[RouteRole, float | None]


def m5_receiving_count(hv_count: int, fraction: float) -> int:
    """Ограничивает число вводов района половиной шин ВН с округлением."""
    return min(_transformer_hv_count(hv_count, fraction), _transformer_hv_count(hv_count, 0.5))


def select_m5_connections(
    hv_buses: Sequence[Bus],
    lv_buses: Sequence[Bus],
    origin: Bus,
    *,
    fraction: float,
    units_per_pair: int,
    rng: random.Random,
) -> list[tuple[Bus, Bus, None, int]]:
    """Выбирает вводы приёмного района, затем отдельные ранние вводы.

    Первый ввод принадлежит конечной площадке главного хода.
    Каждой выбранной шине 220 кВ соответствует своя площадка
    со своим вводом 110 кВ и заданным числом аппаратов.
    Вводы сверх ёмкости приёмного района обслуживают отдельные
    шины НН на площадках главного хода.
    """
    count = _transformer_hv_count(len(hv_buses), fraction)
    if count > len(lv_buses):
        raise ValueError("M5 needs one 110 kV inlet bus per selected 220 kV bus.")
    district_count = m5_receiving_count(len(hv_buses), fraction)
    receiving = rng.sample([bus for bus in hv_buses if bus is not origin], district_count)
    inlets = rng.sample(lv_buses, district_count)
    auxiliary_count = count - district_count
    if auxiliary_count:
        receiving_set = set(receiving)
        inlet_set = set(inlets)
        receiving.extend(rng.sample([bus for bus in hv_buses if bus not in receiving_set], auxiliary_count))
        unused = [bus for bus in lv_buses if bus not in inlet_set]
        unused.sort(key=lambda bus: (bus.p_load, bus.q_load, bus.id))
        inlets.extend(unused[:auxiliary_count])
    return [(high, low, None, units_per_pair) for high, low in zip(receiving, inlets, strict=True)]


def _trunk_segment_lengths(
    segment_count: int,
    bounds: tuple[float, float],
    rng: random.Random,
) -> list[float]:
    """Распределяет допустимый общий бюджет в пределах длины каждого пролёта."""
    lower, upper = bounds
    minimum = max(MAIN_TRUNK_MIN_KM, segment_count * lower)
    maximum = min(MAIN_TRUNK_MAX_KM, segment_count * upper)
    if minimum > maximum:
        raise ValueError(
            f"M5 needs a {MAIN_TRUNK_MIN_KM:g}–{MAIN_TRUNK_MAX_KM:g} km main trunk; "
            f"{segment_count} segments with bounds {lower:g}–{upper:g} km cannot realize it."
        )

    remaining = rng.uniform(minimum, maximum)
    lengths = []
    for remaining_segments in range(segment_count - 1, 0, -1):
        length = rng.uniform(
            max(lower, remaining - remaining_segments * upper),
            min(upper, remaining - remaining_segments * lower),
        )
        lengths.append(length)
        remaining -= length
    lengths.append(remaining)
    return lengths


def _locate(
    sites: dict[int, Site],
    bus: Bus,
    x_km: float,
    y_km: float,
    *roles: SiteRole,
) -> None:
    current = sites[bus._require_site_id()]
    sites[bus._require_site_id()] = replace(current, x_km=x_km, y_km=y_km, roles=current.roles.union(roles))


def plan_m5(
    hv_buses: Sequence[Bus],
    lv_buses: Sequence[Bus],
    sites: dict[int, Site],
    *,
    origin: Bus,
    receiving: Sequence[Bus],
    hv_cfg: VoltageLevelConfig,
    lv_cfg: VoltageLevelConfig,
    rng: random.Random,
) -> tuple[dict[int, Site], list[tuple[Bus, Bus]], list[tuple[Bus, Bus]], dict[tuple[Bus, Bus], RouteSpec]]:
    """Размещает главный ход и район, доступный только через его конец.

    Сокращённая схема с двумя шинами 220 кВ имеет один пролёт главного
    хода и одну приёмную площадку без ответвлений.
    """
    sites = sites.copy()
    terminal, *spur_sites = receiving
    receiving_set = set(receiving)
    intermediate = [bus for bus in hv_buses if bus is not origin and bus not in receiving_set]
    rng.shuffle(intermediate)
    main = [origin, *intermediate, terminal]
    trunk_edges = list(itertools.pairwise(main))
    lengths = _trunk_segment_lengths(len(trunk_edges), hv_cfg.line_length_km, rng)

    compass = rng.uniform(0, math.tau)
    _locate(sites, origin, 0.0, 0.0, SiteRole.SUPPORT, SiteRole.SUBSTATION)
    x, y = 0.0, 0.0
    for bus, length in zip(main[1:], lengths, strict=True):
        bearing = compass + rng.uniform(-0.10, 0.10)
        x += length * math.cos(bearing)
        y += length * math.sin(bearing)
        _locate(sites, bus, x, y)
    _locate(sites, terminal, x, y, SiteRole.TERMINAL, SiteRole.SUBSTATION)

    route_specs: dict[tuple[Bus, Bus], RouteSpec] = {
        pair: (RouteRole.BACKBONE, length) for pair, length in zip(trunk_edges, lengths, strict=True)
    }
    district_edges: list[tuple[Bus, Bus]] = []
    if spur_sites:
        # Радиус позволяет соединить вводы нижним уровнем. Группы дают
        # максимум три коротких пути, отходящих от приёмной площадки.
        radius = lv_cfg.line_length_km[1] * 0.55
        angle_step = math.tau / len(spur_sites)
        for index, bus in enumerate(spur_sites):
            angle = compass + (index + 0.5) * angle_step
            _locate(sites, bus, x + radius * math.cos(angle), y + radius * math.sin(angle))

        branch_count = min(3, len(spur_sites))
        offset = 0
        for branch in range(branch_count):
            size = (len(spur_sites) + branch_count - branch - 1) // branch_count
            chain = [terminal, *spur_sites[offset : offset + size]]
            district_edges.extend(itertools.pairwise(chain))
            offset += size
        route_specs.update((pair, (RouteRole.BRANCH, None)) for pair in district_edges)

    receiving_ids = {bus.site_id for bus in receiving}
    district_radius = 0.38 * lv_cfg.line_length_km[1]
    for bus in lv_buses:
        if bus.site_id not in receiving_ids:
            angle = rng.uniform(0, math.tau)
            radius = district_radius * rng.uniform(0.15, 1.0)
            _locate(sites, bus, x + radius * math.cos(angle), y + radius * math.sin(angle))

    terminal_lv = next(bus for bus in lv_buses if bus.site_id == terminal.site_id)
    lv_edges = build_level_topology(
        list(lv_buses),
        lv_cfg.topology,
        lv_cfg.ring_density,
        rng=rng,
        sites=sites,
        preferred_root=terminal_lv,
        length_km=lv_cfg.line_length_km,
    )
    route_specs.update((pair, (RouteRole.LOCAL, None)) for pair in lv_edges)
    return sites, trunk_edges + district_edges, lv_edges, route_specs
