"""Launcher: double-click to open DeskSpan from source (no console window)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from deskspan.__main__ import main  # noqa: E402

sys.exit(main())
