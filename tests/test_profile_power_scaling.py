import math

import pytest
from conftest import snapshot

from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile


@pytest.mark.parametrize("name", sorted(PROFILE_CATALOG))
def test_unit_power_scale_preserves_control_grid(name):
    profile = get_profile(name)
    original = snapshot(generate_grid(24, profile, seed=42))

    scaled = profile.scaled_powers(1)
    assert snapshot(generate_grid(24, scaled, seed=42)) == original


def test_scaled_powers_copies_profile_and_only_scales_active_power_ranges():
    profile = get_profile("M4")

    scaled = profile.scaled_powers(0.25)

    assert scaled is not profile
    assert scaled.transformers == profile.transformers
    for old, new in zip(profile.voltage_levels, scaled.voltage_levels, strict=True):
        assert new.load_p_mw == pytest.approx(tuple(value * 0.25 for value in old.load_p_mw))
        assert new.gen_p_mw == pytest.approx(tuple(value * 0.25 for value in old.gen_p_mw))
        assert new.load_cos_phi == old.load_cos_phi
        assert new.gen_q_limits_pu == old.gen_q_limits_pu
    assert scaled.slack_v_set_pu == profile.slack_v_set_pu
    assert profile == get_profile("M4")


def test_scaled_powers_copy_owns_nested_configuration():
    profile = get_profile("M4")
    profile.voltage_levels[0].line_r0 = list(profile.voltage_levels[0].line_r0)
    profile.transformers[0].r_ohm = list(profile.transformers[0].r_ohm)

    first = profile.scaled_powers(1)
    second = profile.scaled_powers(1)
    first.voltage_levels[0].line_r0[0] = 234
    first.transformers[0].r_ohm[0] = 234
    first.voltage_levels.pop()
    first.transformers.pop()

    assert profile == second
    assert len(first.voltage_levels) < len(profile.voltage_levels)
    assert len(first.transformers) < len(profile.transformers)


def test_zero_power_scale_creates_a_grid_without_load_or_generation():
    profile = get_profile("M4").scaled_powers(0)
    grid = generate_grid(24, profile, seed=42)

    assert all(bus.p_load == bus.p_gen == 0 for bus in grid.bus_list)


@pytest.mark.parametrize("factor", [-1, math.nan, math.inf, -math.inf, True, None, "0.25", 10**500])
def test_scaled_powers_rejects_invalid_factor(factor):
    with pytest.raises(ValueError, match="Power scale factor"):
        get_profile("M4").scaled_powers(factor)


def test_scaled_powers_rejects_non_finite_scaled_ranges():
    with pytest.raises(ValueError, match="Scaled active power"):
        get_profile("M4").scaled_powers(1e308)
