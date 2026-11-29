"""Назначение электрических параметров элементам сети.

Модуль содержит функции для генерации случайных, но реалистичных
электрических параметров линий, трансформаторов, нагрузок и
генераторов на основе конфигурации :class:`GridProfile`.
"""

from __future__ import annotations

import math
import random
from typing import List, Optional, Set, Tuple

from GridGenerator.model import BranchKind, Bus, BusType, Line, Route

from GridGenerator.grid_profile import (
    TransformerConfig,
    VoltageLevelConfig,
)


def _uniform(bounds: Tuple[float, float], *, rng: random.Random) -> float:
    """Возвращает равномерно распределённое число из заданных границ."""
    return rng.uniform(bounds[0], bounds[1])


# ======================================================================
#  Создание линий
# ======================================================================


def create_line_from_edge(
    start_bus: Bus,
    end_bus: Bus,
    level_cfg: VoltageLevelConfig,
    *,
    rng: random.Random,
    route: Route,
) -> Line:
    """Создаёт линию с параметрами уровня напряжения.

    Параметры ``R``, ``X``, ``B`` вычисляются как произведение
    удельных величин (Ом/км, См/км) на длину физической трассы.
    Знак ``B`` сохраняется из профиля: отрицательный — ёмкостная
    проводимость, положительный — индуктивная. Это полная проводимость
    шунта линии; на каждом конце П-схемы учитывается её половина.

    Args:
        start_bus: Начальный узел.
        end_bus: Конечный узел.
        level_cfg: Конфигурация уровня напряжения.
        route: Общая физическая трасса цепей.
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Объект :class:`Line` с заполненными параметрами.
    """
    length_km = route.length_km
    passport = rng.choice(level_cfg.line_passports) if level_cfg.line_passports else None
    if passport is None:
        r0 = _uniform(level_cfg.line_r0, rng=rng)
        x0 = _uniform(level_cfg.line_x0, rng=rng)
        b0 = _uniform(level_cfg.line_b0, rng=rng)
    else:
        r0 = passport.r0_ohm_per_km
        x0 = passport.x0_ohm_per_km
        b0 = passport.b0_siemens_per_km

    r = r0 * length_km
    x = x0 * length_km
    b = b0 * length_km
    g = 0.0  # Активная проводимость обычно пренебрежимо мала

    return Line(
        start_bus=start_bus,
        end_bus=end_bus,
        r=r,
        x=x,
        g=g,
        b=b,
        kt=1,
        kind=BranchKind.LINE,
        route_id=route.route_id,
        length_km=length_km,
        passport=passport,
    )


def create_transformer_line(
    hv_bus: Bus,
    lv_bus: Bus,
    tr_cfg: TransformerConfig,
    *,
    rng: random.Random,
) -> Line:
    """Создаёт линию-трансформатор между уровнями напряжения.

    Ветвь направлена от ``hv_bus`` (начало, ВН) к ``lv_bus`` (конец, НН).
    Коэффициент трансформации ``kt = lv_bus.u_nom / hv_bus.u_nom``;
    например, для 110 → 10 кВ ``kt = 10 / 110``.
    Сопротивления ``r_ohm`` и ``x_ohm`` приведены к стороне начала (ВН).
    Шунтовые проводимости создаваемого трансформатора равны нулю.

    Args:
        hv_bus: Узел высшего напряжения.
        lv_bus: Узел низшего напряжения.
        tr_cfg: Конфигурация трансформатора.
        rng: Генератор случайных чисел текущей сети.

    Returns:
        Объект :class:`Line` с ``kt != 1``.
    """
    r = _uniform(tr_cfg.r_ohm, rng=rng)
    x = _uniform(tr_cfg.x_ohm, rng=rng)

    kt = lv_bus.u_nom / hv_bus.u_nom

    return Line(
        start_bus=hv_bus,
        end_bus=lv_bus,
        r=r,
        x=x,
        g=0.0,
        b=0.0,
        kt=kt,
        kind=BranchKind.TRANSFORMER,
    )


# ======================================================================
#  Назначение нагрузки и генерации
# ======================================================================


def assign_loads(
    buses: List[Bus],
    level_cfg: VoltageLevelConfig,
    *,
    rng: random.Random,
) -> None:
    """Назначает случайную нагрузку узлам уровня напряжения.

    Число узлов с нагрузкой определяется ``level_cfg.load_fraction``.
    Для каждого узла с нагрузкой генерируются ``p_load`` и
    ``q_load`` на основе ``load_p_mw`` и ``load_cos_phi``.

    Args:
        buses: Узлы данного уровня напряжения.
        level_cfg: Конфигурация уровня.
        rng: Генератор случайных чисел текущей сети.
    """
    if level_cfg.load_fraction <= 0:
        return
    if level_cfg.load_p_mw[0] == 0 and level_cfg.load_p_mw[1] == 0:
        return

    n_loaded = max(1, round(level_cfg.load_fraction * len(buses)))
    # Не назначаем нагрузку на VD-узел
    candidates = [b for b in buses if b.type != BusType.VD]
    n_loaded = min(n_loaded, len(candidates))
    if n_loaded == 0:
        return

    selected = rng.sample(candidates, n_loaded)

    for bus in selected:
        p = _uniform(level_cfg.load_p_mw, rng=rng)
        cos_phi = _uniform(level_cfg.load_cos_phi, rng=rng)
        # Q = P * tan(arccos(cos_phi))
        tg = math.tan(math.acos(cos_phi))
        q = p * tg

        bus.p_load = p
        bus.q_load = q


def assign_generation(
    buses: List[Bus],
    level_cfg: VoltageLevelConfig,
    *,
    rng: random.Random,
    exclude_ids: Optional[Set[int]] = None,
) -> None:
    """Назначает генерацию (PV-узлы) на уровне напряжения.

    Узлы, которые становятся генераторами, переводятся в тип
    :attr:`BusType.PV` и получают уставку напряжения.

    Args:
        buses: Узлы данного уровня.
        level_cfg: Конфигурация уровня.
        rng: Генератор случайных чисел текущей сети.
        exclude_ids: Множество id узлов, которые нельзя
            переводить в PV (например, VD-узел).
    """
    if level_cfg.gen_fraction <= 0:
        return
    if level_cfg.gen_p_mw[0] == 0 and level_cfg.gen_p_mw[1] == 0:
        return

    exclude = exclude_ids or set()

    candidates = [
        b for b in buses
        if b.type == BusType.PQ and b.id not in exclude
    ]
    n_gen = max(1, round(level_cfg.gen_fraction * len(buses)))
    n_gen = min(n_gen, len(candidates))
    if n_gen == 0:
        return

    selected = rng.sample(candidates, n_gen)

    for bus in selected:
        p_gen = _uniform(level_cfg.gen_p_mw, rng=rng)
        v_set_pu = _uniform(level_cfg.gen_v_set_pu, rng=rng)
        q_lim = level_cfg.gen_q_limits_pu

        bus.type = BusType.PV
        bus.p_gen = p_gen
        bus.v_inst = bus.u_nom * v_set_pu
        bus.q_min = q_lim[0] * p_gen
        bus.q_max = q_lim[1] * p_gen
