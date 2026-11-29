"""Проверка фоновых операций в настоящем окне Tk под Windows."""

import tempfile
import time
import tkinter as tk
from pathlib import Path
from threading import Event, get_ident

import pytest
from gui_fixtures import finish_generation
from openpyxl import load_workbook
from openpyxl.writer.excel import ExcelWriter
from test_rg2_export import read_rg2

from GridVisualization import gui

_BUTTONS = (
    "generate_button",
    "save_button",
    "export_button",
    "export_rg2_button",
    "export_pandapower_button",
    "solve_button",
)


def assert_buttons(app, state):
    assert {str(getattr(app, name)["state"]) for name in _BUTTONS} == {state}


def wait_for(root, predicate):
    deadline = time.monotonic() + 12
    while not predicate() and time.monotonic() < deadline:
        root.update()
        time.sleep(0.005)
    assert predicate(), "The expected Tk event did not arrive"


def heartbeat(root):
    ran = []
    root.after(0, lambda: ran.append(get_ident()))
    wait_for(root, lambda: ran)
    assert ran == [get_ident()]


def test_tk_stays_responsive_during_real_xlsx_write(generated_app, monkeypatch, tmp_path):
    app = generated_app
    destination = tmp_path / "фоновая запись.xlsx"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **kwargs: str(destination))
    reached_archive = Event()
    release = Event()
    original = ExcelWriter.write_data
    writing = []

    def blocked_write(writer):
        writing.append((get_ident(), Path(writer._archive.filename)))
        reached_archive.set()
        if not release.wait(12):
            raise RuntimeError("Test did not release the XLSX writer")
        return original(writer)

    monkeypatch.setattr(ExcelWriter, "write_data", blocked_write)
    try:
        app.export_button.invoke()
        assert app.busy
        assert "XLSX" in app.status_var.get().upper()
        assert_buttons(app, "disabled")
        wait_for(app.root, reached_archive.is_set)
        worker_ident, temporary = writing[0]
        assert worker_ident != get_ident()
        assert temporary.parent == destination.parent and temporary.suffix == ".xlsx"
        assert temporary.exists() and not destination.exists()
        heartbeat(app.root)
        assert app.busy and not destination.exists()
    finally:
        release.set()
    finish_generation(app)
    assert_buttons(app, "normal")
    assert not app.errors
    assert str(destination) in app.status_var.get()
    assert list(tmp_path.iterdir()) == [destination]
    workbook = load_workbook(destination, read_only=True)
    try:
        assert workbook["Узлы"].max_row == len(app.grid_model.bus_list) + 1
        assert workbook["Ветви"].max_row == len(app.grid_model.line_list) + 1
    finally:
        workbook.close()


@pytest.mark.parametrize(
    ("operation", "backend", "suffix"),
    [
        ("generate", "generate_grid", None),
        ("calculate_power_flow", "solve_power_flow", None),
        ("save_figure", "_save_figure_snapshot", ".png"),
        ("export_rg2", "export_grid_to_rg2", ".rg2"),
        ("export_pandapower", "export_grid_pandapower", ".json"),
    ],
)
def test_other_background_operations_share_buttons_and_tk_dispatch(
    generated_app, monkeypatch, tmp_path, operation, backend, suffix
):
    app = generated_app
    app.profile_var.set("simple_110")
    app.generate()
    finish_generation(app)
    release = Event()
    started = Event()
    worker_ident = []
    real_backend = getattr(gui, backend)
    destination = tmp_path / f"network{suffix}" if suffix else None
    if destination is not None:
        monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **kwargs: str(destination))

    def blocked_backend(*args, **kwargs):
        worker_ident.append(get_ident())
        started.set()
        if not release.wait(12):
            raise RuntimeError("Test did not release the worker")
        return real_backend(*args, **kwargs)

    monkeypatch.setattr(gui, backend, blocked_backend)
    try:
        getattr(app, operation)()
        assert app.busy
        assert_buttons(app, "disabled")
        wait_for(app.root, started.is_set)
        heartbeat(app.root)
        assert worker_ident[0] != get_ident()
        assert app.busy
    finally:
        release.set()
    finish_generation(app)
    assert_buttons(app, "normal")
    assert len(worker_ident) == 1
    assert not app.errors
    if destination is not None:
        assert destination.is_file()
        assert str(destination) in app.status_var.get()
        if suffix == ".png":
            assert destination.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    if operation == "calculate_power_flow":
        assert app.power_flow_result.converged


