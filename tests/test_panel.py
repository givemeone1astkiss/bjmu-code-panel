"""Isolated acceptance tests. No WSL, remote login or existing config is required."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src"
TEMPLATE = SOURCE / "bjmu_code_panel/defaults/config.example.json"


class PanelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = dict(
            os.environ, CODING_PANEL_HOME=tmp.name, PYTHONPATH=str(SOURCE), PYTHONUTF8="1"
        )
        self.env.pop("CODING_PANEL_DATA", None)
        self.env.pop("CODING_PANEL_PROJECT", None)

    def invoke(self, *args, success=True):
        result = subprocess.run(
            [sys.executable, "-B", *args],
            cwd=self.home,
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=25,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def cli(self, *args, **kwargs):
        return self.invoke(str(ROOT / "panel.py"), *args, **kwargs)

    def agent(self, *args):
        return json.loads(self.cli("agent", *args).stdout)

    def test_init_never_overwrites_user_settings(self):
        self.cli("init")
        config = self.home / "config.json"
        self.assertEqual(config.read_bytes(), TEMPLATE.read_bytes())
        user_config = '# A local customization\n{"pageRefreshSeconds": 9}'
        config.write_text(user_config, encoding="utf8")
        self.cli("init")
        self.assertEqual(config.read_text(encoding="utf8"), user_config)
        config.write_text('{"port": false}', encoding="utf8")
        self.assertIn("port", self.cli("start", success=False).stderr)
        self.assertFalse((self.home / "data/service.json").exists())

    def test_only_bjmu_and_laptop_on_first_start(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
from bjmu_code_panel import server
from bjmu_code_panel.configuration import CONFIG, FILES
from bjmu_code_panel.build import render
doc=server.snapshot()
assert [row['host'] for row in doc['resources']] == ['bjmu', 'local']
assert not doc['tasks'] and not doc['projects'] and not doc['reports']
assert not FILES.current[0] and not FILES.current[1]['assets']
assert not doc['display']['servers'] and not doc['display']['taskNames']
assert CONFIG['port']==8765 and CONFIG['wsl']=='Ubuntu'
assert not doc['config_warning']
page=render(4321)
assert '127.0.0.1:4321' in page and 'data:font/woff2;base64,' in page
assert all(k not in page for k in ['<!--CSS-->','<!--LIVE-->','<!--PORT-->'])
""",
        )
        for cmd in ["list", "projects", "docs", "assets", "reports"]:
            self.assertEqual(self.agent(cmd), [])

    def test_slurm_updates_require_registration(self):
        self.cli("init")
        fake_queue = """from bjmu_code_panel import collect,records
sample=dict(state='RUNNING',elapsed=24,part='gpu',request='gpu:1',gpu_count=1,reason='')
rows={t['ref']:t for t in records.all_tasks()}
collect.reconcile_jobs({'100':sample,'200':sample},rows)
"""
        self.invoke("-c", fake_queue)
        self.assertEqual(self.agent("list"), [])
        job = [
            "register",
            "--project",
            "Test",
            "--name",
            "Run",
            "--description",
            "Verify bookkeeping.",
            "--platform",
            "bjmu",
            "--slurm",
            "--ref",
            "100",
            "--status",
            "queued",
        ]
        t = self.agent(*job)
        self.assertEqual(t["status"], "queued")
        self.invoke("-c", fake_queue)
        self.assertEqual(self.agent(*job)["status"], "running")
        self.assertEqual(len(self.agent("list")), 1)
        self.assertEqual(self.agent("show", t["id"])["gpu_count"], 1)

    def test_progress_and_document_lifecycle(self):
        t = self.agent(
            "register",
            "--project",
            "Test",
            "--name",
            "Sample",
            "--description",
            "Check task records.",
            "--platform",
            "local",
            "--type",
            "CPU",
        )
        self.assertTrue(Path(t["log"]).is_file())
        task_id = t["id"]
        record = self.agent(
            "update", task_id, "--current", "2", "--total", "4", "--remaining-s", "120"
        )
        self.assertTrue(record["eta_at"])
        self.assertIsNone(self.agent("update", task_id, "--eta", "unknown")["eta_at"])
        self.agent("update", task_id, "--status", "done", "--note", "Verified.")
        self.assertEqual(self.agent("docs"), [])
        article = self.agent("doc-init", "--project", "Test", "--title", "Result")
        self.assertTrue(Path(article["document"]).is_file())
        self.assertEqual(self.agent("docs")[0]["documents"][0]["title"], "Result")
        self.cli("agent", "doc-init", "--project", "Test", "--title", "Result", success=False)

    def test_local_service_without_probes(self):
        # Bind the HTTP service in a child, with all resource workers stubbed out.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.cli("init")
        (self.home / "config.json").write_text(json.dumps({"port": port}), encoding="utf8")
        child = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-c",
                "from bjmu_code_panel import server; server.start=lambda stop: []; server.serve()",
            ],
            env=self.env,
            cwd=self.home,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            import time

            for _ in range(80):
                if (self.home / "data/service.json").exists():
                    break
                time.sleep(0.1)
            self.assertIn("Running", self.cli("status").stdout)
            self.assertIn("Stopped", self.cli("stop").stdout)
            self.assertEqual(child.wait(timeout=8), 0)
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=8)


if __name__ == "__main__":
    unittest.main()
