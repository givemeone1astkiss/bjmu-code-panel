"""Coding Panel localhost service. No command, credential or arbitrary path API."""

import http.client
import http.server
import json
import os
import secrets
import signal
import threading
import time
from urllib.parse import urlsplit

from . import assets, bjmu, documents
from .archiving import delete_project, delete_task
from .collect import interval, retry_offline, route_tag, same_laptop_source, start, targets
from .configuration import CONFIG, CONFIG_DIR, FILES, platform_enabled
from .records import (
    DATA,
    LOGS,
    PROJECTS,
    RES,
    all_projects,
    all_tasks,
    archive_project,
    atomic,
    edit,
    project_by_id,
    project_folder,
    read,
    taskpath,
)
from .reporting import prepare_reports, task_project_id, update_report_tasks
from .updates import Versions

PORT = int(CONFIG["port"])
HOST = "127.0.0.1:" + str(PORT)
URL = "http://" + HOST
PAGE = DATA / "index.html"
STOP = threading.Event()
TOKEN = secrets.token_urlsafe(32)
BOOT = time.time()
VERSIONS = Versions()

# Normalize earlier system labels in the API response only. Never rewrite task files or notes.
OLD_LABELS = {
    "unit": {"项": "items", "阶段": "stages"},
    "actor": {"工作台": "Worktop", "进程监控": "Process monitor", "进度文件": "Progress file"},
    "reason": {
        "用户暂挂": "Held by user",
        "管理员暂挂": "Held by admin",
        "等待调度优先级": "Waiting for priority",
        "等待资源": "Waiting for resources",
        "等待前置作业": "Waiting on job",
        "前置条件未满足": "Dependency unmet",
        "用户资源限额": "User quota reached",
        "内存不足": "Out of memory",
        "超过时限": "Time limit reached",
        "已离队，等待 sacct 确认": "Left queue, awaiting sacct",
        "进程已退出或 PID 已变更，等待 Agent 确认": "Process exited or PID changed. Awaiting Agent confirmation.",
    },
}


def normalize_labels(record):
    for field, values in OLD_LABELS.items():
        if record.get(field) in values:
            record[field] = values[record[field]]
    if record.get("stage") == "验收完成":
        record["stage"] = "Verified"


def snapshot(view=None):
    ts = time.time()
    routes, display, warning = FILES.current
    shared = dict(
        now=ts,
        display={k: v for k, v in display.items() if k != "assets"},
        config_warning=warning,
        service="Coding Panel",
        token=TOKEN,
    )
    cluster_off = not platform_enabled("bjmu", display)
    if cluster_off:
        public = shared["display"]
        public["platforms"] = dict(display["platforms"], bjmu={"enabled": False})
        for field in ("cluster", "partitions", "nodes"):
            public.pop(field, None)
        public.pop("taskNames", None)
    if view == "assets":
        return dict(shared, assets=assets.catalog(display))
    if view == "doc":
        return dict(shared, documents=documents.catalog(reader=True))
    rows = all_tasks(display=display)
    visible_ids = {t["id"] for t in rows} if cluster_off else None
    if cluster_off:
        public["taskNames"] = {k: v for k, v in display["taskNames"].items() if k in visible_ids}
    projects = all_projects(visible_ids=visible_ids, journal=view != "resources")
    for task in rows:
        task["project_id"] = task_project_id(task)
    hidden = {p["id"] for p in projects if p.get("archived")}
    if view:
        rows = [t for t in rows if t["project_id"] not in hidden]
    if view == "overview":
        for task in rows:
            task.pop("samples", None)
            if task.get("archived"):
                task["events"] = task["events"][-1:]
        projects = [
            dict(id=p["id"], name=p["name"], archived=True, updated=p["updated"])
            if p.get("archived")
            else dict(id=p["id"], name=p["name"], events=p.get("events", []))
            for p in projects
        ]
    if view != "resources":
        for record in rows + projects:
            normalize_labels(record)
            for event in record.get("events", []):
                normalize_labels(event)
                if event.get("changes"):
                    normalize_labels(event["changes"])
    resources = []
    for h in targets(routes, display):
        try:
            v = read(RES / (h + ".json"), {})
        except (OSError, ValueError):
            v = {}
        if h == "local" and v.get("sampled") and not same_laptop_source(v):
            v = {}
        if h in routes and v.pop("_route", None) != route_tag(h, routes[h]):
            v = {}
        v.pop("port", None)  # Older SSH caches included connection metadata.
        if h == "bjmu":
            v.update(bjmu.login_snapshot(display["cluster"], BOOT))
            accounting = v.pop("accounting", {})
            for task in rows:
                if task.get("slurm") and task["status"] == "done" and not task.get("started"):
                    entry = accounting.get(task["ref"], {})
                    if entry.get("created") == task["created"] and entry.get("started"):
                        for name in ("started", "ended", "elapsed_s"):
                            task[name] = entry[name]
            for part in v.get("partitions", []):
                if part.get("name") == "未分区":
                    part["name"] = "__unassigned__"
        v.update(host=h, interval=interval(h, display))
        if max(v.get("sampled", 0), v.get("attempt", 0)) < BOOT:
            v.update(online=False, loading=True)
            v.pop("error", None)
            v.pop("retry", None)
            v.pop("failures", None)
        elif not v.get("sampled"):
            v.setdefault("online", False)
            v.setdefault("loading", not v.get("error"))
        elif not v.get("stale") and ts - v["sampled"] > max(v["interval"] * 2.5, 25):
            if v.get("online"):
                v.update(error="Waiting for new data", online=False)
        resources.append(v)
    if view == "resources":
        names = [dict(id=t["id"], name=t["name"], project=t.get("project")) for t in rows]
        return dict(shared, tasks=names, resources=resources)
    reports = prepare_reports(rows, resources, display, hidden)
    if view == "overview":
        keys = (
            "host",
            "online",
            "loading",
            "sampled",
            "interval",
            "attempt",
            "error",
            "retry",
            "stale",
            "failures",
        )
        resources = [{k: r[k] for k in keys if k in r} for r in resources]
    else:
        shared.update(archive=str(PROJECTS), asset_revision=assets.revision(display))
    return dict(
        shared,
        resources=resources,
        tasks=rows,
        projects=projects,
        reports=reports,
        project_root=str(PROJECTS),
    )


