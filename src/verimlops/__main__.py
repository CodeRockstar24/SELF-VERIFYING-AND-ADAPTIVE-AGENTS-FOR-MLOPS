"""Entry point for local development diagnostics."""

import argparse

from verimlops import __version__
from verimlops.diagnostics import run_doctor


def main() -> int:
    parser = argparse.ArgumentParser(description="VeriMLOps Member 1 development tools")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "command", choices=["doctor"], help="Check the local setup; no network calls"
    )
    args = parser.parse_args()
    if args.command == "doctor":
        return run_doctor()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
