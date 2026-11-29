"""Настольный интерфейс генератора: параметры, схема и таблицы сети."""

from __future__ import annotations

from dataclasses import dataclass
import gc
import math
from queue import Empty, Queue
import secrets
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from GridGenerator import PROFILE_CATALOG, Topology, generate_grid, get_profile
from GridGenerator.grid_profile import ProfileValidationError
from GridGenerator.model import Grid
from GridGenerator.optional_dependencies import MissingDependencyError
from GridGenerator.pandapower_export import export_grid_pandapower
from GridGenerator.power_flow import (
    PowerFlowIncompleteResultError,
    PowerFlowInvalidVoltageError,
    PowerFlowNonConvergenceError,
    PowerFlowResult,
    PowerFlowSettings,
    solve_power_flow,
)
from GridGenerator.rg2_export import export_grid_to_rg2
from GridGenerator.xlsx_export import export_grid_xlsx
from GridVisualization.grid_visualizer import _compute_layout, draw_grid


LAYOUTS = {
    "Камада — Каваи": "kamada_kawai",
    "Пружинная": "spring",
    "Спектральная": "spectral",
    "По окружностям": "shell",
}

EXPORT_FORMATS = {"pandapower_export": "pandapower JSON", "rg2_export": "RastrWin RG2"}
MAX_BUSES = 1000

_OPERATING_LABELS = {
    "voltage_limit": "Предел напряжения",
    "station_p_limit": "Предел P станции",
    "station_q_limit": "Предел Q станции",
    "external_p_limit": "Предел обмена P",
    "external_q_limit": "Предел обмена Q",
    "loading_limit": "Перегрузка",
    "unknown_passport": "Нет паспортных данных",
    "unserved_load": "Необслуженная нагрузка",
    "active_power_balance": "Небаланс P",
}
_OPERATING_ELEMENTS = {
    "bus": "шина", "station": "станция", "boundary": "ввод", "circuit": "цепь",
    "transformer": "трансформатор", "winding": "обмотка", "network": "сеть",
}
_OPERATING_UNITS = {"pu": "о.е.", "MW": "МВт", "Mvar": "Мвар", "%": "%"}
_OPERATING_BOUNDS = {"lower": "≥ ", "upper": "≤ ", "absolute": "± "}


def _missing_dependency_message(error):
    return (
        f"Не установлен пакет {error.package}. Установите дополнение {error.extra} "
        f"для текущего Python следующей командой в PowerShell.\n\n{error.install_command}"
    )


def _power_flow_message(error):
    if isinstance(error, MissingDependencyError):
        return _missing_dependency_message(error)
    if isinstance(error, PowerFlowNonConvergenceError):
        iterations = error.iterations if error.iterations is not None else error.max_iterations
        return f"Расчёт режима не сошёлся (число итераций {iterations}). Измените масштаб нагрузки или seed."
    if isinstance(error, PowerFlowIncompleteResultError):
        return "Расчёт вернул неполные данные. Проверьте параметры и связность сети."
    if isinstance(error, PowerFlowInvalidVoltageError):
        buses = ", ".join(str(bus_id) for bus_id, _ in error.voltages_pu)
        if error.section_voltages_pu:
            return "В расчёте получено неположительное напряжение. Проверьте параметры длинных линий и шин."
        return f"В расчёте получено неположительное напряжение. Проверьте шины {buses}."
    return f"Не удалось рассчитать режим.\n{error}"


@dataclass(frozen=True)
class GenerationSettings:
    profile_name: str
    bus_count: int
    seed: int
    layout: str


