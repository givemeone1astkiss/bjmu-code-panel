"""Read a login node's current telemetry. No process arguments or file traversal."""

import base64
import grp
import json
import os
import pwd
import re
import socket
import subprocess
import zlib

# The bridge prefixes this payload with the Linux sampler and target mounts.
quota_paths = globals().get("quota_paths", [])
probe = globals()["probe"]


def run(*cmd):
    return subprocess.run(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3
    ).stdout.decode("utf-8", "replace")


def quota(fs, flag, account):
    try:
        text = run("lfs", "quota", flag, account, fs)
        match = re.search(r"(?m)^\s*" + re.escape(fs) + r"\s+(\d+)\*?\s+(\d+)\*?\s+(\d+)", text)
        if match:
            used, soft, hard = map(int, match.groups())
            return dict(used=used, limit=hard or soft or None, soft=soft or None)
    except Exception:
        pass
    return None


def storage():
    user = pwd.getpwuid(os.getuid()).pw_name
    group = grp.getgrgid(os.getgid()).gr_name
    result = dict(user=user, group=group, filesystems={})
    for fs in quota_paths:
        result["filesystems"][fs[1:]] = dict(
            user=quota(fs, "-u", user), group=quota(fs, "-g", group)
        )
    return result


def sample():
    name = socket.gethostname().split(".")[0]
    # bridge.py includes linux_probe.py. Keep the original login snapshot units (KiB).
    item = probe([], login=True)
    item.update(name=name, load=round(os.getloadavg()[0], 2))
    item.pop("processes", None)
    for field in ("memory", "mem_used"):
        if item.get(field) is not None:
            item[field] = round(item[field] * 1048576)
    try:
        item["users"] = len(set(s.split()[0] for s in run("who").splitlines() if s.strip()))
    except Exception:
        pass
    result = dict(login=item)
    if quota_paths:
        try:
            result["storage"] = storage()
        except Exception:
            pass
    return result


try:
    data = sample()
except Exception:
    data = {}
print(
    "CPRESULT" + base64.b64encode(zlib.compress(json.dumps(data).encode())).decode() + "CPEND",
    flush=True,
)
