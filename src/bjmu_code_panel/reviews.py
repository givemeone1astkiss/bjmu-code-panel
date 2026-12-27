"""Persistent, per-run Codex reviews. Only the originating thread may acknowledge a check."""

import datetime as dt
import logging
import os
import re
import secrets
import shutil
import subprocess
import time
from pathlib import Path
from uuid import UUID

from .configuration import CONFIG, FILES, platform_enabled
from .records import (
    FINAL,
    PROJECTS,
    atomic,
    key,
    project_folder,
    read,
    read_task,
    task_files,
    taskpath,
    writing,
)

PROVIDER = "panel_codex_queue"
FALLBACK = 15 * 60
FINAL_GRACE = 60
DISPATCH_TIMEOUT = 25
LOG = logging.getLogger(__name__)


def origin():
    """Use the registering CLI's environment, never the background service's own thread."""
    raw = os.environ.get("CODEX_THREAD_ID")
    if not raw:
        return None
    distro = os.environ.get("PANEL_ORIGIN_DISTRO", "")
    return {"thread_id": str(UUID(raw)), "wsl": distro}


def _load(path):
    if path.is_symlink() or path.parent != task_files(path.parents[2].name, path.parent.name):
        raise ValueError("Invalid timer path")
    doc = read(path)
    if not isinstance(doc, dict) or doc.get("provider") != PROVIDER:
        return None  # Includes legacy cloud and desktop timers. Never migrate implicitly.
    return doc


def _identity(t):
    return dict(
        project=t.get("project") or "Unassigned",
        task_id=t["id"],
        created=t["created"],
        platform=t["platform"],
    )


def _estimate(t):
    if t["status"] == "running":
        return t.get("eta_at")
    if t["status"] == "queued":
        return t.get("etd_at")
    return None


def _arm(doc, t, now, at=None):
    estimate = _estimate(t)
    # A terminal state from the collector/runner still needs the Agent's verdict.
    due = at or (now + FINAL_GRACE if t["status"] in FINAL else estimate or now + FALLBACK)
    doc.update(
        status="scheduled",
        due_at=due,
        estimate=estimate,
        task_state=t["status"],
        manual=at is not None,
        ticket=secrets.token_hex(12),
        since_revision=t["revision"],
    )
    for field in ("error", "wake_warning", "sent_at", "claimed_at", "submission_id"):
        doc.pop(field, None)


def register(t):
    """Called once for a newly created task. Never turn a timer error into a failed job."""
    try:
        source = origin()
        if not source:
            return {"status": "unmanaged"}
        with writing():
            path = task_files(t.get("project") or "Unassigned", t["id"]) / "timer.json"
            if path.exists() or path.is_symlink():
                raise ValueError("A timer already exists")
            if source["wsl"] and source["wsl"] != CONFIG["wsl"]:
                raise ValueError("Origin distribution differs from Panel's configured WSL")
            doc = dict(provider=PROVIDER, run_ref=t.get("ref"), **_identity(t), **source)
            _arm(doc, t, time.time())
            atomic(path, doc)
            return doc
    except (OSError, ValueError) as exc:
        return {"status": "unmanaged", "error": str(exc)}


def _sync(doc, t, now):
    """Follow estimates even when written by a progress file or collector between CLI calls."""
    if doc["status"] not in ("scheduled", "queued", "sending"):
        return
    if doc["status"] == "sending" and now > doc["sent_at"] + DISPATCH_TIMEOUT + 10:
        doc.update(status="uncertain", error="Interrupted dispatch. Check the original queue.")
        return
    old, new = doc.get("estimate"), _estimate(t)
    if doc["task_state"] == t["status"] and old == new:
        return
    if doc["status"] != "scheduled" and (not new or new <= now):
        return  # An existing queued review can also verify a terminal result.
    if not new and doc["due_at"] <= now:
        return  # The collector may clear an expired ETA just before we wake up.
    if doc.get("manual") and doc["task_state"] == t["status"] and (not new or doc["due_at"] <= new):
        doc["estimate"] = new
        return
    previous_revision = doc["since_revision"]
    _arm(doc, t, now)
    doc["since_revision"] = previous_revision


