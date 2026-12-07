"""Allow `python -m ruaboard ...` execution."""

from ruaboard.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
