from argparse import ArgumentParser

from app.core.errors import ModuleNotImplemented


def pending_cli(feature: str) -> None:
    parser = ArgumentParser(description=f"{feature}: assigned to Dilukshi; not implemented.")
    parser.add_argument("--mode", choices=["stub", "live"], default="stub")
    parser.add_argument(
        "--systems", nargs="+", choices=["multi", "single"], default=["multi", "single"]
    )
    parser.parse_args()
    parser.exit(2, f"{ModuleNotImplemented('Dilukshi', feature).message}\n")
