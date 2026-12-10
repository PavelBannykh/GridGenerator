# Публичный API для экспериментов

Краткий контракт генерации сетей для внешних проектов и ИИ-агентов.
Документ относится к коду GridGenerator 0.3.0 в этой ревизии; поддерживаемый
интерпретатор — Python 3.13. Читайте справочник из той же ревизии, что и пакет.
При изменении публичного API обновляйте этот документ вместе с реализацией.

## Генерация и выбор профиля

```python
from GridGenerator import GridProfile, generate_grid, get_profile
from GridGenerator.model import Grid

profile: GridProfile = get_profile("M1")
grid: Grid = generate_grid(bus_count=24, profile=profile, seed=42)
print(f"Шин: {len(grid.bus_list)}, ветвей: {len(grid.line_list)}")
```

| Вызов | Контракт |
| --- | --- |
| `get_profile(name: str, *, voltage_classes: Iterable[float] \| None = None) -> GridProfile` | Новый экземпляр встроенного профиля. Ключ регистрозависимый; `voltage_classes` задаёт выбранные уровни в кВ. По умолчанию сохраняются все уровни и архитектура профиля. |
| `generate_grid(bus_count: int, profile: GridProfile, *, seed: int \| None = None) -> Grid` | Новая сеть в именованных единицах. `bus_count` — число внешних шин; внутренние шины звёзд трёхобмоточных трансформаторов могут увеличить `len(grid.bus_list)`. |
| `profile.validate(*, bus_count=..., seed=None) -> None` | Проверка профиля и переданных параметров запуска. Если `bus_count` опущен, проверяется профиль без заданного размера. Генератор вызывает проверку автоматически. |
| `profile.scaled_powers(factor: float) -> GridProfile` | Независимая копия профиля с масштабированными мощностями нагрузки и генерации. Множитель конечный и неотрицательный; исходный профиль не меняется. |

`bus_count` — целое число, не меньше `profile.min_bus_count` (две шины
на каждый выбранный уровень). Это нижняя граница: ограничения архитектуры
и размещения трансформаторов также проверяются при генерации.
`seed` — целое число или `None`; для воспроизводимых запусков задавайте число.
Каждый вызов использует собственный генератор случайных чисел.

Неизвестный ключ профиля вызывает `KeyError`. Некорректный выбор напряжений,
профиль или параметры генерации вызывают `ProfileValidationError`
из `GridGenerator.grid_profile` (подкласс `ValueError`, поле `errors`
содержит пары «путь поля, причина»). Неверный множитель мощности вызывает `ValueError`.
Создание сети само по себе не подтверждает сходимость или допустимость режима.

## Встроенные профили

| Ключ | Уровни, кВ | Назначение |
| --- | --- | --- |
| `M1` | 220, 110 | Городское кольцо с питающим вводом |
| `M2` | 220, 110 | Региональная сеть |
| `M3` | 500, 220 | Магистральная сеть |
| `M4` | 750, 500, 330 | Межсистемные связи сверхвысокого напряжения |
| `M5` | 220, 110 | Длинная радиальная сеть |
| `A` | 10, 0.4 | Городская кабельная сеть |
| `B` | 10, 0.4 | Сельская воздушная сеть |
| `C` | 10, 0.4 | Смешанная распределительная сеть |
| `simple_110` | 110 | Простая одноуровневая учебная сеть |

Доступные ключи установленной версии: `from GridGenerator import PROFILE_CATALOG`,
затем `sorted(PROFILE_CATALOG)`. Подробные критерии нужны только при выборе
специфической архитектуры: [региональные профили](RegionalProfiles.md).

Выбор уровней и масштабирование мощностей:

```python
from GridGenerator import GridProfile, generate_grid, get_profile
from GridGenerator.model import Grid

profile: GridProfile = get_profile("M4", voltage_classes=(750.0, 330.0))
scaled_profile: GridProfile = profile.scaled_powers(factor=0.8)
grid: Grid = generate_grid(bus_count=24, profile=scaled_profile, seed=42)
```

Подмножество уровней может изменить архитектуру и состав трансформаторов.
`scaled_powers` изменяет и нагрузку, и генерацию; это не операция изменения
только нагрузки на уже созданной сети. Для режимов одной фиксированной схемы
см. [сценарии и нагрузки](OperatingScenarios.md).

