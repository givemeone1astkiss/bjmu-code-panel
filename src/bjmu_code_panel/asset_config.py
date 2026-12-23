"""Validate and update asset definitions in the panel's annotated configuration."""

import json
import os
import re
import secrets
from pathlib import PurePosixPath

from .panel_paths import key


def directory(value):
    if (
        not isinstance(value, str)
        or not value.startswith("/")
        or ".." in value.split("/")
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError("Use an absolute Linux directory without '..'")
    path = str(PurePosixPath(value))
    if path == "/" or path.startswith("//"):
        raise ValueError("Specify an asset directory")
    return path


def normalized(value):
    return re.sub(r"[\s_-]+", "", value).casefold()


def parse(doc, routes):
    from .configuration import mapping, text

    mapping(doc, "assets", ("datasets", "models"))
    items = {}
    seen = set()
    names = set()
    for group in ("datasets", "models"):
        for uid, spec in mapping(doc.get(group, {}), "assets." + group).items():
            path = f"assets.{group}.{uid}"
            if key(uid) != uid.lower() or uid in items:
                raise ValueError(path + " must use a unique lowercase asset ID")
            mapping(spec, path, ("name", "description", "locations"))
            name = text(spec.get("name", ""), path + ".name", 120)
            desc = text(spec.get("description", ""), path + ".description", 1000)
            if not name or not desc:
                raise ValueError(path + " needs a name and description")
            identity = (group, normalized(name))
            if identity in names:
                raise ValueError(path + " duplicates another asset. Group copies under locations")
            names.add(identity)
            locations = []
            for host, paths in mapping(spec.get("locations", {}), path + ".locations").items():
                if host not in ("bjmu", "local") and host not in routes:
                    raise ValueError(f"{path}.locations refers to unknown server {host}")
                if not isinstance(paths, list):
                    paths = [paths]
                if not paths:
                    raise ValueError(path + " needs a directory for " + host)
                for item in paths:
                    try:
                        folder = directory(item)
                    except ValueError as e:
                        raise ValueError(
                            f"{path}.locations.{host} needs an absolute directory"
                        ) from e
                    if (host, folder) in seen:
                        raise ValueError(path + " repeats an asset location")
                    seen.add((host, folder))
                    locations.append(dict(platform=host, path=folder))
            if not locations:
                raise ValueError(path + " needs at least one location")
            items[uid] = dict(
                id=uid, kind=group[:-1], name=name, description=desc, locations=locations
            )
    return items


def replace_value(source, path, value):
    """Use the JSON decoder's offsets so other keys, comments and formatting survive."""
    from .configuration import plain_json

    mask = plain_json(source)
    decoder = json.JSONDecoder()

    def skip(i):
        while mask[i].isspace():
            i += 1
        return i

    def formatted(v, depth):
        if not isinstance(v, dict) or depth >= 4:
            return json.dumps(v, ensure_ascii=False)
        indent = "  " * (depth + 1)
        return (
            "{\n"
            + ",\n".join(
                indent + json.dumps(k, ensure_ascii=False) + ": " + formatted(x, depth + 1)
                for k, x in v.items()
            )
            + "\n"
            + "  " * depth
            + "}"
        )

    start = skip(0)
    for depth, field in enumerate(path):
        if mask[start] != "{":
            raise ValueError("Invalid asset settings")
        i = skip(start + 1)
        last = None
        while mask[i] != "}":
            k, i = decoder.raw_decode(mask, i)
            pos = skip(skip(i) + 1)
            _, end = decoder.raw_decode(mask, pos)
            if k == field:
                if depth == len(path) - 1:
                    return source[:pos] + formatted(value, depth + 1) + source[end:]
                start = pos
                break
            last = end
            i = skip(end)
            if mask[i] == ",":
                i = skip(i + 1)
        else:
            for sub in reversed(path[depth + 1 :]):
                value = {sub: value}
            new = json.dumps(field, ensure_ascii=False) + ": " + formatted(value, depth + 1)
            chunk = "\n" + "  " * (depth + 1) + new
            if last is not None:
                return source[:last] + "," + chunk + source[last:]
            return source[:i] + chunk + "\n" + "  " * depth + source[i:]
    raise ValueError("Invalid asset key")


def save(files, asset, previous):
    """Called under the shared writer lock, after rereading the latest file."""
    from .configuration import parse_config

    path = files.path
    original = files.contents
    if original is None:
        raise ValueError("Configuration unavailable")
    source = original.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in source else "\n"
    source = source.replace("\r\n", "\n")

    def fields(a):
        locations = {}
        for loc in a["locations"]:
            locations.setdefault(loc["platform"], []).append(loc["path"])
        return dict(
            name=a["name"],
            description=a["description"],
            locations={h: p[0] if len(p) == 1 else p for h, p in locations.items()},
        )

    prefix = ["assets", asset["kind"] + "s", asset["id"]]
    new = fields(asset)
    if previous is None:
        source = replace_value(source, prefix, new)
    else:
        old = fields(previous)
        if old == new:
            return
        for k in ("name", "description"):
            if old[k] != new[k]:
                source = replace_value(source, prefix + [k], new[k])
        for host, paths in new["locations"].items():
            if old["locations"].get(host) != paths:
                source = replace_value(source, prefix + ["locations", host], paths)
    content = source.replace("\n", newline).encode(
        "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
    )
    parse_config(content)
    tmp = path.with_name(".assets-" + secrets.token_hex(6) + ".tmp")
    try:
        with tmp.open("xb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        if path.read_bytes() != original:
            raise ValueError(
                "Configuration was edited during registration. Retry with the latest file"
            )
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    files.refresh()
