"""Визуализация топологии электрической сети.

Модуль предоставляет функции для отрисовки графа сети
на основе объекта :class:`Grid`. Узлы подписываются номером
и номинальным классом напряжения, раскрашиваются по уровню
напряжения; трансформаторные ветви выделяются штриховкой.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import networkx as nx

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

from GridGenerator.model import Bus, BusType, Grid, Line

__all__ = ["show_grid", "draw_grid"]

# ------------------------------------------------------------------
# Палитра цветов по номинальному напряжению (кВ)
# ------------------------------------------------------------------

_VOLTAGE_COLORS: Dict[float, str] = {
    0.4:  "#8BC34A",   # зелёный
    6.0:  "#FF9800",   # оранжевый
    10.0: "#F44336",   # красный
    35.0: "#9C27B0",   # фиолетовый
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

def _build_labels(grid: Grid) -> Dict[Bus, str]:
    """Формирует подписи узлов вида ``id (U_ном)``.

    Args:
        grid: Объект электрической сети.

    Returns:
        Словарь {Bus: label_string}.
    """
    labels: Dict[Bus, str] = {}
    for bus in grid.bus_list:
        u_str = _format_voltage(bus.u_nom)
        labels[bus] = f"{bus.id} ({u_str} кВ)"
    return labels


def _format_voltage(u_nom: float) -> str:
    """Форматирует напряжение: целое если .0, иначе с одним знаком.

    Args:
        u_nom: Номинальное напряжение, кВ.

    Returns:
        Строковое представление напряжения.
    """
    if u_nom == int(u_nom):
        return str(int(u_nom))
    return f"{u_nom:.1f}"


# ------------------------------------------------------------------
# Группировка узлов по типу (для раздельной отрисовки маркеров)
# ------------------------------------------------------------------

def _group_buses_by_type(
    grid: Grid,
) -> Tuple[List[Bus], List[Bus]]:
    """Разделяет узлы на VD (балансирующий) и остальные.

    Args:
        grid: Объект электрической сети.

    Returns:
        Кортеж (vd_buses, other_buses).
    """
    vd: List[Bus] = []
    other: List[Bus] = []
    for bus in grid.bus_list:
        if bus.type == BusType.VD:
            vd.append(bus)
        else:
            other.append(bus)
    return vd, other


# ------------------------------------------------------------------
# Формирование легенды
# ------------------------------------------------------------------

def _build_legend_handles(grid: Grid) -> List[mpatches.Patch]:
    """Создаёт элементы легенды по классам напряжения, присутствующим в сети.

    Args:
        grid: Объект электрической сети.

    Returns:
        Список Patch-объектов для legend.
    """
    seen_voltages: Dict[float, str] = {}
    for bus in grid.bus_list:
        if bus.u_nom not in seen_voltages:
            seen_voltages[bus.u_nom] = _color_for_voltage(bus.u_nom)

    handles: List[mpatches.Patch] = []
    for u_nom in sorted(seen_voltages):
        label = f"{_format_voltage(u_nom)} кВ"
        handles.append(mpatches.Patch(color=seen_voltages[u_nom], label=label))

    # Маркер трансформаторной ветви
    handles.append(
        mpatches.Patch(
            facecolor="white",
            edgecolor="black",
            linestyle="--",
            label="Трансформатор",
        )
    )
    return handles


# ------------------------------------------------------------------
# Главные функции
# ------------------------------------------------------------------

def draw_grid(
    grid: Grid,
    *,
    ax: Optional[Axes] = None,
    layout: str = "kamada_kawai",
    pos: Optional[dict] = None,
    node_size: int = 700,
    font_size: int = 9,
    title: Optional[str] = None,
) -> Tuple[Figure, Axes]:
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
    graph = grid.graph

    # --- Раскладка ---
    if pos is None:
        pos = _compute_layout(graph, layout=layout)

    # --- Создание осей ---
    if ax is None:
        fig, ax = plt.subplots(figsize=(12, 8))
    else:
        fig = ax.get_figure()

    # --- Рёбра (с поддержкой параллельных линий) ---
    _draw_edges_with_parallel(grid, pos, ax=ax)

    # --- Узлы (по группам — разный маркер для VD) ---
    vd_buses, other_buses = _group_buses_by_type(grid)

    _draw_bus_group(
        graph, pos, other_buses, ax=ax,
        node_shape="o", node_size=node_size,
    )
    _draw_bus_group(
        graph, pos, vd_buses, ax=ax,
        node_shape="s", node_size=node_size + 200,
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
    ax.legend(
        handles=handles,
        loc="upper left",
        fontsize=font_size,
        framealpha=0.9,
    )

    # --- Оформление ---
    ax.set_title(
        title or "Топология электрической сети",
        fontsize=14,
        fontweight="bold",
    )
    ax.axis("off")
    fig.tight_layout()

    return fig, ax


def show_grid(
    grid: Grid,
    *,
    layout: str = "kamada_kawai",
    node_size: int = 700,
    font_size: int = 9,
    title: Optional[str] = None,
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
    plt.show()


# ------------------------------------------------------------------
# Вспомогательные функции отрисовки
# ------------------------------------------------------------------


def _group_lines_by_pair(
    grid: Grid,
) -> Dict[Tuple[int, int], List[Line]]:
    """Группирует линии по паре узлов.

    Ключ — нормализованная пара ``(min_id, max_id)``.

    Args:
        grid: Объект электрической сети.

    Returns:
        Словарь ``{(id_a, id_b): [Line, ...]}``.
    """
    groups: Dict[Tuple[int, int], List[Line]] = {}
    for line in grid.line_list:
        key = (
            min(line.start_bus.id, line.end_bus.id),
            max(line.start_bus.id, line.end_bus.id),
        )
        groups.setdefault(key, []).append(line)
    return groups


def _compute_curvatures(count: int) -> List[float]:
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
    groups = _group_lines_by_pair(grid)

    for lines in groups.values():
        curvatures = _compute_curvatures(len(lines))
        first = lines[0]
        start_pos = pos[first.start_bus]
        end_pos = pos[first.end_bus]
        # Одинаковый порядок концов разводит дуги даже при обратной ориентации ветви.
        for line, rad in zip(lines, curvatures):
            color = "#000000" if line.is_transformer else "#616161"
            ls = "--" if line.is_transformer else "-"
            lw = 2.5 if line.is_transformer else 2.0

            arrow = mpatches.FancyArrowPatch(
                posA=start_pos,
                posB=end_pos,
                connectionstyle=f"arc3,rad={rad}",
                arrowstyle="-",
                color=color,
                linestyle=ls,
                linewidth=lw,
                zorder=1,
            )
            ax.add_patch(arrow)


def _draw_bus_group(
    graph: nx.Graph,
    pos: dict,
    buses: List[Bus],
    *,
    ax: Axes,
    node_shape: str = "o",
    node_size: int = 700,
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


def _compute_layout(graph: nx.Graph, *, layout: str = "kamada_kawai") -> dict:
    """Вычисляет позиции узлов по выбранному алгоритму.

    Args:
        graph: NetworkX-граф.
        layout: Название алгоритма раскладки.

    Returns:
        Словарь {node: (x, y)}.

    Raises:
        ValueError: Неизвестный алгоритм раскладки.
    """
    layout_funcs = {
        "kamada_kawai": nx.kamada_kawai_layout,
        "spring": nx.spring_layout,
        "spectral": nx.spectral_layout,
        "planar": nx.planar_layout,
        "shell": nx.shell_layout,
    }
    func = layout_funcs.get(layout)
    if func is None:
        raise ValueError(
            f"Unknown layout '{layout}'. "
            f"Available: {', '.join(layout_funcs)}"
        )
    # Раскладка позиционирует шины. Параллельные цепи рисуются отдельно.
    return func(nx.Graph(graph) if graph.is_multigraph() else graph)
