"""Run from a checkout without installing the package."""

import os
import sys
from pathlib import Path


def run():
    root = Path(__file__).resolve().parent
    os.environ.setdefault("CODING_PANEL_HOME", str(root))
    sys.path.insert(0, str(root / "src"))
    from bjmu_code_panel.cli import main

    return main()


if __name__ == "__main__":
    sys.exit(run())
