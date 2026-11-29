"""Ленивые импорты и сообщения об установке необязательных зависимостей."""

import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType


class MissingDependencyError(ImportError):
    """Необязательный пакет отсутствует у текущего интерпретатора."""

    def __init__(self, package: str, extra: str) -> None:
        self.package = package
        self.extra = extra
        interpreter = Path(sys.executable)
        if interpreter.name.lower() == "pythonw.exe":
            console_python = interpreter.with_name("python.exe")
            if console_python.is_file():
                interpreter = console_python
        executable = str(interpreter).replace("'", "''")
        self.install_command = f"& '{executable}' -m pip install 'GridGenerator[{extra}]'"
        super().__init__(
            f"Optional package {package!r} is required. Install it from PowerShell:\n{self.install_command}",
            name=package,
        )


def import_optional(package: str, extra: str) -> ModuleType:
    """Импортирует пакет по запросу и отличает его отсутствие от ошибок внутри пакета."""
    try:
        return import_module(package)
    except ModuleNotFoundError as error:
        if error.name != package:
            raise
        raise MissingDependencyError(package, extra) from error
