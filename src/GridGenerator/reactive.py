"""Шунтирующие устройства и регулирование под нагрузкой."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from math import ceil, isfinite
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from GridGenerator.model import Bus, Line


@dataclass(frozen=True, slots=True)
class ReactorBank:
    """Ступени трёхфазного реактора при номинальном напряжении шины."""

    bus_id: int
    step_mvar: float
    max_steps: int
    initial_steps: int

    def __post_init__(self):
        if not isfinite(self.step_mvar) or self.step_mvar <= 0:
            raise ValueError("A reactor step must have a positive finite Mvar rating")
        if not (
            type(self.max_steps) is int
            and type(self.initial_steps) is int
            and 0 <= self.initial_steps <= self.max_steps
            and self.max_steps > 0
        ):
            raise ValueError("Invalid reactor step limits or initial step")


@dataclass(frozen=True, slots=True)
class CapacitorBank:
    """Ступени трёхфазного конденсатора при номинальном напряжении."""

    bus_id: int
    step_mvar: float
    max_steps: int
    initial_steps: int

    def __post_init__(self):
        if not isfinite(self.step_mvar) or self.step_mvar <= 0:
            raise ValueError("A capacitor step must have a positive finite Mvar rating")
        if not (
            type(self.max_steps) is int
            and type(self.initial_steps) is int
            and 0 <= self.initial_steps <= self.max_steps
            and self.max_steps > 0
        ):
            raise ValueError("Invalid capacitor step limits or initial step")


@dataclass(frozen=True, slots=True)
class TapChanger:
    """Положения регулятора относительно коэффициента трансформации модели."""

    equipment_id: int
    side: str
    neutral: int
    min_position: int
    max_position: int
    step_percent: float
    initial_position: int
    winding_index: int | None = None

    def __post_init__(self):
        positions = self.min_position, self.neutral, self.max_position, self.initial_position
        if self.side not in ("hv", "lv") or any(type(position) is not int for position in positions):
            raise ValueError("Tap changer requires a winding side and integer positions")
        if self.winding_index is not None and (
            type(self.winding_index) is not int or self.winding_index not in (0, 1, 2)
        ):
            raise ValueError("Unknown regulating winding")
        if not (
            self.min_position <= self.neutral <= self.max_position
            and self.min_position <= self.initial_position <= self.max_position
            and isfinite(self.step_percent)
            and self.step_percent > 0
            and (self.neutral - self.min_position) * self.step_percent < 100
        ):
            raise ValueError("Invalid tap changer range or initial position")


@dataclass(frozen=True, slots=True)
class ReactivePlan:
    reactors: tuple[ReactorBank, ...] = ()
    tap_changers: tuple[TapChanger, ...] = ()
    capacitors: tuple[CapacitorBank, ...] = ()

    def __post_init__(self):
        for name, identifying_field in (
            ("reactors", "bus_id"),
            ("tap_changers", "equipment_id"),
            ("capacitors", "bus_id"),
        ):
            devices = tuple(getattr(self, name))
            if len({getattr(device, identifying_field) for device in devices}) != len(devices):
                raise ValueError(f"Duplicate device identifier in {name}")
            object.__setattr__(self, name, devices)


_BANK_STEPS_MVAR: dict[float, float] = {110: 2.5, 220: 5.0, 330: 10.0, 500: 15.0, 750: 22.0}


def plan_reactive_devices(
    buses: Sequence[Bus],
    lines: Sequence[Line],
    boundary: Bus,
    *,
    radial_transfer: bool = False,
    urban_supply: bool = False,
) -> ReactivePlan:
    """Подбирает ступени шунтов по местной зарядной мощности цепей."""
    from GridGenerator.line_equivalents import line_pi_parameters

    charging: defaultdict[Bus, float] = defaultdict(float)
    taps = {}
    incoming = set()
    for line in lines:
        if line.is_transformer:
            if line.rated_mva is not None and line.equipment_id is not None:
                nominal = max(line.start_bus.u_nom, line.end_bus.u_nom)
                if nominal == 220 and min(line.start_bus.u_nom, line.end_bus.u_nom) == 110:
                    incoming.add(min((line.start_bus, line.end_bus), key=lambda bus: bus.u_nom))
                if nominal >= 110 and line.winding_index in (None, 1):
                    step = 1.25 if nominal >= 330 else 1.5
                    taps[line.equipment_id] = TapChanger(
                        line.equipment_id,
                        "lv",
                        0,
                        -8,
                        8,
                        step,
                        0,
                        line.winding_index,
                    )
            continue
        nominal = line.start_bus.u_nom
        if nominal not in _BANK_STEPS_MVAR:
            continue
        _, shunt = line_pi_parameters(line)
        terminal_charge = max(0.0, shunt.imag) * nominal**2 / 2
        charging[line.start_bus] += terminal_charge
        charging[line.end_bus] += terminal_charge

    total_charging = sum(charging.values())
    reactors = []
    capacitors = []
    for bus in buses:
        charge = charging[bus]
        bank_step = _BANK_STEPS_MVAR.get(bus.u_nom)
        if bus.u_nom == 110 and bus.q_load >= 1.25:
            capacitors.append(CapacitorBank(bus.id, 2.5, ceil(bus.q_load * 1.6 / 2.5), 0))
        elif radial_transfer and bus in incoming:
            capacitors.append(CapacitorBank(bus.id, 2.5, 3, 0))
        if bank_step is None or (charge < bank_step / 2 and bus is not boundary):
            continue
        # Запас ступеней позволяет корректировать напряжение и суммарный обмен Q.
        reserve = max(3 * bank_step, charge * 0.28)
        if bus is boundary:
            reserve += total_charging * 0.06
        maximum = ceil((charge + reserve) / bank_step)
        participation = 0.96 if not radial_transfer or bus is boundary else 0.67
        nominal = max(0.0, participation * charge - bus.q_load)
        reactors.append(ReactorBank(bus.id, bank_step, maximum, min(maximum, round(nominal / bank_step))))
    if urban_supply:
        # Ступени конденсатора на вводе 220 кВ поддерживают напряжение,
        # когда отключение удлиняет путь передачи в городском кольце.
        available_q = max(15.0, 0.12 * sum(bus.p_load for bus in buses))
        steps = ceil(available_q / 5.0)
        capacitors.append(CapacitorBank(boundary.id, 5.0, steps, steps))
    return ReactivePlan(tuple(reactors), tuple(taps.values()), tuple(capacitors))
