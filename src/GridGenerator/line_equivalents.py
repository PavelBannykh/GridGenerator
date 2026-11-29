"""Terminal-frequency equivalents of balanced overhead AC circuits."""

from __future__ import annotations

import cmath
from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from GridGenerator.model import Line, LinePassport


OPEN_END_VOLTAGE_TOLERANCE_PU = 0.01
TERMINAL_POWER_TOLERANCE = 0.01
SECTION_LENGTH_KM = 100.0


@dataclass(frozen=True, slots=True)
class PiComparison:
    """Absolute errors, normalized by nominal voltage and thermal MVA respectively."""

    open_end_voltage_pu: float
    start_p: float
    start_q: float
    end_p: float
    end_q: float

    @property
    def nominal_applicable(self) -> bool:
        return (
            self.open_end_voltage_pu <= OPEN_END_VOLTAGE_TOLERANCE_PU
            and max(self.start_p, self.start_q, self.end_p, self.end_q) <= TERMINAL_POWER_TOLERANCE
        )


def distributed_pi(series_ohm: complex, shunt_siemens: complex) -> tuple[complex, complex]:
    """Return the exact symmetric pi from the integrated distributed Z and Y."""
    propagation = cmath.sqrt(series_ohm * shunt_siemens)
    if propagation == 0:
        return series_ohm, shunt_siemens
    half = propagation / 2
    return series_ohm * cmath.sinh(propagation) / propagation, shunt_siemens * cmath.tanh(half) / half


def _terminal_power(
    start_to_end_kv: tuple[complex, complex],
    series_ohm: complex,
    shunt_siemens: complex,
) -> tuple[complex, complex]:
    # Line-to-line phasors and per-phase admittances give total three-phase power.
    start, end = start_to_end_kv
    flow = (start - end) / series_ohm
    return start * (flow + start * shunt_siemens / 2).conjugate(), end * (-flow + end * shunt_siemens / 2).conjugate()


def compare_pi(
    series_ohm: complex,
    shunt_siemens: complex,
    voltage_kv: float,
    ampacity_ka: float | None,
) -> PiComparison:
    """Check open-circuit voltage and terminal P/Q at common phasors.

    Compare both models at the same three operating points. The end
    voltage of the first point comes from the open-circuit distributed
    model. The other points hold the end at 0.98 pu with +/-5 degrees.
    """
    exact_z, exact_y = distributed_pi(series_ohm, shunt_siemens)
    open_exact = 1 / (1 + exact_z * exact_y / 2)
    open_nominal = 1 / (1 + series_ohm * shunt_siemens / 2)
    thermal_mva = math.sqrt(3) * voltage_kv * ampacity_ka if ampacity_ka is not None else math.inf
    p_start = q_start = p_end = q_end = 0.0
    for end_pu in (open_exact, cmath.rect(0.98, math.radians(-5)), cmath.rect(0.98, math.radians(5))):
        phasors = (voltage_kv, voltage_kv * end_pu)
        nominal_s, nominal_r = _terminal_power(phasors, series_ohm, shunt_siemens)
        exact_s, exact_r = _terminal_power(phasors, exact_z, exact_y)
        error_s, error_r = nominal_s - exact_s, nominal_r - exact_r
        p_start = max(p_start, abs(error_s.real) / thermal_mva)
        q_start = max(q_start, abs(error_s.imag) / thermal_mva)
        p_end = max(p_end, abs(error_r.real) / thermal_mva)
        q_end = max(q_end, abs(error_r.imag) / thermal_mva)
    return PiComparison(abs(abs(open_nominal) - abs(open_exact)), p_start, q_start, p_end, q_end)


def passport_pi(
    passport: LinePassport,
    length_km: float,
    g0_siemens_per_km: float = 0.0,
) -> tuple[complex, complex]:
    """Integrated Z (ohm) and Y (siemens) from per-km physical data."""
    return (
        complex(passport.r0_ohm_per_km, passport.x0_ohm_per_km) * length_km,
        complex(g0_siemens_per_km, -passport.b0_siemens_per_km) * length_km,
    )


def line_pi_parameters(line: Line) -> tuple[complex, complex]:
    """Return the nominal totals before any subdivision in the converter."""
    return complex(line.r, line.x), complex(line.g, -line.b)


def line_sections_km(line: Line, length_km: float) -> tuple[float, ...]:
    """Split an out-of-tolerance physical circuit into nominal 100 km pi sections."""
    if length_km <= SECTION_LENGTH_KM:
        return (length_km,)
    series, shunt = line_pi_parameters(line)
    if (
        line.is_transformer
        or line.start_bus.u_nom != line.end_bus.u_nom
        or not series
        or not shunt
        or not (cmath.isfinite(series) and cmath.isfinite(shunt))
        or series.real < 0
        or series.imag < 0
        or shunt.real < 0
        or shunt.imag < 0
    ):
        return (length_km,)

    comparison = compare_pi(series, shunt, line.start_bus.u_nom, line.ampacity_ka)
    if comparison.nominal_applicable:
        return (length_km,)
    full_sections, remainder = divmod(length_km, SECTION_LENGTH_KM)
    return (SECTION_LENGTH_KM,) * int(full_sections) + ((remainder,) if remainder else ())
