"""AC power flow for a generated grid, without modifying its source data."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

from GridGenerator.model import Grid, Line

if TYPE_CHECKING:
    import pandapower as pp
    from GridGenerator.pandapower_converter import ConversionMap


class PowerFlowError(RuntimeError):
    """A power flow could not produce a complete, converged result."""


@dataclass(frozen=True)
class PowerFlowSettings:
    power_scale: float = 1.0
    enforce_q_limits: bool = False

    def __post_init__(self):
        if not math.isfinite(self.power_scale) or self.power_scale <= 0:
            raise ValueError("Коэффициент нагрузки и генерации должен быть больше нуля и конечным.")


@dataclass(frozen=True)
class BranchPowerFlow:
    # Both terminal powers are positive INTO the branch, as in pandapower.
    p_start: float
    q_start: float
    p_end: float
    q_end: float
    i_start: float
    i_end: float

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

    def branch(self, line: Line) -> BranchPowerFlow:
        """Return terminals in the original branch orientation, including shunts."""
        index = self.mapping.line_to_pp[line]
        if line.is_transformer:
            row = self.net.res_trafo.loc[index]
            start, end = ("hv", "lv") if line.start_bus.u_nom >= line.end_bus.u_nom else ("lv", "hv")
        else:
            row = self.net.res_line.loc[index]
            start, end = "from", "to"
        p_start, q_start = float(row[f"p_{start}_mw"]), float(row[f"q_{start}_mvar"])
        p_end, q_end = float(row[f"p_{end}_mw"]), float(row[f"q_{end}_mvar"])
        u_start = float(self.net.res_bus.at[self.mapping.bus_to_pp[line.start_bus], "vm_pu"]) * line.start_bus.u_nom
        u_end = float(self.net.res_bus.at[self.mapping.bus_to_pp[line.end_bus], "vm_pu"]) * line.end_bus.u_nom
        if line.is_transformer:
            # The converter models this shunt as a separate element. Include
            # it in the original branch's start terminal and branch losses.
            p_start += line.g * u_start**2
            q_start += line.b * u_start**2
        return BranchPowerFlow(
            p_start, q_start, p_end, q_end,
            math.hypot(p_start, q_start) / (math.sqrt(3) * u_start),
            math.hypot(p_end, q_end) / (math.sqrt(3) * u_end),
        )


def solve_power_flow(grid: Grid, settings: PowerFlowSettings) -> PowerFlowResult:
    """Convert a fresh network, apply explicit scaling and solve with Newton–Raphson."""
    try:
        import pandapower as pp
        from GridGenerator.pandapower_converter import grid_to_pandapower
    except ImportError as error:
        raise PowerFlowError(
            "Не удалось загрузить pandapower. Установите зависимости GUI:\n"
            '.venv/Scripts/python.exe -m pip install -e ".[gui]"\n\n'
            f"Подробности: {error}"
        ) from error

    net, mapping = grid_to_pandapower(grid)
    for table, columns in (
        (net.load, ["p_mw", "q_mvar"]),
        (net.sgen, ["p_mw", "q_mvar"]),
        (net.gen, ["p_mw", "min_q_mvar", "max_q_mvar"]),
    ):
        table.loc[:, columns] = table.loc[:, columns] * settings.power_scale
    try:
        pp.runpp(net, algorithm="nr", max_iteration=100, tolerance_mva=1e-8,
                 enforce_q_lims=settings.enforce_q_limits, numba=False,
                 lightsim2grid=False)
    except pp.LoadflowNotConverged as error:
        raise PowerFlowError(
            "Расчёт режима не сошёлся за 100 итераций.\n"
            "Попробуйте уменьшить коэффициент нагрузки и генерации (например, до 0.1) "
            "или создать сеть с другим профилем/seed. Исходная сеть не изменена."
        ) from error
    if not net.converged:
        raise PowerFlowError("Pandapower не подтвердил сходимость расчёта.")
    for table, columns in (
        (net.res_bus, ["vm_pu", "va_degree", "p_mw", "q_mvar"]),
        (net.res_line, ["p_from_mw", "q_from_mvar", "p_to_mw", "q_to_mvar"]),
        (net.res_trafo, ["p_hv_mw", "q_hv_mvar", "p_lv_mw", "q_lv_mvar"]),
    ):
        if not all(math.isfinite(value) for value in table[columns].to_numpy().flat):
            raise PowerFlowError("Получены неполные результаты. Проверьте связность и параметры сети.")
    if (net.res_bus.vm_pu <= 0).any():
        raise PowerFlowError("Получены недопустимые значения напряжения.")
    return PowerFlowResult(net, mapping, settings)
