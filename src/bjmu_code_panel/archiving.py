"""Worktop deletion is scoped to archived records and serialized with agent writes."""

import secrets
import time

from .records import (
    FINAL,
    atomic,
    iso,
    project_by_id,
    project_entry,
    project_folder,
    project_id,
    read,
    task_files,
    task_reference,
    taskpath,
    writing,
)
from .reporting import removing_members


def checked_task(path):
    uid = path.parent.name
    project = path.parents[2].name
    if path.is_symlink() or path.parent != task_files(project, uid):
        raise ValueError("Invalid task path")
    task = read(path)
    if not task or task["id"] != uid or (task.get("project") or "Unassigned") != project:
        raise ValueError("Invalid or missing task record")
    if task["status"] not in FINAL:
        raise ValueError("Wait until all tasks have ended before deleting.")
    return task


def delete_task(uid, created, revision):
    if not isinstance(uid, str) or type(revision) is not int or type(created) not in (int, float):
        raise ValueError("Invalid task deletion request")
    with writing():
        path = taskpath(uid)
        task = checked_task(path)
        if (
            task["id"] != uid
            or task.get("archived") is not True
            or task["created"] != created
            or task["revision"] != revision
        ):
            raise ValueError("Task changed or is not archived. Refresh and try again.")
        name = path.parents[2].name
        metadata = project_folder(name) / "project.json"
        if metadata.is_symlink():
            raise ValueError("Invalid project record")
        project = read(metadata)
        if (
            not project
            or project.get("archived")
            or project["id"] != project_id(name)
            or project["name"] != name
            or project["tasks"].get(uid) != task_reference(uid)
        ):
            raise ValueError("Restore the project or refresh before deleting a task.")
        now = time.time()
        event = dict(
            at=now,
            time=iso(now),
            actor="Worktop",
            action="detach",
            task=uid,
            name=task["name"],
            status=task["status"],
        )
        # Only the record is removed. Never follow paths in a task or delete its artifacts.
        with removing_members({uid}):
            path.unlink()
            try:
                project_entry(name, event, task, detach=True)
            except Exception:
                atomic(path, task)
                atomic(metadata, project)
                raise
        return {"id": uid}


def delete_project(pid, updated):
    if not isinstance(pid, str) or type(updated) not in (int, float):
        raise ValueError("Invalid project deletion request")
    with writing():
        project = project_by_id(pid)
        if not project or project.get("archived") is not True or project["updated"] != updated:
            raise ValueError("Project changed or is not archived. Refresh and try again.")
        folder = project_folder(project["name"])
        ids = {checked_task(path)["id"] for path in folder.glob("tasks/*/task.json")}
        if ids != set(project["tasks"]):
            raise ValueError("Check missing or unexpected task records before deleting.")
        # One same-volume rename removes tasks, logs and documents from every catalog.
        trash = project_folder(".trash")
        if folder == trash or (trash / "project.json").exists():
            raise ValueError("Project trash folder is unavailable")
        trash.mkdir(exist_ok=True)
        target = trash / f"{time.strftime('%Y%m%d-%H%M%S')}-{pid}-{secrets.token_hex(5)}"
        with removing_members(ids):
            folder.rename(target)
        return {"id": pid}
