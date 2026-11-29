from pathlib import Path

import pandapower as pp
import pytest
from openpyxl import load_workbook
from openpyxl.writer.excel import ExcelWriter
from test_rg2_export import read_rg2

from GridGenerator import generate_grid, get_profile
from GridGenerator.pandapower_export import export_grid_pandapower
from GridGenerator.rg2_export import export_grid_to_rg2
from GridGenerator.xlsx_export import export_grid_xlsx


@pytest.fixture
def grid():
    return generate_grid(6, get_profile("simple_110"), seed=42)


EXPORTERS = {".rg2": export_grid_to_rg2, ".xlsx": export_grid_xlsx, ".json": export_grid_pandapower}


def assert_readable(path, grid):
    suffix = path.suffix.lower()
    if suffix == ".rg2":
        tables, _ = read_rg2(path)
        assert len(tables["node"]) == len(grid.bus_list)
        assert len(tables["vetv"]) == len(grid.line_list)
    elif suffix == ".xlsx":
        workbook = load_workbook(path, read_only=True)
        try:
            assert [sheet.max_row for sheet in workbook.worksheets] == [len(grid.bus_list) + 1, len(grid.line_list) + 1]
        finally:
            workbook.close()
    else:
        net = pp.from_json(path)
        assert len(net.bus) == len(grid.bus_list)
        assert len(net.line) + len(net.trafo) == len(grid.line_list)


def output_path(tmp_path, suffix):
    directory = tmp_path / "пробел в пути"
    directory.mkdir()
    return directory / f"сеть{suffix.upper()}"


@pytest.mark.parametrize("suffix", EXPORTERS)
def test_partial_write_preserves_valid_destination_and_cleans_temp(tmp_path, monkeypatch, grid, suffix):
    export = EXPORTERS[suffix]
    destination = output_path(tmp_path, suffix)
    assert export(grid, destination) == destination
    assert_readable(destination, grid)
    original = destination.read_bytes()
    temporary_paths = []

    def remember_temp(filename):
        path = Path(filename)
        assert path.parent == destination.parent
        assert path.suffix == suffix
        assert path != destination
        temporary_paths.append(path)
        return path

    def broken_write(filename):
        path = remember_temp(filename)
        with path.open("wb") as stream:
            stream.write(b"not a complete output")
        raise OSError("controlled partial write")

    def broken_workbook_save(writer):
        remember_temp(writer._archive.filename)
        writer._archive.writestr("partial.xml", b"not a complete workbook")
        raise OSError("controlled partial write")

    if suffix == ".rg2":
        monkeypatch.setattr(Path, "write_bytes", lambda path, data: broken_write(path))
    elif suffix == ".xlsx":
        monkeypatch.setattr(ExcelWriter, "write_data", broken_workbook_save)
    else:
        monkeypatch.setattr(pp, "to_json", lambda net, filename: broken_write(filename))

    with pytest.raises(OSError, match="controlled partial write"):
        export(grid, destination)
    assert len(temporary_paths) == 1 and not temporary_paths[0].exists()
    assert destination.read_bytes() == original
    assert list(destination.parent.iterdir()) == [destination]
    assert_readable(destination, grid)


@pytest.mark.parametrize("suffix", EXPORTERS)
def test_failed_replace_preserves_previous_file_after_complete_temp_write(tmp_path, monkeypatch, grid, suffix):
    export = EXPORTERS[suffix]
    destination = output_path(tmp_path, suffix)
    assert export(grid, destination) == destination
    original = destination.read_bytes()
    attempts = []

    def refuse_replace(source, target):
        assert source.parent == destination.parent
        assert source.suffix == suffix
        assert Path(target) == destination
        assert_readable(source, grid)
        assert destination.read_bytes() == original
        attempts.append(source)
        raise PermissionError("controlled replace failure")

    monkeypatch.setattr(Path, "replace", refuse_replace)
    with pytest.raises(PermissionError, match="controlled replace failure"):
        export(grid, destination)
    assert len(attempts) == 1 and not attempts[0].exists()
    assert destination.read_bytes() == original
    assert list(destination.parent.iterdir()) == [destination]


@pytest.mark.parametrize("suffix", EXPORTERS)
def test_open_windows_destination_is_preserved_and_can_be_retried(tmp_path, grid, suffix):
    export = EXPORTERS[suffix]
    destination = output_path(tmp_path, suffix)
    assert export(grid, destination) == destination
    original = destination.read_bytes()

    # Windows открывает файл без FILE_SHARE_DELETE, поэтому замена завершится ошибкой.
    with destination.open("rb") as locked:
        with pytest.raises(PermissionError) as error:
            export(grid, destination)
        assert error.value.winerror in (5, 32)
        assert locked.read() == original
        assert list(destination.parent.iterdir()) == [destination]

    assert export(grid, destination) == destination
    assert_readable(destination, grid)
    assert list(destination.parent.iterdir()) == [destination]
