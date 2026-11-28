"""Запуск GUI двойным щелчком, в том числе без активации .venv."""

import os
from pathlib import Path
import subprocess
import sys
import traceback


ROOT = Path(__file__).resolve().parent


def _preferred_python():
    """Prefer the project environment and a console-free Windows interpreter."""
    environment = ROOT / ".venv"
    if os.name == "nt":
        candidates = [environment / "Scripts" / "pythonw.exe",
                      environment / "Scripts" / "python.exe"]
    else:
        candidates = [environment / "bin" / "python"]
    if Path(sys.prefix).resolve() != environment.resolve():
        for candidate in candidates:
            if candidate.is_file():
                return candidate
    if os.name == "nt":
        windowed = Path(sys.executable).with_name("pythonw.exe")
        if windowed.is_file():
            return windowed
    return Path(sys.executable)


def _show_startup_error(error):
    details = traceback.format_exc()
    log_path = ROOT / "run_gui.log"
    try:
        log_path.write_text(details, encoding="utf-8")
        log_hint = f"\n\nПодробности: {log_path}"
    except OSError:
        log_hint = ""
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    message = f"Не удалось запустить GridGenerator.\n\n{error}{log_hint}"
    if isinstance(error, ImportError):
        message += (
            "\n\nУстановите зависимости в PowerShell:\n"
            f'& "{python}" -m pip install -e "{ROOT}[gui]"'
            "\n\nТакже нужен Tkinter: в установщике Python для Windows "
            "включите Tcl/Tk; в Ubuntu/Debian установите python3-tk."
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
        if os.name == "nt":
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, "GridGenerator", 0x10)
        elif sys.stderr is not None:
            print(message, file=sys.stderr)


def main():
    try:
        interpreter = _preferred_python()
        # Do not resolve the executable symlink: a venv on Unix may use a
        # symlink to the system Python, but must still be launched via the venv.
        if os.path.normcase(str(interpreter)) != os.path.normcase(sys.executable):
            command = [str(interpreter), str(ROOT / "run_gui.py")]
            if os.name == "nt":
                subprocess.Popen(command, cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)
                return 0
            return subprocess.call(command, cwd=ROOT)
        if sys.version_info < (3, 10):
            raise RuntimeError("Требуется Python 3.10 или новее.")
        # Launch the checkout even if it has not been installed with pip -e.
        sys.path.insert(0, str(ROOT / "src"))
        from GridVisualization.gui import main as launch_gui

        launch_gui()
        return 0
    except Exception as error:
        _show_startup_error(error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
