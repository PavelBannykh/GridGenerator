"""Generate a grid, convert it to pandapower, and solve its AC power flow."""

import argparse
import math

import pandapower as pp

from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from GridGenerator.pandapower_converter import grid_to_pandapower


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=sorted(PROFILE_CATALOG), default="simple_110")
    parser.add_argument("--buses", type=int, default=24)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--power-scale", type=float, default=1.0,
                        help="Explicit multiplier for load and generation ranges (default: 1)")
    args = parser.parse_args()
    if not math.isfinite(args.power_scale) or args.power_scale <= 0:
        parser.error("--power-scale must be finite and positive")

    profile = get_profile(args.profile)
    for level in profile.voltage_levels:
        level.load_p_mw = tuple(value * args.power_scale for value in level.load_p_mw)
        level.gen_p_mw = tuple(value * args.power_scale for value in level.gen_p_mw)
    grid = generate_grid(args.buses, profile, seed=args.seed)
    net, _ = grid_to_pandapower(grid)
    try:
        pp.runpp(net, max_iteration=100, tolerance_mva=1e-8, numba=False)
    except pp.LoadflowNotConverged:
        parser.exit(1, "Power flow did not converge. Random profiles do not guarantee a solvable "
                       "operating point; adjust the profile or explicitly use --power-scale 0.1.\n")
    print(f"Profile: {args.profile}, seed: {args.seed}, power scale: {args.power_scale:g}")
    print(f"Buses: {len(net.bus)}, lines: {len(net.line)}, transformers: {len(net.trafo)}")
    print(f"Converged: {net.converged}")
    print(f"Voltage range: {net.res_bus.vm_pu.min():.6f} .. {net.res_bus.vm_pu.max():.6f} pu")
    print(f"Active branch losses: {net.res_line.pl_mw.sum() + net.res_trafo.pl_mw.sum():.6f} MW")


if __name__ == "__main__":
    main()
