"""Предустановленные профили электрических сетей.

Профили основаны на справочных данных из
``specs/reference/Transmission_grid_overview.md`` и
``specs/reference/Distribution_grid_overview.md`` в этом репозитории.
Оглавление исходных материалов: ``specs/README.md``.

Каждая фабричная функция возвращает готовый :class:`GridProfile`,
пригодный для передачи в :func:`generate_grid`.
"""

from __future__ import annotations

from typing import Callable

from GridGenerator.grid_profile import (
    GridProfile,
    Topology,
    TransformerConfig,
    VoltageLevelConfig,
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
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=220,
                bus_fraction=0.15,
                topology=Topology.MESH,
                ring_density=0.3,
                parallel_line_fraction=0.2,
                line_r0=(0.059, 0.118),
                line_x0=(0.413, 0.435),
                line_b0=(-2.740e-6, -2.604e-6),
                line_length_km=(20, 120),
                load_p_mw=(50, 300),
                load_cos_phi=(0.95, 0.99),
                load_fraction=0.3,
                gen_fraction=0.3,
                gen_p_mw=(100, 500),
                gen_v_set_pu=(1.0, 1.05),
                gen_q_limits_pu=(-0.4, 0.6),
            ),
            VoltageLevelConfig(
                voltage_kv=110,
                bus_fraction=0.85,
                topology=Topology.RING,
                ring_density=0.2,
                parallel_line_fraction=0.15,
                line_r0=(0.118, 0.422),
                line_x0=(0.405, 0.444),
                line_b0=(-2.808e-6, -2.547e-6),
                line_length_km=(5, 40),
                load_p_mw=(20, 200),
                load_cos_phi=(0.92, 0.98),
                load_fraction=0.7,
                gen_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            TransformerConfig(
                from_kv=220,
                to_kv=110,
                r_ohm=(1.4, 4.38),
                x_ohm=(34.7, 86.7),
                count_per_node=1,
                parallel_count=2,
                fraction=1.0,
            ),
        ],
        slack_voltage_kv=220,
        slack_v_set_pu=1.0,
    )


def profile_m2_220_110_regional() -> GridProfile:
    """Профиль M2 — региональная сеть 220/110 кВ (меш + радиалы).

    Returns:
        Профиль сети с уровнями 220 и 110 кВ.
    """
    return GridProfile(
        name="M2_220_110_regional_mesh",
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=220,
                bus_fraction=0.25,
                topology=Topology.MESH,
                ring_density=0.35,
                parallel_line_fraction=0.25,
                line_r0=(0.059, 0.118),
                line_x0=(0.413, 0.435),
                line_b0=(-2.740e-6, -2.604e-6),
                line_length_km=(30, 180),
                load_p_mw=(50, 800),
                load_cos_phi=(0.95, 0.99),
                load_fraction=0.4,
                gen_fraction=0.2,
                gen_p_mw=(200, 800),
                gen_v_set_pu=(1.0, 1.05),
                gen_q_limits_pu=(-0.4, 0.6),
            ),
            VoltageLevelConfig(
                voltage_kv=110,
                bus_fraction=0.75,
                topology=Topology.MESH,
                ring_density=0.1,
                parallel_line_fraction=0.15,
                line_r0=(0.118, 0.422),
                line_x0=(0.405, 0.444),
                line_b0=(-2.808e-6, -2.547e-6),
                line_length_km=(10, 80),
                load_p_mw=(20, 300),
                load_cos_phi=(0.92, 0.98),
                load_fraction=0.7,
                gen_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            TransformerConfig(
                from_kv=220,
                to_kv=110,
                r_ohm=(0.87, 4.38),
                x_ohm=(22.0, 86.7),
                count_per_node=1,
                parallel_count=2,
                fraction=0.8,
            ),
        ],
        slack_voltage_kv=220,
        slack_v_set_pu=1.0,
    )


