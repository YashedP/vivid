"""vivid: one consistent, vibrant look for all your photos."""

__version__ = "0.4.0"


def main() -> None:
    import sys

    from .cli import main as cli_main

    sys.exit(cli_main())
