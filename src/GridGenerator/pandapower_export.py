"""Export generated grids in pandapower's native JSON format."""

from __future__ import annotations

from pathlib import Path
from tempfile import NamedTemporaryFile

from GridGenerator.model import Grid


def export_grid_pandapower(grid: Grid, filename: str | Path) -> Path:
    """Save the source grid for loading with ``pandapower.from_json``.

    Convert a fresh network so export is independent of power-flow settings
    and results. Preserve an existing destination if conversion or writing fails.
    """
    destination = Path(filename)
    if destination.suffix.lower() != ".json":
        raise ValueError("Для экспорта pandapower выберите файл с расширением .json.")
    try:
        import pandapower as pp
        from GridGenerator.pandapower_converter import grid_to_pandapower
    except ImportError as error:
        raise ImportError(
            "Для экспорта установите зависимости GUI:\n"
            '.venv/Scripts/python.exe -m pip install -e ".[gui]"'
        ) from error

    net, _ = grid_to_pandapower(grid)
    temporary = None
    try:
        with NamedTemporaryFile(prefix=".pandapower_export_", suffix=".json",
                                dir=destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
        pp.to_json(net, str(temporary))
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination
