"""Prepare a desktop heartbeat and check its saved binding. Never creates or edits plans."""

import argparse
import json
import math
import os
import time
from datetime import datetime
from pathlib import Path
from uuid import UUID


def plan(due_at, now, thread_id):
    """A single future local minute. Never let a past date become next year's run."""
    thread_id = str(UUID(thread_id))
    if not math.isfinite(due_at) or due_at <= now:
        raise ValueError("Review now. Do not schedule an expired or invalid deadline.")
    minute = math.ceil(due_at / 60) * 60
    local = datetime.fromtimestamp(minute).astimezone()
    if minute - now >= 365 * 86400:
        raise ValueError("Choose an earlier review point within the next year.")
    return {
        "scheduled_at": minute,
        "local_time": local.isoformat(),
        "binding": {
            "destination": "thread",
            "kind": "heartbeat",
            "targetThreadId": thread_id,
            "status": "ACTIVE",
            "rrule": (
                f"FREQ=YEARLY;BYMONTH={local.month};BYMONTHDAY={local.day};"
                f"BYHOUR={local.hour};BYMINUTE={local.minute};COUNT=1"
            ),
        },
    }


def verify(home, automation_id, expected):
    """Only report the stored binding. A successful callback needs separate evidence."""
    try:
        import tomllib
    except ImportError as exc:
        raise ValueError("Use Python 3.11+ to verify the saved desktop plan.") from exc

    uid = str(UUID(automation_id))
    path = home / "automations" / uid / "automation.toml"
    with path.open("rb") as stream:
        saved = tomllib.load(stream)
    binding = expected["binding"]
    checks = {
        "id": uid,
        "kind": "heartbeat",
        "target_thread_id": binding["targetThreadId"],
        "status": "ACTIVE",
        "rrule": binding["rrule"],
    }
    mismatch = [k for k, v in checks.items() if saved.get(k) != v]
    if mismatch:
        raise ValueError("Unverified desktop plan: " + ", ".join(mismatch))
    return {
        "binding_verified": True,
        "automation_id": uid,
        "thread_id": saved["target_thread_id"],
        "scheduled_at": expected["scheduled_at"],
        "local_time": expected["local_time"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("due_at", type=float, help="Future review time in Unix seconds")
    parser.add_argument("--verify", metavar="AUTOMATION_ID")
    parser.add_argument("--desktop-home", type=Path, help="Desktop Codex home, e.g. via WSL")
    args = parser.parse_args()
    thread = os.environ.get("CODEX_THREAD_ID")
    if not thread:
        parser.error("No CODEX_THREAD_ID. Confirm the original desktop conversation first.")
    try:
        result = plan(args.due_at, time.time(), thread)
        if args.verify:
            home = args.desktop_home or Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
            result = verify(home, args.verify, result)
    except (OSError, OverflowError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
