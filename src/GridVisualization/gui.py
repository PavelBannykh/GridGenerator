"""Настольный интерфейс генератора: параметры, схема и таблицы сети."""

from __future__ import annotations

import gc
import secrets
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from queue import Queue
from threading import Thread
from tkinter import filedialog, messagebox
from types import TracebackType

from GridGenerator import PROFILE_CATALOG, Topology, generate_grid, get_profile
from GridGenerator._export_file import atomic_export
from GridGenerator.grid_profile import ProfileValidationError
from GridGenerator.grid_tables import BRANCH_COLUMNS, BUS_COLUMNS, branch_values, bus_values, gui_values
from GridGenerator.model import Grid
from GridGenerator.optional_dependencies import MissingDependencyError, import_optional
from GridGenerator.pandapower_export import export_grid_pandapower
from GridGenerator.power_flow import (
    PowerFlowResult,
    PowerFlowSettings,
    solve_power_flow,
)
from GridGenerator.rg2_export import export_grid_to_rg2
from GridGenerator.xlsx_export import export_grid_xlsx
from GridVisualization._gui_errors import (
    EXPORT_FORMATS,
    _missing_dependency_message,
    format_operation_error,
    show_startup_error,
    write_error_log,
)
from GridVisualization._presentation import (
    branch_result_row,
    bus_result_rows,
    grid_summary,
    power_flow_summary,
    profile_choice_label,
    profile_title,
    source_result_rows,
    violation_rows,
)
from GridVisualization._widgets import build_ui, replace_rows, set_voltage_choices
from GridVisualization.grid_visualizer import LAYOUTS as LAYOUT_REGISTRY
from GridVisualization.grid_visualizer import compute_layout, draw_grid, network_plot_style

LAYOUTS = {spec.label: name for name, spec in LAYOUT_REGISTRY.items()}

MAX_BUSES = 1000
NO_VOLTAGE_CLASS = "Выберите хотя бы один класс напряжения."
UNAVAILABLE_VOLTAGE_CLASSES = "Выбранные классы напряжения недоступны для профиля «{}»."


@dataclass(frozen=True)
class GenerationSettings:
    """Параметры подготовленной к генерации сети."""

    profile_name: str
    bus_count: int
    seed: int
    layout: str
    voltage_classes: tuple[float, ...] | None = None


@dataclass(frozen=True, slots=True)
class _FigureView:
    """Снимок масштаба и положения осей для фонового сохранения схемы."""

    size: tuple[float, float]
    bounds: tuple[float, float, float, float]
    xlim: tuple[float, float]
    ylim: tuple[float, float]
    title: str


