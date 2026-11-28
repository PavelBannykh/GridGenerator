from enum import Enum
from importlib import import_module


class BusType(Enum):
    PV = 0
    PVMIN = 1
    PVMAX = 2
    PQ = 3
    VD = 4


def __getattr__(name: str):
    """Находит прежний расчётный тип у его владельца, если он установлен."""
    if name in {"EquationType", "VariableType", "VarProviderType", "EqvProviderType"}:
        try:
            return getattr(import_module("Model.EnumSet"), name)
        except ModuleNotFoundError as error:
            if error.name not in ("Model", "Model.EnumSet"):
                raise
        raise AttributeError(f"{name} now belongs to PyGridAnalysis (Model.EnumSet).")
    raise AttributeError(name)