def open_project(pid):
    # Only local project IDs are accepted. Explorer never receives a client-supplied path.
    if not isinstance(pid, str):
        raise ValueError("Invalid project ID")
    root = PROJECTS.resolve()
    folder = root
    if pid:
        doc = project_by_id(pid)
        if not doc:
            raise ValueError("Project record not found")
        folder = project_folder(doc["name"])
    if not folder.is_dir():
        raise ValueError("Project folder not found")
    try:
        os.startfile(str(folder), "open")
    except (OSError, AttributeError, NotImplementedError) as e:
        raise ValueError("Could not open the project folder in File Explorer") from e
    return dict(id=pid)


def action(payload):
    op = payload.get("action")
    if op == "openConfig":
        if set(payload) != {"action"}:
            raise ValueError("Invalid configuration folder request")
        if not FILES.path.is_file() or FILES.path.parent != CONFIG_DIR:
            raise ValueError("Configuration folder not found")
        try:
            os.startfile(str(CONFIG_DIR), "open")
        except (OSError, AttributeError, NotImplementedError) as e:
            raise ValueError("Could not open the configuration folder in File Explorer") from e
        return dict(id="config")
    if op == "openProject":
        if payload.keys() - {"action", "project"}:
            raise ValueError("Invalid project request")
        return open_project(payload.get("project", ""))
    if op == "archiveProject":
        if set(payload) != {"action", "project", "value"}:
            raise ValueError("Invalid project archive request")
        return archive_project(payload["project"], payload["value"])
    if op == "deleteTask":
        if set(payload) != {"action", "id", "created", "revision"}:
            raise ValueError("Invalid task deletion request")
        return delete_task(payload["id"], payload["created"], payload["revision"])
    if op == "deleteProject":
        if set(payload) != {"action", "project", "updated"}:
            raise ValueError("Invalid project deletion request")
        return delete_project(payload["project"], payload["updated"])
    # The web client can only change existing archives.
    if op in ("pin", "archive") and "report" in payload:
        if set(payload) != {"action", "report", "members", "value"}:
            raise ValueError("Invalid report action")
        return update_report_tasks(
            payload["report"],
            payload["members"],
            "pinned" if op == "pin" else "archived",
            payload["value"],
        )
    if op in ["pin", "archive", "update"]:
        if op == "update":
            p = {
                k: payload[k]
                for k in ["status", "current", "note", "total", "stage", "unit"]
                if k in payload
            }
        else:
            p = {"pinned" if op == "pin" else "archived": payload["value"]}
        if not p:
            raise ValueError("Enter changes to save")
        uid = payload["id"]
        old = read(taskpath(uid))
        if not old or not platform_enabled(old["platform"], FILES.current[1]):
            raise ValueError("Task not found")
        if "status" in p and (
            old.get("slurm") or old.get("watch_pid") or "pid" in old and old["status"] == "running"
        ):
            raise ValueError("The monitor manages this job status")
        return edit(uid, p, "Worktop", expected=payload.get("revision"))
    raise ValueError("Unknown action")


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, value, mime="application/json; charset=utf-8", document=""):
        if not isinstance(value, bytes):
            value = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(value)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN" if document else "DENY")
        if document:
            self.send_header("Referrer-Policy", "no-referrer")
            scope = URL + document
            # The reader may run its own scripts, without a same-origin grant.
            # A stand-alone SVG, CSV or other subresource gets no script privileges.
            if mime.startswith("text/html"):
                policy = (
                    f"default-src 'none'; sandbox allow-scripts; script-src {scope} 'unsafe-inline'; "
                    f"connect-src {scope}data/; style-src {scope} 'unsafe-inline'; "
                    f"img-src {scope} data: blob:; font-src {scope} data:; "
                    f"base-uri 'none'; form-action 'none'; frame-ancestors {URL}"
                )
            else:
                policy = (
                    "default-src 'none'; sandbox; style-src 'unsafe-inline'; frame-ancestors 'none'"
                )
                if self.headers.get("Origin") == "null":
                    self.send_header("Access-Control-Allow-Origin", "null")
            self.send_header("Content-Security-Policy", policy)
            self.send_header("X-DNS-Prefetch-Control", "off")
            self.send_header(
                "Permissions-Policy",
                "camera=(), microphone=(), geolocation=(), clipboard-read=(), clipboard-write=()",
            )
        else:
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        try:
            self.wfile.write(value)
        except OSError:
            pass

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            return self.send(403, {})
        path = urlsplit(self.path).path
        if path == "/":
            return self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if path == "/api/snapshot":
            view = self.headers.get("X-Panel-View")
            if view in ("overview", "resources", "doc", "assets"):
                since = self.headers.get("X-Panel-Since")
                return self.send(200, VERSIONS.response(view, snapshot(view), since))
            return self.send(200, snapshot())
        if path == "/api/docs":
            return self.send(200, documents.catalog(reader=True))
        if path.startswith(("/docs/", "/reader/")):
            try:
                if path.startswith("/docs/"):
                    # Stable document links from the CLI enter the same scoped reader.
                    target, mime = documents.resource(path)
                    if not mime.startswith("text/html"):
                        return self.send(404, {})
                    self.send_response(302)
                    self.send_header("Location", documents.reader_url(path))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                target, mime, scope = documents.reader_resource(path)
                return self.send(200, target.read_bytes(), mime, document=scope)
            except (OSError, ValueError, RuntimeError):
                return self.send(404, {})
        if path == "/api/assets":
            display = FILES.current[1]
            return self.send(
                200, dict(revision=assets.revision(display), assets=assets.catalog(display))
            )
        if path == "/api/health":
            return self.send(200, dict(service="Coding Panel", pid=os.getpid()))
        return self.send(404, {})

    def do_POST(self):
        if (
            self.headers.get("Host") != HOST
            or self.headers.get("Origin") != URL
            or not secrets.compare_digest(self.headers.get("X-Panel", "").encode(), TOKEN.encode())
        ):
            return self.send(403, {})
        if self.path != "/api/actions":
            return self.send(404, {})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16384:
                raise ValueError("Invalid request size")
            doc = json.loads(self.rfile.read(size))
            if not isinstance(doc, dict):
                raise ValueError("Invalid request")
            if doc.get("action") == "stop":
                self.send(200, dict(ok=True))
                STOP.set()
                return
            if doc.get("action") == "retryOffline":
                if set(doc) != {"action"}:
                    raise ValueError("Unexpected retry options")
                return self.send(200, dict(ok=True, requested=retry_offline()))
            t = action(doc)
            return self.send(200, dict(ok=True, id=t["id"]))
        except (ValueError, KeyError, TypeError) as e:
            return self.send(400, dict(error=str(e)[:120]))
        except OSError:
            return self.send(500, dict(error="Could not save the task record"))


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def serve():
    with Server(("127.0.0.1", PORT), Handler) as srv:
        from .build import build

        build(PORT, PAGE)
        srv.timeout = 0.35
        signal.signal(signal.SIGTERM, lambda *_: STOP.set())
        threads = start(STOP)
        atomic(
            DATA / "service.json",
            {
                "pid": os.getpid(),
                "url": URL,
                "port": PORT,
                "started": time.time(),
                "logs": {k: str(v) for k, v in LOGS.items()},
            },
        )
        try:
            while not STOP.is_set():
                srv.handle_request()
        finally:
            STOP.set()
            for t in threads:
                t.join(5)
            (DATA / "service.json").unlink(missing_ok=True)


def call(path, body=None, token="", *, view=None):
    headers = {"X-Panel": token, "Origin": URL, "Content-Type": "application/json"}
    if view:
        headers["X-Panel-View"] = view
    # Use the fixed local endpoint directly. Building a general URL opener for each
    # CLI request also initializes the system certificate store on Windows.
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=2)
    try:
        data = json.dumps(body).encode() if body is not None else None
        connection.request("POST" if data is not None else "GET", path, data, headers)
        response = connection.getresponse()
        if response.status != 200:
            raise OSError(f"Panel request failed (HTTP {response.status})")
        return json.load(response)
    except http.client.HTTPException as exc:
        raise OSError("Invalid response from local Panel service") from exc
    finally:
        connection.close()
