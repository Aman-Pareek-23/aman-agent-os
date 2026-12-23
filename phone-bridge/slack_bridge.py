#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
AmanAgent OS — Slack Socket Mode Phone Bridge.
Lets Aman control all 4 isolated agents (Jobs, Video, App Dev, Social) from Slack on iPhone/Mac
over 5G/Wi-Fi with ZERO public servers, ZERO port forwarding, and automatic PNG screenshot reports.
"""
from __future__ import annotations

import json
import os
import re
import signal
import sqlite3
import subprocess
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

CFG_PATH = Path.home() / ".local-agent" / "slack_config.json"
LOCAL_AGENT = Path("/Users/amanpareek/Desktop/local-agent")
JOB_AGENT = Path("/Users/amanpareek/Desktop/job-apply-agent")
VENV_PY = LOCAL_AGENT / ".venv" / "bin" / "python"
JOB_ENGINE = JOB_AGENT / "job_engine.py"
JOBS_DB = JOB_AGENT / "data" / "jobs.db"
REPORT_MD = JOB_AGENT / "data" / "applications_report.md"
PROOFS_DIR = JOB_AGENT / "data" / "proofs"
VIDEO_DIR = LOCAL_AGENT / "agents" / "video" / "workspace"
ORCHESTRATOR = LOCAL_AGENT / "hub" / "orchestrator.py"
VIDEO_PIPELINE = LOCAL_AGENT / "agents" / "video" / "pipeline.py"
STORY_STUDIO = LOCAL_AGENT / "agents" / "video" / "story_studio.py"
SOCIAL_PUBLISHER = LOCAL_AGENT / "agents" / "social" / "publisher.py"
HUB_URL = "http://127.0.0.1:8787"

_lock = threading.Lock()
_active_proc: subprocess.Popen[str] | None = None
_active_label: str = ""


def load_cfg() -> dict[str, Any]:
    if not CFG_PATH.is_file():
        raise FileNotFoundError(f"Missing {CFG_PATH}")
    return json.loads(CFG_PATH.read_text(encoding="utf-8"))


def save_cfg(cfg: dict[str, Any]) -> None:
    CFG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.chmod(CFG_PATH, 0o600)


def _strip_slack_formatting(text: str) -> str:
    """Unwrap Slack auto-links like <http://file.png|file.png>, strip @mentions, surrounding backticks, and NBSP."""
    t = (text or "").replace("\xa0", " ")
    # <url|label> -> label
    t = re.sub(r"<https?://[^|>]*\|([^>]+)>", r"\1", t)
    # <@U12345> -> ""
    t = re.sub(r"<@[A-Z0-9]+>\s*", "", t)
    # <url> -> url
    t = re.sub(r"<(https?://[^>]+)>", r"\1", t)
    t = t.strip()
    # Unwrap surrounding code backticks if user copied `brain local` or ```cmd```
    if t.startswith("```") and t.endswith("```") and len(t) > 6:
        t = t[3:-3].strip()
    elif t.startswith("`") and t.endswith("`") and t.count("`") == 2:
        t = t[1:-1].strip()
    return t.strip()


def get_today_submissions() -> list[dict[str, str]]:
    """
    Ground-truth list of jobs ACTUALLY submitted today (local date),
    sourced from data/applications_report.md + today's *_submitted.png proofs.
    Avoids false counts from discovery re-syncs updating updated_at.
    """
    today_str = datetime.now().strftime("%Y-%m-%d")
    today_compact = datetime.now().strftime("%Y%m%d")
    entries: list[dict[str, str]] = []
    seen_proofs: set[str] = set()

    if REPORT_MD.is_file():
        for line in REPORT_MD.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line.startswith(f"| {today_str}"):
                continue
            parts = [c.strip() for c in line.strip("|").split("|")]
            if len(parts) >= 8:
                proof_name = parts[7].strip("` ")
                seen_proofs.add(proof_name)
                entries.append({
                    "time": parts[0],
                    "company": parts[1],
                    "title": parts[2],
                    "location": parts[3],
                    "ats": parts[4],
                    "status": parts[5],
                    "proof": proof_name,
                })

    # Also cross-check today's *_submitted.png / *_SUBMITTED.png proofs in case any weren't in report.md
    if PROOFS_DIR.is_dir():
        for p in sorted(PROOFS_DIR.glob(f"{today_compact}_*.png"), key=lambda x: x.stat().st_mtime):
            if "submitted" in p.name.lower() and p.name not in seen_proofs and p.stat().st_size > 10_000:
                entries.append({
                    "time": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                    "company": p.stem.split("_")[3] if len(p.stem.split("_")) > 3 else "Job",
                    "title": p.name,
                    "location": "India",
                    "ats": "",
                    "status": "Submitted",
                    "proof": p.name,
                })
                seen_proofs.add(p.name)

    return entries


def get_today_proof_files(limit: int = 6) -> list[Path]:
    """Return today's submitted proof PNGs (most recent first); falls back to most recent PNGs overall."""
    if not PROOFS_DIR.is_dir():
        return []
    today_compact = datetime.now().strftime("%Y%m%d")
    today_sub = [
        p for p in PROOFS_DIR.glob(f"{today_compact}_*.png")
        if "submitted" in p.name.lower() and p.stat().st_size > 10_000
    ]
    if today_sub:
        today_sub.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return today_sub[:limit]
    all_sub = [
        p for p in PROOFS_DIR.glob("*.png")
        if "submitted" in p.name.lower() and p.stat().st_size > 10_000
    ]
    all_sub.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return all_sub[:limit]


def get_dashboard_summary(include_today: bool = True) -> str:
    today_str = datetime.now().strftime("%Y-%m-%d")
    con = sqlite3.connect(str(JOBS_DB))
    counts = dict(con.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
    con.close()
    applied_total = counts.get("applied", 0)
    new_total = counts.get("new", 0)
    skipped_total = counts.get("skipped", 0)

    lines = [f"*⚡ AmanAgent OS — Activity & Live Status ({today_str})*"]
    lines.append(f"• *💼 Jobs Overall:* *{applied_total}* applied | *{new_total}* ready | {skipped_total} skipped")

    try:
        with urllib.request.urlopen(f"{HUB_URL}/api/hub", timeout=4) as r:
            hub = json.loads(r.read().decode("utf-8"))
        agents = {a["id"]: a for a in hub.get("agents", [])}
        def _fmt_kpi(a: dict[str, Any]) -> str:
            k = a.get("kpi", {})
            if isinstance(k, dict):
                return f"*{k.get('primary', '?')}* ({k.get('secondary', '')})"
            return f"*{k}*"
        if "video" in agents:
            lines.append(f"• *🎬 Video Studio:* {_fmt_kpi(agents['video'])}")
        if "appdev" in agents:
            lines.append(f"• *🛠️ App Dev:* {_fmt_kpi(agents['appdev'])}")
        if "social" in agents:
            lines.append(f"• *📣 Social Hub:* {_fmt_kpi(agents['social'])}")
        if "imaging" in agents:
            lines.append(f"• *🎨 Imaging & Vision:* {_fmt_kpi(agents['imaging'])}")
    except Exception:
        pass

    if include_today:
        today_subs = get_today_submissions()
        lines.append(f"\n*✅ Verified Applications Submitted Today ({len(today_subs)}):*")
        if today_subs:
            for idx, e in enumerate(today_subs, 1):
                tm = e["time"][11:16] if len(e["time"]) >= 16 else e["time"]
                lines.append(f"{idx}. `{tm}` *{e['company']}* — {e['title']} (`{e['proof']}`)")
        else:
            lines.append("_No confirmed submissions recorded yet today._")

    lines.append(f"\n• *Active Task:* `{_active_label or 'Idle'}`")
    return "\n".join(lines)


def find_media_file(filename: str) -> Path | None:
    """Locate a requested .png/.jpg/.mp4/.mp3 file by exact path or basename in /tmp, proofs, or video dirs."""
    raw = filename.strip("`'\" ")
    if raw.startswith("/") and Path(raw).is_file():
        return Path(raw)
    clean = Path(raw).name
    if not clean:
        return None
    for base in (Path("/tmp"), PROOFS_DIR, VIDEO_DIR, LOCAL_AGENT / "agents" / "imaging" / "outputs", JOB_AGENT / "data"):
        if not base.is_dir():
            continue
        direct = base / clean
        if direct.is_file():
            return direct
        if base != Path("/tmp"):
            for p in base.rglob("*"):
                if p.is_file() and p.name.lower() == clean.lower():
                    return p
    return None


def capture_dashboard_ss(route: str = "/", full_page: bool = False) -> Path | None:
    """Capture a crisp PNG screenshot of the live AmanAgent OS web dashboard via headless Playwright."""
    out = Path(f"/tmp/aman_dashboard_{int(time.time())}.png")
    code = f"""
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True)
    p = b.new_page(viewport={{"width": 1380, "height": 900}})
    p.goto({json.dumps(HUB_URL + route)}, wait_until="networkidle", timeout=20000)
    p.wait_for_timeout(900)
    p.screenshot(path={json.dumps(str(out))}, full_page={repr(full_page)})
    b.close()
"""
    try:
        res = subprocess.run([str(VENV_PY), "-c", code], capture_output=True, text=True, timeout=35)
        if res.returncode == 0 and out.is_file():
            return out
    except Exception:
        pass
    return None


def upload_file(client: Any, channel: str, path: Path, title: str, comment: str = "", thread_ts: str | None = None) -> bool:
    if not path.is_file():
        return False
    kwargs: dict[str, Any] = {
        "channel": channel,
        "file": str(path),
        "filename": path.name,
        "title": title,
    }
    if comment:
        kwargs["initial_comment"] = comment
    if thread_ts:
        kwargs["thread_ts"] = thread_ts
    try:
        client.files_upload_v2(**kwargs)
        return True
    except Exception as exc:
        client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"⚠️ Could not upload `{path.name}`: {str(exc)[:180]}")
        return False


def latest_proofs_since(ts_epoch: float, limit: int = 5) -> list[Path]:
    if not PROOFS_DIR.is_dir():
        return []
    files = [
        p for p in PROOFS_DIR.glob("*.png")
        if p.stat().st_mtime >= ts_epoch - 1.0 and p.stat().st_size > 10_000
    ]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files[:limit]


def _clean_agent_output(lines: list[str]) -> str:
    """Strip noisy internal orchestrator & CLI debug traces while preserving the START of the answer."""
    skip_prefixes = (
        "[Isolated SDE-",
        "[SDE-3]",
        "[SDE-3 Tool]",
        "=== [SDE-2 Local Worker]",
        "=== [SDE-3 Review Handoff",
        "WARNING:root:",
        "$ /Users/",
        "Claude Code doesn't recognize the model",
        "[claude-code:unrecognized_model]",
    )
    cleaned = []
    for ln in lines:
        if ln.startswith(skip_prefixes):
            continue
        cleaned.append(ln)
    text = "\n".join(cleaned).strip()
    if not text:
        text = "\n".join(lines[-20:]).strip()
    return text or "(completed with no text output)"


def _post_long_message(client: Any, channel: str, thread_ts: str | None, header: str, body: str) -> None:
    """Send full multi-chunk replies without cutting off the beginning of the text."""
    full = f"{header}\n{body}".strip()
    if len(full) <= 3200:
        client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=full)
        return
    chunks: list[str] = []
    cur = ""
    for para in full.split("\n"):
        if len(cur) + len(para) + 1 > 3000:
            if cur:
                chunks.append(cur)
            cur = para[:3000]
        else:
            cur = (cur + "\n" + para) if cur else para
    if cur:
        chunks.append(cur)
    for c in chunks[:5]:
        client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=c)


def _fetch_recent_context(client: Any, channel: str, current_text: str, limit: int = 8) -> str:
    """Pull recent Slack messages from this DM/channel so follow-ups ('start creating this app') keep full context."""
    try:
        msgs = client.conversations_history(channel=channel, limit=limit).get("messages", [])
    except Exception:
        return ""
    turns: list[str] = []
    skipped_current = False
    for m in reversed(msgs):
        raw = _strip_slack_formatting(m.get("text") or "")
        if not raw:
            continue
        if not m.get("bot_id") and raw == current_text and not skipped_current:
            skipped_current = True
            continue
        # Skip noisy status/started lines
        if raw.startswith((":rocket: Started:", "🚀 Started:", ":camera_with_flash:", "📸 Capturing")):
            continue
        role = "Assistant" if m.get("bot_id") else "User"
        # Strip leading bot header badge like "✅ *[JOBS] ...*"
        cleaned = re.sub(r"^(?:✅|:white_check_mark:|⚠️|:warning:)\s*\*\[[A-Z]+\][^\n]*\*\s*", "", raw).strip()
        if cleaned:
            turns.append(f"{role}: {cleaned[:600]}")
    if not turns:
        return ""
    return "[RECENT SLACK CONVERSATION CONTEXT]\n" + "\n".join(turns[-6:]) + "\n\n[CURRENT USER MESSAGE]\n"


def _strip_routing_noise(text: str) -> str:
    """Remove pasted bot tags like [JOBS]/[APPDEV] before keyword routing so old misrouted tags don't sticky-loop."""
    t = re.sub(r"\[(?:JOBS|APPDEV|VIDEO|SOCIAL)\]", " ", text, flags=re.I)
    return t.lower()


