"""Operating-limit checks independent of the AC solver and redispatch."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from GridGenerator.model import Grid, Line
    from GridGenerator.power_flow import PowerFlowResult


LIMIT_TOLERANCE = 1e-7
DEFAULT_VOLTAGE_PU = (0.90, 1.10)


@dataclass(frozen=True, slots=True)
class OperatingViolation:
    """One measurable reason why the solved operating point is inadmissible."""

    code: str
    element_type: str
    element_id: int | str | None
    value: float | None
    limit: float | None
    unit: str
    bound: str | None = None


@dataclass(frozen=True, slots=True)
class PowerBalance:
    """Network-wide active power balance in MW."""

    supply_mw: float
    served_load_mw: float
    series_losses_mw: float
    shunt_mw: float

    @property
    def residual_mw(self) -> float:
        return self.supply_mw - self.served_load_mw - self.series_losses_mw - self.shunt_mw


def _outside(value: float, bounds: tuple[float, float], tolerance: float = LIMIT_TOLERANCE):
    lower, upper = bounds
    if value < lower - tolerance:
        return lower, "lower"
    if value > upper + tolerance:
        return upper, "upper"
    return None


def _branch_identity(line: Line) -> tuple[str, int | str]:
    ends = f"{line.start_bus.id}-{line.end_bus.id}"
    if not line.is_transformer:
        return "circuit", line.circuit_id if line.circuit_id is not None else ends
    equipment = line.equipment_id if line.equipment_id is not None else ends
    if line.winding_index is not None:
        return "winding", f"{equipment}/{('HV', 'MV', 'LV')[line.winding_index]}"
    return "transformer", equipment


def check_operating_point(
    grid: Grid,
    result: PowerFlowResult,
    energized: set[int],
) -> tuple[PowerBalance, tuple[OperatingViolation, ...]]:
    net, mapping, settings = result.net, result.mapping, result.settings
    scenario = grid.operating_scenario
    violations: list[OperatingViolation] = []

    def check(code, element_type, element_id, value, bounds, unit):
        if edge := _outside(value, bounds):
            limit, bound = edge
            violations.append(OperatingViolation(code, element_type, element_id, value, limit, unit, bound))

    voltage_bounds = DEFAULT_VOLTAGE_PU
    if scenario is not None:
        voltage_bounds = scenario.contingency_voltage_pu if settings.contingency else scenario.voltage_pu
    for index in sorted(energized.intersection(mapping.pp_to_bus)):
        check(
            "voltage_limit",
            "bus",
            mapping.pp_to_bus[index].id,
            float(net.res_bus.at[index, "vm_pu"]),
            voltage_bounds,
            "pu",
        )

    if scenario is not None:
        bus_indices = {bus.id: index for bus, index in mapping.bus_to_pp.items()}
        for station in scenario.generators:
            index = bus_indices[station.bus_id]
            p_mw, q_mvar = (
                sum(
                    float(net[f"res_{table}"].loc[net[table]["bus"] == index, column].sum())
                    for table in ("gen", "sgen")
                )
                for column in ("p_mw", "q_mvar")
            )
            scale = settings.generation_multiplier
            check(
                "station_p_limit",
                "station",
                station.bus_id,
                p_mw,
                (station.p_min_mw * scale, station.p_max_mw * scale),
                "MW",
            )
            check(
                "station_q_limit",
                "station",
                station.bus_id,
                q_mvar,
                (station.q_min_mvar * scale, station.q_max_mvar * scale),
                "Mvar",
            )

        requested_mw = float((net.load.p_mw * net.load.scaling).sum())
        external_ids = net.ext_grid.index[net.ext_grid.bus == bus_indices[scenario.boundary_bus_id]]
        for code, column, ratios, unit in (
            ("external_p_limit", "p_mw", scenario.external_p_ratio, "MW"),
            ("external_q_limit", "q_mvar", scenario.external_q_ratio, "Mvar"),
        ):
            check(
                code,
                "boundary",
                scenario.boundary_bus_id,
                float(net.res_ext_grid.loc[external_ids, column].sum()),
                (ratios[0] * requested_mw, ratios[1] * requested_mw),
                unit,
            )
    else:
        for index, station in net.gen.iterrows():
            if station.in_service and station.bus in energized:
                check(
                    "station_q_limit",
                    "station",
                    mapping.pp_to_bus[station.bus].id,
                    float(net.res_gen.at[index, "q_mvar"]),
                    (station.min_q_mvar, station.max_q_mvar),
                    "Mvar",
                )

    for line, index in mapping.line_to_pp.items():
        if line.is_transformer:
            if not net.trafo.at[index, "in_service"] or any(
                mapping.bus_to_pp[bus] not in energized for bus in (line.start_bus, line.end_bus)
            ):
                continue
        else:
            sections = net.line.loc[list(mapping.line_to_pp_sections.get(line, (index,)))]
            if not (sections.in_service & sections.from_bus.isin(energized) & sections.to_bus.isin(energized)).any():
                continue
        element_type, element_id = _branch_identity(line)
        loading = result.branch(line).loading_percent
        if loading is None:
            violations.append(OperatingViolation("unknown_passport", element_type, element_id, None, None, "%"))
        elif loading > 100 + LIMIT_TOLERANCE:
            violations.append(
                OperatingViolation("loading_limit", element_type, element_id, loading, 100.0, "%", "upper")
            )

    for index, load in net.load.iterrows():
        served = load.in_service and load.bus in energized
        bus_id = mapping.pp_to_bus[load.bus].id
        for column, unit in (("p_mw", "MW"), ("q_mvar", "Mvar")):
            expected = float(load[column] * load.scaling)
            actual = float(net.res_load.at[index, column]) if served else 0.0
            if (unserved := abs(expected - actual)) > LIMIT_TOLERANCE:
                violations.append(OperatingViolation("unserved_load", "bus", bus_id, unserved, 0.0, unit, "upper"))

    balance = PowerBalance(
        supply_mw=sum(float(net[f"res_{table}"].p_mw.sum()) for table in ("ext_grid", "gen", "sgen")),
        served_load_mw=float(net.res_load.p_mw.sum()),
        series_losses_mw=float(net.res_line.pl_mw.sum() + net.res_trafo.pl_mw.sum()),
        shunt_mw=float(net.res_shunt.p_mw.sum()),
    )
    tolerance = max(1e-6, abs(balance.supply_mw) * 1e-9)
    if abs(balance.residual_mw) > tolerance:
        violations.append(
            OperatingViolation(
                "active_power_balance",
                "network",
                None,
                balance.residual_mw,
                tolerance,
                "MW",
                "absolute",
            )
        )
    return balance, tuple(violations)
