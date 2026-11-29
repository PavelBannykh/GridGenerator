"""Пакет визуализации электрической сети."""

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from GridVisualization.grid_visualizer import LAYOUTS, compute_layout, draw_grid, show_grid

__all__ = ["LAYOUTS", "compute_layout", "draw_grid", "show_grid"]


def __getattr__(name):
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module("GridVisualization.grid_visualizer"), name)
    globals()[name] = value
    return value
