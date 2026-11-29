"""The double-click launcher must be independent of cwd and global packages."""

import importlib.util
from pathlib import Path
import sys
from types import ModuleType

import pytest


def load_launcher():
    path = Path(__file__).resolve().parents[1] / "run_gui.py"
    spec = importlib.util.spec_from_file_location("run_gui", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_launcher_prefers_local_environment(monkeypatch, tmp_path):
    launcher = load_launcher()
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    interpreter = tmp_path / ".venv" / "Scripts" / "pythonw.exe"
    interpreter.parent.mkdir(parents=True)
    interpreter.touch()
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "other-python"))
    assert launcher._preferred_python() == interpreter


def test_launcher_imports_checkout_from_another_working_directory(monkeypatch, tmp_path):
    launcher = load_launcher()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(launcher, "_preferred_python", lambda: Path(sys.executable))
    monkeypatch.setattr(sys, "path", list(sys.path))
    gui = ModuleType("GridVisualization.gui")
    calls = []
    gui.main = lambda *, log_path: calls.append(log_path)
    monkeypatch.setitem(sys.modules, "GridVisualization.gui", gui)
    assert launcher.main() == 0
    assert calls == [launcher.ROOT / "run_gui.log"]
    assert sys.path[0] == str(launcher.ROOT / "src")


def test_launcher_reports_startup_failure(monkeypatch):
    launcher = load_launcher()
    monkeypatch.setattr(launcher, "_preferred_python", lambda: Path(sys.executable))
    monkeypatch.setattr(sys, "path", list(sys.path))
    gui = ModuleType("GridVisualization.gui")

    def fail(*, log_path):
        raise ImportError("Missing GUI dependency")

    gui.main = fail
    monkeypatch.setitem(sys.modules, "GridVisualization.gui", gui)
    errors = []
    monkeypatch.setattr(launcher, "_show_startup_error", errors.append)
    assert launcher.main() == 1
    assert str(errors[0]) == "Missing GUI dependency"


@pytest.mark.parametrize("version", [(3, 12), (3, 14)])
def test_launcher_requires_python313(monkeypatch, version):
    launcher = load_launcher()
    monkeypatch.setattr(launcher, "_preferred_python", lambda: Path(sys.executable))
    monkeypatch.setattr(sys, "version_info", version)
    errors = []
    monkeypatch.setattr(launcher, "_show_startup_error", errors.append)
    assert launcher.main() == 1
    assert str(errors[0]) == "Требуется Python 3.13."
