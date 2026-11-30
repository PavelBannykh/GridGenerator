"""Проверка ввода в GUI и его взаимодействия с генератором сети."""

from tkinter import ttk

import openpyxl
import pandapower as pp
import pytest
from conftest import snapshot
from gui_fixtures import finish_generation

from GridGenerator import PROFILE_CATALOG, get_profile
from GridGenerator._export_file import ExportValidationError
from GridGenerator.grid_profile import GridProfile
from GridGenerator.rg2_export import export_grid_to_rg2
from GridVisualization.gui import parse_settings


@pytest.mark.parametrize(
    "buses, seed, message",
    [
        ("abc", "42", "целым"),
        ("2.5", "42", "целым"),
        ("3", "42", "от 4"),
        ("1001", "42", "1000"),
        ("24", "abc", "Seed"),
    ],
)
def test_invalid_generation_input(buses, seed, message):
    with pytest.raises(ValueError, match=message):
        parse_settings("M1", buses, seed, "Камада — Каваи")


def test_minimum_bus_count_depends_on_profile_and_blank_seed_is_reusable():
    settings = parse_settings("simple_110", "2", "  ", "По окружностям")
    assert isinstance(settings.seed, int)
    assert parse_settings("simple_110", "2", str(settings.seed), "По окружностям") == settings
    with pytest.raises(ValueError, match="от 6"):
        parse_settings("M4", "4", "42", "Пружинная")


def test_form_validates_parsed_generation_arguments_once(monkeypatch):
    calls = []
    validate = GridProfile.validate

    def track_validation(profile, *, bus_count, seed):
        calls.append((bus_count, seed))
        validate(profile, bus_count=bus_count, seed=seed)

    monkeypatch.setattr(GridProfile, "validate", track_validation)
    settings = parse_settings("simple_110", "1000", "42", "Пружинная")
    assert calls == [(settings.bus_count, settings.seed)] == [(1000, 42)]


def test_form_reports_invalid_profile_fields_in_russian(monkeypatch):
    profile = get_profile("simple_110")
    profile.voltage_levels[0].line_r0 = (-1, 0.5)
    monkeypatch.setattr("GridVisualization.gui.get_profile", lambda name, *, voltage_classes=None: profile)
    with pytest.raises(ValueError, match=r"Проверьте параметры профиля «Учебная сеть» .*line_r0"):
        parse_settings("simple_110", "2", "42", "Пружинная")


def test_gui_shows_catalogue_level_topologies(app):
    app.profile_var.set("M2")
    app._update_profile_info()
    assert "110 кВ — ячеистая" in app.profile_info_var.get()

    app.profile_var.set("A")
    app._update_profile_info()
    assert "10 кВ — радиальная" in app.profile_info_var.get()
    assert "0.4 кВ — радиальная" in app.profile_info_var.get()


def test_voltage_checkboxes_follow_profile_and_generate_selected_classes(app):
    selector = next(widget for widget, _ in app.input_widgets if isinstance(widget, ttk.Combobox))
    labels = selector.cget("values")
    assert selector.get() == "Городское кольцо (220/110 кВ)"
    assert len(set(labels)) == len(PROFILE_CATALOG)
    assert set(labels).isdisjoint(PROFILE_CATALOG)
    m4 = labels.index("Межсистемная сеть (750/500/330 кВ)")
    selector.current(m4)
    assert tuple(app.voltage_vars) == (750, 500, 330)
    app.voltage_vars[500].set(False)
    assert "Минимум узлов: 4" in app.profile_info_var.get()
    selector.current(m4)
    assert not app.voltage_vars[500].get()

    selector.current(labels.index("Городская кабельная сеть (10/0,4 кВ)"))
    assert all(variable.get() for variable in app.voltage_vars.values())
    checkboxes = {widget.cget("text"): widget for widget in app.voltage_frame.winfo_children()}
    assert set(checkboxes) == {"10 кВ", "0.4 кВ"}
    checkboxes["10 кВ"].invoke()
    assert "Минимум узлов: 2" in app.profile_info_var.get()
    app.buses_var.set("2")
    app.layout_var.set("По окружностям")
    app.generate_button.invoke()
    assert all(str(widget["state"]) == "disabled" for widget in checkboxes.values())
    finish_generation(app)

    assert not app.errors
    assert app.settings.profile_name == "A"
    assert "Городская кабельная сеть" in app.figure.axes[0].get_title()
    assert "Городская кабельная сеть" in app.status_var.get()
    assert app.settings.voltage_classes == (0.4,)
    assert [bus.u_nom for bus in app.grid_model.bus_list] == [0.4, 0.4]
    assert str(checkboxes["10 кВ"]["state"]) == "normal"


