"""Short read-only Slurm sample, sent to the login shell via the existing connector."""

import base64
import json
import os
import re
import socket
import stat
import subprocess
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

# These two values are injected by the bridge before executing the sample.
watched = globals().get("watched", [])
history = globals().get("history", [])
login_names = globals().get("login_names", [])


def get(*args):
    return subprocess.check_output(
        args, text=True, timeout=15, stderr=subprocess.DEVNULL, errors="replace"
    ).splitlines()


def seconds(s):
    a, sep, b = s.partition("-")
    return (int(a) * 86400 if sep else 0) + sum(
        int(v) * 60**i for i, v in enumerate(reversed((b if sep else a).split(":")))
    )


def timestamp(value):
    """Interpret Slurm's local date on the login host, where its zone is known."""
    try:
        return int(time.mktime(time.strptime(value, "%Y-%m-%dT%H:%M:%S")))
    except (ValueError, OverflowError, OSError):
        return None


def gpu(s):
    x = re.search(r"(?:^|,)gres/gpu=(\d+)", s)
    return int(x.group(1)) if x else 0


def gpu_model(f):
    types = re.findall(r"(?:^|,)gres/gpu:([^,=]+)=\d+", f.get("CfgTRES", ""))
    if not types:
        types = re.findall(r"(?:^|,)gpu:([^,:()]+):\d+", f.get("Gres", ""))
    return " / ".join(sorted(set(types))) or None


def hosts(spec, known):
    # Match compressed Slurm lists against the inventory, without expanding ranges.
    for term in re.findall(r"(?:[^,\[]|\[[^\]]*\])+", spec):
        if "[" not in term:
            if term in known:
                yield term
            continue
        chunks = re.split(r"\[([^\]]+)\]", term)
        ranges = [[v.split("-") for v in s.split(",")] for s in chunks[1::2]]
        pattern = re.compile(r"(\d+)".join(re.escape(s) for s in chunks[::2]))
        for name in known:
            match = pattern.fullmatch(name)
            if match and all(
                any(
                    int(v[0]) <= int(x) <= int(v[-1])
                    for v in choices
                    if all(n.isdigit() for n in v)
                )
                for x, choices in zip(match.groups(), ranges)
            ):
                yield name


def sensor(value):
    return float(value) if re.fullmatch(r"\d+(?:\.\d+)?", value or "") else None


def match_login_names(nodes):
    # Resolve aliases inside the cluster. Only the two names leave the login host.
    def addresses(name):
        try:
            return {
                x[4][0]
                for x in socket.getaddrinfo(name, None, socket.AF_INET)
                if not x[4][0].startswith("127.")
            }
        except OSError:
            return set()

    deadline = time.monotonic() + 3
    logins = {}
    for name in login_names:
        if time.monotonic() > deadline:
            return
        logins[name] = addresses(name)
    matches = {}
    for node in nodes:
        if time.monotonic() > deadline:
            return
        ips = addresses(node["name"])
        overlap = [k for k, v in logins.items() if ips.intersection(v)]
        if len(overlap) == 1:
            matches.setdefault(overlap[0], []).append(node)
    for name, values in matches.items():
        if len(values) == 1:
            values[0]["login_alias"] = name


