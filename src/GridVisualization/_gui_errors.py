"""Ошибки окна и запись трассировок в журнал при запуске или работе GUI."""

from __future__ import annotations

import sys
import tempfile
import traceback
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from GridGenerator.optional_dependencies import MissingDependencyError


def write_error_log(
    error_type: type[BaseException],
    error: BaseException,
    trace: TracebackType | None,
    preferred_path: Path | None = None,
) -> Path | None:
    """Дописывает трассировку рядом с лаунчером или во временном каталоге."""
    targets = [Path(preferred_path)] if preferred_path is not None else []
    with suppress(OSError):
        targets.append(Path(tempfile.gettempdir()) / "GridGenerator" / "run_gui.log")
    details = "".join(traceback.format_exception(error_type, error, trace))
    entry = f"\n[{datetime.now().isoformat(timespec='seconds')}]\n{details}"
    for destination in targets:
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("a", encoding="utf-8") as log:
                log.write(entry)
        except OSError:
            continue
        return destination
    return None


def _missing_dependency_message(error: MissingDependencyError) -> str:
    return (
        f"Не установлен пакет {error.package}. Установите дополнение {error.extra} "
        f"для текущего Python следующей командой в PowerShell.\n\n{error.install_command}"
    )


def show_startup_error(error: BaseException, *, log_path: Path | None = None, message: str | None = None) -> None:
    """Сообщает об ошибке запуска через stderr или системный диалог Windows."""
    title = "GridGenerator — ошибка запуска"
    log = write_error_log(type(error), error, error.__traceback__, log_path)
    if message is None:
        message = f"Не удалось запустить GridGenerator.\n\n{error}"
        if isinstance(error, ModuleNotFoundError) and error.name in ("tkinter", "_tkinter"):
            message += "\n\nВ установщике Python для Windows включите надстройку Tcl/Tk."
    if log is not None:
        message += f"\n\nПодробности: {log}"
    if sys.stderr is not None:
        print(f"{title}\n\n{message}", file=sys.stderr)
    else:
        # Точка входа gui_scripts может запускаться через pythonw без консоли.
        from ctypes import windll

        windll.user32.MessageBoxW(None, message, title, 0x10)


def _power_flow_message(error: Exception) -> str:
    from GridGenerator.optional_dependencies import MissingDependencyError
    from GridGenerator.power_flow import (
        PowerFlowIncompleteResultError,
        PowerFlowInvalidVoltageError,
        PowerFlowNonConvergenceError,
    )

    if isinstance(error, MissingDependencyError):
        return _missing_dependency_message(error)
    if isinstance(error, PowerFlowNonConvergenceError):
        iterations = error.iterations if error.iterations is not None else error.max_iterations
        return f"Расчёт режима не сошёлся (число итераций {iterations}). Измените масштаб нагрузки или seed."
    if isinstance(error, PowerFlowIncompleteResultError):
        return "Расчёт вернул неполные данные. Проверьте параметры и связность сети."
    if isinstance(error, PowerFlowInvalidVoltageError):
        buses = ", ".join(str(bus_id) for bus_id, _ in error.voltages_pu)
        if error.section_voltages_pu:
            return "В расчёте получено неположительное напряжение. Проверьте параметры длинных линий и шин."
        return f"В расчёте получено неположительное напряжение. Проверьте шины {buses}."
    return f"Не удалось рассчитать режим.\n{error}"


EXPORT_FORMATS = {
    "xlsx_export": "XLSX",
    "pandapower_export": "pandapower JSON",
    "rg2_export": "RastrWin RG2",
    "figure_export": "изображение",
}
_EXPORT_TITLES = {
    "xlsx_export": "Ошибка экспорта",
    "pandapower_export": "Ошибка экспорта pandapower",
    "rg2_export": "Ошибка экспорта RG2",
    "figure_export": "Ошибка сохранения",
}


def format_operation_error(operation: str, error: Exception) -> tuple[str, str, str]:
    """Сопоставляет сбою заголовок окна, сообщение и строку состояния."""
    from GridGenerator._export_file import ExportValidationError
    from GridGenerator.optional_dependencies import MissingDependencyError

    if operation == "power_flow":
        return (
            "Ошибка расчёта режима",
            _power_flow_message(error),
            "Ошибка расчёта режима. Исходная сеть сохранена.",
        )
    if operation not in EXPORT_FORMATS:
        return ("Ошибка генерации", str(error), "Не удалось создать схему. Проверьте параметры и повторите попытку.")
    if isinstance(error, PermissionError):
        app = "Excel" if operation == "xlsx_export" else "другой программе"
        message = f"Нет доступа к файлу. Закройте его в {app} или выберите другую папку."
    elif isinstance(error, MissingDependencyError):
        message = _missing_dependency_message(error)
    elif isinstance(error, ExportValidationError):
        message = error.display_message
    else:
        message = str(error)
    status = (
        "Не удалось сохранить XLSX."
        if operation == "xlsx_export"
        else f"Не удалось экспортировать сеть в {EXPORT_FORMATS[operation]}."
    )
    return _EXPORT_TITLES[operation], message, status
