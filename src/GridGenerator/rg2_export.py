"""Export generated networks as native RastrWin RG2 files."""

from __future__ import annotations

from collections import Counter
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile

from GridGenerator._rg2_schema import write_rg2
from GridGenerator.model import BusType, Grid

_NODE_TYPE = {BusType.VD: 0, BusType.PV: 2}


def _node_rows(grid: Grid) -> list[dict[str, int | float | str]]:
    nodes = []
    node_ids = set()
    for bus in grid.bus_list:
        if not isinstance(bus.id, int) or not 1 <= bus.id <= 2_147_483_647:
            raise ValueError(f"Недопустимый номер узла RastrWin3: {bus.id}.")
        if bus.id in node_ids:
            raise ValueError(f"Повторяющийся номер узла RastrWin3: {bus.id}.")
        node_ids.add(bus.id)

        # Set the type explicitly because no RastrWin editor recalculates it.
        # RastrWin reads slack voltage from vras. Limit-bound buses keep qg fixed.
        slack = bus.type is BusType.VD
        vzd = bus.v_inst if slack or bus.type is BusType.PV else 0.0
        nodes.append({
            "ny": bus.id,
            "name": "",
            "sta": 0,
            "tip": _NODE_TYPE.get(bus.type, 1),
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
        })
    return nodes


def _branch_rows(
    grid: Grid, node_ids: set[int],
) -> list[dict[str, int | float]]:
    branches = []
    circuits: Counter[tuple[int, int]] = Counter()
    for line in grid.line_list:
        start, end = line.start_bus.id, line.end_bus.id
        if start not in node_ids or end not in node_ids:
            raise ValueError(f"Ветвь {start}–{end} ссылается на отсутствующий узел.")
        pair = (min(start, end), max(start, end))
        circuits[pair] += 1
        branches.append({
            "ip": start,
            "iq": end,
            "np": circuits[pair],
            "sta": 0,
            "tip": 1 if line.is_transformer else 2 if line.r == line.x == 0 else 0,
            "r": line.r,
            "x": line.x,
            "g": line.g,
            "b": line.b,
            "ktr": line.kt if line.is_transformer else 0.0,
            "kti": 0.0,
        })
    return branches


def export_grid_to_rg2(grid: Grid, filename: str | Path) -> Path:
    """Write the source grid in kV, MW/Mvar, ohms and siemens as RG2."""
    destination = Path(filename)
    if destination.suffix.lower() != ".rg2":
        raise ValueError("Для экспорта RastrWin3 выберите файл с расширением .rg2.")

    nodes = _node_rows(grid)
    branches = _branch_rows(grid, {row["ny"] for row in nodes})
    if any(
        not isfinite(value)
        for rows in (nodes, branches)
        for row in rows
        for field, value in row.items()
        if field != "name"
    ):
        raise ValueError("Параметры сети для экспорта RG2 должны быть конечными.")
    data = write_rg2(nodes, branches)

    temporary = None
    try:
        with NamedTemporaryFile(prefix=".rg2_export_", suffix=".rg2",
                                dir=destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination
