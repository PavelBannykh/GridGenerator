import math
from itertools import pairwise

import pytest

from GridGenerator import (
    PROFILE_CATALOG,
    GridProfile,
    TransformerConfig,
    VoltageLevelConfig,
    generate_grid,
    get_profile,
)
from GridGenerator.grid_profile import ProfileValidationError


@pytest.mark.parametrize("name", sorted(PROFILE_CATALOG))
def test_catalog_accepts_exactly_its_minimum_bus_count(name):
    profile = get_profile(name)
    minimum = profile.min_bus_count

    assert profile.validate(bus_count=minimum, seed=42) is None
    grid = generate_grid(minimum, profile, seed=42)
    assert len(grid.bus_list) == minimum

    with pytest.raises(ProfileValidationError) as exc:
        generate_grid(minimum - 1, profile, seed=42)
    assert set(dict(exc.value.errors)) == {"bus_count"}


@pytest.mark.parametrize("bus_count", [True, False, None, 24.0, "24", math.nan, math.inf])
def test_generate_rejects_non_integer_bus_count(bus_count):
    with pytest.raises(ProfileValidationError) as exc:
        generate_grid(bus_count, get_profile("M4"))
    assert set(dict(exc.value.errors)) == {"bus_count"}


@pytest.mark.parametrize("seed", [True, False, 42.0, "42", b"42", math.nan, math.inf])
def test_validate_rejects_invalid_seed(seed):
    with pytest.raises(ProfileValidationError) as exc:
        get_profile("M4").validate(seed=seed)
    assert set(dict(exc.value.errors)) == {"seed"}


@pytest.mark.parametrize("seed", [-101, 0, 42, None])
def test_validate_accepts_static_profile_checks_and_signed_integer_seeds(seed):
    assert get_profile("M4").validate(seed=seed) is None


def test_generation_aggregates_profile_and_call_errors():
    profile = get_profile("M4")
    first, second, _ = profile.voltage_levels
    first.bus_fraction = True
    first.line_r0 = (0, 1)
    first.line_length_km = (2, 1)
    first.load_cos_phi = (0.3, 1.1)
    first.gen_q_limits_pu = (math.nan, 2)
    second.voltage_kv = first.voltage_kv
    profile.slack_voltage_kv = 749.9
    transformer = profile.transformers[0]
    transformer.fraction = math.inf
    transformer.count_per_node = 0
    transformer.parallel_count = True

    with pytest.raises(ProfileValidationError) as exc:
        generate_grid(None, profile, seed="seed")

    assert set(dict(exc.value.errors)) == {
        "voltage_levels[0].bus_fraction",
        "voltage_levels[0].line_r0",
        "voltage_levels[0].line_length_km",
        "voltage_levels[0].load_cos_phi",
        "voltage_levels[0].gen_q_limits_pu",
        "voltage_levels[1].voltage_kv",
        "slack_voltage_kv",
        "transformers[0].fraction",
        "transformers[0].count_per_node",
        "transformers[0].parallel_count",
        "bus_count",
        "seed",
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("voltage_kv", -1),
        ("voltage_kv", 10**500),
        ("bus_fraction", -0.1),
        ("bus_fraction", 1.1),
        ("ring_density", math.nan),
        ("parallel_line_fraction", -0.1),
        ("load_fraction", 1.1),
        ("gen_fraction", "0.5"),
        ("line_r0", (-1, 1)),
        ("line_x0", (2, 1)),
        ("line_b0", (0,)),
        ("line_length_km", (0, 1)),
        ("load_p_mw", (False, 1)),
        ("load_cos_phi", (0, 1)),
        ("gen_p_mw", (-1, 1)),
        ("gen_v_set_pu", (0, 1)),
        ("gen_q_limits_pu", (0, "1")),
    ],
)
def test_validate_checks_voltage_level_fields(field, value):
    profile = get_profile("M4")
    setattr(profile.voltage_levels[1], field, value)

    with pytest.raises(ProfileValidationError) as exc:
        profile.validate()

    assert set(dict(exc.value.errors)) == {f"voltage_levels[1].{field}"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("from_kv", 0),
        ("to_kv", None),
        ("r_ohm", (-0.1, 1)),
        ("x_ohm", (0, math.inf)),
        ("fraction", -0.1),
        ("fraction", 1.1),
        ("count_per_node", 1.0),
        ("parallel_count", -1),
    ],
)
def test_validate_checks_transformer_fields(field, value):
    profile = get_profile("M4")
    setattr(profile.transformers[0], field, value)

    with pytest.raises(ProfileValidationError) as exc:
        profile.validate()

    assert set(dict(exc.value.errors)) == {f"transformers[0].{field}"}


def test_validate_requires_positive_total_bus_fraction():
    profile = get_profile("M4")
    for level in profile.voltage_levels:
        level.bus_fraction = 0

    with pytest.raises(ProfileValidationError, match="sum of bus_fraction"):
        generate_grid(24, profile)


def test_generate_normalizes_non_unit_total_bus_fraction():
    profile = GridProfile(
        voltage_levels=[
            VoltageLevelConfig(110, bus_fraction=0.5),
            VoltageLevelConfig(10, bus_fraction=0.25),
        ],
        transformers=[TransformerConfig(110, 10)],
    )
    grid = generate_grid(16, profile, seed=42)

    assert sum(bus.u_nom == 110 for bus in grid.bus_list) == 10
    assert sum(bus.u_nom == 10 for bus in grid.bus_list) == 6


def test_distributing_rounded_counts_preserves_minimum_per_level():
    voltages = list(range(110, 10, -10))
    profile = GridProfile(
        voltage_levels=[VoltageLevelConfig(voltage, bus_fraction=0.1) for voltage in voltages],
        transformers=[TransformerConfig(hv, lv) for hv, lv in pairwise(voltages)],
    )
    grid = generate_grid(profile.min_bus_count + 6, profile, seed=42)

    assert len(grid.bus_list) == profile.min_bus_count + 6
    assert all(sum(bus.u_nom == voltage for bus in grid.bus_list) >= 2 for voltage in voltages)


def test_validate_reports_bad_collections_and_entries():
    profile = get_profile("M4")
    profile.voltage_levels.append(object())
    profile.transformers = None
    profile.slack_v_set_pu = math.inf
    with pytest.raises(ProfileValidationError) as exc:
        profile.validate()
    assert set(dict(exc.value.errors)) == {
        "voltage_levels[3]",
        "transformers",
        "slack_v_set_pu",
    }


def test_validate_reports_unrecognized_slack_voltage():
    profile = get_profile("M4")
    profile.slack_voltage_kv = 500.01
    with pytest.raises(ProfileValidationError) as exc:
        generate_grid(24, profile)
    assert set(dict(exc.value.errors)) == {"slack_voltage_kv"}
