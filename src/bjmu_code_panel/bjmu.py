"""Independent BHC channels for Slurm and login node telemetry."""

import json
import logging
import queue
import re
import subprocess
import threading
import time

from .configuration import CONFIG, FILES
from .panel_paths import PROBES
from .records import RES, atomic, read

# A leading underscore is not a valid SSH server ID. Only the login worker writes here.
LOGIN_KEY = "_bjmu_logins"
LOGIN_CACHE = RES / (LOGIN_KEY + ".json")
LOGIN_START_DELAY = 30
STAGES = {
    "vpn": "VPN check",
    "login": "Bastion login",
    "exit_prompt": "Exit prompt",
    "asset_menu": "Bastion menu",
    "switch": "Node switch",
    "shell_ready": "Shell initialization",
    "slurm_probe": "Slurm probe",
    "login_probe": "Login node probe",
    "request": "Bridge request",
}
LOG = logging.getLogger(__name__)


class Stopped(Exception):
    """Intentional cancellation, not a failed sample."""


class Unavailable(Exception):
    """A diagnostic safe to publish in the panel and its service log."""


def bridge_message(value, target):
    # Never include raw bridge output, command lines or authentication prompts.
    node = value.get("node")
    if not isinstance(node, str) or not re.fullmatch(r"login0[1-7]", node):
        node = target
    stage = STAGES.get(value.get("stage"), "Session")
    seconds = value.get("timeout_s")
    if type(seconds) is int and 0 < seconds <= 300:
        reason = f"timed out ({seconds}s)"
    else:
        reason = {
            "vpn": "failed",
            "shell_timeout": "timed out",
            "channel": "interrupted",
            "missing_asset": "did not list the node",
            "probe_failed": "returned no usable data",
        }.get(value["error"], "failed")
    path = node if node == target else f"{node} → {target}"
    return f"{path} · {stage} {reason}"


def retry_delay(failures):
    return (20, 40, 60)[min(failures, 3) - 1]


def failure(message, failures, delay):
    now = time.time()
    LOG.warning(
        "%s BJMU %s (failure %d, retry in %ds)",
        time.strftime("%Y-%m-%d %H:%M:%S"),
        message,
        failures,
        delay,
    )
    return dict(attempt=now, error=message, failures=failures, retry=now + delay)


def quota_sample(old, storage, now):
    if not storage:
        return dict(old, stale=True) if old else {}
    for mount, rows in storage["filesystems"].items():
        for kind, value in rows.items():
            if value is not None:
                value["sampled"] = now
            elif old.get(kind) == storage.get(kind):
                last = old.get("filesystems", {}).get(mount, {}).get(kind)
                if last:
                    rows[kind] = dict(last, stale=True)
    return dict(storage, sampled=now)


def login_snapshot(config, boot):
    """Merge only configured nodes. Old telemetry must not look freshly sampled after restart."""
    try:
        data = read(LOGIN_CACHE, {})
    except (OSError, ValueError):
        data = {}
    nodes = config["loginNodes"]
    logins = {}
    for name, info in data.get("logins", {}).items():
        if name in nodes:
            logins[name] = dict(info, stale=True) if info.get("sampled", 0) < boot else info
    errors = {
        name: issue
        for name, issue in data.get("login_errors", {}).items()
        if name in nodes and issue["attempt"] >= boot
    }
    storage = data.get("storage", {}) if data.get("primary") == nodes[0] else {}
    if storage and storage.get("sampled", 0) < boot:
        storage["stale"] = True
    return dict(logins=logins, storage=storage, login_errors=errors)


class Channel:
    def __init__(self, stop=None):
        self.stop = stop
        self.proc = None
        self.primary = None

    def ensure_enabled(self):
        if not FILES.current[1]["platforms"]["bjmu"]["enabled"] or (
            self.stop is not None and self.stop.is_set()
        ):
            raise Stopped("Cluster monitoring disabled")

    def close(self):
        p = self.proc
        if p:
            self.proc = None
            try:
                p.stdin.close()
                p.wait(timeout=4)
            except Exception:
                if p.poll() is None:
                    p.terminate()

    def sample(self, ids, history=()):
        self.ensure_enabled()
        config = FILES.current[1]["cluster"]
        nodes = config["loginNodes"]
        if self.primary != nodes[0]:
            self.close()
            self.primary = nodes[0]
        target = self.primary if isinstance(ids, list) else ids
        if target not in nodes:
            raise Unavailable("Login node configuration changed")
        if not self.proc or self.proc.poll() is not None:
            self.proc = subprocess.Popen(
                ["wsl.exe", "-d", CONFIG["wsl"], "--exec", "python3", "./bridge.py", nodes[0]],
                cwd=PROBES,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        p = self.proc
        request = {
            "target": ids,
            "history": history,
            "nodes": nodes,
            "mounts": config["lustreMounts"] if ids == nodes[0] else [],
        }
        self.ensure_enabled()
        p.stdin.write((json.dumps(request) + "\n").encode())
        p.stdin.flush()
        result = queue.Queue(maxsize=1)

        def receive():
            try:
                result.put(p.stdout.readline())
            except OSError:
                result.put(b"")

        threading.Thread(target=receive, daemon=True).start()
        # The bridge sees EOF when the worker closes its input. Don't hold
        # the session open for a full network timeout after a config change.
        deadline = time.monotonic() + 110
        while True:
            self.ensure_enabled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise Unavailable(f"{target} · Bridge response timed out (110s)")
            try:
                line = result.get(timeout=min(0.5, remaining))
                break
            except queue.Empty:
                continue
        self.ensure_enabled()
        if not line:
            raise Unavailable(f"{target} · Bridge disconnected")
        value = json.loads(line)
        if "error" in value:
            raise Unavailable(bridge_message(value, target))
        return value


def login_worker(stop, retries=None):
    """One serial login sweep, independent of the Slurm thread and its cache."""
    # Stagger initial authentication through the same bastion.
    if stop.wait(LOGIN_START_DELAY):
        return
    channel = Channel(stop)
    data = login_snapshot(FILES.current[1]["cluster"], time.time())
    due = {}
    failed = 0
    hold_until = last_start = 0
    retry_first = None
    previous = None
    try:
        while not stop.is_set():
            display = FILES.current[1]
            config = display["cluster"]
            nodes = config["loginNodes"]
            period = display["platforms"]["bjmu"]["intervalSeconds"]
            settings = (nodes, config["lustreMounts"], config["loginScanSeconds"], period)
            if settings != previous:
                due = dict.fromkeys(nodes, 0)
                previous = settings
                retry_first = None
                hold_until = 0
                for key in ("logins", "login_errors"):
                    data[key] = {n: v for n, v in data[key].items() if n in due}
                if data.get("primary", nodes[0]) != nodes[0]:
                    data["storage"] = {}
                data["primary"] = nodes[0]
            started = time.monotonic()
            # Give a transient failure one prompt retry before resuming the sweep.
            name = retry_first or min(nodes, key=due.get)
            remaining = max(due[name], hold_until) - started
            if remaining > 0:
                delay = min(remaining, 2)
                errors = data["login_errors"]
                if not errors or retries is None:
                    stop.wait(delay)
                elif retries.wait(LOGIN_KEY, stop, delay, last_start) and not stop.is_set():
                    # Skip both the shared connection delay and individual node timers.
                    # Recheck failed nodes serially, leaving healthy nodes on their schedule.
                    hold_until = 0
                    retry_first = next(node for node in nodes if node in errors)
                    for node, issue in errors.items():
                        due[node] = 0
                        issue["retry"] = time.time()
                    atomic(LOGIN_CACHE, data)
                continue
            retry_first = None
            last_start = started
            main = name == nodes[0]
            try:
                result = channel.sample(name)
                channel.ensure_enabled()
                if result.get("login", {}).get("name") != name:
                    raise Unavailable(f"{name} · Login probe returned a different node")
                now = time.time()
                if main:
                    data["storage"] = quota_sample(data["storage"], result.get("storage"), now)
                data["logins"][name] = dict(result["login"], sampled=now)
                data["login_errors"].pop(name, None)
                failed = 0
                due[name] = max(
                    time.monotonic() + 0.25,
                    started + (period if main else config["loginScanSeconds"]),
                )
            except Stopped:
                return
            except Exception as exc:
                channel.close()
                if stop.is_set():
                    return
                failed += 1
                count = data["login_errors"].get(name, {}).get("failures", 0) + 1
                # Back off both a repeatedly failing node and a broken shared login channel.
                delay = retry_delay(max(count, failed))
                message = (
                    str(exc)
                    if isinstance(exc, Unavailable)
                    else f"{name} · Login probe unavailable"
                )
                data["login_errors"][name] = failure(message, count, delay)
                data["logins"].setdefault(name, {})["stale"] = True
                if main and data["storage"]:
                    data["storage"]["stale"] = True
                due[name] = time.monotonic() + delay
                hold_until = time.monotonic() + retry_delay(failed)
                if count == failed == 1:
                    retry_first = name
            if not stop.is_set():
                atomic(LOGIN_CACHE, data)
    finally:
        channel.close()
