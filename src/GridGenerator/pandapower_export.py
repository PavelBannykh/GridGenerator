"""Export generated grids in pandapower's native JSON format."""

from __future__ import annotations

from pathlib import Path

from GridGenerator._export_file import atomic_export, export_destination
from GridGenerator.model import Grid
from GridGenerator.optional_dependencies import import_optional


def export_grid_pandapower(grid: Grid, filename: str | Path) -> Path:
    """Save the source grid for loading with ``pandapower.from_json``.

    Convert a fresh network so export is independent of power-flow settings
    and results. Preserve an existing destination if conversion or writing fails.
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
