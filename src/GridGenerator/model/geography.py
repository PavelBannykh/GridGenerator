"""Синтетическая физическая география сети в километрах."""

from dataclasses import dataclass
from enum import StrEnum
import math

type PointKM = tuple[float, float]


class SiteRole(StrEnum):
    """Роли площадки, которые могут совмещаться."""

    SOURCE = "source"
    LOAD = "load"
    SUBSTATION = "substation"
    TRANSIT = "transit"


@dataclass(frozen=True, slots=True)
class Site:
    """Физическая площадка с координатами в общей системе сети."""

    site_id: int
    x_km: float
    y_km: float
    roles: frozenset[SiteRole] = frozenset()

    def __post_init__(self) -> None:
        if not (math.isfinite(self.x_km) and math.isfinite(self.y_km)):
            raise ValueError("Site coordinates must be finite")
        object.__setattr__(self, "roles", frozenset(SiteRole(role) for role in self.roles))

    @property
    def point_km(self) -> PointKM:
        return self.x_km, self.y_km


@dataclass(frozen=True, slots=True)
class Route:
    """Упорядоченная полилиния трассы, общая для всех её цепей."""

    route_id: int
    start_site_id: int
    end_site_id: int
    points_km: tuple[PointKM, ...]

    def __post_init__(self) -> None:
        points = tuple((x, y) for x, y in self.points_km)
        if len(points) < 2 or any(not math.isfinite(v) for point in points for v in point):
            raise ValueError("A route needs at least two finite points")
        object.__setattr__(self, "points_km", points)
        length = self.length_km
        if not math.isfinite(length) or length <= 0:
            raise ValueError("Route length must be finite and positive")

    @property
    def length_km(self) -> float:
        return math.fsum(math.dist(a, b) for a, b in zip(self.points_km, self.points_km[1:]))
