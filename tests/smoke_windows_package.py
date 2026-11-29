"""Проверить установленные точки входа GUI в чистых окружениях Windows."""

import ctypes as win
import json
import os
import re
import subprocess
import time
from argparse import ArgumentParser
from ctypes import wintypes as wt
from pathlib import Path

_PROCESS_SNAPSHOT = 0x00000002
_WM_GETTEXT = 0x000D
_WM_CLOSE = 0x0010
_SMTO_ABORTIFHUNG = 0x0002


def bind(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


class ProcessEntry(win.Structure):
    _fields_ = [
        ("size", wt.DWORD),
        ("usage", wt.DWORD),
        ("pid", wt.DWORD),
        ("default_heap", win.c_size_t),
        ("module", wt.DWORD),
        ("threads", wt.DWORD),
        ("parent_pid", wt.DWORD),
        ("priority", wt.LONG),
        ("flags", wt.DWORD),
        ("filename", wt.WCHAR * wt.MAX_PATH),
    ]


class Desktop:
    def __init__(self):
        kernel = win.WinDLL("kernel32", use_last_error=True)
        gui = win.WinDLL("user32", use_last_error=True)
        enumerator = win.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        self.enumerator = enumerator
        self.snapshot = bind(kernel, "CreateToolhelp32Snapshot", wt.HANDLE, wt.DWORD, wt.DWORD)
        self.first_process = bind(kernel, "Process32FirstW", wt.BOOL, wt.HANDLE, win.POINTER(ProcessEntry))
        self.next_process = bind(kernel, "Process32NextW", wt.BOOL, wt.HANDLE, win.POINTER(ProcessEntry))
        self.close_handle = bind(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)
        self.windows = bind(gui, "EnumWindows", wt.BOOL, enumerator, wt.LPARAM)
        self.children = bind(gui, "EnumChildWindows", wt.BOOL, wt.HWND, enumerator, wt.LPARAM)
        self.visible = bind(gui, "IsWindowVisible", wt.BOOL, wt.HWND)
        self.owner = bind(gui, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, win.POINTER(wt.DWORD))
        self.window_class = bind(gui, "GetClassNameW", win.c_int, wt.HWND, wt.LPWSTR, win.c_int)
        self.send = bind(
            gui,
            "SendMessageTimeoutW",
            win.c_ssize_t,
            wt.HWND,
            wt.UINT,
            wt.WPARAM,
            wt.LPARAM,
            wt.UINT,
            wt.UINT,
            win.POINTER(win.c_size_t),
        )
        self.post = bind(gui, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

    def process_tree(self, pid):
        handle = self.snapshot(_PROCESS_SNAPSHOT, 0)
        if handle == win.c_void_p(-1).value:
            raise win.WinError(win.get_last_error())
        entry = ProcessEntry(size=win.sizeof(ProcessEntry))
        parents = {}
        try:
            available = self.first_process(handle, win.byref(entry))
            while available:
                parents[entry.pid] = entry.parent_pid
                available = self.next_process(handle, win.byref(entry))
        finally:
            self.close_handle(handle)
        pids = {pid}
        while descendants := {child for child, parent in parents.items() if parent in pids} - pids:
            pids.update(descendants)
        return pids

    def text(self, handle):
        buffer = win.create_unicode_buffer(4096)
        result = win.c_size_t()
        self.send(handle, _WM_GETTEXT, len(buffer), win.addressof(buffer), _SMTO_ABORTIFHUNG, 200, win.byref(result))
        return buffer.value

    def matching_windows(self, pid):
        pids = self.process_tree(pid)
        found = []

        @self.enumerator
        def read(handle, _arg):
            owner = wt.DWORD()
            self.owner(handle, win.byref(owner))
            if owner.value in pids and self.visible(handle):
                title = self.text(handle)
                if "GridGenerator" in title:
                    buffer = win.create_unicode_buffer(128)
                    self.window_class(handle, buffer, len(buffer))
                    found.append((handle, title, buffer.value))
            return True

        self.windows(read, 0)
        return found

    def dialog_text(self, handle):
        lines = []

        @self.enumerator
        def read(child, _arg):
            if label := self.text(child):
                lines.append(label)
            return True

        self.children(handle, read, 0)
        return "\n".join(lines)


_IMPORT_PROBE = """
import importlib.metadata as metadata
import importlib.util
import json
from pathlib import Path
import os
import sys

import GridGenerator
from GridGenerator import MissingDependencyError, generate_grid, get_profile
import GridVisualization.gui as gui

assert "PYTHONPATH" not in os.environ
assert Path(GridGenerator.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
assert Path(gui.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
assert "matplotlib" not in sys.modules
assert all(importlib.util.find_spec(name) is None for name in ("Model", "PyGridAnalysis"))
distribution = metadata.distribution("GridGenerator")
origin = json.loads(distribution.read_text("direct_url.json") or "{}")
assert not origin.get("dir_info", {}).get("editable", False)
versions = {"GridGenerator": metadata.version("GridGenerator"), "networkx": metadata.version("networkx")}
mode = sys.argv[1]
names = ("matplotlib", "openpyxl", "pandapower", "scipy")
grid = generate_grid(24, get_profile("simple_110"), seed=42)
assert len(grid.bus_list) == 24 and len(grid.line_list) > 0
from GridGenerator.rg2_export import export_grid_to_rg2
rg2 = export_grid_to_rg2(grid, "grid.rg2")
assert rg2.stat().st_size > 0
smoke = {"buses": len(grid.bus_list), "branches": len(grid.line_list), "rg2_bytes": rg2.stat().st_size}
if mode == "base":
    assert all(importlib.util.find_spec(name) is None for name in names)
    from GridVisualization import draw_grid, show_grid
    for visualizer in (draw_grid, show_grid):
        try:
            visualizer(grid)
        except MissingDependencyError as error:
            assert error.package == "matplotlib" and error.extra == "visualization"
        else:
            raise AssertionError("Expected a typed missing visualization dependency")
else:
    import matplotlib
    import openpyxl
    import pandapower
    import scipy
    from GridGenerator.pandapower_export import export_grid_pandapower
    from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow
    from GridGenerator.xlsx_export import export_grid_xlsx
    result = solve_power_flow(grid, PowerFlowSettings(enforce_q_limits=True))
    assert result.net.converged and result.admissible
    network = pandapower.from_json(export_grid_pandapower(grid, "grid.json"))
    assert len(network.bus) == len(grid.bus_list) and len(network.line) == len(grid.line_list)
    workbook = openpyxl.load_workbook(export_grid_xlsx(grid, "grid.xlsx"), read_only=True)
    try:
        assert [sheet.max_row for sheet in workbook.worksheets] == [len(grid.bus_list) + 1, len(grid.line_list) + 1]
    finally:
        workbook.close()
    smoke.update(converged=True, admissible=result.admissible, json_buses=len(network.bus), xlsx_sheets=2)
    versions.update((name, metadata.version(name)) for name in names)
print(json.dumps({"interpreter": sys.executable, "gui_module": gui.__file__,
                  "versions": versions, "distribution_origin": origin, "smoke": smoke}))
"""


def clean_environment(cwd):
    environment = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME"):
        environment.pop(key, None)
    environment["PYTHONNOUSERSITE"] = "1"
    environment["PYTHONUTF8"] = "1"
    environment["TEMP"] = environment["TMP"] = str(cwd)
    return environment


def assert_instruction(message, python):
    assert "Не установлен пакет matplotlib" in message
    assert "Установите дополнение gui" in message
    command = re.search(r"& '([^']+)' -m pip install 'GridGenerator\[gui\]'", message)
    assert command is not None, message
    interpreter = Path(command.group(1))
    assert interpreter.parent == python.parent and interpreter.name.lower() in ("python.exe", "pythonw.exe")
    return str(interpreter)


def observe(command, python, cwd, desktop, mode):
    # Запускаем pythonw без перенаправления вывода, как из Проводника.
    streams = {} if mode == "base" else {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    with subprocess.Popen(
        command, cwd=cwd, env=clean_environment(cwd), **streams, text=True, encoding="utf-8"
    ) as process:
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                matches = desktop.matching_windows(process.pid)
                if matches:
                    handle, title, kind = matches[0]
                    break
                if process.poll() is not None:
                    _, error = process.communicate(timeout=5)
                    raise AssertionError(f"Process exited before showing its window: {error}")
                time.sleep(0.05)
            else:
                raise AssertionError(f"No GridGenerator window appeared for {command}")

            result = dict(title=title, window_class=kind)
            if mode == "base":
                assert kind == "#32770" and "ошибка запуска" in title
                result["installation_interpreter"] = assert_instruction(desktop.dialog_text(handle), python)
            else:
                assert kind == "TkTopLevel" and "генератор электрических сетей" in title.lower()
            assert desktop.post(handle, _WM_CLOSE, 0, 0)
            _, error = process.communicate(timeout=15)
            assert process.returncode == (1 if mode == "base" else 0), (process.returncode, error)
            return result
        finally:
            if process.poll() is None:
                # Завершаем только запущенный лаунчер и его дочерние процессы.
                subprocess.run(("taskkill", "/PID", str(process.pid), "/T", "/F"), capture_output=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--mode", choices=("base", "gui"), required=True)
    args = parser.parse_args()
    python, cwd = args.python.resolve(), args.cwd.resolve()
    source = Path(__file__).resolve().parents[1]
    assert not cwd.is_relative_to(source) and not python.is_relative_to(source)
    probe = subprocess.run(
        (str(python), "-I", "-c", _IMPORT_PROBE, args.mode),
        cwd=cwd,
        env=clean_environment(cwd),
        capture_output=True,
        timeout=90,
        text=True,
        encoding="utf-8",
    )
    assert probe.returncode == 0, (probe.returncode, probe.stderr)
    report = json.loads(probe.stdout)
    desktop = Desktop()
    module = (str(python), "-m", "GridVisualization.gui")
    if args.mode == "base":
        process = subprocess.run(
            module, cwd=cwd, env=clean_environment(cwd), capture_output=True, timeout=20, text=True, encoding="utf-8"
        )
        assert process.returncode == 1, (process.returncode, process.stderr)
        assert Path(assert_instruction(process.stderr, python)) == python
        report["module"] = dict(installation_interpreter=str(python), exit_code=1)
    else:
        report["module"] = observe(module, python, cwd, desktop, args.mode)
    entry = python.with_name("grid-generator-gui.exe")
    report["entry_point"] = observe((str(entry),), python, cwd, desktop, args.mode)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
