import pandapower as pp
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
from GridGenerator.pandapower_converter import grid_to_pandapower


def no_load_profile(voltages, transformers):
    return GridProfile(
        voltage_levels=[
            VoltageLevelConfig(
                voltage_kv=voltage,
                line_b0=(0.0, 0.0),
                load_fraction=0.0,
                gen_fraction=0.0,
            )
            for voltage in voltages
        ],
        transformers=transformers,
        slack_voltage_kv=voltages[0],
    )


def voltage_pair(line):
    return line.start_bus.u_nom, line.end_bus.u_nom


def test_explicit_transformer_pairs_and_nominal_ratio_at_no_load():
    profile = no_load_profile(
        (750.0, 500.0, 330.0),
        [
            TransformerConfig(500.0, 330.0, r_ohm=(3.0, 3.0), x_ohm=(18.0, 18.0)),
            TransformerConfig(750.0, 330.0, r_ohm=(2.0, 2.0), x_ohm=(15.0, 15.0)),
        ],
    )
    grid = generate_grid(12, profile, seed=42)
    transformers = [line for line in grid.line_list if line.is_transformer]
    assert list(dict.fromkeys(map(voltage_pair, transformers))) == [(750.0, 330.0), (500.0, 330.0)]
    assert {(line.start_bus.u_nom, line.r, line.x) for line in transformers} == {
        (750.0, 2.0, 15.0),
        (500.0, 3.0, 18.0),
    }
    high_voltage_transformers = [line for line in transformers if line.start_bus.u_nom == 750.0]
    for line in high_voltage_transformers:
        assert line.kt == pytest.approx(330 / 750, rel=0, abs=1e-12)

    net, mapping = grid_to_pandapower(grid)
    assert net.load.empty and net.gen.empty and net.sgen.empty and net.shunt.empty
    assert net.line.c_nf_per_km.eq(0.0).all()
    pp.runpp(net, max_iteration=100, tolerance_mva=1e-10, numba=False)
    assert net.converged
    assert net.res_bus.vm_pu.tolist() == pytest.approx([1.0] * len(net.bus), rel=0, abs=1e-9)
    assert net.res_ext_grid[["p_mw", "q_mvar"]].iloc[0].tolist() == pytest.approx([0.0, 0.0], abs=1e-6)
    for line in high_voltage_transformers:
        start, end = voltage_pair(line)
        voltage_start = net.res_bus.at[mapping.bus_to_pp[line.start_bus], "vm_pu"] * start
        voltage_end = net.res_bus.at[mapping.bus_to_pp[line.end_bus], "vm_pu"] * end
        assert voltage_end / voltage_start == pytest.approx(330 / 750, rel=0, abs=1e-9)


@pytest.mark.parametrize(
    "voltages, pairs, isolated_levels",
    [
        ((750.0, 500.0, 330.0), [(750.0, 330.0)], "500 kV"),
        ((110.0, 10.0), [], "110 kV, 10 kV"),
    ],
)
def test_absent_transformer_pairs_report_every_isolated_voltage_level(voltages, pairs, isolated_levels):
    profile = no_load_profile(voltages, [TransformerConfig(*pair) for pair in pairs])

    with pytest.raises(ProfileValidationError) as exc:
        generate_grid(profile.min_bus_count, profile, seed=42)

    assert dict(exc.value.errors)["transformers"] == f"Isolated voltage levels: {isolated_levels}."


def test_duplicate_and_unknown_transformer_voltage_pairs_are_rejected_together():
    profile = no_load_profile(
        (750.0, 500.0, 330.0),
        [
            TransformerConfig(750.0, 330.0),
            TransformerConfig(750.0, 330.0),
            TransformerConfig(500.0, 330.0),
            TransformerConfig(800.0, 220.0),
        ],
    )

    with pytest.raises(ProfileValidationError) as exc:
        generate_grid(profile.min_bus_count, profile, seed=42)

    errors = dict(exc.value.errors)
    assert set(errors) == {"transformers[1]", "transformers[3].from_kv", "transformers[3].to_kv"}


def test_transformer_pairs_must_connect_all_components_even_without_isolated_levels():
    profile = no_load_profile(
        (750.0, 500.0, 330.0, 110.0),
        [TransformerConfig(750.0, 500.0), TransformerConfig(330.0, 110.0)],
    )

    with pytest.raises(ProfileValidationError) as exc:
        generate_grid(profile.min_bus_count, profile, seed=42)

    assert "750/500 | 330/110" in dict(exc.value.errors)["transformers"]


@pytest.mark.parametrize("name", sorted(PROFILE_CATALOG))
def test_catalogue_transformers_use_nominal_voltage_ratio(name):
    profile = get_profile(name)
    grid = generate_grid(24, profile, seed=42)
    transformers = [line for line in grid.line_list if line.is_transformer]

    assert set(map(voltage_pair, transformers)) == {(cfg.from_kv, cfg.to_kv) for cfg in profile.transformers}
    for line in transformers:
        start, end = voltage_pair(line)
        assert line.kt == pytest.approx(end / start, rel=0, abs=1e-12)
