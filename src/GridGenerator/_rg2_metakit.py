"""Запись столбцов и представлений MetaKit для файлов RastrWin3 RG2.

Спецификация формата: https://www.equi4.com/metakit/metakit-ff.html.
Корневое представление содержит одну строку с вложенными таблицами.
"""

from __future__ import annotations

from dataclasses import dataclass
from struct import pack
from typing import cast

type Cell = int | float | str | Rows
type Row = tuple[Cell, ...]
type Rows = tuple[Row, ...]


@dataclass(frozen=True)
class View:
    """Схема представления с упорядоченными именами и типами столбцов."""

    name: str
    columns: tuple[tuple[str, str | View], ...]

    def description(self) -> str:
        """Формирует строковое описание, включая вложенные представления."""
        fields = ",".join(
            kind.description() if isinstance(kind, View) else f"{name}:{kind}" for name, kind in self.columns
        )
        return f"{self.name}[{fields}]"


def _packed(value: int) -> bytes:
    """Кодирует смещение или длину семибитными группами от старшей к младшей."""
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
        """Дописывает блок и возвращает ссылку с его длиной и смещением."""
        if not block:
            return b"\x80"
        pointer = _packed(len(block)) + _packed(len(self.data))
        self.data.extend(block)
        return pointer

    def column(self, kind: str | View, values: tuple[Cell, ...]) -> bytes:
        """Записывает столбец согласно его типу в схеме."""
        if isinstance(kind, View):
            return self.put(b"".join(self.sequence(kind, cast(Rows, rows)) for rows in values))

        if kind == "S":
            # RastrWin хранит строки в кодировке Windows-1251.
            parts = [value.encode("cp1251") + b"\x00" if value else b"" for value in cast(tuple[str, ...], values)]
            data = self.put(b"".join(parts))
            if any(parts):
                data += self.put(pack(f"<{len(parts)}i", *(len(part) for part in parts)))
            return data + b"\x80"

        # Записываем числовые векторы фиксированной ширины, включая нулевые.
        # Некоторые сборки MetaKit оставляют часть пропущенного double неинициализированной.
        encoding = {"I": "i", "D": "d"}[kind]
        return self.put(pack(f"<{len(values)}{encoding}", *values))

    def sequence(self, view: View, rows: Rows) -> bytes:
        """Записывает число строк и ссылки на столбцы представления."""
        if not rows:
            return b"\x80\x80"
        mapping = b"".join(
            self.column(kind, values) for (_, kind), values in zip(view.columns, zip(*rows, strict=True), strict=True)
        )
        return b"\x80" + _packed(len(rows)) + mapping


def serialize(tables: tuple[tuple[View, Rows], ...]) -> bytes:
    """Собирает бинарный контейнер и оглавление его корневых таблиц."""
    writer = _Writer()
    description = ",".join(view.description() for view, _ in tables).encode("ascii")
    refs = b"".join(writer.put(writer.sequence(view, rows)) for view, rows in tables)
    toc_position = len(writer.data)
    toc = b"\x80" + _packed(len(description)) + description + b"\x81" + refs
    writer.data.extend(toc)
    end = len(writer.data)
    # Заголовок и хвост имеют порядок от старшего байта, числовые векторы — от младшего.
    writer.data[4:8] = pack(">I", end + 16)
    writer.data.extend(pack(">4I", 0x80000000, end, 0x80000000 | len(toc), toc_position))
    return bytes(writer.data)