def _current(path, doc, now):
    uid = key(path.parent.name)
    project = path.parents[2].name
    if path.parent != task_files(project, uid):
        raise ValueError("Invalid task folder")
    t = read_task(path.with_name("task.json"), project)
    meta = path.parents[2] / "project.json"
    if not t or meta.is_symlink() or any(doc.get(k) != v for k, v in _identity(t).items()):
        raise ValueError("Missing or changed review target")
    if doc.get("run_ref") and t.get("ref") != doc["run_ref"]:
        raise ValueError("Task execution identity changed")
    if not doc.get("run_ref") and t.get("ref"):
        doc["run_ref"] = t["ref"]
    p = read(meta)
    if not p or p["name"] != project or uid not in p["tasks"]:
        raise ValueError("Missing project membership")
    if t.get("archived") or p.get("archived") or t["status"] == "cancelled":
        if doc["status"] not in ("paused", "completed"):
            doc.update(status="paused", error="Archived or canceled")
    elif platform_enabled(t["platform"], FILES.current[1]):
        _sync(doc, t, now)
        return t, True
    return t, False


def due(project):
    """Allow an active Agent to pick up its checks before the current turn ends."""
    source = origin()
    if not source:
        raise ValueError("Run from the original Codex thread")
    results = []
    for path in (project_folder(project) / "tasks").glob("*/timer.json"):
        with writing():
            doc = _load(path)
            if not doc or any(source[k] != doc.get(k) for k in source):
                continue
            now = time.time()
            before = doc.copy()
            _, visible = _current(path, doc, now)
            if before != doc:
                atomic(path, doc)
            if visible and _claimable(doc, now):
                results.append(doc)
    return sorted(results, key=lambda row: row["due_at"])


def _claimable(doc, now):
    return doc["status"] in ("sending", "queued", "uncertain", "blocked") or (
        doc["status"] == "scheduled" and doc["due_at"] <= now
    )


def command(operation, uid, *, ticket=None, at=None):
    with writing():
        path = taskpath(key(uid)).with_name("timer.json")
        doc = _load(path)
        if not doc:
            if operation == "status":
                return {"status": "unmanaged"}
            raise ValueError("No Panel-managed timer for this task")
        now = time.time()
        before = doc.copy()
        t, visible = _current(path, doc, now)
        if before != doc:
            atomic(path, doc)
        if operation == "status":
            return doc
        source = origin()
        if not source or any(source[k] != doc.get(k) for k in source):
            raise ValueError("Use the original Codex thread and host")
        if ticket and ticket != doc["ticket"]:
            raise ValueError("Superseded review. Skip this check.")
        if operation == "pause":
            doc["status"] = "paused"
        elif not visible:
            raise ValueError("Review target is archived, canceled or disabled")
        elif operation == "schedule":
            deadline = dt.datetime.fromisoformat(at.replace("Z", "+00:00")) if at else None
            if deadline and (not deadline.tzinfo or deadline.timestamp() <= now):
                raise ValueError("Specify a future review time including its UTC offset")
            _arm(doc, t, now, deadline.timestamp() if deadline else None)
        elif operation == "claim":
            if not ticket or not _claimable(doc, now):
                raise ValueError("Inactive or already claimed review. Skip this check.")
            doc.update(status="checking", claimed_at=now, since_revision=t["revision"])
        elif operation == "complete":
            if doc["status"] in ("checking", "sending", "queued", "uncertain") and not ticket:
                raise ValueError("Use the review ticket to acknowledge a dispatched check")
            if doc["status"] not in ("checking", "scheduled"):
                raise ValueError("No review in progress")
            evidence = any(
                e["revision"] > doc["since_revision"]
                and e["actor"] == "Agent"
                and e["changes"].get("note")
                and e["status"] == t["status"]
                for e in t["events"]
            )
            if not evidence:
                raise ValueError("First record the verified result with agent update --note")
            doc.update(reviewed_at=now, reviewed_revision=t["revision"])
            if t["status"] in FINAL:
                doc.update(status="completed", task_state=t["status"], due_at=None, estimate=None)
            else:
                _arm(doc, t, now)
        atomic(path, doc)
        return doc