def profile_m3_500_220_backbone() -> GridProfile:
    """Профиль M3 — магистраль 500/220 кВ (коридоры + опорные ПС).

    Returns:
        Профиль сети с уровнями 500 и 220 кВ.
    """
    return GridProfile(
        name="M3_500_220_backbone",
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=500,
                bus_fraction=0.2,
                topology=Topology.MESH,
                ring_density=0.25,
                parallel_line_fraction=0.3,
                line_r0=(0.0197, 0.033),
                line_x0=(0.304, 0.310),
                line_b0=(-3.970e-6, -3.604e-6),
                line_length_km=(80, 350),
                load_p_mw=(0, 0),
                load_cos_phi=(0.95, 0.99),
                load_fraction=0.0,
                gen_fraction=0.5,
                gen_p_mw=(200, 1500),
                gen_v_set_pu=(1.0, 1.05),
                gen_q_limits_pu=(-0.4, 0.6),
            ),
            VoltageLevelConfig(
                voltage_kv=220,
                bus_fraction=0.8,
                topology=Topology.MESH,
                ring_density=0.2,
                parallel_line_fraction=0.2,
                line_r0=(0.059, 0.118),
                line_x0=(0.413, 0.435),
                line_b0=(-2.740e-6, -2.604e-6),
                line_length_km=(30, 200),
                load_p_mw=(50, 800),
                load_cos_phi=(0.95, 0.99),
                load_fraction=0.7,
                gen_fraction=0.1,
                gen_p_mw=(200, 800),
                gen_v_set_pu=(1.0, 1.05),
                gen_q_limits_pu=(-0.4, 0.6),
            ),
        ],
        transformers=[
            TransformerConfig(
                from_kv=500,
                to_kv=220,
                r_ohm=(0.55, 2.65),
                x_ohm=(40.0, 143.0),
                count_per_node=1,
                parallel_count=2,
                fraction=1.0,
            ),
        ],
        slack_voltage_kv=500,
        slack_v_set_pu=1.0,
    )


def profile_m4_750_intersystem() -> GridProfile:
    """Профиль M4 — сверхвысокое напряжение 750/500/330 кВ.

    Returns:
        Профиль сети с уровнями 750, 500 и 330 кВ.
    """
    return GridProfile(
        name="M4_750kv_intersystem",
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=750,
                bus_fraction=0.1,
                topology=Topology.MESH,
                ring_density=0.15,
                parallel_line_fraction=0.25,
                line_r0=(0.014, 0.024),
                line_x0=(0.286, 0.308),
                line_b0=(-4.13e-6, -3.76e-6),
                line_length_km=(150, 600),
                load_p_mw=(0, 0),
                load_cos_phi=(0.95, 0.99),
                load_fraction=0.0,
                gen_fraction=0.5,
                gen_p_mw=(500, 1500),
                gen_v_set_pu=(1.0, 1.05),
                gen_q_limits_pu=(-0.4, 0.6),
            ),
            VoltageLevelConfig(
                voltage_kv=500,
                bus_fraction=0.4,
                topology=Topology.MESH,
                ring_density=0.25,
                parallel_line_fraction=0.25,
                line_r0=(0.0197, 0.033),
                line_x0=(0.304, 0.310),
                line_b0=(-3.970e-6, -3.604e-6),
                line_length_km=(80, 350),
                load_p_mw=(100, 500),
                load_cos_phi=(0.95, 0.99),
                load_fraction=0.3,
                gen_fraction=0.3,
                gen_p_mw=(200, 1000),
                gen_v_set_pu=(1.0, 1.05),
                gen_q_limits_pu=(-0.4, 0.6),
            ),
            VoltageLevelConfig(
                voltage_kv=330,
                bus_fraction=0.5,
                topology=Topology.MESH,
                ring_density=0.2,
                parallel_line_fraction=0.2,
                line_r0=(0.0295, 0.059),
                line_x0=(0.320, 0.331),
                line_b0=(-3.790e-6, -3.410e-6),
                line_length_km=(40, 200),
                load_p_mw=(50, 400),
                load_cos_phi=(0.95, 0.99),
                load_fraction=0.6,
                gen_fraction=0.1,
                gen_p_mw=(100, 500),
                gen_v_set_pu=(1.0, 1.05),
                gen_q_limits_pu=(-0.4, 0.6),
            ),
        ],
        transformers=[
            TransformerConfig(
                from_kv=750,
                to_kv=500,
                r_ohm=(0.55, 2.65),
                x_ohm=(40.0, 143.0),
                count_per_node=1,
                parallel_count=2,
                fraction=1.0,
            ),
            TransformerConfig(
                from_kv=500,
                to_kv=330,
                r_ohm=(0.60, 2.78),
                x_ohm=(34.7, 106.0),
                count_per_node=1,
                parallel_count=2,
                fraction=0.7,
            ),
        ],
        slack_voltage_kv=750,
        slack_v_set_pu=1.0,
    )


