#!/usr/bin/env python3
"""
Deterministic macOS Control CLI (Zero external dependencies).
Wraps native macOS tools (osascript, shortcuts, open, pbcopy/pbpaste, screencapture, vm_stat)
so local AI agents can reliably inspect and automate the Mac without fragile GUI clicking.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def _run(cmd: list[str], input_text: str | None = None, timeout: int = 15) -> tuple[int, str, str]:
    r = subprocess.run(cmd, input=input_text, text=True, capture_output=True, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def cmd_notify(args: argparse.Namespace) -> None:
    t = args.title.replace('"', "'")
    m = args.message.replace('"', "'")
    rc, _, err = _run(["/usr/bin/osascript", "-e", f'display notification "{m}" with title "{t}"'])
    print(json.dumps({"ok": rc == 0, "error": err}))


def cmd_sysinfo(_: argparse.Namespace) -> None:
    _, cpu, _ = _run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"])
    _, mem_b, _ = _run(["/usr/sbin/sysctl", "-n", "hw.memsize"])
    mem_gb = round(int(mem_b) / (1024**3), 1) if mem_b.isdigit() else 0
    du = shutil.disk_usage("/")
    # Use lsappinfo (zero TCC Automation dialog required)
    _, raw_apps, _ = _run(["/usr/bin/lsappinfo", "visibleProcessList"])
    apps = [tok.strip(' "') for tok in raw_apps.replace("ASN:", "\n").splitlines() if "-" in tok]
    # Clean app names from lsappinfo output like `0x0-0x123-"Google Chrome"`
    clean_apps = []
    for a in apps:
        if '"' in a:
            clean_apps.append(a.split('"')[1])
    print(
        json.dumps(
            {
                "cpu": cpu,
                "memory_gb": mem_gb,
                "disk_free_gb": round(du.free / (1024**3), 1),
                "disk_total_gb": round(du.total / (1024**3), 1),
                "visible_apps": clean_apps,
            },
            indent=2,
        )
    )


def cmd_shortcuts_list(_: argparse.Namespace) -> None:
    rc, out, err = _run(["/usr/bin/shortcuts", "list"])
    items = [l.strip() for l in out.splitlines() if l.strip()] if rc == 0 else []
    print(json.dumps({"ok": rc == 0, "shortcuts": items, "error": err}, indent=2))


def cmd_shortcuts_run(args: argparse.Namespace) -> None:
    rc, out, err = _run(["/usr/bin/shortcuts", "run", args.name], timeout=60)
    print(json.dumps({"ok": rc == 0, "output": out, "error": err}, indent=2))


def cmd_open(args: argparse.Namespace) -> None:
    cmd = ["/usr/bin/open"]
    if args.app:
        cmd += ["-a", args.app]
    cmd.append(args.target)
    rc, _, err = _run(cmd)
    print(json.dumps({"ok": rc == 0, "target": args.target, "error": err}))


def cmd_clipboard_get(_: argparse.Namespace) -> None:
    rc, out, err = _run(["/usr/bin/pbpaste"])
    print(json.dumps({"ok": rc == 0, "text": out[:4000], "error": err}))


def cmd_clipboard_set(args: argparse.Namespace) -> None:
    rc, _, err = _run(["/usr/bin/pbcopy"], input_text=args.text)
    print(json.dumps({"ok": rc == 0, "chars": len(args.text), "error": err}))


def cmd_screenshot(args: argparse.Namespace) -> None:
    out = Path(args.output).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    rc, _, err = _run(["/usr/sbin/screencapture", "-x", str(out)])
    print(json.dumps({"ok": rc == 0 and out.is_file(), "path": str(out), "error": err}))


def main() -> None:
    parser = argparse.ArgumentParser(description="Deterministic macOS Control CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_n = sub.add_parser("notify", help="Send a native macOS Notification")
    p_n.add_argument("title")
    p_n.add_argument("message")
    p_n.set_defaults(func=cmd_notify)

    p_s = sub.add_parser("sysinfo", help="CPU, RAM, disk, and visible apps summary")
    p_s.set_defaults(func=cmd_sysinfo)

    p_sl = sub.add_parser("shortcuts-list", help="List available macOS Shortcuts")
    p_sl.set_defaults(func=cmd_shortcuts_list)

    p_sr = sub.add_parser("shortcuts-run", help="Run a macOS Shortcut by name")
    p_sr.add_argument("name")
    p_sr.set_defaults(func=cmd_shortcuts_run)

    p_o = sub.add_parser("open", help="Open a file, folder, URL, or app")
    p_o.add_argument("target")
    p_o.add_argument("--app", default="")
    p_o.set_defaults(func=cmd_open)

    p_cg = sub.add_parser("clipboard-get", help="Read clipboard text")
    p_cg.set_defaults(func=cmd_clipboard_get)

    p_cs = sub.add_parser("clipboard-set", help="Write text to clipboard")
    p_cs.add_argument("text")
    p_cs.set_defaults(func=cmd_clipboard_set)

    p_sc = sub.add_parser("screenshot", help="Take silent macOS screenshot")
    p_sc.add_argument("output")
    p_sc.set_defaults(func=cmd_screenshot)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
