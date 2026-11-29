from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from numbers import Real
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from GridGenerator.model.bus import Bus
    from GridGenerator.transformer_catalog import TransformerPassport


def _is_finite_real(value: object) -> bool:
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


class BranchKind(StrEnum):
    """Физический вид ветви."""

    LINE = "line"
    TRANSFORMER = "transformer"


@dataclass(frozen=True, slots=True)
class LinePassport:
    """Параметры одной трёхфазной цепи и допустимый длительный ток фазы.

    Удельные R/X/B относятся к фазе в целом, включая расщепление.
    ``ampacity_ka`` — ток всей фазы одной цепи в условиях паспорта.
    """

    conductor: str
    construction: str
    conductors_per_phase: int
    r0_ohm_per_km: float
    x0_ohm_per_km: float
    b0_siemens_per_km: float
    ampacity_ka: float

    def __post_init__(self) -> None:
        for name in ("conductor", "construction"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        count = self.conductors_per_phase
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise ValueError("conductors_per_phase must be a positive integer")
        for name in ("r0_ohm_per_km", "x0_ohm_per_km", "b0_siemens_per_km", "ampacity_ka"):
            value = getattr(self, name)
            if not _is_finite_real(value):
                raise ValueError(f"{name} must be finite")
        if self.r0_ohm_per_km <= 0 or self.ampacity_ka <= 0:
            raise ValueError("Line resistance and ampacity must be positive")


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
        length_km: Физическая длина цепи в километрах, если известна.
        passport: Паспорт цепи, если известен.
        transformer_passport: Паспорт аппарата, включая испытания КЗ.
        winding_group_id: Идентификатор полного трёхобмоточного аппарата.
        winding_index: Номер обмотки в паспорте (ВН, СН, НН).
    """

    __slots__ = (
        "start_bus",
        "end_bus",
        "r",
        "x",
        "g",
        "b",
        "kt",
        "kind",
        "circuit_id",
        "route_id",
        "equipment_id",
        "site_id",
        "length_km",
        "passport",
        "transformer_passport",
        "winding_group_id",
        "winding_index",
        "__dict__",
    )

    def __init__(
        self,
        start_bus: Bus,
        end_bus: Bus,
        r: float,
        x: float,
        g: float,
        b: float,
        kt: float,
        *,
        kind: BranchKind | str | None = None,
        circuit_id: int | None = None,
        route_id: int | None = None,
        equipment_id: int | None = None,
        site_id: int | None = None,
        length_km: float | None = None,
        passport: LinePassport | None = None,
        transformer_passport: TransformerPassport | None = None,
        winding_group_id: int | None = None,
        winding_index: int | None = None,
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
        if length_km is not None and (not _is_finite_real(length_km) or length_km <= 0):
            raise ValueError("Line length must be finite and positive")
        if passport is not None and (not isinstance(passport, LinePassport) or self.is_transformer):
            raise ValueError("A line passport must be a LinePassport for an ordinary branch")
        self.length_km = length_km
        self.passport = passport
        if transformer_passport is not None and not self.is_transformer:
            raise ValueError("A transformer passport requires a transformer branch")
        if winding_group_id is not None or winding_index is not None:
            if (
                transformer_passport is None
                or len(transformer_passport.nominal_kv) != 3
                or winding_group_id is None
                or winding_group_id != equipment_id
                or type(winding_index) is not int
                or winding_index not in (0, 1, 2)
            ):
                raise ValueError("A winding branch requires a three-winding passport, group and index")
        self.transformer_passport = transformer_passport
        self.winding_group_id = winding_group_id
        self.winding_index = winding_index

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
        for name in (
            "circuit_id",
            "route_id",
            "equipment_id",
            "site_id",
            "length_km",
            "passport",
            "transformer_passport",
            "winding_group_id",
            "winding_index",
        ):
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
    def ampacity_ka(self) -> float | None:
        """Допустимый ток фазы одной цепи, кА."""
        return self.passport.ampacity_ka if self.passport is not None else None

    @property
    def rated_mva(self) -> float | None:
        """Номинал обмотки или двухобмоточного аппарата в МВА."""
        if self.transformer_passport is None:
            return None
        ratings = self.transformer_passport.rated_mva
        return min(ratings) if self.winding_index is None else ratings[self.winding_index]

    @property
    def square_z(self) -> float:
        return self.r**2 + self.x**2
