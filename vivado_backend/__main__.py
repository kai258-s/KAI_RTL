"""Command line entrypoint for the Vivado backend."""

from .runner import main


if __name__ == "__main__":
    raise SystemExit(main())
