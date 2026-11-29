"""Bounded AC supervision of reactor steps, capacitor steps and regulating windings."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from pandapower import pandapowerNet

    from GridGenerator.dispatch import DispatchResult
    from GridGenerator.model import Grid
    from GridGenerator.pandapower_converter import ConversionMap
    from GridGenerator.power_flow import PowerFlowSettings


_MAX_ATTEMPTS = 16
_VOLTAGE_STEP = 0.005
_GENERATOR_VOLTAGE = (0.98, 1.03)
_BOUNDARY_VOLTAGE = (0.99, 1.03)


@dataclass(frozen=True, slots=True)
class ReactiveControlResult:
    reactor_steps: tuple[tuple[int, int], ...]
    tap_positions: tuple[tuple[int, int], ...]
    generator_voltage_pu: tuple[tuple[int, float], ...]
    attempts: int
    capacitor_steps: tuple[tuple[int, int], ...] = ()
    boundary_voltage_pu: float | None = None


def _bounded(value, lower, upper):
    return max(lower, min(upper, value))


def _move(value: float) -> int:
    """Round a useful physical step, including fractional violations near a limit."""
    return (max(1, round(value)) if value > 0 else min(-1, round(value))) if value else 0


def read_reactive_controls(
    net: pandapowerNet,
    mapping: ConversionMap,
    *,
    attempts: int,
) -> ReactiveControlResult:
    """Read physical settings from the selected solved or fixed-position network."""

    def recorded_steps(registry):
        return tuple(
            (bus, int(net.shunt.at[i, "step"]) if net.shunt.at[i, "in_service"] else 0) for bus, i in registry.items()
        )

    positions = []
    for equipment_id, group in mapping.tap_changer_to_pp.items():
        if group and isfinite(net.trafo.at[group[0], "tap_pos"]):
            positions.append((equipment_id, int(net.trafo.at[group[0], "tap_pos"])))
    active_boundaries = net.ext_grid.loc[net.ext_grid.in_service, "vm_pu"]
    return ReactiveControlResult(
        recorded_steps(mapping.reactor_to_pp),
        tuple(positions),
        tuple((mapping.pp_to_bus[row.bus].id, float(row.vm_pu)) for _, row in net.gen.iterrows() if row.in_service),
        attempts,
        recorded_steps(mapping.capacitor_to_pp),
        float(active_boundaries.iloc[0]) if len(active_boundaries) == 1 else None,
    )


def solve_with_reactive_controls(
    net: pandapowerNet,
    mapping: ConversionMap,
    grid: Grid,
    settings: PowerFlowSettings,
    solve_candidate: Callable[[pandapowerNet], tuple[pandapowerNet, DispatchResult | None]],
) -> tuple[pandapowerNet, DispatchResult | None, ReactiveControlResult]:
    """Retain the best evaluated setting with a fixed maximum number of AC trials."""
    from pandapower.topology import unsupplied_buses

    from GridGenerator.power_flow import PowerFlowNonConvergenceError, PowerFlowResult
    from GridGenerator.power_flow_checks import check_operating_point

    plan, scenario = grid.reactive_plan, grid.operating_scenario
    supplied = set(net.bus.index[net.bus.in_service]) - unsupplied_buses(net)
    supplied_model_buses = sorted(supplied.intersection(mapping.pp_to_bus))
    indices = {bus.id: index for bus, index in mapping.bus_to_pp.items()}
    boundary_bus = indices[scenario.boundary_bus_id]
    boundary = net.ext_grid.index[(net.ext_grid.bus == boundary_bus) & net.ext_grid.in_service]
    boundary_index = boundary[0] if len(boundary) == 1 else None
    load_mw = float((net.load.p_mw * net.load.scaling).sum())
    q_target = load_mw * scenario.target_external_q_ratio
    q_lower, q_upper = (ratio * load_mw for ratio in scenario.external_q_ratio)
    voltage_lower, voltage_upper = scenario.contingency_voltage_pu if settings.contingency else scenario.voltage_pu

    shunts = {}
    for sign, banks, registry in (
        (1, plan.reactors, mapping.reactor_to_pp),
        (-1, plan.capacitors, mapping.capacitor_to_pp),
    ):
        for bank in banks:
            index = registry[bank.bus_id]
            bus = indices[bank.bus_id]
            if net.shunt.at[index, "in_service"] and bus in supplied:
                shunts[index] = bank, bus, sign

    taps = defaultdict(list)
    for tap in plan.tap_changers:
        for index in mapping.tap_changer_to_pp[tap.equipment_id]:
            row = net.trafo.loc[index]
            if row.in_service and {row.hv_bus, row.lv_bus} <= supplied:
                taps[row.hv_bus, row.lv_bus].append((tap, index))
    genes = {index: int(row.bus) for index, row in net.gen.iterrows() if row.in_service and row.bus in supplied}

    def state(candidate):
        return (
            tuple(candidate.shunt.at[i, "step"] for i in shunts),
            tuple(candidate.trafo.at[i, "tap_pos"] for group in taps.values() for _, i in group),
            tuple(candidate.gen.at[i, "vm_pu"] for i in genes),
            tuple(candidate.ext_grid.loc[boundary, "vm_pu"]),
        )

    def boundary_q(candidate):
        return float(candidate.res_ext_grid.loc[boundary, "q_mvar"].sum())

    def score(candidate, dispatch):
        result = PowerFlowResult(candidate, mapping, settings, dispatch=dispatch)
        _, violations = check_operating_point(grid, result, supplied)
        # A physical violation always outranks aesthetic voltage and exchange objectives.
        relevant = [v for v in violations if v.code not in ("unknown_passport", "unserved_load")]
        scale = {"pu": 0.02, "%": 10.0, "MW": max(1.0, 0.1 * load_mw), "Mvar": max(1.0, 0.2 * load_mw)}
        penalties = [
            abs(v.value - v.limit) / scale[v.unit] for v in relevant if v.value is not None and v.limit is not None
        ]
        voltage = candidate.res_bus.loc[supplied_model_buses, "vm_pu"]
        deviation = float((voltage - 1.0).abs().mean()) if len(voltage) else 0.0
        q_error = abs(boundary_q(candidate) - q_target) / max(10.0, load_mw)
        return max(penalties, default=0.0), sum(penalties), q_error + deviation

    def adjust_steps(trial, i, delta):
        bank, _, _ = shunts[i]
        current = int(trial.shunt.at[i, "step"])
        trial.shunt.at[i, "step"] = _bounded(current + delta, 0, bank.max_steps)

    def proposals(solved, mode):
        trial = deepcopy(solved)
        voltages = solved.res_bus.vm_pu
        q = boundary_q(solved)
        q_gap = q_target - q
        local_values = voltages.loc[supplied_model_buses]
        low = min(local_values, default=1.0) < voltage_lower
        high = max(local_values, default=1.0) > voltage_upper

        # A bank on the stiff boundary trades Q directly without changing remote voltage.
        if mode in ("boundary", "regional"):
            for index, (bank, bus, sign) in shunts.items():
                if bus == boundary_bus and sign == 1:
                    gain = bank.step_mvar * voltages[bus] ** 2
                    adjust_steps(trial, index, round(q_gap / gain))
                    q_gap -= (trial.shunt.at[index, "step"] - solved.shunt.at[index, "step"]) * gain

        if mode in ("regional", "voltage", "taps", "taps_one"):
            for (hv, lv), group in taps.items():
                vm = voltages[lv]
                if mode == "taps_one":
                    delta = int(low and vm < voltage_upper - 0.02) - int(high and vm > voltage_lower + 0.02)
                elif mode == "voltage" or vm < voltage_lower + 0.015 or vm > voltage_upper - 0.015:
                    delta = _bounded(round((1.0 - vm) / (group[0][0].step_percent / 100)), -3, 3)
                else:
                    delta = 0
                if delta:
                    for tap, index in group:
                        current = int(trial.trafo.at[index, "tap_pos"])
                        signed_delta = delta if tap.side == "lv" else -delta
                        position = _bounded(current + signed_delta, tap.min_position, tap.max_position)
                        trial.trafo.at[index, "tap_pos"] = position

        if mode in ("regional", "voltage", "shunts"):
            for index, (_, bus, sign) in shunts.items():
                if bus == boundary_bus:
                    continue
                vm = voltages[bus]
                # Keep some local support headroom just before the formal voltage band.
                if vm < voltage_lower + 0.018 or vm > voltage_upper - 0.018:
                    delta = _move((vm - 1) * 30) * sign
                    adjust_steps(trial, index, delta)

        if mode in ("regional", "voltage", "source"):
            if boundary_index is not None and (low or high):
                direction = int(low) - int(high)
                current = float(trial.ext_grid.at[boundary_index, "vm_pu"])
                trial.ext_grid.at[boundary_index, "vm_pu"] = _bounded(
                    current + direction * _VOLTAGE_STEP,
                    *_BOUNDARY_VOLTAGE,
                )
        if mode == "regional" and (q < q_lower or q > q_upper) and abs(q_gap) > 1.0:
            # Distribute the remaining exchange correction only among useful directions.
            for index, (bank, bus, sign) in sorted(
                shunts.items(),
                key=lambda item: abs(voltages[item[1][1]] - 1),
            ):
                if bus == boundary_bus:
                    continue
                if (q_gap > 0 and voltages[bus] < 0.98) or (q_gap < 0 and voltages[bus] > 1.02):
                    continue
                gain = sign * bank.step_mvar * voltages[bus] ** 2
                delta = _bounded(round(q_gap / gain), -2, 2)
                before = trial.shunt.at[index, "step"]
                adjust_steps(trial, index, delta)
                q_gap -= (trial.shunt.at[index, "step"] - before) * gain
            if abs(q_gap) > 0.025 * max(load_mw, 10.0):
                direction = 1 if q_gap < 0 else -1
                for index, bus in genes.items():
                    if (direction > 0 and voltages[bus] > 1.02) or (direction < 0 and voltages[bus] < 0.98):
                        continue
                    current = float(trial.gen.at[index, "vm_pu"])
                    trial.gen.at[index, "vm_pu"] = _bounded(
                        current + direction * _VOLTAGE_STEP,
                        *_GENERATOR_VOLTAGE,
                    )
        if mode == "single_shunt":
            direction = 1 if max(local_values, default=1.0) - 1 > 1 - min(local_values, default=1.0) else -1
            if not (low or high):
                direction = 1 if q_gap > 0 else -1
            for index, (bank, bus, sign) in sorted(
                shunts.items(),
                key=lambda item: -direction * voltages[item[1][1]],
            ):
                if bus == boundary_bus:
                    continue
                before = trial.shunt.at[index, "step"]
                adjust_steps(trial, index, direction * sign)
                if trial.shunt.at[index, "step"] != before:
                    break
        return trial

    net, dispatch = solve_candidate(net)
    best, best_dispatch, best_score = net, dispatch, score(net, dispatch)
    attempts = 1
    visited = {state(net)}
    while attempts < _MAX_ATTEMPTS:
        improved = False
        for mode in ("boundary", "taps_one", "regional", "voltage", "single_shunt", "taps", "source", "shunts"):
            if attempts >= _MAX_ATTEMPTS:
                break
            # One boundary exchange adjustment is enough once the solution meets its limits.
            if mode != "boundary" and best_score[0] == 0:
                break
            trial = proposals(best, mode)
            signature = state(trial)
            if signature in visited:
                continue
            visited.add(signature)
            attempts += 1
            try:
                candidate, candidate_dispatch = solve_candidate(trial)
            except PowerFlowNonConvergenceError:
                continue
            candidate_score = score(candidate, candidate_dispatch)
            if candidate_score < best_score:
                best, best_dispatch, best_score = candidate, candidate_dispatch, candidate_score
                improved = True
                break
        if not improved:
            break

    return best, best_dispatch, read_reactive_controls(best, mapping, attempts=attempts)
