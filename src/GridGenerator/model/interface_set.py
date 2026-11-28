"""Совместимый путь к интерфейсам решателя PyGridAnalysis."""

from importlib import import_module


__all__ = ["IEqvProvider", "IVarProvider"]


def __getattr__(name: str):
    """Находит прежний интерфейс у его владельца, если он установлен."""
    if name in __all__:
        try:
            return getattr(import_module("Model.InterfaceSet"), name)
        except ModuleNotFoundError as error:
            if error.name not in ("Model", "Model.InterfaceSet"):
                raise
        raise AttributeError(f"{name} now belongs to PyGridAnalysis (Model.InterfaceSet).")
    raise AttributeError(name)
