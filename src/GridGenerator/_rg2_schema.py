"""Столбцы, ключи и метаданные расчётных таблиц RastrWin3 RG2.

Идентификаторы полей и их масштаб в интерфейсе отделены от бинарной
записи MetaKit. Входные значения передаются в физических единицах.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from GridGenerator._rg2_metakit import View, serialize

_Row = Mapping[str, int | float | str]
_DEGREES_PER_RADIAN = math.degrees(1.0)


@dataclass(frozen=True)
class _Field:
    """Описание поля и единиц его отображения в RastrWin3."""

    name: str
    number: int
    title: str
    type: int = 1
    unit: str = ""
    scale: float = 1.0
    reference: str = ""

    @property
    def storage_name(self) -> str:
        return f"_a{self.number}"

    def metadata(self) -> tuple:
        """Возвращает строку справочника столбцов в порядке полей RG2."""
        precision = 3 if self.type == 1 else 0
        return (
            self.name,
            self.storage_name,
            self.type,
            10,
            precision,
            self.title,
            "",
            0,
            0,
            self.reference,
            self.title,
            0.0,
            0.0,
            self.scale,
            "",
            0,
            "",
            0,
            self.unit,
        )


_NODE = (
    _Field("ny", 297637, "Номер", 0),
    _Field("name", 297638, "Название", 2),
    _Field("sta", 297643, "Состояние", 3, reference="2"),
    _Field("tip", 297644, "Тип", 4, reference="База|Нагр|Ген|Ген+|Ген-"),
    _Field("uhom", 297645, "U_ном", unit="кВ"),
    _Field("pg", 297646, "P_г", unit="МВт"),
    _Field("qg", 297647, "Q_г", unit="Мвар"),
    _Field("pn", 297648, "P_н", unit="МВт"),
    _Field("qn", 297649, "Q_н", unit="Мвар"),
    _Field("gsh", 297650, "G_ш", unit="мкСм", scale=1e6),
    _Field("bsh", 297651, "B_ш", unit="мкСм", scale=1e6),
    _Field("vzd", 297652, "V_зд", unit="кВ"),
    _Field("qmax", 297653, "Q_max", unit="Мвар"),
    _Field("qmin", 297654, "Q_min", unit="Мвар"),
    _Field("vras", 297657, "V", unit="кВ"),
    _Field("delta", 297658, "Delta", unit="град", scale=_DEGREES_PER_RADIAN),
    # Служебные поля расчёта со значениями по умолчанию.
    _Field("na", 297639, "Район", 0),
    _Field("nsx", 297641, "Номер СХН", 0, reference="polin[nsx]"),
    _Field("sel", 297642, "Отметка", 3),
    _Field("umax", 297655, "U_max", unit="кВ"),
    _Field("umin", 297656, "U_min", unit="кВ"),
    _Field("kct", 297660, "Kct"),
    _Field("pg_max", 297661, "Pг_max", unit="МВт"),
    _Field("pg_min", 297662, "Pг_min", unit="МВт"),
    _Field("pg_nom", 297663, "Pг_ном", unit="МВт"),
    _Field("nrk", 297664, "Номер реактора", 0),
    _Field("brk", 297665, "B реактора", unit="мкСм", scale=1e6),
    _Field("grk", 297666, "G реактора", unit="мкСм", scale=1e6),
    _Field("reg_q", 297683, "Регулирование Q", 3),
    _Field("nf", 1715880111, "nf", 0),
    _Field("rang", 1920130567, "Ранг", 0),
)

_BRANCH = (
    _Field("ip", 297703, "N_нач", 0, reference="node[ny]"),
    _Field("iq", 297704, "N_кон", 0, reference="node[ny]"),
    _Field("np", 297705, "N_п", 0),
    _Field("sta", 297707, "Состояние", 5, reference="2;(4, 5);"),
    _Field("tip", 297708, "Тип", 4, reference="ЛЭП|Тр-р|Выкл"),
    _Field("r", 297709, "R", unit="Ом"),
    _Field("x", 297710, "X", unit="Ом"),
    _Field("b", 297711, "B", unit="мкСм", scale=1e6),
    _Field("g", 297712, "G", unit="мкСм", scale=1e6),
    _Field("ktr", 297713, "Кт/r"),
    _Field("kti", 297727, "Кт/i"),
    # Служебные поля расчёта со значениями по умолчанию.
    _Field("sel", 297706, "Отметка", 3),
    _Field("kr_max", 297714, "Кт_max"),
    _Field("kr_min", 297715, "Кт_min"),
    _Field("na", 297718, "Район", 0),
    _Field("div", 297719, "К_дел"),
    _Field("ki_max", 297728, "Кт/i_max"),
    _Field("ki_min", 297729, "Кт/i_min"),
    _Field("nr_ip", 297730, "Реактор в начале", 0),
    _Field("sr_ip", 297731, "Состояние реактора в начале", 3),
    _Field("br_ip", 297732, "B реактора в начале", unit="мкСм", scale=1e6),
    _Field("gr_ip", 297733, "G реактора в начале", unit="мкСм", scale=1e6),
    _Field("nr_iq", 297734, "Реактор в конце", 0),
    _Field("sr_iq", 297735, "Состояние реактора в конце", 3),
    _Field("br_iq", 297736, "B реактора в конце", unit="мкСм", scale=1e6),
    _Field("gr_iq", 297737, "G реактора в конце", unit="мкСм", scale=1e6),
    _Field("b_ip", 297738, "B_ip", unit="мкСм", scale=1e6),
    _Field("b_iq", 297739, "B_iq", unit="мкСм", scale=1e6),
    _Field("g_ip", 297740, "G_ip", unit="мкСм", scale=1e6),
    _Field("g_iq", 297741, "G_iq", unit="мкСм", scale=1e6),
    _Field("reg_kt", 297758, "Регулирование Кт", 3),
)

# Для расчёта RastrWin нужны строка настроек и описание характеристик нагрузки.
# Сама таблица характеристик пуста, так как нагрузки заданы постоянной мощностью.
_SETTINGS = (
    _Field("nrge", 297859, "Номер", 0),
    _Field("neb_q", 297850, "dQ", unit="Мвар"),
    _Field("it_max", 297851, "Итерации", 0),
    _Field("dv_min", 297852, "dV-", unit="о.е."),
    _Field("dv_max", 297853, "dV+", unit="о.е."),
    _Field("dd_max", 297854, "dDelta", unit="град", scale=_DEGREES_PER_RADIAN),
    _Field("kfd", 297855, "kfd"),
    _Field("rr", 297856, "Учет частоты", 4, reference="Нет|Да"),
    _Field("wt", 297858, "dF", unit="%", scale=100.0),
    _Field("neb_p", 297849, "dP", unit="МВт"),
    _Field("start", 297860, "Стартовый алгоритм", 4, reference="Да|Нет"),
    _Field("flot", 297861, "Плоский старт", 4, reference="Нет|Да"),
    _Field("gen_p", 297863, "Генерация", 4, reference="Да|Нет|Только P|Только Q"),
)
_SETTINGS_ROW = {
    "neb_p": 1.0,
    "neb_q": 10.0,
    "it_max": 20,
    "flot": 1,
    "dv_min": 0.5,
    "dv_max": 2.0,
    "dd_max": 1.57079631344577,
}
_LOAD_CHARACTERISTIC = (
    _Field("nsx", 297838, "Номер СХН", 0),
    _Field("p0", 297848, "P0"),
    _Field("p1", 297839, "P1"),
    _Field("p2", 297840, "P2"),
    _Field("p3", 297841, "P3"),
    _Field("p4", 297842, "P4"),
    _Field("q0", 297843, "Q0"),
    _Field("q1", 297844, "Q1"),
    _Field("q2", 297845, "Q2"),
    _Field("q3", 297846, "Q3"),
    _Field("q4", 297847, "Q4"),
    _Field("umin", 1715880126, "U_min", unit="о.е."),
    _Field("frec", 1715880127, "Частота", unit="о.е."),
)

_INFO = View("info", (("siga", "S"), ("version", "I"), ("subversion", "I"), ("intcount", "I")))
_FIELDS = View(
    "fields",
    (
        ("name", "S"),
        ("name2", "S"),
        ("tip", "I"),
        ("width", "I"),
        ("prec", "I"),
        ("zag", "S"),
        ("formula", "S"),
        ("afor", "I"),
        ("xrm", "I"),
        ("nameref", "S"),
        ("desc", "S"),
        ("min", "D"),
        ("max", "D"),
        ("mash", "D"),
        ("backr", "S"),
        ("cash", "I"),
        ("redirect", "S"),
        ("exttreex", "I"),
        ("unit", "S"),
    ),
)
_TABLES = View(
    "tabl",
    (
        ("namv", "S"),
        ("key", "S"),
        ("desc", "S"),
        ("file", "S"),
        ("tipt", "I"),
        ("fields", _FIELDS),
    ),
)


def _view(name: str, fields: tuple[_Field, ...]) -> View:
    storage_types = {1: "D", 2: "S"}
    return View(name, tuple((field.storage_name, storage_types.get(field.type, "I")) for field in fields))


def write_rg2(nodes: Sequence[_Row], branches: Sequence[_Row]) -> bytes:
    """Собирает таблицы схемы и встраивает описания их полей в файл RastrWin3."""
    tables = []
    definitions = []
    schema = (
        ("node", "ny", "Узлы", 0, _NODE, nodes),
        ("vetv", "ip,iq,np", "Ветви", 0, _BRANCH, branches),
        ("com_regim", "nrge", "Параметры режима", 1, _SETTINGS, (_SETTINGS_ROW,)),
        ("polin", "nsx", "Характеристики нагрузки", 0, _LOAD_CHARACTERISTIC, ()),
    )
    for name, key, title, table_type, fields, rows in schema:
        view = _view(name, fields)
        tables.append(
            (view, tuple(tuple(row.get(field.name, "" if field.type == 2 else 0) for field in fields) for row in rows))
        )
        definitions.append((name, key, title, "режим.rg2", table_type, tuple(field.metadata() for field in fields)))
    # RastrWin использует счётчик при добавлении новых полей.
    next_id = max(field.number for _, _, _, _, fields, _ in schema for field in fields) + 1
    return serialize(
        (
            (_INFO, (("Rastr_for_Win", 1, 0, next_id),)),
            (_TABLES, tuple(definitions)),
            *tables,
        )
    )
