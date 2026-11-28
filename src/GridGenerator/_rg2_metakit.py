"""Write the MetaKit column and view types used in RastrWin RG2 files.

The format specification is at https://www.equi4.com/metakit/metakit-ff.html.
Each top-level table is a subview of the one-row root sequence.
"""

from __future__ import annotations

from dataclasses import dataclass
from struct import pack


@dataclass(frozen=True)
class View:
    name: str
    columns: tuple[tuple[str, str | View], ...]

    def description(self) -> str:
        fields = ",".join(
            kind.description() if isinstance(kind, View) else f"{name}:{kind}"
            for name, kind in self.columns
        )
        return f"{self.name}[{fields}]"


def _packed(value: int) -> bytes:
    """Offsets and lengths use most-significant-first groups of seven bits."""
    octets = [0x80 | (value & 0x7F)]
    value >>= 7
    while value:
        octets.append(value & 0x7F)
        value >>= 7
    return bytes(reversed(octets))


class _Writer:
    def __init__(self) -> None:
        self.data = bytearray(b"JL\x1a\x00\x00\x00\x00\x00")

    def put(self, block: bytes) -> bytes:
        if not block:
            return b"\x80"
        pointer = _packed(len(block)) + _packed(len(self.data))
        self.data.extend(block)
        return pointer

    def column(self, kind: str | View, values: tuple) -> bytes:
        if isinstance(kind, View):
            return self.put(b"".join(self.sequence(kind, rows) for rows in values))

        if kind == "S":
            # RastrWin stores its string values in Windows-1251.
            parts = [value.encode("cp1251") + b"\x00" if value else b"" for value in values]
            data = self.put(b"".join(parts))
            if any(parts):
                data += self.put(pack(f"<{len(parts)}i", *(len(part) for part in parts)))
            return data + b"\x80"

        # Use fixed-width vectors even when all values are zero. Some MetaKit
        # builds leave part of an omitted double value uninitialized.
        encoding = {"I": "i", "D": "d"}[kind]
        return self.put(pack(f"<{len(values)}{encoding}", *values))

    def sequence(self, view: View, rows: tuple) -> bytes:
        mapping = b"".join(
            self.column(kind, values)
            for (_, kind), values in zip(view.columns, zip(*rows))
        )
        return b"\x80" + _packed(len(rows)) + mapping


def serialize(tables: tuple[tuple[View, tuple], ...]) -> bytes:
    writer = _Writer()
    description = ",".join(view.description() for view, _ in tables).encode("ascii")
    refs = b"".join(writer.put(writer.sequence(view, rows)) for view, rows in tables)
    toc_position = len(writer.data)
    toc = b"\x80" + _packed(len(description)) + description + b"\x81" + refs
    writer.data.extend(toc)
    end = len(writer.data)
    # Header and tail markers are big-endian even for little-endian vectors.
    writer.data[4:8] = pack(">I", end + 16)
    writer.data.extend(pack(">4I", 0x80000000, end, 0x80000000 | len(toc), toc_position))
    return bytes(writer.data)