# No note, filename, owner, or job-supplied text is ever interpolated into the message.
def _message(uid, ticket):
    if not re.fullmatch("[0-9a-f]{24}", ticket):
        raise ValueError("Invalid review ticket")
    uid = key(uid)
    return (
        f"请在当前原对话使用 $coding-panel 复核计算任务。先执行 panel agent review claim {uid} "
        f"--ticket {ticket} 。若票据已失效、任务已处理、线程不符或命令失败，停止本次请求，"
        "不要重复提交或改变作业。领取成功后核对返回的项目、任务身份和用户最新要求，"
        "实查执行设备、日志与产物，按原授权处理，不扩大预算或权限。"
        f"用 panel agent update {uid} 记录真实证据和估时并回读。完成本轮检查后执行 "
        f"panel agent review complete {uid} --ticket {ticket} 。"
        "无法实查时不要确认完成，用 review schedule 安排下次实查并报告原因。"
        "仍需等待时核对下一次复查时间。在本对话汇报结果。"
    )


def _queue(doc):
    thread = str(UUID(doc["thread_id"]))
    args = [
        "queue",
        "--thread",
        thread,
        "--message",
        _message(doc["task_id"], doc["ticket"]),
        "--resume",
    ]
    if doc["wsl"]:
        if doc["wsl"] != CONFIG["wsl"]:
            raise ValueError("Configured WSL distribution has changed")
        # Prefer the same runtime as the desktop app. Only positional arguments cross sh.
        script = (
            'cli="$HOME/.local/share/codex/desktop-cli/public/current/codex"; '
            'if [ ! -x "$cli" ]; then cli="$HOME/.local/bin/codex"; fi; '
            'if [ ! -x "$cli" ]; then cli=codex; fi; '
            'export PATH="$HOME/.local/bin:$PATH"; exec "$cli" "$@"'
        )
        command = [
            "wsl.exe",
            "-d",
            doc["wsl"],
            "--cd",
            "~",
            "--exec",
            "sh",
            "-c",
            script,
            "panel",
            *args,
        ]
    else:
        cli = shutil.which("codex.exe" if os.name == "nt" else "codex")
        if not cli:
            raise FileNotFoundError("Missing Codex CLI")
        command = [cli, *args]
    result = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=DISPATCH_TIMEOUT,
        cwd=Path.home(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    # A missing daemon can cause a resume warning even after durable enqueue.
    receipt = re.search(r"Queued message ([\da-f-]+) for thread ([\da-f-]+)", result.stdout)
    if receipt and receipt[2] == thread:
        return dict(
            status="queued",
            submission_id=receipt[1],
            wake_warning=bool(result.stderr.strip() or result.returncode),
        )
    if result.returncode:
        return dict(status="blocked", error="Codex queue failed. Verify the CLI and thread.")
    return dict(status="uncertain", error="Queue receipt unavailable. Check the original queue.")


def _tick(path, now):
    # Never hold the Panel writer lock across a process launch. The durable sending
    # state also prevents duplicate delivery after an ambiguous crash or timeout.
    with writing():
        doc = _load(path)
        if not doc or doc.get("status") not in ("scheduled", "sending", "queued"):
            return
        before = doc.copy()
        _, visible = _current(path, doc, now)
        due = visible and doc["status"] == "scheduled" and doc["due_at"] <= now
        if due:
            doc.update(status="sending", sent_at=now)
        if before != doc:
            atomic(path, doc)
        if not due:
            return
    try:
        result = _queue(doc)
    except subprocess.TimeoutExpired:
        result = dict(status="uncertain", error="Delivery timed out. Verify before rescheduling.")
    except (ValueError, OSError, subprocess.SubprocessError):
        result = dict(status="blocked", error="Cannot start Codex queue on the original host.")
    with writing():
        latest = _load(path)
        if latest and latest["ticket"] == doc["ticket"] and latest["status"] == "sending":
            atomic(path, dict(latest, **result))


def watch(stop):
    """Scan only local opt-in records. No model, remote login or browser needed to wait."""
    while not stop.is_set():
        if not FILES.current[2]:
            for path in PROJECTS.glob("*/tasks/*/timer.json"):
                if stop.is_set():
                    return
                try:
                    # Skip legacy timers before taking the cross-process writer lock.
                    if (
                        not path.is_symlink()
                        and (doc := _load(path))
                        and doc.get("status") in ("scheduled", "sending", "queued")
                    ):
                        _tick(path, time.time())
                except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
                    LOG.warning("Could not check review for %s", path.parent.name)
        stop.wait(5)
