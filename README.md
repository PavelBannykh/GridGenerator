# GridGenerator 0.3.0

GridGenerator создаёт воспроизводимые синтетические модели электрических сетей, рисует их топологию и рассчитывает
установившийся режим через pandapower. Доступны девять профилей `M1`–`M5`, `A`, `B`, `C` и `simple_110`.
Пакет работает автономно, без PyGridAnalysis.

## Быстрый запуск на Windows

Установите Python 3.13 с компонентом Tcl/Tk и выполните в PowerShell.

```powershell
git clone --branch roadmap/0.3.0 --single-branch https://github.com/PavelBannykh/GridGenerator.git
cd GridGenerator
py -3.13 -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[gui]"
.venv/Scripts/python.exe -m GridVisualization.gui
```

Для запуска из исходников также можно открыть `run_gui.py`. После установки доступен
`.venv/Scripts/grid-generator-gui.exe`. Все команды выполняются без активации окружения.
Дополнение `gui` включает отрисовку, AC-расчёт и XLSX. Для одной генерации и RG2 достаточно
`pip install .` в том же окружении. Дополнения `visualization` и `pandapower` можно устанавливать отдельно.
[Руководство по GUI](docs/GUI.md)

## Пример API

[Краткий справочник публичного API для экспериментов и ИИ-агентов](docs/PublicAPI.md)
описывает профили, единицы измерения, ограничения и воспроизводимость запусков.

```python
from GridGenerator import generate_grid, get_profile
from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow

grid = generate_grid(bus_count=24, profile=get_profile("M1"), seed=42)
result = solve_power_flow(grid, PowerFlowSettings(enforce_q_limits=True))
voltage = result.physical_bus_voltages_pu
print(f"{len(grid.bus_list)} шин, {len(grid.line_list)} ветвей")
print(f"Сходимость: {result.converged}, допустимость: {result.admissible}")
print(f"Напряжения: {voltage.min():.4f}–{voltage.max():.4f} о.е.")
```

По умолчанию в сеть входят все классы напряжения профиля. Чтобы сгенерировать M4 только с уровнями 750 и 330 кВ,
передайте `get_profile("M4", voltage_classes=(750, 330))` в `generate_grid`.

`GridGenerator.model` экспортирует `Grid`, `Bus`, `Line`, `BusType` и `BranchKind`.
Собственные профили задаются через `GridProfile`, `VoltageLevelConfig` и `TransformerConfig`.
При ручном создании ветви указывайте `kind=BranchKind.LINE` или `kind=BranchKind.TRANSFORMER`, включая
трансформаторы с `kt=1`. Для старых вызовов `Line(..., kt)` вид выводится по близости `kt` к единице
с абсолютным допуском `1e-9`. `Bus.site_id` связывает шину с площадкой. `route_id` общий для цепей одной
трассы, `circuit_id` выделяет физическую цепь, `equipment_id` — аппарат.

Для продольных параметров используются омы, для шунтов — сименсы. При `Q_sh = b · U²` для `U` в кВ
получаются Мвар. Ёмкостный шунт имеет `b < 0`, индуктивный — `b > 0`. В обычной П-секции `b/2` на каждом
конце. Паспортный магнитный шунт трансформатора относится к стороне начала ветви. Комплексная проводимость
равна `g - j*b`. В нейтральном положении `kt = U_nom_end / U_nom_start`. Импеданс приведён к началу ветви.
На базах шин в о.е. `kt_pu = kt * U_base_start / U_base_end`.
[Спецификации, каталоги и расчёты](specs/README.md) · [РПН и реактивная компенсация](docs/ReactiveControls.md)

Одна физическая ЛЭП остаётся одной цепью в модели и одной строкой в XLSX. Когда обычная одиночная П-секция
выходит за допуски по напряжению холостого хода или терминальным P/Q, pandapower и RG2 представляют цепь обычными
последовательными П-секциями по 100 км и секцией на положительный остаток. Точная распределённая модель служит
эталоном проверки. [Длинные линии](docs/LongLineEquivalents.md) · [Экспорт в RastrWin3](docs/RastrWin3Export.md)

## Что проверено

Приёмка охватывает девять профилей, 24 и 48 шин и десять фиксированных seed. Структура и штатный AC-режим
прошли в 180 из 180 случаев. При 60% и 120% нагрузки M3/M4 прошли по 40 из 40 режимов. Прошли 2 754 из 2 754
защищённых N−1. Диагностика учитывается отдельно: при 10% мощности сошлись все 180 режимов, допустимы 140.
Среди диагностических отключений прошли 6 122 из 6 576; основные причины отклонений — выход внешнего P
за предел обмена при ожидаемой потере питания и перегрузка. Все 13 преднамеренных стресс-контролей дали
ожидаемый исход. [Приёмочная серия и причины отклонений](docs/AcceptanceSeries.md) ·
[Стресс-контроли](docs/StressControls.md) · [Сценарии и нагрузки](docs/OperatingScenarios.md)

География и схемы синтетические. Открытые данные позволяют сравнить отдельные агрегаты и сверить параметры
оборудования. Например, доля цепе-километров 500 кВ в M3 калибрована на 100 seed. Результаты относятся
к заданным выборкам и условиям расчёта. По этим результатам нельзя судить топологию и надёжность реальных энергосистем.
M4 сохраняет ограничение каркаса 750 кВ на диагностических размерах 100 и 1000 шин.
[Критерии профилей](docs/RegionalProfiles.md) · [Региональная калибровка и пределы сравнения](docs/RegionalCalibration.md) ·
[Синтетический эксперимент N−1](docs/ContingencyAcceptance.md)

## Локальная проверка

Для проверок установите дополнение `dev` в том же окружении.

```powershell
.venv/Scripts/python.exe -m pip install -e ".[gui,dev]"
.venv/Scripts/python.exe examples/generate_and_solve.py --profile M1 --buses 24 --seed 42
.venv/Scripts/python.exe examples/generate_and_draw.py --output grid.png
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe -m ruff format --check .
.venv/Scripts/python.exe -m mypy src run_gui.py
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m pip check
.venv/Scripts/python.exe -m build
```

[Проверка wheel и sdist в чистых окружениях Windows](docs/WindowsPackageSmoke.md) ·
[Карта регрессий](docs/CoverageRegressionMap.md) · [Замеры конвертера pandapower](docs/PandapowerConversionBenchmark.md)

[Заметки о выпуске 0.3.0](docs/Release-0.3.0.md) · [Лицензия MIT](LICENSE) ·
[Сообщить об ошибке](https://github.com/PavelBannykh/GridGenerator/issues).
Код выделен из [PyGridAnalysis](https://github.com/PavelBannykh/PyGridAnalysis) в коммите
`9dcbc82b1534af4a75dd47a722caf0ebf59bf589`; [историческая сверка моделей](docs/PyGridAnalysis.md).
