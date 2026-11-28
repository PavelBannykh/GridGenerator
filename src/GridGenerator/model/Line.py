from __future__ import annotations

import math
from typing import TYPE_CHECKING

from GridGenerator.model.EnumSet import EqvProviderType, VarProviderType
from GridGenerator.model.InterfaceSet import IEqvProvider, IVarProvider

if TYPE_CHECKING:
    from GridGenerator.model.Bus import Bus


class Line(IEqvProvider, IVarProvider):
    """Линия (ветвь) электрической сети.

    Attributes:
        start_bus: Узел начала.
        end_bus: Узел конца.
        r: Активное сопротивление, Ом (приведено к стороне начала).
        x: Реактивное сопротивление, Ом (приведено к стороне начала).
        g: Активная проводимость шунта, См.
        b: Полная реактивная проводимость шунта ветви, См.
            b < 0 — ёмкость (генерация Q), b > 0 — индуктивность
            (потребление Q); Q_sh = b * U². Для обычной линии
            на каждом конце учитывается b/2, для трансформатора
            весь шунт относится к стороне начала.
            В комплексной проводимости Y_sh = g - j*b.
        kt: Положительный вещественный коэффициент трансформации
            в направлении start_bus → end_bus. В генераторе
            kt = U_nom_end / U_nom_start; для обычных линий kt = 1.
            Без падения напряжения U_end = kt * U_start.
            Для понижающего трансформатора 0 < kt < 1
            (например, 110/10 кВ → kt = 10/110 ≈ 0.0909).
    """

    __slots__ = (
        'start_bus', 'end_bus', 'r', 'x', 'g', 'b', 'kt',
        'p_start', 'q_start', 'dv_eqvn', 'p_varn', 'q_varn',
        'i_sq', 'i_sq_varn', 'i_sq_eqvn',
    )

    def __init__(self, start_bus: Bus, end_bus: Bus, r: float, x: float, g: float, b: float, kt: float):
        self.start_bus: Bus = start_bus
        self.end_bus: Bus = end_bus
        self.r = r
        self.x = x
        self.g = g
        self.b = b

        self.kt = kt

        self.p_start = 0.0
        self.q_start = 0.0

        self.dv_eqvn = 0
        self.p_varn = 0
        self.q_varn = 0

        # Переменная и уравнение для bfm_alt_dv
        self.i_sq: float = 0.0
        self.i_sq_varn: int = -1
        self.i_sq_eqvn: int = -1

    def __str__(self):
        return f"Ветвь = {self.start_bus.id} - {self.end_bus.id}"

    def __repr__(self):
        return self.__str__()

    def install_initial_condition(self) -> None:
        """Сбрасывает начальные потоки мощности в ноль."""
        self.p_start = 0.0
        self.q_start = 0.0

    @property
    def is_transformer(self) -> bool:
        result = abs(self.kt) != 1
        return result

    @property
    def square_z(self) ->float:
        return self.r**2+self.x**2

    @property
    def square_start_s(self) ->float:
        return self.p_start**2+self.q_start**2

    @property
    def square_current(self) ->float:
        voltage = self.start_bus.v
        return (self.p_start**2+self.q_start**2)/(voltage*voltage)

    @property
    def dp(self) -> float:
        return self.square_current*self.r

    @property
    def dq(self) -> float:
        return self.square_current*self.x

    @property
    def p_end(self) -> float:
        return self.p_start-self.dp

    @property
    def q_end(self) -> float:
        return self.q_start-self.dq

    @property
    def p_shunt_start(self) -> float:
        start_bus_v = self.start_bus.v
        if self.is_transformer:
            return self.g*start_bus_v*start_bus_v
        else:
            return (self.g/2)*start_bus_v*start_bus_v

    @property
    def p_shunt_end(self) -> float:
        end_bus_v = self.end_bus.v
        if self.is_transformer:
            return 0
        else:
            return (self.g/2)*end_bus_v*end_bus_v

    @property
    def q_shunt_start(self) -> float:
        start_bus_v = self.start_bus.v
        if self.is_transformer:
            return self.b*start_bus_v*start_bus_v
        else:
            return (self.b/2)*start_bus_v*start_bus_v

    @property
    def q_shunt_end(self) -> float:
        end_bus_v = self.end_bus.v
        if self.is_transformer:
            return 0
        else:
            return (self.b/2)*end_bus_v*end_bus_v

    @property
    def dv_direct(self) -> float:
        start_v = self.start_bus.v
        return (self.p_start*self.r+self.q_start*self.x)/start_v

    @property
    def dv_quadrature(self) -> float:
        start_v = self.start_bus.v
        return (self.p_start*self.x-self.q_start*self.r)/start_v

    @property
    def obj_eqv_type(self) -> EqvProviderType:
        return EqvProviderType.Line

    @property
    def obj_var_type(self) -> VarProviderType:
        return VarProviderType.Line

    @property
    def d_delta(self) -> float:
        return math.atan2(self.dv_quadrature, self.start_bus.v - self.dv_direct)
