"""Optional BJMU CPU and RAM sampler. Run from a Slurm script in the job's working directory."""

import json
import os
import re
import socket
import sys
import tempfile
import time
from pathlib import Path


def ticks():
    with open("/proc/stat") as f:
        row = list(map(int, f.readline().split()[1:9]))
    return sum(row), row[3] + row[4]


def readings():
    first, idle = ticks()
    time.sleep(0.4)
    last, now = ticks()
    with open("/proc/meminfo") as f:
        mem = {
            s.split(":")[0]: int(s.split()[1])
            for s in f
            if s.startswith(("MemTotal:", "MemAvailable:"))
        }
    sample = {"sampled": time.time(), "load": os.getloadavg()[0]}
    if last > first:
        sample["cpu"] = round(100 * (1 - (now - idle) / (last - first)), 1)
    if "MemAvailable" in mem:
        sample.update(
            memory=mem["MemTotal"] / 2**20, mem_used=(mem["MemTotal"] - mem["MemAvailable"]) / 2**20
        )
    return sample


def main():
    job = os.environ.get("SLURM_JOB_ID", "")
    if os.getenv("SLURM_ARRAY_JOB_ID") and os.getenv("SLURM_ARRAY_TASK_ID"):
        job = os.environ["SLURM_ARRAY_JOB_ID"] + "_" + os.environ["SLURM_ARRAY_TASK_ID"]
    node = socket.gethostname().split(".")[0]
    if not re.fullmatch(r"\d+(?:_\d+)?", job) or not re.fullmatch(r"[\w-]+", node):
        sys.exit("Start this monitor inside the Slurm job.")
    folder = Path.cwd() / ".coding-panel"
    folder.mkdir(exist_ok=True, mode=0o700)
    if folder.is_symlink() or folder.stat().st_uid != os.getuid():
        sys.exit("Invalid sensor folder")
    target = folder / (job + "-" + node + ".json")
    parent = os.getppid()
    while parent > 1 and os.getppid() == parent:
        sample = readings()
        with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as tmp:
            json.dump(dict(sample, job=job, node=node), tmp, allow_nan=False)
        os.replace(tmp.name, str(target))
        if "--once" in sys.argv:
            return
        time.sleep(30)


if __name__ == "__main__":
    main()
