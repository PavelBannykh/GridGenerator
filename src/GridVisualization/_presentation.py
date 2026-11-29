"""Format physical and solved data for the desktop tables without accessing Tk."""

import math

from GridGenerator.grid_tables import branch_identity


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


def bus_result_rows(result):
    for bus, index in result.mapping.bus_to_pp.items():
        row = result.net.res_bus.loc[index]
        voltage = (
            (f"{row.vm_pu * bus.u_nom:.5f}", f"{row.vm_pu:.6f}", f"{row.va_degree:.4f}")
            if math.isfinite(row.vm_pu)
            else ("—", "—", "—")
        )
        yield bus.id, f"{bus.u_nom:g}", *voltage, f"{row.p_mw:.5f}", f"{row.q_mvar:.5f}"


def branch_result_row(number, line, branch):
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


def source_result_rows(result):
    net = result.net
    for elements, values, label in (
        (net.ext_grid, net.res_ext_grid, "Балансирующий"),
        (net.gen, net.res_gen, "Генератор PV"),
        (net.sgen, net.res_sgen, "Генератор PQ"),
    ):
        for index, element in elements.iterrows():
            row = values.loc[index]
            yield result.mapping.pp_to_bus[int(element.bus)].id, label, f"{row.p_mw:.5f}", f"{row.q_mvar:.5f}"


def violation_rows(violations):
    for violation in violations:
        element = _OPERATING_ELEMENTS[violation.element_type]
        if violation.element_id is not None:
            element += f" {violation.element_id}"
        yield (
            _OPERATING_LABELS[violation.code],
            element,
            f"{violation.value:.5g}" if violation.value is not None else "—",
            f"{_OPERATING_BOUNDS.get(violation.bound, '')}{violation.limit:.5g}"
            if violation.limit is not None
            else "—",
            _OPERATING_UNITS[violation.unit],
        )


def power_flow_summary(result, p_loss, q_loss):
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


def grid_summary(grid):
    transformers = sum(line.is_transformer for line in grid.line_list)
    return (
        f"Узлов: {len(grid.bus_list)}   •   Ветвей: {len(grid.line_list)}   •   "
        f"Трансформаторов: {transformers}\n"
        f"Нагрузка: {sum(bus.p_load for bus in grid.bus_list):.2f} МВт   •   "
        f"Заданная генерация: {sum(bus.p_gen for bus in grid.bus_list):.2f} МВт"
    )
