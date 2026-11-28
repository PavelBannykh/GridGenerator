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
