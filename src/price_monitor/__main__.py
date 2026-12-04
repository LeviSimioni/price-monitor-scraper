"""Module entry point enabling `python -m price_monitor`."""

import sys

from price_monitor.cli import main

if __name__ == "__main__":
    sys.exit(main())
