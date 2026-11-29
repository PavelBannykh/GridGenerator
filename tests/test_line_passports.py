from collections import Counter

import pytest

from GridGenerator import GridProfile, Topology, VoltageLevelConfig, generate_grid
from GridGenerator.model import LinePassport


def test_each_generated_circuit_uses_one_complete_passport_and_its_route_length():
    passports = (
        LinePassport("A", "single", 1, 0.18, 0.41, -2e-6, 0.5),
        LinePassport("B", "bundle", 2, 0.06, 0.31, -4e-6, 1.1),
    )
    profile = GridProfile(
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=110,
                topology=Topology.RING,
                parallel_line_fraction=1.0,
                line_passports=passports,
            )
        ]
    )
    grid = generate_grid(6, profile, seed=42)

    assert set(line.passport for line in grid.line_list) == set(passports)
    assert set(Counter(line.route_id for line in grid.line_list).values()) == {2}
    assert len({line.circuit_id for line in grid.line_list}) == 12
    for line in grid.line_list:
        passport = line.passport
        assert line.length_km == grid.routes[line.route_id].length_km
        assert line.ampacity_ka == passport.ampacity_ka
        assert (line.r, line.x, line.b) == pytest.approx(
            (
                passport.r0_ohm_per_km * line.length_km,
                passport.x0_ohm_per_km * line.length_km,
                passport.b0_siemens_per_km * line.length_km,
            )
        )
