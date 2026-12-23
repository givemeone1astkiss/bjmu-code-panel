"""Read Linux /proc, selected PID identities and NVIDIA telemetry, without process arguments."""

import csv
import io
import json
import os
import shutil
import subprocess
import time


def cpu():
    row = list(map(int, open("/proc/stat").readline().split()[1:9]))
    return sum(row), row[3] + row[4]


def num(s):
    try:
        return float(s)
    except ValueError:
        return None


def gpu_csv(fields, which):
    report = subprocess.check_output(
        ["nvidia-smi", "--query-" + which + "=" + fields, "--format=csv,noheader,nounits"],
        timeout=5,
        stderr=subprocess.DEVNULL,
        universal_newlines=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return list(csv.reader(io.StringIO(report), skipinitialspace=True))


def linux_name(pid):
    try:
        import pwd

        uid = os.stat("/proc/" + str(int(pid))).st_uid
        try:
            return pwd.getpwuid(uid).pw_name
        except KeyError:
            return "UID " + str(uid)
    except Exception:
        return None


def linux_task(pid):
    # Field 2 (comm) is the executable label, field 22 is start time since boot.
    with open("/proc/%d/stat" % pid, "rb") as stream:
        prefix, rest = stream.read().rsplit(b")", 1)
    name = prefix.split(b"(", 1)[1].decode("utf-8", "replace")
    start = rest.split()[19].decode("ascii")
    with open("/proc/uptime") as stream:
        uptime = float(stream.read().split()[0])
    return dict(
        name=name,
        identity=start,
        elapsed=max(0, int(uptime - int(start) / os.sysconf("SC_CLK_TCK"))),
    )


def gpus(lookup=linux_name, task_info=linux_task, wsl=False):
    if not shutil.which("nvidia-smi"):
        return None
    try:
        fields = "index,name,utilization.gpu,memory.used,memory.total,uuid"
        devices = {
            r[5].strip(): dict(
                index=int(r[0]),
                name=r[1].strip(),
                load=num(r[2]),
                used=num(r[3]),
                total=num(r[4]),
                owners=None,
                tasks=[],
            )
            for r in gpu_csv(fields, "gpu")
            if len(r) == 6
        }
    except Exception:
        return None
    try:
        groups = {uid: {} for uid in devices}
        seen = set()
        try:
            rows = gpu_csv("gpu_uuid,pid,used_gpu_memory,process_name", "compute-apps")
        except subprocess.SubprocessError:
            rows = gpu_csv("gpu_uuid,pid,used_gpu_memory", "compute-apps")
        for row in rows:
            if len(row) < 3 or row[0].strip() not in devices or not row[1].strip().isdigit():
                continue
            ident = row[0].strip()
            pid = int(row[1])
            if (ident, pid) in seen:
                continue
            seen.add((ident, pid))
            user = lookup(pid) or "Invisible"
            try:
                task = task_info(pid)
            except (OSError, ValueError, IndexError):
                task = {}
            if wsl:
                # The WSL driver can expose host applications. Require a Linux PID and
                # reject Windows images even when their PID coincides with a Linux one.
                image = row[3].strip().lower() if len(row) > 3 else ""
                if not task.get("identity") or image.endswith(".exe") or ":\\" in image:
                    continue
            if not task.get("name") and len(row) >= 4:
                label = os.path.basename(row[3].strip())
                if label not in ("[N/A]", "[Not Found]", "[Insufficient Permissions]"):
                    task["name"] = label[:96]
            devices[ident]["tasks"].append(dict(task, pid=pid, user=user))
            item = groups[ident].setdefault(user, dict(name=user, mib=0, processes=0))
            memory = num(row[2])
            item["processes"] += 1
            item["mib"] = (
                item["mib"] + memory if item["mib"] is not None and memory is not None else None
            )
        for uid, g in devices.items():
            g["owners"] = list(groups[uid].values())
            g["tasks"].sort(key=lambda t: (t["user"], t["pid"]))
    except Exception:
        pass
    return list(devices.values())


def linux_stats(labels=None):
    result = {}
    names = {}
    own_pid = os.getpid()
    page_size = os.sysconf("SC_PAGE_SIZE")
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            pid = int(entry.name)
            if labels is not None and pid == own_pid:
                continue
            with open(entry.path + "/stat", "rb") as stream:
                prefix, rest = stream.read().rsplit(b")", 1)
            parts = rest.split()
            if parts[0] in (b"Z", b"X"):
                continue
            uid = entry.stat().st_uid
            if uid not in names:
                names[uid] = linux_name(entry.name)
            result[pid] = (
                parts[19],
                int(parts[11]) + int(parts[12]),
                int(parts[21]) * page_size,
                names[uid],
            )
            if labels is not None:
                labels[pid] = prefix.split(b"(", 1)[1].decode("utf-8", "replace")
        except (OSError, ValueError, IndexError):
            pass
    return result


def tick_delta(before, pid, born, ticks):
    old = before.get(pid)
    return max(0, ticks - old[1]) if old and old[0] == born else 0


def cpu_tasks(before, after, labels, owners, total_ticks):
    # Reuse the two /proc samples. Never read argv, environment or working directories.
    with open("/proc/uptime") as stream:
        uptime = float(stream.read().split()[0])
    hz = os.sysconf("SC_CLK_TCK")
    by_user = {owner["name"]: [] for owner in owners}
    for pid, (born, ticks, rss, user) in after.items():
        if user not in by_user or not labels.get(pid) or rss <= 0:
            continue
        delta = tick_delta(before, pid, born, ticks)
        by_user[user].append((delta, rss, pid, born))
    tasks = []
    for user, processes in by_user.items():
        processes.sort(key=lambda p: (-p[0], -p[1], p[2]))
        active = [p for p in processes if p[0] * 1000 >= max(1, total_ticks) or p[1] >= 256 * 2**20]
        # An account can reach the display threshold across several smaller processes.
        for _, _, pid, born in active or processes[:1]:
            tasks.append(
                dict(
                    user=user,
                    pid=pid,
                    name=labels[pid],
                    elapsed=max(0, int(uptime - int(born) / hz)),
                )
            )
    return tasks


def account_usage(before, after, ticks, gpu):
    accounts = {}

    def row(user):
        return accounts.setdefault(user, dict(name=user, cpu=0, rss=0, cards=[], processes=0))

    for pid, (born, t, memory, user) in after.items():
        if not user:
            continue
        a = row(user)
        a["cpu"] += tick_delta(before, pid, born, t)
        a["rss"] += max(0, memory)
    for g in gpu or []:
        for o in g.get("owners") or []:
            a = row(o["name"])
            a["cards"].append(g["index"])
            a["processes"] += o["processes"]
    keep = []
    for a in accounts.values():
        a["cpu"] = round(a["cpu"] * 100 / max(1, ticks), 1)
        a["rss"] = round(a["rss"] / 2**30, 2)
        if a["name"] == "Invisible":
            a["cpu"] = a["rss"] = None
        if a["cards"] or (a.get("cpu") or 0) >= 0.1 or (a.get("rss") or 0) >= 0.25:
            keep.append(a)
    return sorted(
        keep, key=lambda x: (-len(x["cards"]), -(x["cpu"] or 0), -(x["rss"] or 0), x["name"])
    )


def probe(pids, login=False, wsl=False):
    before = linux_stats()
    a, b = cpu()
    data = {
        row.split(":")[0]: int(row.split()[1])
        for row in open("/proc/meminfo")
        if row.startswith(("MemTotal:", "MemAvailable:"))
    }
    gpu = gpus(wsl=wsl)
    time.sleep(0.4)
    c, d = cpu()
    labels = {} if login and not gpu else None
    after = linux_stats(labels)
    owners = account_usage(before, after, c - a, gpu)
    mem = data["MemTotal"]
    disk = shutil.disk_usage(os.path.expanduser("~"))
    processes = {}
    starts = {}
    if pids:
        with open("/proc/stat") as stream:
            boot = next((int(row.split()[1]) for row in stream if row.startswith("btime ")), None)
        hz = os.sysconf("SC_CLK_TCK")
    for pid in pids:
        try:
            parts = open("/proc/" + str(int(pid)) + "/stat").read().rsplit(")", 1)[1].split()
            processes[str(pid)] = parts[19] if parts[0] != "Z" else ""
            if boot is not None and parts[0] != "Z":
                starts[str(pid)] = boot + int(parts[19]) / hz
        except FileNotFoundError:
            processes[str(pid)] = ""
        except Exception:
            pass
    result = dict(
        cpu=round(100 * (1 - (d - b) / max(1, c - a)), 1),
        cores=os.cpu_count(),
        memory=round(mem / 1048576, 2),
        mem_used=round((mem - data["MemAvailable"]) / 1048576, 2)
        if "MemAvailable" in data
        else None,
        disk=round(disk.total / 2**30, 1),
        disk_used=round(disk.used / 2**30, 1),
        gpu=gpu,
        processes=processes,
        process_starts=starts,
        owners=owners,
    )
    if wsl:
        # Report only watched CPU jobs and Linux GPU compute contexts. No desktop apps.
        watched_tasks = []
        for pid in pids:
            if not processes.get(str(pid)):
                continue
            try:
                task = linux_task(pid)
            except (OSError, ValueError, IndexError):
                continue
            if task.pop("identity") != processes[str(pid)]:
                continue
            watched_tasks.append(dict(task, pid=pid, user=linux_name(pid) or "Invisible"))
        result["watched_tasks"] = watched_tasks
        visible = {p["user"] for p in watched_tasks}
        visible.update(p["user"] for card in gpu or [] for p in card["tasks"])
        result["owners"] = [u for u in owners if u["name"] in visible]
    if labels is not None:
        try:
            result["tasks"] = cpu_tasks(before, after, labels, owners, c - a)
        except (OSError, ValueError, IndexError):
            pass
    return result


if __name__ == "__main__":
    print(
        "PANEL_JSON="
        + json.dumps(probe(globals().get("watched", []), wsl=globals().get("wsl_mode", False)))
    )