def parse_settings(profile_name: str, buses: str, seed: str, layout: str) -> GenerationSettings:
    """Validate user input before starting any background work."""
    errors = []
    profile = get_profile(profile_name) if profile_name in PROFILE_CATALOG else None
    if profile is None:
        errors.append("Выберите профиль из списка.")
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
                    errors.append(f"Для профиля {profile_name} задайте от {profile.min_bus_count} до {MAX_BUSES} узлов.")
                elif field == "seed":
                    errors.append(seed_error)
                else:
                    profile_fields.append(field)
            if profile_fields:
                errors.append(f"Проверьте параметры профиля {profile_name} ({', '.join(profile_fields)}).")

    if errors:
        raise ValueError("\n".join(errors))
    assert bus_count is not None and parsed_seed is not None
    return GenerationSettings(profile_name, bus_count, parsed_seed, LAYOUTS[layout])


class GridGeneratorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.grid_model: Grid | None = None
        self.settings: GenerationSettings | None = None
        self.power_flow_result: PowerFlowResult | None = None
        self.busy = False
        self.results: Queue = Queue()
        self.poll_id: str | None = None
        self.profile_var = tk.StringVar(root, value="M1")
        self.buses_var = tk.StringVar(root, value="24")
        self.seed_var = tk.StringVar(root, value="42")
        self.layout_var = tk.StringVar(root, value=next(iter(LAYOUTS)))
        self.status_var = tk.StringVar(root, value="Выберите параметры и создайте сеть.")
        self.summary_var = tk.StringVar(root, value="Сеть ещё не создана")
        self.profile_info_var = tk.StringVar(root)
        self.power_scale_var = tk.StringVar(root, value="1.0")
        self.q_limits_var = tk.BooleanVar(root, value=False)
        self.power_flow_summary_var = tk.StringVar(root, value="Создайте сеть, затем нажмите «Рассчитать режим».")

        root.title("GridGenerator — генератор электрических сетей")
        root.geometry("1280x820")
        root.minsize(940, 650)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._build_ui()
        self._update_profile_info()
        for variable in (self.power_scale_var, self.q_limits_var):
            variable.trace_add("write", self._power_flow_settings_changed)

    def _build_ui(self):
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("TButton", padding=(10, 7))
        style.configure("Heading.TLabel", font=("Segoe UI", 17, "bold"))
        style.configure("Summary.TLabel", font=("Segoe UI", 10, "bold"))
        style.configure("Treeview", rowheight=27)

        frame = ttk.Frame(self.root, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Генератор электрических сетей", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(frame, text="Настройте параметры, создайте сеть и изучите её топологию.").pack(anchor="w", pady=(4, 16))
        body = ttk.Frame(frame)
        body.pack(fill="both", expand=True)
        controls = ttk.LabelFrame(body, text="Параметры генерации", padding=14, width=275)
        controls.pack(side="left", fill="y", padx=(0, 16))
        controls.pack_propagate(False)

        self.input_widgets = []
        for label, variable, values in (
            ("Профиль сети", self.profile_var, tuple(PROFILE_CATALOG)),
            ("Число узлов", self.buses_var, None),
            ("Seed", self.seed_var, None),
            ("Расположение узлов", self.layout_var, tuple(LAYOUTS)),
        ):
            ttk.Label(controls, text=label).pack(anchor="w", pady=(6, 3))
            if values is not None:
                widget = ttk.Combobox(controls, textvariable=variable, values=values, state="readonly")
            else:
                widget = ttk.Entry(controls, textvariable=variable)
            widget.pack(fill="x")
            self.input_widgets.append((widget, "readonly" if values is not None else "normal"))
            if variable is self.profile_var:
                widget.bind("<<ComboboxSelected>>", self._update_profile_info)
            if variable is self.seed_var:
                ttk.Label(controls, text="Пустое поле — новая случайная сеть.", wraplength=240).pack(anchor="w", pady=(4, 0))

        ttk.Label(controls, textvariable=self.profile_info_var, wraplength=240, justify="left").pack(fill="x", pady=8)
        self.generate_button = ttk.Button(controls, text="Сгенерировать сеть", command=self.generate)
        self.generate_button.pack(fill="x")
        self.progress = ttk.Progressbar(controls, mode="indeterminate")
        self.progress.pack(fill="x", pady=10)
        self.save_button = ttk.Button(controls, text="Сохранить схему…", command=self.save_figure, state="disabled")
        self.save_button.pack(fill="x")
        file_exports = ttk.Frame(controls)
        file_exports.pack(fill="x", pady=(6, 0))
        file_exports.columnconfigure((0, 1), weight=1, uniform="file_export")
        self.export_button = ttk.Button(file_exports, text="Экспорт xlsx", command=self.export_xlsx, state="disabled")
        self.export_button.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self.export_rg2_button = ttk.Button(
            file_exports, text="Экспорт rg2", command=self.export_rg2, state="disabled",
        )
        self.export_rg2_button.grid(row=0, column=1, sticky="ew", padx=(3, 0))
        self.export_pandapower_button = ttk.Button(
            controls, text="Экспорт pandapower", command=self.export_pandapower, state="disabled",
        )
        self.export_pandapower_button.pack(fill="x", pady=(6, 0))

        content = ttk.Frame(body)
        content.pack(side="left", fill="both", expand=True)
        ttk.Label(content, textvariable=self.summary_var, style="Summary.TLabel", wraplength=820).pack(anchor="w", pady=(0, 10))
        self.notebook = ttk.Notebook(content)
        self.notebook.pack(fill="both", expand=True)
        self.plot_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.plot_frame, text="  Схема сети  ")
        self.figure = Figure(figsize=(9, 6), dpi=100)
        axes = self.figure.add_subplot(111)
        axes.text(0.5, 0.5, "Нажмите «Сгенерировать сеть»", ha="center", va="center", transform=axes.transAxes, fontsize=14, color="#616b78")
        axes.set_axis_off()
        self.canvas = FigureCanvasTkAgg(self.figure, master=self.plot_frame)
        self.toolbar = NavigationToolbar2Tk(self.canvas, self.plot_frame, pack_toolbar=False)
        self.toolbar.pack(side="bottom", fill="x")
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.bus_table = self._make_table("  Узлы  ", (
            "№", "Тип", "Uном, кВ", "Pнагр, МВт", "Qнагр, Мвар", "Pген, МВт", "Qген, Мвар", "Uуст, кВ",
        ))
        self.line_table = self._make_table("  Ветви  ", (
            "№", "Начало", "Конец", "Тип", "R, Ом", "X, Ом", "G, См", "B, См", "kt",
        ))
        self._build_power_flow_tab()
        ttk.Separator(frame).pack(fill="x", pady=(12, 8))
        ttk.Label(frame, textvariable=self.status_var, wraplength=1150).pack(anchor="w")

    def _make_table(self, title, columns, notebook=None):
        notebook = notebook if notebook is not None else self.notebook
        tab = ttk.Frame(notebook, padding=4)
        notebook.add(tab, text=title)
        table = ttk.Treeview(tab, columns=columns, show="headings")
        for column in columns:
            table.heading(column, text=column)
            table.column(column, width=112, minwidth=75, anchor="center")
        vertical = ttk.Scrollbar(tab, orient="vertical", command=table.yview)
        horizontal = ttk.Scrollbar(tab, orient="horizontal", command=table.xview)
        table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        table.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        tab.rowconfigure(0, weight=1)
        tab.columnconfigure(0, weight=1)
        return table

    def _build_power_flow_tab(self):
        self.power_flow_frame = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(self.power_flow_frame, text="  Расчёт режима  ")
        controls = ttk.Frame(self.power_flow_frame)
        controls.pack(fill="x")
        ttk.Label(controls, text="Коэффициент нагрузки и генерации").grid(row=0, column=0, sticky="w", padx=(0, 8))
        scale = ttk.Entry(controls, textvariable=self.power_scale_var, width=9)
        scale.grid(row=0, column=1, sticky="w")
        q_limits = ttk.Checkbutton(controls, text="Учитывать пределы Q генераторов", variable=self.q_limits_var)
        q_limits.grid(row=1, column=0, columnspan=2, sticky="w", pady=8)
        self.solve_button = ttk.Button(controls, text="Рассчитать режим", command=self.calculate_power_flow, state="disabled")
        self.solve_button.grid(row=0, column=2, rowspan=2, sticky="e", padx=(12, 0))
        controls.columnconfigure(2, weight=1)
        self.input_widgets.extend(((scale, "normal"), (q_limits, "normal")))
        ttk.Label(self.power_flow_frame,
                  text="Коэффициент 1 — исходные мощности. Масштабируется только расчётная копия сети.",
                  wraplength=780).pack(anchor="w", pady=(0, 10))
        ttk.Label(self.power_flow_frame, textvariable=self.power_flow_summary_var,
                  style="Summary.TLabel", wraplength=780).pack(anchor="w", pady=(0, 12))
        results = ttk.Notebook(self.power_flow_frame)
        results.pack(fill="both", expand=True)
        self.bus_result_table = self._make_table("  Напряжения и мощности  ", (
            "Узел", "Uном, кВ", "U, кВ", "U, о.е.", "Угол, °", "Pпотр, МВт", "Qпотр, Мвар",
        ), results)
        self.branch_result_table = self._make_table("  Потоки и потери  ", (
            "№", "Начало", "Конец", "Тип", "Pнач, МВт", "Qнач, Мвар", "Pкон, МВт", "Qкон, Мвар",
            "Iнач, кА", "Iкон, кА", "ΔP, МВт", "ΔQ, Мвар", "Загрузка, %",
        ), results)
        self.source_result_table = self._make_table("  Источники  ", (
            "Узел", "Источник", "P, МВт", "Q, Мвар",
        ), results)
        self.violation_table = self._make_table("  Нарушения  ", (
            "Проверка", "Элемент", "Значение", "Предел", "Ед.",
        ), results)
        self.violation_table.column("Проверка", width=210, minwidth=180)
        ttk.Label(self.power_flow_frame, wraplength=780, text=(
            "Узлы: P/Q > 0 — потребление, < 0 — выдача. Ветви: P/Q на обоих концах направлены внутрь ветви. "
            "Источники: P/Q > 0 — выдача."
        )).pack(anchor="w", pady=(10, 0))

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
        if self.busy or self.grid_model is None:
            return
        try:
            settings = PowerFlowSettings(
                float(self.power_scale_var.get().strip().replace(",", ".")),
                self.q_limits_var.get(),
            )
        except ValueError:
            messagebox.showerror("Проверьте параметры", "Введите положительный конечный коэффициент нагрузки и генерации.", parent=self.root)
            return
        self._clear_power_flow("Выполняется расчёт режима…")
        self._set_busy(True)
        self.status_var.set("Расчёт режима через pandapower…")
        self.notebook.select(self.power_flow_frame)
        # Dispose unreachable Tk/Matplotlib objects on their owning thread
        # before the numerical worker can trigger cyclic garbage collection.
        gc.collect()
        Thread(target=self._solve_power_flow, args=(self.grid_model, settings, self.results), daemon=True).start()
        self.poll_id = self.root.after(50, self._poll_result)

    @staticmethod
    def _solve_power_flow(grid, settings, results):
        try:
            results.put(("power_flow", solve_power_flow(grid, settings), None))
        except Exception as error:
            results.put(("power_flow", None, error))

    def _display_power_flow(self, result):
        net, mapping = result.net, result.mapping
        for bus, index in mapping.bus_to_pp.items():
            row = net.res_bus.loc[index]
            voltage = ((f"{row.vm_pu * bus.u_nom:.5f}", f"{row.vm_pu:.6f}", f"{row.va_degree:.4f}")
                       if math.isfinite(row.vm_pu) else ("—", "—", "—"))
            self.bus_result_table.insert("", "end", values=(
                bus.id, f"{bus.u_nom:g}", *voltage, f"{row.p_mw:.5f}", f"{row.q_mvar:.5f}",
            ))
        p_loss = q_loss = 0.0
        for number, line in enumerate(mapping.line_to_pp, 1):
            branch = result.branch(line)
            p_loss += branch.p_loss
            q_loss += branch.q_loss
            self.branch_result_table.insert("", "end", values=(
                number, line.start_bus.id, line.end_bus.id,
                "Трансформатор" if line.is_transformer else "Линия",
                *(f"{value:.6g}" for value in (
                    branch.p_start, branch.q_start, branch.p_end, branch.q_end,
                    branch.i_start, branch.i_end, branch.p_loss, branch.q_loss,
                )),
                f"{branch.loading_percent:.6g}" if branch.loading_percent is not None else "—",
            ))
        for elements, values, label in (
            (net.ext_grid, net.res_ext_grid, "Балансирующий"),
            (net.gen, net.res_gen, "Генератор PV"),
            (net.sgen, net.res_sgen, "Генератор PQ"),
        ):
            for index, element in elements.iterrows():
                row = values.loc[index]
                self.source_result_table.insert("", "end", values=(
                    mapping.pp_to_bus[int(element.bus)].id, label, f"{row.p_mw:.5f}", f"{row.q_mvar:.5f}",
                ))
        for violation in result.violations:
            element = _OPERATING_ELEMENTS[violation.element_type]
            if violation.element_id is not None:
                element += f" {violation.element_id}"
            self.violation_table.insert("", "end", values=(
                _OPERATING_LABELS[violation.code], element,
                f"{violation.value:.5g}" if violation.value is not None else "—",
                f"{_OPERATING_BOUNDS.get(violation.bound, '')}{violation.limit:.5g}" if violation.limit is not None else "—",
                _OPERATING_UNITS[violation.unit],
            ))
        acceptance = "Режим допустим" if result.admissible else f"Нарушений: {len(result.violations)}"
        voltages = result.physical_bus_voltages_pu
        self.power_flow_summary_var.set(
            f"Расчёт сошёлся • {acceptance} • Коэффициент: {result.settings.power_scale:g} • "
            f"Пределы Q: {'включены' if result.settings.enforce_q_limits else 'выключены'}\n"
            f"Напряжение: {voltages.min():.5f}…{voltages.max():.5f} о.е.\n"
            f"Потери в ветвях: ΔP = {p_loss:.5f} МВт; ΔQ = {q_loss:.5f} Мвар\n"
            f"Балансирующий источник: P = {net.res_ext_grid.p_mw.sum():.5f} МВт; "
            f"Q = {net.res_ext_grid.q_mvar.sum():.5f} Мвар"
        )
        self.power_flow_result = result
        self.status_var.set(f"{acceptance}. {self.settings.profile_name}, seed {self.settings.seed}.")

    def _update_profile_info(self, _event=None):
        profile = get_profile(self.profile_var.get())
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
        self.export_pandapower_button.configure(state="normal" if not busy and self.grid_model is not None else "disabled")
        self.export_rg2_button.configure(state="normal" if not busy and self.grid_model is not None else "disabled")
        self.solve_button.configure(state="normal" if not busy and self.grid_model is not None else "disabled")
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()

    def generate(self):
        if self.busy:
            return
        try:
            settings = parse_settings(self.profile_var.get(), self.buses_var.get(), self.seed_var.get(), self.layout_var.get())
        except ValueError as error:
            messagebox.showerror("Проверьте параметры", str(error), parent=self.root)
            return
        self._set_busy(True)
        self.status_var.set("Генерация сети и расчёт расположения узлов…")
        # Only plain data is touched by the worker. Tk and Matplotlib drawing
        # stay on the UI thread; expensive NetworkX layouts run in the worker.
        gc.collect()
        Thread(target=self._prepare_grid, args=(settings, self.results), daemon=True).start()
        self.poll_id = self.root.after(50, self._poll_result)

    @staticmethod
    def _prepare_grid(settings, results):
        try:
            grid = generate_grid(settings.bus_count, get_profile(settings.profile_name), seed=settings.seed)
            positions = _compute_layout(grid.graph, layout=settings.layout)
            results.put(("generation", (settings, grid, positions), None))
        except Exception as error:
            results.put(("generation", None, error))

    def _poll_result(self):
        self.poll_id = None
        try:
            operation, result, error = self.results.get_nowait()
        except Empty:
            self.poll_id = self.root.after(50, self._poll_result)
            return
        try:
            if error is not None:
                raise error
            if operation == "power_flow":
                self._display_power_flow(result)
            elif operation in EXPORT_FORMATS:
                self.status_var.set(f"Сеть сохранена в формате {EXPORT_FORMATS[operation]}: {result}")
            else:
                self._display_grid(*result)
        except Exception as error:
            if operation == "power_flow":
                self._clear_power_flow("Расчёт не выполнен. Измените параметры и повторите попытку.")
                self.status_var.set("Ошибка расчёта режима. Исходная сеть сохранена.")
                title = "Ошибка расчёта режима"
            elif operation in EXPORT_FORMATS:
                self.status_var.set(f"Не удалось экспортировать сеть в {EXPORT_FORMATS[operation]}.")
                title = "Ошибка экспорта pandapower" if operation == "pandapower_export" else "Ошибка экспорта RG2"
                if isinstance(error, PermissionError):
                    error = PermissionError("Нет доступа к файлу. Закройте его в другой программе или выберите другую папку.")
            else:
                self.status_var.set("Не удалось создать схему. Проверьте параметры и повторите попытку.")
                title = "Ошибка генерации"
            if operation == "power_flow":
                message = _power_flow_message(error)
            elif isinstance(error, MissingDependencyError):
                message = _missing_dependency_message(error)
            else:
                message = str(error)
            messagebox.showerror(title, message, parent=self.root)
        finally:
            self._set_busy(False)

    def _display_grid(self, settings, grid, positions):
        # Draw a fresh figure first, preserving the previous result on failure.
        figure = Figure(figsize=self.figure.get_size_inches(), dpi=self.figure.dpi)
        draw_grid(grid, ax=figure.add_subplot(111), pos=positions,
                  title=f"{settings.profile_name} · {len(grid.bus_list)} узлов · seed {settings.seed}",
                  node_size=500 if len(grid.bus_list) <= 60 else 180,
                  font_size=8 if len(grid.bus_list) <= 60 else 6)
        # Each toolbar registers callbacks with its figure. Recreate the pair
        # together so pan/zoom still work after subsequent generations.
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
        self.grid_model = grid
        self.settings = settings
        self._clear_power_flow()
        for table in (self.bus_table, self.line_table):
            children = table.get_children()
            if children:
                table.delete(*children)
        for bus in grid.bus_list:
            self.bus_table.insert("", "end", values=(
                bus.id, bus.type.name, f"{bus.u_nom:g}", f"{bus.p_load:.3f}", f"{bus.q_load:.3f}",
                f"{bus.p_gen:.3f}", f"{bus.q_gen:.3f}", f"{bus.v_inst:.3f}",
            ))
        for number, line in enumerate(grid.line_list, 1):
            self.line_table.insert("", "end", values=(
                number, line.start_bus.id, line.end_bus.id,
                "Трансформатор" if line.is_transformer else "Линия",
                f"{line.r:.5g}", f"{line.x:.5g}", f"{line.g:.5g}", f"{line.b:.5g}", f"{line.kt:.6g}",
            ))
        transformers = sum(line.is_transformer for line in grid.line_list)
        self.summary_var.set(
            f"Узлов: {len(grid.bus_list)}   •   Ветвей: {len(grid.line_list)}   •   "
            f"Трансформаторов: {transformers}\n"
            f"Нагрузка: {sum(bus.p_load for bus in grid.bus_list):.2f} МВт   •   "
            f"Заданная генерация: {sum(bus.p_gen for bus in grid.bus_list):.2f} МВт"
        )
        self.status_var.set(f"Сеть {settings.profile_name} создана. Seed: {settings.seed}. Для расчёта откройте вкладку «Расчёт режима».")
        self.notebook.select(self.plot_frame)

    def save_figure(self):
        if self.grid_model is None or self.busy:
            return
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="Сохранить схему сети", defaultextension=".png",
            initialfile=f"grid_{self.settings.profile_name}_{self.settings.seed}.png",
            filetypes=[("PNG", "*.png"), ("SVG", "*.svg"), ("PDF", "*.pdf")],
        )
        if not filename:
            return
        try:
            self.figure.savefig(filename, dpi=180, bbox_inches="tight")
        except Exception as error:
            messagebox.showerror("Ошибка сохранения", str(error), parent=self.root)
            return
        self.status_var.set(f"Схема сохранена: {filename}")

    def export_xlsx(self):
        if self.grid_model is None or self.busy:
            return
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="Экспорт узлов и ветвей сети", defaultextension=".xlsx",
            initialfile=f"grid_{self.settings.profile_name}_{self.settings.seed}.xlsx",
            filetypes=[("Excel (*.xlsx)", "*.xlsx")],
        )
        if not filename:
            return
        self._set_busy(True)
        self.status_var.set("Сохранение узлов и ветвей в XLSX…")
        self.root.update_idletasks()
        try:
            export_grid_xlsx(self.grid_model, filename)
        except PermissionError:
            self.status_var.set("Не удалось сохранить XLSX.")
            messagebox.showerror(
                "Ошибка экспорта", "Нет доступа к файлу. Закройте его в Excel или выберите другую папку.",
                parent=self.root,
            )
        except MissingDependencyError as error:
            self.status_var.set("Не удалось сохранить XLSX.")
            messagebox.showerror("Ошибка экспорта", _missing_dependency_message(error), parent=self.root)
        except Exception as error:
            self.status_var.set("Не удалось сохранить XLSX.")
            messagebox.showerror("Ошибка экспорта", str(error), parent=self.root)
        else:
            self.status_var.set(f"Узлы и ветви сохранены: {filename}")
        finally:
            self._set_busy(False)

    def export_pandapower(self):
        if self.grid_model is None or self.busy:
            return
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="Экспорт сети в pandapower JSON", defaultextension=".json",
            initialfile=f"grid_{self.settings.profile_name}_{self.settings.seed}_pandapower.json",
            filetypes=[("pandapower JSON (*.json)", "*.json")],
        )
        if not filename:
            return
        self._start_export("pandapower_export", export_grid_pandapower, filename)

    def export_rg2(self):
        if self.grid_model is None or self.busy:
            return
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="Экспорт сети в RastrWin", defaultextension=".rg2",
            initialfile=f"grid_{self.settings.profile_name}_{self.settings.seed}.rg2",
            filetypes=[("RastrWin (*.rg2)", "*.rg2")],
        )
        if not filename:
            return
        self._start_export("rg2_export", export_grid_to_rg2, filename)

    def _start_export(self, operation, exporter, filename):
        self._set_busy(True)
        self.status_var.set(f"Экспорт исходной сети в {EXPORT_FORMATS[operation]}…")
        gc.collect()
        Thread(target=self._export_grid,
               args=(operation, exporter, self.grid_model, filename, self.results), daemon=True).start()
        self.poll_id = self.root.after(50, self._poll_result)

    @staticmethod
    def _export_grid(operation, exporter, grid, filename, results):
        try:
            output = exporter(grid, filename)
            results.put((operation, output, None))
        except Exception as error:
            results.put((operation, None, error))

    def close(self):
        if self.poll_id is not None:
            self.root.after_cancel(self.poll_id)
        self.root.destroy()


def main():
    root = tk.Tk()
    GridGeneratorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
