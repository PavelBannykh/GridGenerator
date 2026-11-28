"""Shared builders and electrical grid snapshots for the test suite."""

from dataclasses import fields, is_dataclass
import hashlib
import json
from types import MemberDescriptorType

from GridGenerator.model import Bus


SNAPSHOT_FORMAT = "grid-parameters-v3"
SNAPSHOT_SIGNIFICANT_DIGITS = 12


def make_bus(number, voltage, kind, *, p_load=0.0, q_load=0.0):
    return Bus(number, voltage, kind, p_load=p_load, q_load=q_load,
               p_gen=0.0, q_gen=0.0, q_min=-10.0, q_max=10.0,
               v_inst=voltage, g_sh=0.0, b_sh=0.0)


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
    """Capture instance parameters, branch orientation and parallel branches."""
    buses = [dict(_instance_parameters(bus), type=bus.type.name) for bus in grid.bus_list]
    lines = []
    for line in grid.line_list:
        values = _instance_parameters(line)
        values["start_bus"] = line.start_bus.id
        values["end_bus"] = line.end_bus.id
        lines.append(values)
    return {"buses": buses, "lines": lines}


def snapshot_sha256(parameters):
    # Small libm differences (e.g. tan(acos(cos_phi))) must not change a
    # fingerprint across platforms. Keep the source snapshot at full precision.
    normalized = {
        group: [
            {
                name: format(value, f".{SNAPSHOT_SIGNIFICANT_DIGITS}g")
                if isinstance(value, float) else value
                for name, value in row.items()
            }
            for row in rows
        ]
        for group, rows in parameters.items()
    }
    canonical = json.dumps(
        normalized, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()
