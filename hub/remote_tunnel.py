#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
AmanAgent OS — Indestructible Self-Healing Dual-Tunnel & GitHub Pages Auto-Sync Supervisor.

1. Runs 24/7 with ZERO crashes even when internet is unplugged for hours:
   - Offline: idles at 0% CPU while `:8787`, `:8891`, `Qwen4-35B-A3B`, `mflux` & `Ollama` work 100% offline.
   - Online: supervises TWO Cloudflare Edge HTTPS tunnels (`:8787` AmanAgent OS + `:8891` SplitPulse Pro)
     and auto-heals zombie tunnels after Mac wake or ISP reconnects.
2. Publishes non-secret `docs/live-state.json` to GitHub Pages (`https://aman-pareek-23.github.io/aman-agent-os/`)
   via GitHub REST API (`gh api`) so Aman's ONE permanent bookmark NEVER breaks when tunnel URLs rotate!
"""
from __future__ import annotations

import base64
from datetime import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from typing import Any

HUB_DIR = Path(__file__).resolve().parent
LOCAL_AGENT_ROOT = HUB_DIR.parent
DOCS_STATE_FILE = LOCAL_AGENT_ROOT / "docs" / "live-state.json"

AUTH_FILE = Path.home() / ".local-agent" / "remote_auth.json"
URL_FILE = Path.home() / ".local-agent" / "remote_tunnel_url.txt"
SPLIT_URL_FILE = Path.home() / ".local-agent" / "splitpulse_tunnel_url.txt"
PORTAL_CFG_FILE = Path.home() / ".local-agent" / "github_portal.json"
SLACK_CFG = Path.home() / ".local-agent" / "slack_config.json"
CLOUDFLARED_BIN = Path.home() / ".local" / "bin" / "cloudflared"
GH_BIN = Path.home() / ".local" / "bin" / "gh"

DEFAULT_GH_REPO = "Aman-Pareek-23/aman-agent-os"
DEFAULT_PORTAL_URL = "https://aman-pareek-23.github.io/aman-agent-os/"

TRYCF_RE = re.compile(r"(https://[a-z0-9-]+\.trycloudflare\.com)", re.I)


def is_internet_online(timeout: float = 1.0) -> bool:
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def ensure_remote_auth() -> dict[str, str]:
    AUTH_FILE.parent.mkdir(parents=True, exist_ok=True)
    if AUTH_FILE.is_file():
        try:
            d = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
            if d.get("pin") and d.get("secret"):
                return d
        except Exception:
            pass
    pin = f"{secrets.randbelow(900000) + 100000}"
    secret = secrets.token_hex(32)
    cfg = {"pin": pin, "secret": secret}
    AUTH_FILE.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.chmod(AUTH_FILE, 0o600)
    return cfg


def make_session_token() -> str:
    cfg = ensure_remote_auth()
    return hmac.new(cfg["secret"].encode("utf-8"), f"aman-os:{cfg['pin']}".encode("utf-8"), hashlib.sha256).hexdigest()


def verify_pin(candidate: str) -> bool:
    cfg = ensure_remote_auth()
    return hmac.compare_digest(candidate.strip(), cfg["pin"])


def verify_cookie(cookie_header: str) -> bool:
    if not cookie_header:
        return False
    expected = make_session_token()
    for part in cookie_header.split(";"):
        k, _, v = part.strip().partition("=")
        if k == "aman_remote_session" and hmac.compare_digest(v.strip(), expected):
            return True
    return False


def get_portal_info() -> dict[str, str]:
    if PORTAL_CFG_FILE.is_file():
        try:
            return json.loads(PORTAL_CFG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"repo": DEFAULT_GH_REPO, "portal_url": DEFAULT_PORTAL_URL}


def get_remote_status() -> dict[str, Any]:
    cfg = ensure_remote_auth()
    pinfo = get_portal_info()
    url = URL_FILE.read_text(encoding="utf-8").strip() if URL_FILE.is_file() else ""
    sp_url = SPLIT_URL_FILE.read_text(encoding="utf-8").strip() if SPLIT_URL_FILE.is_file() else ""
    running = False
    try:
        ps = subprocess.check_output(["ps", "-axo", "args"], text=True, timeout=2)
        running = any("cloudflared tunnel" in ln and "8787" in ln for ln in ps.splitlines())
    except Exception:
        pass
    return {
        "installed": CLOUDFLARED_BIN.is_file(),
        "running": running,
        "internet_online": is_internet_online(0.5),
        "portal_url": pinfo.get("portal_url", DEFAULT_PORTAL_URL),
        "github_repo": pinfo.get("repo", DEFAULT_GH_REPO),
        "public_url": url if running else "",
        "chat_url": f"{url}/chat" if (url and running) else "",
        "splitpulse_url": sp_url if running else "",
        "pin": cfg["pin"],
    }


def build_live_state_payload(hub_tunnel: str, split_tunnel: str) -> dict[str, Any]:
    pinfo = get_portal_info()
    agents_out: list[dict[str, str]] = []
    specs_out: list[dict[str, str]] = []
    feed_out: list[dict[str, str]] = []
    gpu_note = "Apple M6 24 GB Unified Memory · Qwen4-35B-A3B (UD-Q2_K_XL + Engram SSD + MTP)"

    try:
        if str(HUB_DIR) not in sys.path:
            sys.path.insert(0, str(HUB_DIR))
        import registry
        summary = registry.get_hub_summary()
        for a in summary.get("agents", []):
            k = a.get("kpi") or {}
            agents_out.append({
                "id": str(a.get("id", "")),
                "name": str(a.get("name", "")),
                "icon": str(a.get("icon", "⚡")),
                "route": str(a.get("route", "/")),
                "primary": str(k.get("primary", "Ready")),
                "secondary": str(k.get("secondary", "")),
            })
        sp_meta = summary.get("specialists") or {}
        gpu_note = str(sp_meta.get("gpu_cap_note") or gpu_note)
        for sk, sv in (sp_meta.get("specialists") or {}).items():
            specs_out.append({
                "id": sk,
                "name": str(sv.get("name", sk)),
                "model": str(sv.get("active_model", "")),
            })
        for f in summary.get("feed", [])[:10]:
            feed_out.append({
                "agent": str(f.get("agent", "")),
                "title": str(f.get("title", ""))[:100],
                "time": str(f.get("time", "")),
            })
    except Exception:
        pass

    return {
        "portal_url": pinfo.get("portal_url", DEFAULT_PORTAL_URL),
        "tunnel_url": hub_tunnel,
        "chat_url": f"{hub_tunnel}/chat" if hub_tunnel else "",
        "splitpulse_url": split_tunnel,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S IST"),
        "gpu_note": gpu_note,
        "agents": agents_out,
        "specialists": specs_out,
        "feed": feed_out,
    }


def sync_live_state_to_github(hub_tunnel: str, split_tunnel: str) -> bool:
    """Write `docs/live-state.json` locally and atomically push it to GitHub Pages via `gh api`."""
    payload = build_live_state_payload(hub_tunnel, split_tunnel)
    raw_json = json.dumps(payload, indent=2) + "\n"
    DOCS_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    DOCS_STATE_FILE.write_text(raw_json, encoding="utf-8")

    if not GH_BIN.is_file() or not is_internet_online(1.0):
        return False

    repo = get_portal_info().get("repo", DEFAULT_GH_REPO)
    env = dict(os.environ)
    env["PATH"] = f"{Path.home() / '.local/bin'}:/usr/local/bin:/usr/bin:/bin"

    # Fetch existing blob SHA if file already exists in repo
    sha = ""
    get_res = subprocess.run(
        [str(GH_BIN), "api", f"repos/{repo}/contents/docs/live-state.json", "--jq", ".sha"],
        env=env,
        capture_output=True,
        text=True,
        timeout=12,
    )
    if get_res.returncode == 0:
        sha = get_res.stdout.strip()

    b64_content = base64.b64encode(raw_json.encode("utf-8")).decode("ascii")
    cmd = [
        str(GH_BIN), "api",
        "-X", "PUT",
        f"repos/{repo}/contents/docs/live-state.json",
        "-f", f"message=chore(portal): auto-sync live M6 tunnel ({datetime.now().strftime('%H:%M:%S')})",
        "-f", f"content={b64_content}",
        "-f", "branch=main",
    ]
    if sha:
        cmd.extend(["-f", f"sha={sha}"])

    put_res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=15)
    return put_res.returncode == 0


def _notify_slack(hub_url: str, split_url: str) -> None:
    if not SLACK_CFG.is_file() or not is_internet_online(0.8):
        return
    try:
        sc = json.loads(SLACK_CFG.read_text(encoding="utf-8"))
        bot_token = sc.get("bot_token", "")
        dm_channel = sc.get("allowed_channel") or sc.get("dm_channel") or "D0CRQ70J95M"
        if not bot_token:
            return
        portal_url = get_portal_info().get("portal_url", DEFAULT_PORTAL_URL)
        sp_line = f"\n• *💸 SplitPulse Pro Live App:* {split_url}" if split_url else ""
        text = (
            f"🌐 *AmanAgent OS Always-On Cloud Portal & Live M6 Tunnels Updated!*\n"
            f"• *⭐ Permanent Bookmark (Never Changes!):* {portal_url}\n"
            f"• *💬 Direct Session Chat:* {hub_url}/chat\n"
            f"• *⚡ Direct Universal Hub:* {hub_url}/{sp_line}"
        )
        req = urllib.request.Request(
            "https://slack.com/api/chat.postMessage",
            data=json.dumps({"channel": dm_channel, "text": text}).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8", "Authorization": f"Bearer {bot_token}"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=8)
    except Exception:
        pass


class ManagedTunnel:
    def __init__(self, name: str, local_port: int, url_file: Path) -> None:
        self.name = name
        self.local_port = local_port
        self.url_file = url_file
        self.proc: subprocess.Popen[str] | None = None
        self.public_url: str = ""
        self._lock = threading.Lock()

    def start(self) -> None:
        self.stop()
        self.url_file.unlink(missing_ok=True)
        self.public_url = ""
        self.proc = subprocess.Popen(
            [str(CLOUDFLARED_BIN), "tunnel", "--url", f"http://127.0.0.1:{self.local_port}", "--no-autoupdate"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()

    def _reader(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            m = TRYCF_RE.search(line)
            if m and not self.public_url:
                with self._lock:
                    self.public_url = m.group(1)
                    self.url_file.parent.mkdir(parents=True, exist_ok=True)
                    self.url_file.write_text(self.public_url + "\n", encoding="utf-8")
                    print(f"[{self.name}] Tunnel ready -> {self.public_url}", flush=True)

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def check_edge_reachable(self) -> bool:
        if not self.public_url:
            return False
        probe_path = "/api/ping" if self.local_port == 8787 else "/health"
        try:
            with urllib.request.urlopen(f"{self.public_url}{probe_path}", timeout=6.0) as r:
                return r.status == 200
        except Exception:
            return False

    def stop(self) -> None:
        p = self.proc
        self.proc = None
        self.public_url = ""
        if p and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass


def run_supervisor() -> int:
    ensure_remote_auth()
    if not CLOUDFLARED_BIN.is_file():
        print(f"ERROR: cloudflared missing at {CLOUDFLARED_BIN}", file=sys.stderr)
        return 1

    hub_t = ManagedTunnel("aman-os-8787", 8787, URL_FILE)
    split_t = ManagedTunnel("splitpulse-8891", 8891, SPLIT_URL_FILE)

    def _cleanup(*_a: Any) -> None:
        hub_t.stop()
        split_t.stop()
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _cleanup)
    signal.signal(signal.SIGINT, _cleanup)

    last_synced_pair = ("", "")
    last_sync_ts = 0.0
    fail_streak = 0

    while True:
        if not is_internet_online(1.0):
            if hub_t.is_alive() or split_t.is_alive():
                print("[Supervisor] Internet offline -> pausing cloudflared cleanly (local M6 runs 100% offline!).", flush=True)
                hub_t.stop()
                split_t.stop()
            time.sleep(10)
            continue

        if not hub_t.is_alive():
            print("[Supervisor] Starting Hub tunnel (:8787)...", flush=True)
            hub_t.start()
        if not split_t.is_alive():
            print("[Supervisor] Starting SplitPulse Pro tunnel (:8891)...", flush=True)
            split_t.start()

        # Wait up to 15s if freshly started to capture URLs
        for _ in range(15):
            if hub_t.public_url and split_t.public_url:
                break
            time.sleep(1)

        cur_pair = (hub_t.public_url, split_t.public_url)
        if hub_t.public_url and (cur_pair != last_synced_pair or (time.time() - last_sync_ts) > 300):
            changed = cur_pair != last_synced_pair
            ok = sync_live_state_to_github(hub_t.public_url, split_t.public_url)
            print(f"[Supervisor] Synced live-state.json to GitHub Pages (ok={ok}, changed={changed})", flush=True)
            if changed:
                _notify_slack(hub_t.public_url, split_t.public_url)
            last_synced_pair = cur_pair
            last_sync_ts = time.time()

        # Health probe tunnel edge so zombie tunnels after Wi-Fi sleep/reconnect get healed automatically
        time.sleep(25)
        if is_internet_online(1.0) and hub_t.public_url:
            if not hub_t.check_edge_reachable():
                fail_streak += 1
                print(f"[Supervisor] Edge health check missed ({fail_streak}/2)...", flush=True)
                if fail_streak >= 2:
                    print("[Supervisor] Zombie tunnel detected -> auto-healing tunnels!", flush=True)
                    hub_t.stop()
                    split_t.stop()
                    fail_streak = 0
            else:
                fail_streak = 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--sync-once":
        u1 = URL_FILE.read_text(encoding="utf-8").strip() if URL_FILE.is_file() else ""
        u2 = SPLIT_URL_FILE.read_text(encoding="utf-8").strip() if SPLIT_URL_FILE.is_file() else ""
        print(json.dumps({"synced": sync_live_state_to_github(u1, u2), "hub": u1, "splitpulse": u2}))
        raise SystemExit(0)
    raise SystemExit(run_supervisor())
