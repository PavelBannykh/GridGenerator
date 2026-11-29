"""Каталог расчётных паспортов трансформаторов и их схемы замещения."""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations


@dataclass(frozen=True, slots=True)
class ShortCircuitTest:
    """Данные пары обмоток с независимыми базами uk и нагрузочных потерь."""

    windings: tuple[int, int]
    uk_percent: float
    load_loss_kw: float
    uk_base_mva: float
    loss_base_mva: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "windings", tuple(self.windings))
        if (
            len(self.windings) != 2
            or not all(type(index) is int for index in self.windings)
            or not 0 <= self.windings[0] < self.windings[1]
        ):
            raise ValueError("A winding pair must have two distinct zero-based indices in ascending order.")
        for value in (self.uk_percent, self.uk_base_mva, self.loss_base_mva):
            if not math.isfinite(value) or value <= 0:
                raise ValueError("Short-circuit voltage and test bases must be finite and positive.")
        if not math.isfinite(self.load_loss_kw) or self.load_loss_kw < 0:
            raise ValueError("Short-circuit load loss must be finite and nonnegative.")
        if self.resistance_pu > self.uk_percent / 100:
            raise ValueError("Short-circuit resistance exceeds the impedance magnitude on the uk base.")

    @property
    def resistance_pu(self) -> float:
        """Активное сопротивление в о.е. на базе мощности напряжения КЗ."""
        loss_mw = self.load_loss_kw / 1000
        return loss_mw / self.loss_base_mva * (self.uk_base_mva / self.loss_base_mva)

    def impedance_ohm(self, reference_kv: float) -> complex:
        """Сопротивление пары на заданной ступени линейного напряжения."""
        if not math.isfinite(reference_kv) or reference_kv <= 0:
            raise ValueError("Reference voltage must be finite and positive.")
        r_pu = self.resistance_pu
        z_pu = self.uk_percent / 100
        x_pu = math.sqrt((z_pu - r_pu) * (z_pu + r_pu))
        return complex(r_pu, x_pu) * (reference_kv**2 / self.uk_base_mva)


@dataclass(frozen=True, slots=True)
class TransformerPassport:
    """Данные одного аппарата либо явно отмеченного расчётного эквивалента.

    Обмотки задаются в порядке ВН, СН (при наличии), НН. Мощности
    относятся к отдельным обмоткам трёхфазного аппарата или группы.
    """

    name: str
    nominal_kv: tuple[float, ...]
    rated_mva: tuple[float, ...]
    tests: tuple[ShortCircuitTest, ...]
    no_load_loss_kw: float
    no_load_current_percent: float | None
    source: str
    synthetic: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "nominal_kv", tuple(self.nominal_kv))
        object.__setattr__(self, "rated_mva", tuple(self.rated_mva))
        object.__setattr__(self, "tests", tuple(self.tests))
        count = len(self.nominal_kv)
        if count not in (2, 3) or len(self.rated_mva) != count:
            raise ValueError("A transformer passport must provide voltage and power for two or three windings.")
        if any(not math.isfinite(value) or value <= 0 for value in (*self.nominal_kv, *self.rated_mva)):
            raise ValueError("Winding voltages and ratings must be finite and positive.")
        pairs = set(combinations(range(count), 2))
        if len(self.tests) != len(pairs) or {test.windings for test in self.tests} != pairs:
            raise ValueError("A transformer passport must provide one test for every winding pair.")
        if not math.isfinite(self.no_load_loss_kw) or self.no_load_loss_kw < 0:
            raise ValueError("No-load loss must be finite and nonnegative.")
        i0 = self.no_load_current_percent
        if i0 is not None:
            if not math.isfinite(i0) or i0 < 0:
                raise ValueError("No-load current must be finite and nonnegative.")
            if self.no_load_loss_kw / 1000 > self.rated_mva[0] * i0 / 100:
                raise ValueError("No-load loss exceeds the apparent power at the specified no-load current.")

    def pair_impedance_ohm(
        self,
        first: int = 0,
        second: int = 1,
        *,
        reference_kv: float | None = None,
    ) -> complex:
        """Возвращает R+jX пары, по умолчанию приведённое к первой обмотке аргумента."""
        pair = (min(first, second), max(first, second))
        for test in self.tests:
            if test.windings == pair:
                voltage = self.nominal_kv[first] if reference_kv is None else reference_kv
                return test.impedance_ohm(voltage)
        raise ValueError(f"No short-circuit test for windings {first} and {second}.")

    def star_impedances_ohm(self, *, reference_kv: float | None = None) -> tuple[complex, complex, complex]:
        """Возвращает три плеча звезды на общей базе ВН, сохраняя знаки."""
        if len(self.nominal_kv) != 3:
            raise ValueError("The star equivalent requires a three-winding transformer.")
        voltage = self.nominal_kv[0] if reference_kv is None else reference_kv
        hm = self.pair_impedance_ohm(0, 1, reference_kv=voltage)
        hl = self.pair_impedance_ohm(0, 2, reference_kv=voltage)
        ml = self.pair_impedance_ohm(1, 2, reference_kv=voltage)
        return (hm + hl - ml) / 2, (hm + ml - hl) / 2, (hl + ml - hm) / 2

    def shunt_siemens(self, *, reference_kv: float | None = None) -> tuple[float, float]:
        """Возвращает G и индуктивное B на стороне ВН.

        При неизвестном токе холостого хода учитываются активные потери.
        """
        voltage = self.nominal_kv[0] if reference_kv is None else reference_kv
        if not math.isfinite(voltage) or voltage <= 0:
            raise ValueError("Reference voltage must be finite and positive.")
        p0 = self.no_load_loss_kw / 1000
        if self.no_load_current_percent is None:
            return p0 / voltage**2, 0.0
        s0 = self.no_load_current_percent / 100 * self.rated_mva[0]
        q0 = math.sqrt(max(0.0, (s0 - p0) * (s0 + p0)))
        return p0 / voltage**2, q0 / voltage**2


