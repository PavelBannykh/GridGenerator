"""Generate an electrical grid and save its topology as a PNG image."""

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt

from GridGenerator import PROFILE_CATALOG, generate_grid, get_profile
from GridVisualization import draw_grid


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=sorted(PROFILE_CATALOG), default="M1")
    parser.add_argument("--buses", type=int, default=24)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=Path("grid.png"))
    args = parser.parse_args()

    grid = generate_grid(args.buses, get_profile(args.profile), seed=args.seed)
    fig, _ = draw_grid(grid, title=f"{args.profile}: {len(grid.bus_list)} buses")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=150)
    plt.close(fig)
    print(f"Buses: {len(grid.bus_list)}, branches: {len(grid.line_list)}")
    print(f"Saved: {args.output.resolve()}")


if __name__ == "__main__":
    main()
