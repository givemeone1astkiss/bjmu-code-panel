"""Run under WSL. Keep one bhc terminal per service, never forward or log authentication text."""

import base64
import fcntl
import json
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import time
import zlib
from itertools import chain
from pathlib import Path

bhc = shutil.which("bhc") or str(Path.home() / ".local/bin/bhc")


def out(data):
    print(json.dumps(data, separators=(",", ":")), flush=True)


def fail(error):
    out({"error": error})
    raise SystemExit(1)


def watch_parent(inputs=(), timeout=0):
    # Requests are strictly serial. While one is in flight the only possible
    # input from Windows is EOF, e.g. when the user disables BJMU monitoring.
    ready, _, _ = select.select([sys.stdin, *inputs], [], [], timeout)
    if sys.stdin in ready:
        raise SystemExit(0)
    return ready


def vpn_ready():
    with subprocess.Popen(
        [bhc, "vpn-status"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as check:
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                watch_parent()
                try:
                    output, _ = check.communicate(timeout=0.5)
                    return b"VPN ready: yes" in output
                except subprocess.TimeoutExpired:
                    continue
            return False
        finally:
            if check.poll() is None:
                check.kill()


def wait(pat, timeout=55):
    end = time.monotonic() + timeout
    buf = b""
    while time.monotonic() < end:
        ready = watch_parent([fd], 1)
        if not ready:
            continue
        data = os.read(fd, 16384)
        if not data:
            break
        buf = (buf + data)[-1048576:]
        plain = re.sub(rb"\x1b\[[0-9;?]*[ -/]*[@-~]", b"", buf)
        match = re.search(pat, plain)
        if match:
            return match
        if any(
            msg in plain
            for msg in [
                b"Permission denied",
                b"Connection closed by",
                b"Connection reset by",
                b"Connection timed out",
            ]
        ):
            fail("channel")
    fail("shell_timeout")


def enter(name):
    wait(rb"@" + name.encode() + rb"[^\r\n]{0,160}[\]#$][#$ ]{1,3}", 75 if name == primary else 24)
    os.write(fd, b"stty -echo; printf 'CP%s\\n' READY\r")
    wait(b"CPREADY", 10)


def switch(name):
    # Resolve the named asset in the current bastion menu, never rely on its position.
    os.write(fd, b"stty echo; exit\r")
    wait("按下 ENTER".encode(), 12)
    time.sleep(0.25)
    os.write(fd, b"\r")
    menu = wait("请选择目标资产".encode(), 14).string
    choice = re.search(rb"(?m)^\s*(\d+)\s*[:.)][^\r\n]*\b" + name.encode() + rb"\b", menu)
    if not choice:
        fail("missing_asset")
    os.write(fd, choice[1] + b"\r")
    enter(name)


def probe(src):
    watch_parent()
    payload = base64.b64encode(zlib.compress(src.encode(), 9))
    if len(payload) > 30000:
        fail("request")
    # Keep each line below the PTY's input limit, even with a long squeue watchlist.
    for i in range(0, len(payload), 3000):
        os.write(
            fd,
            b"cp_sample=" + (b"" if not i else b"\x24{cp_sample}") + payload[i : i + 3000] + b"\r",
        )
    os.write(
        fd,
        b"python3 -c 'import sys,base64,zlib;exec(zlib.decompress(base64.b64decode(sys.argv[1])))' \"$cp_sample\"; unset cp_sample\r",
    )
    m = wait(rb"CPRESULT([A-Za-z0-9+/=\r\n]{10,900000}?)CPEND", 50)
    return json.loads(zlib.decompress(base64.b64decode(m[1])))


def main():
    global fd, primary
    primary = sys.argv[1]
    if not re.fullmatch(r"login0[1-7]", primary):
        fail("request")
    first = sys.stdin.readline()
    if not first:
        return
    watch_parent()
    if not vpn_ready():
        fail("vpn")
    watch_parent()
    child, fd = pty.fork()
    if child == 0:
        fcntl.ioctl(1, termios.TIOCSWINSZ, struct.pack("HHHH", 45, 4096, 0, 0))
        os.execv(bhc, [bhc, "ssh", "-N", str(int(primary[5:]))])
    try:
        active = primary
        enter(active)
        attrs = termios.tcgetattr(fd)
        attrs[0] &= ~(termios.ICRNL | termios.INLCR | termios.IGNCR)
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        code = Path(__file__).with_name("slurm_probe.py").read_text(encoding="utf-8")
        # Reuse the SSH sampler, with its standalone entry point disabled.
        login = "__name__='login_probe'\n" + Path(__file__).with_name("linux_probe.py").read_text(
            encoding="utf-8"
        )
        login += "\n" + Path(__file__).with_name("login_probe.py").read_text(encoding="utf-8")
        for line in chain((first,), sys.stdin):
            message = json.loads(line)
            request = message["target"]
            name = primary if isinstance(request, list) else request
            if name not in message["nodes"] or not re.fullmatch(r"login0[1-7]", name):
                fail("request")
            if name != active:
                switch(name)
                active = name
            if isinstance(request, list):
                ids = [i for i in request if re.fullmatch(r"\d+(?:_\d+)?", i)][:150]
                history = [
                    i for i in message.get("history", []) if re.fullmatch(r"\d+(?:_\d+)?", i)
                ][:50]
                out(
                    probe(
                        "watched="
                        + repr(ids)
                        + "\nhistory="
                        + repr(history)
                        + "\nlogin_names="
                        + repr(message["nodes"])
                        + "\n"
                        + code
                    )
                )
            else:
                out(probe("quota_paths=" + repr(message["mounts"]) + "\n" + login))
        # Only issue shell commands on a normal, idle disconnect. Cancellation
        # can also arrive while BHC is still authenticating or switching hosts.
        os.write(fd, b"exit\r")
        time.sleep(0.25)
        os.write(fd, b"q\r")
        time.sleep(0.15)
    finally:
        try:
            os.close(fd)
            if not os.waitpid(child, os.WNOHANG)[0]:
                os.kill(child, signal.SIGHUP)
        except OSError:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        fail("channel")
