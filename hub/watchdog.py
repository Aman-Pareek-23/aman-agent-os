#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
AmanAgent OS — Self-Healing Master Watchdog & GitHub Remote-Restart Executor (`watchdog.py`).

Triggered every 45 seconds by `launchd` (`StartInterval=45` + `RunAtLoad=true`):
  1. Verifies every local service port & daemon (`:8787` Hub, `:8890`/`:8891` SplitPulse Pro,
     `:3001` FreeLLMAPI, `:8931` Offline Playwright MCP, `:11434` Ollama, `slack-bridge`, `remote-tunnel`).
     Automatically kickstarts any crashed/stopped service with zero human intervention!
  2. Polls `Aman-Pareek-23/aman-agent-os` open issues authored strictly by `Aman-Pareek-23`
     with `[REMOTE-RESTART]` in title or `remote-restart` label — allowing Aman to trigger a full
     clean restart of all Mac mini services & Cloudflare tunnels directly from GitHub on his phone
     even if every tunnel went down!
"""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import Any

HUB_DIR = Path(__file__).resolve().parent
GH_BIN = Path.home() / ".local" / "bin" / "gh"
ALLOWED_GITHUB_OWNER = "Aman-Pareek-23"
GH_REPO = "Aman-Pareek-23/aman-agent-os"
LOG_FILE = Path.home() / ".local-agent" / "logs" / "watchdog.log"

PORT_SERVICES: list[tuple[int, str]] = [
    (8787, "com.amanpareek.aman-agent-dashboard"),
    (8890, "com.amanpareek.splitpulse-pro"),
    (8891, "com.amanpareek.splitpulse-pro"),
    (3001, "com.amanpareek.freellmapi"),
    (20128, "com.amanpareek.omniroute"),
    (8931, "com.amanpareek.playwright-mcp"),
]

PROCESS_SERVICES: list[tuple[str, str]] = [
    ("slack_bridge.py", "com.amanpareek.slack-bridge"),
    ("remote_tunnel.py", "com.amanpareek.remote-tunnel"),
]


def _log(msg: str) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n"
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass
    print(line, end="", flush=True)


def _port_up(port: int, timeout: float = 1.2) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _internet_up(timeout: float = 0.8) -> bool:
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def _kickstart_label(label: str) -> bool:
    uid = os.getuid()
    plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    res = subprocess.run(
        ["/bin/launchctl", "kickstart", "-k", f"gui/{uid}/{label}"],
        capture_output=True,
        text=True,
    )
    if res.returncode == 0:
        return True
    if plist.is_file():
        subprocess.run(["/bin/launchctl", "bootout", f"gui/{uid}", str(plist)], capture_output=True)
        b = subprocess.run(["/bin/launchctl", "bootstrap", f"gui/{uid}", str(plist)], capture_output=True)
        return b.returncode == 0
    return False


def restart_all_services(include_dashboard: bool = True, include_tunnel: bool = False) -> list[str]:
    restarted: list[str] = []
    labels = [
        "com.amanpareek.playwright-mcp",
        "com.amanpareek.freellmapi",
        "com.amanpareek.omniroute",
        "com.amanpareek.splitpulse-pro",
        "com.amanpareek.slack-bridge",
    ]
    if include_tunnel:
        labels.append("com.amanpareek.remote-tunnel")
    if include_dashboard:
        labels.append("com.amanpareek.aman-agent-dashboard")

    if not _port_up(11434):
        subprocess.run(["/usr/bin/open", "-g", "-a", "Ollama"], check=False, capture_output=True)
        restarted.append("Ollama.app")

    for lbl in labels:
        if _kickstart_label(lbl):
            restarted.append(lbl)
    return restarted


def heal_local_services() -> list[str]:
    healed: list[str] = []

    if not _port_up(11434):
        _log("Ollama (:11434) down -> launching Ollama.app in background...")
        subprocess.run(["/usr/bin/open", "-g", "-a", "Ollama"], check=False, capture_output=True)
        healed.append("Ollama.app")

    kicked: set[str] = set()
    for port, label in PORT_SERVICES:
        if label not in kicked and not _port_up(port):
            _log(f"Port :{port} down -> auto-healing {label}...")
            if _kickstart_label(label):
                healed.append(label)
                kicked.add(label)

    try:
        ps_out = subprocess.check_output(["/bin/ps", "-axo", "args"], text=True, timeout=3)
    except Exception:
        ps_out = ""

    for needle, label in PROCESS_SERVICES:
        if label not in kicked and needle not in ps_out:
            _log(f"Daemon {needle} not running -> auto-healing {label}...")
            if _kickstart_label(label):
                healed.append(label)
                kicked.add(label)

    return healed


def check_github_remote_triggers() -> None:
    """Allow Aman to restart all Mac mini services from GitHub on any device even if tunnels died."""
    if not GH_BIN.is_file() or not _internet_up():
        return
    env = dict(os.environ)
    env["PATH"] = f"{Path.home() / '.local/bin'}:/usr/local/bin:/usr/bin:/bin"
    res = subprocess.run(
        [str(GH_BIN), "api", f"repos/{GH_REPO}/issues?state=open&per_page=10"],
        env=env,
        capture_output=True,
        text=True,
        timeout=12,
    )
    if res.returncode != 0:
        return
    try:
        issues: list[dict[str, Any]] = json.loads(res.stdout)
    except Exception:
        return

    for iss in issues:
        if "pull_request" in iss:
            continue
        author = ((iss.get("user") or {}).get("login") or "").strip()
        if author.lower() != ALLOWED_GITHUB_OWNER.lower():
            continue
        title = str(iss.get("title") or "")
        labels = [str((lb or {}).get("name") or "").lower() for lb in (iss.get("labels") or [])]
        if "[remote-restart]" in title.lower() or "remote-restart" in labels:
            num = iss["number"]
            _log(f"GitHub Remote-Restart Issue #{num} by {author} detected -> restarting all services & tunnels!")
            restarted = restart_all_services(include_dashboard=True, include_tunnel=True)
            time.sleep(8)
            # Force fresh GitHub Pages sync
            subprocess.run(
                [sys.executable, str(HUB_DIR / "remote_tunnel.py"), "--sync-once"],
                env=env,
                check=False,
                capture_output=True,
                timeout=20,
            )
            comment = (
                f"✅ **Apple M6 Mac Mini Watchdog executed full remote restart** at `{datetime.now().strftime('%Y-%m-%d %H:%M:%S IST')}`.\n\n"
                f"- **Restarted services:** `{', '.join(restarted)}`\n"
                f"- **Live Portal updated:** https://aman-pareek-23.github.io/aman-agent-os/\n\n"
                "Closing this trigger issue automatically."
            )
            subprocess.run(
                [str(GH_BIN), "issue", "comment", str(num), "--repo", GH_REPO, "--body", comment],
                env=env,
                check=False,
                capture_output=True,
                timeout=12,
            )
            subprocess.run(
                [str(GH_BIN), "issue", "close", str(num), "--repo", GH_REPO],
                env=env,
                check=False,
                capture_output=True,
                timeout=12,
            )


def main() -> int:
    if "--restart-all" in sys.argv:
        restarted = restart_all_services(include_dashboard="--no-dashboard" not in sys.argv)
        print(json.dumps({"ok": True, "restarted": restarted}))
        return 0

    heal_local_services()
    check_github_remote_triggers()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
