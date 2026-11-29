"""Общие параметры и топология электрической сети."""

import sys

from GridGenerator.model import bus, enum_set, grid, interface_set, line
from GridGenerator.model.bus import Bus
from GridGenerator.model.enum_set import BusType
from GridGenerator.model.geography import Route, RouteRole, Site, SiteRole
from GridGenerator.model.grid import BusConnections, Cycle, Grid
from GridGenerator.model.line import BranchKind, Line, LinePassport
from GridGenerator.model.transformer import ThreeWindingTransformer, create_three_winding_transformer

# Совместимость путей импорта и сохранённых объектов. Отдельные
# файлы с разным регистром не могут сосуществовать на Windows.
sys.modules[f"{__name__}.Bus"] = bus
sys.modules[f"{__name__}.EnumSet"] = enum_set
sys.modules[f"{__name__}.Grid"] = grid
sys.modules[f"{__name__}.InterfaceSet"] = interface_set
sys.modules[f"{__name__}.Line"] = line

__all__ = [
    "BranchKind",
    "Bus",
    "BusConnections",
    "BusType",
    "Cycle",
    "Grid",
    "Line",
    "LinePassport",
    "Route",
    "RouteRole",
    "Site",
    "SiteRole",
    "ThreeWindingTransformer",
    "create_three_winding_transformer",
]
