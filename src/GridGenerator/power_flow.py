"""AC power flow for a generated grid, without modifying its source data."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
import math
from typing import TYPE_CHECKING

from GridGenerator.model import Grid, Line
from GridGenerator.power_flow_checks import OperatingViolation, PowerBalance, check_operating_point

if TYPE_CHECKING:
    import pandapower as pp
    from GridGenerator.dispatch import DispatchResult
    from GridGenerator.pandapower_converter import ConversionMap
    from GridGenerator.reactive_control import ReactiveControlResult


class PowerFlowError(RuntimeError):
    """A power flow could not produce a complete, converged result."""


class PowerFlowNonConvergenceError(PowerFlowError):
    """The AC solver exhausted its iteration budget or reported failure."""

    def __init__(self, max_iterations: int, iterations: int | None = None):
        self.max_iterations = max_iterations
        self.iterations = iterations
        detail = f"after {iterations} iterations" if iterations is not None else f"within {max_iterations} iterations"
        super().__init__(f"AC power flow did not converge {detail}.")


class PowerFlowIncompleteResultError(PowerFlowError):
    """Expected rows or numeric fields are missing from a solved table."""

    def __init__(self, table: str, indices: tuple[int, ...] = ()):
        self.table = table
        self.indices = indices
        detail = f" at rows {', '.join(map(str, indices))}" if indices else ""
        super().__init__(f"Incomplete AC power-flow results in {table}{detail}.")


class PowerFlowInvalidVoltageError(PowerFlowError):
    """An energized bus has a nonpositive voltage magnitude."""

    def __init__(self, voltages_pu: tuple[tuple[int, float], ...]):
        self.voltages_pu = voltages_pu
        detail = ", ".join(f"{bus_id} ({voltage:g} pu)" for bus_id, voltage in voltages_pu)
        super().__init__(f"Nonpositive voltage magnitude at buses {detail}.")


@dataclass(frozen=True)
class PowerFlowSettings:
    power_scale: float = 1.0
    enforce_q_limits: bool = False
    max_iterations: int = 100
    dispatch_enabled: bool = True
    contingency: bool = False
    load_scale: float | None = None
    generation_scale: float | None = None
    reactive_control: bool = True

    def __post_init__(self):
        if not math.isfinite(self.power_scale) or self.power_scale <= 0:
            raise ValueError("Power scale must be finite and positive.")
        if type(self.max_iterations) is not int or self.max_iterations <= 0:
            raise ValueError("Maximum iterations must be a positive integer.")
        for name, scale in (("Load", self.load_scale), ("Generation", self.generation_scale)):
            if scale is not None and (not math.isfinite(scale) or scale < 0):
                raise ValueError(f"{name} scale must be finite and nonnegative.")

    @property
    def load_multiplier(self) -> float:
        return self.power_scale if self.load_scale is None else self.load_scale

    @property
    def generation_multiplier(self) -> float:
        return self.power_scale if self.generation_scale is None else self.generation_scale


@dataclass(frozen=True)
class BranchPowerFlow:
    # Both terminal powers are positive INTO the branch, as in pandapower.
    p_start: float
    q_start: float
    p_end: float
    q_end: float
    i_start: float
    i_end: float
    loading_percent: float | None = None

    @property
    def p_loss(self):
        return self.p_start + self.p_end

    @property
    def q_loss(self):
        return self.q_start + self.q_end


@dataclass(frozen=True)
class PowerFlowResult:
    net: pp.pandapowerNet
    mapping: ConversionMap
    settings: PowerFlowSettings
    violations: tuple[OperatingViolation, ...] = ()
    power_balance: PowerBalance | None = None
    dispatch: DispatchResult | None = None
    reactive: ReactiveControlResult | None = None

    @property
    def converged(self) -> bool:
        return bool(self.net.converged)

    @property
    def admissible(self) -> bool:
        return self.converged and not self.violations

    @property
    def iterations(self) -> int | None:
        return _solver_iterations(self.net)

    def transformer_loading_percent(self, equipment_id: int) -> float | None:
        """Return the maximum loading of the apparatus's physical windings."""
        loadings = [self.branch(line).loading_percent for line in self.mapping.transformer_branches(equipment_id)]
        known = [loading for loading in loadings if loading is not None]
        return max(known) if len(known) == len(loadings) else None

    def branch(self, line: Line) -> BranchPowerFlow:
        """Return terminals in the original branch orientation, including shunts."""
        index = self.mapping.line_to_pp[line]
        u_start = float(self.net.res_bus.at[self.mapping.bus_to_pp[line.start_bus], "vm_pu"]) * line.start_bus.u_nom
        u_end = float(self.net.res_bus.at[self.mapping.bus_to_pp[line.end_bus], "vm_pu"]) * line.end_bus.u_nom
        table = self.net.trafo if line.is_transformer else self.net.line
        if not table.at[index, "in_service"] or not (math.isfinite(u_start) and math.isfinite(u_end)):
            rating = line.rated_mva if line.is_transformer else line.ampacity_ka
            return BranchPowerFlow(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 if rating is not None else None)
        if line.is_transformer:
            row = self.net.res_trafo.loc[index]
            start, end = ("hv", "lv") if line.start_bus.u_nom >= line.end_bus.u_nom else ("lv", "hv")
        else:
            row = self.net.res_line.loc[index]
            start, end = "from", "to"
        p_start, q_start = float(row[f"p_{start}_mw"]), float(row[f"q_{start}_mvar"])
        p_end, q_end = float(row[f"p_{end}_mw"]), float(row[f"q_{end}_mvar"])
        if (shunt := self.mapping.line_shunt_to_pp.get(line)) is not None:
            # Include the solved shunt at the original start terminal.
            p_start += float(self.net.res_shunt.at[shunt, "p_mw"])
            q_start += float(self.net.res_shunt.at[shunt, "q_mvar"])
        i_start = math.hypot(p_start, q_start) / (math.sqrt(3) * u_start)
        i_end = math.hypot(p_end, q_end) / (math.sqrt(3) * u_end)
        loading = self._branch_loading(line, index, start, end, i_start, i_end)
        return BranchPowerFlow(p_start, q_start, p_end, q_end, i_start, i_end, loading)

    def _branch_loading(
        self, line: Line, index: int, start: str, end: str, i_start: float, i_end: float,
    ) -> float | None:
        if not line.is_transformer:
            return 100 * max(i_start, i_end) / line.ampacity_ka if line.ampacity_ka is not None else None
        if (rating := line.rated_mva) is None:
            return None

        rated_start = self.net.trafo.at[index, f"vn_{start}_kv"]
        terminal_current_voltage = i_start * rated_start
        if line.winding_index is None:
            rated_end = self.net.trafo.at[index, f"vn_{end}_kv"]
            terminal_current_voltage = max(terminal_current_voltage, i_end * rated_end)
        return 100 * math.sqrt(3) * terminal_current_voltage / rating


