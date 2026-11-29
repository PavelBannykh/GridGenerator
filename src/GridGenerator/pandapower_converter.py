"""Convert Grid models in kV, MW/Mvar, ohms and siemens to pandapower.

Based on PyGridAnalysis/PandaPowerFlow/converter.py. This module depends only
on GridGenerator models and the optional ``pandapower`` dependency.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from types import ModuleType
from typing import TYPE_CHECKING

from GridGenerator.line_equivalents import line_sections_km
from GridGenerator.model import Bus, BusType, Grid, Line
from GridGenerator.optional_dependencies import import_optional

if TYPE_CHECKING:
    import pandapower as pp

    from GridGenerator.reactive import TapChanger

__all__ = ["ConversionMap", "grid_to_pandapower"]


@dataclass(slots=True)
class _TransformerElements:
    branches: list[Line] = field(default_factory=list)
    shunts: list[int] = field(default_factory=list)
    star_bus: int | None = None


@dataclass(slots=True)
class ConversionMap:
    """Indices linking the original objects to pandapower tables.

    ``line_to_pp`` contains indices in ``net.trafo`` for branches with
    ``is_transformer`` and in ``net.line`` for ordinary lines. For a split
    circuit it points to the first section. ``line_to_pp_sections`` lists
    every ordinary section in the original branch orientation. Parallel
    branches each retain their own row. Original branch orientation is
    preserved in the model objects, even if pandapower orders a transformer
    from HV to LV.
    """

    bus_to_pp: dict[Bus, int] = field(default_factory=dict)
    pp_to_bus: dict[int, Bus] = field(default_factory=dict)
    line_to_pp: dict[Line, int] = field(default_factory=dict)
    line_shunt_to_pp: dict[Line, int] = field(default_factory=dict)
    _transformers: dict[int, _TransformerElements] = field(default_factory=dict, repr=False)
    reactor_to_pp: dict[int, int] = field(default_factory=dict)
    capacitor_to_pp: dict[int, int] = field(default_factory=dict)
    tap_changer_to_pp: dict[int, tuple[int, ...]] = field(default_factory=dict)
    line_to_pp_sections: dict[Line, tuple[int, ...]] = field(default_factory=dict)
    pp_line_to_line: dict[int, Line] = field(default_factory=dict)
    section_bus_indices: set[int] = field(default_factory=set)

    def set_line_in_service(self, net: pp.pandapowerNet, line: Line, in_service: bool) -> None:
        """Switch an ordinary circuit and its dedicated intermediate buses."""
        sections = self.line_to_pp_sections[line]
        net.line.loc[list(sections), "in_service"] = in_service
        if len(sections) > 1:
            internal_buses = net.line.loc[list(sections[1:]), "from_bus"]
            net.bus.loc[internal_buses, "in_service"] = in_service

    def transformer_branches(self, equipment_id: int) -> tuple[Line, ...]:
        """Return all source branches of one apparatus."""
        return tuple(self._transformers[equipment_id].branches)

    def set_transformer_in_service(
        self,
        net: pp.pandapowerNet,
        equipment_id: int,
        in_service: bool,
    ) -> None:
        """Switch an apparatus and all its equivalent branches and shunts."""
        elements = self._transformers[equipment_id]
        net.trafo.loc[[self.line_to_pp[line] for line in elements.branches], "in_service"] = in_service
        if elements.shunts:
            net.shunt.loc[elements.shunts, "in_service"] = in_service
        if elements.star_bus is not None:
            net.bus.at[elements.star_bus, "in_service"] = in_service


def grid_to_pandapower(
    grid: Grid,
    *,
    f_hz: float = 50.0,
    sn_mva: float = 100.0,
) -> tuple[pp.pandapowerNet, ConversionMap]:
    """Convert a grid without modifying it or running a power flow.

    The source must use physical units: kV, MW/Mvar, ohms and siemens.
    ``b < 0`` is capacitive; ``kt = U_end / U_start``. Transformer shunts
    are separate elements at the original start bus, preserving the model's
    one-sided shunt placement and both signs of reactive power.
    Ordinary lines use their physical length when available. Dividing branch
    totals by this length preserves their electrical parameters in
    pandapower's per-kilometre line data. Geometry-free models use a 1 km
    electrical equivalent. Long circuits that exceed the nominal pi error
    limits use nominal 100 km sections and one final remainder if needed.
    Every section uses the physical circuit's per-kilometre parameters and
    rated current. Intermediate buses exist only in the converted network.

    Args:
        grid: Source electrical grid, before any per-unit conversion.
        f_hz: Frequency used to convert line susceptance to capacitance.
        sn_mva: Network base power. Transformer nameplate ratings are independent.

    Returns:
        ``(net, mapping)``. Run ``pandapower.runpp(net)`` to calculate the
        operating point. Conversion does not guarantee convergence or
        compliance with voltage, current or reactive-power limits.

    Raises:
        MissingDependencyError: pandapower is absent from the current interpreter.
        ValueError: Invalid frequency/base power, voltage or ratio; an
            ordinary line connects different nominal voltage levels; or
            a transformer has a negative series reactance.

    Unrated lines and legacy transformers have undefined loading (NaN).
    A three-winding transformer is converted to three winding equivalents
    using their individual nameplate ratings.
    """
    pp = import_optional("pandapower", "pandapower")
    for name, value in (("f_hz", f_hz), ("sn_mva", sn_mva)):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")
    for bus in grid.bus_list:
        if not math.isfinite(bus.u_nom) or bus.u_nom <= 0:
            raise ValueError(f"Bus {bus.id}: nominal voltage must be finite and positive")
    for line in grid.line_list:
        if not math.isfinite(line.kt) or line.kt <= 0:
            raise ValueError("Transformer ratio kt must be finite and positive")
        if not line.is_transformer and line.start_bus.u_nom != line.end_bus.u_nom:
            raise ValueError("An ordinary line must connect equal nominal voltages")
        if line.is_transformer and line.winding_group_id is None and line.x < 0:
            raise ValueError("Transformer series reactance must be nonnegative")

    net = pp.create_empty_network(name="GridGenerator", f_hz=f_hz, sn_mva=sn_mva)
    mapping = ConversionMap()
    plan = grid.reactive_plan
    taps = {tap.equipment_id: tap for tap in plan.tap_changers} if plan else {}
    for bus in grid.bus_list:
        index = pp.create_bus(net, vn_kv=bus.u_nom, name=f"Bus {bus.id}")
        mapping.bus_to_pp[bus] = index
        mapping.pp_to_bus[index] = bus

    for bus in grid.bus_list:
        index = mapping.bus_to_pp[bus]
        if bus.type is BusType.VD:
            pp.create_ext_grid(net, index, vm_pu=bus.v_inst / bus.u_nom, name=f"ExtGrid {bus.id}")
        elif bus.type in (BusType.PV, BusType.PVMIN, BusType.PVMAX):
            pp.create_gen(
                net,
                index,
                p_mw=bus.p_gen,
                vm_pu=bus.v_inst / bus.u_nom,
                min_q_mvar=bus.q_min,
                max_q_mvar=bus.q_max,
                name=f"Gen {bus.id}",
            )
        elif bus.type is BusType.PQ and (bus.p_gen != 0 or bus.q_gen != 0):
            pp.create_sgen(net, index, p_mw=bus.p_gen, q_mvar=bus.q_gen, name=f"SGen {bus.id}")
        if bus.p_load != 0 or bus.q_load != 0:
            pp.create_load(net, index, p_mw=bus.p_load, q_mvar=bus.q_load, name=f"Load {bus.id}")
        _create_shunt(pp, net, index, bus.g_sh, bus.b_sh, f"Shunt {bus.id}")

    if plan is not None:
        bus_indices = {bus.id: index for bus, index in mapping.bus_to_pp.items()}
        for banks, indices, sign, label in (
            (plan.reactors, mapping.reactor_to_pp, 1, "Reactor"),
            (plan.capacitors, mapping.capacitor_to_pp, -1, "Capacitor"),
        ):
            for bank in banks:
                indices[bank.bus_id] = pp.create_shunt(
                    net,
                    bus_indices[bank.bus_id],
                    p_mw=0.0,
                    q_mvar=sign * bank.step_mvar,
                    step=bank.initial_steps,
                    max_step=bank.max_steps,
                    name=f"{label} {bank.bus_id}",
                )

    routes = grid.routes
    for line in grid.line_list:
        start = mapping.bus_to_pp[line.start_bus]
        end = mapping.bus_to_pp[line.end_bus]
        if line.is_transformer:
            tap = taps.get(line.equipment_id)
            tap_side = tap.side if tap is not None else None
            if tap is not None and line.winding_group_id is not None:
                # Star-equivalent windings are ordered from their terminal to the star.
                winding = tap.winding_index
                if winding is None:
                    winding = 0 if tap.side == "hv" else 2
                if line.winding_index != winding:
                    tap = None
                else:
                    tap_side = "hv" if line.start_bus.u_nom >= line.end_bus.u_nom else "lv"
            index = _create_transformer(pp, net, line, start, end, tap=tap, tap_side=tap_side)
            if tap is not None:
                mapping.tap_changer_to_pp[tap.equipment_id] = (
                    *mapping.tap_changer_to_pp.get(tap.equipment_id, ()),
                    index,
                )
            # Keep the Gamma-equivalent shunt at the original start bus.
            # An internal pandapower magnetizing branch would change its
            # location and cannot preserve a capacitive shunt in pp 3.x.
            shunt = _create_shunt(
                pp,
                net,
                start,
                line.g,
                line.b,
                f"Trafo shunt {line.start_bus.id}-{line.end_bus.id}",
                equipment_id=line.equipment_id,
            )
            if shunt is not None:
                mapping.line_shunt_to_pp[line] = shunt
            if line.equipment_id is not None:
                elements = mapping._transformers.setdefault(line.equipment_id, _TransformerElements())
                elements.branches.append(line)
                if shunt is not None:
                    elements.shunts.append(shunt)
        else:
            route = routes.get(line.route_id) if line.route_id is not None else None
            length_km = line.length_km
            if length_km is None:
                length_km = route.length_km if route is not None else 1.0
            if not math.isfinite(length_km) or length_km <= 0:
                raise ValueError("Line length must be finite and positive")
            index = _create_line_sections(pp, net, mapping, line, start, end, length_km, f_hz)
        mapping.line_to_pp[line] = index

    for equipment_id, group in grid.transformer_groups.items():
        mapping._transformers[equipment_id].star_bus = mapping.bus_to_pp[group.star_bus]

    return net, mapping


def _create_line_sections(
    backend: ModuleType,
    net: pp.pandapowerNet,
    mapping: ConversionMap,
    line: Line,
    start: int,
    end: int,
    length_km: float,
    f_hz: float,
) -> int:
    lengths = line_sections_km(line, length_km)
    base_name = f"Line {line.start_bus.id}-{line.end_bus.id}"
    identifiers = {}
    if line.circuit_id is not None:
        identifiers["circuit_id"] = line.circuit_id
    if line.route_id is not None:
        identifiers["route_id"] = line.route_id
    per_km = dict(
        r_ohm_per_km=line.r / length_km,
        x_ohm_per_km=line.x / length_km,
        c_nf_per_km=-line.b * 1e9 / (2 * math.pi * f_hz * length_km),
        g_us_per_km=line.g * 1e6 / length_km,
        max_i_ka=line.ampacity_ka if line.ampacity_ka is not None else math.nan,
    )
    sections = []
    segment_start = start
    for segment, length in enumerate(lengths, start=1):
        segment_end, name = end, base_name
        metadata = identifiers
        if len(lengths) > 1:
            name = f"{base_name} section {segment}/{len(lengths)}"
            metadata = dict(identifiers, section_index=segment, section_count=len(lengths))
            if segment < len(lengths):
                segment_end = backend.create_bus(net, vn_kv=line.start_bus.u_nom, name=f"{name} end")
                mapping.section_bus_indices.add(segment_end)
        index = backend.create_line_from_parameters(
            net,
            from_bus=segment_start,
            to_bus=segment_end,
            length_km=length,
            name=name,
            **per_km,
            **metadata,
        )
        sections.append(index)
        mapping.pp_line_to_line[index] = line
        segment_start = segment_end
    mapping.line_to_pp_sections[line] = tuple(sections)
    return sections[0]


def _create_shunt(
    backend: ModuleType,
    net: pp.pandapowerNet,
    bus: int,
    g: float,
    b: float,
    name: str,
    *,
    equipment_id: int | None = None,
) -> int | None:
    if g == 0 and b == 0:
        return None
    voltage = float(net.bus.at[bus, "vn_kv"])
    return backend.create_shunt(
        net,
        bus,
        p_mw=g * voltage**2,
        q_mvar=b * voltage**2,
        vn_kv=voltage,
        name=name,
        **({"equipment_id": equipment_id} if equipment_id is not None else {}),
    )


def _create_transformer(
    backend: ModuleType,
    net: pp.pandapowerNet,
    line: Line,
    start: int,
    end: int,
    *,
    tap: TapChanger | None = None,
    tap_side: str | None = None,
) -> int:
    """Preserve start-referred impedance and the actual voltage ratio."""
    if line.start_bus.u_nom >= line.end_bus.u_nom:
        hv, lv = start, end
        vn_hv, vn_lv = line.start_bus.u_nom, line.end_bus.u_nom
        r_hv, x_hv = line.r, line.x
        ratio_lv_hv = line.kt
    else:
        hv, lv = end, start
        vn_hv, vn_lv = line.end_bus.u_nom, line.start_bus.u_nom
        # Reversing the model refers its impedance to the opposite side.
        r_hv, x_hv = line.r * line.kt**2, line.x * line.kt**2
        ratio_lv_hv = 1.0 / line.kt

    passport = line.transformer_passport
    rated_mva = line.rated_mva
    if passport is not None:
        vn_hv = passport.nominal_kv[0]
        vn_lv = passport.nominal_kv[line.winding_index if line.winding_index is not None else 1]
    # Legacy rows use a valid reference base solely to represent impedance.
    # A missing derating factor prevents a fictitious loading percentage.
    transformer_base_mva = rated_mva if rated_mva is not None else net.sn_mva
    z_base = vn_hv**2 / transformer_base_mva
    tap_factor = ratio_lv_hv / (vn_lv / vn_hv)
    tap_kwargs = {}
    if not math.isclose(tap_factor, 1.0, rel_tol=0, abs_tol=1e-12):
        # A LV tap changes both ratio and LV-referred impedance in pandapower,
        # keeping the HV-referred impedance fixed, as required by this model.
        tap_kwargs = dict(
            tap_side="lv",
            tap_neutral=0,
            tap_pos=1 if tap_factor > 1 else -1,
            tap_step_percent=abs(tap_factor - 1) * 100,
            tap_changer_type="Ratio",
        )
    if tap is not None:
        # Use a separate fixed tap for the difference between nameplate and network kV.
        tap_kwargs = {key.replace("tap_", "tap2_", 1): value for key, value in tap_kwargs.items()}
        tap_kwargs.update(
            tap_side=tap_side,
            tap_pos=tap.initial_position,
            tap_neutral=tap.neutral,
            tap_min=tap.min_position,
            tap_max=tap.max_position,
            tap_step_percent=tap.step_percent,
            tap_changer_type="Ratio",
        )
    return backend.create_transformer_from_parameters(
        net,
        hv_bus=hv,
        lv_bus=lv,
        sn_mva=transformer_base_mva,
        vn_hv_kv=vn_hv,
        vn_lv_kv=vn_lv,
        vkr_percent=r_hv / z_base * 100,
        vk_percent=math.copysign(math.hypot(r_hv, x_hv), x_hv) / z_base * 100,
        df=1.0 if rated_mva is not None else math.nan,
        pfe_kw=0.0,
        i0_percent=0.0,
        name=f"Trafo {line.start_bus.id}-{line.end_bus.id}",
        **({"equipment_id": line.equipment_id} if line.equipment_id is not None else {}),
        **tap_kwargs,
    )
