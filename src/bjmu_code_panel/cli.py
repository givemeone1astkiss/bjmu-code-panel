"""Manage one local panel instance per workspace."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import webbrowser

from .panel_paths import CONFIG_DIR, DATA, PACKAGE, ROOT
from .runtime import child_command, child_environment

CONFIG_PATH = CONFIG_DIR / "config.json"
TEMPLATE = PACKAGE / "defaults" / "config.example.json"
MARKER = DATA / "service.json"


def initialize():
    """Create local defaults once. Never merge, replace or print a user's config."""
    template = TEMPLATE.read_bytes()
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        with CONFIG_PATH.open("xb") as output:
            output.write(template)
    except FileExistsError:
        return False
    return True


def check(settings, display):
    """Check local prerequisites only. Never open an SSH session or read credentials."""
    distro = settings["wsl"]
    if os.name != "nt":
        print("The BJMU connector requires Windows with WSL.")
        return 1
    if not shutil.which("wsl.exe"):
        print("Missing wsl.exe. Install WSL and the configured distribution.")
        return 1
    checks = {"python3": "command -v python3"}
    if display["platforms"]["bjmu"]["enabled"]:
        checks["bhc"] = 'command -v bhc || test -x "$HOME/.local/bin/bhc"'
    passed = True
    for name, script in checks.items():
        result = subprocess.run(
            ["wsl.exe", "-d", distro, "--exec", "sh", "-c", script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
        ok = result.returncode == 0
        print(f"WSL {distro} / {name}: {'OK' if ok else 'unavailable'}")
        passed &= ok
    return 0 if passed else 1


def own_service(server):
    """A matching port alone cannot identify a panel from this checkout."""
    try:
        health = server.call("/api/health")
    except (OSError, ValueError):
        return False
    try:
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        marker = {}
    if (
        isinstance(health, dict)
        and isinstance(marker, dict)
        and health.get("service") == "Coding Panel"
        and marker.get("url") == server.URL
        and marker.get("pid") == health.get("pid")
    ):
        return True
    raise ValueError(
        f"Port {server.PORT} belongs to another instance. Choose a different local port."
    )


def start_service(server):
    if own_service(server):
        return
    log = server.LOGS["service"]
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as output:
        proc = subprocess.Popen(
            child_command("serve"),
            cwd=ROOT,
            env=child_environment(),
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=output,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            start_new_session=os.name != "nt",
        )
    for _ in range(60):
        if proc.poll() is not None:
            break
        if MARKER.is_file() and own_service(server):
            return
        time.sleep(0.2)
    raise OSError(f"Cannot start. Check {log} and port {server.PORT}.")


def stop_service(server):
    if not own_service(server):
        print("Service is not running.")
        return
    token = server.call("/api/snapshot")["token"]
    server.call("/api/actions", {"action": "stop"}, token)
    for _ in range(100):
        if not MARKER.exists() and not own_service(server):
            print("Stopped.")
            return
        time.sleep(0.2)
    raise OSError("Service is still stopping.")


def dispatch(argv):
    parser = argparse.ArgumentParser(
        prog="bjmu-code-panel", description="Local BJMU HPC and WSL dashboard"
    )
    sub = parser.add_subparsers(dest="command")
    for name, help_text in (
        ("init", "Create a local config if missing"),
        ("check", "Validate config and local prerequisites"),
        ("open", "Start the service and open Resources (default)"),
        ("start", "Start the background service"),
        ("status", "Check the local service"),
        ("stop", "Stop this workspace's service"),
        ("serve", "Run in the foreground"),
        ("agent", "Manage tasks, project logs, assets and documents"),
    ):
        sub.add_parser(name, help=help_text)
    action = "agent" if argv[:1] == ["agent"] else (parser.parse_args(argv).command or "open")
    created = initialize()
    from .configuration import CONFIG, FILES

    if FILES.current[2]:
        raise ValueError(FILES.current[2])
    if action == "init":
        print(("Created " if created else "Kept ") + str(CONFIG_PATH))
    elif action == "check":
        return check(CONFIG, FILES.current[1])
    elif action == "agent":
        from .agent import main

        return main(argv[1:])
    else:
        from . import server

        if action == "serve":
            server.serve()
        elif action == "stop":
            stop_service(server)
        elif action == "status":
            if not own_service(server):
                print("Stopped.")
                return 1
            print(f"Running at {server.URL}/#resources")
        else:
            start_service(server)
            url = server.URL + "/#resources"
            print(url)
            if action == "open":
                webbrowser.open(url)
    return 0


def main():
    try:
        return dispatch(sys.argv[1:])
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
