"""Exercise the skill helper with synthetic plans. No Codex app or live data required."""

import importlib.util
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

HELPER = Path(__file__).resolve().parents[1] / "agent-skill/coding-panel/scripts/heartbeat.py"
SPEC = importlib.util.spec_from_file_location("panel_heartbeat", HELPER)
heartbeat = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(heartbeat)

THREAD = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"
PLAN = "00000000-0000-4000-8000-000000000003"


class DesktopReviewTest(unittest.TestCase):
    def setUp(self):
        self.first = datetime(2026, 12, 31, 23, 58).timestamp()
        self.due = self.first + 119.5
        self.result = heartbeat.plan(self.due, self.first, THREAD)

    def test_minute_rounding_across_year(self):
        self.assertEqual(self.result["scheduled_at"], self.first + 120)
        self.assertEqual(self.result, heartbeat.plan(self.first + 120, self.first, THREAD))
        self.assertEqual(
            self.result["binding"],
            dict(
                destination="thread",
                kind="heartbeat",
                targetThreadId=THREAD,
                status="ACTIVE",
                rrule="FREQ=YEARLY;BYMONTH=1;BYMONTHDAY=1;BYHOUR=0;BYMINUTE=0;COUNT=1",
            ),
        )

    def test_reject_unsafe_dates_and_invalid_thread(self):
        for due in (
            self.first - 1,
            self.first,
            float("nan"),
            float("inf"),
            self.first + 366 * 86400,
        ):
            with self.subTest(due=due), self.assertRaises(ValueError):
                heartbeat.plan(due, self.first, THREAD)
        with self.assertRaises(ValueError):
            heartbeat.plan(self.due, self.first, "current")

    @unittest.skipUnless(importlib.util.find_spec("tomllib"), "Python 3.11+ for TOML verification")
    def test_saved_binding(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            path = home / "automations" / PLAN / "automation.toml"
            path.parent.mkdir(parents=True)
            expected = dict(
                id=PLAN,
                kind="heartbeat",
                status="ACTIVE",
                target_thread_id=THREAD,
                rrule=self.result["binding"]["rrule"],
            )

            def save(fields):
                path.write_text("\n".join(f'{k} = "{v}"' for k, v in fields.items()), "utf8")

            save(expected)
            receipt = heartbeat.verify(home, PLAN, self.result)
            self.assertTrue(receipt["binding_verified"])
            self.assertEqual(receipt["thread_id"], THREAD)
            self.assertNotIn("completed", receipt)
            later = heartbeat.plan(self.due + 1800, self.first, THREAD)
            with self.assertRaisesRegex(ValueError, "rrule"):
                heartbeat.verify(home, PLAN, later)
            for key, bad in (
                ("kind", "cron"),
                ("status", "PAUSED"),
                ("target_thread_id", OTHER),
                ("id", OTHER),
            ):
                save({**expected, key: bad})
                with self.subTest(field=key), self.assertRaisesRegex(ValueError, key):
                    heartbeat.verify(home, PLAN, self.result)
            with self.assertRaises(ValueError):
                heartbeat.verify(home, "../other", self.result)
