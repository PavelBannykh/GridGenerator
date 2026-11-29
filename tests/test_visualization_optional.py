import subprocess
import sys
from textwrap import dedent
from types import SimpleNamespace

import pytest

from GridGenerator.optional_dependencies import MissingDependencyError
from GridVisualization._gui_errors import show_startup_error


@pytest.mark.parametrize("missing", ["matplotlib", "scipy"])
def test_gui_and_visualization_import_without_backend_and_fail_at_use(missing, tmp_path):
    script = dedent("""
        import importlib.abc
        import runpy
        from pathlib import Path
        import sys
        import tkinter

        package, directory = sys.argv[1:]
        root_path = Path(directory)
        class BlockDependency(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname == package:
                    raise ModuleNotFoundError(f"{package} is missing", name=package)

        sys.meta_path.insert(0, BlockDependency())

        from GridGenerator import generate_grid, get_profile
        from GridGenerator.optional_dependencies import MissingDependencyError
        from GridVisualization import compute_layout, draw_grid
        from GridVisualization import gui
        from GridVisualization.grid_visualizer import show_grid
        assert "matplotlib" not in sys.modules

        def unexpected_root():
            raise AssertionError("a Tk application window was created")
        tkinter.Tk = unexpected_root
        assert gui.main(log_path=root_path / "module.log") == 1
        launcher = runpy.run_path("run_gui.py")
        attributes = launcher["main"].__globals__
        attributes["ROOT"] = root_path
        attributes["_preferred_python"] = lambda: Path(sys.executable)
        assert launcher["main"]() == 1

        grid = generate_grid(6, get_profile("simple_110"), seed=42)
        operations = (
            (lambda: draw_grid(grid), lambda: show_grid(grid))
            if package == "matplotlib" else (lambda: compute_layout(grid.graph),)
        )
        for operation in operations:
            try:
                operation()
            except MissingDependencyError as error:
                assert (error.package, error.extra) == (package, "visualization")
            else:
                raise AssertionError("a missing visualization dependency was ignored")
    """)
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", script, missing, str(tmp_path)],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr.count(f"Не установлен пакет {missing}.") == 2
    assert f"& '{sys.executable}' -m pip install 'GridGenerator[gui]'" in result.stderr
    assert (tmp_path / "module.log").is_file()
    assert (tmp_path / "run_gui.log").is_file()


def test_no_console_startup_uses_native_dialog_and_console_interpreter(monkeypatch, tmp_path):
    import ctypes

    windowed = tmp_path / "pythonw.exe"
    console = tmp_path / "python.exe"
    console.touch()
    monkeypatch.setattr(sys, "executable", str(windowed))
    error = MissingDependencyError("matplotlib", "gui")
    assert str(console) in error.install_command
    assert str(windowed) not in error.install_command

    dialogs = []
    windll = SimpleNamespace(user32=SimpleNamespace(MessageBoxW=lambda *arguments: dialogs.append(arguments)))
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stderr", None)
        patch.setattr(ctypes, "windll", windll)
        show_startup_error(error, log_path=tmp_path / "gui.log", message=error.install_command)
    [(parent, message, title, flags)] = dialogs
    assert parent is None and flags == 0x10
    assert title == "GridGenerator — ошибка запуска"
    assert error.install_command in message
