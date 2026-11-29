"""Shared destination checks and atomic replacement for file exports."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


def export_destination(filename: str | Path, suffix: str, error_message: str) -> Path:
    """Build the destination path and check its suffix case-insensitively."""
    destination = Path(filename)
    if destination.suffix.lower() != suffix:
        raise ValueError(error_message)
    return destination


@contextmanager
def atomic_export(destination: Path) -> Iterator[Path]:
    """Yield a closed temporary file beside the target, then publish it on success."""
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
