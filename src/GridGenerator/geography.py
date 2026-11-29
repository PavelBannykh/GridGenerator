"""Синтетическое размещение площадок и геометрия трасс."""

from __future__ import annotations

from collections import defaultdict
import math
import random
from typing import TYPE_CHECKING

from GridGenerator.model import Bus, BusType, Route, RouteRole, Site, SiteRole

if TYPE_CHECKING:
    from GridGenerator.grid_profile import VoltageLevelConfig


def place_sites(
    level_buses: dict[float, list[Bus]],
    levels: dict[float, VoltageLevelConfig],
    feeders: dict[float, list[tuple[Bus, list[Bus]]]],
    transformer_sites: set[int],
    radial: bool,
    rng: random.Random,
) -> dict[int, Site]:
    """Размещает центры нагрузки, источники и вводы в километрах."""
    roles = defaultdict(set)
    extents = {}
    for voltage, buses in level_buses.items():
        reach = levels[voltage].line_length_km[1] * 0.43
        for bus in buses:
            site_id = bus.site_id
            extents[site_id] = min(extents.get(site_id, reach), reach)
            if bus.type in (BusType.VD, BusType.PV):
                roles[site_id].add(SiteRole.SOURCE)
            if bus.p_load != 0 or bus.q_load != 0:
                roles[site_id].add(SiteRole.LOAD)
            if site_id in transformer_sites:
                roles[site_id].add(SiteRole.SUBSTATION)

    sites = {}
    for voltage, buses in sorted(level_buses.items(), reverse=True):
        radial_reach = levels[voltage].line_length_km[1] * 0.43
        for root, group in feeders.get(voltage, [(None, buses)]):
            anchor = sites[root.site_id].point_km if root is not None else (0.0, 0.0)
            for bus in group:
                site_id = bus.site_id
                if site_id in sites:
                    continue
                site_roles = roles[site_id] or {SiteRole.TRANSIT}
                reach = radial_reach if radial else extents[site_id]
                if SiteRole.SOURCE in site_roles:
                    distance = reach * rng.uniform(0.62, 1.0)
                elif SiteRole.LOAD in site_roles:
                    distance = reach * rng.uniform(0.13, 0.67)
                else:
                    distance = reach * rng.uniform(0.25, 1.0)
                bearing = rng.uniform(0, math.tau)
                x, y = anchor
                sites[site_id] = Site(
                    site_id, x + math.cos(bearing) * distance, y + math.sin(bearing) * distance,
                    frozenset(site_roles),
                )
    return sites


def plan_route(
    route_id: int, start: Site, end: Site, bounds: tuple[float, float],
    rng: random.Random, *, alternative: int = 0,
    role: RouteRole | None = None, target_length_km: float | None = None,
) -> Route:
    """Прокладывает трассу от одной площадки к другой через точку поворота."""
    first, last = start.point_km, end.point_km
    direct = math.dist(first, last)
    minimum, maximum = bounds
    # Длина полилинии не может быть меньше прямого расстояния. Планировщик
    # штатных профилей оставляет запас для изгиба в пределах диапазона.
    if target_length_km is None:
        length = max(direct, minimum, min(maximum, direct * rng.uniform(1.08, 1.28)))
    else:
        tolerance = 1e-9
        if direct > target_length_km + tolerance:
            raise ValueError(f"Route {route_id} budget is shorter than the distance between sites")
        length = max(direct, target_length_km)
    x0, y0 = first
    x1, y1 = last
    if direct == 0:
        bearing = rng.uniform(0, math.tau)
        bend = x0 + math.cos(bearing) * length / 2, y0 + math.sin(bearing) * length / 2
    else:
        offset = length / 2 * math.sqrt(max(0.0, 1.0 - (direct / length) ** 2))
        # Сторона изгиба привязана к порядку площадок, независимо от
        # направления электрической ветви. Соседние альтернативы расходятся.
        orientation = 1 if start.site_id <= end.site_id else -1
        side = orientation * (-1 if alternative % 2 else 1)
        if offset == 0 and alternative:
            offset = direct * 0.005
        # На эллипсе с фокусами в концах трассы сумма длин двух
        # сегментов постоянна. Несколько трасс различаются и при
        # фиксированном диапазоне профиля.
        layer = alternative // 2
        shift = 0.7 * layer / (layer + 1)
        along = orientation * length / 2 * shift
        across = side * offset * math.sqrt(1 - shift**2)
        ux, uy = (x1 - x0) / direct, (y1 - y0) / direct
        bend = (
            x0 / 2 + x1 / 2 + ux * along - uy * across,
            y0 / 2 + y1 / 2 + uy * along + ux * across,
        )
    return Route(route_id, start.site_id, end.site_id, (first, bend, last), role=role)
