"""Проверка запуска двойным щелчком из произвольной рабочей папки."""

import importlib.util
import runpy
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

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


@pytest.mark.parametrize("windowed", [False, True])
def test_launcher_restarts_in_project_environment(monkeypatch, tmp_path, windowed):
    launcher = load_launcher()
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "separate"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    scripts = tmp_path / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    for name in ("python.exe", "pythonw.exe"):
        (scripts / name).touch()
    calls = []
    monkeypatch.setattr(
        launcher.subprocess,
        "run",
        lambda *args, **kwargs: calls.append(("console", args, kwargs)) or SimpleNamespace(returncode=17),
    )
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *args, **kwargs: calls.append(("window", args, kwargs)))

    with monkeypatch.context() as patch:
        if windowed:
            patch.setattr(sys, "stderr", None)
        assert launcher.main() == (0 if windowed else 17)

    [(mode, (command,), options)] = calls
    executable = scripts / ("pythonw.exe" if windowed else "python.exe")
    assert mode == ("window" if windowed else "console")
    assert command == [str(executable), str(tmp_path / "run_gui.py")]
    assert options["cwd"] == tmp_path
    if windowed:
        assert options["creationflags"] == launcher.subprocess.CREATE_NO_WINDOW


@pytest.mark.parametrize("windowed_available", [False, True])
def test_launcher_windowed_interpreter_falls_back_to_current(monkeypatch, tmp_path, windowed_available):
    launcher = load_launcher()
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    executable = tmp_path / "python.exe"
    windowed = tmp_path / "pythonw.exe"
    if windowed_available:
        windowed.touch()
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stderr", None)
        patch.setattr(sys, "executable", str(executable))
        assert launcher._preferred_python() == (windowed if windowed_available else executable)


def test_launcher_invokes_native_error_dialog_and_appends_traceback(monkeypatch, tmp_path):
    import ctypes

    launcher = load_launcher()
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher, "_preferred_python", lambda: Path(sys.executable))
    monkeypatch.setattr(sys, "path", list(sys.path))
    logfile = tmp_path / "run_gui.log"
    logfile.write_text("Предыдущая запись.\n", encoding="utf-8")

    def fail_at_startup(*, log_path):
        assert log_path == logfile
        raise ModuleNotFoundError("Missing Tcl/Tk component", name="_tkinter")

    gui = ModuleType("GridVisualization.gui")
    gui.main = fail_at_startup
    monkeypatch.setitem(sys.modules, "GridVisualization.gui", gui)
    dialogs = []
    user32 = SimpleNamespace(MessageBoxW=lambda *args: dialogs.append(args))
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stderr", None)
        patch.setattr(ctypes, "windll", SimpleNamespace(user32=user32))
        assert launcher.main() == 1

    [(parent, message, title, flags)] = dialogs
    assert (parent, flags) == (None, 0x10)
    assert title == "GridGenerator — ошибка запуска"
    assert "Tcl/Tk" in message and str(logfile) in message
    log = logfile.read_text(encoding="utf-8")
    assert log.startswith("Предыдущая запись.\n")
    assert "Traceback" in log
    assert "ModuleNotFoundError: Missing Tcl/Tk component" in log


def test_checkout_script_exit_status_matches_gui_main(monkeypatch, tmp_path):
    script = Path(__file__).resolve().parents[1] / "run_gui.py"
    monkeypatch.setattr(sys, "prefix", str(script.parent / ".venv"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.chdir(tmp_path)
    gui = ModuleType("GridVisualization.gui")
    gui.main = lambda *, log_path: 17
    monkeypatch.setitem(sys.modules, "GridVisualization.gui", gui)
    with pytest.raises(SystemExit) as error:
        runpy.run_path(str(script), run_name="__main__")
    assert error.value.code == 17
