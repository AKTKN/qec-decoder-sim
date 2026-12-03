#!/usr/bin/env python3
"""Analyze the fixed-budget Relay BB144 memory reproduction."""

import sys
from pathlib import Path

if __package__:
    from ..common.analyze import main
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from reproduction.common.analyze import main


if __name__ == "__main__":
    raise SystemExit(main("bb_code"))
