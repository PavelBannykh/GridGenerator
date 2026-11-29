"""Shared physical-grid columns for display and workbook export."""

from dataclasses import dataclass

from GridGenerator.model import Bus, Line


@dataclass(frozen=True, slots=True)
class Column:
    header: str
    excel_format: str
    gui_format: str | None = ""
    gui_header: str | None = None


BUS_COLUMNS = (
    Column("№ узла", "0", gui_header="№"),
    Column("Тип", "General"),
    Column("Uном, кВ", "0.000", "g"),
    Column("Pнагр, МВт", "0.000", ".3f"),
    Column("Qнагр, Мвар", "0.000", ".3f"),
    Column("Pген, МВт", "0.000", ".3f"),
    Column("Qген, Мвар", "0.000", ".3f"),
    Column("Qmin, Мвар", "0.000", None),
    Column("Qmax, Мвар", "0.000", None),
    Column("Uуст, кВ", "0.000", ".3f"),
    Column("Gш, См", "0.000000E+00", None),
    Column("Bш, См", "0.000000E+00", None),
)

BRANCH_COLUMNS = (
    Column("№ ветви", "0", gui_header="№"),
    Column("Узел начала", "0", gui_header="Начало"),
    Column("Узел конца", "0", gui_header="Конец"),
    Column("Тип", "General"),
    Column("R, Ом", "0.000000", ".5g"),
    Column("X, Ом", "0.000000", ".5g"),
    Column("G, См", "0.000000E+00", ".5g"),
    Column("B, См", "0.000000E+00", ".5g"),
    Column("kt", "0.000000000", ".6g"),
)


def bus_values(bus: Bus) -> tuple:
    return (
        bus.id,
        bus.type.name,
        bus.u_nom,
        bus.p_load,
        bus.q_load,
        bus.p_gen,
        bus.q_gen,
        bus.q_min,
        bus.q_max,
        bus.v_inst,
        bus.g_sh,
        bus.b_sh,
    )


def branch_identity(number: int, line: Line) -> tuple:
    kind = "Трансформатор" if line.is_transformer else "Линия"
    return number, line.start_bus.id, line.end_bus.id, kind


def branch_values(number: int, line: Line) -> tuple:
    return *branch_identity(number, line), line.r, line.x, line.g, line.b, line.kt


def gui_headers(columns: tuple[Column, ...]) -> tuple[str, ...]:
    return tuple(column.gui_header or column.header for column in columns if column.gui_format is not None)


def gui_values(columns: tuple[Column, ...], values: tuple) -> tuple:
    return tuple(
        format(value, column.gui_format) if column.gui_format else value
        for column, value in zip(columns, values, strict=True)
        if column.gui_format is not None
    )
