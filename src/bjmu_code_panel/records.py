"""Coding Panel persistent archives. One directory per run, one writer at a time."""

import contextlib
import datetime as dt
import hashlib
import http.client
import json
import math
import os
import re
import secrets
import threading
import time

from . import billing, project_log
from .configuration import CONFIG, FILES, platform_enabled
from .panel_paths import DATA, component, key, log_paths, record_path


def active_logs():
    # Between an edit and restart, CLI processes must use the running service's archive.
    paths = CONFIG["logs"]
    marker = DATA / "service.json"
    if not marker.is_file():
        return paths
    try:
        info = json.loads(marker.read_text(encoding="utf-8"))
        if not info.get("logs") or info["logs"] == {k: str(v) for k, v in paths.items()}:
            return paths
        conn = http.client.HTTPConnection("127.0.0.1", int(info["port"]), timeout=2)
        try:
            conn.request("GET", "/api/health")
            health = json.loads(conn.getresponse().read(1024))
        finally:
            conn.close()
        if health.get("service") == "Coding Panel" and health.get("pid") == info["pid"]:
            return log_paths(info["logs"])
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
        pass
    return paths


LOGS = active_logs()
PROJECTS = LOGS["projects"].parent.parent
RES = DATA / "resources"
for folder in (RES, PROJECTS):
    folder.mkdir(parents=True, exist_ok=True)
FINAL = {"done", "failed", "cancelled"}
STATES = FINAL | {"running", "queued", "unknown"}
LOCK = threading.RLock()
_writer = threading.local()


def iso(t=None):
    return dt.datetime.fromtimestamp(time.time() if t is None else t, dt.timezone.utc).isoformat(
        timespec="seconds"
    )


def project_folder(project):
    root = PROJECTS / component(project)
    if root.resolve() != PROJECTS.resolve() / project:
        raise ValueError("Invalid project folder")
    return root


def task_files(project, uid):
    folder = project_folder(project) / "tasks" / key(uid)
    if folder.resolve() != PROJECTS.resolve() / project / "tasks" / uid:
        raise ValueError("Invalid task folder")
    return folder


def progress_path(uid, project=None):
    if not project:
        project = taskpath(uid).parents[2].name
    return record_path(LOGS["progress"], project, uid)


def task_reference(uid):
    return "tasks/" + key(uid) + "/task.json"


def slug():
    return time.strftime("t%y%m%d-") + secrets.token_hex(4)


def taskpath(uid):
    # Keep global task IDs usable by existing agents without maintaining a second index.
    matches = list(PROJECTS.glob("*/tasks/" + key(uid) + "/task.json"))
    if len(matches) > 1:
        raise ValueError("Task ID belongs to multiple projects")
    return task_files(matches[0].parents[2].name if matches else "Unassigned", uid) / "task.json"