_GOST = "ГОСТ 17544-85, табл. 4 и 9"
_ALTTRANS = "Алттранс, технические характеристики серии ТМГ"


def _terminal_record(
    name: str,
    voltages: tuple[float, float],
    mva: float,
    uk: float,
    pk: float,
    p0: float,
    i0: float | None,
    source: str,
    *,
    synthetic: bool = False,
) -> TransformerPassport:
    pair = ShortCircuitTest((0, 1), uk, pk, mva, mva)
    return TransformerPassport(name, voltages, (mva, mva), (pair,), p0, i0, source, synthetic)


# Значения однофазных аппаратов приведены к полной трёхфазной группе.
_NETWORK_PASSPORTS: dict[tuple[float, float], TransformerPassport] = {
    (220, 110): _terminal_record(
        "Эквивалент ВН–СН АТДЦТН-125000/220/110",
        (230, 121),
        125,
        11,
        315,
        65,
        0.4,
        _GOST,
        synthetic=True,
    ),
    (500, 220): _terminal_record(
        "Эквивалент ВН–СН АОДЦТН-167000/500/220",
        (500, 230),
        501,
        11,
        945,
        270,
        0.11,
        _GOST + ", изм. № 1",
        synthetic=True,
    ),
    (500, 330): _terminal_record(
        "Эквивалент ВН–СН АОДЦТН-167000/500/330",
        (500, 330),
        501,
        9.5,
        840,
        183,
        0.2,
        _GOST + ", изм. № 1",
        synthetic=True,
    ),
    (750, 500): _terminal_record(
        "Эквивалент ВН–СН АОДЦТН-417000/750/500",
        (750, 500),
        1251,
        11.5,
        1740,
        330,
        0.15,
        _GOST + ", изм. № 1",
        synthetic=True,
    ),
    (750, 330): _terminal_record(
        "Эквивалент ВН–СН АОДЦТН-333000/750/330",
        (750, 330),
        999,
        10,
        1740,
        651,
        0.35,
        _GOST,
        synthetic=True,
    ),
}

_DISTRIBUTION_PASSPORTS = {
    "A": _terminal_record("ТМГ-1000-10/0,4", (10, 0.4), 1, 5.5, 10.5, 1.4, None, _ALTTRANS),
    "B": _terminal_record("ТМГ-100-10/0,4", (10, 0.4), 0.1, 4.5, 1.97, 0.26, None, _ALTTRANS),
    "C": _terminal_record("ТМГ-250-10/0,4", (10, 0.4), 0.25, 4.5, 3.7, 0.52, None, _ALTTRANS),
}

THREE_WINDING_220_110_11 = TransformerPassport(
    name="АТДЦТН-125000/220/110, исполнение с НН 11 кВ",
    nominal_kv=(230, 121, 11),
    rated_mva=(125, 125, 63),
    tests=(
        ShortCircuitTest((0, 1), 11, 315, 125, 125),
        ShortCircuitTest((0, 2), 45, 280, 125, 63),
        ShortCircuitTest((1, 2), 28, 275, 125, 63),
    ),
    no_load_loss_kw=65,
    no_load_current_percent=0.4,
    source=_GOST + ", прил. 2 и 3",
)


def transformer_passport_for(
    from_kv: float,
    to_kv: float,
    *,
    distribution: str | None = None,
) -> TransformerPassport | None:
    """Подбирает запись для пары классов сети. Для 10/0,4 по умолчанию берётся C."""
    pair = (from_kv, to_kv)
    if pair == (10, 0.4):
        return _DISTRIBUTION_PASSPORTS.get(distribution or "C", _DISTRIBUTION_PASSPORTS["C"])
    return _NETWORK_PASSPORTS.get(pair)
