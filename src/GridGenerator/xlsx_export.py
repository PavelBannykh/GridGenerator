"""Export the original grid parameters as two numeric Excel tables."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from GridGenerator._export_file import atomic_export, export_destination
from GridGenerator.grid_tables import BRANCH_COLUMNS, BUS_COLUMNS, branch_values, bus_values
from GridGenerator.model import Grid
from GridGenerator.optional_dependencies import import_optional


def export_grid_xlsx(grid: Grid, filename: str | Path) -> Path:
    """Save buses and branches, preserving order, parallel circuits and values.

    This exports the source model, independently of any power-flow calculation.
    Display formats do not round the stored values. An existing destination is
    replaced only after the complete workbook has been written successfully.
    """
    destination = export_destination(filename, ".xlsx", "Выберите файл с расширением .xlsx.")
    openpyxl = import_optional("openpyxl", "gui")
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo
    from openpyxl.writer.excel import ExcelWriter

    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    workbook.properties.creator = "GridGenerator"
    workbook.properties.title = "Параметры электрической сети"
    workbook.properties.description = "Исходные параметры узлов и ветвей, до масштабирования и расчёта режима."

    def add_sheet(name, table_name, columns, rows, freeze):
        sheet = workbook.create_sheet(name)
        sheet.append([column.header for column in columns])
        for row in rows:
            sheet.append(row)
        sheet.freeze_panes = freeze
        sheet.sheet_view.showGridLines = False
        sheet.sheet_view.zoomScale = 90
        sheet.row_dimensions[1].height = 30
        for index, column in enumerate(columns, 1):
            letter = get_column_letter(index)
            sheet.column_dimensions[letter].width = max(16, len(column.header) + 3)
            cell = sheet.cell(1, index)
            cell.font = Font(name="Arial", size=10, color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="243746")
            cell.alignment = Alignment(horizontal="center", vertical="center")
            for cells in sheet.iter_rows(min_row=2, min_col=index, max_col=index):
                cell = cells[0]
                cell.font = Font(name="Arial", size=10)
                cell.number_format = column.excel_format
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

    add_sheet("Узлы", "Buses", BUS_COLUMNS, (bus_values(bus) for bus in grid.bus_list), "B2")
    add_sheet(
        "Ветви",
        "Branches",
        BRANCH_COLUMNS,
        (branch_values(number, line) for number, line in enumerate(grid.line_list, 1)),
        "D2",
    )
    workbook["Ветви"].column_dimensions["D"].width = 22

    with atomic_export(destination) as temporary:
        try:
            # Workbook.save manages the archive only on success. Own its handle on Windows.
            workbook.properties.modified = datetime.now(UTC).replace(tzinfo=None)
            with ZipFile(temporary, "w", ZIP_DEFLATED) as archive:
                ExcelWriter(workbook, archive).write_data()
        finally:
            workbook.close()
    return destination