def test_close_cancels_poll_and_ignores_late_worker(generated_app, tk_root, monkeypatch, tmp_path):
    app = generated_app
    destination = tmp_path / "export after close.rg2"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **kwargs: str(destination))
    started = Event()
    release = Event()
    finished = Event()
    attempted_ui = []
    real_export = gui.export_grid_to_rg2

    def blocked_write(*args):
        started.set()
        try:
            if not release.wait(12):
                raise RuntimeError("Test did not release the RG2 writer")
            return real_export(*args)
        finally:
            finished.set()

    monkeypatch.setattr(gui, "export_grid_to_rg2", blocked_write)
    try:
        app.export_rg2()
        wait_for(app.root, started.is_set)
        timer = app.poll_id
        assert timer
        tk_root.tk.call("after", "info", timer)
        app.close()
        assert not app.root.winfo_exists()
        with pytest.raises(tk.TclError):
            tk_root.tk.call("after", "info", timer)
        monkeypatch.setattr(app, "_set_busy", lambda *args: attempted_ui.append(args))
    finally:
        release.set()
    wait_for(tk_root, finished.is_set)
    ran = Event()
    tk_root.after(120, ran.set)
    wait_for(tk_root, ran.is_set)
    assert not attempted_ui and not app.errors
    tables, _ = read_rg2(destination)
    assert tables["node"]


@pytest.mark.parametrize("logging_mode", ["checkout", "installed", "unwritable_checkout"])
def test_unhandled_tk_callback_logs_traceback_and_shows_actual_path(monkeypatch, tmp_path, logging_mode):
    temporary = tmp_path / "temp root"
    temporary.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    if logging_mode == "installed":
        preferred = None
    elif logging_mode == "checkout":
        checkout = tmp_path / "checkout"
        checkout.mkdir()
        preferred = checkout / "run_gui.log"
    else:
        unusable_parent = tmp_path / "not a directory"
        unusable_parent.write_bytes(b"existing")
        preferred = unusable_parent / "run_gui.log"
    actual = preferred if logging_mode == "checkout" else temporary / "GridGenerator" / "run_gui.log"
    window = tk.Tk()
    window.withdraw()
    application = None
    messages = []
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *args, **kwargs: messages.append((args, kwargs)))

    def failing_callback():
        raise RuntimeError("controlled Tk callback failure")

    try:
        application = gui.GridGeneratorApp(window, log_path=preferred)
        window.after(0, failing_callback)
        wait_for(window, lambda: messages)
        assert len(messages) == 1
        (title, message), options = messages[0]
        assert "ошибка" in (title + message).lower()
        assert str(actual) in message
        assert options["parent"] is window
        detailed_log = actual.read_text(encoding="utf-8")
        assert "Traceback" in detailed_log
        assert "failing_callback" in detailed_log
        assert "RuntimeError: controlled Tk callback failure" in detailed_log
    finally:
        if application is None:
            window.destroy()
        else:
            application.close()


def test_main_runs_tk_event_loop_and_returns_after_app_closes(monkeypatch, tmp_path):
    create_app = gui.GridGeneratorApp
    opened = []
    logfile = tmp_path / "run_gui.log"

    def close_on_idle(root, *, log_path):
        application = create_app(root, log_path=log_path)
        root.withdraw()

        def finish():
            opened.append(application)
            # Скрытый корень фикстур остаётся в том же потоке Tk.
            root.quit()
            application.close()

        root.after_idle(finish)
        return application

    monkeypatch.setattr(gui, "GridGeneratorApp", close_on_idle)
    assert gui.main(log_path=logfile) == 0
    [application] = opened
    assert application.log_path == logfile and application._closed
    assert application.poll_id is None and not application.busy