Для пользовательских профилей доступны `GridProfile`, `VoltageLevelConfig`,
`TransformerConfig`, `Topology` из `GridGenerator`. Сигнатуры и docstring
конкретного класса можно получить через `inspect.signature` и `inspect.getdoc`.

## Результат и единицы измерения

`Grid`, `Bus`, `Line`, `BusType`, `BranchKind` импортируются из `GridGenerator.model`.
`grid.bus_list` и `grid.line_list` поддерживают обход и индексацию;
в версии 0.3.0 их состав защищён от прямого изменения. Для добавления элементов
используются `grid.add_bus(...)` и `grid.add_line(...)`.
`line.start_bus` и `line.end_bus` ссылаются на объекты шин этой же сети.

| Поля | Единицы / смысл |
| --- | --- |
| `Bus.u_nom`, `Bus.v_inst` | кВ; номинальное линейное напряжение и исходный модуль / уставка |
| `Bus.p_load`, `Bus.p_gen` | МВт; потребление и генерация |
| `Bus.q_load`, `Bus.q_gen`, `Bus.q_min`, `Bus.q_max` | Мвар; реактивные мощности и пределы генерации |
| `Line.r`, `Line.x` | Ом; приведены к стороне `start_bus` |
| `Bus.g_sh`, `Bus.b_sh`, `Line.g`, `Line.b` | См; шунтовые проводимости |
| `Line.kt` | Безразмерный; в нейтрали `U_nom_end / U_nom_start` |
| `Bus.type` | `BusType`, включая балансирующий узел `VD` |
| `Line.kind`, `Line.is_transformer` | Явный вид оборудования и признак трансформатора |

Соглашение о шунтах: `Y = g - j*b`, `Q_sh = b * U²`; `b < 0` означает
ёмкостную выдачу Q. В обычной П-секции половина шунта находится на каждом конце;
магнитный шунт трансформатора относится к началу ветви. Трансформатор с `kt=1`
остаётся трансформатором; определяйте вид через `is_transformer`.

## Воспроизводимость и совместимость

С результатом сохраняйте ключ профиля, выбранные уровни, все изменения профиля,
`bus_count`, `seed`, версию Python, версии зависимостей и ревизию GridGenerator.
Для изменённого вручную профиля сохраняйте полную конфигурацию.
Одинаковый seed не гарантирует одинаковую сеть между разными версиями пакета.

Проверка фактического источника импорта без чтения реализации:

```python
import importlib.metadata as metadata
import GridGenerator

print(metadata.version("GridGenerator"))
print(GridGenerator.__file__)
print(metadata.distribution("GridGenerator").read_text("direct_url.json"))
```

При editable-установке дополнительно фиксируйте `git rev-parse HEAD` и
`git status --short` в фактически импортируемом репозитории. Метаданные версии
могут оставаться от прежней установки после смены его ветки. При локальных
изменениях одного SHA недостаточно: сохраните патч или используйте чистую ревизию.

Общий класс `Grid` не гарантирует совместимость с решателем. В 0.3.0
GridGenerator больше не экспортирует `EquationType`, `VariableType` и интерфейсы
решателя; старый PyGridAnalysis, импортирующий их, требует согласованной миграции
либо прежней совместимой ревизии зависимости. Подробности — в
[исторической сверке](PyGridAnalysis.md); для обычной генерации читать её не нужно.
Перевод в о.е. и подключение решателя выполняет потребитель в своём окружении.

## Дополнительные операции — по задаче

- Рисунок: `GridVisualization.grid_visualizer.draw_grid(grid) -> (Figure, Axes)`;
  нужен extra `visualization`. Для файла используйте `figure.savefig(...)`
  и закройте фигуру после сохранения.
- Расчёт через pandapower: `GridGenerator.power_flow.solve_power_flow`;
  нужны extra `pandapower` и [правила режимов](OperatingScenarios.md).
- Экспорт: `GridGenerator.xlsx_export.export_grid_xlsx` (нужен `openpyxl`),
  `GridGenerator.rg2_export.export_grid_to_rg2`,
  `GridGenerator.pandapower_export.export_grid_pandapower` (нужен extra `pandapower`).
  Каждый принимает `(grid, filename)` и возвращает `Path`; формат выбирайте по задаче.

Для обычного вызова API достаточно этого справочника. Исходники, тесты
и подробные спецификации нужны только при диагностике конкретной проблемы
или разработке самого GridGenerator.
