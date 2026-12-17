"""Entry point: ``uv run torque`` or ``python -m torque``."""

import argparse
import logging

from torque.app import App


def main() -> None:
    parser = argparse.ArgumentParser(prog="torque", description="Build a vehicle, then drive it.")
    parser.add_argument(
        "--software",
        action="store_true",
        help="draw without the GPU (slower; for old drivers, remote desktops or VMs)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    App(software=args.software).run()


if __name__ == "__main__":
    main()
