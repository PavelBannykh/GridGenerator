import random

import pytest
from conftest import make_bus

from GridGenerator.grid_profile import VoltageLevelConfig
from GridGenerator.model import BusType, Route
from GridGenerator.parameters import assign_generation, assign_loads, create_line_from_edge


def test_empty_lists_accept_enabled_loads_and_generation_without_draws():
    config = VoltageLevelConfig(110, load_fraction=1.0, load_p_mw=(4.0, 4.0), gen_fraction=1.0, gen_p_mw=(20.0, 20.0))
    random_source = random.Random(42)
    state = random_source.getstate()

    assert assign_loads([], config, rng=random_source) is None
    assert assign_generation([], config, rng=random_source) is None
    assert random_source.getstate() == state


def test_zero_power_ranges_do_not_mutate_existing_bus_or_rng():
    config = VoltageLevelConfig(110, load_fraction=1.0, load_p_mw=(0.0, 0.0), gen_fraction=1.0, gen_p_mw=(0.0, 0.0))
    bus = make_bus(1, 110, BusType.PQ, p_load=2.0, q_load=1.0)
    random_source = random.Random(42)
    state = random_source.getstate()

    assign_loads([bus], config, rng=random_source)
    assign_generation([bus], config, rng=random_source)

    assert (bus.type, bus.p_load, bus.q_load, bus.p_gen, bus.v_inst) == (BusType.PQ, 2.0, 1.0, 0.0, 110)
    assert random_source.getstate() == state


def test_fixed_electrical_ranges_produce_exact_line_and_bus_parameters():
    config = VoltageLevelConfig(
        110,
        load_fraction=1.0,
        load_p_mw=(4.0, 4.0),
        load_cos_phi=(0.8, 0.8),
        gen_fraction=1.0,
        gen_p_mw=(20.0, 20.0),
        gen_v_set_pu=(1.02, 1.02),
        gen_q_limits_pu=(-0.2, 0.3),
        line_r0=(0.15, 0.15),
        line_x0=(0.3, 0.3),
        line_b0=(-2e-6, -2e-6),
    )
    source = make_bus(1, 110, BusType.VD)
    route = Route(5, 1, 2, ((0.0, 0.0), (6.0, 8.0)))

    for seed in (0, 42):
        random_source = random.Random(seed)
        bus = make_bus(2, 110, BusType.PQ)
        assign_loads([source, bus], config, rng=random_source)
        assign_generation([source, bus], config, rng=random_source)
        line = create_line_from_edge(source, bus, config, rng=random_source, route=route)
        assert (source.type, source.p_load, source.q_load) == (BusType.VD, 0, 0)
        assert bus.type == BusType.PV
        assert (bus.p_load, bus.q_load, bus.p_gen, bus.v_inst, bus.q_min, bus.q_max) == pytest.approx(
            (4.0, 3.0, 20.0, 112.2, -4.0, 6.0)
        )
        assert (line.length_km, line.r, line.x, line.b, line.g, line.kt) == pytest.approx(
            (10.0, 1.5, 3.0, -2e-5, 0.0, 1.0)
        )
