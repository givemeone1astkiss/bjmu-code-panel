"""Keep background processes attached to the same package and local workspace."""

import os
import sys

from .panel_paths import PACKAGE, ROOT


def child_command(*args):
    return [sys.executable, "-B", "-m", "bjmu_code_panel", *args]


def child_environment():
    env = os.environ.copy()
    env["CODING_PANEL_HOME"] = str(ROOT)
    paths = [str(PACKAGE.parent), env.get("PYTHONPATH")]
    env["PYTHONPATH"] = os.pathsep.join(p for p in paths if p)
    return env
