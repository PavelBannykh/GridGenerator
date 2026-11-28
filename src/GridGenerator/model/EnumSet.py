from enum import Enum

class BusType(Enum):
    PV = 0
    PVMIN = 1
    PVMAX = 2
    PQ = 3
    VD = 4

class EquationType(Enum):
    ActiveBalance = 0
    ReactiveBalance = 1
    DropVoltage = 2
    Cycle = 3
    PolarActiveBalance = 4
    PolarReactiveBalance = 5
    CurrentDef = 6

class VariableType(Enum):
    P = 0
    Q = 1
    V = 2
    Delta = 3
    Isq = 4

class VarProviderType(Enum):
    Bus = 0
    Line = 1

class EqvProviderType(Enum):
    Bus = 0
    Line = 1
    Cycle = 2
