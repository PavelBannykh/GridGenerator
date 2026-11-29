"""Конфигурация профиля сети для генератора.

Модуль содержит dataclass-ы, описывающие параметры генерируемой
электрической сети: уровни напряжения, параметры линий,
трансформаторов, нагрузки и генерации.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from enum import StrEnum
from numbers import Real
from typing import TYPE_CHECKING, cast

import networkx as nx

from GridGenerator.model.line import LinePassport
from GridGenerator.model.transformer import winding_voltages_match
from GridGenerator.operating_scenarios import ScenarioConfig

if TYPE_CHECKING:
    from GridGenerator.transformer_catalog import TransformerPassport

MIN_BUSES_PER_LEVEL = 2
M4_ACCEPTANCE_BUS_COUNTS = (24, 48)
M4_MAX_BACKBONE_BUSES = 6
M4_MAX_BACKBONE_ROUTES = 6
_UNSPECIFIED = object()


class Topology(StrEnum):
    """Тип топологии уровня напряжения."""

    RADIAL = "radial"
    RING = "ring"
    MESH = "mesh"


class GridArchitecture(StrEnum):
    """Специализированный способ построения электрического каркаса."""

    M1_URBAN_RING = "m1_urban_ring"
    M2_REGIONAL_RING = "m2_regional_ring"
    M3_INTERREGIONAL_RING = "m3_interregional_ring"
    M4_EHV_INTERCONNECT = "m4_ehv_interconnect"
    M5_LONG_RADIAL = "m5_long_radial"


class ProfileValidationError(ValueError):
    """Ошибки ввода как упорядоченные пары из пути поля и пояснения."""

    def __init__(self, errors: list[tuple[str, str]]) -> None:
        self.errors = tuple(errors)
        super().__init__("\n".join(f"{path}: {message}" for path, message in self.errors))


def _number_error(
    value: object,
    *,
    minimum: float = -math.inf,
    maximum: float = math.inf,
    strict_minimum: bool = False,
) -> str | None:
    if not isinstance(value, Real) or isinstance(value, bool):
        return "Must be a finite real number."
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    value = cast(float, value)
    if not finite:
        return "Must be a finite real number."
    if strict_minimum and value <= minimum:
        return f"Must be greater than {minimum:g}."
    if value < minimum:
        return f"Must be at least {minimum:g}."
    if value > maximum:
        return f"Must be at most {maximum:g}."
    return None


def _range_error(value: object, **bounds) -> str | None:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return "Must be a range of two numbers."
    lower, upper = value
    for label, endpoint in (("Lower bound", lower), ("Upper bound", upper)):
        if reason := _number_error(endpoint, **bounds):
            return f"{label}. {reason}"
    if lower > upper:
        return "Lower bound must not exceed upper bound."
    return None


def _topology_density_error(topology: object, density: object) -> str | None:
    if reason := _number_error(density, minimum=0, maximum=1):
        return reason
    if not isinstance(topology, str):
        return None
    if topology == Topology.RADIAL and density != 0:
        return "Radial topology requires zero ring density."
    if topology == Topology.MESH and density == 0:
        return "Mesh topology requires positive ring density."
    return None


@dataclass(slots=True)
class VoltageLevelConfig:
    """Конфигурация одного уровня напряжения.

    Attributes:
        voltage_kv: Номинальное напряжение, кВ.
        bus_fraction: Доля узлов на этом уровне (0.0 … 1.0). Доли
            нормализуются по их положительной сумме и распределяют остаток
            после выделения обязательного минимума. Архитектуры могут дополнительно
            ограничивать число шин уровня.
        topology: Тип топологии. ``radial`` строит дерево, ``ring``
            строит кольцо (одно ребро при двух шинах), ``mesh``
            строит дерево с перемычками. Принимаются значения
            :class:`Topology` и соответствующие строки.
        ring_density: Плотность дополнительных перемычек. При положительной
            плотности цель — ``max(1, round(ring_density * n_buses))`` свободных
            пар в пределах их фактического числа. Для
            ``radial`` требуется ноль, для ``mesh`` — положительное значение.
            Для ``ring`` ноль означает кольцо без перемычек.
        parallel_line_fraction: Доля линий уровня, для которых
            создаётся параллельная цепь (0.0 … 1.0).
        line_r0: Диапазон удельного активного сопротивления,
            Ом/км ``(min, max)``.
        line_x0: Диапазон удельного реактивного сопротивления,
            Ом/км ``(min, max)``.
        line_b0: Диапазон удельной поперечной проводимости,
            См/км ``(min, max)``.  Для ВЛ 110+ кВ отлична от 0.
            Соглашение по потреблению Q: ``b < 0`` — ёмкостная
            (генерация Q), ``b > 0`` — индуктивная (потребление Q).
            Полная проводимость ветви ``b = line_b0 * длина_км``;
            в П-схеме на каждом конце учитывается ``b/2``.
        line_length_km: Диапазон длин сегментов, км ``(min, max)``.
        line_passports: Допустимые паспорта цепей уровня. При непустом
            наборе удельные параметры выбираются из одного паспорта для
            каждой цепи. Пустой набор включает пользовательские диапазоны.
        load_p_mw: Диапазон активной нагрузки на узел, МВт
            ``(min, max)``.  ``(0, 0)`` — без нагрузки.
        load_cos_phi: Диапазон коэффициента мощности нагрузки
            ``(min, max)``.
        load_fraction: Доля узлов с нагрузкой на данном уровне
            напряжения (0.0 … 1.0).
        gen_fraction: Доля узлов с генерацией на данном уровне
            напряжения (0.0 … 1.0).
        gen_p_mw: Диапазон активной генерации, МВт ``(min, max)``.
        gen_v_set_pu: Диапазон уставки напряжения для PV-узлов
            (в о.е. от ``voltage_kv``).
        gen_q_limits_pu: Диапазоны ``(q_min_pu, q_max_pu)``
            относительно ``p_gen``.
    """

    voltage_kv: float
    bus_fraction: float = 1.0
    topology: Topology | str = Topology.RADIAL
    ring_density: float = 0.0
    parallel_line_fraction: float = 0.0

    # Удельные параметры линий
    line_r0: tuple[float, float] = (0.1, 0.5)
    line_x0: tuple[float, float] = (0.3, 0.45)
    line_b0: tuple[float, float] = (0.0, 0.0)
    line_length_km: tuple[float, float] = (5.0, 50.0)

    # Нагрузка
    load_p_mw: tuple[float, float] = (10.0, 100.0)
    load_cos_phi: tuple[float, float] = (0.92, 0.98)
    load_fraction: float = 0.6

    # Генерация
    gen_fraction: float = 0.0
    gen_p_mw: tuple[float, float] = (50.0, 500.0)
    gen_v_set_pu: tuple[float, float] = (1.00, 1.05)
    gen_q_limits_pu: tuple[float, float] = (-0.5, 0.5)

    line_passports: tuple[LinePassport, ...] = field(default=(), kw_only=True)

    def __setstate__(self, state) -> None:
        _, values = state
        values = {"line_passports": (), **values}
        for name, value in values.items():
            setattr(self, name, value)


@dataclass(slots=True)
class TransformerConfig:
    """Конфигурация трансформаторов между уровнями напряжения.

    Attributes:
        from_kv: Напряжение стороны ВН, кВ.
        to_kv: Напряжение стороны НН, кВ.
        r_ohm: Диапазон активного сопротивления, Ом ``(min, max)``,
            приведённого к стороне начала (ВН, ``from_kv``).
        x_ohm: Диапазон реактивного сопротивления, Ом ``(min, max)``,
            приведённого к стороне начала (ВН, ``from_kv``).
        count_per_node: Верхняя граница числа различных шин НН,
            соединяемых с каждой выбранной шиной ВН в обычном режиме.
        parallel_count: Число аппаратов на каждую пару шин в обычном
            режиме. Параллельные аппараты не увеличивают число шин ВН.
        fraction: Доля шин ВН с трансформацией (0.0 … 1.0). Для заданной
            связи выбираются ``max(1, round(fraction * n_hv))`` шин ВН.
            При округлении половины идут к ближайшему чётному. В режиме
            ``radial_overall`` число дополнительно ограничено числом шин НН.
            Каждую группу шин НН питает одна шина ВН. Без явных
            настроек площадок используется один аппарат, независимо от
            ``count_per_node`` и ``parallel_count``.
        site_count: Точное число площадок пары уровней. В обычном режиме
            одна шина НН может делить площадку с несколькими выбранными
            шинами ВН. В радиальном режиме площадка имеет одну шину ВН.
        transformer_passports: Паспорта аппаратов для заданных напряжений.
            Пустой список оставляет прежние диапазоны сопротивлений.
        third_kv: Напряжение НН полной трёхобмоточной модели. При задании
            поле to_kv относится к СН, а bus_count — к внешним шинам.
        units_per_site: Точное число трансформаторов на каждой площадке
            этой пары уровней. На площадке нужен минимум один аппарат
            на каждую выбранную шину ВН.

    При заданных площадках ``count_per_node`` и ``parallel_count``
    должны сохранять значение по умолчанию. Число площадок ограничено
    количеством выбранных шин ВН и доступных шин НН. Разные пары
    напряжений могут использовать общую площадку, если число площадок
    и аппаратов каждой пары остаётся выполнимым.

    Note:
        Ветвь ориентирована от ВН к НН. Генератор задаёт
        ``kt = U_nom_НН / U_nom_ВН``, поэтому ``0 < kt < 1``.
    """

    from_kv: float
    to_kv: float
    r_ohm: tuple[float, float] = (0.5, 5.0)
    x_ohm: tuple[float, float] = (10.0, 60.0)
    count_per_node: int = 1
    parallel_count: int = 1
    fraction: float = 1.0
    site_count: int | None = field(default=None, kw_only=True)
    units_per_site: int | None = field(default=None, kw_only=True)
    transformer_passports: tuple[TransformerPassport, ...] = field(default=(), kw_only=True)
    third_kv: float | None = field(default=None, kw_only=True)

    def __setstate__(self, state) -> None:
        # В сериализованной конфигурации до пункта 13 площадок не было.
        _, values = state
        values = {
            "site_count": None,
            "units_per_site": None,
            "transformer_passports": (),
            "third_kv": None,
            **values,
        }
        for name, value in values.items():
            setattr(self, name, value)

    @property
    def _uses_physical_sites(self) -> bool:
        return self.site_count is not None or self.units_per_site is not None

    def _physical_counts(self, hv_count: int, lv_count: int, radial: bool) -> tuple[int, int]:
        selected = _transformer_hv_count(hv_count, self.fraction)
        if radial:
            selected = min(lv_count, selected)
        return selected, self.site_count or min(selected, lv_count)


def _transformer_hv_count(hv_count: int, fraction: float) -> int:
    return max(1, round(fraction * hv_count))


def _distribute_bus_counts(
    total: int,
    levels: Sequence[VoltageLevelConfig],
) -> dict[float, int]:
    """Распределяет общее число узлов по уровням напряжения.

    Каждый уровень получает минимум 2 узла (для связности).
    Остаток распределяется пропорционально ``bus_fraction``.

    Args:
        total: Общее число узлов сети.
        levels: Конфигурации уровней напряжения.

    Returns:
        Словарь ``{voltage_kv: count}``.

    """
    min_total = MIN_BUSES_PER_LEVEL * len(levels)

    # Нормализуем доли
    frac_sum = sum(lv.bus_fraction for lv in levels)
    fractions = [lv.bus_fraction / frac_sum for lv in levels]

    # Предварительное распределение
    remaining = total - min_total
    counts: dict[float, int] = {}

    for i, lv in enumerate(levels):
        extra = round(fractions[i] * remaining)
        counts[lv.voltage_kv] = MIN_BUSES_PER_LEVEL + extra

    # Корректируем сумму (ошибки округления)
    diff = total - sum(counts.values())
    if diff > 0:
        largest_kv = max(counts, key=counts.__getitem__)
        counts[largest_kv] += diff
    elif diff < 0:
        # Убираем лишние узлы из крупнейших уровней, сохраняя минимум.
        excess = -diff
        for kv in sorted(counts, key=counts.__getitem__, reverse=True):
            removed = min(excess, counts[kv] - MIN_BUSES_PER_LEVEL)
            counts[kv] -= removed
            excess -= removed
            if excess == 0:
                break

    return counts


@dataclass(slots=True)
class GridProfile:
    """Профиль генерируемой электрической сети.

    Attributes:
        name: Название профиля (для логирования/отладки).
        voltage_levels: Список конфигураций уровней напряжения
            (от высшего к низшему).
        transformers: Уникальные пары объявленных уровней ВН и НН.
            Пары должны образовывать связный граф уровней. Генератор
            обрабатывает их по убыванию напряжений ВН, затем НН.
            Изолированный уровень или несколько компонент вызывают
            ``ProfileValidationError`` до построения сети.
        slack_voltage_kv: Напряжение, на котором размещается
            балансирующий (VD) узел.
        slack_v_set_pu: Уставка напряжения балансирующего узла
            (в о.е. от номинала).
        architecture: Специализированный план магистрального профиля. При отсутствии
            применяются общие правила топологии уровня.
        operating_scenario: Штатные ограничения и цели обмена. Отсутствие сценария
            сохраняет прямую выборку профильных мощностей.
        radial_overall: Если ``True``, все уровни имеют тип ``radial``,
            а пары уровней образуют дерево с одним питающим уровнем
            для каждого уровня НН.
            НН-уровень разбивается на поддеревья, каждое с одним
            трансформаторным присоединением к питающему уровню.
            Параллельные линии учитываются как одна связь в графе.
    """

    name: str = "custom"
    voltage_levels: list[VoltageLevelConfig] = field(default_factory=list)
    transformers: list[TransformerConfig] = field(default_factory=list)
    slack_voltage_kv: float = 110.0
    slack_v_set_pu: float = 1.0
    radial_overall: bool = False
    architecture: GridArchitecture | None = field(default=None, kw_only=True)

    operating_scenario: ScenarioConfig | None = field(default=None, kw_only=True)
    _power_scale: float = field(default=1.0, init=False, repr=False)

    def __setstate__(self, state) -> None:
        _, values = state
        defaults = {"architecture": None, "operating_scenario": None, "_power_scale": 1.0}
        for name, value in {**defaults, **values}.items():
            setattr(self, name, value)

    def _bus_counts(self, bus_count: int) -> dict[float, int]:
        if self.architecture == GridArchitecture.M2_REGIONAL_RING and bus_count == 24:
            # Компактный вариант сохраняет минимум 220 кВ и допускает 18 шин 110 кВ.
            compact: dict[float, int] = {220: 6, 110: 18}
            return {level.voltage_kv: compact[level.voltage_kv] for level in self.voltage_levels}
        if self.architecture == GridArchitecture.M4_EHV_INTERCONNECT:
            reference_count = min(bus_count, M4_ACCEPTANCE_BUS_COUNTS[0])
            levels = {level.voltage_kv: level for level in self.voltage_levels}
            upper_share = levels[750].bus_fraction / sum(level.bus_fraction for level in levels.values())
            upper_extra = round(upper_share * (reference_count - self.min_bus_count))
            upper_count = min(MIN_BUSES_PER_LEVEL + upper_extra, M4_MAX_BACKBONE_BUSES)
            lower_levels = [level for kv, level in levels.items() if kv != 750]
            counts = _distribute_bus_counts(bus_count - upper_count, lower_levels)
            counts[750] = upper_count
            return {kv: counts[kv] for kv in levels}

        counts = _distribute_bus_counts(bus_count, self.voltage_levels)
        if self.architecture == GridArchitecture.M5_LONG_RADIAL:
            max_high = min(12, bus_count - MIN_BUSES_PER_LEVEL)
            min_high = min(3, max_high)
            counts[220] = min(max_high, max(min_high, counts[220]))
            counts[110] = bus_count - counts[220]
        return counts

    @property
    def acceptance_bus_counts(self) -> tuple[int, ...] | None:
        """Размеры явно объявленной серии структурной приёмки."""
        if self.architecture == GridArchitecture.M4_EHV_INTERCONNECT:
            return M4_ACCEPTANCE_BUS_COUNTS
        return None

    def scaled_powers(self, factor: float) -> GridProfile:
        """Копирует профиль и умножает диапазоны активной мощности на factor.

        Нулевой множитель задаёт профиль без нагрузки и генерации.
        Множитель и результаты умножения должны быть конечными.
        """
        if reason := _number_error(factor, minimum=0):
            raise ValueError(f"Power scale factor. {reason}")

        def scale_bounds(bounds: tuple[float, float]) -> tuple[float, float]:
            lower, upper = bounds
            scaled = (lower * factor, upper * factor)
            if reason := _range_error(scaled, minimum=0):
                raise ValueError(f"Scaled active power. {reason}")
            return scaled

        scaled_profile = deepcopy(self)
        for level in scaled_profile.voltage_levels:
            level.load_p_mw = scale_bounds(level.load_p_mw)
            level.gen_p_mw = scale_bounds(level.gen_p_mw)
        scaled_profile._power_scale *= factor
        return scaled_profile

    @property
    def min_bus_count(self) -> int:
        """Минимальное число шин для указанного набора уровней напряжения."""
        return MIN_BUSES_PER_LEVEL * len(self.voltage_levels)

    @staticmethod
    def _validate_m5_sites(
        levels: Sequence[VoltageLevelConfig],
        bus_counts: dict[float, int],
        selected_hv: int,
        transformer: TransformerConfig,
        path: str,
        add: Callable[[str, str | None], None],
    ) -> None:
        from GridGenerator.m5_topology import MAIN_TRUNK_MAX_KM, MAIN_TRUNK_MIN_KM, m5_receiving_count

        if selected_hv > bus_counts[110]:
            add(f"{path}.fraction", "M5 requires a separate 110 kV inlet for each receiving site.")
            return
        if transformer.site_count is not None and transformer.site_count != selected_hv:
            add(f"{path}.site_count", f"M5 requires {selected_hv} distinct receiving sites.")

        level_index, level = next((i, level) for i, level in enumerate(levels) if level.voltage_kv == 220)
        if _range_error(level.line_length_km, minimum=0, strict_minimum=True) is None:
            lower, upper = level.line_length_km
            segments = bus_counts[220] - m5_receiving_count(bus_counts[220], transformer.fraction)
            if segments * upper < MAIN_TRUNK_MIN_KM or segments * lower > MAIN_TRUNK_MAX_KM:
                add(
                    f"voltage_levels[{level_index}].line_length_km",
                    f"M5 cannot build a {MAIN_TRUNK_MIN_KM:g}–{MAIN_TRUNK_MAX_KM:g} km main course "
                    f"with {segments} segments in the declared length range.",
                )

    def validate(self, *, bus_count: object = _UNSPECIFIED, seed: object = None) -> None:
        """Проверяет профиль и необязательные параметры запуска.

        Raises:
            ProfileValidationError: Все обнаруженные ошибки с путями полей.
        """
        errors: list[tuple[str, str]] = []

        def add(path: str, reason: str | None) -> None:
            if reason:
                errors.append((path, reason))

        if self.operating_scenario is not None and not isinstance(self.operating_scenario, ScenarioConfig):
            add("operating_scenario", "Must be a ScenarioConfig or None.")

        levels = self.voltage_levels
        levels_are_sequence = isinstance(levels, (list, tuple))
        if not levels_are_sequence:
            add("voltage_levels", "Must be a list or tuple of voltage levels.")
        elif not levels:
            add("voltage_levels", "Profile must have at least one voltage level.")

        fractions_are_valid = levels_are_sequence and bool(levels)
        voltages = set()
        fractions = []
        for index, level in enumerate(levels if levels_are_sequence else ()):
            path = f"voltage_levels[{index}]"
            if not isinstance(level, VoltageLevelConfig):
                add(path, "Must be a VoltageLevelConfig.")
                fractions_are_valid = False
                continue

            voltage_error = _number_error(level.voltage_kv, minimum=0, strict_minimum=True)
            if voltage_error:
                add(f"{path}.voltage_kv", voltage_error)
            elif level.voltage_kv in voltages:
                add(f"{path}.voltage_kv", "Nominal voltage must be unique.")
            else:
                voltages.add(level.voltage_kv)

            if not isinstance(level.topology, str) or level.topology not in Topology:
                values = ", ".join(Topology)
                add(f"{path}.topology", f"Must be one of: {values}.")
            elif self.radial_overall is True and level.topology != Topology.RADIAL:
                add(f"{path}.topology", "A radial profile requires radial topology on every level.")
            add(f"{path}.ring_density", _topology_density_error(level.topology, level.ring_density))

            for field_name in (
                "bus_fraction",
                "parallel_line_fraction",
                "load_fraction",
                "gen_fraction",
            ):
                value = getattr(level, field_name)
                reason = _number_error(value, minimum=0, maximum=1)
                add(f"{path}.{field_name}", reason)
                if field_name == "bus_fraction":
                    if reason:
                        fractions_are_valid = False
                    else:
                        fractions.append(value)

            for field_name in ("line_length_km", "line_r0", "gen_v_set_pu"):
                add(f"{path}.{field_name}", _range_error(getattr(level, field_name), minimum=0, strict_minimum=True))
            for field_name in ("load_p_mw", "gen_p_mw"):
                add(f"{path}.{field_name}", _range_error(getattr(level, field_name), minimum=0))
            for field_name in ("line_x0", "line_b0", "gen_q_limits_pu"):
                add(f"{path}.{field_name}", _range_error(getattr(level, field_name)))
            if not isinstance(level.line_passports, (tuple, list)) or not all(
                isinstance(passport, LinePassport) for passport in level.line_passports
            ):
                add(f"{path}.line_passports", "Must be a list or tuple of LinePassport records.")
            add(f"{path}.load_cos_phi", _range_error(level.load_cos_phi, minimum=0, maximum=1, strict_minimum=True))

        if fractions_are_valid and not any(fractions):
            add("voltage_levels", "The sum of bus_fraction values must be positive.")
        levels_are_valid = levels_are_sequence and bool(levels) and len(voltages) == len(levels)

        slack_error = _number_error(self.slack_voltage_kv, minimum=0, strict_minimum=True)
        add("slack_voltage_kv", slack_error)
        if slack_error is None and levels_are_sequence and levels and self.slack_voltage_kv not in voltages:
            add("slack_voltage_kv", "Must match a nominal voltage level in the profile.")
        add("slack_v_set_pu", _number_error(self.slack_v_set_pu, minimum=0, strict_minimum=True))
        if not isinstance(self.radial_overall, bool):
            add("radial_overall", "Must be a Boolean.")

        is_m4 = self.architecture == GridArchitecture.M4_EHV_INTERCONNECT
        if is_m4:
            required_voltages = {750, 500, 330}
        elif self.architecture == GridArchitecture.M3_INTERREGIONAL_RING:
            required_voltages = {500, 220}
        else:
            required_voltages = {220, 110}
        source_kv = max(required_voltages)
        m4_lower_share_valid = True
        if is_m4 and levels_are_valid and voltages == required_voltages and fractions_are_valid:
            m4_lower_share_valid = any(level.bus_fraction > 0 for level in levels if level.voltage_kv != 750)
            if not m4_lower_share_valid:
                add("voltage_levels", "M4 requires a positive bus_fraction at 500 or 330 kV.")

        bus_counts = {}
        if (
            levels_are_valid
            and fractions_are_valid
            and any(fractions)
            and isinstance(bus_count, int)
            and not isinstance(bus_count, bool)
            and bus_count >= self.min_bus_count
            and m4_lower_share_valid
        ) and (
            self.architecture
            not in (
                GridArchitecture.M4_EHV_INTERCONNECT,
                GridArchitecture.M5_LONG_RADIAL,
            )
            or voltages == required_voltages
        ):
            bus_counts = self._bus_counts(bus_count)

        if self.architecture is not None:
            if not isinstance(self.architecture, str) or self.architecture not in GridArchitecture:
                add("architecture", "Unknown specialized architecture.")
            elif self.radial_overall or (levels_are_valid and voltages != required_voltages):
                voltage_label = "/".join(str(kv) for kv in sorted(required_voltages, reverse=True))
                add("architecture", f"The specialized architecture requires {voltage_label} kV and mixed topology.")
            elif slack_error is None and self.slack_voltage_kv != source_kv:
                add("slack_voltage_kv", f"The specialized architecture requires the source at {source_kv} kV.")
        transformers = self.transformers
        if not isinstance(transformers, (list, tuple)):
            add("transformers", "Must be a list or tuple of transformer configurations.")
        else:
            level_graph: nx.DiGraph[float] = nx.DiGraph()
            level_graph.add_nodes_from(voltages)
            pairs_are_valid = True
            declared_pairs = set()
            for index, transformer in enumerate(transformers):
                path = f"transformers[{index}]"
                if not isinstance(transformer, TransformerConfig):
                    add(path, "Must be a TransformerConfig.")
                    pairs_are_valid = False
                    continue
                endpoints_are_valid = True
                has_third = transformer.third_kv is not None
                terminal_fields = ("from_kv", "to_kv", "third_kv") if has_third else ("from_kv", "to_kv")
                for field_name in terminal_fields:
                    voltage = getattr(transformer, field_name)
                    reason = _number_error(voltage, minimum=0, strict_minimum=True)
                    if reason is None and levels_are_valid and voltage not in voltages:
                        reason = f"Voltage level {voltage:g} kV is not declared."
                    add(f"{path}.{field_name}", reason)
                    if reason is not None:
                        endpoints_are_valid = False

                if endpoints_are_valid and levels_are_valid:
                    high, low = transformer.from_kv, transformer.to_kv
                    if high <= low:
                        add(
                            f"{path}.from_kv",
                            "High-side voltage must be greater than low-side voltage.",
                        )
                        pairs_are_valid = False
                    elif transformer.third_kv is not None and transformer.third_kv >= low:
                        add(f"{path}.third_kv", "Third winding voltage must be below middle-side voltage.")
                        pairs_are_valid = False
                    elif (high, low) in declared_pairs:
                        add(path, f"Duplicate transformer pair {high:g}/{low:g} kV.")
                        pairs_are_valid = False
                    else:
                        # При строгом убывании напряжения две входящие пары
                        # уже исключают дерево, ориентированное от одной вершины.
                        if self.radial_overall is True and level_graph.in_degree(low):
                            add(
                                f"{path}.to_kv",
                                f"Radial profile requires a single parent for voltage level {low:g} kV.",
                            )
                        declared_pairs.add((high, low))
                        level_graph.add_edge(high, low)
                        if transformer.third_kv is not None:
                            level_graph.add_edge(high, transformer.third_kv)
                else:
                    pairs_are_valid = False
                passport_path = f"{path}.transformer_passports"
                passports = transformer.transformer_passports
                if not isinstance(passports, (tuple, list)):
                    add(passport_path, "Must be a list or tuple of TransformerPassport records.")
                elif not passports and has_third:
                    add(passport_path, "A complete three-winding transformer requires a passport.")
                elif passports:
                    from GridGenerator.transformer_catalog import TransformerPassport

                    model_kv = tuple(getattr(transformer, name) for name in terminal_fields)
                    for item, passport in enumerate(passports):
                        field_path = f"{passport_path}[{item}]"
                        if not isinstance(passport, TransformerPassport):
                            add(field_path, "Must be a TransformerPassport.")
                        elif endpoints_are_valid and not winding_voltages_match(model_kv, passport.nominal_kv):
                            add(field_path, "Winding voltage classes must match the declared terminals.")
                if has_third:
                    if self.radial_overall:
                        add(f"{path}.third_kv", "Complete three-winding apparatus requires a non-radial profile.")
                    if transformer.count_per_node != 1:
                        add(f"{path}.count_per_node", "A complete transformer connects one bus per winding.")

                add(f"{path}.r_ohm", _range_error(transformer.r_ohm, minimum=0, strict_minimum=True))
                add(f"{path}.x_ohm", _range_error(transformer.x_ohm))
                fraction_error = _number_error(transformer.fraction, minimum=0, maximum=1)
                add(f"{path}.fraction", fraction_error)
                counts_are_valid = True
                for field_name in ("count_per_node", "parallel_count", "site_count", "units_per_site"):
                    value = getattr(transformer, field_name)
                    if value is None and field_name in ("site_count", "units_per_site"):
                        continue
                    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                        add(f"{path}.{field_name}", "Must be a positive integer.")
                        counts_are_valid = False
                if (
                    self.architecture in (GridArchitecture.M1_URBAN_RING, GridArchitecture.M5_LONG_RADIAL)
                    and transformer.count_per_node != 1
                ):
                    add(f"{path}.count_per_node", "The architecture requires one 110 kV inlet per link.")
                if (
                    self.architecture == GridArchitecture.M5_LONG_RADIAL
                    and endpoints_are_valid
                    and not fraction_error
                    and 220 in bus_counts
                    and 110 in bus_counts
                ):
                    selected_hv = _transformer_hv_count(bus_counts[220], transformer.fraction)
                    self._validate_m5_sites(levels, bus_counts, selected_hv, transformer, path, add)

                if transformer._uses_physical_sites and counts_are_valid:
                    for field_name in ("count_per_node", "parallel_count"):
                        if getattr(transformer, field_name) != 1:
                            add(
                                f"{path}.{field_name}",
                                "Must be 1 when site_count or units_per_site is specified.",
                            )
                    if endpoints_are_valid and not fraction_error and bus_counts:
                        hv_count = bus_counts[transformer.from_kv]
                        lv_count = bus_counts[transformer.to_kv]
                        if transformer.third_kv is not None:
                            lv_count = min(lv_count, bus_counts[transformer.third_kv])
                        selected, sites = transformer._physical_counts(hv_count, lv_count, self.radial_overall)
                        if self.radial_overall and sites != selected:
                            add(f"{path}.site_count", f"Radial profile requires {selected} sites.")
                        elif sites > min(selected, lv_count):
                            add(
                                f"{path}.site_count",
                                f"At most {min(selected, lv_count)} sites are possible with "
                                f"{selected} selected high-side buses and {lv_count} low-side buses.",
                            )
                        elif transformer.units_per_site is not None and transformer.units_per_site * sites < selected:
                            minimum = (selected + sites - 1) // sites
                            add(
                                f"{path}.units_per_site",
                                f"At least {minimum} units per site are required for {selected} "
                                f"selected high-side buses at {sites} sites.",
                            )

            if levels_are_valid and pairs_are_valid:
                components = sorted(
                    (sorted(group, reverse=True) for group in nx.weakly_connected_components(level_graph)),
                    reverse=True,
                )
                if len(components) > 1:
                    isolated = [component[0] for component in components if len(component) == 1]
                    if isolated:
                        names = ", ".join(f"{voltage:g} kV" for voltage in isolated)
                        add("transformers", f"Isolated voltage levels: {names}.")
                    else:
                        groups = " | ".join("/".join(f"{voltage:g}" for voltage in group) for group in components)
                        add(
                            "transformers",
                            f"Voltage levels must be connected. Separate groups (kV): {groups}.",
                        )

        if bus_count is not _UNSPECIFIED:
            if not isinstance(bus_count, int) or isinstance(bus_count, bool):
                add("bus_count", "Total bus count must be an integer.")
            elif bus_count < 1 or (levels_are_sequence and bus_count < self.min_bus_count):
                minimum = max(1, self.min_bus_count) if levels_are_sequence else 1
                add("bus_count", f"Total bus count must be at least {minimum}.")
        if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool)):
            add("seed", "Must be an integer or None.")

        if errors:
            raise ProfileValidationError(errors)
