"""Only aliases configured for Coding Panel are polled. Sampling has no job-control side effects."""

import ctypes as ct
import ctypes.wintypes as wt
import hashlib
import json
import os
import queue
import re
import subprocess
import threading
import time

from .configuration import CONFIG, FILES
from .panel_paths import PROBES
from .records import FINAL, RES, all_tasks, atomic, edit, read, sync_progress

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Unavailable(Exception):
    pass


class ClusterStopped(Unavailable):
    """An intentional shutdown must not write a failure or trigger a retry."""


def win_pid(pid, details=False):
    lib = ct.WinDLL("kernel32", use_last_error=True)
    lib.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    lib.OpenProcess.restype = wt.HANDLE
    h = lib.OpenProcess(0x1000, False, pid)
    if not h:
        return {} if details else ("" if ct.get_last_error() == 87 else None)
    vals = [ct.c_ulonglong() for _ in range(4)]
    try:
        if not lib.GetProcessTimes(wt.HANDLE(h), *(ct.byref(x) for x in vals)):
            return {} if details else None
        if not details:
            return str(vals[0].value) if not vals[1].value else ""
        if vals[1].value:
            return {}
        buf = ct.create_unicode_buffer(32768)
        size = wt.DWORD(len(buf))
        label = (
            os.path.basename(buf.value)
            if lib.QueryFullProcessImageNameW(wt.HANDLE(h), 0, buf, ct.byref(size))
            else ""
        )
        return dict(
            name=label,
            identity=str(vals[0].value),
            elapsed=max(0, int(time.time() + 11644473600 - vals[0].value / 10**7)),
        )
    finally:
        lib.CloseHandle(wt.HANDLE(h))


def local(pids):
    # The Windows service only launches the sampler. Every Laptop reading comes
    # from the configured Linux distribution, including the filesystem and PIDs.
    if os.name != "nt":
        from .probes.linux_probe import probe

        data = probe(pids, wsl=True)
    else:
        prefix = "wsl_mode=True\nwatched=" + repr([int(i) for i in pids]) + "\n"
        script = prefix.encode() + (PROBES / "linux_probe.py").read_bytes()
        try:
            proc = subprocess.run(
                ["wsl.exe", "-d", CONFIG["wsl"], "--exec", "python3", "-"],
                input=script,
                capture_output=True,
                timeout=15,
                creationflags=HIDDEN,
            )
            if proc.returncode or b"PANEL_JSON=" not in proc.stdout:
                raise ValueError()
            data = json.loads(proc.stdout.split(b"PANEL_JSON=")[-1].splitlines()[0])
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            raise Unavailable("WSL data unavailable")
    data.update(source="WSL", distribution=CONFIG["wsl"])
    return data


def same_laptop_source(sample):
    return sample.get("source") == "WSL" and sample.get("distribution") == CONFIG["wsl"]


def route_tag(host, route):
    # Don't display the previous machine's cached readings after an address change.
    return hashlib.sha256(json.dumps([host, route], sort_keys=True).encode()).hexdigest()


def ssh_command(host, route):
    if FILES.current[0].get(host) != route:
        raise Unavailable("Server settings changed")
    # Do not apply SSH Host aliases or configuration files. OpenSSH handles authentication and host verification.
    cmd = [
        "ssh.exe" if os.name == "nt" else "ssh",
        "-F",
        "none",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=7",
        "-o",
        "ConnectionAttempts=1",
        "-o",
        "ClearAllForwardings=yes",
        "-o",
        "ServerAliveInterval=5",
        "-o",
        "ServerAliveCountMax=1",
    ]
    return cmd + ["-p", str(route["port"]), "-l", route["user"], route["address"], "python3 -"]


def remote(host, pids, route):
    script = ("watched=" + repr([int(i) for i in pids]) + "\n").encode() + (
        PROBES / "linux_probe.py"
    ).read_bytes()
    proc = subprocess.run(
        ssh_command(host, route),
        input=script,
        capture_output=True,
        timeout=18,
        creationflags=HIDDEN,
    )
    if proc.returncode:
        err = proc.stderr.decode("utf8", "ignore").lower()
        reason = next(
            (
                v
                for k, v in [
                    ("permission denied", "SSH authentication failed"),
                    ("host key", "Verify the SSH host key"),
                    ("not found", "Python 3 unavailable"),
                    ("timed out", "SSH connection timed out"),
                    ("resolve hostname", "SSH address not found"),
                    ("closed", "SSH connection closed"),
                    ("refused", "Connection refused"),
                ]
                if k in err
            ),
            "SSH data unavailable",
        )
        raise Unavailable(reason)
    return json.loads(proc.stdout.decode("utf8").split("PANEL_JSON=")[-1].splitlines()[0])


class Slurm:
    def __init__(self, stop=None):
        self.stop = stop
        self.proc = None
        self.next_login_scan = 0
        self.pending_logins = []
        self.options = {}

    def ensure_enabled(self):
        if not FILES.current[1]["platforms"]["bjmu"]["enabled"] or (
            self.stop is not None and self.stop.is_set()
        ):
            raise ClusterStopped("Cluster monitoring disabled")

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
        if isinstance(ids, list):
            config = FILES.current[1]["cluster"]
            options = {k: config[k] for k in ("loginNodes", "loginScanSeconds", "lustreMounts")}
            if self.options.get("loginNodes", [])[:1] != options["loginNodes"][:1]:
                self.close()
            if self.options != options:
                self.next_login_scan = 0
                self.pending_logins.clear()
            self.options = options
        self.ensure_enabled()
        nodes = self.options["loginNodes"]
        if not self.proc or self.proc.poll() is not None:
            self.proc = subprocess.Popen(
                ["wsl.exe", "-d", CONFIG["wsl"], "--exec", "python3", "./bridge.py", nodes[0]],
                cwd=PROBES,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=HIDDEN,
            )
        p = self.proc
        request = {
            "target": ids,
            "history": history,
            "nodes": nodes,
            "mounts": self.options["lustreMounts"] if ids == nodes[0] else [],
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
                raise Unavailable("Cluster session timed out")
            try:
                line = result.get(timeout=min(0.5, remaining))
                break
            except queue.Empty:
                continue
        self.ensure_enabled()
        if not line:
            raise Unavailable("Cluster session disconnected")
        value = json.loads(line)
        if "error" in value:
            raise Unavailable(
                {
                    "vpn": "Waiting for BJMU VPN",
                    "shell_timeout": "Waiting for login or Slurm response",
                    "channel": "Cluster session interrupted",
                }.get(value["error"], "Data collection failed")
            )
        return value


def summarize(nodes):
    groups = {}

    def add(k, node):
        group = groups.setdefault(
            k, dict(name=k, cores=0, cpu=0, gpus=0, gpu=0, nodes=0, unavailable=0)
        )
        if k != "all":
            group.setdefault("members", []).append(
                {
                    key: node.get(key)
                    for key in (
                        "name",
                        "machine_id",
                        "state",
                        "cpu",
                        "cores",
                        "gpu",
                        "gpus",
                        "model",
                        "users",
                        "tasks",
                        "devices",
                        "load",
                        "free_mib",
                        "total_mib",
                        "login_alias",
                        "telemetry",
                    )
                }
            )
        for f in ("cores", "cpu", "gpus", "gpu"):
            group[f] += node[f]
        group["nodes"] += 1
        if any(
            x in node["state"] for x in ["DOWN", "DRAIN", "FAIL", "MAINT", "NO_RESPOND", "UNKNOWN"]
        ):
            group["unavailable"] += 1

    for n in nodes:
        add("all", n)
        groups_for_node = [k for k in n["part"] if k and k != "(null)"]
        for k in groups_for_node or ["__unassigned__"]:
            add(k, n)
    total = groups.pop("all")
    return dict(
        **total, partitions=sorted(groups.values(), key=lambda x: (not x["gpus"], x["name"]))
    )


def reconcile_jobs(jobs, tracked):
    """Refresh explicitly registered runs only. A queue sample never creates a task."""
    states = {
        "PENDING": "queued",
        "CONFIGURING": "queued",
        "RUNNING": "running",
        "COMPLETING": "running",
        "COMPLETED": "done",
        "CANCELLED": "cancelled",
        "REQUEUED": "queued",
        "SUSPENDED": "queued",
        **{
            k: "failed"
            for k in (
                "FAILED",
                "OUT_OF_MEMORY",
                "TIMEOUT",
                "PREEMPTED",
                "BOOT_FAIL",
                "DEADLINE",
                "NODE_FAIL",
                "REVOKED",
            )
        },
    }
    reasons = {
        "JobHeldUser": "Held by user",
        "JobHeldAdmin": "Held by admin",
        "Priority": "Waiting for priority",
        "Resources": "Waiting for resources",
        "Dependency": "Waiting on job",
        "DependencyNeverSatisfied": "Dependency unmet",
        "QOSMaxGRESPerUser": "User quota reached",
    }
    for jid, old in tracked.items():
        if old["status"] in FINAL:
            continue
        r = jobs.get(jid)
        if r is None:
            try:
                edit(
                    old["id"],
                    dict(status="unknown", reason="Left queue, awaiting sacct"),
                    "Slurm",
                    expected=old["revision"],
                )
            except ValueError:
                pass
            continue
        req = r.get("request", "")
        counts = re.findall(r"(?:^|,)gpu:(?:[^:,]+:)?(\d+)(?=,|\(|$)", req)
        requested = sum(map(int, counts)) if counts else None
        gpu_req = " · GPU × " + str(requested) if requested else ""
        state = states.get(r["state"], "unknown")
        reason = reasons.get(r["reason"], r["reason"])
        if state == "failed":
            reason = {"OUT_OF_MEMORY": "Out of memory", "TIMEOUT": "Time limit reached"}.get(
                r["state"], r["state"]
            )
        patch = dict(
            status=state,
            elapsed_s=r["elapsed"],
            slurm_state=r["state"],
            reason=reason,
            detail=r["part"] + gpu_req,
        )
        now = time.time()
        start = r.get("start")
        if state == "queued":
            # An agent may have checked a reservation or a dependency outside Slurm.
            if old.get("etd_source") != "agent" or (old.get("etd_at") or 0) <= now:
                patch["etd_at"] = start if start and start > now + 1 else None
        elif state == "running" or state in FINAL:
            end = r.get("end")
            if state in FINAL and end and 0 < end <= now:
                patch["ended"] = end
            # The verified workload start can differ from allocation or launcher time.
            boundary = patch.get("ended", now)
            if (
                old.get("started_source") == "agent"
                and old.get("started")
                and old["started"] <= boundary
            ):
                patch["elapsed_s"] = round(boundary - old["started"], 3)
            elif start and 0 < start <= boundary:
                patch["started"] = start
            elif r["elapsed"] > 0 and (state == "running" or "ended" in patch):
                # A run may be attached hours after launch. Keep a stable fallback.
                inferred = boundary - r["elapsed"]
                if not old["started"] or inferred < old["started"] - 3:
                    patch["started"] = inferred
        if r.get("part"):
            patch["partition"] = r["part"]
        if requested is not None:
            patch["gpu_requested"] = requested
        if requested or r.get("gpu_count"):
            patch["compute_type"] = "GPU"
        elif req in ("(null)", "N/A", "None"):
            patch["compute_type"] = "CPU"
        if state == "queued":
            patch["gpu_count"] = 0
        elif r.get("gpu_count") is not None:
            patch["gpu_count"] = r["gpu_count"]
        elif state == "running" and req in ("(null)", "N/A", "None"):
            patch["gpu_count"] = 0
        elif state == "running" and old["status"] == "queued":
            patch["gpu_count"] = None
        try:
            edit(old["id"], patch, "Slurm", expected=old["revision"])
        except ValueError:
            pass


def reconcile_proc(values, tracked, starts=None):
    for t in tracked:
        ident = values.get(str(t["pid"]))
        patch = {}
        if ident is None:
            continue
        if not ident or (t.get("identity") and t["identity"] != ident):
            patch.update(
                status="unknown",
                reason="Process exited or PID changed. Awaiting Agent confirmation.",
                watch_pid=False,
            )
        else:
            patch.update(identity=ident, status="running", reason="")
            start = (starts or {}).get(str(t["pid"]))
            if (
                start
                and 0 < start <= time.time()
                and start != t.get("started")
                and t.get("started_source") != "agent"
            ):
                patch["started"] = start
        try:
            edit(t["id"], patch, "PID", expected=t["revision"])
        except ValueError:
            pass


def targets(routes, display):
    # Start exactly the workers listed in the resource snapshot, in display order.
    cluster = {"bjmu": None} if display["platforms"]["bjmu"]["enabled"] else {}
    return {**cluster, **routes, "local": None}


def interval(host, display=None):
    kind = host if host in ("bjmu", "local") else "ssh"
    return (display or FILES.current[1])["platforms"][kind]["intervalSeconds"]


def accounting_times(tasks, previous, channel, tracked):
    """Look up completed jobs registered after exit without rewriting project events."""
    missing = {
        t["ref"]: t
        for t in tasks
        if t.get("slurm")
        and t["status"] == "done"
        and not t.get("started")
        and not t.get("archived")
        and t.get("ended")
    }
    now = time.time()
    cache = {
        ref: entry
        for ref, entry in previous.get("accounting", {}).items()
        if ref in missing and entry.get("created") == missing[ref]["created"]
    }
    due = [
        ref for ref in missing if ref not in cache or cache[ref].get("retry", float("inf")) <= now
    ][:50]
    report = channel.sample(list(tracked), history=due)
    for ref in due:
        job = report["jobs"].get(ref, {})
        start, end = job.get("start"), job.get("end")
        entry = {"created": missing[ref]["created"]}
        if (
            job.get("state") == "COMPLETED"
            and start
            and end
            and 0 < start <= end <= missing[ref]["ended"] + 5
        ):
            entry.update(started=start, ended=end, elapsed_s=job["elapsed"])
        else:
            entry["retry"] = now + 3600
        cache[ref] = entry
    return report, cache


def sample(path, host, channel, route=None, stop=None):
    tasks = [t for t in all_tasks() if t["platform"] == host]
    if host == "bjmu":
        previous = read(path, {})
        tracked = {t["ref"]: t for t in tasks if t.get("slurm") and t["status"] not in FINAL}
        report, times = accounting_times(tasks, previous, channel, tracked)
        if stop and stop.is_set():
            return
        data = summarize(report["nodes"])
        data["accounting"] = times
        data["owners"] = report.get("owners")
        jobs = {ref: job for ref, job in report["jobs"].items() if ref in tracked}
        reconcile_jobs(jobs, tracked)
        data["running"] = sum(j["state"] == "RUNNING" for j in jobs.values())
        data["queued"] = sum(j["state"] == "PENDING" for j in jobs.values())
    else:
        tasks = [t for t in tasks if t["status"] not in FINAL]
        if host == "local":
            # Pre-WSL watched Windows PIDs can still finish, but never join Linux device records.
            legacy = [t for t in tasks if t.get("watch_pid") and t.get("pid_scope") != "wsl"]
            if legacy and os.name == "nt":
                reconcile_proc({str(t["pid"]): win_pid(t["pid"]) for t in legacy}, legacy)
            tasks = [t for t in tasks if t.get("pid_scope") == "wsl"]
        tracked = [t for t in tasks if t.get("watch_pid")]
        pids = [t["pid"] for t in tracked]
        data = local(pids) if host == "local" else remote(host, pids, route)
        # A process name can repeat across users and jobs. Match a registered
        # run only on this host, with the same PID and process start identity.
        by_pid = {t["pid"]: t for t in tasks if t.get("pid") and t["status"] == "running"}
        observed = {}
        for card in data.get("gpu") or []:
            for proc in card.get("tasks", []):
                born = proc.pop("identity", None)
                record = by_pid.get(proc.get("pid"))
                if not record or not born:
                    continue
                if record.get("watch_pid"):
                    if (
                        born != data["processes"].get(str(record["pid"]))
                        or record.get("identity", born) != born
                    ):
                        continue
                elif (
                    host != "local"
                    or abs(time.time() - proc["elapsed"] - (record.get("started") or 0)) > 10
                ):
                    continue
                proc["task_id"] = record["id"]
                observed.setdefault(record["id"], set()).add(card["index"])
        if host == "local":
            data["cpu_tasks"] = []
            for proc in data.pop("watched_tasks", []):
                record = by_pid.get(proc["pid"])
                if not record or record["id"] in observed:
                    continue
                if record.get("identity") and record["identity"] != data["processes"].get(
                    str(proc["pid"])
                ):
                    continue
                if record.get("compute_type") == "GPU" or record.get("gpu_count"):
                    continue
                data["cpu_tasks"].append(dict(proc, task_id=record["id"]))
        if route is not None:
            if (stop and stop.is_set()) or FILES.current[0].get(host) != route:
                return
            data["_route"] = route_tag(host, route)
        # A launcher may spawn GPU workers with other PIDs. No PID match is inconclusive.
        for record in by_pid.values():
            count = len(observed.get(record["id"], ())) or None
            if record.get("gpu_observed") == count:
                continue
            try:
                record.update(
                    edit(record["id"], {"gpu_observed": count}, "GPU", expected=record["revision"])
                )
            except ValueError:
                pass
        reconcile_proc(data.pop("processes"), tracked, data.pop("process_starts", {}))
    if channel:
        data["logins"] = {
            k: v
            for k, v in previous.get("logins", {}).items()
            if k in channel.options["loginNodes"]
        }
        data["storage"] = previous.get("storage", {})
    data.update(sampled=time.time(), online=True, host=host, interval=interval(host))
    atomic(path, data)
    return data


def login_status(path, channel, data, stop, started):
    # The first configured login node supplies quotas on every primary poll.
    nodes = channel.options["loginNodes"]
    if not channel.pending_logins and started >= channel.next_login_scan:
        channel.pending_logins = nodes[1:]
        channel.next_login_scan = started + channel.options["loginScanSeconds"]
    # Slurm and login checks share one BHC terminal. Keep the remainder of a
    # slow scan queued rather than serially delaying the next Slurm request.
    switch_cost = 0
    for name in (nodes[0], *channel.pending_logins):
        if stop.is_set():
            return
        before = time.monotonic()
        if name != nodes[0]:
            if before + switch_cost + 2 >= started + interval("bjmu"):
                return
            channel.pending_logins.pop(0)
        try:
            result = channel.sample(name)
        except ClusterStopped:
            raise
        except Exception:
            channel.close()
            if stop.is_set():
                return
            data["logins"].setdefault(name, {})["stale"] = True
            atomic(path, data)
            return
        if stop.is_set():
            return
        if name != nodes[0]:
            switch_cost = time.monotonic() - before
        ts = time.time()
        node = result.get("login", {})
        if node.get("name") == name:
            data["logins"][name] = dict(node, sampled=ts)
        else:
            data["logins"].setdefault(name, {})["stale"] = True
        if name == nodes[0]:
            storage = result.get("storage")
            if storage:
                old = data.get("storage", {})
                for mount, rows in storage["filesystems"].items():
                    for kind, value in rows.items():
                        if value is not None:
                            value["sampled"] = ts
                        elif old.get(kind) == storage.get(kind):
                            last = old.get("filesystems", {}).get(mount, {}).get(kind)
                            if last:
                                rows[kind] = dict(last, stale=True)
                data["storage"] = dict(storage, sampled=ts)
            elif data.get("storage"):
                data["storage"]["stale"] = True
        atomic(path, data)


def worker(host, stop, route=None):
    path = RES / (host + ".json")
    channel = Slurm(stop) if host == "bjmu" else None
    failures = 0
    try:
        while not stop.is_set():
            started = time.monotonic()
            try:
                data = sample(path, host, channel, route, stop)
                if stop.is_set():
                    return
                failures = 0
                if channel:
                    try:
                        login_status(path, channel, data, stop, started)
                    except (OSError, ValueError, KeyError, TypeError):
                        channel.close()
            except ClusterStopped:
                return
            except Exception as e:
                if stop.is_set():
                    return
                if channel:
                    channel.close()
                failures += 1
                msg = (
                    str(e)
                    if isinstance(e, Unavailable)
                    else (
                        "Collection timed out"
                        if isinstance(e, subprocess.TimeoutExpired)
                        else "Monitoring temporarily unavailable"
                    )
                )
                period = interval(host)
                delay = min(max(period, 600), period * 2 ** min(4, failures - 1))
                if host == "bjmu" and "VPN" not in msg:
                    delay = max(300, delay)
                try:
                    old = read(path, {})
                except ValueError:
                    old = {}
                if host == "local" and not same_laptop_source(old):
                    old = {}
                if route is not None:
                    tag = route_tag(host, route)
                    if old.get("_route") != tag:
                        old = {"_route": tag}
                old.update(
                    host=host,
                    online=False,
                    error=msg,
                    attempt=time.time(),
                    retry=time.time() + delay,
                )
                atomic(path, old)
            if failures:
                stop.wait(delay)
                continue
            # Periods are start-to-start, including connection and login work.
            # Re-read settings while waiting. Rebase on each actual start so a
            # slow probe or a suspended laptop never triggers a catch-up burst.
            earliest = time.monotonic() + 0.25
            while not stop.is_set():
                remaining = max(earliest, started + interval(host)) - time.monotonic()
                if remaining <= 0:
                    break
                stop.wait(min(remaining, 2))
    finally:
        if channel:
            channel.close()


def manage_resources(stop):
    # Keep one worker per configured host. Label edits don't reconnect any host.
    active = {}
    try:
        while not stop.is_set():
            FILES.refresh()
            connections, display, _ = FILES.current
            routes = targets(connections, display)
            for host, (route, cancel, thread) in list(active.items()):
                if host not in routes or routes[host] != route:
                    cancel.set()
                if not thread.is_alive():
                    del active[host]
            for host, route in routes.items():
                if host in active:
                    continue
                cancel = threading.Event()
                thread = threading.Thread(target=worker, args=(host, cancel, route), daemon=True)
                active[host] = (route, cancel, thread)
                thread.start()
            stop.wait(2)
    finally:
        for _, cancel, _ in active.values():
            cancel.set()
        deadline = time.monotonic() + 4
        for _, _, thread in active.values():
            thread.join(max(0, deadline - time.monotonic()))


def start(stop):
    threads = []

    def progress():
        while not stop.is_set():
            try:
                sync_progress()
            except OSError:
                pass
            stop.wait(5)

    for f, args in [(manage_resources, (stop,)), (progress, ())]:
        t = threading.Thread(target=f, args=args, daemon=True)
        t.start()
        threads.append(t)
    return threads
