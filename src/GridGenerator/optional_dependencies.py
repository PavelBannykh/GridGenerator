"""Lazy imports and actionable errors for optional GridGenerator dependencies."""

from importlib import import_module
from pathlib import Path
import sys
from types import ModuleType


class MissingDependencyError(ImportError):
    """An optional package could not be imported in the current interpreter."""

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
    """Import an optional package only when the calling operation needs it."""
    try:
        return import_module(package)
    except ModuleNotFoundError as error:
        if error.name != package:
            raise
        raise MissingDependencyError(package, extra) from error
