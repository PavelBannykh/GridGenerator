from GridGenerator.model.EnumSet import BusType, EqvProviderType, VarProviderType
from GridGenerator.model.InterfaceSet import IEqvProvider, IVarProvider


class Bus(IEqvProvider, IVarProvider):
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

        # Уравнения и переменные
        self.v: float = 0.0
        self.delta: float = 0.0

        self.p_balance_eqvn: int = 0
        self.q_balance_eqvn: int = 0
        self.v_varn: int = 0
        self.delta_varn: int = -1
        # Для оптимизации
        self.p_gen_varn: int = -1
        self.p_load_varn: int = -1
        if self.p_load != 0:
            self.tg_fi_fix: float = self.q_load/self.p_load
        else:
            self.tg_fi_fix = 1.0

    def __str__(self):
        return f"Узел = {self.id}"

    def __repr__(self):
        return self.__str__()

    def install_initial_condition(self):
        """Задаёт начальные условия для узла.

        PQ, PVMIN, PVMAX — напряжение инициализируется номинальным.
        PV, VD — напряжение инициализируется уставкой.
        """
        if self.type in (BusType.PQ, BusType.PVMIN, BusType.PVMAX):
            self.v = self.u_nom
            self.delta = 0.0
        elif self.type in (BusType.PV, BusType.VD):
            self.v = self.v_inst
            self.delta = 0.0

    @property
    def g_shunt_power(self) -> float:
        return self.g_sh*self.v*self.v

    @property
    def b_shunt_power(self) -> float:
        return self.b_sh*self.v*self.v

    @property
    def obj_eqv_type(self) -> EqvProviderType:
        return EqvProviderType.Bus

    @property
    def obj_var_type(self) -> VarProviderType:
        return VarProviderType.Bus

    @property
    def s_load(self) -> complex:
        return self.p_load + 1j * self.q_load

    @property
    def s_load_abs(self) -> float:
        return abs(self.s_load)
