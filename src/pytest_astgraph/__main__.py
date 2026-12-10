"""Entry point for `python -m pytest_astgraph`."""

from __future__ import annotations

import sys

from pytest_astgraph.cli import main

if __name__ == "__main__":
    sys.exit(main())