def _save_figure_snapshot(grid: Grid, positions: dict, view: _FigureView, filename: str | Path) -> Path:
    """Перерисовывает схему на независимом холсте Agg и сохраняет внешний вид."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    figure = Figure(figsize=view.size, dpi=180)
    FigureCanvasAgg(figure)
    axes = figure.add_subplot(111)
    try:
        draw_grid(grid, ax=axes, pos=positions, title=view.title, **network_plot_style(len(grid.bus_list)))
        axes.set_position(view.bounds)
        axes.set_xlim(view.xlim)
        axes.set_ylim(view.ylim)
        destination = Path(filename)
        if not destination.suffix:
            destination = destination.with_suffix(".png")
        with atomic_export(destination) as temporary:
            figure.savefig(temporary, dpi=180, bbox_inches="tight", format=destination.suffix.lstrip(".") or "png")
        return destination
    finally:
        figure.clear()


def parse_settings(
    profile_name: str,
    buses: str,
    seed: str,
    layout: str,
    *,
    voltage_classes: tuple[float, ...] | None = None,
) -> GenerationSettings:
    """Проверяет поля формы и профиль до запуска фоновой генерации."""
    errors = []
    profile = None
    if profile_name not in PROFILE_CATALOG:
        errors.append("Выберите профиль из списка.")
    elif voltage_classes == ():
        errors.append(NO_VOLTAGE_CLASS)
    else:
        try:
            profile = get_profile(profile_name, voltage_classes=voltage_classes)
        except ProfileValidationError:
            errors.append(UNAVAILABLE_VOLTAGE_CLASSES.format(profile_title(profile_name)))
    try:
        bus_count = int(buses)
    except ValueError:
        bus_count = None
        errors.append("Число узлов должно быть целым числом.")
    if bus_count is not None and bus_count > MAX_BUSES:
        errors.append(f"Можно задать не более {MAX_BUSES} узлов.")
    seed_error = "Seed должен быть целым числом или пустым полем."
    try:
        parsed_seed = int(seed) if seed.strip() else secrets.randbits(32)
    except ValueError:
        parsed_seed = None
        errors.append(seed_error)
    if layout not in LAYOUTS:
        errors.append("Выберите расположение узлов из списка.")

    if profile is not None:
        count_options = {"bus_count": bus_count} if bus_count is not None else {}
        try:
            profile.validate(seed=parsed_seed, **count_options)
        except ProfileValidationError as error:
            profile_fields = []
            for field, _ in error.errors:
                if field == "bus_count":
                    errors.append(
                        f"Для профиля «{profile_title(profile_name)}» задайте от {profile.min_bus_count} "
                        f"до {MAX_BUSES} узлов."
                    )
                elif field == "seed":
                    errors.append(seed_error)
                else:
                    profile_fields.append(field)
            if profile_fields:
                errors.append(
                    f"Проверьте параметры профиля «{profile_title(profile_name)}» ({', '.join(profile_fields)})."
                )

    if errors:
        raise ValueError("\n".join(errors))
    assert bus_count is not None and parsed_seed is not None
    return GenerationSettings(profile_name, bus_count, parsed_seed, LAYOUTS[layout], voltage_classes)


class GridGeneratorApp:
    """Связывает отображаемую сеть, результаты и фоновые задачи с окном Tk."""

    def __init__(self, root: tk.Tk | tk.Toplevel, *, log_path: Path | None = None):
        import_optional("matplotlib", "gui")
        self.root = root
        self.log_path = log_path
        self.grid_model: Grid | None = None
        self.settings: GenerationSettings | None = None
        self.power_flow_result: PowerFlowResult | None = None
        self.busy = False
        self._closed = False
        self.results: Queue | None = None
        self._worker: Thread | None = None
        self.poll_id: str | None = None
        self.profile_choices = {profile_choice_label(key): key for key in PROFILE_CATALOG}
        self.profile_var = tk.StringVar(root, value=next(iter(self.profile_choices)))
        self.buses_var = tk.StringVar(root, value="24")
        self.seed_var = tk.StringVar(root, value="42")
        self.layout_var = tk.StringVar(root, value=next(iter(LAYOUTS)))
        self.status_var = tk.StringVar(root, value="Выберите параметры и создайте сеть.")
        self.summary_var = tk.StringVar(root, value="Сеть ещё не создана")
        self.profile_info_var = tk.StringVar(root)
        self.voltage_vars: dict[float, tk.BooleanVar] = {}
        self._profile_key = ""
        self.power_scale_var = tk.StringVar(root, value="1.0")
        self.q_limits_var = tk.BooleanVar(root, value=False)
        self.power_flow_summary_var = tk.StringVar(root, value="Создайте сеть, затем нажмите «Рассчитать режим».")

        root.title("GridGenerator — генератор электрических сетей")
        root.geometry("1280x820")
        root.minsize(940, 650)
        root.protocol("WM_DELETE_WINDOW", self.close)
        build_ui(self, tuple(LAYOUTS))
        self.profile_var.trace_add("write", self._profile_changed)
        self._profile_changed()
        for variable in (self.power_scale_var, self.q_limits_var):
            variable.trace_add("write", self._power_flow_settings_changed)
        callback_root = root.nametowidget(".")
        assert isinstance(callback_root, tk.Tk)
        self._callback_root = callback_root
        self._previous_callback_handler = self._callback_root.report_callback_exception
        self._callback_root.report_callback_exception = self._report_callback_exception

    def _report_callback_exception(
        self, error_type: type[BaseException], error: BaseException, trace: TracebackType | None
    ) -> None:
        """Записывает необработанный сбой Tk и показывает путь к журналу."""
        path = write_error_log(error_type, error, trace, self.log_path)
        if not self._closed:
            hint = f"\n\nПодробности: {path}" if path is not None else ""
            messagebox.showerror("Ошибка GridGenerator", f"{error}{hint}", parent=self.root)

    def _clear_power_flow(self, message="Режим ещё не рассчитан."):
        self.power_flow_result = None
        self.power_flow_summary_var.set(message)
        for table in (self.bus_result_table, self.branch_result_table, self.source_result_table, self.violation_table):
            children = table.get_children()
            if children:
                table.delete(*children)

    def _power_flow_settings_changed(self, *_args):
        if not self.busy and self.power_flow_result is not None:
            self._clear_power_flow("Параметры изменены. Выполните расчёт заново.")
            self.status_var.set("Параметры расчёта изменены. Выполните расчёт заново.")

    def calculate_power_flow(self):
        """Проверяет настройки режима и передаёт сеть фоновому потоку."""
        if self._closed or self.busy or self.grid_model is None:
            return
        try:
            settings = PowerFlowSettings(
                float(self.power_scale_var.get().strip().replace(",", ".")),
                self.q_limits_var.get(),
            )
        except ValueError:
            messagebox.showerror(
                "Проверьте параметры",
                "Введите положительный конечный коэффициент нагрузки и генерации.",
                parent=self.root,
            )
            return
        self._clear_power_flow("Выполняется расчёт режима…")
        self.notebook.select(self.power_flow_frame)
        self._start_operation(
            "power_flow",
            "Расчёт режима через pandapower…",
            solve_power_flow,
            self.grid_model,
            settings,
        )

    def _display_power_flow(self, result):
        """Обновляет таблицы и статус после успешного расчёта режима."""
        replace_rows(self.bus_result_table, bus_result_rows(result))
        branch_rows = []
        p_loss = q_loss = 0.0
        for number, line in enumerate(result.mapping.line_to_pp, 1):
            branch = result.branch(line)
            p_loss += branch.p_loss
            q_loss += branch.q_loss
            branch_rows.append(branch_result_row(number, line, branch))
        replace_rows(self.branch_result_table, branch_rows)
        replace_rows(self.source_result_table, source_result_rows(result))
        replace_rows(self.violation_table, violation_rows(result.violations))
        acceptance, summary = power_flow_summary(result, p_loss, q_loss)
        self.power_flow_summary_var.set(summary)
        self.power_flow_result = result
        self.status_var.set(f"{acceptance}. {profile_title(self.settings.profile_name)}, seed {self.settings.seed}.")

    def _profile_changed(self, *_args):
        choice = self.profile_var.get()
        name = self.profile_choices.get(choice, choice)
        if name == self._profile_key:
            return
        self._profile_key = name
        voltages = (level.voltage_kv for level in get_profile(name).voltage_levels) if name in PROFILE_CATALOG else ()
        set_voltage_choices(self, voltages)
        self._update_profile_info()

    def _selected_voltages(self) -> tuple[float, ...]:
        return tuple(voltage for voltage, variable in self.voltage_vars.items() if variable.get())

    def _update_profile_info(self, *_args):
        name = self._profile_key
        if name not in PROFILE_CATALOG:
            self.profile_info_var.set("")
            return
        voltages = self._selected_voltages()
        if not voltages:
            self.profile_info_var.set(NO_VOLTAGE_CLASS)
            return
        try:
            profile = get_profile(name, voltage_classes=voltages)
        except ProfileValidationError:
            self.profile_info_var.set(UNAVAILABLE_VOLTAGE_CLASSES.format(profile_title(name)))
            return
        topologies = {Topology.MESH: "ячеистая", Topology.RING: "кольцевая", Topology.RADIAL: "радиальная"}
        lines = [f"{level.voltage_kv:g} кВ — {topologies[level.topology]}" for level in profile.voltage_levels]
        lines.append(f"Минимум узлов: {profile.min_bus_count}")
        self.profile_info_var.set("\n".join(lines))

    def _set_busy(self, busy):
        self.busy = busy
        for widget, normal_state in self.input_widgets:
            widget.configure(state="disabled" if busy else normal_state)
        self.generate_button.configure(state="disabled" if busy else "normal")
        self.save_button.configure(state="normal" if not busy and self.grid_model is not None else "disabled")
        self.export_button.configure(state="normal" if not busy and self.grid_model is not None else "disabled")
        self.export_pandapower_button.configure(
            state="normal" if not busy and self.grid_model is not None else "disabled"
        )
        self.export_rg2_button.configure(state="normal" if not busy and self.grid_model is not None else "disabled")
        self.solve_button.configure(state="normal" if not busy and self.grid_model is not None else "disabled")
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()

    def generate(self):
        """Разбирает поля формы и запускает подготовку сети."""
        if self._closed or self.busy:
            return
        try:
            settings = parse_settings(
                self._profile_key,
                self.buses_var.get(),
                self.seed_var.get(),
                self.layout_var.get(),
                voltage_classes=self._selected_voltages(),
            )
        except ValueError as error:
            messagebox.showerror("Проверьте параметры", str(error), parent=self.root)
            return
        self._start_operation(
            "generation",
            "Генерация сети и расчёт расположения узлов…",
            self._prepare_grid,
            settings,
        )

    @staticmethod
    def _prepare_grid(settings: GenerationSettings) -> tuple[GenerationSettings, Grid, dict]:
        """Строит модель и позиции для отрисовки без обращения к Tk."""
        profile = get_profile(settings.profile_name, voltage_classes=settings.voltage_classes)
        grid = generate_grid(settings.bus_count, profile, seed=settings.seed)
        positions = compute_layout(grid.graph, layout=settings.layout)
        return settings, grid, positions

    def _start_operation(self, operation, status, action, *args):
        """Переводит окно в состояние занятости и запускает рабочий поток."""
        if self._closed or self.busy:
            return
        self._set_busy(True)
        self.status_var.set(status)
        self.root.update_idletasks()
        if self._closed:
            return
        try:
            # Удаляем недостижимые объекты Tk и холста в потоке, которому они принадлежат.
            gc.collect()
            results = Queue(maxsize=1)
            self.results = results
            self._worker = Thread(target=self._run_operation, args=(results, operation, action, args), daemon=False)
            self.poll_id = self.root.after(50, self._poll_result)
            self._worker.start()
        except Exception as error:
            if self.poll_id is not None:
                self.root.after_cancel(self.poll_id)
                self.poll_id = None
            self.results = self._worker = None
            try:
                self._show_operation_error(operation, error)
            finally:
                if not self._closed:
                    self._set_busy(False)
            return

    @staticmethod
    def _run_operation(results, operation, action, args):
        """Выполняет задачу и передаёт результат или исключение через очередь."""
        # Рабочий поток получает только данные и функции без доступа к Tk.
        try:
            result = action(*args)
        except BaseException as error:
            results.put((operation, None, error))
        else:
            results.put((operation, result, None))

    def _poll_result(self):
        """Ожидает результат задачи и обновляет окно в главном потоке."""
        self.poll_id = None
        if self._closed or self.results is None:
            return
        if self._worker.is_alive():
            self.poll_id = self.root.after(50, self._poll_result)
            return
        operation, result, error = self.results.get_nowait()
        self.results = self._worker = None
        try:
            if error is not None:
                self._show_operation_error(operation, error)
            elif operation == "power_flow":
                self._display_power_flow(result)
            elif operation == "figure_export":
                self.status_var.set(f"Схема сохранена: {result}")
            elif operation == "xlsx_export":
                self.status_var.set(f"Узлы и ветви сохранены: {result}")
            elif operation in EXPORT_FORMATS:
                self.status_var.set(f"Сеть сохранена в формате {EXPORT_FORMATS[operation]}: {result}")
            else:
                self._display_grid(*result)
        except Exception as error:
            self._show_operation_error(operation, error)
        finally:
            if not self._closed:
                self._set_busy(False)

    def _show_operation_error(self, operation, error):
        if operation == "power_flow":
            self._clear_power_flow("Расчёт не выполнен. Измените параметры и повторите попытку.")
        title, message, status = format_operation_error(operation, error)
        self.status_var.set(status)
        messagebox.showerror(title, message, parent=self.root)

    def _display_grid(self, settings, grid, positions):
        """Заменяет схему и таблицы после успешной отрисовки новой сети."""
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
        from matplotlib.figure import Figure

        # Пока новая схема не готова, сохраняем прежнюю.
        figure = Figure(figsize=self.figure.get_size_inches(), dpi=self.figure.dpi)
        title = profile_title(settings.profile_name)
        draw_grid(
            grid,
            ax=figure.add_subplot(111),
            pos=positions,
            title=f"{title} · {len(grid.bus_list)} узлов · seed {settings.seed}",
            **network_plot_style(len(grid.bus_list)),
        )
        # Панель связывает навигацию с конкретным рисунком, поэтому меняем их вместе.
        canvas = FigureCanvasTkAgg(figure, master=self.plot_frame)
        try:
            canvas.draw()
            toolbar = NavigationToolbar2Tk(canvas, self.plot_frame, pack_toolbar=False)
        except Exception:
            canvas.get_tk_widget().destroy()
            raise
        self.toolbar.destroy()
        self.canvas.get_tk_widget().destroy()
        self.canvas = canvas
        self.toolbar = toolbar
        self.toolbar.pack(side="bottom", fill="x")
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.figure = figure
        self.plot_positions = positions
        self.grid_model = grid
        self.settings = settings
        self._clear_power_flow()
        replace_rows(self.bus_table, (gui_values(BUS_COLUMNS, bus_values(bus)) for bus in grid.bus_list))
        replace_rows(
            self.line_table,
            (gui_values(BRANCH_COLUMNS, branch_values(number, line)) for number, line in enumerate(grid.line_list, 1)),
        )
        self.summary_var.set(grid_summary(grid))
        self.status_var.set(
            f"Создана сеть по профилю «{title}». Seed: {settings.seed}. Для расчёта откройте вкладку «Расчёт режима»."
        )
        self.notebook.select(self.plot_frame)

    def save_figure(self):
        """Выбирает файл и передаёт снимок вида для фонового сохранения."""
        if self._closed or self.grid_model is None or self.busy:
            return
        filename = filedialog.asksaveasfilename(
            parent=self.root,
            title="Сохранить схему сети",
            defaultextension=".png",
            initialfile=f"grid_{self.settings.profile_name}_{self.settings.seed}.png",
            filetypes=[("PNG", "*.png"), ("SVG", "*.svg"), ("PDF", "*.pdf")],
        )
        if not filename:
            return
        axes = self.figure.axes[0]
        view = _FigureView(
            tuple(self.figure.get_size_inches()),
            axes.get_position(original=True).bounds,
            axes.get_xlim(),
            axes.get_ylim(),
            axes.get_title(),
        )
        self._start_operation(
            "figure_export",
            "Сохранение схемы сети…",
            _save_figure_snapshot,
            self.grid_model,
            self.plot_positions,
            view,
            filename,
        )

    def export_xlsx(self):
        if self._closed or self.grid_model is None or self.busy:
            return
        filename = filedialog.asksaveasfilename(
            parent=self.root,
            title="Экспорт узлов и ветвей сети",
            defaultextension=".xlsx",
            initialfile=f"grid_{self.settings.profile_name}_{self.settings.seed}.xlsx",
            filetypes=[("Excel (*.xlsx)", "*.xlsx")],
        )
        if filename:
            self._start_export("xlsx_export", export_grid_xlsx, filename)

    def export_pandapower(self):
        if self._closed or self.grid_model is None or self.busy:
            return
        filename = filedialog.asksaveasfilename(
            parent=self.root,
            title="Экспорт сети в pandapower JSON",
            defaultextension=".json",
            initialfile=f"grid_{self.settings.profile_name}_{self.settings.seed}_pandapower.json",
            filetypes=[("pandapower JSON (*.json)", "*.json")],
        )
        if not filename:
            return
        self._start_export("pandapower_export", export_grid_pandapower, filename)

    def export_rg2(self):
        if self._closed or self.grid_model is None or self.busy:
            return
        filename = filedialog.asksaveasfilename(
            parent=self.root,
            title="Экспорт сети в RastrWin",
            defaultextension=".rg2",
            initialfile=f"grid_{self.settings.profile_name}_{self.settings.seed}.rg2",
            filetypes=[("RastrWin (*.rg2)", "*.rg2")],
        )
        if not filename:
            return
        self._start_export("rg2_export", export_grid_to_rg2, filename)

    def _start_export(self, operation, exporter, filename):
        self._start_operation(
            operation,
            f"Экспорт исходной сети в {EXPORT_FORMATS[operation]}…",
            exporter,
            self.grid_model,
            filename,
        )

    def close(self):
        """Прекращает опрос очереди и освобождает объекты окна."""
        if self._closed:
            return
        self._closed = True
        if self.poll_id is not None:
            self.root.after_cancel(self.poll_id)
            self.poll_id = None
        self.progress.stop()
        self.results = self._worker = None
        self.busy = False
        if self._callback_root.report_callback_exception == self._report_callback_exception:
            self._callback_root.report_callback_exception = self._previous_callback_handler
        self.root.destroy()
        self.canvas = self.toolbar = self.figure = None
        gc.collect()


def main(*, log_path: Path | None = None) -> int:
    """Проверяет зависимости, запускает окно и возвращает код завершения."""
    try:
        for package in ("matplotlib", "scipy"):
            import_optional(package, "gui")
    except MissingDependencyError as error:
        show_startup_error(error, log_path=log_path, message=_missing_dependency_message(error))
        return 1
    root = tk.Tk()
    GridGeneratorApp(root, log_path=log_path)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
