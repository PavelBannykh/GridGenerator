"""Читать таблицы MetaKit независимо от реализации записи."""

import io
import os
import re
import struct
import subprocess
from math import isfinite
from pathlib import Path

import pytest
from conftest import make_bus

from GridGenerator import generate_grid, get_profile
from GridGenerator.line_catalog import OVERHEAD_750_KV
from GridGenerator.line_equivalents import passport_pi
from GridGenerator.model import BranchKind, Bus, BusType, Grid, Line
from GridGenerator.rg2_export import export_grid_to_rg2


class MetaKitReader:
    """Подмножество MetaKit для RG2 по описанию equi4.com/metakit/metakit-ff.html."""

    def __init__(self, data):
        self.data = data
        assert data[:4] == b"JL\x1a\x00"
        toc_start = int.from_bytes(data[-4:], "big")
        toc_size = int.from_bytes(data[-8:-4], "big") & 0x7FFFFFFF
        assert toc_start + toc_size == len(data) - 16
        self.data_end = toc_start
        self.toc = io.BytesIO(data[toc_start:-16])

    @staticmethod
    def packed(stream):
        value = 0
        for octet in iter(lambda: stream.read(1), b""):
            value = (value << 7) | (octet[0] & 127)
            if octet[0] & 128:
                return value
        raise AssertionError("Unterminated packed integer")

    def vector(self, stream):
        length = self.packed(stream)
        if not length:
            return b""
        position = self.packed(stream)
        assert 8 <= position < position + length <= self.data_end
        return self.data[position : position + length]

    @staticmethod
    def integers(data, count):
        assert data, "Nonempty RG2 views require physical numeric vectors"
        encoding = {count: "b", 2 * count: "h", 4 * count: "i"}.get(len(data))
        if encoding is not None:
            return struct.unpack(f"<{count}{encoding}", data)
        bits = next(bits for bits in (1, 2, 4) if (count * bits + 7) // 8 == len(data))
        mask = (1 << bits) - 1
        return [(data[index // 8] >> (index % 8)) & mask for index in range(0, count * bits, bits)]

    def column(self, stream, kind, count):
        data = self.vector(stream)
        if isinstance(kind, dict):
            subviews = io.BytesIO(data)
            rows = [self.view(subviews, kind) for _ in range(count)]
            assert not subviews.read()
            return rows
        if kind == "I":
            return self.integers(data, count)
        if kind in ("D", "F", "L"):
            encoding = {"D": "d", "F": "f", "L": "q"}[kind]
            return struct.unpack(f"<{count}{encoding}", data)
        assert kind in ("S", "B")
        sizes = self.integers(self.vector(stream), count) if data else [0] * count
        assert not self.vector(stream), "Memo vectors are not expected in RG2 exports"
        cells = io.BytesIO(data)
        values = [cells.read(size) for size in sizes]
        assert not cells.read()
        return [value.rstrip(b"\0").decode("cp1251") for value in values] if kind == "S" else values

    def view(self, stream, schema):
        assert self.packed(stream) == 0
        return self.rows(stream, schema)

    def rows(self, stream, schema):
        count = self.packed(stream)
        columns = [self.column(stream, kind, count) for kind in schema.values()] if count else []
        return [dict(zip(schema, row, strict=True)) for row in zip(*columns, strict=True)]

    def read(self):
        assert self.packed(self.toc) == 0
        description = self.toc.read(self.packed(self.toc)).decode("ascii")
        tokens = iter(re.findall(r"[^,:\[\]]+|[:\[\]]", description))

        def parse_view():
            fields = {}
            for name in tokens:
                if name == "]":
                    break
                delimiter = next(tokens)
                assert delimiter in (":", "[")
                fields[name] = next(tokens) if delimiter == ":" else parse_view()
            return fields

        (root,) = self.rows(self.toc, parse_view())
        assert not self.toc.read()
        return root


def read_rg2(path):
    tables = MetaKitReader(path.read_bytes()).read()
    (info,) = tables["info"]
    assert info["siga"] == "Rastr_for_Win"
    descriptors = {table["namv"]: table for table in tables["tabl"]}
    required_tables = ("node", "vetv", "com_regim", "polin")
    assert set(required_tables) <= tables.keys() & descriptors.keys()
    storage_names = (field["name2"] for table in tables["tabl"] for field in table["fields"])
    assigned_ids = [int(name[2:]) for name in storage_names if re.fullmatch(r"_a[0-9]+", name)]
    assert assigned_ids
    assert info["intcount"] > max(assigned_ids)
    assert descriptors["node"]["key"] == "ny"
    assert descriptors["vetv"]["key"] == "ip,iq,np"
    data = {}
    for name in required_tables:
        field_names = {field["name2"]: field["name"] for field in descriptors[name]["fields"]}
        assert len(field_names) == len(descriptors[name]["fields"])
        data[name] = [{field_names[key]: value for key, value in row.items()} for row in tables[name]]
    return data, descriptors


def test_native_rg2_preserves_node_and_branch_parameters(tmp_path, monkeypatch):
    slack = Bus(10, 110, BusType.VD, 0, 0, 0, 0, 0, 0, 112, 0, 0)
    pv = Bus(20, 110, BusType.PV, 7, 3, 30, 2, -10, 20, 113, 0, 0)
    fixed_min = Bus(30, 10, BusType.PQ, 8, 4, 5, -3, -3, 7, 10.5, 2e-6, -3e-6)
    max_id = 2**31 - 1
    pq = Bus(max_id, 10, BusType.PQ, 2.25, 1.75, 0, 0, 0, 0, 10, 0, 0)
    fixed_max = Bus(50, 10, BusType.PQ, 3, 1, 5, 7, -3, 7, 10.5, 0, 0)
    grid = Grid(
        [slack, pv, fixed_min, pq, fixed_max],
        [
            Line(slack, pv, 1, 2, 4e-6, -5e-6, 1),
            Line(pv, slack, 3, 4, 0, 0, 1),
            Line(pv, fixed_min, 5, 6, 2e-6, 3e-6, 10 / 110),
            Line(fixed_min, pv, 7, 8, 1e-6, -2e-6, 11),
            Line(fixed_min, pq, 1.25, 3.75, 0, 0, 1),
            Line(fixed_max, pq, 3, 8, 0, 0, 1),
        ],
    )
    destination = tmp_path / "Схема.RG2"
    destination.write_bytes(b"previous file")

    def unexpected_external_call(*args, **kwargs):
        pytest.fail("RG2 export started an external process or accessed the Windows registry")

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "Popen", unexpected_external_call)
        patch.setattr(os, "system", unexpected_external_call)
        if os.name == "nt":
            import winreg

            patch.setattr(os, "startfile", unexpected_external_call)
            patch.setattr(winreg, "OpenKey", unexpected_external_call)
            patch.setattr(winreg, "QueryValueEx", unexpected_external_call)
        assert export_grid_to_rg2(grid, destination) == destination

    tables, descriptors = read_rg2(destination)
    (settings,) = tables["com_regim"]
    assert tables["polin"] == []
    assert settings["it_max"] > 0
    assert all(isfinite(settings[epsilon]) and settings[epsilon] > 0 for epsilon in ("neb_p", "neb_q"))
    for table, names in (("node", ("gsh", "bsh")), ("vetv", ("g", "b"))):
        metadata = {field["name"]: field for field in descriptors[table]["fields"]}
        for name in names:
            assert metadata[name]["mash"] == 1e6
            assert metadata[name]["unit"] == "мкСм"
    node_columns = ("ny", "tip", "uhom", "pn", "qn", "pg", "qg", "qmin", "qmax", "vzd", "vras", "gsh", "bsh")
    assert [tuple(row[column] for column in node_columns) for row in tables["node"]] == [
        (10, 0, 110, 0, 0, 0, 0, 0, 0, 112, 112, 0, 0),
        (20, 2, 110, 7, 3, 30, 2, -10, 20, 113, 0, 0, 0),
        (30, 1, 10, 8, 4, 5, -3, -3, 7, 0, 0, 2e-6, -3e-6),
        (max_id, 1, 10, 2.25, 1.75, 0, 0, 0, 0, 0, 0, 0, 0),
        (50, 1, 10, 3, 1, 5, 7, -3, 7, 0, 0, 0, 0),
    ]
    branch_columns = ("ip", "iq", "np", "r", "x", "g", "b", "ktr")
    assert [tuple(row[column] for column in branch_columns) for row in tables["vetv"]] == [
        (10, 20, 1, 1, 2, 4e-6, -5e-6, 0),
        (20, 10, 2, 3, 4, 0, 0, 0),
        (20, 30, 1, 5, 6, 2e-6, 3e-6, 10 / 110),
        (30, 20, 2, 7, 8, 1e-6, -2e-6, 11),
        (30, max_id, 1, 1.25, 3.75, 0, 0, 0),
        (50, max_id, 1, 3, 8, 0, 0, 0),
    ]
    assert [row["tip"] for row in tables["vetv"]] == [0, 0, 1, 1, 0, 0]
    assert all(row["sta"] == 0 for name in ("node", "vetv") for row in tables[name])
    assert fixed_min.v_inst == 10.5
    assert list(tmp_path.iterdir()) == [destination]


def test_native_rg2_honors_explicit_unity_ratio_transformer(tmp_path):
    start = make_bus(1, 110.0, BusType.VD)
    end = make_bus(2, 110.0, BusType.PQ)
    ordinary = Line(start, end, 1, 2, 0, 0, 1 + 1e-12)
    transformer = Line(start, end, 3, 4, 1e-5, -2e-5, 1, kind=BranchKind.TRANSFORMER)
    destination = export_grid_to_rg2(Grid([start, end], [ordinary, transformer]), tmp_path / "unity.rg2")

    tables, descriptors = read_rg2(destination)
    (metadata,) = (field for field in descriptors["vetv"]["fields"] if field["name"] == "tip")
    labels = metadata["nameref"].split("|")
    assert [(labels[row["tip"]], row["ktr"]) for row in tables["vetv"]] == [("ЛЭП", 0), ("Тр-р", 1)]


@pytest.mark.parametrize(
    ("length", "lengths"),
    [
        (200, (200,)),
        (550, (100, 100, 100, 100, 100, 50)),
        (600, (100,) * 6),
    ],
)
def test_rg2_exports_nominal_sections_and_unloaded_nodes_per_circuit(tmp_path, length, lengths):
    start = make_bus(1, 750, BusType.VD)
    end = make_bus(2**31 - 1, 750, BusType.PQ)
    passport = OVERHEAD_750_KV[0]
    z, y = passport_pi(passport, length, 2e-8)
    circuits = [
        Line(
            start, end, z.real, z.imag, y.real, -y.imag, 1.0, passport=passport, length_km=length, circuit_id=identifier
        )
        for identifier in (1, 2)
    ]
    grid = Grid([start, end], circuits)
    filename = export_grid_to_rg2(grid, tmp_path / "sections.rg2")
    tables, descriptors = read_rg2(filename)
    assert descriptors["vetv"]["key"] == "ip,iq,np"
    nodes = tables["node"]
    assert [row["ny"] for row in nodes[:2]] == [start.id, end.id]
    internal_nodes = nodes[2:]
    assert len(internal_nodes) == 2 * (len(lengths) - 1)
    ids = {row["ny"] for row in nodes}
    assert len(ids) == len(nodes)
    assert all(1 <= identifier <= 2**31 - 1 for identifier in ids)
    for row in internal_nodes:
        assert row["uhom"] == 750 and row["sta"] == 0 and row["tip"] == 1
        assert all(row[field] == 0 for field in ("pn", "qn", "pg", "qg", "gsh", "bsh"))

    segments = tables["vetv"]
    assert len(segments) == 2 * len(lengths)
    for offset in (0, len(lengths)):
        rows = segments[offset : offset + len(lengths)]
        assert rows[0]["ip"] == start.id and rows[-1]["iq"] == end.id
        assert [row["iq"] for row in rows[:-1]] == [row["ip"] for row in rows[1:]]
        assert all(row["tip"] == row["sta"] == row["ktr"] == 0 for row in rows)
        for row, distance in zip(rows, lengths, strict=True):
            section_z, section_y = passport_pi(passport, distance, 2e-8)
            assert complex(row["r"], row["x"]) == pytest.approx(section_z)
            assert complex(row["g"], -row["b"]) == pytest.approx(section_y)
    assert {row["iq"] for row in segments[: len(lengths) - 1]}.isdisjoint(
        row["iq"] for row in segments[len(lengths) : -1]
    )
    assert grid.bus_list == [start, end]
    assert grid.line_list == circuits


@pytest.mark.parametrize("bus_count", [0, 1, 1000])
def test_native_rg2_handles_empty_single_and_large_grids(tmp_path, bus_count):
    if bus_count == 1000:
        grid = generate_grid(bus_count, get_profile("simple_110"), seed=42)
    else:
        buses = [Bus(1, 110, BusType.VD, 0, 0, 0, 0, 0, 0, 112, 0, 0)] if bus_count else []
        grid = Grid(buses, [])

    output = export_grid_to_rg2(grid, tmp_path / "сеть.rg2")
    tables, _ = read_rg2(output)
    assert [row["ny"] for row in tables["node"]] == [bus.id for bus in grid.bus_list]
    assert [(row["ip"], row["iq"]) for row in tables["vetv"]] == [
        (line.start_bus.id, line.end_bus.id) for line in grid.line_list
    ]


@pytest.mark.parametrize(
    "field, value",
    [("p_load", float("nan")), ("b_sh", float("inf")), ("id", 0), ("id", 2**31)],
)
def test_invalid_node_data_preserves_existing_file(tmp_path, field, value):
    grid = generate_grid(2, get_profile("simple_110"), seed=42)
    setattr(grid.bus_list[0], field, value)
    output = tmp_path / "existing.rg2"
    output.write_bytes(b"existing")
    with pytest.raises(ValueError):
        export_grid_to_rg2(grid, output)
    assert output.read_bytes() == b"existing"
    assert list(tmp_path.iterdir()) == [output]


@pytest.mark.parametrize("invalid", ["duplicate_node", "missing_node", "nonfinite_branch"])
def test_rejects_invalid_topology_or_branch_values(tmp_path, invalid):
    grid = generate_grid(2, get_profile("simple_110"), seed=42)
    if invalid == "duplicate_node":
        grid.bus_list[1].id = grid.bus_list[0].id
    elif invalid == "missing_node":
        grid.line_list[0].end_bus = make_bus(99, 110.0, BusType.PQ)
    else:
        grid.line_list[0].x = float("-inf")
    with pytest.raises(ValueError):
        export_grid_to_rg2(grid, tmp_path / "grid.rg2")
    assert not list(tmp_path.iterdir())


def test_failed_replace_preserves_existing_rg2(tmp_path, monkeypatch):
    destination = tmp_path / "grid.rg2"
    destination.write_bytes(b"previous file")

    def reject_replace(source, target):
        assert Path(target) == destination
        assert Path(source).read_bytes().startswith(b"JL\x1a")
        assert destination.read_bytes() == b"previous file"
        raise PermissionError("File is locked")

    monkeypatch.setattr(Path, "replace", reject_replace)
    with pytest.raises(PermissionError, match="locked"):
        export_grid_to_rg2(Grid([], []), destination)
    assert destination.read_bytes() == b"previous file"
    assert list(tmp_path.iterdir()) == [destination]


def test_export_requires_rg2_extension(tmp_path):
    with pytest.raises(ValueError, match=r"\.rg2"):
        export_grid_to_rg2(Grid([], []), tmp_path / "grid.xlsx")
