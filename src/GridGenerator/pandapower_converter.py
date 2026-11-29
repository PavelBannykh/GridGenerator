"""Convert Grid models in kV, MW/Mvar, ohms and siemens to pandapower.

Based on PyGridAnalysis/PandaPowerFlow/converter.py. This module depends only
on GridGenerator models and the optional ``pandapower`` dependency.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandapower as pp

from GridGenerator.model import Bus, BusType, Grid, Line

__all__ = ["ConversionMap", "grid_to_pandapower"]


@dataclass(slots=True)
class ConversionMap:
    """Indices linking the original objects to pandapower tables.

    ``line_to_pp`` contains indices in ``net.trafo`` for branches with
    ``is_transformer`` and in ``net.line`` for ordinary lines. Parallel
    branches each retain their own row. Original branch orientation is
    preserved in the model objects, even if pandapower orders a transformer
    from HV to LV.
    """

    bus_to_pp: dict[Bus, int] = field(default_factory=dict)
    pp_to_bus: dict[int, Bus] = field(default_factory=dict)
    line_to_pp: dict[Line, int] = field(default_factory=dict)


def grid_to_pandapower(
    grid: Grid, *, f_hz: float = 50.0, sn_mva: float = 100.0,
) -> tuple[pp.pandapowerNet, ConversionMap]:
    """Convert a grid without modifying it or running a power flow.

    The source must use physical units: kV, MW/Mvar, ohms and siemens.
    ``b < 0`` is capacitive; ``kt = U_end / U_start``. Transformer shunts
    are separate elements at the original start bus, preserving the model's
    one-sided shunt placement and both signs of reactive power.
    Ordinary lines use their physical length when available. Dividing branch
    totals by this length preserves their electrical parameters in
    pandapower's per-kilometre line data. Geometry-free models use a 1 km
    electrical equivalent. Each circuit has its own row and rated current.

    Args:
        grid: Source electrical grid, before any per-unit conversion.
        f_hz: Frequency used to convert line susceptance to capacitance.
        sn_mva: Network base power and reference transformer rating.

    Returns:
        ``(net, mapping)``. Run ``pandapower.runpp(net)`` to calculate the
        operating point. Conversion does not guarantee convergence or
        compliance with voltage, current or reactive-power limits.

    Raises:
        ValueError: Invalid frequency/base power, voltage or ratio; an
            ordinary line connects different nominal voltage levels; or
            a transformer has a negative series reactance.

    A line with no passport has an undefined current limit and loading
    percentage (NaN). Transformer ratings still use the reference base power.
    """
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
        if line.is_transformer and line.x < 0:
            raise ValueError("Transformer series reactance must be nonnegative")

    net = pp.create_empty_network(name="GridGenerator", f_hz=f_hz, sn_mva=sn_mva)
    mapping = ConversionMap()
    for bus in grid.bus_list:
        index = pp.create_bus(net, vn_kv=bus.u_nom, name=f"Bus {bus.id}")
        mapping.bus_to_pp[bus] = index
        mapping.pp_to_bus[index] = bus

    for bus in grid.bus_list:
        index = mapping.bus_to_pp[bus]
        if bus.type is BusType.VD:
            pp.create_ext_grid(net, index, vm_pu=bus.v_inst / bus.u_nom,
                               name=f"ExtGrid {bus.id}")
        elif bus.type in (BusType.PV, BusType.PVMIN, BusType.PVMAX):
            pp.create_gen(net, index, p_mw=bus.p_gen, vm_pu=bus.v_inst / bus.u_nom,
                          min_q_mvar=bus.q_min, max_q_mvar=bus.q_max,
                          name=f"Gen {bus.id}")
        elif bus.type is BusType.PQ and (bus.p_gen != 0 or bus.q_gen != 0):
            pp.create_sgen(net, index, p_mw=bus.p_gen, q_mvar=bus.q_gen,
                           name=f"SGen {bus.id}")
        if bus.p_load != 0 or bus.q_load != 0:
            pp.create_load(net, index, p_mw=bus.p_load, q_mvar=bus.q_load,
                           name=f"Load {bus.id}")
        _create_shunt(net, index, bus.g_sh, bus.b_sh, f"Shunt {bus.id}")

    routes = grid.routes
    for line in grid.line_list:
        start = mapping.bus_to_pp[line.start_bus]
        end = mapping.bus_to_pp[line.end_bus]
        if line.is_transformer:
            index = _create_transformer(net, line, start, end)
            # Keep the Gamma-equivalent shunt at the original start bus.
            # An internal pandapower magnetizing branch would change its
            # location and cannot preserve a capacitive shunt in pp 3.x.
            _create_shunt(net, start, line.g, line.b,
                          f"Trafo shunt {line.start_bus.id}-{line.end_bus.id}")
        else:
            route = routes.get(line.route_id) if line.route_id is not None else None
            length_km = line.length_km
            if length_km is None:
                length_km = route.length_km if route is not None else 1.0
            if not math.isfinite(length_km) or length_km <= 0:
                raise ValueError("Line length must be finite and positive")
            max_i_ka = line.ampacity_ka
            index = pp.create_line_from_parameters(
                net, from_bus=start, to_bus=end, length_km=length_km,
                r_ohm_per_km=line.r / length_km, x_ohm_per_km=line.x / length_km,
                c_nf_per_km=-line.b * 1e9 / (2 * math.pi * f_hz * length_km),
                g_us_per_km=line.g * 1e6 / length_km,
                max_i_ka=max_i_ka if max_i_ka is not None else math.nan,
                name=f"Line {line.start_bus.id}-{line.end_bus.id}",
            )
        mapping.line_to_pp[line] = index

    return net, mapping


def _create_shunt(net: pp.pandapowerNet, bus: int, g: float, b: float, name: str) -> None:
    if g == 0 and b == 0:
        return
    voltage = float(net.bus.at[bus, "vn_kv"])
    pp.create_shunt(net, bus, p_mw=g * voltage**2, q_mvar=b * voltage**2,
                    vn_kv=voltage, name=name)


def _create_transformer(net: pp.pandapowerNet, line: Line, start: int, end: int) -> int:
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

    z_base = vn_hv**2 / net.sn_mva
    tap_factor = ratio_lv_hv / (vn_lv / vn_hv)
    tap_kwargs = {}
    if not math.isclose(tap_factor, 1.0, rel_tol=0, abs_tol=1e-12):
        # A LV tap changes both ratio and LV-referred impedance in pandapower,
        # keeping the HV-referred impedance fixed, as required by this model.
        tap_kwargs = dict(
            tap_side="lv", tap_neutral=0, tap_pos=1 if tap_factor > 1 else -1,
            tap_step_percent=abs(tap_factor - 1) * 100, tap_changer_type="Ratio",
        )
    return pp.create_transformer_from_parameters(
        net, hv_bus=hv, lv_bus=lv, sn_mva=net.sn_mva,
        vn_hv_kv=vn_hv, vn_lv_kv=vn_lv,
        vkr_percent=r_hv / z_base * 100,
        vk_percent=math.hypot(r_hv, x_hv) / z_base * 100,
        pfe_kw=0.0, i0_percent=0.0,
        name=f"Trafo {line.start_bus.id}-{line.end_bus.id}", **tap_kwargs,
    )
