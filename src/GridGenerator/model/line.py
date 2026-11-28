from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from GridGenerator.model.bus import Bus


class Line:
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

    __slots__ = ('start_bus', 'end_bus', 'r', 'x', 'g', 'b', 'kt', '__dict__')

    def __init__(self, start_bus: Bus, end_bus: Bus, r: float, x: float, g: float, b: float, kt: float):
        self.start_bus: Bus = start_bus
        self.end_bus: Bus = end_bus
        self.r = r
        self.x = x
        self.g = g
        self.b = b

        self.kt = kt

    def __str__(self):
        return f"Ветвь = {self.start_bus.id} - {self.end_bus.id}"

    def __repr__(self):
        return self.__str__()

    @property
    def is_transformer(self) -> bool:
        result = abs(self.kt) != 1
        return result

    @property
    def square_z(self) ->float:
        return self.r**2+self.x**2
