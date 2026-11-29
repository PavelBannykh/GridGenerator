"""Визуализация топологии электрической сети.

Модуль предоставляет функции для отрисовки графа сети
на основе объекта :class:`Grid`. Узлы подписываются номером
и номинальным классом напряжения, раскрашиваются по уровню
напряжения; трансформаторные ветви выделяются штриховкой.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, TypedDict

import networkx as nx

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

from GridGenerator.model import Bus, BusType, Grid, Line
from GridGenerator.optional_dependencies import import_optional

__all__ = ["LAYOUTS", "compute_layout", "draw_grid", "show_grid"]

DEFAULT_LAYOUT = "kamada_kawai"
DEFAULT_NODE_SIZE = 700
DEFAULT_LABEL_FONT_SIZE = 9
GUI_NODE_SIZE = 500
GUI_LABEL_FONT_SIZE = 8
GUI_COMPACT_NODE_SIZE = 180
GUI_COMPACT_LABEL_FONT_SIZE = 6
GUI_COMPACT_BUS_THRESHOLD = 60
BALANCING_NODE_SIZE_OFFSET = 200
TITLE_FONT_SIZE = 14
NODE_MARKER = "o"
BALANCING_NODE_MARKER = "s"


class _EdgeStyle(TypedDict):
    color: str
    linestyle: Literal["-", "--"]
    linewidth: float


TRANSFORMER_STYLE: _EdgeStyle = {"color": "#000000", "linestyle": "--", "linewidth": 2.5}
LINE_STYLE: _EdgeStyle = {"color": "#616161", "linestyle": "-", "linewidth": 2.0}


@dataclass(frozen=True, slots=True)
class Layout:
    label: str
    compute: Callable[[nx.Graph], dict]


LAYOUTS = MappingProxyType(
    {
        DEFAULT_LAYOUT: Layout("Камада — Каваи", nx.kamada_kawai_layout),
        "spring": Layout("Пружинная", nx.spring_layout),
        "spectral": Layout("Спектральная", nx.spectral_layout),
        "shell": Layout("По окружностям", nx.shell_layout),
        "planar": Layout("Планарная", nx.planar_layout),
    }
)


class _PlotStyle(TypedDict):
    node_size: int
    font_size: int


def network_plot_style(bus_count: int) -> _PlotStyle:
    """Задаёт размеры маркеров и подписей для окна и экспорта рисунка."""
    if bus_count > GUI_COMPACT_BUS_THRESHOLD:
        return {"node_size": GUI_COMPACT_NODE_SIZE, "font_size": GUI_COMPACT_LABEL_FONT_SIZE}
    return {"node_size": GUI_NODE_SIZE, "font_size": GUI_LABEL_FONT_SIZE}


# ------------------------------------------------------------------
# Палитра цветов по номинальному напряжению (кВ)
# ------------------------------------------------------------------

_VOLTAGE_COLORS: dict[float, str] = {
    0.4: "#8BC34A",  # зелёный
    6.0: "#FF9800",  # оранжевый
    10.0: "#F44336",  # красный
    35.0: "#9C27B0",  # фиолетовый
    110.0: "#2196F3",  # синий
    220.0: "#00BCD4",  # голубой
    330.0: "#3F51B5",  # индиго
    500.0: "#795548",  # коричневый
    750.0: "#607D8B",  # серо-синий
}

_DEFAULT_NODE_COLOR = "#90A4AE"  # серый для неизвестных классов


def _color_for_voltage(u_nom: float) -> str:
    """Возвращает цвет узла по номинальному напряжению.

    Args:
        u_nom: Номинальное напряжение узла, кВ.

    Returns:
        HEX-строка цвета.
    """
    return _VOLTAGE_COLORS.get(u_nom, _DEFAULT_NODE_COLOR)


# ------------------------------------------------------------------
# Построение подписей и атрибутов
# ------------------------------------------------------------------


def _build_labels(grid: Grid) -> dict[Bus, str]:
    """Формирует подписи узлов вида ``id (U_ном)``.

    Args:
        grid: Объект электрической сети.

    Returns:
        Словарь {Bus: label_string}.
    """
    labels: dict[Bus, str] = {}
    for bus in grid.bus_list:
        u_str = _format_voltage(bus.u_nom)
        labels[bus] = f"{bus.id} ({u_str} кВ)"
    return labels


def _format_voltage(u_nom: float) -> str:
    """Форматирует номинал без округления различных классов до одной подписи.

    Args:
        u_nom: Номинальное напряжение, кВ.

    Returns:
        Строковое представление напряжения.
    """
    if u_nom == int(u_nom):
        return str(int(u_nom))
    return str(u_nom)


# ------------------------------------------------------------------
# Группировка узлов по типу (для раздельной отрисовки маркеров)
# ------------------------------------------------------------------


def _group_buses_by_type(
    grid: Grid,
) -> tuple[list[Bus], list[Bus]]:
    """Разделяет узлы на VD (балансирующий) и остальные.

    Args:
        grid: Объект электрической сети.

    Returns:
        Кортеж (vd_buses, other_buses).
    """
    vd: list[Bus] = []
    other: list[Bus] = []
    for bus in grid.bus_list:
        if bus.type == BusType.VD:
            vd.append(bus)
        else:
            other.append(bus)
    return vd, other


# ------------------------------------------------------------------
# Формирование легенды
# ------------------------------------------------------------------


def _build_legend_handles(grid: Grid) -> list[Patch | Line2D]:
    """Создаёт элементы легенды по классам напряжения, присутствующим в сети.

    Args:
        grid: Объект электрической сети.

    Returns:
        Элементы классов напряжения и трансформаторных ветвей.
    """
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    seen_voltages: dict[float, str] = {}
    for bus in grid.bus_list:
        if bus.u_nom not in seen_voltages:
            seen_voltages[bus.u_nom] = _color_for_voltage(bus.u_nom)

    handles: list[Patch | Line2D] = []
    for u_nom in sorted(seen_voltages):
        label = f"{_format_voltage(u_nom)} кВ"
        handles.append(Patch(color=seen_voltages[u_nom], label=label))

    if any(line.is_transformer for line in grid.line_list):
        handles.append(Line2D([], [], label="Трансформатор", **TRANSFORMER_STYLE))
    return handles


# ------------------------------------------------------------------
# Главные функции
# ------------------------------------------------------------------


def draw_grid(
    grid: Grid,
    *,
    ax: Axes | None = None,
    layout: str = DEFAULT_LAYOUT,
    pos: dict | None = None,
    node_size: int = DEFAULT_NODE_SIZE,
    font_size: int = DEFAULT_LABEL_FONT_SIZE,
    title: str | None = None,
) -> tuple[Figure, Axes]:
    """Отрисовывает граф сети на заданных или новых осях matplotlib.

    Args:
        grid: Объект электрической сети.
        ax: Оси matplotlib; если None — создаются автоматически.
        layout: Алгоритм раскладки ('kamada_kawai', 'spring',
            'spectral', 'planar', 'shell').
        pos: Готовые позиции узлов; если заданы, расчёт раскладки пропускается.
        node_size: Размер маркера узла.
        font_size: Размер шрифта подписей.
        title: Заголовок графика.

    Returns:
        Кортеж (Figure, Axes).
    """
    import_optional("matplotlib", "visualization")
    graph = grid.graph

    # --- Раскладка ---
    if pos is None:
        pos = compute_layout(graph, layout=layout)

    # --- Создание осей ---
    if ax is None:
        from matplotlib import pyplot as plt

        fig, ax = plt.subplots(figsize=(12, 8))
    else:
        from matplotlib.figure import Figure, SubFigure

        parent = ax.get_figure()
        if isinstance(parent, SubFigure):
            parent = parent.figure
        if not isinstance(parent, Figure):
            raise ValueError("Axes must belong to a Matplotlib figure.")
        fig = parent

    # --- Рёбра (с поддержкой параллельных линий) ---
    _draw_edges_with_parallel(grid, pos, ax=ax)

    # --- Узлы (по группам — разный маркер для VD) ---
    vd_buses, other_buses = _group_buses_by_type(grid)

    _draw_bus_group(
        graph,
        pos,
        other_buses,
        ax=ax,
        node_shape=NODE_MARKER,
        node_size=node_size,
    )
    _draw_bus_group(
        graph,
        pos,
        vd_buses,
        ax=ax,
        node_shape=BALANCING_NODE_MARKER,
        node_size=node_size + BALANCING_NODE_SIZE_OFFSET,
        linewidths=2.5,
    )

    # --- Подписи ---
    labels = _build_labels(grid)
    nx.draw_networkx_labels(
        graph,
        pos,
        labels=labels,
        ax=ax,
        font_size=font_size,
        font_family="sans-serif",
    )

    # --- Легенда ---
    handles = _build_legend_handles(grid)
    if handles:
        ax.legend(handles=handles, loc="upper left", fontsize=font_size, framealpha=0.9)

    # --- Оформление ---
    ax.set_title(
        title or "Топология электрической сети",
        fontsize=TITLE_FONT_SIZE,
        fontweight="bold",
    )
    ax.axis("off")
    fig.tight_layout()

    return fig, ax


def show_grid(
    grid: Grid,
    *,
    layout: str = DEFAULT_LAYOUT,
    node_size: int = DEFAULT_NODE_SIZE,
    font_size: int = DEFAULT_LABEL_FONT_SIZE,
    title: str | None = None,
) -> None:
    """Отрисовывает граф сети и открывает интерактивное окно просмотра.

    Args:
        grid: Объект электрической сети.
        layout: Алгоритм раскладки ('kamada_kawai', 'spring',
            'spectral', 'planar', 'shell').
        node_size: Размер маркера узла.
        font_size: Размер шрифта подписей.
        title: Заголовок графика.
    """
    draw_grid(
        grid,
        layout=layout,
        node_size=node_size,
        font_size=font_size,
        title=title,
    )
    from matplotlib import pyplot as plt

    plt.show()


# ------------------------------------------------------------------
# Вспомогательные функции отрисовки
# ------------------------------------------------------------------


def _group_lines_by_pair(
    grid: Grid,
) -> dict[tuple[int, int], list[Line]]:
    """Группирует линии по паре узлов.

    Ключ — нормализованная пара ``(min_id, max_id)``.

    Args:
        grid: Объект электрической сети.

    Returns:
        Словарь ``{(id_a, id_b): [Line, ...]}``.
    """
    groups: dict[tuple[int, int], list[Line]] = {}
    for line in grid.line_list:
        key = (
            min(line.start_bus.id, line.end_bus.id),
            max(line.start_bus.id, line.end_bus.id),
        )
        groups.setdefault(key, []).append(line)
    return groups


def _compute_curvatures(count: int) -> list[float]:
    """Вычисляет кривизны для параллельных рёбер.

    Одиночное ребро — прямая (0.0).  Пара рёбер разводится
    на ±0.1.  Три и более — равномерно по диапазону.

    Args:
        count: Число параллельных рёбер.

    Returns:
        Список значений кривизны ``rad`` для ``arc3``.
    """
    if count == 1:
        return [0.0]
    step = 0.2
    return [step * (i - (count - 1) / 2) for i in range(count)]


def _draw_edges_with_parallel(
    grid: Grid,
    pos: dict,
    *,
    ax: Axes,
) -> None:
    """Отрисовывает рёбра с поддержкой параллельных линий.

    Одиночные рёбра рисуются прямыми, параллельные — дугами
    с разной кривизной.  Трансформаторные ветви — штриховые.

    Args:
        grid: Объект электрической сети.
        pos: Позиции узлов ``{Bus: (x, y)}``.
        ax: Оси matplotlib.
    """
    from matplotlib.patches import FancyArrowPatch

    groups = _group_lines_by_pair(grid)

    for lines in groups.values():
        curvatures = _compute_curvatures(len(lines))
        first = lines[0]
        start_pos = pos[first.start_bus]
        end_pos = pos[first.end_bus]
        # Одинаковый порядок концов разводит дуги даже при обратной ориентации ветви.
        for line, rad in zip(lines, curvatures, strict=True):
            arrow = FancyArrowPatch(
                posA=start_pos,
                posB=end_pos,
                connectionstyle=f"arc3,rad={rad}",
                arrowstyle="-",
                zorder=1,
                **(TRANSFORMER_STYLE if line.is_transformer else LINE_STYLE),
            )
            ax.add_patch(arrow)


def _draw_bus_group(
    graph: nx.Graph,
    pos: dict,
    buses: list[Bus],
    *,
    ax: Axes,
    node_shape: str = NODE_MARKER,
    node_size: int = DEFAULT_NODE_SIZE,
    linewidths: float = 1.5,
) -> None:
    """Отрисовывает группу узлов одним маркером.

    Args:
        graph: NetworkX-граф сети.
        pos: Словарь позиций узлов.
        buses: Список объектов Bus для отрисовки.
        ax: Оси matplotlib.
        node_shape: Маркер ('o' — круг, 's' — квадрат).
        node_size: Размер маркера.
        linewidths: Толщина обводки.
    """
    if not buses:
        return
    colors = [_color_for_voltage(bus.u_nom) for bus in buses]
    nx.draw_networkx_nodes(
        graph,
        pos,
        nodelist=buses,
        ax=ax,
        node_color=colors,
        node_shape=node_shape,
        node_size=node_size,
        edgecolors="#333333",
        linewidths=linewidths,
    )


def compute_layout(graph: nx.Graph, *, layout: str = DEFAULT_LAYOUT) -> dict:
    """Вычисляет позиции узлов по выбранному алгоритму.

    Args:
        graph: NetworkX-граф.
        layout: Название алгоритма раскладки.

    Returns:
        Словарь {node: (x, y)}.

    Raises:
        ValueError: Неизвестный алгоритм раскладки.
    """
    entry = LAYOUTS.get(layout)
    if entry is None:
        raise ValueError(f"Unknown layout '{layout}'. Available: {', '.join(LAYOUTS)}")
    import_optional("numpy", "visualization")
    if layout == DEFAULT_LAYOUT:
        import_optional("scipy", "visualization")
    # Раскладка позиционирует шины. Параллельные цепи рисуются отдельно.
    return entry.compute(nx.Graph(graph) if graph.is_multigraph() else graph)


_compute_layout = compute_layout
