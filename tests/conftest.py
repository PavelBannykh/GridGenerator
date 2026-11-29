"""Shared builders and electrical grid snapshots for the test suite."""

from dataclasses import asdict, fields, is_dataclass
import hashlib
import json
from types import MemberDescriptorType

from GridGenerator.model import Bus


SNAPSHOT_FORMAT = "grid-parameters-v10"
SNAPSHOT_SIGNIFICANT_DIGITS = 12


def make_bus(number, voltage, kind, *, p_load=0.0, q_load=0.0):
    return Bus(
        number,
        voltage,
        kind,
        p_load=p_load,
        q_load=q_load,
        p_gen=0.0,
        q_gen=0.0,
        q_min=-10.0,
        q_max=10.0,
        v_inst=voltage,
        g_sh=0.0,
        b_sh=0.0,
    )


def _instance_parameters(instance):
    if is_dataclass(instance):
        return {field.name: getattr(instance, field.name) for field in fields(instance)}
    values = dict(getattr(instance, "__dict__", {}))
    for cls in type(instance).__mro__:
        values.update(
            (name, slot.__get__(instance))
            for name, slot in vars(cls).items()
            if isinstance(slot, MemberDescriptorType) and hasattr(instance, name)
        )
    return values


def snapshot(grid):
    """Capture electrical parameters and physical geometry without display positions."""
    buses = [dict(_instance_parameters(bus), type=bus.type.name) for bus in grid.bus_list]
    lines = []
    for line in grid.line_list:
        values = _instance_parameters(line)
        values["start_bus"] = line.start_bus.id
        values["end_bus"] = line.end_bus.id
        if line.passport is not None:
            values["passport"] = asdict(line.passport)
        if line.transformer_passport is not None:
            values["transformer_passport"] = asdict(line.transformer_passport)
        lines.append(values)
    sites = [
        dict(_instance_parameters(site), roles=sorted(role.value for role in site.roles))
        for _, site in sorted(grid.sites.items())
    ]
    routes = [
        dict(_instance_parameters(route), length_km=route.length_km, role=route.role.value if route.role else None)
        for _, route in sorted(grid.routes.items())
    ]
    groups = [
        {
            "equipment_id": group.equipment_id,
            "site_id": group.site_id,
            "star_bus": group.star_bus.id,
            "terminals": [terminal.id for terminal in group.terminals],
        }
        for _, group in sorted(grid.transformer_groups.items())
    ]
    scenario = getattr(grid, "operating_scenario", None)
    reactive_plan = getattr(grid, "reactive_plan", None)
    protection = getattr(grid, "contingency_protection", None)
    return {
        "buses": buses,
        "lines": lines,
        "sites": sites,
        "routes": routes,
        "transformer_groups": groups,
        "operating_scenario": asdict(scenario) if scenario else None,
        "reactive_plan": asdict(reactive_plan) if reactive_plan else None,
        "contingency_protection": sorted(protection) if protection is not None else None,
    }


def _canonical_snapshot(value):
    if isinstance(value, float):
        return format(value, f".{SNAPSHOT_SIGNIFICANT_DIGITS}g")
    if isinstance(value, dict):
        return {name: _canonical_snapshot(item) for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical_snapshot(item) for item in value]
    return value


def snapshot_sha256(parameters):
    # Small libm differences (e.g. tan(acos(cos_phi))) must not change a
    # fingerprint across platforms. Keep the source snapshot at full precision.
    canonical = json.dumps(_canonical_snapshot(parameters), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()
