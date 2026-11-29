# Проверка установленного пакета на Windows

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
