"""Synthetic Slurm allocations only. No connector, cluster or service is used."""

import base64
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
import zlib
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "src"
PROBE = SOURCE / "bjmu_code_panel" / "probes" / "slurm_probe.py"
NODES = """NodeName=g01 CfgTRES=cpu=64,gres/gpu=4
NodeName=g02 CfgTRES=cpu=64,gres/gpu=4
NodeName=c01 CfgTRES=cpu=64"""


class SlurmBillingTests(unittest.TestCase):
    def sample(self, watched=(), history=(), queue="", control="", accounting="", legacy=False):
        self.commands = []

        def output(args, **kwargs):
            self.commands.append(args)
            if args[:3] == ("scontrol", "show", "nodes"):
                return NODES
            if args[:3] == ("scontrol", "show", "job"):
                return control
            if args[0] == "squeue" and "-u" in args:
                return queue
            if args[0] == "sacct":
                if legacy and "AllocTRES" in args[-1]:
                    raise subprocess.CalledProcessError(1, args)
                return accounting
            return ""

        with (
            patch.dict(os.environ, USER="test"),
            patch("subprocess.check_output", side_effect=output),
            patch("socket.getaddrinfo", return_value=[]),
            redirect_stdout(io.StringIO()) as stream,
        ):
            runpy.run_path(
                str(PROBE), init_globals=dict(watched=list(watched), history=list(history))
            )
        encoded = stream.getvalue().strip().removeprefix("CPRESULT").removesuffix("CPEND")
        return json.loads(zlib.decompress(base64.b64decode(encoded)))["jobs"]

    def test_live_tres_and_per_node_requests_are_distinct(self):
        rows = self.sample(
            watched=["1", "2", "3", "4"],
            queue="""1|PENDING|0:00|gpu|gpu:2|Unknown|(Priority)|32|2||-
2|RUNNING|3:00|gpu|gpu:1|Unknown|g[01-02]|24|2|g[01-02]|-
3|RUNNING|1:11|gpu|gpu:2|Unknown|g02|12|1|g02|-
4|PENDING|0:00|gpu|gpu:a:3|Unknown|(Resources)|10|2||-
5|RUNNING|0:05|gpu|gpu:1|Unknown|g01|8|1|g01|-""",
            control="""JobId=1 JobName=a
   JobState=PENDING
   TRES=cpu=32,gres/gpu=4
JobId=2 JobName=b
   JobState=RUNNING
   ReqTRES=cpu=16,gres/gpu=2
   AllocTRES=cpu=24,gres/gpu=4,gres/gpu:a=4
JobId=3 JobName=c
   JobState=RUNNING
   TRES=cpu=12,gres/gpu:a=1,gres/gpu:b=1""",
        )
        self.assertEqual(set(rows), {"1", "2", "3", "4"})
        self.assertEqual(rows["1"]["cpu_requested"], 32)
        self.assertEqual(rows["1"]["gpu_requested"], 4)
        self.assertTrue({"node", "cpu_count", "gpu_count"}.isdisjoint(rows["1"]))
        self.assertEqual(rows["2"]["cpu_requested"], 16)
        self.assertEqual(rows["2"]["gpu_requested"], 2)
        self.assertEqual(rows["2"]["cpu_count"], 24)
        self.assertEqual(rows["2"]["gpu_count"], 4)
        self.assertEqual(rows["2"]["node"], "g01,g02")
        self.assertEqual(rows["3"]["gpu_count"], 2)
        self.assertEqual(rows["4"]["gpu_requested"], 6)
        self.assertEqual(rows["4"]["cpu_requested"], 10)

    def test_accounting_only_uses_whole_job_allocations(self):
        rows = self.sample(
            watched=["1", "2"],
            history=["3", "4"],
            accounting="""1|COMPLETED|3661|gpu|0:0|||cpu=8,gres/gpu=2|8|g[01-02]|cpu=4,gres/gpu=1
1.batch|COMPLETED|5|gpu|0:0|||cpu=1|1|g01|cpu=1
2|CANCELLED by 50|0|gpu|0:0||||0|None assigned|cpu=4,gres/gpu:a=1
3|FAILED|19|cn|1:0||||32|c01|cpu=24
4|COMPLETED||gpu|0:0||||||cpu=4,gres/gpu=2""",
        )
        (command,) = [cmd for cmd in self.commands if cmd[0] == "sacct"]
        self.assertIn("-X", command)
        self.assertIn("AllocTRES,AllocCPUS,NodeList,ReqTRES", command[-1])
        self.assertEqual(rows["1"]["elapsed"], 3661)
        self.assertEqual(rows["1"]["node"], "g01,g02")
        self.assertEqual(rows["1"]["gpu_count"], 2)
        self.assertEqual(rows["1"]["gpu_requested"], 1)
        self.assertEqual(rows["2"]["state"], "CANCELLED")
        self.assertEqual(rows["2"]["elapsed"], 0)
        self.assertNotIn("gpu_count", rows["2"])
        self.assertNotIn("node", rows["2"])
        self.assertEqual(rows["3"]["cpu_count"], 32)
        self.assertEqual(rows["3"]["cpu_requested"], 24)
        self.assertIsNone(rows["4"]["elapsed"])
        self.assertTrue({"cpu_count", "gpu_count"}.isdisjoint(rows["4"]))

    def test_old_cluster_keeps_times_without_inventing_grants(self):
        rows = self.sample(
            watched=["1", "2"],
            queue="1|RUNNING|1:00|gpu|gpu:2|Unknown|g01|-",
            accounting="2|COMPLETED|10|gpu|0:0||",
            legacy=True,
        )
        self.assertEqual(rows["1"]["elapsed"], 60)
        self.assertEqual(rows["2"]["elapsed"], 10)
        self.assertTrue(all({"cpu_count", "gpu_count"}.isdisjoint(r) for r in rows.values()))
        self.assertEqual(sum(cmd[0] == "sacct" for cmd in self.commands), 2)

    def test_historical_names_are_complete_or_omitted(self):
        rows = self.sample(
            history=["1", "2", "3"],
            accounting="""1|COMPLETED|50|cn|0:0||||32|c[01-02,08],retired|cpu=32
2|COMPLETED|50|cn|0:0||||32|rack[1-2]n[01-02]|cpu=32
3|COMPLETED|50|cn|0:0||||32|c[01-9999999]|cpu=32""",
        )
        self.assertEqual(rows["1"]["node"], "c01,c02,c08,retired")
        self.assertEqual(rows["2"]["node"], "rack1n01,rack1n02,rack2n01,rack2n02")
        self.assertNotIn("node", rows["3"])

    def test_billing_time_does_not_follow_agent_workload_start(self):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, PYTHONPATH=str(SOURCE), CODING_PANEL_HOME=home)
            env.pop("CODING_PANEL_DATA", None)
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    """
from unittest.mock import patch
from bjmu_code_panel import collect
old = dict(status="running", id="t", revision=5, started_source="agent", started=400)
row = dict(state="COMPLETED", part="gpu", reason="", start=100, end=500, elapsed=390,
           node="g01,g02", gpu_count=4, gpu_requested=2, cpu_count=32, cpu_requested=16)
with patch.object(collect, "edit") as edit:
    collect.reconcile_jobs({"1": row}, {"1": old})
    fields = edit.call_args.args[1]
    assert fields["elapsed_s"] == 100 and fields["billed_seconds"] == 390
    for k in ("cpu_count", "cpu_requested", "gpu_count", "gpu_requested", "node"):
        assert fields[k] == row[k]
    for state, seconds in [("FAILED", 90), ("CANCELLED", 0), ("COMPLETED", None), ("RUNNING", 60)]:
        collect.reconcile_jobs({"1": dict(row, state=state, elapsed=seconds)}, {"1": old})
        patch = edit.call_args.args[1]
        if state == "RUNNING" or seconds is None:
            assert "billed_seconds" not in patch
        else:
            assert patch["billed_seconds"] == seconds
""",
                ],
                env=env,
                cwd=home,
                check=True,
                timeout=10,
            )
