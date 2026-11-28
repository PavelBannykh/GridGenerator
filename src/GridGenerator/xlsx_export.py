"""Export the original grid parameters as two numeric Excel tables."""

from __future__ import annotations

from pathlib import Path
from tempfile import NamedTemporaryFile

from GridGenerator.model import Grid


def export_grid_xlsx(grid: Grid, filename: str | Path) -> Path:
    """Save buses and branches, preserving order, parallel circuits and values.

    This exports the source model, independently of any power-flow calculation.
    Display formats do not round the stored values. An existing destination is
    replaced only after the complete workbook has been written successfully.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
        from openpyxl.worksheet.table import Table, TableStyleInfo
    except ImportError as error:
        raise ImportError(
            "Для экспорта XLSX установите зависимости GUI:\n"
            '.venv/Scripts/python.exe -m pip install -e ".[gui]"'
        ) from error

    destination = Path(filename)
    if destination.suffix.lower() != ".xlsx":
        raise ValueError("Выберите файл с расширением .xlsx.")
    workbook = Workbook()
    workbook.remove(workbook.active)
    workbook.properties.creator = "GridGenerator"
    workbook.properties.title = "Параметры электрической сети"
    workbook.properties.description = "Исходные параметры узлов и ветвей, до масштабирования и расчёта режима."

    def add_sheet(name, table_name, headers, rows, formats, freeze):
        sheet = workbook.create_sheet(name)
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
        sheet.freeze_panes = freeze
        sheet.sheet_view.showGridLines = False
        sheet.sheet_view.zoomScale = 90
        sheet.row_dimensions[1].height = 30
        for column, (header, number_format) in enumerate(zip(headers, formats), 1):
            letter = get_column_letter(column)
            sheet.column_dimensions[letter].width = max(16, len(header) + 3)
            cell = sheet.cell(1, column)
            cell.font = Font(name="Arial", size=10, color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="243746")
            cell.alignment = Alignment(horizontal="center", vertical="center")
            for cells in sheet.iter_rows(min_row=2, min_col=column, max_col=column):
                cell = cells[0]
                cell.font = Font(name="Arial", size=10)
                cell.number_format = number_format
                cell.alignment = Alignment(
                    horizontal="left" if isinstance(cell.value, str) else "right",
                    vertical="center",
                )
        if sheet.max_row > 1:
            table = Table(displayName=table_name, ref=sheet.dimensions)
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
            sheet.add_table(table)
        else:
            sheet.auto_filter.ref = sheet.dimensions
        sheet.print_title_rows = "1:1"

    add_sheet("Узлы", "Buses", (
        "№ узла", "Тип", "Uном, кВ", "Pнагр, МВт", "Qнагр, Мвар",
        "Pген, МВт", "Qген, Мвар", "Qmin, Мвар", "Qmax, Мвар", "Uуст, кВ", "Gш, См", "Bш, См",
    ), (
        (bus.id, bus.type.name, bus.u_nom, bus.p_load, bus.q_load, bus.p_gen, bus.q_gen,
         bus.q_min, bus.q_max, bus.v_inst, bus.g_sh, bus.b_sh)
        for bus in grid.bus_list
    ), ("0", "General", *("0.000",) * 8, "0.000000E+00", "0.000000E+00"), "B2")
    add_sheet("Ветви", "Branches", (
        "№ ветви", "Узел начала", "Узел конца", "Тип", "R, Ом", "X, Ом", "G, См", "B, См", "kt",
    ), (
        (number, line.start_bus.id, line.end_bus.id, "Трансформатор" if line.is_transformer else "Линия",
         line.r, line.x, line.g, line.b, line.kt)
        for number, line in enumerate(grid.line_list, 1)
    ), ("0", "0", "0", "General", "0.000000", "0.000000", "0.000000E+00", "0.000000E+00", "0.000000000"), "D2")
    workbook["Ветви"].column_dimensions["D"].width = 22

    temporary = None
    try:
        with NamedTemporaryFile(prefix=".grid_export_", suffix=".xlsx", dir=destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
        workbook.save(temporary)
        temporary.replace(destination)
    finally:
        workbook.close()
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination
