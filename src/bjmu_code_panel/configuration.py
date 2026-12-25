"""Local panel settings. Only display metadata is included in browser snapshots."""

import ipaddress
import json
import math
import re
import threading

from . import asset_config
from .panel_paths import CONFIG_DIR, DEFAULT_LOGS, log_paths

PLATFORMS = {"local": ("Laptop", 5, 3), "ssh": ("SSH Server", 20, 10), "bjmu": ("BJMU HPC", 60, 30)}
# Match whole strings first so comment delimiters and commas in a value stay intact.
STRING = r'"(?:\\.|[^"\\])*"'
COMMENTS = re.compile(STRING + r"|#[^\r\n]*|//[^\r\n]*|/\*.*?\*/", re.DOTALL)
TRAILING = re.compile(STRING + r"|,(?=\s*[\]}])", re.DOTALL)


def plain_json(source):
    def blank(m):
        token = m[0]
        return token if token.startswith('"') else re.sub(r"[^\r\n]", " ", token)

    return TRAILING.sub(blank, COMMENTS.sub(blank, source))


def parse_config(raw):
    def reject(value):
        raise ValueError("Invalid number " + value)

    source = plain_json(raw.decode("utf-8-sig"))
    return validate(json.loads(source, object_pairs_hook=unique, parse_constant=reject))


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError(f"Duplicate key: {k}")
        result[k] = v
    return result


def mapping(v, where, allowed=None):
    if not isinstance(v, dict):
        raise ValueError(where + " must be a JSON object")
    if allowed is not None:
        for k in v:
            if k not in allowed:
                raise ValueError(f"Unknown field: {where}.{k}")
    return v


def text(v, where, limit=80):
    if not isinstance(v, str) or len(v) > limit or any(ord(c) < 32 for c in v):
        raise ValueError(f"{where} must be one line of up to {limit} characters")
    return v.strip()


def valid_server_id(name):
    return (
        isinstance(name, str)
        and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,55}", name))
        and not name.endswith(".")
    )


def address(value):
    if not isinstance(value, str) or "%" in value:
        raise ValueError("The address must be an IP address or hostname")
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        if len(value) > 253 or not all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", s)
            for s in value.split(".")
        ):
            raise ValueError("The address must be an IP address or hostname")
        return value


def description(item, where):
    return {
        "name": text(item.get("name", ""), where + ".name", 40),
        "note": text(item.get("note", ""), where + ".note", 160),
    }


def hourly_rate(value, where):
    if type(value) not in (float, int) or value < 0 or not math.isfinite(value):
        raise ValueError(f"{where} must be a nonnegative hourly rate in CNY")
    return value


def priced_label(item, where):
    label = description(item, where)
    if "hourlyRate" in item:
        label["hourlyRate"] = hourly_rate(item["hourlyRate"], where + ".hourlyRate")
    if "billingUnit" in item:
        if item["billingUnit"] not in ("host", "cpu", "gpu"):
            raise ValueError(f"{where}.billingUnit must be host, cpu or gpu")
        label["billingUnit"] = item["billingUnit"]
    return label


def servers(doc):
    routes, labels = {}, {}
    seen = {"bjmu", "local", "ssh"}
    for host, item in mapping(doc, "servers").items():
        if (
            not valid_server_id(host)
            or host.lower() in seen
            or re.fullmatch(r"(?i:con|nul|aux|prn|com\d|lpt\d)", host.split(".")[0])
        ):
            raise ValueError("Invalid, duplicate, or reserved server ID")
        seen.add(host.lower())
        mapping(
            item, host, ("name", "note", "address", "user", "port", "hourlyRate", "billingUnit")
        )
        for field in ("address", "user", "port"):
            if field not in item:
                raise ValueError(f"Missing ssh.servers.{host}.{field}")
        user, port = item["user"], item["port"]
        if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", user):
            raise ValueError(host + " has an invalid username")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError(host + " requires a port number from 1 to 65535")
        try:
            target = address(item["address"])
        except ValueError as e:
            raise ValueError(f"{host}.address must be an IP address or hostname") from e
        routes[host] = dict(address=target, user=user, port=port)
        labels[host] = priced_label(item, host)
    return routes, labels


def seconds(value, where, minimum):
    if type(value) is not int or not minimum <= value <= 86400:
        raise ValueError(f"{where} must be a whole number from {minimum} to 86400")
    return value


def overrides(group, entries):
    labels = {}
    keys = ("name", "note", "gpuModel") if group == "partitions" else ("name", "note")
    for key, item in mapping(entries, "bjmu." + group).items():
        if not key or len(key) > 100:
            raise ValueError("Invalid ID in bjmu." + group)
        path = f"bjmu.{group}.{key}"
        labels[key] = priced_label(mapping(item, path, (*keys, "hourlyRate", "billingUnit")), path)
        if "gpuModel" in item:
            labels[key]["gpuModel"] = text(item["gpuModel"], path + ".gpuModel")
    return labels


