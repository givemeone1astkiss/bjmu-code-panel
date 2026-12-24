"""Exercise cluster configuration changes without starting WSL or touching real jobs."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src"


class ClusterSwitchTests(unittest.TestCase):
    def test_disabled_start_and_shutdown_during_a_request(self):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, PYTHONPATH=str(SOURCE), CODING_PANEL_HOME=home)
            env.pop("CODING_PANEL_DATA", None)
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    """
import json
import threading
from unittest.mock import patch
from bjmu_code_panel import collect

def configure(enabled):
    files = collect.FILES
    files.path.write_text(json.dumps({'bjmu': {'enabled': enabled}}), encoding='utf-8')
    files.refresh()
    routes, display, warning = files.current
    assert not warning
    assert list(collect.targets(routes, display)) == (['bjmu', 'local'] if enabled else ['local'])

cache = collect.RES / 'bjmu.json'
collect.atomic(cache, {'previous': True})
with patch.object(collect.subprocess, 'Popen') as launch:
    configure(False)
    collect.worker('bjmu', threading.Event())
    launch.assert_not_called()

    # A pending read must not keep the BHC session alive until the normal 110s deadline.
    pending, closed = threading.Event(), threading.Event()
    def wait_for_close():
        pending.set()
        closed.wait(5)
        return b''
    proc = launch.return_value
    proc.stdout.readline.side_effect = wait_for_close
    proc.stdin.close.side_effect = closed.set
    configure(True)
    cancel = threading.Event()
    thread = threading.Thread(target=collect.worker, args=('bjmu', cancel), daemon=True)
    thread.start()
    assert pending.wait(2)
    configure(False)
    cancel.set()
    thread.join(2)
    assert not thread.is_alive() and closed.is_set()
    assert collect.read(cache) == {'previous': True}

    configure(True)
    proc.stdout.readline.side_effect = None
    proc.stdout.readline.return_value = b'{"jobs": {}}'
    channel = collect.bjmu.Channel()
    assert channel.sample([]) == {'jobs': {}}
    channel.close()
    assert launch.call_count == 2
""",
                ],
                cwd=home,
                env=env,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