def test_failed_figure_write_preserves_file_and_restores_controls(generated_app, monkeypatch, tmp_path):
    from matplotlib.figure import Figure

    app = generated_app
    stem = tmp_path / "existing"
    output = stem.with_suffix(".png")
    output.write_bytes(b"original")
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **kwargs: str(stem))

    def fail_after_partial_write(self, filename, **kwargs):
        assert Path(filename).parent == output.parent
        Path(filename).write_bytes(b"partial")
        raise OSError("Диск заполнен")

    monkeypatch.setattr(Figure, "savefig", fail_after_partial_write)
    app.save_figure()
    assert app.busy
    finish_generation(app)
    assert_buttons(app, "normal")
    [(title, message)] = app.errors
    assert title == "Ошибка сохранения"
    assert "Диск заполнен" in message
    assert output.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [output]


def test_close_while_poll_displays_error_leaves_no_pending_timer(generated_app, tk_root, monkeypatch, tmp_path):
    app = generated_app
    output = tmp_path / "missing.rg2"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **kwargs: str(output))
    closed_in_dialog = []
    unexpected_updates = []

    def reject_export(*args):
        raise OSError("Запись прервана")

    def close_in_dialog(title, message, *, parent):
        assert parent is app.root
        assert "Запись прервана" in message
        assert get_ident() == window_thread
        app.close()
        monkeypatch.setattr(app, "_set_busy", lambda *args: unexpected_updates.append(args))
        closed_in_dialog.append(title)

    window_thread = get_ident()
    monkeypatch.setattr(gui, "export_grid_to_rg2", reject_export)
    monkeypatch.setattr(gui.messagebox, "showerror", close_in_dialog)
    app.export_rg2()
    wait_for(tk_root, lambda: closed_in_dialog)
    assert closed_in_dialog == ["Ошибка экспорта RG2"]
    assert not app.root.winfo_exists()
    assert app.poll_id is None and app.results is None and not app.busy
    assert not unexpected_updates and not output.exists()


def test_worker_start_failure_cancels_poll_and_restores_controls(generated_app, monkeypatch, tmp_path):
    app = generated_app
    output = tmp_path / "not written.xlsx"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **kwargs: str(output))
    attempted_timers = []

    class FailingThread:
        def __init__(self, **kwargs):
            pass

        def start(self):
            attempted_timers.append(app.poll_id)
            raise RuntimeError("Не удалось создать рабочий поток")

    monkeypatch.setattr(gui, "Thread", FailingThread)
    app.export_xlsx()
    [timer_id] = attempted_timers
    assert timer_id
    with pytest.raises(tk.TclError):
        app.root.tk.call("after", "info", timer_id)
    assert app.poll_id is None and app.results is None and not app.busy
    assert_buttons(app, "normal")
    [(title, message)] = app.errors
    assert title == "Ошибка экспорта"
    assert "Не удалось создать рабочий поток" in message
    assert not output.exists()


def test_failed_render_preserves_old_canvas_and_destroys_partial_widget(generated_app, monkeypatch):
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

    app = generated_app
    model, canvas, toolbar = app.grid_model, app.canvas, app.toolbar
    children = app.plot_frame.winfo_children()

    def fail_canvas_draw(self):
        assert self is not canvas
        raise RuntimeError("Ошибка отрисовки нового холста")

    with monkeypatch.context() as patch:
        patch.setattr(FigureCanvasTkAgg, "draw", fail_canvas_draw)
        app.generate()
        finish_generation(app)
    assert (app.grid_model, app.canvas, app.toolbar) == (model, canvas, toolbar)
    assert app.plot_frame.winfo_children() == children
    assert "Ошибка отрисовки нового холста" in app.errors[0][1]
    assert_buttons(app, "normal")
