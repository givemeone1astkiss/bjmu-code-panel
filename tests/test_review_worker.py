"""Replay the review worker in an isolated archive, with no live Codex queue."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

SOURCE = Path(__file__).resolve().parents[1] / "src"
FIXTURE = """
import subprocess
from pathlib import Path
from unittest.mock import Mock, patch

Path("config.json").write_text('{"bjmu":{"enabled":false}}', encoding="utf8")
from bjmu_code_panel import records, reviews

clock = patch("time.time", return_value=1_800_000_000).start()
due = clock() + 120
uid = "evaluation"
task = records.edit(uid, dict(project="Study", name="Trial", description="Verify output",
                        compute_type="CPU", eta_at=due), create=True)
path = records.task_files("Study", uid) / "timer.json"
ticket = reviews.register(task)["ticket"]
receipt = {"status": "queued", "submission_id": "test-delivery"}
deliver = reviews._queue
queue = reviews._queue = Mock(return_value=receipt)
subprocess.run = Mock(side_effect=AssertionError("Unexpected subprocess"))

def tick(now=due):
    clock.return_value = now
    reviews._tick(path, now)

def saved():
    return records.read(path)

def reject(action, token):
    try:
        reviews.command(action, uid, ticket=token)
    except ValueError:
        return
    raise AssertionError(f"Unexpectedly accepted {action}")
