"""Generate a grid, convert it to pandapower, and solve its AC power flow."""

import argparse
from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from GridGenerator.power_flow import PowerFlowError, PowerFlowSettings, solve_power_flow


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=sorted(PROFILE_CATALOG), default="simple_110")
    parser.add_argument("--buses", type=int, default=24)
    parser.add_argument("--seed", type=int, default=3)
    parser.add_argument("--power-scale", type=float, default=1.0,
                        help="Explicit multiplier for load and generation ranges (default: 1)")
    parser.add_argument("--load-scale", type=float, help="Override the demand multiplier")
    parser.add_argument("--generation-scale", type=float, help="Override the generation multiplier")
    parser.add_argument("--max-iterations", type=int, default=100)
    args = parser.parse_args()
    try:
        settings = PowerFlowSettings(
            power_scale=args.power_scale, load_scale=args.load_scale, generation_scale=args.generation_scale,
            max_iterations=args.max_iterations,
        )
        grid = generate_grid(args.buses, get_profile(args.profile), seed=args.seed)
    except ValueError as error:
        parser.error(str(error))

    try:
        result = solve_power_flow(grid, settings)
    except PowerFlowError as error:
        parser.exit(1, f"{error}\n")
    net = result.net
    print(f"Profile: {args.profile}, seed: {args.seed}")
    print(f"Demand multiplier: {settings.load_multiplier:g}, generation multiplier: {settings.generation_multiplier:g}")
    print(f"Buses: {len(net.bus)}, lines: {len(net.line)}, transformers: {len(net.trafo)}")
    print(f"Converged: {result.converged}, admissible: {result.admissible}")
    print(f"Voltage range: {net.res_bus.vm_pu.min():.6f} .. {net.res_bus.vm_pu.max():.6f} pu")
    print(f"Active balance residual: {result.power_balance.residual_mw:.6g} MW")
    for violation in result.violations:
        element = f"{violation.element_type} {violation.element_id}" if violation.element_id is not None else violation.element_type
        measured = f"{violation.value:g} {violation.unit}" if violation.value is not None else "unknown"
        limit = f" ({violation.bound} limit {violation.limit:g})" if violation.limit is not None else ""
        print(f"{violation.code}: {element}, {measured}{limit}")


if __name__ == "__main__":
    main()