def profile_m5_220_long_radial() -> GridProfile:
    """Профиль M5 — длинный радиал 220/110 кВ к удалённому потребителю.

    Returns:
        Профиль сети с уровнями 220 и 110 кВ.
    """
    return GridProfile(
        name="M5_220kv_long_radial",
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=220,
                bus_fraction=0.3,
                topology=Topology.RADIAL,
                ring_density=0.0,
                parallel_line_fraction=0.15,
                line_r0=(0.059, 0.118),
                line_x0=(0.413, 0.435),
                line_b0=(-2.740e-6, -2.604e-6),
                line_length_km=(40, 200),
                load_p_mw=(20, 200),
                load_cos_phi=(0.95, 0.99),
                load_fraction=0.3,
                gen_fraction=0.2,
                gen_p_mw=(100, 500),
                gen_v_set_pu=(1.0, 1.05),
                gen_q_limits_pu=(-0.4, 0.6),
            ),
            VoltageLevelConfig(
                voltage_kv=110,
                bus_fraction=0.7,
                topology=Topology.MESH,
                ring_density=0.05,
                parallel_line_fraction=0.1,
                line_r0=(0.118, 0.422),
                line_x0=(0.405, 0.444),
                line_b0=(-2.808e-6, -2.547e-6),
                line_length_km=(10, 80),
                load_p_mw=(20, 200),
                load_cos_phi=(0.92, 0.98),
                load_fraction=0.8,
                gen_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            TransformerConfig(
                from_kv=220,
                to_kv=110,
                r_ohm=(1.4, 4.38),
                x_ohm=(34.7, 86.7),
                count_per_node=1,
                parallel_count=2,
                fraction=0.5,
            ),
        ],
        slack_voltage_kv=220,
        slack_v_set_pu=1.0,
    )


# ======================================================================
#  Распределительные профили (Distribution)
# ======================================================================


def profile_a_urban_10kv() -> GridProfile:
    """Профиль A — городская кабельная сеть 10/0.4 кВ.

    Кабельные линии 10 кВ (СПЭ/бумажная изоляция) и 0.4 кВ.

    Returns:
        Профиль городской распределительной сети.
    """
    return GridProfile(
        name="A_urban_10kv",
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=10,
                bus_fraction=0.35,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # СПЭ-кабель 10 кВ, Al, 70-300 мм²
                line_r0=(0.100, 0.443),
                line_x0=(0.096, 0.119),
                line_b0=(0.0, 0.0),
                line_length_km=(0.1, 1.0),
                load_p_mw=(0.0, 0.0),
                load_cos_phi=(0.92, 0.98),
                load_fraction=0.0,
                gen_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
            VoltageLevelConfig(
                voltage_kv=0.4,
                bus_fraction=0.65,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # Кабель 0.4 кВ, Al
                line_r0=(0.129, 3.100),
                line_x0=(0.059, 0.073),
                line_b0=(0.0, 0.0),
                line_length_km=(0.02, 0.3),
                load_p_mw=(0.01, 0.25),
                load_cos_phi=(0.92, 0.97),
                load_fraction=0.8,
                gen_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            TransformerConfig(
                from_kv=10,
                to_kv=0.4,
                # ТМ-250…1000/10
                r_ohm=(1.22, 5.92),
                x_ohm=(5.36, 17.0),
                count_per_node=1,
                fraction=0.8,
            ),
        ],
        slack_voltage_kv=10,
        slack_v_set_pu=1.0,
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
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=10,
                bus_fraction=0.35,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # ВЛ 10 кВ, АС 25-150 мм²
                line_r0=(0.194, 1.150),
                line_x0=(0.349, 0.402),
                line_b0=(0.0, 0.0),
                line_length_km=(0.2, 3.0),
                load_p_mw=(0.0, 0.0),
                load_cos_phi=(0.92, 0.98),
                load_fraction=0.0,
                gen_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
            VoltageLevelConfig(
                voltage_kv=0.4,
                bus_fraction=0.65,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # СИП 0.4 кВ
                line_r0=(0.129, 1.940),
                line_x0=(0.059, 0.073),
                line_b0=(0.0, 0.0),
                line_length_km=(0.05, 0.6),
                load_p_mw=(0.005, 0.1),
                load_cos_phi=(0.90, 0.95),
                load_fraction=0.85,
                gen_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            TransformerConfig(
                from_kv=10,
                to_kv=0.4,
                # КТП 25…250/10
                r_ohm=(5.92, 96.0),
                x_ohm=(17.0, 152.3),
                count_per_node=1,
                fraction=0.7,
            ),
        ],
        slack_voltage_kv=10,
        slack_v_set_pu=1.0,
        radial_overall=True,
    )


