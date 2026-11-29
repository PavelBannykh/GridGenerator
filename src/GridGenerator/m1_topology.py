"""Каркас городского кольца 110 кВ и его радиальные хвосты."""

from __future__ import annotations

import math
from dataclasses import replace
from random import Random

from GridGenerator.grid_profile import Topology, VoltageLevelConfig
from GridGenerator.model import Bus, RouteRole, Site, SiteRole
from GridGenerator.topology import build_level_topology


def plan_m1(
    buses: list[Bus],
    sites: dict[int, Site],
    feeds: set[Bus],
    cfg: VoltageLevelConfig,
    rng: Random,
) -> tuple[list[tuple[Bus, Bus]], dict[tuple[Bus, Bus], tuple[RouteRole, float | None]]]:
    """Оставляет на каркасе вводы и присоединяет часть нагрузки радиально."""
    for bus in feeds:
        site = sites[bus._require_site_id()]
        sites[bus._require_site_id()] = replace(site, roles=site.roles | {SiteRole.SUPPORT})

    feeder_sites = {bus.site_id for bus in feeds}
    # Непитающий хвост должен быть конечной точкой фактической нагрузки.
    tail_candidates = [bus for bus in buses if bus.site_id not in feeder_sites and bus.p_load > 0]
    candidate_set = set(tail_candidates)
    core = [bus for bus in buses if bus not in candidate_set]
    desired = max(3, math.ceil(0.6 * len(buses)), len(core))
    if len(buses) > 3 and tail_candidates:
        desired = min(desired, len(buses) - 1)
    core_count = min(desired, len(buses))
    # Близкие к вводу площадки подходят для компактного каркаса.
    points = {bus: sites[bus._require_site_id()].point_km for bus in buses}
    anchors = [points[bus] for bus in buses if bus in feeds] or [(0.0, 0.0)]
    tail_candidates.sort(key=lambda bus: min(math.dist(points[bus], anchor) for anchor in anchors))
    split = max(0, core_count - len(core))
    core.extend(tail_candidates[:split])
    tails = tail_candidates[split:]

    possible_chords = max(0, len(core) * (len(core) - 1) // 2 - len(core))
    chords = min(2, round(cfg.ring_density * len(core)), possible_chords)
    ring = build_level_topology(
        core,
        Topology.RING,
        chords / len(core),
        rng=rng,
        sites=sites,
        length_km=cfg.line_length_km,
    )
    radial = [(min(core, key=lambda bus: math.dist(points[bus], points[tail])), tail) for tail in tails]
    roles: dict[tuple[Bus, Bus], tuple[RouteRole, float | None]] = {edge: (RouteRole.BACKBONE, None) for edge in ring}
    roles.update((edge, (RouteRole.BRANCH, None)) for edge in radial)
    return ring + radial, roles