def _format_social_drafts() -> str:
    db = LOCAL_AGENT / "agents" / "social" / "state.db"
    if not db.is_file():
        return "📣 *Social Publisher Drafts:* `0` drafts right now."
    con = sqlite3.connect(str(db))
    rows = con.execute("SELECT id, platform, title, status, created_at FROM posts ORDER BY id DESC LIMIT 15").fetchall()
    con.close()
    if not rows:
        return "📣 *Social Publisher Drafts:* `0` drafts right now. Send `social <topic>` to draft one!"
    out = [f"📣 *Social Publisher Drafts ({len(rows)}):*"]
    for rid, plat, title, st, ts in rows:
        out.append(f"• `#{rid}` [{plat}/{st}] *{title}* (`{str(ts)[:16]}`)")
    return "\n".join(out)


def run_background_cmd(
    client: Any,
    channel: str,
    thread_ts: str | None,
    label: str,
    cmd: list[str],
    cwd: Path,
    *,
    send_proofs: bool = False,
    send_dashboard_route: str | None = None,
    is_llm_reply: bool = False,
) -> None:
    global _active_proc, _active_label
    with _lock:
        if _active_proc is not None and _active_proc.poll() is None:
            client.chat_postMessage(
                channel=channel,
                thread_ts=thread_ts,
                text=f"⏳ Already running: `{_active_label}`. Send `stop` first if you want to cancel it.",
            )
            return
        _active_label = label

    def _worker() -> None:
        global _active_proc, _active_label
        t0 = time.time()
        out_lines: list[str] = []
        rc = 0
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
            with _lock:
                _active_proc = proc
            assert proc.stdout is not None
            for line in proc.stdout:
                s = line.rstrip("\r\n")
                if s:
                    out_lines.append(s)
            rc = proc.wait()
        except Exception as exc:
            rc = 1
            out_lines.append(f"[ERROR] {exc}")
        finally:
            with _lock:
                _active_proc = None
                _active_label = ""

        elapsed = round(time.time() - t0, 1)
        icon = "✅" if rc == 0 else "⚠️"
        if is_llm_reply:
            body = _clean_agent_output(out_lines)
            _post_long_message(client, channel, thread_ts, f"{icon} *{label}* (`{elapsed}s`)", body)
            # Auto-upload any real PNG/MP4/MP3 filenames mentioned in the LLM reply!
            mentioned = re.findall(r"([A-Za-z0-9_\-./]+\.(?:png|jpg|jpeg|mp4|mp3))", body)
            uploaded: set[str] = set()
            for fname in mentioned[:4]:
                fpath = find_media_file(fname)
                if fpath and str(fpath) not in uploaded:
                    upload_file(client, channel, fpath, title=fpath.name, thread_ts=thread_ts)
                    uploaded.add(str(fpath))
        else:
            tail = "\n".join(out_lines[-25:])
            if len(tail) > 2800:
                tail = tail[-2800:]
            client.chat_postMessage(
                channel=channel,
                thread_ts=thread_ts,
                text=f"{icon} *{label}* finished in `{elapsed}s` (exit `{rc}`)\n```{tail or '(no output)'}```",
            )

        if send_proofs:
            proofs = latest_proofs_since(t0, limit=5)
            for p in proofs:
                upload_file(client, channel, p, title=p.name, comment=f"📸 Proof SS: `{p.name}`", thread_ts=thread_ts)

        if send_dashboard_route:
            ss = capture_dashboard_ss(send_dashboard_route)
            if ss:
                upload_file(client, channel, ss, title=f"AmanAgent OS ({send_dashboard_route})", comment="🖥️ Live Dashboard Snapshot", thread_ts=thread_ts)
                ss.unlink(missing_ok=True)

    client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"🚀 Started: *{label}*...")
    threading.Thread(target=_worker, daemon=True).start()


HELP_TEXT = """*⚡ AmanAgent OS — Slack Remote Commands*
• `status` or _"share today's activity"_ — Exact verified report + live Dashboard screenshot
• `ss` / _"dashboard ss"_ / _"send screenshots"_ — Live Dashboard SS + today's proof screenshots uploaded here
• `<filename.png>` (e.g. `20261213_195036_357_Microsoft_submitted.png`) — Uploads that exact screenshot right here
• `apply microsoft noida` — Discover & auto-apply + uploads confirmation proof SS
• `apply 352` — Auto-apply to a specific job ID + proof SS
• `batch 5` — Auto-apply to 5 fresh zero-login India jobs + proof SS
• `discover stripe` or `discover 24h` — Scan fresh India SDE-2 jobs
• `story <idea or story>` — Break story into multi-scene AI artwork + voiceover + karaoke captions MP4 + auto-stage Instagram/YouTube drafts!
• `video short <topic>` — Render 9:16 HyperFrames + Edge-TTS MP4 (`$0`)
• `video tts <text>` — Generate Indian neural voiceover MP3
• `dev test` / `dev <task>` — Run tests or build via local M6 `sde2-worker` (`$0`)
• `social <topic>` — Generate `$0` M6 Ollama viral Instagram caption + hashtags
• `stop` — Cancel the currently running task"""


