# Проверка установленного пакета на Windows

## Выпуск 0.3.0

Локальные архивы собраны из чистого `2a150fae4682482cf545c70906c2d6b42bda7b5c` на Windows 11 и Python 3.13.15. Метаданные wheel и sdist содержат GridGenerator 0.3.0, `Requires-Python ==3.13.*` и `License-Expression: MIT`. Файлы `LICENSE` побайтно совпадают с исходным. Wheel содержит точку входа `grid-generator-gui` и маркеры `py.typed` обоих пакетов.

| Локальный файл | Размер, байт | SHA-256 |
| --- | ---: | --- |
| `dist/gridgenerator-0.3.0-py3-none-any.whl` | 130 430 | `117c5e941d830dddcf56c89eb4a16863b04beb44b491089f74ea0c2cbab5ae4f` |
| `dist/gridgenerator-0.3.0.tar.gz` | 175 180 | `96205a50a74a30dccb59b5c773dea512d7fa7a0d9d8a71c8a243760918b97f12` |

В базовом окружении из wheel без GUI-дополнений обе точки входа показали русскую команду установки для текущего интерпретатора. В отдельном окружении из sdist с `[gui]` обе точки входа открыли настоящее окно Tk и штатно закрылись. Обе установки сгенерировали `simple_110` с 24 узлами и 31 ветвью, подтверждёнными независимым читателем RG2. В окружении GUI сошёлся допустимый AC-режим с контролем пределов Q, pandapower прочитал экспортированный JSON, openpyxl открыл XLSX с двумя листами. Во всех окружениях прошёл `pip check`. Процессы работали вне checkout, без `PYTHONPATH` и PyGridAnalysis.

Локальный pytest на wheel с `[gui,dev]` прошёл полностью — 617 тестов, 0 пропусков, 96% покрытия (183 непокрытые инструкции из 4 259). Во временный каталог скопированы тесты с фикстурами, конфигурация и исходный лаунчер. Оба пакета загружались из `site-packages`. Ruff, проверка форматирования и mypy прошли из того же окружения по исходному дереву.

Windows CI собрал дистрибутивы и запустил тесты на установленном wheel вне checkout. [Конфигурация](../.github/workflows/tests.yml) · [Успешный запуск 46239602078](https://github.com/PavelBannykh/GridGenerator/actions/runs/46239602078)

## Историческая проверка 0.2.0

Сборка пункта 28 выполнена из `6a6a12c` на Windows 11 и Python 3.13.15.
В wheel и sdist совпадают имя, версия, требования Python и зависимости,
лицензия MIT, автор PavelBannykh и классификаторы. Оба архива содержат
`LICENSE`. Точка входа `grid-generator-gui` находится в группе
`gui_scripts`. Исходный лаунчер и `MANIFEST.in` отсутствуют в архивах.

Базовый wheel установил NetworkX 3.7 и не установил Matplotlib, SciPy,
openpyxl и pandapower. Импорт `GridVisualization.gui` сработал. Вызовы
`draw_grid` и `show_grid` сообщили об отсутствующем дополнении
`visualization` через `MissingDependencyError`. Команда
`python -m GridVisualization.gui` напечатала русскую инструкцию подключения
`[gui]` в stderr, установленный `grid-generator-gui.exe` показал её в
нативном диалоге. Оба пути указали `python.exe` базового окружения и
завершились с кодом 1.

Из sdist с дополнением `[gui]` установились Matplotlib 3.11.2, SciPy 1.18.1,
pandapower 3.5.6 и openpyxl 3.1.5. Обе точки входа открыли настоящее окно
Tk «GridGenerator — генератор электрических сетей» и завершились с кодом 0
после закрытия окна. `pip check` подтвердил согласованность обеих установок.

SHA-256 локальных артефактов

- Wheel — `3219c0249b13ed95b5251639b171a909f3f8c90778fba73a973e03cdda7fcb8e`
- Sdist — `55cbc064ba6850a56373be4338a37e3e1b24b2f0217b0dde7cd9c168257ec3e9`

## Повторение

Из корня исходников соберите пакет в новый каталог и создайте два окружения.
Для установки используйте интерпретаторы этих окружений.

```powershell
$smoke = Join-Path $env:TEMP 'gridgenerator-package-smoke'
$dist = Join-Path $smoke 'dist'
$neutral = Join-Path $smoke 'neutral'
New-Item -ItemType Directory -Path $neutral -Force | Out-Null
py -3.13 -m build --outdir $dist
py -3.13 -m venv (Join-Path $smoke 'base')
py -3.13 -m venv (Join-Path $smoke 'gui')
$basePython = Join-Path $smoke 'base/Scripts/python.exe'
$guiPython = Join-Path $smoke 'gui/Scripts/python.exe'
$wheel = (Get-ChildItem $dist -Filter '*.whl').FullName
$sdist = (Get-ChildItem $dist -Filter '*.tar.gz').FullName
Push-Location $neutral
& $basePython -m pip install $wheel
& $guiPython -m pip install "${sdist}[gui]"
& $basePython -m pip check
& $guiPython -m pip check
Pop-Location
py -3.13 tests/smoke_windows_package.py --python $basePython --cwd $neutral --mode base
py -3.13 tests/smoke_windows_package.py --python $guiPython --cwd $neutral --mode gui
```

Для сборки нужен модуль `build`. Скрипт открывает реальные установленные
точки входа на рабочем столе Windows и закрывает только обнаруженные окна
своих процессов. Целевые процессы работают вне checkout, без `PYTHONPATH`.
Модули загружаются из `site-packages`, а происхождение установки проверяется
по записи `direct_url.json`.
