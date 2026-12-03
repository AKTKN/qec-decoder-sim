#!/usr/bin/env python3
"""Audit the fixed superdense_memory_z run and render its rsmf figure."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__:
    from ..code_family.analyze import main
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from code_family.analyze import main


if __name__ == "__main__":
    raise SystemExit(main("color"))
