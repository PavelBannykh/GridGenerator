"""Построение виджетов Tk в потоке окна."""

from collections.abc import Iterable
from math import ceil
from tkinter import BooleanVar, font, ttk

from GridGenerator.grid_tables import BRANCH_COLUMNS, BUS_COLUMNS, TableValues, gui_headers
from GridVisualization.grid_visualizer import TITLE_FONT_SIZE

HEADING_FONT = ("Segoe UI", 17, "bold")
SUMMARY_FONT = ("Segoe UI", 10, "bold")
TABLE_ROW_HEIGHT = 27


def build_ui(app, layout_labels):
    """Создаёт панель управления, вкладки и строку состояния приложения."""
    style = ttk.Style(app.root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure("TButton", padding=(10, 7))
    style.configure("Controls.TButton", padding=(10, 3))
    style.configure("Heading.TLabel", font=HEADING_FONT)
    style.configure("Summary.TLabel", font=SUMMARY_FONT)
    style.configure("Treeview", rowheight=TABLE_ROW_HEIGHT)

    frame = ttk.Frame(app.root, padding=16)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Генератор электрических сетей", style="Heading.TLabel").pack(anchor="w")
    ttk.Label(frame, text="Настройте параметры, создайте сеть и изучите её топологию.").pack(anchor="w", pady=(4, 16))
    body = ttk.Frame(frame)
    body.pack(fill="both", expand=True)
    _build_controls(app, body, layout_labels)
    _build_content(app, body)
    ttk.Separator(frame).pack(fill="x", pady=(12, 8))
    ttk.Label(frame, textvariable=app.status_var, wraplength=1150).pack(anchor="w")


def _build_controls(app, body, layout_labels):
    controls = ttk.LabelFrame(body, text="Параметры генерации", padding=(14, 12))
    controls.pack(side="left", fill="y", padx=(0, 16))

    app.input_widgets = []
    for label, variable, values in (
        ("Профиль сети", app.profile_var, tuple(app.profile_choices)),
        ("Число узлов", app.buses_var, None),
        ("Seed", app.seed_var, None),
        ("Расположение узлов", app.layout_var, layout_labels),
    ):
        ttk.Label(controls, text=label).pack(anchor="w", pady=(4, 3))
        if values is not None:
            widget = ttk.Combobox(controls, textvariable=variable, values=values, state="readonly")
        else:
            widget = ttk.Entry(controls, textvariable=variable)
        widget.pack(fill="x")
        app.input_widgets.append((widget, "readonly" if values is not None else "normal"))
        if variable is app.profile_var:
            field_font = font.Font(root=app.root, font=widget.cget("font"))
            label_width = max(field_font.measure(label) for label in values)
            widget.configure(width=ceil(label_width / field_font.measure("0")) + 1)
            ttk.Label(controls, text="Классы напряжения").pack(anchor="w", pady=(4, 3))
            app.voltage_frame = ttk.Frame(controls)
            app.voltage_frame.pack(fill="x")
        if variable is app.seed_var:
            ttk.Label(controls, text="Пустое поле — новая случайная сеть.", wraplength=240).pack(
                anchor="w", pady=(4, 0)
            )

    ttk.Label(controls, textvariable=app.profile_info_var, wraplength=240, justify="left").pack(fill="x", pady=6)
    app.generate_button = ttk.Button(
        controls, text="Сгенерировать сеть", command=app.generate, style="Controls.TButton"
    )
    app.generate_button.pack(fill="x")
    app.progress = ttk.Progressbar(controls, mode="indeterminate")
    app.progress.pack(fill="x", pady=7)
    app.save_button = ttk.Button(
        controls, text="Сохранить схему…", command=app.save_figure, state="disabled", style="Controls.TButton"
    )
    app.save_button.pack(fill="x")
    file_exports = ttk.Frame(controls)
    file_exports.pack(fill="x", pady=(6, 0))
    file_exports.columnconfigure((0, 1), weight=1, uniform="file_export")
    app.export_button = ttk.Button(
        file_exports, text="Экспорт xlsx", command=app.export_xlsx, state="disabled", style="Controls.TButton"
    )
    app.export_button.grid(row=0, column=0, sticky="ew", padx=(0, 3))
    app.export_rg2_button = ttk.Button(
        file_exports,
        text="Экспорт rg2",
        command=app.export_rg2,
        state="disabled",
        style="Controls.TButton",
    )
    app.export_rg2_button.grid(row=0, column=1, sticky="ew", padx=(3, 0))
    app.export_pandapower_button = ttk.Button(
        controls,
        text="Экспорт pandapower",
        command=app.export_pandapower,
        state="disabled",
        style="Controls.TButton",
    )
    app.export_pandapower_button.pack(fill="x", pady=(6, 0))


def set_voltage_choices(app, voltages: Iterable[float]) -> None:
    """Показывает классы напряжения текущего профиля и отмечает их флажками."""
    old_buttons = set(app.voltage_frame.winfo_children())
    app.input_widgets[:] = [(widget, state) for widget, state in app.input_widgets if widget not in old_buttons]
    for button in old_buttons:
        button.destroy()
    app.voltage_vars.clear()

    for index, voltage in enumerate(voltages):
        variable = BooleanVar(app.root, value=True)
        variable.trace_add("write", app._update_profile_info)
        app.voltage_vars[voltage] = variable
        button = ttk.Checkbutton(
            app.voltage_frame,
            text=f"{voltage:g} кВ",
            variable=variable,
            state="disabled" if app.busy else "normal",
        )
        row, column = divmod(index, 3)
        button.grid(row=row, column=column, sticky="w", padx=(0, 8))
        app.input_widgets.append((button, "normal"))


def _build_content(app, body):
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    from matplotlib.figure import Figure

    content = ttk.Frame(body)
    content.pack(side="left", fill="both", expand=True)
    ttk.Label(content, textvariable=app.summary_var, style="Summary.TLabel", wraplength=820).pack(
        anchor="w", pady=(0, 10)
    )
    app.notebook = ttk.Notebook(content)
    app.notebook.pack(fill="both", expand=True)
    app.plot_frame = ttk.Frame(app.notebook)
    app.notebook.add(app.plot_frame, text="  Схема сети  ")
    app.figure = Figure(figsize=(9, 6), dpi=100)
    axes = app.figure.add_subplot(111)
    axes.text(
        0.5,
        0.5,
        "Нажмите «Сгенерировать сеть»",
        ha="center",
        va="center",
        transform=axes.transAxes,
        fontsize=TITLE_FONT_SIZE,
        color="#616b78",
    )
    axes.set_axis_off()
    app.canvas = FigureCanvasTkAgg(app.figure, master=app.plot_frame)
    app.toolbar = NavigationToolbar2Tk(app.canvas, app.plot_frame, pack_toolbar=False)
    app.toolbar.pack(side="bottom", fill="x")
    app.canvas.get_tk_widget().pack(fill="both", expand=True)
    app.bus_table = _make_table(app, "  Узлы  ", gui_headers(BUS_COLUMNS))
    app.line_table = _make_table(app, "  Ветви  ", gui_headers(BRANCH_COLUMNS))
    _build_power_flow_tab(app)


def replace_rows(table: ttk.Treeview, rows: Iterable[TableValues]) -> None:
    """Заменяет строки таблицы в порядке исходной модели или результата."""
    children = table.get_children()
    if children:
        table.delete(*children)
    for values in rows:
        table.insert("", "end", values=values)


def _make_table(app, title, columns, notebook=None):
    notebook = notebook if notebook is not None else app.notebook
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


def _build_power_flow_tab(app):
    app.power_flow_frame = ttk.Frame(app.notebook, padding=10)
    app.notebook.add(app.power_flow_frame, text="  Расчёт режима  ")
    controls = ttk.Frame(app.power_flow_frame)
    controls.pack(fill="x")
    ttk.Label(controls, text="Коэффициент нагрузки и генерации").grid(row=0, column=0, sticky="w", padx=(0, 8))
    scale = ttk.Entry(controls, textvariable=app.power_scale_var, width=9)
    scale.grid(row=0, column=1, sticky="w")
    q_limits = ttk.Checkbutton(controls, text="Учитывать пределы Q генераторов", variable=app.q_limits_var)
    q_limits.grid(row=1, column=0, columnspan=2, sticky="w", pady=8)
    app.solve_button = ttk.Button(controls, text="Рассчитать режим", command=app.calculate_power_flow, state="disabled")
    app.solve_button.grid(row=0, column=2, rowspan=2, sticky="e", padx=(12, 0))
    controls.columnconfigure(2, weight=1)
    app.input_widgets.extend(((scale, "normal"), (q_limits, "normal")))
    ttk.Label(
        app.power_flow_frame,
        text="Коэффициент 1 — исходные мощности. Масштабируется только расчётная копия сети.",
        wraplength=780,
    ).pack(anchor="w", pady=(0, 10))
    ttk.Label(
        app.power_flow_frame, textvariable=app.power_flow_summary_var, style="Summary.TLabel", wraplength=780
    ).pack(anchor="w", pady=(0, 12))
    results = ttk.Notebook(app.power_flow_frame)
    results.pack(fill="both", expand=True)
    app.bus_result_table = _make_table(
        app,
        "  Напряжения и мощности  ",
        (
            "Узел",
            "Uном, кВ",
            "U, кВ",
            "U, о.е.",
            "Угол, °",
            "Pпотр, МВт",
            "Qпотр, Мвар",
        ),
        results,
    )
    app.branch_result_table = _make_table(
        app,
        "  Потоки и потери  ",
        (
            "№",
            "Начало",
            "Конец",
            "Тип",
            "Pнач, МВт",
            "Qнач, Мвар",
            "Pкон, МВт",
            "Qкон, Мвар",
            "Iнач, кА",
            "Iкон, кА",
            "ΔP, МВт",
            "ΔQ, Мвар",
            "Загрузка, %",
        ),
        results,
    )
    app.source_result_table = _make_table(
        app,
        "  Источники  ",
        (
            "Узел",
            "Источник",
            "P, МВт",
            "Q, Мвар",
        ),
        results,
    )
    app.violation_table = _make_table(
        app,
        "  Нарушения  ",
        (
            "Проверка",
            "Элемент",
            "Значение",
            "Предел",
            "Ед.",
        ),
        results,
    )
    app.violation_table.column("Проверка", width=210, minwidth=180)
    ttk.Label(
        app.power_flow_frame,
        wraplength=780,
        text=(
            "Узлы: P/Q > 0 — потребление, < 0 — выдача. Ветви: P/Q на обоих концах направлены внутрь ветви. "
            "Источники: P/Q > 0 — выдача."
        ),
    ).pack(anchor="w", pady=(10, 0))
