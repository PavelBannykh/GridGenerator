# Проверяемые ветви пункта 30

Селекторы ниже можно передавать в `python -m pytest`. Проверки ошибок
вызывают публичные точки входа, а результат наблюдают через исключение,
сохранённый файл, журнал или состояние окна.

| Строка карты | Тесты |
| --- | --- |
| Лаунчер и GUI | [`test_gui_launcher.py`](../tests/test_gui_launcher.py) проверяет перезапуск через `.venv` (`test_launcher_restarts_in_project_environment`), системное окно ошибки и запись в журнал (`test_launcher_invokes_native_error_dialog_and_appends_traceback`), код завершения `main()` (`test_checkout_script_exit_status_matches_gui_main`). [`test_gui_background.py`](../tests/test_gui_background.py) проверяет цикл событий `main()` (`test_main_runs_tk_event_loop_and_returns_after_app_closes`), отказ сохранения рисунка (`test_failed_figure_write_preserves_file_and_restores_controls`), отмену опроса (`test_close_cancels_poll_and_ignores_late_worker`, `test_close_while_poll_displays_error_leaves_no_pending_timer`) и журнал ошибок Tk (`test_unhandled_tk_callback_logs_traceback_and_shows_actual_path`). |
| Расчёт и конвертер | [`test_power_flow_optional.py::test_pandapower_is_loaded_on_demand_without_masking_backend_failures`](../tests/test_power_flow_optional.py) проверяет отсутствие pandapower. [`test_operating_checks.py`](../tests/test_operating_checks.py) проверяет несходимость после возврата `runpp` (`test_nonconverged_backend_return_is_rejected_without_exposing_results`), неполную таблицу ветвей (`test_incomplete_active_line_result_reports_table_and_index`) и недопустимый `vm_pu` (`test_corrupted_energized_bus_results_have_specific_failure_types`). [`test_pandapower_converter.py`](../tests/test_pandapower_converter.py) проверяет ошибочные `u_nom`, `kt` и отрицательное `x` отдельного трансформатора тестами `test_conversion_rejects_invalid_nominal_bus_voltage`, `test_conversion_rejects_invalid_transformer_ratio` и `test_conversion_rejects_negative_transformer_reactance`. |
| Файловый экспорт | [`test_optional_dependencies.py`](../tests/test_optional_dependencies.py) проверяет отсутствие openpyxl и pandapower. Пустые сети читаются штатно в [JSON](../tests/test_pandapower_export.py), [XLSX](../tests/test_xlsx_export.py) и [RG2](../tests/test_rg2_export.py). [`test_atomic_exports.py`](../tests/test_atomic_exports.py) воспроизводит частичную запись, отказ замены и реальную блокировку целевого файла Windows для всех трёх форматов. |
| Визуализация | [`test_visualization.py`](../tests/test_visualization.py) проверяет `show_grid` (`test_show_grid_uses_selected_layout_and_exposes_figure_to_backend`), ошибку неизвестной раскладки (`test_unknown_layout_lists_available_algorithms`) и дробные напряжения (`test_fractional_voltage_labels_are_distinct_in_subfigure`). |
| Топология и параметры | [`test_topology.py`](../tests/test_topology.py) проверяет уровни из нуля или одной шины, пустую сторону межуровневого соединения и неизвестную топологию. [`test_parameter_boundaries.py`](../tests/test_parameter_boundaries.py) проверяет пустые списки, нулевые диапазоны мощности и физические параметры при совпавших границах диапазона. |
| Модель | [`test_model_contract.py`](../tests/test_model_contract.py) проверяет строки представления шины и ветви, пустые и заполненные списки инцидентных ветвей, ориентацию контура, перенос шунтов и старые пути импорта. [`test_grid_multigraph.py`](../tests/test_grid_multigraph.py) проверяет входящие и исходящие параллельные ветви, поиск по ключу и защиту списков от изменения. |

CI формирует построчный отчёт для `GridGenerator`, `GridVisualization`
и отдельно для `run_gui`. Отдельная проверка JUnit завершает задачу ошибкой
при любом пропущенном тесте.

```powershell
python -m pytest -q --cov=GridGenerator --cov=GridVisualization --cov=run_gui --cov-report=term-missing
```

В контрольном прогоне на Windows 11 с Python 3.13.15 прошли 617 тестов.
Отчёт JUnit подтвердил отсутствие пропусков. Итоговое построчное покрытие
составило 4 048 из 4 230 операторов (95,70%, в отчёте 96%).
`run_gui.py` показан отдельной строкой с покрытием 42 из 42 операторов.
По двум пакетам покрыто 4 006 из 4 188 операторов, непокрытых осталось 182
против 227 в отчёте до пункта 30. Проверки Ruff и mypy прошли.
