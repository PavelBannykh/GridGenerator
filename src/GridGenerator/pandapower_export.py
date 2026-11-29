"""Экспорт электрической сети в собственный формат JSON библиотеки pandapower."""

from __future__ import annotations

from pathlib import Path

from GridGenerator._export_file import atomic_export, export_destination
from GridGenerator.model import Grid
from GridGenerator.optional_dependencies import import_optional


def export_grid_pandapower(grid: Grid, filename: str | Path) -> Path:
    """Сохраняет исходную сеть для чтения через ``pandapower.from_json``.

    Преобразуется новая копия сети, поэтому уставки расчёта и его результаты
    не влияют на экспорт. При ошибке преобразования или записи прежний файл сохраняется.
    """
    destination = export_destination(
        filename,
        ".json",
        "Для экспорта pandapower выберите файл с расширением .json.",
    )
    pp = import_optional("pandapower", "pandapower")
    from GridGenerator.pandapower_converter import grid_to_pandapower

    net, _ = grid_to_pandapower(grid)
    with atomic_export(destination) as temporary:
        pp.to_json(net, str(temporary))
    return destination
