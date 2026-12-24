"""Shared asset descriptions and storage locations, sourced only from config.json."""

import json

from .asset_config import directory, normalized
from .asset_config import save as save_definition
from .configuration import CONFIG, FILES, platform_enabled
from .records import clean, key, writing


def revision(display):
    # Browser polls only need a change indicator. Fetch the list on the Assets tab.
    return str(hash(json.dumps(display["assets"], ensure_ascii=False)))


def catalog(display):
    """Return independent location records without accessing any registered path."""

    def place(loc):
        return dict(loc, distro=CONFIG["wsl"] if loc["platform"] == "local" else "")

    result = []
    for item in display["assets"].values():
        locations = [
            place(loc) for loc in item["locations"] if platform_enabled(loc["platform"], display)
        ]
        if locations:
            result.append(dict(item, locations=locations))
    return result


def summary(item, display):
    def location(loc):
        host = loc["platform"]
        meta = display["platforms" if host in ("local", "bjmu") else "servers"].get(host, {})
        return dict(loc, device=meta.get("name") or host)

    return dict(item, locations=[location(loc) for loc in item["locations"]])


def search(query="", kind=None, platform=None):
    display = FILES.current[1]
    tokens = [normalized(q) for q in query.split()]
    results = []
    for asset in catalog(display):
        if kind and kind != asset["kind"]:
            continue
        if platform and not any(loc["platform"] == platform for loc in asset["locations"]):
            continue
        item = summary(asset, display)
        words = [item["id"], item["name"], item["description"], item["kind"]]
        for loc in item["locations"]:
            words.extend([loc["platform"], loc["device"], loc["distro"], loc["path"]])
        haystack = normalized(" ".join(words))
        if all(q in haystack for q in tokens):
            results.append(item)
    return sorted(results, key=lambda a: a["name"].casefold())


def register(uid, platform, path, kind=None, name=None, description=None):
    uid = key(uid).lower()
    loc = dict(platform=platform, path=directory(path))
    if name is not None:
        name = clean(name, 120)
    if description is not None:
        description = clean(description, 1000)
    with writing():
        FILES.refresh()
        routes, display, warning = FILES.current
        if warning and not warning.startswith("config.json · Restart"):
            raise ValueError(warning)
        if not platform_enabled(platform, display):
            raise ValueError("BJMU HPC is disabled in config.json")
        if platform not in ("local", "bjmu") and platform not in routes:
            raise ValueError(
                "Unknown platform. Use local, bjmu, or an SSH server ID from config.json"
            )
        data = display["assets"]
        # A second location for a known asset retains the original ID and description.
        if kind and name:
            match = next(
                (
                    a
                    for a in data.values()
                    if a["kind"] == kind and normalized(a["name"]) == normalized(name)
                ),
                None,
            )
            if match and match["id"] != uid:
                if uid in data:
                    raise ValueError("This asset name already belongs to another ID")
                uid = match["id"]
                name = description = None
        previous = data.get(uid)
        if previous:
            if kind and kind != previous["kind"]:
                raise ValueError("This ID already belongs to another category")
            asset = dict(previous, locations=list(previous["locations"]))
            if name:
                asset["name"] = name
            if description:
                asset["description"] = description
        else:
            if kind not in ("dataset", "model") or not name or not description:
                raise ValueError("A new asset needs --kind, --name and --description")
            asset = dict(id=uid, kind=kind, name=name, description=description, locations=[])
        for other in data.values():
            if other["id"] == uid:
                continue
            if loc in other["locations"]:
                raise ValueError("Location already registered as " + other["id"])
            if (
                name
                and other["kind"] == asset["kind"]
                and normalized(other["name"]) == normalized(name)
            ):
                raise ValueError("Name already registered as " + other["id"])
        if loc not in asset["locations"]:
            asset["locations"].append(loc)
        save_definition(FILES, asset, previous)
        display = FILES.current[1]
        return summary(next(a for a in catalog(display) if a["id"] == uid), display)


def arguments(sp):
    find = sp.add_parser(
        "assets", help="Find a dataset or model by name, description, device or path"
    )
    find.add_argument("query", nargs="?", default="")
    find.add_argument("--platform")
    add = sp.add_parser(
        "asset-add", help="Register a dataset or model, or add a storage location using its ID"
    )
    for cmd in (find, add):
        cmd.add_argument("--kind", choices=("dataset", "model"))
    add.add_argument("--id", dest="uid", required=True)
    add.add_argument("--platform", required=True)
    add.add_argument("--path", required=True)
    add.add_argument("--name")
    add.add_argument("--description")
    return {"assets": search, "asset-add": register}
