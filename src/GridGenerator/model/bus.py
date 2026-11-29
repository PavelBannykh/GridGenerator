from dataclasses import dataclass, fields

from GridGenerator.model.enum_set import BusType


@dataclass(slots=True, eq=False, init=False, repr=False)
class Bus:
    """Физическая шина или внутренний узел расчётного эквивалента.

    `id` уникален в пределах сети. Ссылки ветвей указывают на экземпляры
    шин по идентичности. `site_id` связывает шину с площадкой и может отсутствовать
    в схемах без географии. Несколько шин разных напряжений могут занимать одну площадку.

    `u_nom` — номинальное линейное напряжение в кВ. `v_inst` задаёт исходный
    модуль напряжения или уставку регулируемой шины. `type` определяет постановку
    режима. Поля `p_load` и `q_load` описывают потребление, а `p_gen` и `q_gen`
    описывают генерацию в МВт и Мвар. `q_min` и `q_max` задают пределы
    реактивной генерации в Мвар.

    Шунтовые проводимости `g_sh` и `b_sh` заданы в сименсах. Отрицательная
    `b_sh` означает ёмкостную выдачу Q, положительная означает индуктивное
    потребление. При напряжении `v` мощность шунта равна `g_sh * v²` и
    `b_sh * v²`, а проводимость в комплексной форме равна `g_sh - j*b_sh`.
    """

    id: int
    u_nom: float
    type: BusType
    p_load: float
    q_load: float
    p_gen: float
    q_gen: float
    q_min: float
    q_max: float
    v_inst: float
    g_sh: float
    b_sh: float
    site_id: int | None = None

    def __init__(
        self,
        id: int,
        u_nom: float,
        bus_type: BusType,
        p_load: float,
        q_load: float,
        p_gen: float,
        q_gen: float,
        q_min: float,
        q_max: float,
        v_inst: float,
        g_sh: float,
        b_sh: float,
        *,
        site_id: int | None = None,
    ) -> None:
        self.id = id
        self.u_nom = u_nom
        self.type = bus_type
        self.p_load = p_load
        self.q_load = q_load
        self.p_gen = p_gen
        self.q_gen = q_gen
        self.q_min = q_min
        self.q_max = q_max
        self.v_inst = v_inst
        self.g_sh = g_sh
        self.b_sh = b_sh
        self.site_id = site_id

    def __setstate__(self, state) -> None:
        # До введения слотов pickle хранил все поля в __dict__.
        values = dict(state) if isinstance(state, dict) else {**(state[0] or {}), **state[1]}
        values.setdefault("site_id", None)
        for field in fields(self):
            setattr(self, field.name, values.pop(field.name))
        if hasattr(self, "__dict__"):
            self.__dict__.update(values)

    def __str__(self):
        return f"Узел = {self.id}"

    def __repr__(self):
        return self.__str__()

    def _require_site_id(self) -> int:
        """Возвращает идентификатор назначенной физической площадки."""
        if self.site_id is None:
            raise ValueError(f"Bus {self.id} has no physical site")
        return self.site_id

    @property
    def s_load(self) -> complex:
        return self.p_load + 1j * self.q_load

    @property
    def s_load_abs(self) -> float:
        return abs(self.s_load)
