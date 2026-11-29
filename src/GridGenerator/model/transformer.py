"""Представление трёхобмоточного аппарата с общей звездой."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from GridGenerator.model.bus import Bus
from GridGenerator.model.enum_set import BusType
from GridGenerator.model.line import BranchKind, Line

if TYPE_CHECKING:
    from GridGenerator.transformer_catalog import TransformerPassport


@dataclass(frozen=True, slots=True)
class ThreeWindingTransformer:
    """Аппарат, три ветви которого отключаются как одна группа."""

    equipment_id: int
    site_id: int
    passport: TransformerPassport
    star_bus: Bus
    terminals: tuple[Bus, Bus, Bus]
    branches: tuple[Line, Line, Line]


def winding_voltages_match(model_kv: tuple[float, ...], passport_kv: tuple[float, ...]) -> bool:
    """Допускает отличие номинала сети от паспортного напряжения обмотки."""
    return len(model_kv) == len(passport_kv) and all(
        math.isclose(actual, rated, rel_tol=0.12) for actual, rated in zip(model_kv, passport_kv, strict=True)
    )


def create_three_winding_transformer(
    high: Bus,
    medium: Bus,
    low: Bus,
    passport: TransformerPassport,
    *,
    star_bus_id: int,
    equipment_id: int,
) -> ThreeWindingTransformer:
    """Воспроизводит все попарные испытания КЗ на общей базе ВН."""
    terminals = high, medium, low
    if len(passport.nominal_kv) != 3:
        raise ValueError("A complete transformer requires a three-winding passport")
    if not high.u_nom > medium.u_nom > low.u_nom > 0 or len(set(terminals)) != 3:
        raise ValueError("Transformer terminals must be distinct and ordered by decreasing voltage")
    if not winding_voltages_match(tuple(bus.u_nom for bus in terminals), passport.nominal_kv):
        raise ValueError("Transformer terminal voltage classes do not match its passport")
    if high.site_id is None or any(bus.site_id != high.site_id for bus in terminals):
        raise ValueError("Three-winding terminals must share a physical site")

    star = Bus(star_bus_id, high.u_nom, BusType.PQ, 0, 0, 0, 0, 0, 0, 0, 0, 0, site_id=high.site_id)
    star_impedances = passport.star_impedances_ohm(reference_kv=high.u_nom)
    shunt_g, shunt_b = passport.shunt_siemens(reference_kv=high.u_nom)
    branches = []
    for index, (terminal, impedance_hv) in enumerate(zip(terminals, star_impedances, strict=True)):
        impedance = impedance_hv * (terminal.u_nom / high.u_nom) ** 2
        branch = Line(
            terminal,
            star,
            impedance.real,
            impedance.imag,
            shunt_g if index == 0 else 0.0,
            shunt_b if index == 0 else 0.0,
            high.u_nom / terminal.u_nom,
            kind=BranchKind.TRANSFORMER,
            equipment_id=equipment_id,
            site_id=high.site_id,
            transformer_passport=passport,
            winding_group_id=equipment_id,
            winding_index=index,
        )
        branches.append(branch)
    return ThreeWindingTransformer(
        equipment_id, high.site_id, passport, star, terminals, (branches[0], branches[1], branches[2])
    )
