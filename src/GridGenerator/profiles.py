"""Предустановленные профили электрических сетей.

Профили основаны на справочных данных из
``specs/reference/Transmission_grid_overview.md`` и
``specs/reference/Distribution_grid_overview.md`` в этом репозитории.
Оглавление исходных материалов: ``specs/README.md``.

Каждая фабричная функция возвращает готовый :class:`GridProfile`,
пригодный для передачи в :func:`generate_grid`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TypedDict

from GridGenerator.grid_profile import (
    GridArchitecture,
    GridProfile,
    ProfileValidationError,
    Topology,
    TransformerConfig,
    VoltageLevelConfig,
    _number_error,
)
from GridGenerator.line_catalog import (
    AERIAL_04_KV,
    CABLE_04_KV,
    CABLE_10_KV,
    OVERHEAD_10_KV,
    OVERHEAD_110_KV,
    OVERHEAD_220_KV,
    OVERHEAD_330_KV,
    OVERHEAD_500_KV,
    OVERHEAD_750_KV,
)
from GridGenerator.model import LinePassport
from GridGenerator.operating_scenarios import (
    DISTRIBUTION_SCENARIO,
    M1_SCENARIO,
    M2_SCENARIO,
    M3_SCENARIO,
    M4_SCENARIO,
    M5_SCENARIO,
    SIMPLE_SCENARIO,
)
from GridGenerator.transformer_catalog import transformer_passport_for


class _LineParameters(TypedDict):
    line_r0: tuple[float, float]
    line_x0: tuple[float, float]
    line_b0: tuple[float, float]
    line_passports: tuple[LinePassport, ...]


def _line_parameters(passports: tuple[LinePassport, ...]) -> _LineParameters:
    r0 = [entry.r0_ohm_per_km for entry in passports]
    x0 = [entry.x0_ohm_per_km for entry in passports]
    b0 = [entry.b0_siemens_per_km for entry in passports]
    return _LineParameters(
        line_r0=(min(r0), max(r0)),
        line_x0=(min(x0), max(x0)),
        line_b0=(min(b0), max(b0)),
        line_passports=passports,
    )


_OVERHEAD_500_KV_LENGTH_KM = (80, 350)
_TRANSMISSION_LOAD_COS_PHI = (0.95, 0.99)
_TRANSMISSION_GEN_Q_LIMITS_PU = (-0.4, 0.6)

_OVERHEAD_110_KV = _line_parameters(OVERHEAD_110_KV)
_OVERHEAD_220_KV = _line_parameters(OVERHEAD_220_KV)
_OVERHEAD_500_KV = _line_parameters(OVERHEAD_500_KV)


def _catalogue_transformer(
    from_kv: float,
    to_kv: float,
    *,
    fraction: float = 1.0,
    parallel_count: int = 1,
    distribution: str | None = None,
) -> TransformerConfig:
    passport = transformer_passport_for(from_kv, to_kv, distribution=distribution)
    assert passport is not None
    impedance = passport.pair_impedance_ohm(reference_kv=from_kv)
    return TransformerConfig(
        from_kv,
        to_kv,
        r_ohm=(impedance.real, impedance.real),
        x_ohm=(impedance.imag, impedance.imag),
        fraction=fraction,
        parallel_count=parallel_count,
        transformer_passports=(passport,),
    )


# ======================================================================
#  Магистральные профили (Transmission)
# ======================================================================


def profile_m1_110kv_urban_ring() -> GridProfile:
    """Профиль M1 — городское кольцо 110 кВ с подпиткой 220 кВ.

    Returns:
        Профиль сети с уровнями 220 и 110 кВ.
    """
    return GridProfile(
        name="M1_110kv_urban_ring",
        operating_scenario=M1_SCENARIO,
        architecture=GridArchitecture.M1_URBAN_RING,
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=220,
                bus_fraction=0.15,
                topology=Topology.MESH,
                ring_density=0.3,
                parallel_line_fraction=0.2,
                **_OVERHEAD_220_KV,
                line_length_km=(20, 120),
                load_p_mw=(50, 300),
                load_cos_phi=_TRANSMISSION_LOAD_COS_PHI,
                load_fraction=0.3,
                gen_fraction=0.3,
                gen_p_mw=(100, 500),
                gen_q_limits_pu=_TRANSMISSION_GEN_Q_LIMITS_PU,
                gen_v_set_pu=(0.995, 1.005),
            ),
            VoltageLevelConfig(
                voltage_kv=110,
                bus_fraction=0.85,
                topology=Topology.RING,
                ring_density=0.2,
                parallel_line_fraction=0.15,
                **_OVERHEAD_110_KV,
                line_length_km=(5, 40),
                load_p_mw=(20, 200),
                load_fraction=0.7,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            _catalogue_transformer(
                from_kv=220,
                to_kv=110,
                parallel_count=2,
            ),
        ],
        slack_voltage_kv=220,
    )


def profile_m2_220_110_regional() -> GridProfile:
    """Профиль M2 — региональная сеть 220/110 кВ (меш + радиалы).

    Returns:
        Профиль сети с уровнями 220 и 110 кВ.
    """
    return GridProfile(
        name="M2_220_110_regional_mesh",
        architecture=GridArchitecture.M2_REGIONAL_RING,
        operating_scenario=M2_SCENARIO,
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=220,
                bus_fraction=0.25,
                topology=Topology.RING,
                ring_density=0.09,
                parallel_line_fraction=0.25,
                **_OVERHEAD_220_KV,
                line_length_km=(30, 180),
                load_p_mw=(50, 800),
                load_cos_phi=_TRANSMISSION_LOAD_COS_PHI,
                load_fraction=0.4,
                gen_fraction=0.2,
                gen_p_mw=(200, 800),
                gen_q_limits_pu=_TRANSMISSION_GEN_Q_LIMITS_PU,
                gen_v_set_pu=(0.995, 1.005),
            ),
            VoltageLevelConfig(
                voltage_kv=110,
                bus_fraction=0.75,
                topology=Topology.MESH,
                ring_density=0.1,
                parallel_line_fraction=0.15,
                **_OVERHEAD_110_KV,
                line_length_km=(10, 80),
                load_p_mw=(20, 300),
                load_fraction=0.7,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            _catalogue_transformer(
                from_kv=220,
                to_kv=110,
                parallel_count=2,
                fraction=0.8,
            ),
        ],
        slack_voltage_kv=220,
    )


def profile_m3_500_220_backbone() -> GridProfile:
    """Профиль M3 — магистраль 500/220 кВ (коридоры + опорные ПС).

    Returns:
        Профиль сети с уровнями 500 и 220 кВ.
    """
    return GridProfile(
        name="M3_500_220_backbone",
        architecture=GridArchitecture.M3_INTERREGIONAL_RING,
        operating_scenario=M3_SCENARIO,
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=500,
                bus_fraction=0.2,
                topology=Topology.RING,
                ring_density=0.0,
                parallel_line_fraction=0.35,
                **_OVERHEAD_500_KV,
                line_length_km=_OVERHEAD_500_KV_LENGTH_KM,
                load_p_mw=(0, 0),
                load_cos_phi=_TRANSMISSION_LOAD_COS_PHI,
                load_fraction=0.0,
                gen_fraction=0.5,
                gen_p_mw=(200, 1500),
                gen_q_limits_pu=_TRANSMISSION_GEN_Q_LIMITS_PU,
                gen_v_set_pu=(0.995, 1.005),
            ),
            VoltageLevelConfig(
                voltage_kv=220,
                bus_fraction=0.8,
                topology=Topology.MESH,
                ring_density=0.2,
                parallel_line_fraction=0.2,
                **_OVERHEAD_220_KV,
                line_length_km=(30, 200),
                load_p_mw=(50, 800),
                load_cos_phi=_TRANSMISSION_LOAD_COS_PHI,
                load_fraction=0.7,
                gen_fraction=0.1,
                gen_p_mw=(200, 800),
                gen_q_limits_pu=_TRANSMISSION_GEN_Q_LIMITS_PU,
                gen_v_set_pu=(0.995, 1.005),
            ),
        ],
        transformers=[
            _catalogue_transformer(
                from_kv=500,
                to_kv=220,
                parallel_count=2,
            ),
        ],
        slack_voltage_kv=500,
    )


def profile_m4_750_intersystem() -> GridProfile:
    """Профиль M4 — сверхвысокое напряжение 750/500/330 кВ.

    Returns:
        Профиль сети с уровнями 750, 500 и 330 кВ.
    """
    return GridProfile(
        name="M4_750kv_intersystem",
        operating_scenario=M4_SCENARIO,
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=750,
                bus_fraction=0.1,
                topology=Topology.MESH,
                ring_density=0.15,
                parallel_line_fraction=0.25,
                **_line_parameters(OVERHEAD_750_KV),
                line_length_km=(150, 600),
                load_p_mw=(0, 0),
                load_cos_phi=_TRANSMISSION_LOAD_COS_PHI,
                load_fraction=0.0,
                gen_fraction=0.5,
                gen_p_mw=(500, 1500),
                gen_q_limits_pu=_TRANSMISSION_GEN_Q_LIMITS_PU,
                gen_v_set_pu=(0.995, 1.005),
            ),
            VoltageLevelConfig(
                voltage_kv=500,
                bus_fraction=0.4,
                topology=Topology.MESH,
                ring_density=0.25,
                parallel_line_fraction=0.25,
                **_OVERHEAD_500_KV,
                line_length_km=_OVERHEAD_500_KV_LENGTH_KM,
                load_p_mw=(100, 500),
                load_cos_phi=_TRANSMISSION_LOAD_COS_PHI,
                load_fraction=0.3,
                gen_fraction=0.3,
                gen_p_mw=(200, 1000),
                gen_q_limits_pu=_TRANSMISSION_GEN_Q_LIMITS_PU,
                gen_v_set_pu=(0.995, 1.005),
            ),
            VoltageLevelConfig(
                voltage_kv=330,
                bus_fraction=0.5,
                topology=Topology.MESH,
                ring_density=0.2,
                parallel_line_fraction=0.2,
                **_line_parameters(OVERHEAD_330_KV),
                line_length_km=(40, 200),
                load_p_mw=(50, 400),
                load_cos_phi=_TRANSMISSION_LOAD_COS_PHI,
                load_fraction=0.6,
                gen_fraction=0.1,
                gen_p_mw=(100, 500),
                gen_q_limits_pu=_TRANSMISSION_GEN_Q_LIMITS_PU,
                gen_v_set_pu=(0.995, 1.005),
            ),
        ],
        transformers=[
            _catalogue_transformer(
                from_kv=750,
                to_kv=500,
                parallel_count=2,
            ),
            _catalogue_transformer(
                from_kv=500,
                to_kv=330,
                parallel_count=2,
                fraction=0.7,
            ),
        ],
        slack_voltage_kv=750,
        architecture=GridArchitecture.M4_EHV_INTERCONNECT,
    )


def profile_m5_220_long_radial() -> GridProfile:
    """Профиль M5 — длинный радиал 220/110 кВ к удалённому потребителю.

    Опорная площадка питает приёмный район 110 кВ через главный ход 220 кВ.
    На типовых размерах ход имеет длину 150–500 км и боковые ответвления.

    Returns:
        Профиль сети с уровнями 220 и 110 кВ.
    """
    return GridProfile(
        name="M5_220kv_long_radial",
        operating_scenario=M5_SCENARIO,
        architecture=GridArchitecture.M5_LONG_RADIAL,
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=220,
                bus_fraction=0.3,
                topology=Topology.RADIAL,
                ring_density=0.0,
                parallel_line_fraction=0.0,
                **_OVERHEAD_220_KV,
                line_length_km=(40, 200),
                load_p_mw=(20, 200),
                load_cos_phi=_TRANSMISSION_LOAD_COS_PHI,
                load_fraction=0.0,
                gen_fraction=0.0,
                gen_p_mw=(100, 500),
                gen_q_limits_pu=_TRANSMISSION_GEN_Q_LIMITS_PU,
                gen_v_set_pu=(0.995, 1.005),
            ),
            VoltageLevelConfig(
                voltage_kv=110,
                bus_fraction=0.7,
                topology=Topology.MESH,
                ring_density=0.05,
                parallel_line_fraction=0.1,
                **_OVERHEAD_110_KV,
                line_length_km=(10, 80),
                load_p_mw=(20, 200),
                load_fraction=0.8,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            _catalogue_transformer(
                from_kv=220,
                to_kv=110,
                parallel_count=2,
                fraction=0.5,
            ),
        ],
        slack_voltage_kv=220,
    )


# ======================================================================
#  Распределительные профили (Distribution)
# ======================================================================


def profile_a_urban_10kv() -> GridProfile:
    """Профиль A — городская кабельная сеть 10/0.4 кВ.

    Кабельные линии 10 кВ с изоляцией из СПЭ и КЛ 0.4 кВ.

    Returns:
        Профиль городской распределительной сети.
    """
    return GridProfile(
        name="A_urban_10kv",
        operating_scenario=DISTRIBUTION_SCENARIO,
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=10,
                bus_fraction=0.35,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # СПЭ-кабель 10 кВ, Al, 70–240 мм²
                **_line_parameters(CABLE_10_KV),
                line_length_km=(0.1, 1.0),
                load_p_mw=(0.0, 0.0),
                load_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
            VoltageLevelConfig(
                voltage_kv=0.4,
                bus_fraction=0.65,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # Кабель 0.4 кВ, Al
                **_line_parameters(CABLE_04_KV),
                line_length_km=(0.02, 0.3),
                load_p_mw=(0.01, 0.25),
                load_cos_phi=(0.92, 0.97),
                load_fraction=0.8,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            _catalogue_transformer(
                from_kv=10,
                to_kv=0.4,
                distribution="A",
                fraction=0.8,
            ),
        ],
        slack_voltage_kv=10,
        radial_overall=True,
    )


def profile_b_rural_10kv() -> GridProfile:
    """Профиль B — сельская/пригородная сеть ВЛ 10/0.4 кВ.

    ВЛ 10 кВ (неизолированные провода) и СИП 0.4 кВ.

    Returns:
        Профиль сельской распределительной сети.
    """
    return GridProfile(
        name="B_rural_10kv",
        operating_scenario=DISTRIBUTION_SCENARIO,
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=10,
                bus_fraction=0.35,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # ВЛ 10 кВ, А и АС 25–120 мм²
                **_line_parameters(OVERHEAD_10_KV),
                line_length_km=(0.2, 3.0),
                load_p_mw=(0.0, 0.0),
                load_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
            VoltageLevelConfig(
                voltage_kv=0.4,
                bus_fraction=0.65,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # СИП 0.4 кВ
                **_line_parameters(AERIAL_04_KV),
                line_length_km=(0.05, 0.6),
                load_p_mw=(0.005, 0.1),
                load_cos_phi=(0.90, 0.95),
                load_fraction=0.85,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            _catalogue_transformer(
                from_kv=10,
                to_kv=0.4,
                distribution="B",
                fraction=0.7,
            ),
        ],
        slack_voltage_kv=10,
        radial_overall=True,
    )


def profile_c_mixed_10kv() -> GridProfile:
    """Профиль C — смешанная сеть 10/0.4 кВ (город-спутник/промзона).

    Линии обоих классов напряжения имеют кабельные и воздушные исполнения.

    Returns:
        Профиль смешанной распределительной сети.
    """
    return GridProfile(
        name="C_mixed_10kv",
        operating_scenario=DISTRIBUTION_SCENARIO,
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=10,
                bus_fraction=0.35,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # Смесь кабеля и ВЛ 10 кВ
                **_line_parameters(CABLE_10_KV + OVERHEAD_10_KV[2:]),
                line_length_km=(0.1, 2.0),
                load_p_mw=(0.5, 5.0),
                load_cos_phi=(0.92, 0.97),
                load_fraction=0.15,
                gen_p_mw=(0, 0),
            ),
            VoltageLevelConfig(
                voltage_kv=0.4,
                bus_fraction=0.65,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # Смесь кабеля и СИП 0.4 кВ
                **_line_parameters(CABLE_04_KV + AERIAL_04_KV),
                line_length_km=(0.03, 0.4),
                load_p_mw=(0.01, 0.2),
                load_cos_phi=(0.91, 0.97),
                load_fraction=0.8,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            _catalogue_transformer(
                from_kv=10,
                to_kv=0.4,
                distribution="C",
                fraction=0.75,
            ),
        ],
        slack_voltage_kv=10,
        radial_overall=True,
    )


# ======================================================================
#  Простые «учебные» профили
# ======================================================================


def profile_simple_110kv() -> GridProfile:
    """Простой профиль 110 кВ для учебных расчётов.

    Одноуровневая сеть 110 кВ — удобна для отладки расчёта
    установившегося режима.

    Returns:
        Простой одноуровневый профиль.
    """
    return GridProfile(
        name="simple_110kv",
        operating_scenario=SIMPLE_SCENARIO,
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=110,
                topology=Topology.MESH,
                ring_density=0.2,
                parallel_line_fraction=0.1,
                **_line_parameters(OVERHEAD_110_KV[1:]),
                line_length_km=(10, 60),
                load_p_mw=(10, 100),
                load_fraction=0.7,
                gen_fraction=0.15,
                gen_p_mw=(50, 300),
                gen_q_limits_pu=_TRANSMISSION_GEN_Q_LIMITS_PU,
                gen_v_set_pu=(0.995, 1.005),
            ),
        ],
        slack_voltage_kv=110,
    )


# ======================================================================
#  Каталог профилей
# ======================================================================

PROFILE_CATALOG: dict[str, Callable[[], GridProfile]] = {
    "M1": profile_m1_110kv_urban_ring,
    "M2": profile_m2_220_110_regional,
    "M3": profile_m3_500_220_backbone,
    "M4": profile_m4_750_intersystem,
    "M5": profile_m5_220_long_radial,
    "A": profile_a_urban_10kv,
    "B": profile_b_rural_10kv,
    "C": profile_c_mixed_10kv,
    "simple_110": profile_simple_110kv,
}


def get_profile(name: str, *, voltage_classes: Iterable[float] | None = None) -> GridProfile:
    """Возвращает предустановленный профиль по имени.

    Args:
        name: Ключ профиля (``"M1"``, ``"M2"``, …, ``"A"``,
            ``"B"``, ``"C"``, ``"simple_110"``).
        voltage_classes: Выбранные классы напряжения в кВ. По умолчанию
            используются все уровни и исходная архитектура профиля.

    Returns:
        Готовый :class:`GridProfile`.

    Raises:
        KeyError: Если профиль с таким именем не зарегистрирован.
        ProfileValidationError: Если выбор пуст или содержит недопустимый
            для профиля класс напряжения.
    """
    if name not in PROFILE_CATALOG:
        available = ", ".join(sorted(PROFILE_CATALOG.keys()))
        raise KeyError(f"Unknown profile '{name}'. Available: {available}")
    profile = PROFILE_CATALOG[name]()
    if voltage_classes is None:
        return profile

    available_classes = {level.voltage_kv for level in profile.voltage_levels}
    selected_classes: set[float] = set()
    if not isinstance(voltage_classes, Iterable) or isinstance(voltage_classes, (str, bytes)):
        raise ProfileValidationError([("voltage_classes", "Select voltage classes in kV.")])
    for voltage in voltage_classes:
        reason = _number_error(voltage, minimum=0, strict_minimum=True)
        if reason is not None:
            raise ProfileValidationError([("voltage_classes", reason)])
        if voltage not in available_classes:
            raise ProfileValidationError(
                [("voltage_classes", f"Voltage class {voltage:g} kV is unavailable for profile {name}.")]
            )
        selected_classes.add(voltage)
    if not selected_classes:
        raise ProfileValidationError([("voltage_classes", "Select at least one voltage class.")])
    if selected_classes == available_classes:
        return profile

    profile.voltage_levels = [level for level in profile.voltage_levels if level.voltage_kv in selected_classes]
    profile.transformers = [
        transformer
        for transformer in profile.transformers
        if transformer.from_kv in selected_classes
        and transformer.to_kv in selected_classes
        and (transformer.third_kv is None or transformer.third_kv in selected_classes)
    ]
    if profile.architecture == GridArchitecture.M4_EHV_INTERCONNECT and selected_classes == {750, 330}:
        profile.transformers.append(_catalogue_transformer(750, 330, parallel_count=2, fraction=0.7))
    if profile.slack_voltage_kv not in selected_classes:
        profile.slack_voltage_kv = max(selected_classes)
    profile.architecture = None
    return profile
