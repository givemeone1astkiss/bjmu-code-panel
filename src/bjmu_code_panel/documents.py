"""Project-local HTML reports and their sandboxed reader."""

import html
import secrets
import shutil
import threading
import time
from urllib.parse import quote, unquote

from .panel_paths import PACKAGE, component
from .records import (
    PROJECTS,
    iso,
    prepare_project,
    project_entry,
    project_folder,
    project_id,
    read,
    writing,
)

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".apng": "image/apng",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".gif": "image/gif",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
}
DATA_TYPES = {".json": "application/json; charset=utf-8", ".csv": "text/csv; charset=utf-8"}
# Opaque frames all share the string Origin: null. Give each article a distinct
# URL space. No CORS permission is needed on the public catalog or panel APIs.
_readers = {}
_reader_lock = threading.Lock()


def reader_url(url):
    directory, filename = url.rsplit("/", 1)
    with _reader_lock:
        scope = _readers.get(directory)
        if scope is None:
            scope = secrets.token_urlsafe(24)
            _readers[directory] = scope
    return "/reader/" + scope + "/" + filename


def reader_resource(path):
    scope, _, filename = path.removeprefix("/reader/").partition("/")
    with _reader_lock:
        directory = next((d for d, s in _readers.items() if s == scope), None)
    if not directory:
        raise ValueError("Unknown reader")
    target, mime = resource(directory + "/" + filename)
    return target, mime, "/reader/" + scope + "/"


def section(folder):
    """Directory-only projects may also publish documents. Invalid records fail closed."""
    if not folder.is_dir() or folder.resolve() != PROJECTS.resolve() / folder.name:
        return None
    record = folder / "project.json"
    if record.is_symlink():
        return None
    p = read(record, {})
    if not isinstance(p, dict) or p.get("archived"):
        return None
    root = folder / "doc"
    if not root.is_dir() or root.resolve() != folder.resolve() / "doc":
        return None
    return root


def entry(folder):
    preferred = folder / "index.html"
    if preferred.is_file() and not preferred.is_symlink():
        return preferred
    pages = [
        f
        for f in folder.iterdir()
        if f.suffix.lower() in (".html", ".htm") and f.is_file() and not f.is_symlink()
    ]
    return pages[0] if len(pages) == 1 else None


def catalog(reader=False):
    groups = []
    for folder in sorted(PROJECTS.iterdir(), key=lambda f: f.name.casefold()):
        try:
            root = section(folder)
            if root is None:
                continue
            pages = []
            for article in sorted(root.iterdir(), key=lambda f: f.name.casefold()):
                if not article.is_dir() or article.resolve() != root.resolve() / article.name:
                    continue
                page = entry(article)
                if not page:
                    continue
                src = "/docs/" + "/".join(
                    quote(s, safe="") for s in (folder.name, article.name, page.name)
                )
                item = dict(title=article.name, url=src, revision=str(page.stat().st_mtime_ns))
                if reader:
                    item["reader"] = reader_url(src)
                pages.append(item)
            if pages:
                groups.append(dict(id=project_id(folder.name), name=folder.name, documents=pages))
        except (OSError, ValueError, RuntimeError):
            continue
    return groups


def resource(path):
    parts = [component(unquote(x, errors="strict")) for x in path.removeprefix("/docs/").split("/")]
    if len(parts) < 3:
        raise ValueError("Missing document")
    root = section(project_folder(parts[0]))
    if root is None:
        raise ValueError("Project not available")
    article = root / parts[1]
    if not article.is_dir() or article.resolve() != root.resolve() / parts[1]:
        raise ValueError("Missing document")
    page = entry(article)
    target = article.joinpath(*parts[2:])
    suffix = target.suffix.lower()
    mime = TYPES.get(suffix)
    if len(parts) > 3 and parts[2] == "data":
        mime = mime or DATA_TYPES.get(suffix)
    if (
        not page
        or not mime
        or target.resolve() != article.resolve().joinpath(*parts[2:])
        or not target.is_file()
        or target.is_symlink()
    ):
        raise ValueError("Missing document file")
    if suffix in (".html", ".htm") and target != page:
        raise ValueError("Not a document")
    return target, mime


def create(project, title):
    project = component(project.strip())
    title = component(title.strip())
    if max(len(project), len(title)) > 100:
        raise ValueError("Use names up to 100 characters")
    template = PACKAGE / "templates" / "document"
    text = (template / "index.html").read_text(encoding="utf-8")
    text = text.replace("__PROJECT__", html.escape(project)).replace(
        "__TITLE__", html.escape(title)
    )
    with writing():
        if read(project_folder(project) / "project.json", {}).get("archived"):
            raise ValueError("Restore the archived project before adding a document")
        path = prepare_project(project).parent / "doc" / title
        if path.exists():
            raise ValueError("Document already exists. Edit its index.html")
        path.mkdir()
        for folder in ("images", "data", "libs"):
            (path / folder).mkdir()
        for name in ("style.css", "script.js"):
            shutil.copyfile(template / name, path / name)
        (path / "index.html").write_text(text, encoding="utf-8")
        now = time.time()
        project_entry(
            project,
            dict(
                at=now,
                time=iso(now),
                actor="Agent",
                action="document",
                note="Document created · " + title,
            ),
        )
    return dict(
        project=project,
        title=title,
        document=str(path / "index.html"),
        script=str(path / "script.js"),
        images=str(path / "images"),
        data=str(path / "data"),
        libs=str(path / "libs"),
    )