def _solver_iterations(net: pp.pandapowerNet) -> int | None:
    report = net.get("_ppc")
    iterations = report.get("iterations") if report is not None else None
    return int(iterations) if iterations is not None else None


def _validate_solved_tables(net: pp.pandapowerNet, energized: set[int], mapping: ConversionMap) -> None:
    def require(table, indices, columns):
        if len(indices) == 0:
            return
        try:
            values = net[table].reindex(indices).loc[:, columns]
            missing = tuple(int(index) for index, *row in values.itertuples(name=None)
                            if not all(math.isfinite(value) for value in row))
        except (KeyError, TypeError) as error:
            raise PowerFlowIncompleteResultError(table) from error
        if missing:
            raise PowerFlowIncompleteResultError(table, missing)

    require("res_bus", sorted(energized), ["vm_pu", "va_degree", "p_mw", "q_mvar"])
    for element, start, end in (("line", "from", "to"), ("trafo", "hv", "lv")):
        table = net[element]
        active = table.in_service & table[f"{start}_bus"].isin(energized) & table[f"{end}_bus"].isin(energized)
        require(f"res_{element}", table.index[active], [
            f"p_{start}_mw", f"q_{start}_mvar", f"p_{end}_mw", f"q_{end}_mvar", "pl_mw",
        ])
    for element in ("ext_grid", "gen", "sgen", "load", "shunt"):
        table = net[element]
        require(f"res_{element}", table.index[table.in_service & table.bus.isin(energized)], ["p_mw", "q_mvar"])

    invalid = tuple((mapping.pp_to_bus[index].id, float(net.res_bus.at[index, "vm_pu"]))
                    for index in sorted(energized) if net.res_bus.at[index, "vm_pu"] <= 0)
    if invalid:
        raise PowerFlowInvalidVoltageError(invalid)