def build_app(cfg: dict[str, Any]) -> App:
    app = App(token=cfg["bot_token"])

    def _authorized(user_id: str) -> bool:
        allowed = cfg.get("allowed_users") or []
        if not allowed:
            cfg["allowed_users"] = [user_id]
            save_cfg(cfg)
            return True
        return user_id in allowed

    def _handle_command(text: str, user_id: str, channel: str, thread_ts: str | None, client: Any) -> None:
        if not user_id or not _authorized(user_id):
            return
        clean = _strip_slack_formatting(text)
        if not clean:
            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=HELP_TEXT)
            return

        low = clean.lower()

        if low in ("help", "/help", "commands", "hi", "hello"):
            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=HELP_TEXT + "\n• `brain` / `brain claude` / `brain gemini` / `brain local` — Switch AI brain provider live!\n• `fix <issue>` — Self-fix agent with access to `local-agent` + `job-apply-agent` + logs")
            return

        # 0. Pluggable AI Brain Provider Switcher (`brain`, `brain claude`, `brain gemini`, `brain local`, `brain opencode`)
        if low == "brain" or low.startswith("brain ") or low.startswith("switch brain"):
            import sys as _sys
            if str(LOCAL_AGENT / "hub") not in _sys.path:
                _sys.path.insert(0, str(LOCAL_AGENT / "hub"))
            import orchestrator as _orch
            parts = clean.split()
            if len(parts) == 1:
                st = _orch.get_provider_status()
                lines = [f"*🧠 Active SDE-3 Brain:* `{st['active_provider']}` (model: `{st['active_model']}`)\n*Available Providers:*"]
                for pname, pinfo in st["providers"].items():
                    badge = "✅" if pinfo["ready"] else "⚪"
                    lines.append(f"• {badge} `{pname}` — {pinfo['note']}")
                lines.append("\nSwitch anytime with `brain local` (`Qwen4-35B-A3B`), `brain omniroute` (`:20128` OAuth CLI), `brain freellmapi` (`:3001`), `brain glm5`, `brain gemini`, or `brain claude` (takes effect immediately!).")
                client.chat_postMessage(channel=channel, thread_ts=thread_ts, text="\n".join(lines))
            else:
                target = parts[-1].lower() if parts[0].lower() == "switch" else parts[1].lower()
                model_arg = parts[2] if len(parts) >= 3 and parts[0].lower() == "brain" else ""
                try:
                    cfg_b = _orch.save_brain_config(target, model_arg)
                    extra = ""
                    if cfg_b["provider"] == "claude":
                        extra = "\n_(Note: run `claude login` once for Claude Pro/Max, or `claude-omni` / `claude-free` in Terminal!)_"
                    elif cfg_b["provider"] == "omniroute":
                        extra = "\n_(Connect OAuth CLI providers like Amazon Kiro, Gemini CLI, Antigravity, Copilot & Qwen at `http://127.0.0.1:20128`; private financial tasks stay 100% local on M6!)_"
                    elif cfg_b["provider"] == "freellmapi":
                        extra = "\n_(Manage & stack extra free API keys anytime at `http://127.0.0.1:3001`; sensitive financial/SMS/Gmail tasks stay 100% local on M6 Qwen4!)_"
                    elif cfg_b["provider"] == "glm5":
                        extra = "\n_(Uses AWS Bedrock Mantle `zai.glm-5`; paste a Long-Term `ABSKQ...` key via `bedrock-key <key>` or Hub `:8787` if your 12h key expired!)_"
                    client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"✅ Switched AmanAgent OS brain to *`{cfg_b['provider']}`* (instant — no restart needed!){extra}")
                except Exception as exc:
                    client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"⚠️ {exc}")
            return

        if low in ("restart", "restart all", "reboot services"):
            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text="🔄 *Restarting all M6 services & HTTPS tunnels* (`:8787`, `SplitPulse Pro`, `FreeLLMAPI`, `Playwright MCP`, `Cloudflare Tunnels`)…")
            subprocess.Popen(
                [str(VENV_PY), str(LOCAL_AGENT / "hub" / "watchdog.py"), "--restart-all"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return

        # 0b2. Remote 5G Phone URL & AWS Bedrock Key updaters (`remote`, `url`, `bedrock-key <ABSK...>`)
        if low in ("remote", "url", "tunnel", "phone", "link"):
            import sys as _sys
            if str(LOCAL_AGENT / "hub") not in _sys.path:
                _sys.path.insert(0, str(LOCAL_AGENT / "hub"))
            import remote_tunnel as _rt
            st_r = _rt.get_remote_status()
            if st_r["public_url"]:
                sp_line = f"• *💸 SplitPulse Pro App:* {st_r['splitpulse_url']}\n" if st_r.get("splitpulse_url") else ""
                client.chat_postMessage(
                    channel=channel,
                    thread_ts=thread_ts,
                    text=(
                        f"📱 *AmanAgent OS Global 5G Cloud Portal & Live M6 Tunnels*\n"
                        f"• *⭐ Permanent Website (Bookmark Once — Never Changes!):* {st_r.get('portal_url', 'https://aman-pareek-23.github.io/aman-agent-os/')}\n"
                        f"• *💬 Direct Session Chat:* {st_r['chat_url']}\n"
                        f"• *⚡ Direct Universal Hub:* {st_r['public_url']}/\n"
                        f"{sp_line}"
                        f"• *6-Digit Unlock PIN:* `{st_r['pin']}` _(enter once on iPhone → stays unlocked 30 days)_\n"
                        f"• *Home Wi-Fi Offline LAN:* `http://192.168.68.104:8787/chat` _(works 100% without internet)_"
                    ),
                )
            else:
                client.chat_postMessage(
                    channel=channel,
                    thread_ts=thread_ts,
                    text="⏳ Cloudflare HTTPS tunnel is starting up… Try `remote` again in 5 seconds (or open `http://192.168.68.104:8787/chat` on home Wi-Fi).",
                )
            return

        m_bkey = re.match(r"^bedrock-key\s+(\S+)$", clean, re.I)
        if m_bkey:
            import sys as _sys
            if str(LOCAL_AGENT / "hub") not in _sys.path:
                _sys.path.insert(0, str(LOCAL_AGENT / "hub"))
            import sessions as _sess
            res_b = _sess.save_bedrock_key(m_bkey.group(1))
            badge_b = "✅ *AWS Bedrock GLM-5 Active!*" if res_b.get("valid") else "⚠️ *Key Saved, Verification Failed:*"
            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"{badge_b} {res_b.get('note', '')}")
            return

        # 0c. Overnight Multi-Task Local Factory control (`factory status`, `factory stop`)
        if low.startswith("factory"):
            fdb = Path("/Users/amanpareek/Desktop/splitwise-pro/.factory/factory.db")
            if "stop" in low:
                subprocess.run(["pkill", "-TERM", "-f", "overnight_factory.py"], check=False)
                client.chat_postMessage(channel=channel, thread_ts=thread_ts, text="⏹️ Sent graceful stop signal to Overnight Build Factory (will stop cleanly after current task).")
                return
            if not fdb.is_file():
                client.chat_postMessage(channel=channel, thread_ts=thread_ts, text="ℹ️ No Overnight Build Factory database found yet.")
                return
            import sys as _sys
            if str(LOCAL_AGENT / "overnight") not in _sys.path:
                _sys.path.insert(0, str(LOCAL_AGENT / "overnight"))
            import overnight_factory as _of
            st = _of.get_status(fdb)
            c = st["counts"]
            running_s = f"`#{st['running']['order_idx']}` {st['running']['title']} ({st['running']['phase']})" if st.get("running") else "Idle"
            rec = "\n".join(f"• `#{r['order_idx']}` {r['title']} (`{r['sha']}`, `{r['sec']}s`)" for r in st.get("recent_done", [])) or "_None yet_"
            client.chat_postMessage(
                channel=channel,
                thread_ts=thread_ts,
                text=(
                    f"🏭 *Overnight Build Factory Status (`splitwise-pro`)*\n"
                    f"• *Done:* `{c.get('done', 0)}/{st['total']}` | *Pending:* `{c.get('pending', 0)}` | *Failed:* `{c.get('failed', 0)}`\n"
                    f"• *Currently Running:* {running_s}\n"
                    f"• *Recent Completed Commits:*\n{rec}"
                ),
            )
            return

        # 0d. 24GB Specialist Hot-Swap Roster & On-Demand Specialist Invokers
        if low in ("specialists", "models", "roster") or low == "unload":
            import sys as _sys
            if str(LOCAL_AGENT / "hub") not in _sys.path:
                _sys.path.insert(0, str(LOCAL_AGENT / "hub"))
            import specialists as _sp
            if low == "unload":
                ev = _sp.unload_ollama_models()
                client.chat_postMessage(
                    channel=channel,
                    thread_ts=thread_ts,
                    text=f"🧹 *Freed 24 GB Unified RAM!* Evicted Ollama models: `{', '.join(ev) or 'none loaded'}`.",
                )
                return
            st_sp = _sp.get_specialists_status()
            lines = [
                "*🧬 24 GB Unified-Memory Specialist Hot-Swap Roster (1 Loaded at a Time)*",
                f"• *GPU Memory Cap:* {st_sp['gpu_cap_note']}",
            ]
            for skey, sm in st_sp["specialists"].items():
                ram_s = "🟢 *IN RAM*" if sm["currently_in_ram"] else "⚪ Standby (0 MB)"
                lines.append(f"• *`{skey}`* ({sm['name']}) → `{sm['active_model']}` [{ram_s}]")
            lines.append(
                "\n*On-Demand Commands:* `image <prompt>` · `edit-image <path> | <prompt>` · `vision <path> | <question>` · `write <prompt>` · `unload`"
            )
            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text="\n".join(lines))
            return

        m_img = re.match(r"^(?:image|draw|imagine)\s+(.+)$", clean, re.I | re.S)
        if m_img:
            img_prompt = m_img.group(1).strip()
            def _do_img() -> None:
                client.chat_postMessage(
                    channel=channel,
                    thread_ts=thread_ts,
                    text=f"🎨 *Hot-Swapping 24GB RAM → Apple MLX Image Specialist (`z-image-turbo` 4-bit)*\nRendering: _{img_prompt}_ ...",
                )
                try:
                    import sys as _sys
                    for p in (str(LOCAL_AGENT / "hub"), str(LOCAL_AGENT / "agents" / "imaging")):
                        if p not in _sys.path:
                            _sys.path.insert(0, p)
                    import studio as _ist
                    out = _ist.generate_image(img_prompt, engine="z-image", width=768, height=768, steps=4)
                    upload_file(
                        client,
                        channel,
                        Path(out["output_path"]),
                        title=Path(out["output_path"]).name,
                        comment=f"✅ *Rendered on M6 GPU in `{out['duration_sec']}s`* (`$0`, evicted: `{', '.join(out['evicted_ollama_models']) or 'none'}`)\nFile: `{out['output_path']}`",
                        thread_ts=thread_ts,
                    )
                except Exception as exc:
                    client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"⚠️ Image generation failed: `{exc}`")
            threading.Thread(target=_do_img, daemon=True).start()
            return

        m_ed = re.match(r"^edit-image\s+([^|]+)\|\s*(.+)$", clean, re.I | re.S)
        if m_ed:
            src_img = m_ed.group(1).strip()
            ed_prompt = m_ed.group(2).strip()
            def _do_edit() -> None:
                client.chat_postMessage(
                    channel=channel,
                    thread_ts=thread_ts,
                    text=f"🪄 *Hot-Swapping 24GB RAM → FLUX.2 Klein Edit Specialist*\nEditing `{Path(src_img).name}`: _{ed_prompt}_ ...",
                )
                try:
                    import sys as _sys
                    for p in (str(LOCAL_AGENT / "hub"), str(LOCAL_AGENT / "agents" / "imaging")):
                        if p not in _sys.path:
                            _sys.path.insert(0, p)
                    import studio as _ist
                    out = _ist.edit_image(src_img, ed_prompt, width=768, height=768, steps=4)
                    upload_file(
                        client,
                        channel,
                        Path(out["output_path"]),
                        title=Path(out["output_path"]).name,
                        comment=f"✅ *Edited on M6 GPU in `{out['duration_sec']}s`* (`$0`)\nFile: `{out['output_path']}`",
                        thread_ts=thread_ts,
                    )
                except Exception as exc:
                    client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"⚠️ Image edit failed: `{exc}`")
            threading.Thread(target=_do_edit, daemon=True).start()
            return

        m_vis = re.match(r"^vision\s+([^|]+)(?:\|\s*(.+))?$", clean, re.I | re.S)
        if m_vis:
            vis_img = m_vis.group(1).strip()
            vis_q = (m_vis.group(2) or "Analyze this image in detail, extract key text, and check for UI issues.").strip()
            def _do_vis() -> None:
                client.chat_postMessage(
                    channel=channel,
                    thread_ts=thread_ts,
                    text=f"👁️ *Hot-Swapping 24GB RAM → Vision Specialist (`qwen3-vl:8b`)* for `{Path(vis_img).name}`...",
                )
                try:
                    import sys as _sys
                    for p in (str(LOCAL_AGENT / "hub"), str(LOCAL_AGENT / "agents" / "imaging")):
                        if p not in _sys.path:
                            _sys.path.insert(0, p)
                    import studio as _ist
                    fpath = find_media_file(vis_img) or Path(vis_img)
                    out = _ist.inspect_image(str(fpath), vis_q)
                    client.chat_postMessage(
                        channel=channel,
                        thread_ts=thread_ts,
                        text=f"👁️ *Vision Specialist (`{out['model']}`, `{out['duration_sec']}s`):*\n{out['analysis']}",
                    )
                except Exception as exc:
                    client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"⚠️ Vision check failed: `{exc}`")
            threading.Thread(target=_do_vis, daemon=True).start()
            return

        m_wr = re.match(r"^write\s+(.+)$", clean, re.I | re.S)
        if m_wr:
            wr_prompt = m_wr.group(1).strip()
            def _do_wr() -> None:
                try:
                    import sys as _sys
                    if str(LOCAL_AGENT / "hub") not in _sys.path:
                        _sys.path.insert(0, str(LOCAL_AGENT / "hub"))
                    import specialists as _sp
                    out = _sp.run_ollama_specialist_chat("writing", wr_prompt)
                    client.chat_postMessage(
                        channel=channel,
                        thread_ts=thread_ts,
                        text=f"✍️ *Writing Specialist (`{out['model']}`):*\n{out['response']}",
                    )
                except Exception as exc:
                    client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"⚠️ Writing specialist failed: `{exc}`")
            threading.Thread(target=_do_wr, daemon=True).start()
            return

        # 0b. System Self-Fix command (`fix <issue>` / `upgrade <issue>`)
        if re.match(r"^(?:fix|self-fix|upgrade)\b\s+.+", clean, re.I):
            ctx_prefix = _fetch_recent_context(client, channel, clean, limit=6)
            run_background_cmd(
                client, channel, thread_ts,
                f"[SYSTEM SELF-FIX] {clean[:45]}",
                [str(VENV_PY), str(ORCHESTRATOR), "--agent", "system", "--tier", "sde3", "--prompt", (ctx_prefix + clean) if ctx_prefix else clean],
                LOCAL_AGENT,
                is_llm_reply=True,
            )
            return

        if low == "stop":
            global _active_proc
            with _lock:
                proc = _active_proc
            if proc and proc.poll() is None:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except Exception:
                    proc.terminate()
                client.chat_postMessage(channel=channel, thread_ts=thread_ts, text="⏹️ Stopped active task.")
            else:
                try:
                    req = urllib.request.Request(f"{HUB_URL}/api/stop", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
                    urllib.request.urlopen(req, timeout=4)
                except Exception:
                    pass
                client.chat_postMessage(channel=channel, thread_ts=thread_ts, text="ℹ️ No active Slack task was running (sent stop signal to Hub too).")
            return

        # 1. Explicit filename request (e.g. "20261213_195036_357_Microsoft_submitted.png") -> upload immediately!
        file_matches = re.findall(r"([A-Za-z0-9_\-]+\.(?:png|jpg|jpeg|mp4|mp3))", clean, re.I)
        if file_matches:
            found_any = False
            for fname in file_matches[:5]:
                fpath = find_media_file(fname)
                if fpath:
                    upload_file(client, channel, fpath, title=fpath.name, comment=f"📸 `{fpath.name}`", thread_ts=thread_ts)
                    found_any = True
            if found_any:
                return
            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"⚠️ Couldn't find `{file_matches[0]}` in `data/proofs/` or video workspace.")
            return

        # 1b. Direct query about social drafts (0 tokens, exact live SQLite answer!)
        if re.search(r"\b(draft|drafts)\b", low) and re.search(r"\b(social|publisher|instagram|youtube|linkedin|what|list|show|are|those|these)\b", low):
            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=_format_social_drafts())
            return

        # 2. Natural-language screenshot / proof REQUEST (only when asking for SS, NOT "in the ss you shared...")
        is_ss_request = (
            bool(re.match(r"^(?:ss|screenshot|screenshots|proof|proofs|snap)\b", low))
            or (
                bool(re.search(r"\b(ss|screenshot|screenshots|proof|proofs|snap|snaps)\b", low))
                and bool(re.search(r"\b(send|show|share|see|give|get|want|take|upload|capture|exact|dashboard|latest|today)\b", low))
                and not bool(re.search(r"\b(in the ss|in the screenshot|from the ss|you shared|you sent)\b", low))
            )
        )
        if is_ss_request:
            wants_dashboard = ("dashboard" in low or "hub" in low or low.strip() in ("ss", "screenshot", "screenshots"))
            wants_proofs = ("proof" in low or "screenshots" in low or "exact" in low or "all" in low or "today" in low or not wants_dashboard)
            route = "/"
            if "job" in low:
                route = "/agent/jobs"
            elif "vid" in low:
                route = "/agent/video"
            elif "dev" in low:
                route = "/agent/appdev"
            elif "soc" in low:
                route = "/agent/social"

            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text="📸 Capturing & uploading screenshots right here...")
            if wants_dashboard:
                ss = capture_dashboard_ss(route)
                if ss:
                    upload_file(client, channel, ss, title=f"AmanAgent OS ({route})", comment=f"🖥️ Live Dashboard (`{route}`)", thread_ts=thread_ts)
                    ss.unlink(missing_ok=True)
                if route == "/":
                    ss_jobs = capture_dashboard_ss("/agent/jobs")
                    if ss_jobs:
                        upload_file(client, channel, ss_jobs, title="Job Apply Dashboard", comment="💼 Live Job Apply Dashboard", thread_ts=thread_ts)
                        ss_jobs.unlink(missing_ok=True)
            if wants_proofs:
                proofs = get_today_proof_files(limit=6)
                if proofs:
                    for p in proofs:
                        upload_file(client, channel, p, title=p.name, comment=f"🧾 Proof SS: `{p.name}`", thread_ts=thread_ts)
                else:
                    client.chat_postMessage(channel=channel, thread_ts=thread_ts, text="ℹ️ No proof screenshots found yet.")
            return

        # 3. Natural-language status / today's activity / report -> deterministic ground-truth (0 tokens) + live Dashboard SS!
        if (
            low in ("status", "/status", "ping")
            or (
                re.search(r"\b(status|activity|summary|report|today|applied)\b", low)
                and not re.search(r"\b(apply|batch|discover|video|dev|social|fix|build|create)\b", low)
            )
        ):
            summary_txt = get_dashboard_summary(include_today=True)
            ss = capture_dashboard_ss("/")
            if ss:
                upload_file(client, channel, ss, title="AmanAgent OS — Live Dashboard", comment=summary_txt, thread_ts=thread_ts)
                ss.unlink(missing_ok=True)
            else:
                client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=summary_txt)
            return

        # 4. Natural-language & deterministic Apply / Batch commands
        m_apply = re.match(r"^(?:a?pply|aply|auto[\s-]?apply)\b\s*(.*)$", clean, re.I)
        if m_apply:
            rest = m_apply.group(1).strip()
            # Direct URL?
            m_url = re.search(r"(https?://\S+)", rest)
            if m_url:
                run_background_cmd(
                    client, channel, thread_ts,
                    "Apply URL",
                    [str(VENV_PY), str(JOB_ENGINE), "auto-apply", "--url", m_url.group(1), "--submit", "--no-restart-chrome"],
                    JOB_AGENT,
                    send_proofs=True,
                    send_dashboard_route="/agent/jobs",
                )
                return

            # Explicit job ID? (e.g. "apply 352", "apply job #12", "apply #12")
            m_jid = re.match(r"^(?:job\s*)?#?(\d+)$", rest, re.I)
            if m_jid:
                num = int(m_jid.group(1))
                # Numbers > 25 or prefixed with # / "job" are job IDs; small bare numbers like "apply 5" mean batch of 5
                if num > 25 or "#" in rest or rest.lower().startswith("job"):
                    run_background_cmd(
                        client, channel, thread_ts,
                        f"Apply Job #{num}",
                        [str(VENV_PY), str(JOB_ENGINE), "auto-apply", "--job-id", str(num), "--submit", "--no-restart-chrome"],
                        JOB_AGENT,
                        send_proofs=True,
                        send_dashboard_route="/agent/jobs",
                    )
                    return

            # Extract optional count (e.g. "in 5 more jobs", "to 3 microsoft noida roles", "5")
            cnt = 3
            m_cnt = re.search(r"\b(\d{1,2})\b", rest)
            if m_cnt:
                cnt = max(1, min(20, int(m_cnt.group(1))))

            # Strip filler words & count, and separate Indian city names from company names!
            india_cities = {
                "noida", "gurugram", "gurgaon", "hyderabad", "bengaluru", "bangalore",
                "pune", "mumbai", "chennai", "delhi", "ncr", "kolkata", "jaipur", "ahmedabad", "remote",
            }
            raw_tokens = re.sub(r"\b\d{1,2}\b", " ", rest).split()
            filler = {
                "in", "to", "for", "at", "on", "more", "new", "fresh", "recent", "india", "indian",
                "job", "jobs", "role", "roles", "opening", "openings", "position", "positions",
                "please", "pls", "me", "some", "few", "top", "best", "latest", "and",
            }
            city_tokens = []
            comp_tokens = []
            for tok in raw_tokens:
                tl = tok.strip(",.-").lower()
                if not tl or tl in filler:
                    continue
                if tl in india_cities:
                    city_tokens.append(tl)
                else:
                    comp_tokens.append(tok.strip(",.-"))

            company_part = " ".join(comp_tokens).strip()
            location_part = city_tokens[0] if city_tokens else ""

            if not company_part and not location_part:
                # Generic batch apply: e.g. "apply in 5 more jobs"
                batch_cnt = cnt if m_cnt else 5
                run_background_cmd(
                    client, channel, thread_ts,
                    f"Auto-Apply {batch_cnt} India Jobs",
                    [str(VENV_PY), str(JOB_ENGINE), "autopilot", "--count", str(batch_cnt), "--no-login-only", "--no-restart-chrome"],
                    JOB_AGENT,
                    send_proofs=True,
                    send_dashboard_route="/agent/jobs",
                )
            elif location_part and not company_part:
                # City-focused apply: e.g. "apply to noida 5 new jobs"
                batch_cnt = cnt if m_cnt else 5
                run_background_cmd(
                    client, channel, thread_ts,
                    f"Discover & Apply in {location_part.title()} (max {batch_cnt})",
                    [str(VENV_PY), str(JOB_ENGINE), "autopilot", "--location", location_part, "--count", str(batch_cnt), "--discover", "--no-restart-chrome"],
                    JOB_AGENT,
                    send_proofs=True,
                    send_dashboard_route="/agent/jobs",
                )
            else:
                # Company (+ optional city): e.g. "apply to 3 microsoft noida jobs"
                cmd = [str(VENV_PY), str(JOB_ENGINE), "autopilot", "--company", company_part, "--count", str(cnt), "--discover", "--no-restart-chrome"]
                lbl = f"Discover & Apply ({company_part}"
                if location_part:
                    cmd.extend(["--location", location_part])
                    lbl += f" · {location_part.title()}"
                lbl += f", max {cnt})"
                run_background_cmd(
                    client, channel, thread_ts,
                    lbl,
                    cmd,
                    JOB_AGENT,
                    send_proofs=True,
                    send_dashboard_route="/agent/jobs",
                )
            return

        if low.startswith("batch"):
            m = re.search(r"(\d+)", clean)
            cnt = str(max(1, min(15, int(m.group(1)) if m else 5)))
            run_background_cmd(
                client, channel, thread_ts,
                f"Zero-Login Batch ({cnt} India jobs)",
                [str(VENV_PY), str(JOB_ENGINE), "autopilot", "--count", cnt, "--no-login-only", "--no-restart-chrome"],
                JOB_AGENT,
                send_proofs=True,
                send_dashboard_route="/agent/jobs",
            )
            return

        if low.startswith("discover"):
            arg = clean[8:].strip()
            cmd = [str(VENV_PY), str(JOB_ENGINE), "discover", "--limit", "30"]
            if arg in ("24h", "recent", "<24h"):
                cmd.extend(["--recent-hours", "24"])
            elif arg:
                cmd.extend(["--company", arg])
            run_background_cmd(client, channel, thread_ts, f"Discover ({arg or 'India'})", cmd, JOB_AGENT)
            return

        if low.startswith("story "):
            story_txt = clean[6:].strip()
            def _do_story() -> None:
                client.chat_postMessage(
                    channel=channel,
                    thread_ts=thread_ts,
                    text=(
                        f"🎬 *Story-to-Social-Reel Studio Started!*\n"
                        f"1️⃣ Breaking story into scenes (`Qwen3.8-27B Twin-Turbo`)\n"
                        f"2️⃣ Generating 9:16 M6 MLX artwork + neural voiceover + karaoke captions\n"
                        f"3️⃣ Rendering `1080x1920` MP4 & staging Instagram/YouTube drafts..."
                    ),
                )
                try:
                    proc = subprocess.run(
                        [str(VENV_PY), str(STORY_STUDIO), "--story", story_txt, "--scenes", "3"],
                        cwd=str(STORY_STUDIO.parent),
                        capture_output=True,
                        text=True,
                        timeout=600,
                    )
                    out_s = proc.stdout or ""
                    m_json = re.search(r"\{\s*\"ok\":\s*true[\s\S]*\}\s*$", out_s)
                    if proc.returncode == 0 and m_json:
                        res_st = json.loads(m_json.group(0))
                        vpath = Path(res_st["video_path"])
                        summary = (
                            f"✅ *Story Reel Ready in `{res_st['render_time_sec']}s`!* (`{res_st['duration_sec']}s` · `{res_st['scenes_count']}` scenes via `{res_st.get('director_model', 'local')}`)\n"
                            f"• *Title:* {res_st['title']}\n"
                            f"• *Caption:* {res_st['caption']}\n"
                            f"• *Hashtags:* `{res_st['hashtags']}`\n"
                            f"• *Social Drafts Staged:* Instagram & YouTube (`{res_st['social_draft_ids']}`)"
                        )
                        upload_file(client, channel, vpath, title=res_st["title"], comment=summary, thread_ts=thread_ts)
                    else:
                        client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"⚠️ Story render exited `{proc.returncode}`:\n```{out_s[-1200:]}```")
                except Exception as exc:
                    client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"⚠️ Story studio error: `{exc}`")
            threading.Thread(target=_do_story, daemon=True).start()
            return

        if low.startswith("video short "):
            topic = clean[12:].strip()
            run_background_cmd(
                client, channel, thread_ts,
                f"Render 9:16 Short: {topic[:40]}",
                [str(VENV_PY), str(VIDEO_PIPELINE), "short", "--topic", topic, "--aspect", "9:16"],
                VIDEO_PIPELINE.parent,
                send_dashboard_route="/agent/video",
            )
            return

        if low.startswith("video tts "):
            txt = clean[10:].strip()
            run_background_cmd(
                client, channel, thread_ts,
                "Edge-TTS Voiceover",
                [str(VENV_PY), str(VIDEO_PIPELINE), "tts", "--text", txt],
                VIDEO_PIPELINE.parent,
            )
            return

        if low.startswith("dev test"):
            run_background_cmd(
                client, channel, thread_ts,
                "App Dev Tests (job-apply-agent)",
                [str(VENV_PY), str(JOB_AGENT / "tests" / "test_dashboard.py")],
                JOB_AGENT,
            )
            return

        if low.startswith("dev "):
            task = clean[4:].strip()
            run_background_cmd(
                client, channel, thread_ts,
                f"App Dev SDE-2 ($0): {task[:40]}",
                [str(VENV_PY), str(ORCHESTRATOR), "--agent", "appdev", "--tier", "sde2", "--prompt", task],
                LOCAL_AGENT,
                is_llm_reply=True,
            )
            return

        if low.startswith("social "):
            topic = clean[7:].strip()
            run_background_cmd(
                client, channel, thread_ts,
                f"Social Viral Copy ($0): {topic[:40]}",
                [str(VENV_PY), str(SOCIAL_PUBLISHER), "generate-copy", "--topic", topic, "--platform", "instagram"],
                SOCIAL_PUBLISHER.parent,
            )
            return

        # 4b. Quick SplitPulse Expense Logger directly from Slack (`spend 450 swiggy upi` or pasted UPI SMS!)
        if re.match(r"^(?:spend|spent|log\s+expense|expense)\b\s+.+", clean, re.I):
            sms_txt = re.sub(r"^(?:spend|spent|log\s+expense|expense)\b\s*", "", clean, flags=re.I).strip()
            try:
                req1 = urllib.request.Request(
                    "http://127.0.0.1:8899/api/parse-sms",
                    data=json.dumps({"text": sms_txt}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req1, timeout=5) as r1:
                    parsed = json.loads(r1.read().decode("utf-8"))
                if not parsed.get("ok"):
                    client.chat_postMessage(channel=channel, thread_ts=thread_ts, text="⚠️ Could not detect ₹ amount. Example: `spend 450 swiggy upi`")
                    return
                req2 = urllib.request.Request(
                    "http://127.0.0.1:8899/api/expenses",
                    data=json.dumps({
                        "description": parsed["description"],
                        "amount": parsed["amount"],
                        "category": parsed["category"],
                        "payment_mode": parsed["payment_mode"],
                        "kind": "personal",
                        "raw_sms": sms_txt,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req2, timeout=5) as r2:
                    saved = json.loads(r2.read().decode("utf-8"))
                with urllib.request.urlopen("http://127.0.0.1:8899/api/overview", timeout=5) as r3:
                    ov = json.loads(r3.read().decode("utf-8"))
                k = ov.get("kpis", {})
                client.chat_postMessage(
                    channel=channel,
                    thread_ts=thread_ts,
                    text=(
                        f"💸 *Logged in SplitPulse (`#{saved.get('id')}`)*\n"
                        f"• *₹{parsed['amount']:,.2f}* · {parsed['description']} (`{parsed['category']}` · `{parsed['payment_mode']}`)\n"
                        f"• *Month Personal Spend:* ₹{k.get('personal_spend_month', 0):,.2f} | *Owed to you:* ₹{k.get('you_are_owed', 0):,.2f} | *You owe:* ₹{k.get('you_owe', 0):,.2f}"
                    ),
                )
            except Exception as exc:
                client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=f"⚠️ SplitPulse API not reachable on :8899 ({str(exc)[:120]})")
            return

        # 5. Default plain-English LLM routing with rolling Slack conversation context!
        ctx_prefix = _fetch_recent_context(client, channel, clean, limit=8)
        route_haystack = _strip_routing_noise(clean)
        # If current message is a short follow-up ("okay start creating this app", "continue", "do it"), also consider recent context!
        if len(clean.split()) <= 10 and ctx_prefix:
            route_haystack = _strip_routing_noise(ctx_prefix[-800:] + " " + clean)

        agent_id = "appdev"
        if re.search(r"\b(app|apps|build|make|making|creating|create|plan|research|design|code|bug|test|repo|git|saas|website|feature|api|project|architecture|splitwise|axio|expense|tracker)\b", route_haystack):
            agent_id = "appdev"
        elif re.search(r"\b(social|publisher|draft|drafts|instagram|youtube|linkedin|hashtag|caption|reel|reels|post)\b", route_haystack):
            agent_id = "social"
        elif re.search(r"\b(video|short|shorts|hyperframes|ffmpeg|whisper|capcut|tts|voiceover|mp4|mp3)\b", route_haystack):
            agent_id = "video"
        elif re.search(r"\b(job|jobs|apply|applied|resume|microsoft|coinbase|mongodb|doordash|databricks|rubrik|stripe|workday|greenhouse|noida|hyderabad|bangalore|bengaluru|gurugram|interview|ats)\b", route_haystack):
            agent_id = "jobs"

        full_prompt = ctx_prefix + clean if ctx_prefix else clean
        cmd = [str(VENV_PY), str(ORCHESTRATOR), "--agent", agent_id, "--tier", "sde3", "--prompt", full_prompt]
        if agent_id == "appdev" and re.search(r"\b(splitwise|axio|expense)\b", route_haystack):
            cmd.extend(["--cwd", "/Users/amanpareek/Desktop/splitwise-axio"])

        run_background_cmd(
            client, channel, thread_ts,
            f"[{agent_id.upper()}] {clean[:45]}",
            cmd,
            LOCAL_AGENT,
            send_proofs=(agent_id == "jobs"),
            is_llm_reply=True,
        )

    @app.event("app_mention")
    def on_mention(event: dict[str, Any], client: Any) -> None:
        _handle_command(
            event.get("text", ""),
            event.get("user", ""),
            event.get("channel", ""),
            event.get("thread_ts") or event.get("ts"),
            client,
        )

    @app.event("message")
    def on_message(event: dict[str, Any], client: Any) -> None:
        if event.get("bot_id") or event.get("subtype"):
            return
        if event.get("channel_type") != "im":
            return
        _handle_command(
            event.get("text", ""),
            event.get("user", ""),
            event.get("channel", ""),
            event.get("thread_ts"),
            client,
        )

    return app


def main() -> None:
    cfg = load_cfg()
    app = build_app(cfg)
    print(f"[{datetime.now().isoformat(timespec='seconds')}] AmanAgent OS Slack Socket Mode Bridge starting...", flush=True)
    SocketModeHandler(app, cfg["app_token"]).start()


if __name__ == "__main__":
    main()
