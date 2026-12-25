"""Project Log is an Agent-only view of the append-only project journal."""

import json
import math
import re
from collections import deque
from functools import lru_cache

TYPES = ("new", "check", "result", "summary")
PER_TYPE = 40


def summary_title(title):
    return isinstance(title, str) and " ".join(title.split()).casefold() == "project summary"


def entry_type(event):
    """Use explicit note types and classify pre-existing events without rewriting them."""
    if event.get("actor") != "Agent":
        return None
    action = event.get("action")
    if action == "note":
        note = event.get("note")
        if not isinstance(note, str) or not note.strip():
            return None
        if "type" not in event and note.startswith("Document created · "):
            return None
        kind = event.get("type", "result")
        # The old UI supplied "Project summary" when a standalone result
        # omitted the title field. New untitled results use an explicit "".
        if (
            kind == "result"
            and not event.get("task")
            and ("title" not in event or summary_title(event["title"]))
        ):
            return "summary"
        return kind if kind in TYPES else None
    if action == "attach":
        # Moving a task between projects also emits attach, but keeps its revision.
        return "new" if event.get("revision", 1) == 1 else None
    if action != "update":
        return None
    changes = event.get("changes") or {}
    if not isinstance(changes, dict) or not (
        changes.get("note") or changes.get("stage") or changes.get("reason") or "status" in changes
    ):
        return None
    return "result" if event.get("status") in ("done", "failed", "cancelled") else "check"


def _repeats_result(note, results):
    """Keep the linked verification when a second note only repeats it with a job label."""
    if note.get("action") != "note" or note.get("title"):
        return False
    for _, event in reversed(results):
        if not 0 <= note["at"] - event["at"] <= 120 or event.get("action") != "update":
            continue
        task = event.get("task")
        body = event["changes"].get("note")
        if not task or not body or not note["note"].endswith(body):
            continue
        prefix = note["note"].removesuffix(body).strip()
        if note.get("task"):
            if task == note["task"] and not prefix:
                return True
            continue
        # Older standalone Slurm notes prefixed the exact text with a task name and job ID.
        if task.startswith("slurm-") and event.get("name"):
            label = event["name"] + " " + task.removeprefix("slurm-")
            if re.fullmatch(r"(?:[\w.-]+-)?" + re.escape(label) + r"[.:]?", prefix):
                return True
    return False


def _select(events, visible):
    # Busy jobs can produce thousands of checks between a launch and a result.
    groups = {kind: deque(maxlen=PER_TYPE) for kind in TYPES}
    for i, event in enumerate(events):
        if not isinstance(event, dict):
            continue
        at = event.get("at")
        if type(at) not in (int, float) or not math.isfinite(at):
            continue
        if visible is not None and (
            event.get("platform") == "bjmu" or (event.get("task") and event["task"] not in visible)
        ):
            continue
        kind = entry_type(event)
        if (
            kind in ("result", "summary")
            and event.get("type") != "summary"
            and _repeats_result(event, groups["result"])
        ):
            continue
        if kind:
            entry = dict(event, type=kind)
            if kind == "summary" and summary_title(entry.get("title")):
                entry.pop("title")
            groups[kind].append((i, entry))
    return [entry for _, entry in sorted(item for group in groups.values() for item in group)]


def _lines(stream):
    for line in stream:
        try:
            yield json.loads(line)
        except ValueError:
            # A concurrent append can leave an incomplete line until the next refresh.
            continue


@lru_cache(maxsize=32)
def _recent(path, modified_ns, size, visible):
    with path.open("rb") as stream:
        return _select(_lines(stream), visible)


def recent(path, fallback, visible_ids):
    """Use the configured journal, falling back to the index for older installations."""
    visible = None if visible_ids is None else frozenset(visible_ids)
    entries = None
    try:
        if not path.is_symlink() and path.is_file():
            info = path.stat()
            entries = _recent(path, info.st_mtime_ns, info.st_size, visible)
    except OSError:
        pass
    if entries is None:
        entries = _select(fallback, visible)
    # Server label normalization must never mutate a cached event or another response.
    return [dict(e, changes=e["changes"].copy()) if e.get("changes") else e.copy() for e in entries]
