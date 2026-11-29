"""Проверка назначения и атомарная запись экспортируемых файлов."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


class ExportValidationError(ValueError):
    """Ошибка проверки с локализованным сообщением для окна."""

    def __init__(self, message: str, display_message: str) -> None:
        super().__init__(message)
        self.display_message = display_message


def export_destination(filename: str | Path, suffix: str, display_message: str) -> Path:
    """Проверяет расширение файла без учёта регистра."""
    destination = Path(filename)
    if destination.suffix.lower() != suffix:
        raise ExportValidationError(f"Expected a filename with the {suffix} extension.", display_message)
    return destination


@contextmanager
def atomic_export(destination: Path) -> Iterator[Path]:
    """Выдаёт путь к закрытому временному файлу рядом с назначением и заменяет файл после записи."""
    temporary = None
    try:
        with NamedTemporaryFile(
            prefix=".grid_export_",
            suffix=destination.suffix.lower(),
            dir=destination.parent,
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
        yield temporary
        temporary.replace(destination)
    except BaseException as error:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as cleanup_error:
                error.add_note(f"Could not remove temporary export {temporary}: {cleanup_error}")
        raise
