"""Agent/worker CLI, usable even when no browser is open."""

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import billing, reviews
from .configuration import FILES, platform_enabled
from .panel_paths import ROOT
from .project_log import TYPES as LOG_TYPES
from .records import (
    FINAL,
    LOGS,
    PROJECTS,
    STATES,
    all_projects,
    all_tasks,
    edit,
    include_accounting,
    key,
    progress_path,
    project_note,
    project_paths,
    read,
    read_progress,
    read_task,
    record_path,
    slug,
    task_files,
    taskpath,
)
from .reporting import change_report, reports, task_project_id
from .runtime import child_command, child_environment

if sys.stdout:
    sys.stdout.reconfigure(encoding="utf-8")


def write(v):
    if sys.stdout:
        print(json.dumps(v, ensure_ascii=False, indent=2), flush=True)


def heartbeat_stale(t, now):
    """Match Worktop's heartbeat test, independent of host and ETA freshness."""
    return (
        t["status"] not in FINAL
        and not t.get("slurm")
        and not t.get("watch_pid")
        and now - t["updated"] > (t.get("heartbeat_s") or 300)
    )


def brief(t, now=None):
    project = t.get("project") or "Unassigned"
    billing.price(t, FILES.current[1], t["status"] in FINAL)
    return {
        **{
            k: t.get(k)
            for k in (
                "id",
                "project",
                "platform",
                "ref",
                "name",
                "status",
                "archived",
                "updated",
                "heartbeat_s",
                "current",
                "total",
                "unit",
                "revision",
                "description",
                "compute_type",
                "gpu_model",
                "gpu_count",
                "gpu_requested",
                "cpu_count",
                "cpu_requested",
                "partition",
                "node",
                "estimated_s",
                "billing_unit",
                "hourly_rate_cny",
                "billed_seconds",
                "budget_cny",
                "cost_cny",
                "gpu_observed",
                "etd_at",
                "etd_source",
                "started",
                "started_source",
                "ended",
                "eta_at",
                "eta_source",
                "eta_checked_at",
            )
        },
        "heartbeat_stale": heartbeat_stale(t, time.time() if now is None else now),
        "archive": str(task_files(project, t["id"])),
        "log": str(record_path(LOGS["tasks"], project, t["id"])),
        "progress": str(progress_path(t["id"], project)),
    }


def default_project():
    explicit = os.environ.get("CODING_PANEL_PROJECT", "").strip()
    if explicit:
        return explicit
    cwd = Path.cwd().resolve()
    if cwd in (ROOT, ROOT.parent, Path.home(), Path(cwd.anchor)):
        return ""
    for folder in [cwd, *cwd.parents]:
        if (folder / ".git").exists():
            return folder.name
    return cwd.name


def run(uid, cmd):
    try:
        job = subprocess.Popen(cmd)
    except OSError:
        edit(uid, {"status": "failed", "note": "Could not start command"}, "Process monitor")
        raise
    edit(
        uid,
        {"status": "running", "pid": job.pid, "ref": str(job.pid), "note": "Process started"},
        "Process monitor",
    )
    while True:
        try:
            rc = job.wait(timeout=10)
        except subprocess.TimeoutExpired:
            rc = None
        t = read(taskpath(uid))
        if t["status"] in FINAL:
            return job.wait()
        try:
            patch = read_progress(t)
            if patch:
                edit(uid, patch, "Progress file", expected=t["revision"])
        except (OSError, ValueError):
            pass
        if rc is not None:
            edit(
                uid,
                {
                    "status": "done" if rc == 0 else "failed",
                    "exit_code": rc,
                    "note": "Process exited with code " + str(rc),
                },
                "Process monitor",
            )
            return rc
        edit(uid, {}, "Process monitor")