def profile_c_mixed_10kv() -> GridProfile:
    """Профиль C — смешанная сеть 10/0.4 кВ (город-спутник/промзона).

    Кабельно-воздушные линии 10 кВ и смешанные 0.4 кВ.

    Returns:
        Профиль смешанной распределительной сети.
    """
    return GridProfile(
        name="C_mixed_10kv",
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=10,
                bus_fraction=0.35,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # Смесь кабеля и ВЛ 10 кВ
                line_r0=(0.100, 0.620),
                line_x0=(0.083, 0.402),
                line_b0=(0.0, 0.0),
                line_length_km=(0.1, 2.0),
                load_p_mw=(0.5, 5.0),
                load_cos_phi=(0.92, 0.97),
                load_fraction=0.15,
                gen_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
            VoltageLevelConfig(
                voltage_kv=0.4,
                bus_fraction=0.65,
                topology=Topology.RADIAL,
                ring_density=0.0,
                # Смесь кабеля и СИП 0.4 кВ
                line_r0=(0.129, 1.940),
                line_x0=(0.059, 0.073),
                line_b0=(0.0, 0.0),
                line_length_km=(0.03, 0.4),
                load_p_mw=(0.01, 0.2),
                load_cos_phi=(0.91, 0.97),
                load_fraction=0.8,
                gen_fraction=0.0,
                gen_p_mw=(0, 0),
            ),
        ],
        transformers=[
            TransformerConfig(
                from_kv=10,
                to_kv=0.4,
                # ТМ-100…630/10
                r_ohm=(1.91, 19.7),
                x_ohm=(8.73, 40.7),
                count_per_node=1,
                fraction=0.75,
            ),
        ],
        slack_voltage_kv=10,
        slack_v_set_pu=1.0,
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
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=110,
                bus_fraction=1.0,
                topology=Topology.MESH,
                ring_density=0.2,
                parallel_line_fraction=0.1,
                line_r0=(0.118, 0.301),
                line_x0=(0.405, 0.434),
                line_b0=(-2.808e-6, -2.547e-6),
                line_length_km=(10, 60),
                load_p_mw=(10, 100),
                load_cos_phi=(0.92, 0.98),
                load_fraction=0.7,
                gen_fraction=0.15,
                gen_p_mw=(50, 300),
                gen_v_set_pu=(1.0, 1.05),
                gen_q_limits_pu=(-0.4, 0.6),
            ),
        ],
        transformers=[],
        slack_voltage_kv=110,
        slack_v_set_pu=1.0,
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


def get_profile(name: str) -> GridProfile:
    """Возвращает предустановленный профиль по имени.

    Args:
        name: Ключ профиля (``"M1"``, ``"M2"``, …, ``"A"``,
            ``"B"``, ``"C"``, ``"simple_110"``).

    Returns:
        Готовый :class:`GridProfile`.

    Raises:
        KeyError: Если профиль с таким именем не зарегистрирован.
    """
    if name not in PROFILE_CATALOG:
        available = ", ".join(sorted(PROFILE_CATALOG.keys()))
        raise KeyError(
            f"Unknown profile '{name}'. Available: {available}"
        )
    return PROFILE_CATALOG[name]()
