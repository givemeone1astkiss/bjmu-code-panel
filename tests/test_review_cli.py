"""Review scheduling via the real CLI, without a service, Codex call or live archive."""

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PANEL = Path(__file__).resolve().parents[1] / "panel.py"
THREAD = "01900000-0000-7000-8000-000000000001"
OTHER = "01900000-0000-7000-8000-000000000002"


class ReviewCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = dict(
            os.environ,
            CODING_PANEL_HOME=tmp.name,
            CODEX_HOME=str(self.home / ".codex"),
            PYTHONUTF8="1",
        )
        for key in ("CODING_PANEL_DATA", "CODING_PANEL_PROJECT", "CODEX_THREAD_ID"):
            self.env.pop(key, None)
        self.now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

    def at(self, seconds):
        return (self.now + dt.timedelta(seconds=seconds)).isoformat()

    def agent(self, *args, thread=THREAD, success=True):
        env = self.env.copy()
        if thread:
            env["CODEX_THREAD_ID"] = thread
        result = subprocess.run(
            [sys.executable, "-B", str(PANEL), "agent", *args],
            cwd=self.home,
            env=env,
            capture_output=True,
            encoding="utf8",
            timeout=20,
        )
        if not success:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertNotIn("Traceback", result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def task(self, *args, uid="trial", action="register", thread=THREAD):
        return self.agent(
            action,
            "--project",
            "Test Study",
            "--id",
            uid,
            "--name",
            "Evaluation",
            "--description",
            "Check the outputs",
            "--type",
            "CPU",
            *args,
            thread=thread,
        )

    def status(self, uid="trial"):
        return self.agent("review", "status", uid)

    def check_due(self, timestamp):
        timer = self.status()
        self.assertEqual(timer["status"], "scheduled")
        self.assertEqual(timer["thread_id"], THREAD)
        self.assertAlmostEqual(timer["due_at"], timestamp, delta=1)

    def test_follow_start_finish_and_heartbeat_changes(self):
        queued = self.task("--status", "queued", "--etd", self.at(120))
        self.check_due(queued["etd_at"])
        running = self.agent(
            "update",
            "trial",
            "--status",
            "running",
            "--started",
            self.at(-1),
            "--eta",
            self.at(240),
        )
        self.check_due(running["eta_at"])
        revised = self.agent("heartbeat", "trial", "--remaining-s", "90")
        self.check_due(revised["eta_at"])

    def test_pause_then_schedule_without_changing_eta(self):
        original = self.task("--eta", self.at(300))
        self.agent("review", "pause", "trial")
        self.assertEqual(self.status()["status"], "paused")
        self.agent("review", "schedule", "trial", "--at", self.at(90))
        self.check_due(self.now.timestamp() + 90)
        self.assertEqual(self.agent("show", "trial")["eta_at"], original["eta_at"])

    def test_wrong_thread_cannot_control_review(self):
        task = self.task("--eta", self.at(300))
        for action in ("pause", "schedule"):
            self.agent("review", action, "trial", thread=OTHER, success=False)
        self.check_due(task["eta_at"])
        self.agent("update", "trial", "--status", "done", "--note", "Verified all shards")
        self.agent("review", "complete", "trial", thread=OTHER, success=False)
        self.agent("review", "complete", "trial")
        self.assertEqual(self.status()["status"], "completed")

    def test_process_exit_is_not_acceptance(self):
        self.task("--", sys.executable, "-B", "-c", "pass", action="run")
        self.assertEqual(self.agent("show", "trial")["status"], "done")
        pending = self.status()
        self.assertEqual(pending["thread_id"], THREAD)
        self.assertNotIn(pending["status"], ("unmanaged", "completed"))
        self.agent("review", "complete", "trial", success=False)
        self.agent("update", "trial", "--note", "Verified output count and checksums")
        self.agent("review", "complete", "trial")
        self.assertEqual(self.status()["status"], "completed")

    def test_opt_out_and_missing_thread_do_not_schedule(self):
        self.task("--no-review", "--eta", self.at(90))
        self.task("--eta", self.at(90), uid="manual", thread=None)
        self.task(
            "--no-review", "--", sys.executable, "-B", "-c", "pass", action="run", uid="local"
        )
        for uid in ("trial", "manual", "local"):
            self.assertEqual(self.status(uid)["status"], "unmanaged")

    def test_existing_external_timer_is_not_replaced(self):
        task = self.task("--eta", self.at(240), thread=None)
        path = Path(task["archive"]) / "timer.json"
        old = b'{"timers":{"finish":{"automation_id":"Automation_old","status":"active"}}}\n'
        path.write_bytes(old)
        self.agent("update", "trial", "--eta", self.at(120))
        self.status()
        self.assertEqual(path.read_bytes(), old)


if __name__ == "__main__":
    unittest.main()