def test_gui_rejects_empty_voltage_selection_before_starting_worker(app, monkeypatch):
    monkeypatch.setattr("GridVisualization.gui.Thread", lambda **kwargs: pytest.fail("Started a worker"))
    for variable in app.voltage_vars.values():
        variable.set(False)
    app.generate_button.invoke()

    [(_, message)] = app.errors
    assert "Выберите хотя бы один класс напряжения" in message
    assert app.grid_model is None
    assert not app.busy


def test_generate_populates_network_and_tables(generated_app):
    app = generated_app
    assert len(app.grid_model.bus_list) == 24
    assert len(app.bus_table.get_children()) == 24
    assert len(app.line_table.get_children()) == len(app.grid_model.line_list)
    assert len(app.figure.axes[0].texts) == 24


def test_regenerate_with_blank_seed(generated_app):
    app = generated_app
    app.profile_var.set("simple_110")
    app.buses_var.set("6")
    app.seed_var.set("")
    app.generate()
    finish_generation(app)
    assert not app.errors
    assert len(app.grid_model.bus_list) == 6
    assert len(app.bus_table.get_children()) == 6
    assert len(app.figure.axes[0].texts) == 6
    assert isinstance(app.settings.seed, int)
    assert str(app.settings.seed) in app.status_var.get()


def test_regeneration_recreates_canvas_and_navigation_toolbar(generated_app):
    app = generated_app
    first_canvas = app.canvas
    app.buses_var.set("25")
    app.generate()
    finish_generation(app)
    assert not app.errors
    assert app.canvas is not first_canvas
    assert app.toolbar.canvas is app.canvas
    assert app.toolbar._id_press in app.canvas.callbacks.callbacks["button_press_event"]
    app.toolbar.pan()
    assert app.figure.axes[0].get_navigate_mode() == "PAN"
    app.toolbar.pan()


def test_save_generated_network_as_png(generated_app, monkeypatch, tmp_path):
    app = generated_app
    output = tmp_path / "схема сети.png"
    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", lambda **kwargs: str(output))
    app.save_figure()
    assert app.busy
    finish_generation(app)
    assert output.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert output.stat().st_size > 1000


def test_failed_generation_preserves_previous_result_and_recovers(app, monkeypatch):
    app.layout_var.set("По окружностям")
    app.generate()
    finish_generation(app)
    previous_grid, previous_figure = app.grid_model, app.figure
    with monkeypatch.context() as patch:

        def fail(*args, **kwargs):
            raise RuntimeError("Layout failed")

        patch.setattr("GridVisualization.gui.compute_layout", fail)
        app.generate()
        finish_generation(app)
    assert app.errors[-1][1] == "Layout failed"
    assert app.grid_model is previous_grid
    assert app.figure is previous_figure
    assert str(app.generate_button["state"]) == "normal"
    assert str(app.save_button["state"]) == "normal"
    app.generate()
    finish_generation(app)
    assert app.grid_model is not previous_grid


def test_invalid_input_does_not_start_generation(app, monkeypatch):
    monkeypatch.setattr("GridVisualization.gui.Thread", lambda **kwargs: pytest.fail("Started a worker"))
    app.buses_var.set("0")
    app.seed_var.set("abc")
    app.layout_var.set("unknown")
    app.generate()
    assert len(app.errors) == 1
    _, message = app.errors[0]
    assert "от 4" in message
    assert "Seed должен быть целым числом" in message
    assert "Выберите расположение узлов" in message
    assert app.grid_model is None
    assert not app.busy


def test_gui_solves_current_grid_and_clears_stale_results(app):
    assert str(app.solve_button["state"]) == "disabled"
    app.layout_var.set("По окружностям")
    app.generate()
    finish_generation(app)
    grid = app.grid_model
    original = snapshot(grid)
    app.power_scale_var.set("0,1")
    app.calculate_power_flow()
    assert app.busy
    assert str(app.generate_button["state"]) == "disabled"
    finish_generation(app)
    assert not app.errors
    assert app.power_flow_result.converged
    assert len(app.bus_result_table.get_children()) == len(grid.bus_list)
    assert len(app.branch_result_table.get_children()) == len(grid.line_list)
    assert app.source_result_table.get_children()
    assert "сошёлся" in app.power_flow_summary_var.get()
    assert "0.1" in app.power_flow_summary_var.get()
    if app.power_flow_result.admissible:
        assert "Режим допустим" in app.power_flow_summary_var.get()
    else:
        assert "Нарушений" in app.power_flow_summary_var.get()
    assert len(app.violation_table.get_children()) == len(app.power_flow_result.violations)
    assert original == snapshot(grid)

    app.power_scale_var.set("0.2")
    assert app.power_flow_result is None
    assert not app.bus_result_table.get_children()
    assert not app.violation_table.get_children()
    app.power_scale_var.set("0.1")
    app.calculate_power_flow()
    finish_generation(app)
    assert app.power_flow_result is not None
    app.generate()
    finish_generation(app)
    assert app.grid_model is not grid
    assert app.power_flow_result is None
    assert not app.branch_result_table.get_children()


