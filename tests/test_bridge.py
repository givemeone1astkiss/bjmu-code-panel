"""Replay terminal responses without a WSL installation, BHC, or network access."""

import base64
import importlib.util
import io
import json
import sys
import unittest
import zlib
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / "src/bjmu_code_panel/probes/bridge.py"


def result(data):
    payload = base64.b64encode(zlib.compress(json.dumps(data).encode()))
    return b"CPRESULT" + payload + b"CPEND\r\n"


class BridgeTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("bridge", SOURCE)
        self.bridge = importlib.util.module_from_spec(spec)
        unix = {name: Mock() for name in ("fcntl", "pty", "termios")}
        with patch.dict(sys.modules, unix):
            spec.loader.exec_module(self.bridge)
        self.bridge.fd = 17
        self.bridge.os = Mock()
        self.bridge.time = Mock()
        self.bridge.time.monotonic.return_value = 0
        self.bridge.watch_parent = Mock(return_value=[self.bridge.fd])

    def replay(self, *chunks):
        stream = iter(chunks)

        def read(*_):
            try:
                return next(stream)
            except StopIteration:
                self.bridge.time.monotonic.return_value = 100
                return b"unmatched terminal text"

        self.bridge.time.monotonic.return_value = 0
        self.bridge.os.read.side_effect = read

    def error(self, action, **detail):
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit) as exit:
            action()
        self.assertEqual(exit.exception.code, 1)
        # A strict equality check also guards against forwarding raw terminal text.
        self.assertEqual(json.loads(output.getvalue()), detail)

    def test_switch_timeouts_identify_source_and_target(self):
        transcript = [
            "按下 ENTER".encode(),
            "3. login02\n请选择目标资产".encode(),
            b"example@login02:~$ ",
        ]
        for i, (stage, seconds) in enumerate(
            [("exit_prompt", 20), ("asset_menu", 24), ("switch", 30), ("shell_ready", 10)]
        ):
            with self.subTest(stage=stage):
                self.replay(*transcript[:i])
                self.error(
                    lambda: self.bridge.switch("login01", "login02"),
                    error="shell_timeout",
                    stage=stage,
                    node="login02" if i else "login01",
                    timeout_s=seconds,
                )

    def test_probe_consumes_each_exit_marker_even_across_split_reads(self):
        job = {"nodes": [{"name": "demo"}], "jobs": {}}
        login = {"login": {"name": "login01"}}
        self.replay(result(job), b"CPPROBE", b"DONE:0!", result(login) + b"CPPROBEDONE:0!")
        self.assertEqual(self.bridge.probe("", "login01", slurm=True), job)
        self.assertEqual(self.bridge.probe("", "login01"), login)

    def test_finished_probe_failure_is_distinct_from_a_timeout(self):
        for chunk in [
            b"Traceback: private details\r\nCPPROBEDONE:1!",
            b"CPPROBEDONE:0!",
            result({}) + b"CPPROBEDONE:0!",
        ]:
            self.replay(chunk)
            self.error(
                lambda: self.bridge.probe("", "login03"),
                error="probe_failed",
                stage="login_probe",
                node="login03",
            )
        self.replay()
        self.error(
            lambda: self.bridge.probe("", "login01", slurm=True),
            error="shell_timeout",
            stage="slurm_probe",
            node="login01",
            timeout_s=50,
        )

    def test_channel_closure_and_cancellation(self):
        self.replay(b"")
        self.error(
            lambda: self.bridge.enter("login01", initial=True),
            error="channel",
            stage="login",
            node="login01",
        )
        self.bridge.watch_parent.side_effect = SystemExit(0)
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit) as exit:
            self.bridge.probe("", "login01")
        self.assertEqual(exit.exception.code, 0)
        self.assertEqual(output.getvalue(), "")
        self.bridge.os.write.assert_not_called()
