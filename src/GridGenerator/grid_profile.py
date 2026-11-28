"""Конфигурация профиля сети для генератора.

Модуль содержит dataclass-ы, описывающие параметры генерируемой
электрической сети: уровни напряжения, параметры линий,
трансформаторов, нагрузки и генерации.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Literal, Tuple


@dataclass(slots=True)
class VoltageLevelConfig:
    """Конфигурация одного уровня напряжения.

    Attributes:
        voltage_kv: Номинальное напряжение, кВ.
        bus_fraction: Доля узлов на этом уровне (сумма по всем
            уровням должна равняться 1.0).
        topology: Тип топологии — ``"mesh"``, ``"ring"`` или
            ``"radial"``.
        ring_density: Плотность дополнительных рёбер-перемычек
            (0.0 — дерево, 1.0 — много циклов).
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
    topology: Literal["radial", "ring", "mesh"] = "radial"
    ring_density: float = 0.0
    parallel_line_fraction: float = 0.0

    # Удельные параметры линий
    line_r0: Tuple[float, float] = (0.1, 0.5)
    line_x0: Tuple[float, float] = (0.3, 0.45)
    line_b0: Tuple[float, float] = (0.0, 0.0)
    line_length_km: Tuple[float, float] = (5.0, 50.0)

    # Нагрузка
    load_p_mw: Tuple[float, float] = (10.0, 100.0)
    load_cos_phi: Tuple[float, float] = (0.92, 0.98)
    load_fraction: float = 0.6

    # Генерация
    gen_fraction: float = 0.0
    gen_p_mw: Tuple[float, float] = (50.0, 500.0)
    gen_v_set_pu: Tuple[float, float] = (1.00, 1.05)
    gen_q_limits_pu: Tuple[float, float] = (-0.5, 0.5)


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
        count_per_node: Число трансформаторов на каждый связываемый
            узел ВН (1 или 2 — для резервирования).
        parallel_count: Число параллельных трансформаторов на одну
            связь (1 — без параллелей, 2 — двухцепная).
        fraction: Доля узлов ВН, от которых идут трансформаторы
            к НН (0.0 … 1.0).

    Note:
        Ветвь ориентирована от ВН к НН. Генератор задаёт
        ``kt = U_nom_НН / U_nom_ВН``, поэтому ``0 < kt < 1``.
    """

    from_kv: float
    to_kv: float
    r_ohm: Tuple[float, float] = (0.5, 5.0)
    x_ohm: Tuple[float, float] = (10.0, 60.0)
    count_per_node: int = 1
    parallel_count: int = 1
    fraction: float = 1.0


@dataclass(slots=True)
class GridProfile:
    """Профиль генерируемой электрической сети.

    Attributes:
        name: Название профиля (для логирования/отладки).
        voltage_levels: Список конфигураций уровней напряжения
            (от высшего к низшему).
        transformers: Список конфигураций межуровневых
            трансформаторов.
        slack_voltage_kv: Напряжение, на котором размещается
            балансирующий (VD) узел.
        slack_v_set_pu: Уставка напряжения балансирующего узла
            (в о.е. от номинала).
        radial_overall: Если ``True``, топология всей сети
            (включая трансформаторные связи между уровнями)
            строится радиальной. НН-уровни разбиваются на
            независимые радиальные поддеревья (по одному на
            трансформаторную подстанцию). Предназначено для
            распределительных сетей 10/6/0,4 кВ.
    """

    name: str = "custom"
    voltage_levels: List[VoltageLevelConfig] = field(default_factory=list)
    transformers: List[TransformerConfig] = field(default_factory=list)
    slack_voltage_kv: float = 110.0
    slack_v_set_pu: float = 1.0
    radial_overall: bool = False
