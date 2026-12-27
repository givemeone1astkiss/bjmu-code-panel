"""Paths shared by the service, the task writer and the asset registry."""

import os
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
PROBES = PACKAGE / "probes"
ROOT = Path(os.environ.get("CODING_PANEL_HOME") or Path.cwd()).resolve()
DATA = Path(os.environ.get("CODING_PANEL_DATA", ROOT / "data")).resolve()
CONFIG_DIR = ROOT if DATA == ROOT / "data" else DATA
DEFAULT_LOGS = {
    "projects": "projects/{project}/events.jsonl",
    "tasks": "{projectDir}/tasks/{id}/events.jsonl",
    "progress": "{task}/progress.json",
    "reports": "data/reports.jsonl",
    "service": "data/service.log",
}


def key(s):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", str(s)) or re.fullmatch(
        r"(?i:con|nul|aux|prn|com\d|lpt\d)", str(s)
    ):
        raise ValueError("Invalid record ID. Use letters, digits, hyphens, or underscores.")
    return str(s)


def component(value):
    """A human-readable single folder name, including spaces and Unicode."""
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or value.endswith(".")
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', value)
        or re.fullmatch(r"(?i:con|nul|aux|prn|com\d|lpt\d)", value.split(".", 1)[0])
    ):
        raise ValueError("Use a valid folder name without path separators")
    return value


def log_paths(settings):
    paths = {}
    for name, default in DEFAULT_LOGS.items():
        value = settings.get(name, default)
        if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
            raise ValueError("logs." + name + " needs a valid path. Use forward slashes")
        if name == "tasks":
            value = value.replace("{projectDir}", str(paths["projects"].parent))
        if name == "progress":
            value = value.replace("{task}", str(paths["tasks"].parent))
        path = Path(value)
        if not path.is_absolute():
            if path.drive or path.root:
                raise ValueError("logs." + name + " requires a full drive path or a relative path")
            if path.parts[:1] == ("data",):
                path = DATA.joinpath(*path.parts[1:])
            else:
                path = CONFIG_DIR / path
        path = Path(os.path.normpath(path))
        raw = str(path)
        if any(c in raw.replace("{id}", "").replace("{project}", "") for c in '{}*?"<>|'):
            raise ValueError("Invalid path or placeholder in logs." + name)
        if name == "projects":
            if (
                raw.count("{project}") != 1
                or path.parent.name != "{project}"
                or "{id}" in raw
                or path.suffix.lower() != ".jsonl"
            ):
                raise ValueError("logs.projects must end in /{project}/<filename>.jsonl")
        elif name == "tasks":
            if (
                path.parent != paths["projects"].parent / "tasks" / "{id}"
                or path.suffix.lower() != ".jsonl"
                or "{" in path.name
            ):
                raise ValueError("logs.tasks must use {projectDir}/tasks/{id}/<filename>.jsonl")
        elif name == "progress":
            if (
                raw.count("{id}") != 1
                or path.suffix.lower() != ".json"
                or path == paths["tasks"].with_name("task.json")
                or path == paths["tasks"].with_name("timer.json")
            ):
                raise ValueError("logs.progress needs a separate JSON file for each {task} or {id}")
        elif "{" in raw or path.suffix.lower() != (".log" if name == "service" else ".jsonl"):
            raise ValueError("Invalid log filename in logs." + name)
        paths[name] = path
    return paths


def record_path(template, project, uid=None):
    path = str(template)
    if uid is not None:
        path = path.replace("{id}", key(uid))
    return Path(path.replace("{project}", component(project)))
