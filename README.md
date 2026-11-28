# GridGenerator

Генератор случайных электрических сетей с отрисовкой топологии.
Самостоятельный Python-пакет: для работы не требуется PyGridAnalysis.

Возможности:

- Радиальные, кольцевые и ячеистые сети с несколькими уровнями напряжения.
- Линии, параллельные цепи, трансформаторы, нагрузки и генерация.
- Девять готовых профилей: `M1`–`M5`, `A`, `B`, `C`, `simple_110`.
- Собственные классы `Grid`, `Bus`, `Line` и `BusType`.
- Отрисовка схем через Matplotlib с обозначением напряжений и трансформаторов.

## Установка

Требуется Python 3.10 или новее. Для разработки из клона:

```powershell
git clone https://github.com/PavelBannykh/GridGenerator.git
cd GridGenerator
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[visualization,dev]"
```

На Linux и macOS используйте `.venv/bin/python` вместо `.venv/Scripts/python.exe`.
Для одного генератора достаточно `python -m pip install .`: основная зависимость — NetworkX.
Отрисовка устанавливается отдельно: `python -m pip install ".[visualization]"`.

Установка версии с GitHub без ручного клонирования:

```powershell
python -m pip install "GridGenerator[visualization] @ git+https://github.com/PavelBannykh/GridGenerator.git@v0.1.0"
```

## Генерация схемы

```python
from GridGenerator import generate_grid, get_profile
from GridGenerator.model import BusType

grid = generate_grid(bus_count=24, profile=get_profile("M1"), seed=42)
print(f"Узлов: {len(grid.bus_list)}, ветвей: {len(grid.line_list)}")
slack = next(bus for bus in grid.bus_list if bus.type is BusType.VD)
print(f"Балансирующий узел: {slack.id}")
```

Для каждого уровня напряжения требуется как минимум два узла.
Собственный профиль можно задать через `GridProfile`, `VoltageLevelConfig`
и `TransformerConfig`, экспортируемые пакетом `GridGenerator`.

## Соглашения об электрических параметрах

### Знаки ёмкостной и индуктивной проводимости

Для реактивных шунтовых проводимостей `Line.b`, `Bus.b_sh` и удельного
параметра `VoltageLevelConfig.line_b0` принято соглашение по потреблению
реактивной мощности:

| Значение | Характер шунта | Реактивная мощность |
| --- | --- | --- |
| `b < 0` | Ёмкостной | Генерация реактивной мощности, `Q_sh < 0` |
| `b > 0` | Индуктивный | Потребление реактивной мощности, `Q_sh > 0` |
| `b = 0` | Реактивный шунт отсутствует | `Q_sh = 0` |

Мощность шунта определяется как `Q_sh = b * U²`.
При `b` в сименсах (См) и `U` в кВ результат выражается в Мвар;
`line_b0` задаётся в См/км, а `Line.b = line_b0 * длина_км`.
Например, узловой шунт `b_sh = -0.0001 См` при `U = 110 кВ`
даёт `Q_sh = -1.21 Мвар`, то есть генерирует 1.21 Мвар.

`Line.b` — полная проводимость шунта ветви. Для обычной линии используется
П-схема: на каждом конце учитывается `b/2`, поэтому
`Q_sh_start = (b/2) * U_start²`, `Q_sh_end = (b/2) * U_end²`.
Для трансформаторной ветви шунт целиком относится к стороне `start_bus`:
`Q_sh_start = b * U_start²`, `Q_sh_end = 0`. Генератор сейчас создаёт
трансформаторы с `g = b = 0`.

При обмене с программами, использующими комплексную проводимость
`Y_sh = G + jB`, учитывайте противоположный знак мнимой части:
`B = -b`, то есть `Y_sh = g - j*b`. Активная проводимость `g`
сохраняет свой знак. Это соглашение относится к шунтам; продольная
проводимость ветви определяется отдельно как `1 / (r + j*x)`.

### Коэффициент трансформации

Направление ветви задаётся от `start_bus` к `end_bus`. В генераторе:

```text
kt = U_nom_end / U_nom_start
```

`kt` — положительное вещественное безразмерное число, без фазового сдвига.
Для идеального трансформатора без падения напряжения `U_end = kt * U_start`;
напряжение конца, приведённое к стороне начала, равно `U_end / kt`.

| Ветвь | `kt` |
| --- | --- |
| Обычная линия одного уровня напряжения | `1` |
| Трансформатор 110 → 10 кВ | `10 / 110 ≈ 0.090909` |
| Трансформатор 10 → 110 кВ | `110 / 10 = 11` |

Генератор ориентирует трансформаторы от ВН к НН, поэтому у них `0 < kt < 1`.
Сопротивления `Line.r`, `Line.x` и диапазоны `TransformerConfig.r_ohm`,
`TransformerConfig.x_ohm` задаются в омах, приведённых к стороне начала (ВН).
При смене направления ветви требуется `kt_new = 1 / kt` и переприведение
электрических параметров к новой стороне начала.

При переводе в относительные единицы коэффициент меняется по формуле
`kt_pu = kt * U_base_start / U_base_end`. Если базисные напряжения совпадают
с номинальными напряжениями узлов, номинальный трансформатор имеет `kt_pu = 1`.

## Отрисовка

```python
from GridVisualization import draw_grid, show_grid

fig, ax = draw_grid(grid, title="Сеть M1")
fig.savefig("grid.png", dpi=150)
# show_grid(grid)  # Открыть интерактивное окно.
```

Полный пример, сохраняющий PNG без открытия окна:

```powershell
python examples/generate_and_draw.py --profile M1 --buses 24 --output grid.png
```

## Проверка

```powershell
python -m pytest -q
python -m build
```

Тесты проверяют все профили, связность, радиальность распределительных сетей,
воспроизводимость генерации по seed, модель данных и сохранение отрисованной схемы.

## Использование в PyGridAnalysis

В PyGridAnalysis зависимость фиксируется на коммите этого репозитория.
Импорты `from GridGenerator import ...` и `from GridVisualization import ...`
сохранены. Модули `Model.Bus`, `Model.Line`, `Model.Grid`, `Model.EnumSet`
и `Model.InterfaceSet` в PyGridAnalysis переэкспортируют общие классы
из `GridGenerator.model`, поэтому генератор и расчёты используют одни и те же типы.

Для работы над обоими проектами разместите клоны рядом и после установки
зависимостей PyGridAnalysis выполните в его Python-окружении:

```powershell
python -m pip install -e "../GridGenerator[visualization]"
```

## Происхождение

Код выделен из [PyGridAnalysis](https://github.com/PavelBannykh/PyGridAnalysis),
исходный коммит `9dcbc82b1534af4a75dd47a722caf0ebf59bf589`.
Перенесены `src/GridGenerator`, `src/GridVisualization` и необходимые классы
из `src/Model`. Старую историю изменений можно посмотреть в исходном репозитории;
здесь начинается отдельная история проекта. Алгоритмы генерации и отрисовки
при выделении сохранены.