def cluster_settings(doc):
    logins = doc.get("loginNodes", ["login01"])
    if (
        not isinstance(logins, list)
        or not logins
        or any(not isinstance(n, str) or not re.fullmatch(r"login0[1-7]", n) for n in logins)
    ):
        raise ValueError(
            "loginNodes must list BJMU login hosts supported by bhc (login01 to login07)"
        )
    if len(logins) != len(set(logins)):
        raise ValueError("Duplicate login node")
    mounts = doc.get("lustreMounts", [])
    if (
        not isinstance(mounts, list)
        or len(mounts) > 6
        or any(
            not isinstance(p, str)
            or len(p) > 120
            or not re.fullmatch(r"(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)+", p)
            for p in mounts
        )
    ):
        raise ValueError("Use absolute mount points in lustreMounts (up to six)")
    if len(mounts) != len(set(mounts)):
        raise ValueError("Duplicate Lustre mount")
    limit = doc.get("quotaWarningPercent", 90)
    if type(limit) not in (int, float) or not 0 < limit <= 100:
        raise ValueError("quotaWarningPercent must be above 0 and at most 100")
    return dict(
        loginNodes=logins,
        loginHourlyRate=hourly_rate(doc.get("loginHourlyRate", 0), "bjmu.loginHourlyRate"),
        lustreMounts=mounts,
        quotaWarningPercent=limit,
        loginScanSeconds=seconds(doc.get("loginScanSeconds", 300), "bjmu.loginScanSeconds", 30),
    )


def validate(doc):
    mapping(
        doc,
        "config",
        ("port", "wsl", "pageRefreshSeconds", "labels", "taskNames", "assets", "logs", *PLATFORMS),
    )
    logs = log_paths(mapping(doc.get("logs", {}), "logs", DEFAULT_LOGS))
    port = doc.get("port", 8765)
    if type(port) is not int or not 0 < port < 65536:
        raise ValueError("port must be an integer from 1 to 65535")
    wsl = text(doc.get("wsl", "Ubuntu"), "wsl")
    if not wsl or wsl.startswith("-"):
        raise ValueError("Invalid WSL distribution name")
    labels = mapping(
        doc.get("labels", {}),
        "labels",
        ("worktop", "resources", "assets", "doc", "datasets", "models", "lustre", "group", "user"),
    )
    aliases = mapping(doc.get("taskNames", {}), "taskNames")
    extra = {
        "local": (),
        "ssh": ("servers",),
        "bjmu": (
            "enabled",
            "loginNodes",
            "loginHourlyRate",
            "loginScanSeconds",
            "lustreMounts",
            "quotaWarningPercent",
            "partitions",
            "nodes",
        ),
    }
    platforms = {}
    for key, (default, period, minimum) in PLATFORMS.items():
        item = mapping(doc.get(key, {}), key, ("name", "note", "intervalSeconds", *extra[key]))
        meta = description(item, key)
        meta["name"] = meta["name"] or default
        meta["intervalSeconds"] = seconds(
            item.get("intervalSeconds", period), key + ".intervalSeconds", minimum
        )
        platforms[key] = meta
    bjmu = doc.get("bjmu", {})
    enabled = bjmu.get("enabled", True)
    if isinstance(enabled, str):
        enabled = {"enabled": True, "disabled": False}.get(enabled.strip().lower())
    if type(enabled) is not bool:
        raise ValueError('bjmu.enabled must be true, false, "enabled" or "disabled"')
    platforms["bjmu"]["enabled"] = enabled
    routes, names = servers(doc.get("ssh", {}).get("servers", {}))
    # No SSH connection settings or local service parameters in the browser.
    display = dict(
        platforms=platforms,
        servers=names,
        cluster=cluster_settings(bjmu),
        pageRefreshSeconds=seconds(doc.get("pageRefreshSeconds", 5), "pageRefreshSeconds", 0),
        labels={k: text(v, "labels." + k, 40) for k, v in labels.items()},
        taskNames={k: text(v, "taskNames." + k, 120) for k, v in aliases.items()},
        partitions=overrides("partitions", bjmu.get("partitions", {})),
        nodes=overrides("nodes", bjmu.get("nodes", {})),
        assets=asset_config.parse(doc.get("assets", {}), routes),
    )
    return dict(port=port, wsl=wsl, logs=logs), routes, display


class PanelFiles:
    def __init__(self, directory):
        self.path = directory / "config.json"
        self._lock = threading.Lock()
        self.contents = None
        # Never initiate a cluster connection on the fallback for an unreadable file.
        self.settings, routes, display = validate({"bjmu": {"enabled": False}})
        self.current = routes, display, ""
        self.refresh(startup=True)

    def refresh(self, startup=False):
        with self._lock:
            self._reload(startup)

    def _reload(self, startup):
        # Validate the entire document before publishing one snapshot to readers.
        routes, display, _ = self.current
        try:
            raw = self.path.read_bytes()
            if raw == self.contents:
                return
            self.contents = raw
            settings, routes, display = parse_config(raw)
            if startup:
                self.settings = settings
            changed = [k for k in settings if settings[k] != self.settings[k]]
            error = "Restart Coding Panel to apply " + ", ".join(changed) if changed else ""
        except OSError:
            self.contents = None
            error = "File unavailable"
        except UnicodeError:
            error = "Save the file as UTF-8"
        except json.JSONDecodeError as e:
            error = f"Invalid JSON at line {e.lineno}, column {e.colno}"
        except (ValueError, RecursionError) as e:
            error = str(e)[:140]
        self.current = routes, display, ("config.json · " + error if error else "")


FILES = PanelFiles(CONFIG_DIR)
CONFIG = FILES.settings


def platform_enabled(platform, display):
    return platform != "bjmu" or display["platforms"]["bjmu"]["enabled"]
