"""Проверить пакет при запрете импорта модулей внешнего потребителя."""

import subprocess
import sys
from textwrap import dedent


def test_package_works_without_external_consumer(tmp_path):
    smoke = dedent("""
        import importlib
        import importlib.abc
        from pathlib import Path
        import sys
        import time

        class BlockConsumer(importlib.abc.MetaPathFinder):
            blocked = []

            def find_spec(self, fullname, path=None, target=None):
                if fullname.partition(".")[0].lower() in {"model", "pygridanalysis"}:
                    self.blocked.append(fullname)
                    raise AssertionError(f"Unexpected consumer import: {fullname}")

        guard = BlockConsumer()
        sys.meta_path.insert(0, guard)

        from GridGenerator import generate_grid, get_profile
        from GridGenerator.model import Bus, BusType, Grid, Line
        from GridGenerator.pandapower_export import export_grid_pandapower
        from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow
        from GridGenerator.rg2_export import export_grid_to_rg2
        from GridGenerator.xlsx_export import export_grid_xlsx
        from GridVisualization.gui import GridGeneratorApp
        import tkinter as tk

        for modern, legacy, names in (
            ("bus", "Bus", ["Bus"]),
            ("line", "Line", ["Line", "BranchKind"]),
            ("grid", "Grid", ["Grid", "Cycle", "BusConnections"]),
            ("enum_set", "EnumSet", ["BusType"]),
            ("interface_set", "InterfaceSet", []),
        ):
            old_module = importlib.import_module("GridGenerator.model." + legacy)
            new_module = importlib.import_module("GridGenerator.model." + modern)
            assert old_module is new_module
            for name in names:
                assert hasattr(old_module, name)

        from GridGenerator.model import enum_set, interface_set
        assert all(not hasattr(enum_set, name) for name in (
            "EquationType", "VariableType", "VarProviderType", "EqvProviderType",
        ))
        assert not hasattr(interface_set, "IEqvProvider")
        assert not hasattr(interface_set, "IVarProvider")

        generated = generate_grid(24, get_profile("M1"), seed=42)
        assert len(generated.bus_list) == 24
        folder = Path(sys.argv[1])
        for export, filename in (
            (export_grid_pandapower, "network.json"),
            (export_grid_xlsx, "network.xlsx"),
            (export_grid_to_rg2, "network.rg2"),
        ):
            assert export(generated, folder / filename).stat().st_size > 0

        slack = Bus(1, 110, BusType.VD, 0, 0, 0, 0, 0, 0, 110, 0, 0)
        load = Bus(2, 110, BusType.PQ, 3, 1, 0, 0, 0, 0, 110, 0, 0)
        branch = Line(slack, load, 1, 2, 0, 0, 1)
        power_flow = solve_power_flow(Grid([slack, load], [branch]), PowerFlowSettings())
        assert power_flow.net.converged

        root = tk.Tk()
        root.withdraw()
        app = GridGeneratorApp(root)
        try:
            app.layout_var.set("По окружностям")
            app.generate()
            deadline = time.monotonic() + 30
            while app.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            assert not app.busy and len(app.grid_model.bus_list) == 24
        finally:
            app.close()

        assert not guard.blocked
    """)
    run = subprocess.run(
        [sys.executable, "-c", smoke, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, run.stdout + run.stderr
