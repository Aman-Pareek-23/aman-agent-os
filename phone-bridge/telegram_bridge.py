#!/usr/bin/env python3
"""
AmanAgent Phone Bridge (Telegram Bot -> Mac mini SDE-3 / SDE-2 / SDE-1).

Zero cloud billing, zero open ports (uses outbound HTTPS long-polling to Telegram).
Security: strictly locked to Aman's single Telegram chat_id stored in ~/.local-agent/telegram_bridge.json.

Commands on your phone:
  /start or /help       - Show interactive quick-action buttons
  /status               - Live jobs DB stats + active task status
  /apply <company/id>   - Apply to job ID (e.g. /apply 356) or company (e.g. /apply microsoft noida)
  /discover <query>     - Discover fresh India jobs (e.g. /discover microsoft noida or /discover 24h)
  /batch <N>            - Run N zero-login India auto-applications (default 5)
  /sde2 <prompt>        - Run local M6 SDE-2 worker (qwen3.6:27b-coding, $0)
  /sde3 <prompt>        - Run Antigravity SDE-3 orchestrator -> SDE-2 -> SDE-1
  /stop                 - Cancel currently running task
  <any plain message>   - Automatically dispatched to SDE-3 -> SDE-2 -> SDE-1!
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

CONFIG_PATH = Path.home() / ".local-agent" / "telegram_bridge.json"
DASHBOARD_URL = "http://127.0.0.1:8787"
AMAN_AGENT_RUN = Path.home() / ".local" / "bin" / "aman-agent-run"
JOB_AGENT_DIR = Path("/Users/amanpareek/Desktop/job-apply-agent")
PROOFS_DIR = JOB_AGENT_DIR / "data" / "proofs"


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.is_file():
        return {}
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.chmod(CONFIG_PATH, 0o600)


class TelegramClient:
    def __init__(self, token: str) -> None:
        self.base = f"https://api.telegram.org/bot{token}"

    def call(self, method: str, payload: dict[str, Any] | None = None, timeout: int = 35) -> dict[str, Any]:
        url = f"{self.base}/{method}"
        data = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    def send_message(self, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        # Chunk long outputs cleanly for Telegram's 4096-char limit
        text = text.strip() or "(no output)"
        chunks = [text[i : i + 3800] for i in range(0, len(text), 3800)]
        for idx, chunk in enumerate(chunks):
            payload: dict[str, Any] = {"chat_id": chat_id, "text": chunk}
            if reply_markup and idx == len(chunks) - 1:
                payload["reply_markup"] = reply_markup
            try:
                self.call("sendMessage", payload, timeout=15)
            except Exception as exc:
                print(f"[tg send_message err] {exc}", flush=True)

    def send_photo(self, chat_id: int, photo_path: Path, caption: str = "") -> None:
        if not photo_path.is_file():
            return
        boundary = f"----AmanAgent{int(time.time() * 1000)}"
        parts: list[bytes] = []
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n".encode())
        if caption:
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption[:900]}\r\n".encode())
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{photo_path.name}\"\r\n"
            f"Content-Type: image/png\r\n\r\n".encode()
            + photo_path.read_bytes()
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode())
        body = b"".join(parts)
        req = urllib.request.Request(
            f"{self.base}/sendPhoto",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as _:
                pass
        except Exception as exc:
            print(f"[tg send_photo err] {exc}", flush=True)


def dashboard_api(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{DASHBOARD_URL}{path}"
    if payload is None:
        req = urllib.request.Request(url, method="GET")
    else:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def main_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "⚡ Auto-Apply 5", "callback_data": "batch:5"},
                {"text": "🚀 Auto-Apply 10", "callback_data": "batch:10"},
            ],
            [
                {"text": "🔍 Discover Fresh (7d)", "callback_data": "discover:168"},
                {"text": "📊 Status", "callback_data": "status"},
            ],
            [
                {"text": "⏹ Stop Running Task", "callback_data": "stop"},
            ],
        ]
    }


def wait_and_report_dashboard_task(tg: TelegramClient, chat_id: int, label: str, before_proofs: set[str]) -> None:
    """Poll the live dashboard task until finished, then send summary + new proof screenshots."""
    time.sleep(2)
    last_ping = time.time()
    while True:
        try:
            t = dashboard_api("/api/task")
        except Exception as exc:
            tg.send_message(chat_id, f"⚠️ Lost contact with dashboard server: {exc}")
            return
        if not t.get("running"):
            logs = t.get("logs") or []
            tail = "\n".join(logs[-25:])
            rc = t.get("exit_code")
            icon = "✅" if rc == 0 else "⚠️"
            tg.send_message(chat_id, f"{icon} Finished: {label} (exit {rc})\n\n{tail[-3200:]}", reply_markup=main_keyboard())
            # Send up to 2 newly captured proof screenshots to phone!
            if PROOFS_DIR.is_dir():
                new_shots = sorted(
                    [p for p in PROOFS_DIR.glob("*.png") if p.name not in before_proofs],
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                for shot in new_shots[:2]:
                    tg.send_photo(chat_id, shot, caption=f"Proof: {shot.name}")
            return
        if time.time() - last_ping > 35:
            logs = t.get("logs") or []
            hint = logs[-1] if logs else "Working..."
            tg.send_message(chat_id, f"⏳ Still running {label}...\n{hint[:300]}")
            last_ping = time.time()
        time.sleep(3)


def handle_command(tg: TelegramClient, chat_id: int, text: str) -> None:
    text = text.strip()
    before_proofs = {p.name for p in PROOFS_DIR.glob("*.png")} if PROOFS_DIR.is_dir() else set()

    if text in ("/start", "/help"):
        tg.send_message(
            chat_id,
            "⚡ AmanAgent Phone Remote (Mac mini M6)\n\n"
            "Tap a button below OR send any command:\n"
            "• /status — Live job counts & status\n"
            "• /apply microsoft noida — Discover & apply\n"
            "• /apply 356 — Apply to job ID #356\n"
            "• /batch 5 — Auto-apply 5 zero-login India jobs\n"
            "• /discover stripe — Discover live jobs\n"
            "• /sde2 <task> — Local M6 Qwen SDE-2 worker ($0)\n"
            "• /sde3 <task> — Antigravity SDE-3 -> SDE-2 -> SDE-1\n"
            "• /stop — Stop active task\n\n"
            "Or just type ANY natural-language prompt and your Mac will run it!",
            reply_markup=main_keyboard(),
        )
        return

    if text == "/status":
        try:
            d = dashboard_api("/api/data")
            s = d["stats"]
            t = d["task"]
            state = f"⚡ Running: {t['label']}" if t["running"] else "🟢 Idle"
            top = "\n".join(
                f"  #{j['id']} {j['company']} — {j['title'][:36]} ({j['ats_vendor']})"
                for j in s.get("top_queued", [])[:5]
            )
            tg.send_message(
                chat_id,
                f"📊 AmanAgent Mac mini Status\n"
                f"State: {state}\n"
                f"Total: {s['total']} | Applied: {s['applied']} | Ready Zero-Login: {s['ready_zero_login']}\n\n"
                f"Top Ready:\n{top}",
                reply_markup=main_keyboard(),
            )
        except Exception as exc:
            tg.send_message(chat_id, f"⚠️ Dashboard server not reachable on 8787: {exc}")
        return

    if text == "/stop":
        try:
            dashboard_api("/api/stop", {})
            tg.send_message(chat_id, "⏹ Stop signal sent to Mac mini.")
        except Exception as exc:
            tg.send_message(chat_id, f"⚠️ Stop failed: {exc}")
        return

    if text.startswith("/batch"):
        parts = text.split()
        n = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 5
        try:
            res = dashboard_api("/api/autopilot", {"count": n, "no_login_only": True, "discover": False})
            if not res.get("ok"):
                tg.send_message(chat_id, f"⚠️ {res.get('error', res)}")
                return
            tg.send_message(chat_id, f"🚀 Started zero-login auto-apply batch ({n} jobs) on Mac mini...")
            threading.Thread(target=wait_and_report_dashboard_task, args=(tg, chat_id, f"Batch {n}", before_proofs), daemon=True).start()
        except Exception as exc:
            tg.send_message(chat_id, f"⚠️ Error: {exc}")
        return

    if text.startswith("/discover"):
        arg = text[len("/discover") :].strip()
        payload: dict[str, Any] = {}
        if arg.endswith("h") and arg[:-1].isdigit():
            payload["recent_hours"] = int(arg[:-1])
        elif arg.lower() == "linkedin":
            payload["linkedin"] = True
        elif arg:
            payload["company"] = arg
        else:
            payload["recent_hours"] = 168
        try:
            res = dashboard_api("/api/discover", payload)
            if not res.get("ok"):
                tg.send_message(chat_id, f"⚠️ {res.get('error', res)}")
                return
            tg.send_message(chat_id, f"🔍 Discovering live India jobs ({arg or '7d'})...")
            threading.Thread(target=wait_and_report_dashboard_task, args=(tg, chat_id, f"Discover {arg or '7d'}", before_proofs), daemon=True).start()
        except Exception as exc:
            tg.send_message(chat_id, f"⚠️ Error: {exc}")
        return

    if text.startswith("/apply"):
        arg = text[len("/apply") :].strip()
        if not arg:
            tg.send_message(chat_id, "Usage: /apply 356  OR  /apply microsoft noida  OR  /apply https://...")
            return
        try:
            if arg.isdigit():
                res = dashboard_api("/api/apply", {"job_id": int(arg), "submit": True})
            elif arg.startswith("http"):
                res = dashboard_api("/api/apply", {"url": arg, "submit": True})
            else:
                res = dashboard_api("/api/autopilot", {"company": arg, "count": 3, "discover": True})
            if not res.get("ok"):
                tg.send_message(chat_id, f"⚠️ {res.get('error', res)}")
                return
            tg.send_message(chat_id, f"⚡ Applying on Mac mini: {arg}...")
            threading.Thread(target=wait_and_report_dashboard_task, args=(tg, chat_id, f"Apply {arg}", before_proofs), daemon=True).start()
        except Exception as exc:
            tg.send_message(chat_id, f"⚠️ Error: {exc}")
        return

    if text.startswith("/video "):
        topic = text[7:].strip()
        try:
            res = dashboard_api("/api/agent/video/short", {"topic": topic, "voice": "en-IN-NeerjaNeural", "aspect": "9:16"})
            if not res.get("ok"):
                tg.send_message(chat_id, f"⚠️ {res.get('error', res)}")
                return
            tg.send_message(chat_id, f"🎬 Rendering HyperFrames + Edge-TTS Short on Mac mini: {topic}...")
            threading.Thread(target=wait_and_report_dashboard_task, args=(tg, chat_id, f"Video: {topic[:30]}", before_proofs), daemon=True).start()
        except Exception as exc:
            tg.send_message(chat_id, f"⚠️ Error: {exc}")
        return

    for prefix, aid in (("/dev ", "appdev"), ("/social ", "social"), ("/jobs ", "jobs")):
        if text.startswith(prefix):
            p_txt = text[len(prefix) :].strip()
            try:
                res = dashboard_api(f"/api/agent/{aid}/prompt", {"prompt": p_txt, "tier": "sde3"})
                if not res.get("ok"):
                    tg.send_message(chat_id, f"⚠️ {res.get('error', res)}")
                    return
                tg.send_message(chat_id, f"🧠 Dispatched isolated [{aid}] agent:\n{p_txt[:240]}")
                threading.Thread(target=wait_and_report_dashboard_task, args=(tg, chat_id, f"{aid}: {p_txt[:28]}", before_proofs), daemon=True).start()
            except Exception as exc:
                tg.send_message(chat_id, f"⚠️ Error: {exc}")
            return

    # Universal SDE-3 / SDE-2 natural language prompt!
    tier = "sde3"
    prompt = text
    if text.startswith("/sde2 "):
        tier = "sde2"
        prompt = text[6:].strip()
    elif text.startswith("/sde3 "):
        tier = "sde3"
        prompt = text[6:].strip()

    try:
        res = dashboard_api("/api/prompt", {"prompt": prompt, "tier": tier})
        if not res.get("ok"):
            tg.send_message(chat_id, f"⚠️ {res.get('error', res)}")
            return
        tg.send_message(chat_id, f"🧠 Dispatched to Mac mini ({tier.upper()}):\n{prompt[:240]}")
        threading.Thread(target=wait_and_report_dashboard_task, args=(tg, chat_id, f"{tier.upper()} prompt", before_proofs), daemon=True).start()
    except Exception as exc:
        tg.send_message(chat_id, f"⚠️ Error dispatching prompt: {exc}")


def run_bot() -> None:
    cfg = load_config()
    token = cfg.get("bot_token") or os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("ERROR: No Telegram bot token configured. Run: setup-phone-bridge <BOT_TOKEN>", file=sys.stderr)
        sys.exit(1)

    allowed_chat_id = cfg.get("allowed_chat_id")
    tg = TelegramClient(token)
    me = tg.call("getMe")
    uname = me.get("result", {}).get("username", "unknown")
    print(f"[telegram_bridge] Connected as @{uname} (allowed_chat_id={allowed_chat_id or 'PAIR_ON_FIRST_MSG'})", flush=True)

    offset = 0
    while True:
        try:
            resp = tg.call("getUpdates", {"offset": offset, "timeout": 25}, timeout=35)
            for upd in resp.get("result", []):
                offset = upd["update_id"] + 1
                cb = upd.get("callback_query")
                if cb:
                    cid = cb["message"]["chat"]["id"]
                    data = cb.get("data", "")
                    try:
                        tg.call("answerCallbackQuery", {"callback_query_id": cb["id"]})
                    except Exception:
                        pass
                    if allowed_chat_id and cid != allowed_chat_id:
                        continue
                    if data.startswith("batch:"):
                        handle_command(tg, cid, f"/batch {data.split(':', 1)[1]}")
                    elif data.startswith("discover:"):
                        handle_command(tg, cid, f"/discover {data.split(':', 1)[1]}h")
                    elif data == "status":
                        handle_command(tg, cid, "/status")
                    elif data == "stop":
                        handle_command(tg, cid, "/stop")
                    continue

                msg = upd.get("message") or {}
                cid = msg.get("chat", {}).get("id")
                txt = (msg.get("text") or "").strip()
                if not cid or not txt:
                    continue
                if not allowed_chat_id:
                    allowed_chat_id = cid
                    cfg["bot_token"] = token
                    cfg["allowed_chat_id"] = cid
                    save_config(cfg)
                    tg.send_message(cid, f"🔐 Paired! This bot is now locked exclusively to your chat ID ({cid}).")
                elif cid != allowed_chat_id:
                    tg.send_message(cid, "⛔ Unauthorized chat.")
                    continue
                handle_command(tg, cid, txt)
        except KeyboardInterrupt:
            break
        except Exception as exc:
            print(f"[telegram_bridge poll err] {exc}", flush=True)
            time.sleep(3)


if __name__ == "__main__":
    run_bot()
