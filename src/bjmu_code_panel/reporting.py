"""Explicit Worktop reports over real task IDs. No second scheduler or copied task state."""

import contextlib
import json
import re
import time

from . import billing
from .configuration import FILES, platform_enabled
from .records import (
    DATA,
    FINAL,
    LOGS,
    all_projects,
    atomic,
    clean,
    edit,
    key,
    project_id,
    read,
    taskpath,
    writing,
)

REPORTS = DATA / "reports.json"


def reports():
    return read(REPORTS, {})


def task_project_id(task):
    return task.get("project_id") or project_id(task.get("project") or "Unassigned")


def visible_members(report, by_id, archived_projects):
    return [
        uid
        for uid in report["members"]
        if uid in by_id
        and not by_id[uid].get("archived")
        and task_project_id(by_id[uid]) not in archived_projects
    ]


def update_report_tasks(uid, members, field, value):
    """Apply a Worktop action only to the exact set of tasks the user saw."""
    if field not in ("pinned", "archived") or type(value) is not bool or not isinstance(uid, str):
        raise ValueError("Invalid report action")
    with writing():
        report = reports().get(uid)
        if not report:
            raise ValueError("Report not found")
        rows = {k: read(taskpath(k)) for k in report["members"]}
        display = FILES.current[1]
        shown = {k: t for k, t in rows.items() if t and platform_enabled(t["platform"], display)}
        archived = {p["id"] for p in all_projects() if p.get("archived")}
        if (
            not all(rows.values())
            or members != visible_members(report, shown, archived)
            or len(members) < 2
        ):
            raise ValueError("Report membership changed. Refresh and try again.")
        if field == "archived" and any(rows[k]["status"] not in FINAL for k in members):
            raise ValueError("Wait until all tasks in the report have ended.")
        for k in members:
            if bool(rows[k].get(field)) != value:
                edit(k, {field: value}, "Worktop", expected=rows[k]["revision"])
    return {"id": "report:" + uid}


def change_report(uid, name=None, description=None, members=None):
    uid = key(uid)
    with writing():
        current = reports()
        if members is None:
            if uid not in current:
                raise ValueError("Report not found")
            previous = current.pop(uid)
            event = {"action": "ungroup", "report": previous}
        else:
            name, description = clean(name, 100), clean(description, 500)
            if not name or not description:
                raise ValueError("A report needs a name and description")
            ids = [key(v) for v in members]
            if len(ids) < 2 or len(set(ids)) != len(ids):
                raise ValueError("Use at least two distinct task IDs")
            busy = {m for k, r in current.items() if k != uid for m in r["members"]}
            for member in ids:
                item = read(taskpath(member))
                if not item or item.get("id") != member:
                    raise ValueError("Task not found: " + member)
                if member in busy:
                    raise ValueError("Task already belongs to another report: " + member)
            current[uid] = dict(id=uid, name=name, description=description, members=ids)
            event = {"action": "report", "report": current[uid]}
        atomic(REPORTS, current)
        LOGS["reports"].parent.mkdir(parents=True, exist_ok=True)
        with LOGS["reports"].open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(event, at=time.time()), ensure_ascii=False) + "\n")
    return event


@contextlib.contextmanager
def removing_members(removed):
    """Prune deleted IDs under the caller's write lock, retaining other report members."""
    previous = reports()
    changed = False
    try:
        for uid, report in previous.items():
            keep = [mid for mid in report["members"] if mid not in removed]
            if len(keep) == len(report["members"]):
                continue
            changed = True
            if len(keep) < 2:
                change_report(uid)
            else:
                change_report(uid, report["name"], report["description"], keep)
        yield
    except Exception:
        if changed:
            atomic(REPORTS, previous)
        raise


def short_model(model):
    name = re.sub(r"^(?:NVIDIA\s+)?(?:GeForce\s+)?", "", model or "", flags=re.I).strip()
    name = re.sub(r"\s+(?:\d+\s*GB|PCIe|SXM\d*|Laptop GPU)(?:\s.*)?$", "", name, flags=re.I)
    return name or None


def device_index(resources, display):
    """Associate real physical cards by platform, node and GPU index, not job name."""
    fallback = {
        name: meta["gpuModel"]
        for name, meta in display.get("partitions", {}).items()
        if meta.get("gpuModel")
    }
    matches, models = {}, {}

    def index(host, node, card, model):
        model = short_model(card.get("name") or model)
        if model:
            models.setdefault(host, set()).add(model)
        for run in card.get("tasks") or []:
            uid = (
                "slurm-" + str(run["job"])
                if host == "bjmu" and run.get("job")
                else run.get("task_id")
            )
            if uid:
                matches.setdefault((host, uid), {})[(node, card["index"])] = model

    for r in resources:
        host = r["host"]
        if host == "bjmu":
            for part in r.get("partitions", []):
                for n in part.get("members", []):
                    for g in n.get("devices") or []:
                        index(host, n["name"], g, n.get("model") or fallback.get(part["name"]))
        else:
            for g in r.get("gpu") or []:
                index(host, host, g, None)
    return matches, models, fallback


def hardware(tasks, index):
    matches, host_models, fallback = index
    groups = {}
    members = {}
    counted = set()
    live = any(t["status"] not in FINAL for t in tasks)
    for t in tasks:
        host = t["platform"]
        hits = matches.get((host, t["id"]), {}) if t["status"] == "running" else {}
        count = t.get("gpu_count")
        if count is None:
            count = t.get("gpu_observed")
        gpu = bool(t.get("gpu_requested") or hits or count or t.get("gpu_model"))
        kind = "GPU" if gpu else t.get("compute_type") or ("CPU" if count == 0 else None)
        row = groups.setdefault((host, kind), {})
        members.setdefault((host, kind), []).append(t)
        if kind != "GPU":
            continue
        partition = t.get("partition") or t.get("detail", "").split(" · ")[0]
        model = short_model(
            t.get("gpu_model") or (fallback.get(partition) if host == "bjmu" else None)
        )
        known = host_models.get(host, set())
        if not model and host != "bjmu" and len(known) == 1:
            model = next(iter(known))
        if t["status"] == "queued" or (live and t["status"] in FINAL):
            count = 0
        if hits and (count is None or count == len(hits)):
            for card, label in hits.items():
                if (host, card) in counted:
                    continue
                counted.add((host, card))
                label = label or model
                if row.get(label, 0) is not None:
                    row[label] = row.get(label, 0) + 1
        elif count is None or row.get(model, 0) is None:
            row[model] = None
        else:
            row[model] = row.get(model, 0) + count
    return [
        dict(
            device=h,
            type=kind,
            finished=all(t["status"] in FINAL for t in members[h, kind]),
            gpus=[dict(model=m, count=c) for m, c in cards.items()],
            **billing.totals(members[h, kind]),
        )
        for (h, kind), cards in groups.items()
    ]


def prepare_reports(tasks, resources, display, archived_projects=()):
    index = device_index(resources, display)
    by_id = {t["id"]: t for t in tasks}
    for t in tasks:
        billing.price(t, display, t["status"] in FINAL)
        t["execution"] = hardware([t], index)
    result = []
    for r in reports().values():
        members = [by_id[i] for i in visible_members(r, by_id, archived_projects)]
        if len(members) >= 2:
            result.append(
                dict(
                    r,
                    members=[t["id"] for t in members],
                    execution=hardware(members, index),
                    finished=all(t["status"] in FINAL for t in members),
                    **billing.totals(members),
                )
            )
    return result
