"""Экспорт расчётной электрической сети в формат RastrWin3 RG2."""

from __future__ import annotations

from collections import Counter
from itertools import count
from math import isfinite
from pathlib import Path

from GridGenerator._export_file import ExportValidationError, atomic_export, export_destination
from GridGenerator._rg2_schema import write_rg2
from GridGenerator.line_equivalents import line_sections_km
from GridGenerator.model import BusType, Grid

_NODE_TYPE = {BusType.VD: 0, BusType.PQ: 1, BusType.PV: 2}
_MAX_NODE_ID = 2_147_483_647
type _NodeRow = dict[str, int | float | str]
type _BranchRow = dict[str, int | float]


def _node_rows(grid: Grid) -> list[_NodeRow]:
    """Формирует таблицу физических узлов и проверяет идентификаторы и типы."""
    nodes: list[_NodeRow] = []
    node_ids: set[int] = set()
    for bus in grid.bus_list:
        if not isinstance(bus.id, int) or not 1 <= bus.id <= _MAX_NODE_ID:
            raise ExportValidationError(
                f"Invalid RastrWin3 bus number: {bus.id}.",
                f"Недопустимый номер узла RastrWin3: {bus.id}.",
            )
        if bus.id in node_ids:
            raise ExportValidationError(
                f"Duplicate RastrWin3 bus number: {bus.id}.",
                f"Повторяющийся номер узла RastrWin3: {bus.id}.",
            )
        node_ids.add(bus.id)

        try:
            bus_type = _NODE_TYPE[bus.type]
        except KeyError:
            name = bus.type.name if isinstance(bus.type, BusType) else str(bus.type)
            raise ExportValidationError(
                f"RastrWin3 RG2: bus {bus.id}, {name} is unsupported as an input bus type.",
                f"RastrWin3 RG2: узел {bus.id}, тип {name} не поддерживается как исходный тип узла.",
            ) from None

        # RastrWin читает напряжение базисного узла из vras, уставку PV из vzd.
        slack = bus.type is BusType.VD
        vzd = bus.v_inst if slack or bus.type is BusType.PV else 0.0
        nodes.append(
            {
                "ny": bus.id,
                "name": "",
                "sta": 0,
                "tip": bus_type,
                "uhom": bus.u_nom,
                "pn": bus.p_load,
                "qn": bus.q_load,
                "pg": bus.p_gen,
                "qg": bus.q_gen,
                "qmin": bus.q_min,
                "qmax": bus.q_max,
                "vzd": vzd,
                "vras": bus.v_inst if slack else 0.0,
                "delta": 0.0,
                "gsh": bus.g_sh,
                "bsh": bus.b_sh,
            }
        )
    return nodes


def _branch_rows(
    grid: Grid,
    nodes: list[_NodeRow],
) -> list[_BranchRow]:
    """Формирует ветви и добавляет в таблицу узлов промежуточные точки П-секций."""
    branches: list[_BranchRow] = []
    circuits: Counter[tuple[int, int]] = Counter()
    physical_node_ids = {bus.id for bus in grid.bus_list}
    free_ids = (number for number in count(1) if number not in physical_node_ids)
    routes = grid.routes

    def add_section_node(voltage: float) -> int:
        node_id = next(free_ids)
        if node_id > _MAX_NODE_ID:
            raise ExportValidationError(
                "Not enough RastrWin3 bus numbers for line sections.",
                "Недостаточно номеров узлов RastrWin3 для П-секций.",
            )
        nodes.append(
            {
                "ny": node_id,
                "name": "",
                "sta": 0,
                "tip": 1,
                "uhom": voltage,
                "pn": 0.0,
                "qn": 0.0,
                "pg": 0.0,
                "qg": 0.0,
                "qmin": 0.0,
                "qmax": 0.0,
                "vzd": 0.0,
                "vras": 0.0,
                "delta": 0.0,
                "gsh": 0.0,
                "bsh": 0.0,
            }
        )
        return node_id

    for line in grid.line_list:
        start, end = line.start_bus.id, line.end_bus.id
        if start not in physical_node_ids or end not in physical_node_ids:
            raise ExportValidationError(
                f"Branch {start}-{end} references a missing bus.",
                f"Ветвь {start}–{end} ссылается на отсутствующий узел.",
            )
        length = line.length_km
        if length is None and line.route_id is not None and (route := routes.get(line.route_id)) is not None:
            length = route.length_km
        section_fractions: tuple[float, ...]
        if length is None or line.is_transformer:
            section_fractions = (1.0,)
        else:
            section_fractions = tuple(section / length for section in line_sections_km(line, length))
        points = [start]
        points.extend(add_section_node(line.start_bus.u_nom) for _ in section_fractions[1:])
        points.append(end)
        for segment_start, segment_end, fraction in zip(points[:-1], points[1:], section_fractions, strict=True):
            pair = (min(segment_start, segment_end), max(segment_start, segment_end))
            circuits[pair] += 1
            branches.append(
                {
                    "ip": segment_start,
                    "iq": segment_end,
                    "np": circuits[pair],
                    "sta": 0,
                    "tip": 1 if line.is_transformer else 2 if line.r == line.x == 0 else 0,
                    "r": line.r * fraction,
                    "x": line.x * fraction,
                    "g": line.g * fraction,
                    "b": line.b * fraction,
                    "ktr": line.kt if line.is_transformer else 0.0,
                    "kti": 0.0,
                }
            )
    return branches


def export_grid_to_rg2(grid: Grid, filename: str | Path) -> Path:
    """Записывает схему RG2 в кВ, МВт, Мвар, омах и сименсах.

    Для длинных линий в расчётный файл могут попасть промежуточные узлы
    П-секций. Геометрия и электрические параметры исходной сети сохраняются.
    """
    destination = export_destination(
        filename,
        ".rg2",
        "Для экспорта RastrWin3 выберите файл с расширением .rg2.",
    )

    nodes = _node_rows(grid)
    branches = _branch_rows(grid, nodes)
    if any(
        isinstance(value, str) or not isfinite(value)
        for rows in (nodes, branches)
        for row in rows
        for field, value in row.items()
        if field != "name"
    ):
        raise ExportValidationError(
            "Network parameters for RG2 export must be finite.",
            "Параметры сети для экспорта RG2 должны быть конечными.",
        )
    data = write_rg2(nodes, branches)

    with atomic_export(destination) as temporary:
        temporary.write_bytes(data)
    return destination
