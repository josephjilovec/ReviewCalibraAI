#!/usr/bin/env python
"""Backward-compatible source checkout entry point."""
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from reviewcalibraai.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