def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + "." + secrets.token_hex(5) + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as out:
            json.dump(value, out, ensure_ascii=False, allow_nan=False, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        for n in range(10):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if n == 9:
                    raise
                time.sleep(0.025)
    finally:
        tmp.unlink(missing_ok=True)


@contextlib.contextmanager
def writing():
    """Also serializes simultaneous CLI processes and the collector."""
    # A report action validates all members and edits them under the same file lock.
    if getattr(_writer, "active", False):
        yield
        return
    with LOCK, (DATA / ".lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            _writer.active = True
            yield
        finally:
            _writer.active = False
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_UN)


def read_task(path, project=None):
    """Check the task ID and, for scoped reads, the declared project too."""
    uid = path.parent.name
    if path.is_symlink() or path.parent != task_files(path.parents[2].name, uid):
        return None
    t = read(path)
    if (
        isinstance(t, dict)
        and t.get("id") == uid
        and (project is None or (t.get("project") or "Unassigned") == project)
        and t.get("status") in STATES
        and t.get("platform")
    ):
        return t
    return None


def all_tasks(project=None, *, display=None):
    if project is None:
        paths = PROJECTS.glob("*/tasks/*/task.json")
    else:
        # Keep the project name literal, including square brackets, and never
        # enumerate sibling archives for a scoped query.
        folder = project_folder(project) / "tasks"
        if folder.resolve() != PROJECTS.resolve() / project / "tasks":
            raise ValueError("Invalid task folder")
        paths = folder.glob("*/task.json")
    data = []
    for path in paths:
        try:
            r = read_task(path, project)
            if r and (display is None or platform_enabled(r["platform"], display)):
                data.append(r)
        except (OSError, KeyError, TypeError, ValueError):
            continue
    return sorted(
        data, key=lambda t: (t["status"] in FINAL, t["status"] != "running", -t["created"])
    )


def include_accounting(tasks, accounting=None):
    """Enrich read-only results from the same local Slurm cache as Worktop."""
    for task in tasks:
        if not task.get("slurm") or task["status"] not in FINAL:
            continue
        if accounting is None:
            try:
                accounting = read(RES / "bjmu.json", {}).get("accounting", {})
            except (OSError, ValueError):
                return
        entry = accounting.get(task["ref"], {})
        if entry.get("created") != task["created"] or not entry.get("started"):
            continue
        if not task.get("started"):
            for field in ("started", "ended", "elapsed_s"):
                task[field] = entry[field]
        if task.get("cost_cny") is None:
            for field in ("partition", "node", "cpu_count", "gpu_count", "billed_seconds"):
                if field in entry:
                    task[field] = entry[field]


def clean(x, n=240):
    if not isinstance(x, str):
        raise ValueError("Invalid text field")
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", x).strip()
    return s[:n]


def project_id(name):
    name = clean(name, 100)
    if not name:
        return ""
    if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", name):
        try:
            return key(name.lower())
        except ValueError:
            pass
    if name == "Coding Panel":
        return "coding-panel"
    prefix = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "project"
    return prefix + "-" + hashlib.sha256(name.encode()).hexdigest()[:12]


def project_by_id(pid):
    pid = key(pid)
    return next((p for p in all_projects() if p["id"] == pid), None)


def prepare_project(name):
    folder = project_folder(name)
    path = folder / "project.json"
    if not path.exists():
        other = project_by_id(project_id(name))
        if other and other["name"] != name:
            raise ValueError("Project ID already in use by " + other["name"])
    elif path.is_symlink() or read(path).get("id") != project_id(name):
        raise ValueError("Invalid project record")
    for sub in ("tasks", "doc"):
        child = folder / sub
        if child.resolve() != folder.resolve() / sub:
            raise ValueError("Invalid project subdirectory")
        child.mkdir(parents=True, exist_ok=True)
    return path


def milestone(event):
    if event.get("action") != "update":
        return True
    # Numeric samples and ETA adjustments stay in the append-only journals.
    # Reserve the project's recent history for meaningful changes.
    changes = event.get("changes", {})
    return bool({"status", "stage", "reason", "archived", "monitor_error"} & changes.keys())


def project_entry(project, event, t=None, detach=False):
    """Append to the project journal under the shared archive lock."""
    pid = project_id(project)
    path = prepare_project(project)
    kind = project_log.entry_type(event)
    if kind:
        event = dict(event, type=kind)
    doc = read(path) or dict(id=pid, name=project, created=event["at"], tasks={}, events=[])
    if t:
        if detach:
            doc["tasks"].pop(t["id"], None)
        else:
            doc["tasks"][t["id"]] = task_reference(t["id"])
    if event["action"] in ("archive", "restore"):
        doc["archived"] = event["action"] == "archive"
    doc["updated"] = event["at"]
    doc["events"] = [e for e in doc["events"] + [event] if milestone(e)][-40:]
    atomic(path, doc)
    with record_path(LOGS["projects"], project).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")
    return doc


def archive_project(pid, archived):
    if type(archived) is not bool or not isinstance(pid, str):
        raise ValueError("Invalid project archive request")
    with writing():
        p = project_by_id(pid)
        if not p:
            raise ValueError("Project not found")
        if bool(p.get("archived")) == archived:
            return p
        now = time.time()
        return project_entry(
            p["name"],
            dict(
                at=now, time=iso(now), actor="Worktop", action="archive" if archived else "restore"
            ),
        )


def project_note(project, note, kind="result", task=None, title=None):
    project, note = clean(project, 100), clean(note, 500)
    if not note or not project:
        raise ValueError("Enter a project and a log entry")
    if kind not in project_log.TYPES:
        raise ValueError("Unknown project log type")
    with writing():
        now = time.time()
        event = dict(at=now, time=iso(now), actor="Agent", action="note", type=kind, note=note)
        if title is not None:
            event["title"] = clean(title, 100)
            if not event["title"]:
                raise ValueError("Enter a nonempty project log title")
            if (
                kind in ("result", "summary")
                and not task
                and project_log.summary_title(event["title"])
            ):
                event.pop("title")
                event["type"] = "summary"
        elif kind == "result" and not task:
            # Suppress the legacy implicit summary heading for a new result.
            event["title"] = ""
        if task is not None:
            record = read_task(task_files(project, task) / "task.json", project)
            if not record or not platform_enabled(record["platform"], FILES.current[1]):
                raise ValueError("Task not found in this project")
            event.update(
                task=record["id"],
                name=record["name"],
                status=record["status"],
                platform=record["platform"],
            )
        doc = project_entry(project, event)
        return dict(doc, log_type=event["type"])


def project_paths(project=None):
    paths = (
        PROJECTS.glob("*/project.json")
        if project is None
        else [project_folder(project) / "project.json"]
    )
    for path in paths:
        try:
            if path.is_symlink() or path.parent != project_folder(path.parent.name):
                continue
            if path.is_file():
                yield path
        except (ValueError, OSError):
            continue


def all_projects(project=None, *, visible_ids=None, journal=False):
    result = []
    for path in project_paths(project):
        try:
            p = read(path)
            if p and p.get("id") == project_id(path.parent.name) and p["name"] == path.parent.name:
                if journal:
                    p["events"] = project_log.recent(
                        record_path(LOGS["projects"], p["name"]), p.get("events", []), visible_ids
                    )
                else:
                    p["events"] = [e for e in p.get("events", []) if milestone(e)]
                if visible_ids is not None:
                    p["tasks"] = {k: v for k, v in p.get("tasks", {}).items() if k in visible_ids}
                    if not journal:
                        p["events"] = [
                            e
                            for e in p["events"]
                            if e.get("platform") != "bjmu"
                            and (not e.get("task") or e["task"] in visible_ids)
                        ]
                result.append(p)
        except (ValueError, OSError, KeyError):
            continue
    return sorted(result, key=lambda p: -p["updated"])


def review_eta(t, patch, actor, now):
    """Anchor finish estimates to measurements so polling cannot extend the deadline."""
    active = t["status"] == "running"
    explicit = "eta_at" in patch
    progress = bool({"current", "total", "rate_per_s"} & patch.keys())
    check = actor in ("Agent", "Progress file") or progress or explicit
    prior = t.get("eta_at")
    source = t.get("eta_source")
    sample = t.get("progress_at", 0)
    if explicit and patch["eta_at"] is not None:
        if not active:
            raise ValueError("Only running tasks can have a finish estimate")
        if not now < patch["eta_at"] < 253402214400:
            raise ValueError("Estimated finish must be a future timestamp")
    if (
        not check
        and active
        and not (prior and (prior <= now or source == "rate" and now - sample >= 300))
    ):
        return
    estimate, method = None, None
    if active and explicit:
        estimate = patch["eta_at"]
        if estimate is not None:
            method = "agent" if actor == "Agent" else "worker"
    elif active and not progress and source in ("agent", "worker") and prior and prior > now:
        estimate, method = prior, source
    elif (
        active
        and t.get("rate_per_s")
        and now - sample < 300
        and t.get("current") is not None
        and t.get("total")
        and t["total"] > t["current"]
    ):
        finish = sample + (t["total"] - t["current"]) / t["rate_per_s"]
        if now < finish < 253402214400:
            estimate, method = finish, "rate"
    t.update(eta_at=estimate, eta_source=method)
    if check:
        t["eta_checked_at"] = now


def review_runtime(t, prev, patch, actor, now):
    """Keep the total forecast independent of queue time and refresh cadence."""
    if "estimated_s" in patch:
        if not t["estimated_s"] or t["estimated_s"] >= 253402214400 - now:
            raise ValueError("Estimated duration must be positive and within the supported range")
        if t["status"] == "running":
            finish = now + t["estimated_s"] - t["elapsed_s"]
            patch = dict(patch, eta_at=finish if finish > now else None)
    elif "estimated_s" not in t:
        t["estimated_s"] = billing.estimate(prev)
    review_eta(t, patch, actor, now)
    if "estimated_s" not in patch and t["status"] == "running":
        if "eta_at" in patch and patch["eta_at"] is None:
            t["estimated_s"] = None
        elif t.get("eta_at") and (
            t["eta_at"] != prev.get("eta_at") or t["started"] != prev.get("started")
        ):
            t["estimated_s"] = round(t["elapsed_s"] + t["eta_at"] - now, 3)


def edit(uid, patch, actor="Agent", create=False, expected=None, silent=False):
    with writing():
        path = taskpath(uid)
        t = read(path)
        now = time.time()
        if create:
            if t is not None:
                raise ValueError("This record already exists. Use update.")
            t = dict(
                id=uid,
                created=now,
                etd_at=None,
                started=None,
                ended=None,
                elapsed_s=0,
                elapsed_at=now,
                updated=now,
                status="running",
                unit="items",
                current=None,
                total=None,
                rate_per_s=None,
                events=[],
                samples=[],
                note="",
                detail="",
                description="",
                gpu_count=None,
                eta_at=None,
                eta_source=None,
                eta_checked_at=None,
                name="",
                platform="local",
                owner=actor,
                ref="",
                pinned=False,
                archived=False,
                revision=0,
            )
        elif not t:
            raise ValueError("Task record not found")
        if expected is not None and expected != t["revision"]:
            raise ValueError("This task changed. Refresh and try again.")
        if (
            not create
            and t["status"] in FINAL
            and set(patch) - {"archived", "pinned", "note", "project"}
        ):
            raise ValueError("This task has ended. Register a new record for the next run.")
        prev = t.copy()
        ui = bool(patch) and not (set(patch) - {"archived", "pinned", "project", "gpu_observed"})
        for k, x in patch.items():
            if k == "project":
                t["project"] = clean(x, 100)
                t["project_id"] = project_id(t["project"])
            elif k == "description":
                t[k] = clean(x, 500)
                if not t[k]:
                    raise ValueError("A task description is required")
            elif k == "compute_type" and x in ("CPU", "GPU"):
                t[k] = x
            elif k == "pid_scope" and x == "wsl":
                t[k] = x
            elif k in ("gpu_model", "partition", "node"):
                t[k] = clean(x, 4096 if k == "node" else 100)
            elif k in ("gpu_count", "gpu_requested", "gpu_observed", "cpu_count", "cpu_requested"):
                if x is not None and (type(x) is not int or x < 0):
                    raise ValueError("Resource count must be a nonnegative integer")
                t[k] = x
            elif k in (
                "name",
                "platform",
                "ref",
                "unit",
                "note",
                "detail",
                "owner",
                "identity",
                "slurm_state",
                "reason",
                "monitor_error",
                "stage",
            ):
                t[k] = clean(x, {"name": 100, "unit": 16, "note": 500}.get(k, 160))
            elif k in (
                "current",
                "total",
                "rate_per_s",
                "elapsed_s",
                "estimated_s",
                "billed_seconds",
                "exit_code",
                "pid",
                "heartbeat_s",
                "progress_mtime",
                "etd_at",
                "started",
                "ended",
                "eta_at",
            ):
                if x is not None and (
                    type(x) not in (int, float)
                    or not math.isfinite(x)
                    or (x < 0 and k != "exit_code")
                ):
                    raise ValueError("Invalid number")
                t[k] = x
            elif k == "status" and x in STATES:
                t[k] = x
            elif k in ("pinned", "archived", "watch_pid", "slurm") and isinstance(x, bool):
                t[k] = x
            else:
                raise ValueError("Unsupported status or field")
        if patch.get("compute_type") == "CPU":
            if patch.get("gpu_model") or patch.get("gpu_count"):
                raise ValueError("Omit GPU fields for CPU tasks")
            t["gpu_count"] = 0
            t.pop("gpu_model", None)
        if t["status"] == "queued" and actor == "Agent":
            for resource in ("gpu", "cpu"):
                count = resource + "_count"
                if patch.get(count):
                    t[resource + "_requested"] = t[count]
                    t[count] = 0
        if create and actor == "Agent" and not t["description"]:
            raise ValueError(
                "Provide --description with the purpose and expected result of this task"
            )
        if (
            not t["name"]
            or not t["unit"]
            or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,100}", t["platform"])
        ):
            raise ValueError("Enter a task name, platform, and unit")
        if t["total"] is not None and (
            t["total"] <= 0 or (t["current"] is not None and t["current"] > t["total"])
        ):
            raise ValueError("Total must be positive and at least the completed amount")
        if t["archived"] and t["status"] not in FINAL:
            raise ValueError("Only finished tasks can be archived")
        if not ui:
            if patch.get("etd_at") is not None and (
                t["status"] != "queued" or not now < t["etd_at"] < 253402214400
            ):
                raise ValueError("Expected start must be a future time for a queued task")
            if t["status"] != "queued" or (t.get("etd_at") or 0) <= now:
                t["etd_at"] = None
                t["etd_source"] = None
            elif "etd_at" in patch:
                t["etd_source"] = actor.lower()
            if patch.get("started") is not None and (
                t["status"] == "queued" or not 0 < t["started"] <= now
            ):
                raise ValueError("Actual start must be a past time for a task that has started")
            if patch.get("ended") is not None and (
                t["status"] not in FINAL
                or not 0 < t["ended"] <= now
                or (t["started"] and t["ended"] < t["started"])
            ):
                raise ValueError("Actual finish must be after the start and no later than now")
            if t["status"] == "queued" and t.get("slurm_state") != "SUSPENDED":
                t["started"] = None
                t["started_source"] = None
                t["elapsed_s"] = 0
            elif (
                "elapsed_s" not in patch
                and t["started"]
                and (patch.get("started") is not None or patch.get("ended") is not None)
            ):
                t["elapsed_s"] = round((t.get("ended") or now) - t["started"], 3)
            elif "elapsed_s" not in patch and not create and prev["status"] == "running":
                t["elapsed_s"] = round(t["elapsed_s"] + max(0, now - prev["elapsed_at"]), 3)
            t["elapsed_at"] = now
            t["updated"] = now
            if patch.get("started") is not None:
                t["started_source"] = actor.lower()
            if t["status"] == "running" and not t["started"]:
                t["started"] = now - t["elapsed_s"]
            if t["status"] in FINAL and not t["ended"]:
                t["ended"] = now
            if "current" in patch and t["current"] is not None:
                samples = t["samples"]
                if samples and (t["current"] < samples[-1][1] or t["unit"] != prev["unit"]):
                    samples = []
                samples = [s for s in samples if now - s[0] <= 900]
                if not samples and "rate_per_s" not in patch:
                    t["rate_per_s"] = None
                if "rate_per_s" not in patch and samples:
                    s = next((s for s in samples if now - s[0] <= 120), samples[-1])
                    if now - s[0] >= 1:
                        t["rate_per_s"] = round((t["current"] - s[1]) / (now - s[0]), 6)
                if not samples or t["current"] != samples[-1][1] or now - samples[-1][0] > 10:
                    samples.append([now, t["current"], t["rate_per_s"]])
                t["samples"] = samples[-180:]
                t["progress_at"] = now
            if "rate_per_s" in patch:
                t["progress_at"] = now
            review_runtime(t, prev, patch, actor, now)
            if create or prev["status"] not in FINAL:
                billing.price(t, FILES.current[1], t["status"] in FINAL)
        t["revision"] += 1
        track = (
            "name",
            "project",
            "status",
            "description",
            "detail",
            "note",
            "current",
            "total",
            "unit",
            "stage",
            "reason",
            "slurm_state",
            "exit_code",
            "pinned",
            "archived",
            "monitor_error",
            "pid",
            "gpu_count",
            "gpu_requested",
            "gpu_observed",
            "cpu_count",
            "cpu_requested",
            "node",
            "estimated_s",
            "billed_seconds",
            "budget_cny",
            "cost_cny",
            "compute_type",
            "gpu_model",
            "partition",
            "etd_at",
            "etd_source",
            "started",
            "started_source",
            "eta_at",
            "eta_source",
        )
        delta = {k: t.get(k) for k in track if create or t.get(k) != prev.get(k)}
        event = None
        if (
            create
            or delta
            or (
                not silent and not patch and (not t["events"] or now - t["events"][-1]["at"] >= 300)
            )
        ):
            event = {
                "at": now,
                "time": iso(now),
                "revision": t["revision"],
                "actor": actor,
                "status": t["status"],
                "changes": delta,
            }
            t["events"] = (t["events"] + [event])[-20:]
        project = t.get("project") or "Unassigned"
        destination = task_files(project, uid) / "task.json"
        if create or path != destination:
            prepare_project(project)
            if destination.parent.exists():
                raise ValueError("Task folder already exists")
            if not create:
                # Both paths are confined to this project tree. Move the complete run, including its input.
                path.parent.rename(destination.parent)
            path = destination
            progress_path(uid, project).parent.mkdir(parents=True, exist_ok=True)
        atomic(path, t)
        if event:
            with record_path(LOGS["tasks"], project, uid).open("a", encoding="utf-8") as out:
                out.write(json.dumps(event, ensure_ascii=False) + "\n")
            if delta:
                info = dict(event, task=t["id"], name=t["name"], platform=t["platform"])
                previous = prev.get("project") or "Unassigned"
                changed = create or previous != project
                if changed and not create:
                    project_entry(previous, dict(info, action="detach"), t, True)
                project_entry(project, dict(info, action="attach" if changed else "update"), t)
        return t


def read_progress(t):
    """Only read a bounded, local per-run JSON file. No executable hooks or arbitrary paths."""
    path = progress_path(t["id"], t.get("project") or "Unassigned")
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 65536:
        return {}
    mtime = path.stat().st_mtime_ns
    if mtime == t.get("progress_mtime"):
        return {}
    r = read(path)
    if not isinstance(r, dict):
        raise ValueError("Invalid progress file")
    allowed = {"current", "total", "unit", "rate_per_s", "stage", "note", "eta_at", "gpu_count"}
    p = {k: v for k, v in r.items() if k in allowed}
    if p:
        p["progress_mtime"] = mtime
    return p


def sync_progress():
    for t in all_tasks(display=FILES.current[1]):
        if t["status"] in FINAL:
            continue
        try:
            patch = read_progress(t)
            if patch:
                edit(t["id"], patch, "Progress file", expected=t["revision"])
        except (OSError, ValueError):
            pass
