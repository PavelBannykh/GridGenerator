"""Запуск GUI двойным щелчком, в том числе без активации .venv."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _preferred_python() -> Path:
    """Выбирает окружение проекта и сохраняет консоль при запуске из терминала."""
    environment = ROOT / ".venv"
    if Path(sys.prefix).resolve() != environment.resolve():
        scripts = environment / "Scripts"
        preferred_names = ("python.exe", "pythonw.exe") if sys.stderr is not None else ("pythonw.exe", "python.exe")
        for name in preferred_names:
            candidate = scripts / name
            if candidate.is_file():
                return candidate
    if sys.stderr is not None:
        return Path(sys.executable)
    windowed = Path(sys.executable).with_name("pythonw.exe")
    if windowed.is_file():
        return windowed
    return Path(sys.executable)


def _show_startup_error(error: Exception) -> None:
    from GridVisualization._gui_errors import show_startup_error

    show_startup_error(error, log_path=ROOT / "run_gui.log")


def main() -> int:
    """Запускает настольное приложение из рабочей копии."""
    # Рабочая копия может запускаться без редактируемой установки пакета.
    sys.path.insert(0, str(ROOT / "src"))
    try:
        interpreter = _preferred_python()
        if os.path.normcase(str(interpreter)) != os.path.normcase(sys.executable):
            command = [str(interpreter), str(ROOT / "run_gui.py")]
            if sys.stderr is not None and interpreter.name.lower() != "pythonw.exe":
                return subprocess.run(command, cwd=ROOT).returncode
            subprocess.Popen(command, cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)
            return 0
        if sys.version_info[:2] != (3, 13):
            raise RuntimeError("Требуется Python 3.13.")
        from GridVisualization.gui import main as launch_gui

        return launch_gui(log_path=ROOT / "run_gui.log") or 0
    except Exception as error:
        _show_startup_error(error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