def test_gui_calculation_failure_clears_results_and_allows_retry(app, monkeypatch):
    from GridGenerator.power_flow import PowerFlowNonConvergenceError

    app.profile_var.set("simple_110")
    app.layout_var.set("По окружностям")
    app.generate()
    finish_generation(app)
    app.power_scale_var.set("0.1")
    app.calculate_power_flow()
    finish_generation(app)
    assert app.power_flow_result is not None
    grid = app.grid_model
    with monkeypatch.context() as patch:

        def fail(*args, **kwargs):
            raise PowerFlowNonConvergenceError(100, 12)

        patch.setattr("GridVisualization.gui.solve_power_flow", fail)
        app.calculate_power_flow()
        finish_generation(app)
    assert "Расчёт режима не сошёлся" in app.errors[-1][1]
    assert "12" in app.errors[-1][1]
    assert app.power_flow_result is None
    assert not app.bus_result_table.get_children()
    assert app.grid_model is grid
    assert str(app.solve_button["state"]) == "normal"
    app.calculate_power_flow()
    finish_generation(app)
    assert app.power_flow_result is not None


def test_gui_rejects_invalid_scale_before_starting_worker(app, monkeypatch):
    app.layout_var.set("По окружностям")
    app.generate()
    finish_generation(app)

    def unexpected_call(*args):
        pytest.fail("Invalid settings must not start the solver")

    monkeypatch.setattr("GridVisualization.gui.solve_power_flow", unexpected_call)
    app.power_scale_var.set("nan")
    app.calculate_power_flow()
    assert app.errors
    assert not app.busy


def test_gui_exports_current_network_and_handles_cancel_and_file_access_error(app, monkeypatch, tmp_path):
    assert str(app.export_button["state"]) == "disabled"
    app.layout_var.set("По окружностям")
    app.generate()
    assert str(app.export_button["state"]) == "disabled"
    finish_generation(app)
    assert str(app.export_button["state"]) == "normal"
    output = tmp_path / "исходная сеть.xlsx"
    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", lambda **kwargs: str(output))
    # Изменение полей формы до генерации сохраняет отображаемую сеть.
    app.buses_var.set("12")
    app.power_scale_var.set("0.1")
    app.export_button.invoke()
    assert app.busy
    finish_generation(app)
    assert not app.errors
    workbook = openpyxl.load_workbook(output, read_only=True)
    try:
        assert workbook["Узлы"].max_row == 25
        assert workbook["Узлы"].cell(2, 4).value == pytest.approx(app.grid_model.bus_list[0].p_load)
    finally:
        workbook.close()
    assert str(output) in app.status_var.get()
    assert not app.busy

    original = output.read_bytes()
    previous_status = app.status_var.get()
    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", lambda **kwargs: "")
    app.export_xlsx()
    assert app.status_var.get() == previous_status
    assert output.read_bytes() == original
    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", lambda **kwargs: str(output))

    def access_denied(*args):
        raise PermissionError("File is open in Excel")

    monkeypatch.setattr("GridVisualization.gui.export_grid_xlsx", access_denied)
    app.export_xlsx()
    finish_generation(app)
    assert "Закройте" in app.errors[-1][1]
    assert str(app.export_button["state"]) == "normal"
    assert not app.busy
    assert output.read_bytes() == original


