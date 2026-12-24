"""Exercise the real worker loop with a deterministic clock and no external probes."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

SOURCE = Path(__file__).resolve().parents[1] / "src"
CLOCK = """
from bjmu_code_panel import collect

class Clock:
    now = 0
    stopped = False
    def monotonic(self):
        return self.now
    def time(self):
        return 1_000_000 + self.now
    def wait(self, seconds):
        assert seconds > 0
        self.now += seconds
    def is_set(self):
        return self.stopped

def run(host, *durations):
    clock = collect.time = Clock()
    starts = []
    def probe(*args):
        starts.append(clock.now)
        if len(starts) > len(durations):
            clock.stopped = True
            return
        duration = durations[len(starts)-1]
        clock.wait(abs(duration))
        if duration < 0:
            raise collect.Unavailable("Probe failed")
        return {}
    collect.sample = probe
    collect.login_status = lambda *args: clock.wait(8)
    collect.worker(host, clock)
    return starts
"""


class CadenceTests(unittest.TestCase):
    def check(self, code):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, PYTHONPATH=str(SOURCE), CODING_PANEL_HOME=home)
            env.pop("CODING_PANEL_DATA", None)
            result = subprocess.run(
                [sys.executable, "-B", "-c", CLOCK + dedent(code)],
                cwd=home,
                env=env,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_intervals_include_probe_and_login_costs(self):
        self.check("""
            assert run('local', 0.8, 1.5) == [0, 5, 10]
            assert run('server', 2, 7) == [0, 20, 40]
            assert run('bjmu', 9, 21) == [0, 60, 120]
            starts = run('local', 12, 1)
            assert starts[1] > 12 and starts[2] == starts[1] + 5
            collect.interval = lambda host: 20 if collect.time.now < 3 else 6
            assert run('server', 1, 2) == [0, 6, 12]
        """)

    def test_failures_back_off_from_finish_until_a_success(self):
        self.check("""
            assert run('server', -3, -5, 7, -2) == [0, 23, 68, 88, 110]
            assert run('bjmu', -9) == [0, 309]
            collect.interval = lambda host: 900
            assert run('server', -1) == [0, 901]
        """)

    def test_slow_login_scan_resumes_after_primary_poll(self):
        self.check("""
            clock = collect.time = Clock()
            channel = collect.Slurm()
            nodes = ['login01','login02','login03','login04']
            channel.options = dict(loginNodes=nodes, loginScanSeconds=300)
            seen = []
            def probe(node):
                seen.append(node)
                clock.wait(3 if node == nodes[0] else 20)
                return {'login': {'name': node}}
            channel.sample = probe
            data = {'logins': {}}
            def scan(start):
                clock.now = start + 10
                collect.login_status(collect.RES / "bjmu.json", channel, data, clock, start)
            scan(0)
            assert seen == nodes[:3]
            scan(60)
            assert seen == nodes[:3] + [nodes[0], nodes[3]]
            assert set(data["logins"]) == set(nodes)
            scan(120)
            assert seen[-2:] == [nodes[3], nodes[0]]
            scan(300)
            assert seen[-3:] == nodes[:3]
        """)