def main(argv=None):
    from . import assets, capacity

    parser = argparse.ArgumentParser(
        prog="bjmu-code-panel agent", description="Coding Panel local task records"
    )
    sp = parser.add_subparsers(dest="action", required=True)
    asset_commands = assets.arguments(sp)
    capacity.arguments(sp)
    scope = argparse.ArgumentParser(add_help=False)
    scope.add_argument("--project", metavar="NAME", help="Read only this exact project name")
    listing = sp.add_parser("list", parents=[scope], help="List tasks, including archived records")
    listing.add_argument(
        "--active", action="store_true", help="Exclude archived projects and tasks"
    )
    listing.add_argument(
        "--stale",
        action="store_true",
        help="Only active projects' unfinished tasks with an expired heartbeat, oldest first",
    )
    sp.add_parser("projects").add_argument(
        "--names-only", action="store_true", help="List project names without tasks or logs"
    )
    sp.add_parser("docs", help="List published documents in non-archived projects")
    doc = sp.add_parser(
        "doc-init",
        help="Create an HTML report with styles, scripts, data, images and local libraries",
    )
    doc.add_argument("--project", required=True)
    doc.add_argument("--title", required=True)
    sp.add_parser("reports")
    report = sp.add_parser(
        "report", help="Combine registered tasks without changing their execution"
    )
    report.add_argument("--id", dest="uid", required=True)
    report.add_argument("--name", required=True)
    report.add_argument("--description", required=True)
    report.add_argument("--members", nargs="+", required=True, metavar="TASK_ID")
    sp.add_parser("ungroup", help="Remove a report and keep each task").add_argument("uid")
    log = sp.add_parser("log", help="Add an Agent entry to the project log")
    log.add_argument("--project", required=True)
    log.add_argument(
        "--type",
        dest="kind",
        type=str.lower,
        choices=LOG_TYPES,
        default="result",
        help="Project log category (default: result). Use summary for a project-wide synthesis.",
    )
    log.add_argument("--task", metavar="TASK_ID", help="Link an existing task in this project")
    log.add_argument("--title", help="Optional heading for new, check or result. Omit for summary.")
    log.add_argument("--note", required=True)
    sp.add_parser("show", parents=[scope], help="Read one task by ID").add_argument("uid")
    review = sp.add_parser("review", help="Manage a review in the original Codex thread")
    operations = review.add_subparsers(dest="operation", required=True)
    operations.add_parser("due", help="Checks due in this conversation").add_argument(
        "--project", required=True
    )
    for op in ["status", "pause", "schedule", "claim", "complete"]:
        subcommand = operations.add_parser(op)
        subcommand.add_argument("uid")
        if op == "schedule":
            subcommand.add_argument("--at", help="Next check time (ISO with UTC offset)")
        if op in ("claim", "complete"):
            subcommand.add_argument("--ticket", required=op == "claim")
    for sub in ["register", "update", "heartbeat", "run", "_worker"]:
        q = sp.add_parser(sub)
        if sub in ["update", "heartbeat", "_worker"]:
            q.add_argument("uid")
        if sub in ["register", "run"]:
            q.add_argument("--no-review", action="store_true", help="Skip automatic Codex review")
            q.add_argument("--id", dest="uid", default=None)
            q.add_argument("--name", required=True)
            q.add_argument("--owner", default="Agent")
            q.add_argument("--heartbeat-s", type=int, default=180)
        if sub == "register":
            q.add_argument("--platform", "--device", default="local")
            q.add_argument("--ref", default="")
            q.add_argument("--watch-pid", type=int)
            q.add_argument("--slurm", action="store_true")
        if sub in ["register", "update", "run", "heartbeat"]:
            q.add_argument(
                "--description",
                required=sub in ("register", "run"),
                help="Task purpose and expected result",
            )
            q.add_argument(
                "--type",
                dest="compute_type",
                type=str.upper,
                choices=("CPU", "GPU"),
                help="CPU or GPU",
            )
            q.add_argument("--gpu-model", help="GPU model, e.g. A800. Omit for CPU")
            q.add_argument(
                "--gpus",
                type=int,
                dest="gpu_count",
                help="Total GPUs requested when queued, allocated when running",
            )
            q.add_argument(
                "--cpus", type=int, dest="cpu_count", help="Total CPU cores across all nodes"
            )
            q.add_argument("--partition", help="BJMU billing partition")
            q.add_argument("--node", help="Actual BJMU node name(s), comma separated")
            eta = q.add_mutually_exclusive_group()
            eta.add_argument(
                "--estimated-hours",
                type=float,
                help="Expected total runtime in hours, excluding queue time",
            )
            eta.add_argument(
                "--estimated-s",
                type=int,
                help="Expected total runtime in seconds, excluding queue time",
            )
            eta.add_argument(
                "--eta",
                help="Estimated finish as ISO local time or with UTC offset, or unknown to clear",
            )
            eta.add_argument("--remaining-s", type=int, help="Estimated seconds left at this check")
        if sub in ["register", "update", "run"]:
            q.add_argument("--project")
            for k in ["total", "current", "rate-per-s"]:
                q.add_argument("--" + k, type=float)
            for k in ["unit", "note", "detail", "stage"]:
                q.add_argument("--" + k)
        if sub in ["register", "update"]:
            q.add_argument("--status", choices=sorted(STATES))
            q.add_argument("--ended", help="Verified completion time of a finished task, ISO time")
            start = q.add_mutually_exclusive_group()
            start.add_argument("--etd", help="Expected start for a queued job, ISO time or unknown")
            start.add_argument(
                "--started", help="Verified actual start of an existing run, ISO time"
            )
        if sub == "update":
            q.add_argument("--exit-code", type=int)
        if sub == "run":
            q.add_argument("--detach", action="store_true")
        if sub in ["run", "_worker"]:
            q.add_argument("cmd", nargs=argparse.REMAINDER)
    args = vars(parser.parse_args(argv))
    action = args.pop("action")
    if action == "review":
        if args["operation"] == "due":
            write(reviews.due(args["project"]))
        else:
            write(reviews.command(**args))
        return 0
    no_review = args.pop("no_review", False)
    display = FILES.current[1]
    if action == "resources":
        write(capacity.query(**args))
        return 0
    if action in asset_commands:
        write(asset_commands[action](**args))
        return 0
    if action == "list":
        project = args["project"]
        tasks = all_tasks(project, display=display)
        now = time.time()
        if args["active"] or args["stale"]:
            hidden = {p["id"] for p in all_projects(project) if p.get("archived")}
            tasks = [t for t in tasks if not t.get("archived") and task_project_id(t) not in hidden]
        if args["stale"]:
            tasks = [t for t in tasks if heartbeat_stale(t, now)]
            tasks.sort(key=lambda t: t["updated"])
        include_accounting(tasks)
        write([brief(t, now) for t in tasks])
        return 0
    if action == "projects":
        if args["names_only"]:
            write(sorted((p.parent.name for p in project_paths()), key=str.casefold))
        else:
            visible_ids = None
            if not platform_enabled("bjmu", display):
                visible_ids = {t["id"] for t in all_tasks(display=display)}
            write(all_projects(visible_ids=visible_ids, journal=True))
        return 0
    if action in ("docs", "doc-init"):
        from . import documents

        write(documents.catalog() if action == "docs" else documents.create(**args))
        return 0
    if action == "reports":
        items = list(reports().values())
        if not platform_enabled("bjmu", display):
            visible_ids = {t["id"] for t in all_tasks(display=display)}
            items = [dict(r, members=[k for k in r["members"] if k in visible_ids]) for r in items]
            items = [r for r in items if len(r["members"]) >= 2]
        write(items)
        return 0
    if action in ("report", "ungroup"):
        write(change_report(**args))
        return 0
    if action == "log":
        p = project_note(**args)
        write(
            dict(
                project=p["name"],
                type=p["log_type"],
                task=args["task"],
                archive=str(PROJECTS / p["name"]),
                log=str(record_path(LOGS["projects"], p["name"])),
                updated=p["updated"],
            )
        )
        return 0
    for option, field in (
        ("etd", "etd_at"),
        ("started", "started"),
        ("ended", "ended"),
        ("eta", "eta_at"),
    ):
        stamp = args.pop(option, None)
        if stamp is None:
            continue
        if option in ("etd", "eta") and stamp.lower() == "unknown":
            args[field] = None
            continue
        if not any(c in stamp for c in ("T", " ")):
            raise ValueError(f"Use --{option} YYYY-MM-DDTHH:MM:SS with an optional UTC offset")
        args[field] = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    hours = args.pop("estimated_hours", None)
    if hours is not None:
        args["estimated_s"] = hours * 3600
    remaining = args.pop("remaining_s", None)
    if remaining is not None:
        if remaining <= 0:
            raise ValueError("Remaining seconds must be positive")
        args["eta_at"] = time.time() + remaining
    if action in ("register", "run") and not args.get("project") and not args.get("slurm"):
        args["project"] = default_project() or None
    uid = key(args.pop("uid", None) or slug())
    if action == "show":
        project = args["project"]
        path = taskpath(uid) if project is None else task_files(project, uid) / "task.json"
        t = read_task(path, project)
        if not t or not platform_enabled(t["platform"], display):
            raise ValueError("Record not found")
        include_accounting([t])
        billing.price(t, display, t["status"] in FINAL)
        write(dict(t, heartbeat_stale=heartbeat_stale(t, time.time())))
        return 0
    if action in ("run", "_worker"):
        command = args.pop("cmd")
        if command and command[0] == "--":
            command = command[1:]
        if not command:
            raise ValueError("Enter a command after --")
        if action == "_worker":
            return run(uid, command)
        detached = args.pop("detach")
        args.update(status="running", heartbeat_s=90, detail=args.get("detail") or "Local process")
    patch = {k: v for k, v in args.items() if v is not None or k in ("eta_at", "etd_at")}
    if "compute_type" not in patch:
        if patch.get("gpu_model") or patch.get("gpu_count"):
            patch["compute_type"] = "GPU"
        elif patch.get("gpu_count") == 0:
            patch["compute_type"] = "CPU"
    if action in ("register", "run") and not (patch.get("slurm") or patch.get("watch_pid")):
        if not patch.get("compute_type"):
            raise ValueError("Specify --type CPU or --type GPU with --gpu-model and --gpus")
        if patch["compute_type"] == "GPU" and (
            not patch.get("gpu_model", "").strip() or not patch.get("gpu_count")
        ):
            raise ValueError("A GPU task requires --gpu-model and a positive --gpus count")
    if action == "register":
        if not platform_enabled(patch["platform"], display):
            raise ValueError("BJMU HPC is disabled in config.json")
        if patch.get("watch_pid"):
            if patch["watch_pid"] <= 0 or patch.get("slurm"):
                raise ValueError("Invalid PID")
            if patch["platform"] == "local":
                patch["pid_scope"] = "wsl"
            patch.update(pid=patch["watch_pid"], ref=str(patch["watch_pid"]), watch_pid=True)
        if patch.get("slurm"):
            if patch["platform"] != "bjmu" or not patch["ref"].replace("_", "").isdigit():
                raise ValueError("Slurm jobs require --platform bjmu and --ref JOB_ID")
            uid = key("slurm-" + patch["ref"])
            existing = read(taskpath(uid))
            if existing:
                if (
                    "project" in patch
                    and (existing.get("project") or "Unassigned") != patch["project"]
                ):
                    raise ValueError(
                        "This job is registered in another project. Verify its identity before updating."
                    )
                # Re-attaching an existing job must not reset scheduler state.
                info = {
                    k: patch[k]
                    for k in (
                        "description",
                        "project",
                        "compute_type",
                        "gpu_model",
                        "gpu_count",
                        "cpu_count",
                        "partition",
                        "node",
                        "estimated_s",
                        "etd_at",
                        "started",
                        "eta_at",
                        "current",
                        "total",
                        "unit",
                        "rate_per_s",
                        "stage",
                        "note",
                    )
                    if k in patch
                }
                if existing["status"] not in FINAL:
                    existing = edit(uid, info, "Agent")
                write(brief(existing))
                return 0
    t = edit(uid, patch, "Agent", create=action in ("register", "run"))
    info = brief(t)
    if action in ("register", "run") and not no_review:
        info["review"] = reviews.register(t)
    write(info)
    if action == "run":
        if detached:
            flags = (
                (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
                if os.name == "nt"
                else 0
            )
            try:
                subprocess.Popen(
                    child_command("agent", "_worker", uid, "--", *command),
                    env=child_environment(),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    start_new_session=os.name != "nt",
                )
            except OSError:
                edit(
                    uid,
                    {"status": "failed", "note": "Background monitor did not start"},
                    "Process monitor",
                )
                raise
            return 0
        return run(uid, command)
    return 0
