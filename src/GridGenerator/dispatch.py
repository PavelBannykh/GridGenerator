"""Schedule local active power against boundary exchange and solved AC losses."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pandapower import pandapowerNet

    from GridGenerator.operating_scenarios import OperatingScenario
    from GridGenerator.pandapower_converter import ConversionMap

_MAX_AC_SOLVES = 16


@dataclass(frozen=True)
class DispatchResult:
    external_p_target_mw: float
    external_p_mw: float
    local_p_mw: float
    requested_load_mw: float
    ac_solves: int
    target_reached: bool
    active_limit_reached: bool


@dataclass(frozen=True)
class _Station:
    index: int
    preferred: float
    minimum: float
    maximum: float


def _schedule(net: pandapowerNet, stations: tuple[_Station, ...], total_mw: float) -> None:
    """Move available stations from their preferred setpoints in proportion to headroom."""
    preferred = math.fsum(station.preferred for station in stations)
    delta = total_mw - preferred
    bounds = [station.maximum if delta >= 0 else station.minimum for station in stations]
    headroom = math.fsum(bound - station.preferred for station, bound in zip(stations, bounds))
    fraction = min(1.0, max(0.0, delta / headroom)) if headroom else 0.0
    for station, bound in zip(stations, bounds):
        value = station.preferred + fraction * (bound - station.preferred)
        net.gen.at[station.index, "p_mw"] = min(station.maximum, max(station.minimum, value))


def solve_dispatch(
    net: pandapowerNet,
    mapping: ConversionMap,
    scenario: OperatingScenario,
    run_ac: Callable[[pandapowerNet], None],
    *,
    generation_scale: float = 1.0,
    dispatch_enabled: bool = True,
    nonconvergence_error: type[Exception] | tuple[type[Exception], ...] = (),
) -> tuple[pandapowerNet, DispatchResult]:
    """Solve a fresh converted network; further attempts use copies of the last solution."""
    from pandapower.topology import unsupplied_buses

    bus_indices = {bus.id: index for bus, index in mapping.bus_to_pp.items()}
    gen_at_bus = {row.bus: index for index, row in net.gen.iterrows()}
    supplied = set(net.bus.index[net.bus.in_service]) - unsupplied_buses(net)
    stations = []
    for capability in scenario.generators:
        index = gen_at_bus[bus_indices[capability.bus_id]]
        row = net.gen.loc[index]
        minimum = capability.p_min_mw * generation_scale
        maximum = capability.p_max_mw * generation_scale
        net.gen.at[index, "min_p_mw"] = minimum
        net.gen.at[index, "max_p_mw"] = maximum
        net.gen.at[index, "min_q_mvar"] = capability.q_min_mvar * generation_scale
        net.gen.at[index, "max_q_mvar"] = capability.q_max_mvar * generation_scale
        if row.in_service and row.bus in supplied:
            preferred = min(maximum, max(minimum, float(row.p_mw)))
            stations.append(_Station(index, preferred, minimum, maximum))
    stations = tuple(stations)

    boundary = bus_indices[scenario.boundary_bus_id]
    boundary_rows = net.ext_grid.index[
        (net.ext_grid.bus == boundary) & net.ext_grid.in_service & net.ext_grid.bus.isin(supplied)
    ]
    load_mw = net.load.p_mw * net.load.scaling
    requested_load = float(load_mw.sum())
    active_load = float(load_mw[net.load.in_service & net.load.bus.isin(supplied)].sum())
    target = scenario.target_external_p_ratio * requested_load
    tolerance = max(1e-6, 1e-8 * requested_load)
    minimum = math.fsum(station.minimum for station in stations)
    maximum = math.fsum(station.maximum for station in stations)
    other_gen = net.gen.loc[
        net.gen.in_service & net.gen.bus.isin(supplied) & ~net.gen.index.isin(station.index for station in stations),
        "p_mw",
    ].sum()
    sgen = net.sgen.loc[net.sgen.in_service & net.sgen.bus.isin(supplied)]
    other_gen += (sgen.p_mw * sgen.scaling).sum()
    total = min(maximum, max(minimum, active_load - target - other_gen))
    if dispatch_enabled:
        _schedule(net, stations, total)

    def external_p(candidate: pandapowerNet) -> float:
        return math.fsum(candidate.res_ext_grid.loc[boundary_rows, "p_mw"])

    run_ac(net)
    ac_solves = 1
    external = external_p(net)
    error = external - target
    best_net, best_external = net, external
    best_total = total
    previous = None
    while dispatch_enabled and abs(error) > tolerance and ac_solves < _MAX_AC_SOLVES:
        proposed = total + error
        if previous is not None:
            last_total, last_error = previous
            slope = (error - last_error) / (total - last_total)
            if slope < -0.1:
                proposed = total - error / slope
        proposed = min(maximum, max(minimum, proposed))
        if abs(proposed - total) <= tolerance:
            break

        while True:
            candidate = deepcopy(net)
            _schedule(candidate, stations, proposed)
            ac_solves += 1
            try:
                run_ac(candidate)
                break
            except nonconvergence_error:
                proposed = (total + proposed) / 2
                if abs(proposed - total) <= tolerance or ac_solves >= _MAX_AC_SOLVES:
                    candidate = None
                    break
        if candidate is None:
            break
        previous = total, error
        net, total = candidate, proposed
        external = external_p(net)
        error = external - target
        if abs(error) < abs(best_external - target):
            best_net, best_external, best_total = net, external, total

    achieved = abs(best_external - target) <= tolerance
    exhausted = (
        dispatch_enabled
        and not achieved
        and (
            (best_external > target and maximum - best_total <= tolerance)
            or (best_external < target and best_total - minimum <= tolerance)
        )
    )
    local_p = float(best_net.res_gen.p_mw.sum() + best_net.res_sgen.p_mw.sum())
    return best_net, DispatchResult(
        target,
        best_external,
        local_p,
        requested_load,
        ac_solves,
        achieved,
        exhausted,
    )