def solve_power_flow(
    grid: Grid,
    settings: PowerFlowSettings,
    *,
    configure_net: Callable[[pp.pandapowerNet, ConversionMap], None] | None = None,
) -> PowerFlowResult:
    """Convert a fresh network, apply explicit scaling and solve with Newton–Raphson."""
    try:
        import pandapower as pp
        from pandapower.topology import unsupplied_buses
        from GridGenerator.pandapower_converter import grid_to_pandapower
    except ImportError as error:
        raise PowerFlowError(
            "Pandapower is required for AC power flow. Install GridGenerator's pandapower extra."
        ) from error

    net, mapping = grid_to_pandapower(grid)
    net.load.loc[:, ["p_mw", "q_mvar"]] *= settings.load_multiplier
    for table, columns in (
        (net.sgen, ["p_mw", "q_mvar"]),
        (net.gen, ["p_mw", "min_q_mvar", "max_q_mvar"]),
    ):
        table.loc[:, columns] = table.loc[:, columns] * settings.generation_multiplier
    if configure_net is not None:
        configure_net(net, mapping)

    def run_ac(candidate):
        try:
            pp.runpp(candidate, algorithm="nr", max_iteration=settings.max_iterations, tolerance_mva=1e-8,
                     enforce_q_lims=settings.enforce_q_limits, numba=False, lightsim2grid=False)
        except pp.LoadflowNotConverged as error:
            raise PowerFlowNonConvergenceError(settings.max_iterations, _solver_iterations(candidate)) from error
        if not candidate.converged:
            raise PowerFlowNonConvergenceError(settings.max_iterations, _solver_iterations(candidate))

    def solve_candidate(candidate):
        if grid.operating_scenario is None:
            run_ac(candidate)
            return candidate, None
        from GridGenerator.dispatch import solve_dispatch

        return solve_dispatch(
            candidate, mapping, grid.operating_scenario, run_ac,
            generation_scale=settings.generation_multiplier,
            dispatch_enabled=settings.dispatch_enabled,
            nonconvergence_error=PowerFlowNonConvergenceError,
        )

    reactive = None
    if grid.reactive_plan is not None and grid.operating_scenario is not None and settings.reactive_control:
        from GridGenerator.reactive_control import solve_with_reactive_controls

        net, dispatch, reactive = solve_with_reactive_controls(net, mapping, grid, settings, solve_candidate)
    else:
        net, dispatch = solve_candidate(net)
        if grid.reactive_plan is not None:
            from GridGenerator.reactive_control import read_reactive_controls

            reactive = read_reactive_controls(net, mapping, attempts=1)
    energized = set(net.bus.index[net.bus.in_service]) - unsupplied_buses(net)
    _validate_solved_tables(net, energized, mapping)
    result = PowerFlowResult(net, mapping, settings, dispatch=dispatch, reactive=reactive)
    balance, violations = check_operating_point(grid, result, energized)
    return replace(result, power_balance=balance, violations=violations)
