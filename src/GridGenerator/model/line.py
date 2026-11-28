from __future__ import annotations

from enum import StrEnum
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from GridGenerator.model.bus import Bus


class BranchKind(StrEnum):
    """Физический вид ветви."""

    LINE = "line"
    TRANSFORMER = "transformer"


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
        kind: Физический вид. Старые вызовы без вида определяют его по kt
            с абсолютным допуском 1e-9 к единице.
        circuit_id: Идентификатор отдельной цепи линии.
        route_id: Идентификатор трассы, общий для её параллельных цепей.
        equipment_id: Идентификатор отдельного трансформатора.
        site_id: Площадка трансформатора, общая для обоих его концов.
    """

    __slots__ = (
        "start_bus", "end_bus", "r", "x", "g", "b", "kt",
        "kind", "circuit_id", "route_id", "equipment_id", "site_id", "__dict__",
    )

    def __init__(
        self, start_bus: Bus, end_bus: Bus, r: float, x: float, g: float, b: float, kt: float,
        *,
        kind: BranchKind | str | None = None,
        circuit_id: int | None = None,
        route_id: int | None = None,
        equipment_id: int | None = None,
        site_id: int | None = None,
    ) -> None:
        self.start_bus = start_bus
        self.end_bus = end_bus
        self.r = r
        self.x = x
        self.g = g
        self.b = b
        self.kt = kt
        self.kind = BranchKind(kind) if kind is not None else self._kind_from_ratio(kt)
        self.circuit_id = circuit_id
        self.route_id = route_id
        self.equipment_id = equipment_id
        self.site_id = site_id

    @staticmethod
    def _kind_from_ratio(kt: float) -> BranchKind:
        if math.isclose(kt, 1.0, rel_tol=0.0, abs_tol=1e-9):
            return BranchKind.LINE
        return BranchKind.TRANSFORMER

    def __setstate__(self, state) -> None:
        # В старых pickle не было вида ветви и идентификаторов оборудования.
        values = dict(state) if isinstance(state, dict) else {**(state[0] or {}), **state[1]}
        if "kind" not in values:
            values["kind"] = self._kind_from_ratio(values["kt"])
        for name in ("circuit_id", "route_id", "equipment_id", "site_id"):
            values.setdefault(name, None)
        for name, value in values.items():
            setattr(self, name, value)

    def __str__(self):
        return f"Ветвь = {self.start_bus.id} - {self.end_bus.id}"

    def __repr__(self):
        return self.__str__()

    @property
    def is_transformer(self) -> bool:
        return self.kind == BranchKind.TRANSFORMER

    @property
    def square_z(self) ->float:
        return self.r**2+self.x**2
