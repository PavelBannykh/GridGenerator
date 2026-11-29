import subprocess
import sys
from textwrap import dedent

import pytest


@pytest.mark.parametrize("mode", ["missing", "missing_transitive", "backend_import_error"])
def test_pandapower_is_loaded_on_demand_without_masking_backend_failures(mode):
    script = dedent("""
        import importlib.abc
        import sys

        mode = sys.argv[1]
        class PandapowerFinder(importlib.abc.MetaPathFinder):
            calls = 0

            def find_spec(self, fullname, path=None, target=None):
                if fullname != "pandapower":
                    return None
                self.calls += 1
                raise failure

        failures = {
            "missing": ModuleNotFoundError("pandapower absent", name="pandapower"),
            "missing_transitive": ModuleNotFoundError("backend component absent", name="broken_backend_component"),
            "backend_import_error": ImportError("incompatible backend binary", name="pandapower"),
        }
        failure = failures[mode]
        finder = PandapowerFinder()
        sys.meta_path.insert(0, finder)

        from GridGenerator import generate_grid, get_profile
        from GridGenerator.optional_dependencies import MissingDependencyError
        from GridGenerator.pandapower_converter import grid_to_pandapower
        from GridGenerator.power_flow import PowerFlowSettings, solve_power_flow

        grid = generate_grid(6, get_profile("simple_110"), seed=42)
        assert len(grid.bus_list) == 6
        assert finder.calls == 0
        for operation in (lambda: grid_to_pandapower(grid), lambda: solve_power_flow(grid, PowerFlowSettings())):
            try:
                operation()
            except ImportError as error:
                if mode == "missing":
                    assert isinstance(error, MissingDependencyError), repr(error)
                    assert (error.package, error.extra) == ("pandapower", "pandapower")
                else:
                    assert error is failure, repr(error)
            else:
                raise AssertionError("pandapower unexpectedly loaded")
        assert finder.calls == 2
    """)
    result = subprocess.run([sys.executable, "-c", script, mode], capture_output=True, text=True, timeout=25)
    assert result.returncode == 0, result.stderr
