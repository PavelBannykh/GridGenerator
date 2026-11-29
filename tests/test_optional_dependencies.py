import subprocess
import sys
from pathlib import Path
from textwrap import dedent

from GridGenerator import MissingDependencyError
from GridVisualization._gui_errors import _missing_dependency_message, _power_flow_message


def test_fresh_core_and_rg2_work_without_extras_and_other_exports_report_requirements(tmp_path):
    script = dedent("""\
        import importlib.abc
        from pathlib import Path
        import sys

        optional = {'pandapower', 'openpyxl', 'matplotlib', 'scipy', 'pandas', 'numpy', 'tkinter'}

        class BlockExtras(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname.partition('.')[0] in optional:
                    raise ModuleNotFoundError(f'Blocked optional module {fullname}', name=fullname)

        sys.meta_path.insert(0, BlockExtras())
        assert not optional.intersection(sys.modules)

        from GridGenerator import MissingDependencyError, generate_grid, get_profile
        from GridGenerator.optional_dependencies import MissingDependencyError as DependencyError
        from GridGenerator.pandapower_export import export_grid_pandapower
        from GridGenerator.rg2_export import export_grid_to_rg2
        from GridGenerator.xlsx_export import export_grid_xlsx
        import networkx

        assert MissingDependencyError is DependencyError
        assert not optional.intersection(sys.modules)
        output = Path(sys.argv[1])
        grid = generate_grid(6, get_profile('simple_110'), seed=42)
        assert isinstance(grid.graph, networkx.MultiGraph)
        export_grid_to_rg2(grid, output / 'plain.RG2')

        for export, suffix, package, extra in (
            (export_grid_pandapower, '.json', 'pandapower', 'pandapower'),
            (export_grid_xlsx, '.xlsx', 'openpyxl', 'gui'),
        ):
            destination = output / ('existing' + suffix)
            destination.write_bytes(b'previous bytes')
            try:
                export(grid, destination)
            except DependencyError as error:
                assert isinstance(error, ImportError)
                assert error.package == error.name == package
                assert error.extra == extra
                assert isinstance(error.__cause__, ModuleNotFoundError)
                assert error.__cause__.name == package
                assert f'GridGenerator[{extra}]' in error.install_command
                assert sys.executable in error.install_command
                assert '-m pip install' in error.install_command
            else:
                raise AssertionError('Expected a structured optional dependency error')
            assert destination.read_bytes() == b'previous bytes'
        assert {file.name for file in output.iterdir()} == {'plain.RG2', 'existing.json', 'existing.xlsx'}
        assert not optional.intersection(sys.modules)
    """)
    result = subprocess.run([sys.executable, "-I", "-c", script, str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_gui_renders_russian_instruction_using_running_python(monkeypatch):
    executable = Path("C:/Program Files/Grid Generator's Python/python.exe")
    monkeypatch.setattr(sys, "executable", str(executable))
    error = MissingDependencyError("pandapower", "pandapower")
    message = _missing_dependency_message(error)
    assert message == _power_flow_message(error)
    assert "Установите" in message
    assert error.package in message
    assert error.install_command in message
    assert str(executable).replace("'", "''") in error.install_command
    assert error.install_command.startswith("& '")
    assert "-m pip install 'GridGenerator[pandapower]'" in error.install_command
