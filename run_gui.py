"""Запуск GUI двойным щелчком, в том числе без активации .venv."""

import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent


def _preferred_python():
    """Prefer the project environment and a console-free Windows interpreter."""
    environment = ROOT / ".venv"
    if Path(sys.prefix).resolve() != environment.resolve():
        scripts = environment / "Scripts"
        for name in ("pythonw.exe", "python.exe"):
            candidate = scripts / name
            if candidate.is_file():
                return candidate
    windowed = Path(sys.executable).with_name("pythonw.exe")
    if windowed.is_file():
        return windowed
    return Path(sys.executable)


def _show_startup_error(error):
    from GridVisualization._gui_errors import write_error_log

    log_path = write_error_log(type(error), error, error.__traceback__, ROOT / "run_gui.log")
    log_hint = f"\n\nПодробности: {log_path}" if log_path is not None else ""
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    message = f"Не удалось запустить GridGenerator.\n\n{error}{log_hint}"
    if isinstance(error, ImportError):
        message += (
            "\n\nУстановите зависимости в PowerShell:\n"
            f'& "{python}" -m pip install -e "{ROOT}[gui]"'
            "\n\nТакже нужен Tkinter: в установщике Python для Windows "
            "включите Tcl/Tk."
        )
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        try:
            messagebox.showerror("GridGenerator — ошибка запуска", message, parent=root)
        finally:
            root.destroy()
    except Exception:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "GridGenerator", 0x10)


def main():
    # Launch the checkout even if it has not been installed with pip -e.
    sys.path.insert(0, str(ROOT / "src"))
    try:
        interpreter = _preferred_python()
        if os.path.normcase(str(interpreter)) != os.path.normcase(sys.executable):
            command = [str(interpreter), str(ROOT / "run_gui.py")]
            subprocess.Popen(command, cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)
            return 0
        if sys.version_info[:2] != (3, 13):
            raise RuntimeError("Требуется Python 3.13.")
        from GridVisualization.gui import main as launch_gui

        launch_gui(log_path=ROOT / "run_gui.log")
        return 0
    except Exception as error:
        _show_startup_error(error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
