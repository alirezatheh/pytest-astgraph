"""Entry point for `python -m pytest_astgraph`."""

import sys

from pytest_astgraph.presentation.cli import main

if __name__ == "__main__":
    sys.exit(main())
