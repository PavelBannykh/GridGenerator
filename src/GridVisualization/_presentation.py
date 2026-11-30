"""Подготовка значений и подписей для окна без вызовов Tk."""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

from GridGenerator import get_profile
from GridGenerator.grid_tables import TableValues, branch_identity

if TYPE_CHECKING:
    from GridGenerator.model import Grid, Line
    from GridGenerator.power_flow import BranchPowerFlow, PowerFlowResult
    from GridGenerator.power_flow_checks import OperatingViolation

_PROFILE_TITLES = {
    "M1": "Городское кольцо",
    "M2": "Региональная сеть",
    "M3": "Межрегиональная магистраль",
    "M4": "Межсистемная сеть",
    "M5": "Длинная радиальная сеть",
    "A": "Городская кабельная сеть",
    "B": "Сельская воздушная сеть",
    "C": "Кабельно-воздушная сеть",
    "simple_110": "Учебная сеть",
}

_OPERATING_LABELS = {
    "voltage_limit": "Предел напряжения",
    "station_p_limit": "Предел P станции",
    "station_q_limit": "Предел Q станции",
    "external_p_limit": "Предел обмена P",
    "external_q_limit": "Предел обмена Q",
    "loading_limit": "Перегрузка",
    "unknown_passport": "Нет паспортных данных",
    "unserved_load": "Необслуженная нагрузка",
    "active_power_balance": "Небаланс P",
}
_OPERATING_ELEMENTS = {
    "bus": "шина",
    "station": "станция",
    "boundary": "ввод",
    "circuit": "цепь",
    "transformer": "трансформатор",
    "winding": "обмотка",
    "network": "сеть",
}
_OPERATING_UNITS = {"pu": "о.е.", "MW": "МВт", "Mvar": "Мвар", "%": "%"}
_OPERATING_BOUNDS = {"lower": "≥ ", "upper": "≤ ", "absolute": "± "}


def profile_title(key: str) -> str:
    """Возвращает название профиля для схемы и сообщений в окне."""
    return _PROFILE_TITLES.get(key, key)


def profile_choice_label(key: str) -> str:
    """Добавляет к названию доступные классы напряжения для выбора профиля."""
    voltages = "/".join(f"{level.voltage_kv:g}" for level in get_profile(key).voltage_levels)
    return f"{profile_title(key)} ({voltages.replace('.', ',')} кВ)"


def bus_result_rows(result: PowerFlowResult) -> Iterator[TableValues]:
    """Формирует строки напряжений и мощностей физических узлов."""
    for bus, index in result.mapping.bus_to_pp.items():
        row = result.net.res_bus.loc[index]
        voltage = (
            (f"{row.vm_pu * bus.u_nom:.5f}", f"{row.vm_pu:.6f}", f"{row.va_degree:.4f}")
            if math.isfinite(row.vm_pu)
            else ("—", "—", "—")
        )
        yield bus.id, f"{bus.u_nom:g}", *voltage, f"{row.p_mw:.5f}", f"{row.q_mvar:.5f}"


def branch_result_row(number: int, line: Line, branch: BranchPowerFlow) -> TableValues:
    """Форматирует потоки, токи и потери в исходной ориентации ветви."""
    return (
        *branch_identity(number, line),
        *(
            f"{value:.6g}"
            for value in (
                branch.p_start,
                branch.q_start,
                branch.p_end,
                branch.q_end,
                branch.i_start,
                branch.i_end,
                branch.p_loss,
                branch.q_loss,
            )
        ),
        f"{branch.loading_percent:.6g}" if branch.loading_percent is not None else "—",
    )


def source_result_rows(result: PowerFlowResult) -> Iterator[TableValues]:
    """Группирует выдачу балансирующего источника и генераторов."""
    net = result.net
    for elements, values, label in (
        (net.ext_grid, net.res_ext_grid, "Балансирующий"),
        (net.gen, net.res_gen, "Генератор PV"),
        (net.sgen, net.res_sgen, "Генератор PQ"),
    ):
        for index, element in elements.iterrows():
            row = values.loc[index]
            yield result.mapping.pp_to_bus[int(element.bus)].id, label, f"{row.p_mw:.5f}", f"{row.q_mvar:.5f}"


def violation_rows(violations: Iterable[OperatingViolation]) -> Iterator[TableValues]:
    """Форматирует причины отклонения, измерения и допустимые пределы."""
    for violation in violations:
        element = _OPERATING_ELEMENTS[violation.element_type]
        if violation.element_id is not None:
            element += f" {violation.element_id}"
        yield (
            _OPERATING_LABELS[violation.code],
            element,
            f"{violation.value:.5g}" if violation.value is not None else "—",
            f"{_OPERATING_BOUNDS.get(violation.bound or '', '')}{violation.limit:.5g}"
            if violation.limit is not None
            else "—",
            _OPERATING_UNITS[violation.unit],
        )


def power_flow_summary(result: PowerFlowResult, p_loss: float, q_loss: float) -> tuple[str, str]:
    """Собирает статус и сводку режима для соответствующих полей окна."""
    acceptance = "Режим допустим" if result.admissible else f"Нарушений: {len(result.violations)}"
    voltages = result.physical_bus_voltages_pu
    external = result.net.res_ext_grid
    summary = (
        f"Расчёт сошёлся • {acceptance} • Коэффициент: {result.settings.power_scale:g} • "
        f"Пределы Q: {'включены' if result.settings.enforce_q_limits else 'выключены'}\n"
        f"Напряжение: {voltages.min():.5f}…{voltages.max():.5f} о.е.\n"
        f"Потери в ветвях: ΔP = {p_loss:.5f} МВт; ΔQ = {q_loss:.5f} Мвар\n"
        f"Балансирующий источник: P = {external.p_mw.sum():.5f} МВт; "
        f"Q = {external.q_mvar.sum():.5f} Мвар"
    )
    return acceptance, summary


def grid_summary(grid: Grid) -> str:
    """Сводит число элементов и заданные мощности исходной сети."""
    transformers = sum(line.is_transformer for line in grid.line_list)
    return (
        f"Узлов: {len(grid.bus_list)}   •   Ветвей: {len(grid.line_list)}   •   "
        f"Трансформаторов: {transformers}\n"
        f"Нагрузка: {sum(bus.p_load for bus in grid.bus_list):.2f} МВт   •   "
        f"Заданная генерация: {sum(bus.p_gen for bus in grid.bus_list):.2f} МВт"
    )