"""


class ReviewWorkerTests(unittest.TestCase):
    def check(self, code):
        with tempfile.TemporaryDirectory() as home:
            env = dict(
                os.environ,
                PYTHONPATH=str(SOURCE),
                CODING_PANEL_HOME=home,
                CODEX_HOME=str(Path(home) / ".codex"),
                CODEX_THREAD_ID="01900000-0000-7000-8000-000000000011",
            )
            for name in ("CODING_PANEL_DATA", "CODING_PANEL_PROJECT", "PANEL_ORIGIN_DISTRO"):
                env.pop(name, None)
            result = subprocess.run(
                [sys.executable, "-B", "-c", FIXTURE + dedent(code)],
                cwd=home,
                env=env,
                capture_output=True,
                encoding="utf8",
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_concurrent_scans_and_claim_during_delivery(self):
        self.check("""
            from concurrent.futures import ThreadPoolExecutor
            from threading import Event

            entered, release = Event(), Event()
            def dispatch(doc):
                entered.set()
                assert release.wait(5), "Worker held archive lock during dispatch"
                return receipt

            queue.side_effect = dispatch
            tick(due - 1)
            queue.assert_not_called()
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(tick)
                try:
                    assert entered.wait(5)
                    assert saved()["status"] == "sending"
                    pool.submit(tick).result(timeout=3)
                    reviews.command("claim", uid, ticket=ticket)
                finally:
                    release.set()
                first.result()
            tick(due + 120)
            queue.assert_called_once()
            assert saved()["status"] == "checking", "Late receipt overwrote the claim"
        """)

    def test_codex_receipt_and_resume_warning_dont_retry(self):
        self.check("""
            doc = saved()
            text = 'Queued message 024b-eafe-555a for thread ' + doc['thread_id'] + '.'
            run = subprocess.run = Mock(return_value=subprocess.CompletedProcess(
                [], 0, text, 'Warning: message was queued, but could not resume thread'))
            with patch('shutil.which', return_value='codex.exe'):
                delivered = deliver(doc)
                assert delivered['status'] == 'queued' and delivered['wake_warning']
                assert run.call_args.args[0][1:4] == ['queue', '--thread', doc['thread_id']]
                assert ticket in run.call_args.args[0][-2]
                other = deliver(dict(doc, wsl='Ubuntu'))
                assert other['status'] == 'queued'
                assert run.call_args.args[0][:3] == ['wsl.exe', '-d', 'Ubuntu']
                assert run.call_args.args[0][-4] == doc['thread_id']
                run.return_value = subprocess.CompletedProcess([], 0, 'wrong thread', '')
                assert deliver(doc)['status'] == 'uncertain'
                run.return_value = subprocess.CompletedProcess([], 1, '', 'missing cli')
                assert deliver(doc)['status'] == 'blocked'
        """)

    def test_timeout_never_blindly_resends(self):
        self.check("""
            queue.side_effect = subprocess.TimeoutExpired("mock", reviews.DISPATCH_TIMEOUT)
            tick()
            tick(due + 120)
            tick(due + 3600)
            queue.assert_called_once()
            assert saved()["status"] == "uncertain"
            assert reviews.command("claim", uid, ticket=ticket)["status"] == "checking"
        """)

    def test_foreground_pickup_is_scoped_and_invalidates_queued_reminders(self):
        self.check("""
            import os
            assert not reviews.due("Study")
            clock.return_value = due
            assert not reviews.due("Other")
            with patch.dict(os.environ, CODEX_THREAD_ID="01900000-0000-7000-8000-000000000022"):
                assert not reviews.due("Study")
            assert reviews.due("Study")[0]["ticket"] == ticket
            reviews.command("claim", uid, ticket=ticket)
            tick()
            queue.assert_not_called()
            assert not reviews.due("Study")
            records.edit(uid, dict(note="Verified test checkpoint", eta_at=due + 300))
            reviews.command("complete", uid, ticket=ticket)
            tick(due + 300)
            current = reviews.due("Study")[0]["ticket"]
            reviews.command("claim", uid, ticket=current)
            records.edit(uid, dict(note="Verified all results", status="done"))
            reviews.command("complete", uid, ticket=current)
            reject("claim", current)
            queue.assert_called_once()
        """)

    def test_wrong_execution_reference_is_rejected(self):
        self.check("""
            records.atomic(path, dict(saved(), run_ref="another-run"))
            try:
                tick()
            except ValueError:
                pass
            queue.assert_not_called()
        """)

    def test_crash_after_saving_sending_state(self):
        self.check("""
            records.atomic(path, dict(saved(), status="sending", sent_at=due))
            tick(due + reviews.DISPATCH_TIMEOUT + 30)
            tick(due + 3600)
            queue.assert_not_called()
            assert saved()["status"] == "uncertain"
        """)

    def test_expired_eta_cleared_by_collector(self):
        self.check("""
            clock.return_value = due + 2
            task = records.edit(uid, {}, actor="Process monitor")
            assert task["eta_at"] is None
            tick(due + 3)
            tick(due + 300)
            queue.assert_called_once()
            assert saved()["ticket"] == ticket
            assert saved()["status"] == "queued"
        """)

    def test_archiving_a_task_or_project_prevents_delivery(self):
        for change in (
            'records.archive_project(records.project_id("Study"), True)',
            'records.edit(uid, {"status": "done"})\nrecords.edit(uid, {"archived": True})',
            'records.edit(uid, {"status": "cancelled"})',
        ):
            with self.subTest(change=change):
                self.check(
                    change
                    + "\ntick()\nqueue.assert_not_called()\nassert saved()['status'] == 'paused'"
                )

    def test_ticket_and_evidence_required_for_each_check(self):
        self.check("""
            tick()
            tick()
            queue.assert_called_once()
            reject("claim", None)
            reject("claim", "f" * 24)
            reject("complete", ticket)
            assert reviews.command("claim", uid, ticket=ticket)["status"] == "checking"
            reject("claim", ticket)
            reject("complete", ticket)
            records.edit(uid, dict(note="Verified 7 shards", eta_at=due + 240))
            reject("complete", None)
            reject("complete", "a" * 24)
            next_check = reviews.command("complete", uid, ticket=ticket)
            assert next_check["status"] == "scheduled"
            assert next_check["due_at"] == due + 240
            new_ticket = next_check["ticket"]
            assert new_ticket != ticket
            tick(due + 240)
            reject("claim", ticket)
            reviews.command("claim", uid, ticket=new_ticket)
            records.edit(uid, dict(status="done", note="Exit zero"), actor="Process monitor")
            reject("complete", new_ticket)
            result = records.edit(uid, dict(note="Verified all 10 shards and checksums"))
            done = reviews.command("complete", uid, ticket=new_ticket)
            assert done["status"] == "completed" and done["due_at"] is None
            assert done["reviewed_revision"] == result["revision"]
            tick(due + 7200)
            assert queue.call_count == 2
            reject("claim", new_ticket)
        """)

    def test_superseded_delivery_does_not_change_new_deadline(self):
        self.check("""
            def dispatch(doc):
                records.edit(uid, dict(eta_at=due + 600))
                reviews.command("status", uid)
                return receipt
            queue.side_effect = dispatch
            tick()
            assert saved()["status"] == "scheduled"
            assert saved()["ticket"] != ticket
            reject("claim", ticket)
            tick(due + 1)
            queue.assert_called_once()
        """)
