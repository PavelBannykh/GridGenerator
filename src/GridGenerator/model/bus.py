from dataclasses import dataclass, fields

from GridGenerator.model.enum_set import BusType


@dataclass(slots=True, eq=False, init=False, repr=False)
class Bus:
    """Узел сети с напряжением в кВ и мощностями в МВт/Мвар.

    Шунтовые проводимости g_sh и b_sh задаются в сименсах (См).
    b_sh < 0 — ёмкость (генерация Q), b_sh > 0 — индуктивность
    (потребление Q). Мощности шунта: P_sh = g_sh * v²,
    Q_sh = b_sh * v²; комплексная проводимость Y_sh = g_sh - j*b_sh.

    site_id связывает шину с физической площадкой сети.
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

    @property
    def s_load(self) -> complex:
        return self.p_load + 1j * self.q_load

    @property
    def s_load_abs(self) -> float:
        return abs(self.s_load)