def test_gui_exports_native_pandapower_without_using_scaled_results(app, monkeypatch, tmp_path):
    assert str(app.export_pandapower_button["state"]) == "disabled"
    app.profile_var.set("simple_110")
    app.layout_var.set("По окружностям")
    app.generate()
    finish_generation(app)
    grid = app.grid_model
    app.power_scale_var.set("0.1")
    app.calculate_power_flow()
    finish_generation(app)
    result = app.power_flow_result
    assert result is not None
    output = tmp_path / "сеть pandapower.json"
    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", lambda **kwargs: str(output))
    app.export_pandapower_button.invoke()
    assert app.busy
    assert str(app.export_pandapower_button["state"]) == "disabled"
    finish_generation(app)
    assert not app.errors
    loaded = pp.from_json(str(output))
    assert len(loaded.bus) == len(grid.bus_list)
    assert loaded.load.p_mw.sum() == pytest.approx(sum(bus.p_load for bus in grid.bus_list))
    assert not loaded.converged
    assert app.power_flow_result is result
    assert str(output) in app.status_var.get()
    assert str(app.export_pandapower_button["state"]) == "normal"

    before, status = output.read_bytes(), app.status_var.get()
    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", lambda **kwargs: "")
    app.export_pandapower()
    assert not app.busy
    assert app.status_var.get() == status
    assert output.read_bytes() == before
    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", lambda **kwargs: str(output))

    def access_denied(*args):
        raise PermissionError("File locked")

    with monkeypatch.context() as patch:
        patch.setattr("GridVisualization.gui.export_grid_pandapower", access_denied)
        app.export_pandapower()
        finish_generation(app)
    assert "Нет доступа" in app.errors[-1][1]
    assert not app.busy
    assert app.power_flow_result is result
    assert output.read_bytes() == before
    assert str(app.export_pandapower_button["state"]) == "normal"


def test_gui_routes_rg2_export_for_the_displayed_grid(app, monkeypatch, tmp_path):
    def unexpected_dialog(**options):
        pytest.fail("Save dialog opened before a grid was generated")

    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", unexpected_dialog)
    assert app.export_rg2_button["text"] == "Экспорт rg2"
    assert str(app.export_rg2_button["state"]) == "disabled"
    app.export_rg2()
    app.profile_var.set("simple_110")
    app.layout_var.set("По окружностям")
    app.seed_var.set("42")
    app.generate()
    assert str(app.export_rg2_button["state"]) == "disabled"
    finish_generation(app)
    assert str(app.export_rg2_button["state"]) == "normal"

    output = tmp_path / "исходная сеть.rg2"

    def select_path(**options):
        assert options["parent"] is app.root
        assert options["defaultextension"] == ".rg2"
        assert options["initialfile"] == "grid_simple_110_42.rg2"
        assert options["filetypes"] == [("RastrWin (*.rg2)", "*.rg2")]
        return str(output)

    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", select_path)
    displayed_grid = app.grid_model
    app.seed_var.set("99")
    app.power_scale_var.set("0.1")
    exported = []

    def export(grid, filename):
        exported.append((grid, filename))
        return export_grid_to_rg2(grid, filename)

    monkeypatch.setattr("GridVisualization.gui.export_grid_to_rg2", export)
    app.export_rg2_button.invoke()
    assert app.busy
    assert str(app.export_rg2_button["state"]) == "disabled"
    app.export_rg2()
    finish_generation(app)
    assert len(exported) == 1
    assert exported[0][0] is displayed_grid
    assert exported[0][1] == str(output)
    assert app.power_flow_result is None
    assert not app.errors
    assert output.read_bytes().startswith(b"JL\x1a")
    assert str(output) in app.status_var.get()
    assert str(app.export_rg2_button["state"]) == "normal"


@pytest.mark.parametrize(
    "error, message",
    [
        (PermissionError("File locked"), "Нет доступа"),
        (OSError("Ошибка записи RG2"), "Ошибка записи RG2"),
        (ExportValidationError("Output must have the .rg2 suffix.", "Выберите файл .rg2."), "Выберите файл .rg2."),
    ],
)
def test_rg2_export_handles_cancel_and_backend_errors(app, monkeypatch, tmp_path, error, message):
    app.layout_var.set("По окружностям")
    app.generate()
    finish_generation(app)
    displayed_grid = app.grid_model
    previous_status = app.status_var.get()
    attempted = []

    def fail_export(grid, filename):
        attempted.append(filename)
        raise error

    monkeypatch.setattr("GridVisualization.gui.export_grid_to_rg2", fail_export)
    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", lambda **options: "")
    app.export_rg2_button.invoke()
    assert app.status_var.get() == previous_status
    assert not app.busy
    assert not attempted

    output = tmp_path / "существующая сеть.rg2"
    output.write_bytes(b"existing file")
    monkeypatch.setattr("GridVisualization.gui.filedialog.asksaveasfilename", lambda **options: str(output))
    app.export_rg2_button.invoke()
    finish_generation(app)
    assert attempted == [str(output)]
    assert app.errors[-1][0] == "Ошибка экспорта RG2"
    assert message in app.errors[-1][1]
    if isinstance(error, ExportValidationError):
        assert str(error) not in app.errors[-1][1]
    assert "Не удалось экспортировать" in app.status_var.get()
    assert str(app.export_rg2_button["state"]) == "normal"
    assert app.grid_model is displayed_grid
    assert output.read_bytes() == b"existing file"