def read_cards(name):
    """gpuinfo reports physical indexes. A missing section is not a zero reading."""
    cards = {}
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
        return cards
    try:
        output = subprocess.check_output(
            ["gpuinfo", name],
            encoding="utf-8",
            errors="replace",
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return cards
    card = None
    for line in re.sub(r"\x1b\[[0-9;]*m", "", output).splitlines():
        header = re.match(r"\s*=+\s*GPU\s+(\d+)\s*=+", line)
        if header:
            card = cards.setdefault(int(header[1]), {})
            continue
        if card is None:
            continue
        load = re.search(r"GPU\s*使用率.*?(\d+(?:\.\d+)?)\s*%", line)
        memory = re.search(r"(\d+)\s*MiB\s*/\s*(\d+)\s*MiB", line)
        if load and float(load[1]) <= 100:
            card["load"] = float(load[1])
        if memory:
            card.update(used=int(memory[1]), total=int(memory[2]))
        if "运行进程" in line:
            procs = re.findall(r"(\d+):([^,()\s]+)\(\d+\s*MiB\)", line)
            if procs:
                card["processes"] = [
                    dict(pid=int(pid), name=os.path.basename(name)[:100]) for pid, name in procs
                ]
    return cards


def reservations(known, jobs):
    # Keep only per-device grants for active jobs, never command lines or paths.
    result = {}
    job = None
    running = False
    for line in get("scontrol", "show", "job", "-dd"):
        if line.lstrip().startswith("JobId="):
            job = {"job": line.strip().split()[0].split("=", 1)[1]}
            running = False
        if job is None:
            continue
        match = re.search(r"\bJobName=(.*?)(?=\s+\w+=|$)", line)
        if match:
            label = match[1].strip()
            job["name"] = (os.path.basename(label) if label.startswith("/") else label)[:160]
        match = re.search(r"\bUserId=([^\s(]+)\(", line)
        if match:
            job["user"] = match[1]
        runtime = re.search(r"\bRunTime=((?:\d+-)?\d+:\d+(?::\d+)?)\b", line)
        if runtime:
            job["elapsed"] = seconds(runtime[1])
        if "JobState=" in line:
            running = bool(re.search(r"\bJobState=(?:RUNNING|COMPLETING)\b", line))
        allocation = re.search(r"\bAllocTRES=(\S+)", line)
        if running and allocation and job["job"] in jobs and "cpu=" in allocation[1]:
            jobs[job["job"]]["gpu_count"] = gpu(allocation[1])
        if not (running and job.get("user") and "GRES_IDX=" in line):
            continue
        spec = re.search(r"\bNodes=(\S+)", line)
        if not spec:
            continue
        for name in hosts(spec[1], known):
            for ids in re.findall(r"\bgpu(?::[^,()\s]+)?\(IDX:([\d,-]+)\)", line):
                for item in ids.split(","):
                    bounds = item.split("-")
                    if not all(x.isdigit() for x in bounds):
                        continue
                    for i in range(known[name]["gpus"]):
                        if int(bounds[0]) <= i <= int(bounds[-1]):
                            result.setdefault((name, i), {})[job["job"]] = job
    return result


def add_devices(nodes, jobs):
    known = {n["name"]: n for n in nodes if n["gpus"]}
    if not known:
        return
    with ThreadPoolExecutor(max_workers=3) as pool:
        samples = {name: pool.submit(read_cards, name) for name in known}
        try:
            assigned = reservations(known, jobs)
        except Exception:
            assigned = {}
        # Count distinct physical grants only once, even for shared partitions.
        grants = {}
        for group in assigned.values():
            for jid in group:
                if jid in jobs:
                    grants[jid] = grants.get(jid, 0) + 1
        for jid, count in grants.items():
            jobs[jid]["gpu_count"] = max(count, jobs[jid].get("gpu_count", 0))
        for name, n in known.items():
            try:
                readings = samples[name].result()
            except Exception:
                readings = {}
            n["devices"] = []
            complete = sum((name, i) in assigned for i in range(n["gpus"])) == n["gpu"]
            for i in range(n["gpus"]):
                values = readings.get(i, {})
                runs = list(assigned.get((name, i), {}).values())
                users = {t["user"] for t in runs}
                procs = values.pop("processes", [])
                owners = [dict(name=u) for u in sorted(users)] if users else None
                if (
                    not users
                    and not procs
                    and complete
                    and values.get("load") == 0
                    and values.get("used", 999) <= 16
                ):
                    owners = []
                n["devices"].append(dict(index=i, owners=owners, tasks=runs or procs, **values))


def job_readings(wd, jid, n):
    # Accept only the current user's sensor file for this running job and this node.
    if not os.path.isabs(wd) or not re.fullmatch(r"[\w-]+", n["name"]):
        return
    folder = os.path.join(wd, ".coding-panel")
    meta = os.lstat(folder)
    if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.getuid():
        return
    path = os.path.join(folder, jid + "-" + n["name"] + ".json")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_size > 16384:
            return
        doc = json.loads(stream.read(16385))
    if doc.get("job") != jid or doc.get("node") != n["name"]:
        return
    ts = doc["sampled"]
    if type(ts) not in (int, float) or not -5 <= time.time() - ts <= 90:
        return

    def valid(v, limit):
        return type(v) in (int, float) and 0 <= v <= limit

    current = n.setdefault("telemetry", {"sampled": ts})
    if ts >= current["sampled"]:
        current["sampled"] = ts
        for k, limit in (("cpu", 100), ("load", 1e6), ("memory", 1e6), ("mem_used", 1e6)):
            if valid(doc.get(k), limit):
                current[k] = doc[k]


nodes = []
for line in get("scontrol", "show", "nodes", "-o"):
    f = dict(p.split("=", 1) for p in line.split() if "=" in p)
    if "NodeName" not in f:
        continue
    # Return only an explicit machine identifier, never a cluster address.
    candidates = (f.get(k, "").split(".")[0] for k in ("NodeName", "NodeHostName", "NodeAddr"))
    machine_id = next((v for v in candidates if re.fullmatch(r"c\d+b\d+n\d+", v, re.I)), None)
    nodes.append(
        dict(
            name=f["NodeName"],
            machine_id=machine_id,
            model=gpu_model(f),
            part=f.get("Partitions", "").split(","),
            state=f.get("State", ""),
            load=sensor(f.get("CPULoad")),
            free_mib=sensor(f.get("FreeMem")),
            total_mib=sensor(f.get("RealMemory")),
            cpu=int(f.get("CPUAlloc", 0)),
            cores=int(f.get("CPUTot", 0)),
            gpu=gpu(f.get("AllocTRES", "")),
            gpus=gpu(f.get("CfgTRES", "")),
        )
    )
if not nodes:
    raise ValueError()
# The account queue is queried only for job IDs attached by an Agent.
# Node occupancy below is independent of the Worktop watch list.
jobs = {}
reports = []
if watched or history:
    os.environ.pop("SLURM_TIME_FORMAT", None)
if watched:
    try:
        queue = get(
            "squeue",
            "-h",
            "-u",
            os.environ["USER"],
            "--jobs=" + ",".join(watched),
            "-o",
            "%i|%T|%M|%P|%b|%S|%R|%Z",
        )
    except subprocess.CalledProcessError:
        # A job that has already left the queue can make a targeted lookup fail.
        queue = []
    for line in queue:
        id, state, elapsed, part, request, start, reason, wd = line.split("|", 7)
        if id not in watched:
            continue
        jobs[id] = dict(
            state=state,
            start=timestamp(start),
            elapsed=seconds(elapsed),
            part=part,
            request=request,
            reason=reason.strip("()"),
        )
        if state == "RUNNING" and "gpu:" not in request:
            reports.append((wd, id, reason))
missing = [x for x in watched + history if x not in jobs]
if missing:
    try:
        for line in get(
            "sacct",
            "-n",
            "-X",
            "-P",
            "-u",
            os.environ["USER"],
            "-j",
            ",".join(missing),
            "-o",
            "JobID,State,ElapsedRaw,Partition,ExitCode,Start,End",
        ):
            id, state, elapsed, part, code, start, end = line.split("|")[:7]
            if id in missing:
                jobs[id] = dict(
                    state=state.split()[0].rstrip("+"),
                    start=timestamp(start),
                    end=timestamp(end),
                    elapsed=int(elapsed),
                    part=part,
                    request="",
                    reason="exit " + code,
                )
    except Exception:
        pass
owners = None
try:
    counts = {}
    users = {n["name"]: set() for n in nodes}
    cpu_jobs = {n["name"]: {} for n in nodes if not n["gpus"]}
    for line in get("squeue", "-h", "-t", "RUNNING,COMPLETING", "-o", "%u|%P|%C|%N|%i|%M|%j"):
        fields = line.strip().split("|", 6)
        if len(fields) != 7:
            continue
        user, partition, cores, spec, jid, runtime, label = fields
        if not user:
            continue
        job = dict(
            user=user,
            job=jid,
            name=(os.path.basename(label) if label.startswith("/") else label)[:160],
        )
        if re.fullmatch(r"(?:\d+-)?\d+:\d+(?::\d+)?", runtime):
            job["elapsed"] = seconds(runtime)
        for node in hosts(spec, users):
            users[node].add(user)
            if node in cpu_jobs:
                cpu_jobs[node][jid] = job
        row = counts.setdefault(user, dict(name=user, jobs=0, cores=0, parts={}))
        row["jobs"] += 1
        row["cores"] += int(cores)
        row["parts"][partition] = row["parts"].get(partition, 0) + 1
    owners = sorted(counts.values(), key=lambda x: (-x["cores"], x["name"]))
    for n in nodes:
        n["users"] = sorted(users[n["name"]])
        if n["name"] in cpu_jobs:
            n["tasks"] = sorted(cpu_jobs[n["name"]].values(), key=lambda j: (j["user"], j["job"]))
except Exception:
    pass
try:
    match_login_names(nodes)
except Exception:
    pass
try:
    add_devices(nodes, jobs)
except Exception:
    pass
known = {n["name"]: n for n in nodes}
for wd, jid, spec in reports:
    for name in hosts(spec, known):
        try:
            job_readings(wd, jid, known[name])
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
print(
    "CPRESULT"
    + base64.b64encode(
        zlib.compress(json.dumps(dict(nodes=nodes, jobs=jobs, owners=owners)).encode())
    ).decode()
    + "CPEND",
    flush=True,
)
