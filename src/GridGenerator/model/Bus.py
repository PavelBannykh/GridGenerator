from GridGenerator.model.enum_set import BusType


class Bus:
    """Узел сети с напряжением в кВ и мощностями в МВт/Мвар.

    Шунтовые проводимости g_sh и b_sh задаются в сименсах (См).
    b_sh < 0 — ёмкость (генерация Q), b_sh > 0 — индуктивность
    (потребление Q). Мощности шунта: P_sh = g_sh * v²,
    Q_sh = b_sh * v²; комплексная проводимость Y_sh = g_sh - j*b_sh.
    """

    def __init__(self,id,u_nom,bus_type : BusType,p_load,q_load,p_gen,q_gen,q_min,q_max,v_inst, g_sh, b_sh):
        self.id: int = id
        self.u_nom: float = u_nom
        self.type: BusType = bus_type
        self.p_load: float = p_load
        self.q_load: float = q_load
        self.p_gen: float = p_gen
        self.q_gen: float = q_gen
        self.q_min: float = q_min
        self.q_max: float = q_max
        self.v_inst: float = v_inst
        self.g_sh: float = g_sh
        self.b_sh: float = b_sh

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
