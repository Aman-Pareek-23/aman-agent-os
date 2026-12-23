#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
AmanAgent OS — Persistent Multi-Turn Interactive Chat Sessions (`sessions.py`).

Gives every isolated agent (`jobs`, `appdev`, `video`, `social`, `imaging`, `system`)
a real ChatGPT / Antigravity-style persistent session experience on Desktop & Mobile:
  - Full multi-turn conversation memory persisted in `~/.local-agent/chat_sessions.db`
  - Live real-time tool-call trace pills (zero raw tracebacks!)
  - Pluggable SDE-3 / SDE-2 Brains:
      * `gemini`     (Google Gemini native tool-calling -> auto-failover to FreeLLMAPI / Qwen4 M6)
      * `glm5`       (AWS Bedrock Mantle `zai.glm-5` OpenAI `/v1` -> auto-failover to Qwen4 M6)
      * `freellmapi` (Local FreeLLMAPI `:3001/v1` sanitized multi-provider -> auto-failover to Qwen4 M6)
      * `local`      (Apple M6 `Qwen4-35B-A3B` `UD-Q2_K_XL` + Engram SSD + MTP, 53-70 tok/s, $0)
      * `claude`     (Claude Code CLI -> auto-failover to Qwen4 M6)
"""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any

HUB_DIR = Path(__file__).resolve().parent
LOCAL_AGENT_ROOT = HUB_DIR.parent
JOB_AGENT_ROOT = Path("/Users/amanpareek/Desktop/job-apply-agent")
if str(HUB_DIR) not in sys.path:
    sys.path.insert(0, str(HUB_DIR))

import local_coder  # noqa: E402
import orchestrator  # noqa: E402
import registry  # noqa: E402
import specialists  # noqa: E402

SESSIONS_DB = Path.home() / ".local-agent" / "chat_sessions.db"
BEDROCK_KEY_FILE = Path.home() / ".local-agent" / "bedrock_api_key"
BEDROCK_MANTLE_V1 = "https://bedrock-mantle.us-east-1.api.aws/v1"

_run_lock = threading.Lock()
_cancel_flags: dict[str, bool] = {}
_active_sessions: set[str] = set()
_session_queues: dict[str, list[dict[str, Any]]] = {}


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _db() -> sqlite3.Connection:
    SESSIONS_DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(SESSIONS_DB), timeout=15.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL;")
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            summarized_up_to_id INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    # Safe migration for existing chat_sessions.db
    cols = {r[1] for r in con.execute("PRAGMA table_info(sessions)").fetchall()}
    if "summary" not in cols:
        con.execute("ALTER TABLE sessions ADD COLUMN summary TEXT NOT NULL DEFAULT ''")
    if "summarized_up_to_id" not in cols:
        con.execute("ALTER TABLE sessions ADD COLUMN summarized_up_to_id INTEGER NOT NULL DEFAULT 0")
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            tool_steps_json TEXT NOT NULL DEFAULT '[]',
            provider TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            duration_sec REAL NOT NULL DEFAULT 0.0,
            status TEXT NOT NULL DEFAULT 'done',
            created_at TEXT NOT NULL
        )
        """
    )
    con.commit()
    return con


def load_bedrock_key() -> str:
    env_k = os.environ.get("AWS_BEARER_TOKEN_BEDROCK", "").strip()
    if env_k:
        return env_k
    if BEDROCK_KEY_FILE.is_file():
        k = BEDROCK_KEY_FILE.read_text(encoding="utf-8").strip()
        if k:
            return k
    try:
        res = subprocess.run(
            ["security", "find-generic-password", "-s", "bedrock-key", "-w"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def probe_bedrock_key(key: str | None = None) -> dict[str, Any]:
    k = (key if key is not None else load_bedrock_key()).strip()
    if not k:
        return {"configured": False, "valid": False, "models": [], "note": "No AWS Bedrock API key stored"}
    key_kind = "Short-Term 12h (ABSKT)" if k.startswith("ABSKT") else ("Long-Term (ABSKQ)" if k.startswith("ABSKQ") else "Bearer")
    req = urllib.request.Request(
        f"{BEDROCK_MANTLE_V1}/models",
        headers={"Authorization": f"Bearer {k}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=6.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        models = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
        has_glm = any("glm" in m.lower() for m in models)
        return {
            "configured": True,
            "valid": True,
            "key_kind": key_kind,
            "has_glm5": has_glm,
            "models": models[:25],
            "note": f"AWS Bedrock Mantle active ({len(models)} models, GLM-5={'yes' if has_glm else 'check list'})",
        }
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:180]
        return {
            "configured": True,
            "valid": False,
            "key_kind": key_kind,
            "models": [],
            "note": f"{key_kind} expired/invalid (HTTP {exc.code}). Generate a Long-Term key in AWS Bedrock -> API keys.",
            "detail": body,
        }
    except Exception as exc:
        return {"configured": True, "valid": False, "key_kind": key_kind, "models": [], "note": str(exc)}


def save_bedrock_key(raw_key: str) -> dict[str, Any]:
    k = raw_key.strip()
    if k.lower().startswith("bearer "):
        k = k[7:].strip()
    if not k:
        raise ValueError("AWS Bedrock API key cannot be empty")
    BEDROCK_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    BEDROCK_KEY_FILE.write_text(k + "\n", encoding="utf-8")
    os.chmod(BEDROCK_KEY_FILE, 0o600)
    user = os.environ.get("USER") or "amanpareek"
    subprocess.run(
        ["security", "add-generic-password", "-U", "-a", user, "-s", "bedrock-key", "-w", k],
        check=False,
        capture_output=True,
    )
    return probe_bedrock_key(k)


def list_sessions(agent_id: str = "") -> list[dict[str, Any]]:
    con = _db()
    if agent_id:
        rows = con.execute(
            "SELECT * FROM sessions WHERE agent_id = ? ORDER BY updated_at DESC LIMIT 40",
            (agent_id,),
        ).fetchall()
    else:
        rows = con.execute("SELECT * FROM sessions ORDER BY updated_at DESC LIMIT 60").fetchall()
    out = [dict(r) for r in rows]
    con.close()
    for s in out:
        s["running"] = s["id"] in _active_sessions
    return out


def create_session(agent_id: str, title: str = "") -> dict[str, Any]:
    sid = f"sess_{datetime.now().strftime('%m%d_%H%M%S')}_{secrets.token_hex(3)}"
    now = _now_iso()
    clean_title = (title or f"New {agent_id.capitalize()} Session").strip()[:72]
    con = _db()
    con.execute(
        "INSERT INTO sessions (id, agent_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (sid, agent_id, clean_title, now, now),
    )
    con.commit()
    con.close()
    return {"id": sid, "agent_id": agent_id, "title": clean_title, "created_at": now, "updated_at": now, "messages": []}


def get_or_create_latest_session(agent_id: str) -> dict[str, Any]:
    existing = list_sessions(agent_id)
    if existing:
        return get_session_detail(existing[0]["id"])
    created = create_session(agent_id)
    return get_session_detail(created["id"])


def get_session_detail(session_id: str) -> dict[str, Any]:
    con = _db()
    srow = con.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if not srow:
        con.close()
        raise KeyError(f"Session not found: {session_id}")
    mrows = con.execute(
        "SELECT * FROM messages WHERE session_id = ? ORDER BY id ASC",
        (session_id,),
    ).fetchall()
    con.close()
    msgs = []
    for m in mrows:
        d = dict(m)
        try:
            d["tool_steps"] = json.loads(d.pop("tool_steps_json", "[]"))
        except Exception:
            d["tool_steps"] = []
        msgs.append(d)
    sess = dict(srow)
    sess["running"] = session_id in _active_sessions
    sess["queued_count"] = len(_session_queues.get(session_id) or [])
    sess["messages"] = msgs
    return sess


def delete_session(session_id: str) -> bool:
    stop_session_run(session_id)
    con = _db()
    con.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
    cur = con.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    con.commit()
    con.close()
    return cur.rowcount > 0


def stop_session_run(session_id: str) -> bool:
    with _run_lock:
        if session_id in _active_sessions:
            _cancel_flags[session_id] = True
            return True
    return False


def _update_msg(
    msg_id: int,
    *,
    content: str | None = None,
    steps: list[dict[str, Any]] | None = None,
    provider: str | None = None,
    model: str | None = None,
    duration_sec: float | None = None,
    status: str | None = None,
) -> None:
    fields: list[str] = []
    vals: list[Any] = []
    if content is not None:
        fields.append("content = ?")
        vals.append(content)
    if steps is not None:
        fields.append("tool_steps_json = ?")
        vals.append(json.dumps(steps))
    if provider is not None:
        fields.append("provider = ?")
        vals.append(provider)
    if model is not None:
        fields.append("model = ?")
        vals.append(model)
    if duration_sec is not None:
        fields.append("duration_sec = ?")
        vals.append(duration_sec)
    if status is not None:
        fields.append("status = ?")
        vals.append(status)
    if not fields:
        return
    vals.append(msg_id)
    con = _db()
    con.execute(f"UPDATE messages SET {', '.join(fields)} WHERE id = ?", vals)
    con.commit()
    con.close()


def _sanitize_openai_history(msgs: list[dict[str, Any]], strip_vendor_ext: bool = True) -> list[dict[str, Any]]:
    """Strip Gemini-only fields like `thought_signature` when crossing providers so FreeLLMAPI/Bedrock/Qwen4 never 400."""
    cleaned: list[dict[str, Any]] = []
    for m in msgs:
        role = m.get("role", "user")
        if role == "assistant":
            item: dict[str, Any] = {"role": "assistant", "content": m.get("content") or ""}
            tcs = m.get("tool_calls") or []
            if tcs:
                clean_tcs = []
                for idx, tc in enumerate(tcs):
                    fn = tc.get("function") or {}
                    entry: dict[str, Any] = {
                        "id": tc.get("id") or f"call_{idx}",
                        "type": "function",
                        "function": {
                            "name": fn.get("name", ""),
                            "arguments": fn.get("arguments") if isinstance(fn.get("arguments"), str) else json.dumps(fn.get("arguments") or {}),
                        },
                    }
                    if not strip_vendor_ext and "thought_signature" in tc:
                        entry["thought_signature"] = tc["thought_signature"]
                    clean_tcs.append(entry)
                item["tool_calls"] = clean_tcs
            cleaned.append(item)
        elif role == "tool":
            cleaned.append({
                "role": "tool",
                "tool_call_id": m.get("tool_call_id", "call_0"),
                "name": m.get("name", "tool"),
                "content": str(m.get("content", "")),
            })
        else:
            cleaned.append({"role": role, "content": str(m.get("content", ""))})
    return cleaned


def _resolve_agent_context(agent_id: str) -> tuple[Path, str]:
    if agent_id == "system":
        sys_skill = LOCAL_AGENT_ROOT / "agents" / "system" / "SKILL.md"
        skill_text = sys_skill.read_text(encoding="utf-8") if sys_skill.is_file() else "You are AmanAgent OS system engineer."
        return LOCAL_AGENT_ROOT, skill_text
    meta = registry.get_agent(agent_id)
    if not meta:
        return LOCAL_AGENT_ROOT, ""
    return Path(meta["workspace"]).resolve(), registry.load_isolated_skill(agent_id)


def _compact_work_msgs(msgs: list[dict[str, Any]], aggressive: bool = False) -> list[dict[str, Any]]:
    """Keep unlimited auto-mode tool sessions inside context window by compacting older bulky tool outputs."""
    if len(msgs) <= 10 and not aggressive:
        return msgs
    cutoff = max(1, len(msgs) - (4 if aggressive else 8))
    limit = 450 if aggressive else 900
    out: list[dict[str, Any]] = []
    for i, m in enumerate(msgs):
        if i == 0 or i >= cutoff:
            out.append(m)
            continue
        if m.get("role") == "tool":
            c = str(m.get("content", ""))
            if len(c) > limit:
                m = {**m, "content": c[:limit] + f"\n...[compacted {len(c) - limit} chars from earlier turn]"}
        out.append(m)
    if aggressive and len(out) > 16:
        tail_start = len(out) - 14
        while tail_start < len(out) and out[tail_start].get("role") == "tool":
            tail_start += 1
        out = [out[0], *out[tail_start:]]
    return out


def _run_openai_agent_turn(
    *,
    session_id: str,
    msg_id: int,
    provider_label: str,
    base_url: str,
    api_key: str,
    model: str,
    cwd: Path,
    messages: list[dict[str, Any]],
    steps: list[dict[str, Any]],
    preserve_thought_sig: bool = False,
    max_turns: int = 0,  # 0 = unlimited (auto-mode)
) -> tuple[str, str]:
    """Execute multi-turn tool loop against any OpenAI `/v1/chat/completions` endpoint with live step updates.
    
    Auto-mode: runs continuously until the model stops calling tools or user clicks Stop.
    Set max_turns > 0 only if you want a hard cap (not recommended).
    """
    work_msgs = _sanitize_openai_history(messages, strip_vendor_ext=not preserve_thought_sig)
    last_model = model
    turn = 0

    while True:
        turn += 1
        if max_turns > 0 and turn > max_turns:
            return "⏹️ Reached max turns limit. Send another message to continue.", last_model

        if _cancel_flags.get(session_id):
            return "⏹️ Stopped by user.", last_model

        est_before = local_coder.estimate_tokens(work_msgs)
        if est_before > 12500 or len(work_msgs) > 20:
            work_msgs = local_coder.summarize_messages_rolling(
                work_msgs,
                base_url=base_url,
                model=model,
                api_key=api_key,
                token_budget=12500,
            )
            est_after = local_coder.estimate_tokens(work_msgs)
            steps.append({
                "tool": "context_summarizer",
                "arg": f"Compacted tool & chat history (~{est_before} -> ~{est_after} tokens)",
                "model": last_model,
                "status": "done",
                "preview": "",
            })
            _update_msg(msg_id, steps=steps, provider=provider_label, model=last_model)

        try:
            msg, actual_model = local_coder._openai_chat(base_url, model, work_msgs, api_key=api_key)
        except Exception as exc:
            if any(k in str(exc).lower() for k in ("exceed_context_size", "exceeds the available context", "context_length")):
                work_msgs = local_coder.summarize_messages_rolling(
                    work_msgs,
                    base_url="",
                    model=model,
                    token_budget=6000,
                    force=True,
                )
                msg, actual_model = local_coder._openai_chat(base_url, model, work_msgs, api_key=api_key)
            else:
                raise
        last_model = actual_model
        if "8090" in base_url:
            specialists.touch_qwen4_activity()

        tcs = msg.get("tool_calls") or []
        content = (msg.get("content") or "").strip()
        work_msgs.append(msg if preserve_thought_sig else _sanitize_openai_history([msg], strip_vendor_ext=True)[0])

        if not tcs:
            return content or "✅ Task completed.", last_model

        for idx, tc in enumerate(tcs):
            if _cancel_flags.get(session_id):
                return "⏹️ Stopped by user.", last_model
            fn = tc.get("function") or {}
            t_name = fn.get("name", "")
            raw_args = fn.get("arguments") or {}
            if isinstance(raw_args, str):
                try:
                    raw_args = json.loads(raw_args)
                except Exception:
                    raw_args = {}
            if not isinstance(raw_args, dict):
                raw_args = {}
            tc_id = tc.get("id") or f"call_{turn}_{idx}"
            short_arg = str(raw_args.get("command") or raw_args.get("path") or raw_args.get("directory") or "")[:110]

            step_entry = {
                "tool": t_name,
                "arg": short_arg,
                "model": actual_model,
                "status": "running",
                "preview": "",
            }
            steps.append(step_entry)
            _update_msg(msg_id, steps=steps, provider=provider_label, model=actual_model)

            result = local_coder._dispatch_tool(cwd, t_name, raw_args)
            step_entry["status"] = "error" if result.startswith("ERROR") or "exit_code=1" in result[:20] else "done"
            step_entry["preview"] = result[:260]
            _update_msg(msg_id, steps=steps, provider=provider_label, model=actual_model)

            work_msgs.append({"role": "tool", "tool_call_id": tc_id, "name": t_name, "content": result})


def _refresh_rolling_session_summary(session_id: str, assistant_msg_id: int) -> tuple[str, list[dict[str, Any]]]:
    """
    Universal Multi-Turn Session Summarizer (works across Gemini, Claude, Local M6 Qwen4, OmniRoute, FreeLLMAPI, GLM-5).
    Compacts older completed messages into `sessions.summary` whenever history exceeds 8 messages or ~8,000 chars,
    keeping the latest 6 messages verbatim so long sessions NEVER overflow context or lose earlier decisions!
    """
    detail = get_session_detail(session_id)
    completed = [
        m for m in detail["messages"]
        if m["id"] < assistant_msg_id and m["status"] == "done" and m["content"].strip()
    ]
    cur_summary = str(detail.get("summary") or "").strip()
    sum_up_to = int(detail.get("summarized_up_to_id") or 0)

    total_chars = sum(len(m["content"]) for m in completed)
    if len(completed) <= 8 and total_chars <= 8000:
        return cur_summary, completed

    keep_recent = completed[-6:]
    older = [m for m in completed[:-6] if m["id"] > sum_up_to]
    if older:
        bullet_lines = []
        for m in older:
            who = "User" if m["role"] == "user" else f"Agent({m.get('model') or m.get('provider') or 'ai'})"
            snippet = " ".join(m["content"].strip().split())[:340]
            bullet_lines.append(f"- {who}: {snippet}")
        addition = "\n".join(bullet_lines)
        merged = ((cur_summary + "\n" + addition).strip() if cur_summary else addition)
        # Cap rolling summary itself to ~3500 chars by keeping the newest bullets
        if len(merged) > 3600:
            lines = merged.splitlines()
            merged = "\n".join(lines[-22:])
        new_up_to = older[-1]["id"]
        con = _db()
        con.execute(
            "UPDATE sessions SET summary = ?, summarized_up_to_id = ? WHERE id = ?",
            (merged, new_up_to, session_id),
        )
        con.commit()
        con.close()
        cur_summary = merged

    return cur_summary, keep_recent


def _execute_session_turn(
    session_id: str,
    agent_id: str,
    user_text: str,
    assistant_msg_id: int,
    provider_override: str = "",
) -> None:
    cur_user_text = user_text
    cur_assistant_id = assistant_msg_id
    cur_provider_override = provider_override

    while True:
        _execute_single_turn(session_id, agent_id, cur_user_text, cur_assistant_id, cur_provider_override)
        # Check if user queued follow-up messages while this turn was running!
        with _run_lock:
            q = _session_queues.get(session_id) or []
            if not q:
                _active_sessions.discard(session_id)
                _cancel_flags.pop(session_id, None)
                _session_queues.pop(session_id, None)
                return
            nxt = q.pop(0)
            _cancel_flags[session_id] = False

        now = _now_iso()
        con = _db()
        con.execute("UPDATE messages SET status = 'done' WHERE id = ?", (nxt["user_msg_id"],))
        cur = con.execute(
            "INSERT INTO messages (session_id, role, content, status, created_at) VALUES (?, 'assistant', '', 'running', ?)",
            (session_id, now),
        )
        cur_assistant_id = int(cur.lastrowid)
        con.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))
        con.commit()
        con.close()
        cur_user_text = nxt["prompt"]
        cur_provider_override = nxt["provider"]


def _execute_single_turn(
    session_id: str,
    agent_id: str,
    user_text: str,
    assistant_msg_id: int,
    provider_override: str = "",
) -> None:
    t0 = time.time()
    steps: list[dict[str, Any]] = []
    cwd, skill_text = _resolve_agent_context(agent_id)

    bcfg = orchestrator.load_brain_config()
    provider = (provider_override or bcfg.get("provider") or "gemini").strip().lower()
    cfg_model = (bcfg.get("model") or "").strip()

    rolling_summary, prior_msgs = _refresh_rolling_session_summary(session_id, assistant_msg_id)
    summary_section = (
        f"\n\n[ROLLING SUMMARY OF EARLIER SESSION TURNS]\n{rolling_summary}\n"
        if rolling_summary
        else ""
    )

    sys_prompt = (
        f"You are Aman's interactive {agent_id.upper()} Agent running in a persistent multi-turn chat session.\n"
        f"Workspace: {cwd}\n"
        "You have full memory of earlier messages in this session AND direct tools (`list_files`, `read_file`, `write_file`, `append_file`, `edit_file`, `run_bash`).\n"
        "Keep individual `write_file`/`edit_file` calls under ~180 lines (use `append_file` for large files).\n"
        "Format your answers in clean, concise Markdown. Execute commands/files directly when asked rather than telling the user to run them unless confirmation is genuinely required.\n\n"
        f"{skill_text}{summary_section}"
    )

    chat_messages: list[dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
    for pm in prior_msgs:
        chat_messages.append({"role": pm["role"], "content": pm["content"]})
    if not prior_msgs or prior_msgs[-1]["role"] != "user":
        chat_messages.append({"role": "user", "content": user_text})

    # Offline Guard: if internet is down, run 100% locally on M6 Qwen4-35B in 0.0s with zero DNS/cloud timeouts!
    if provider != "local" and not specialists.is_internet_online():
        steps.append({"tool": "offline_mode", "arg": "No internet detected -> executing 100% offline on Apple M6 Qwen4-35B ($0)", "model": "local-m6", "status": "done", "preview": ""})
        provider = "local"
        _update_msg(assistant_msg_id, steps=steps)

    # Privacy check: never send sensitive financial/credential prompts to free cloud endpoints
    is_private = orchestrator._is_sensitive_private_task(user_text, cwd)
    if is_private and provider in ("freellmapi", "omniroute", "omni"):
        steps.append({"tool": "privacy_guard", "arg": "Sensitive financial/credential query -> routed 100% locally to M6 Qwen4-35B", "model": "local-m6", "status": "done", "preview": ""})
        provider = "local"
        _update_msg(assistant_msg_id, steps=steps)

    def _run_local_qwen4() -> tuple[str, str, str]:
        steps.append({"tool": "hot_swap_m6", "arg": "Qwen4-35B-A3B (UD-Q2_K_XL + Engram SSD + MTP)", "model": specialists.QWEN4_ALIAS, "status": "running", "preview": ""})
        _update_msg(assistant_msg_id, steps=steps, provider="local", model=specialists.QWEN4_ALIAS)
        base_v1 = specialists.ensure_qwen4_server(with_vision=False)
        steps[-1]["status"] = "done"
        _update_msg(assistant_msg_id, steps=steps)
        reply, used_m = _run_openai_agent_turn(
            session_id=session_id,
            msg_id=assistant_msg_id,
            provider_label="local",
            base_url=base_v1,
            api_key="",
            model=specialists.QWEN4_ALIAS,
            cwd=cwd,
            messages=chat_messages,
            steps=steps,
            preserve_thought_sig=False,
        )
        return reply, "local", used_m

    try:
        reply_text = ""
        final_prov = provider
        final_model = ""

        # 1. AWS Bedrock Mantle (`zai.glm-5`)
        if provider in ("glm5", "bedrock", "glm"):
            bkey = load_bedrock_key()
            if bkey:
                try:
                    target_m = cfg_model or "zai.glm-5"
                    _update_msg(assistant_msg_id, provider="glm5", model=target_m)
                    reply_text, final_model = _run_openai_agent_turn(
                        session_id=session_id,
                        msg_id=assistant_msg_id,
                        provider_label="glm5",
                        base_url=BEDROCK_MANTLE_V1,
                        api_key=bkey,
                        model=target_m,
                        cwd=cwd,
                        messages=chat_messages,
                        steps=steps,
                        preserve_thought_sig=False,
                    )
                    final_prov = "glm5"
                except Exception as exc:
                    steps.append({
                        "tool": "failover",
                        "arg": "AWS Bedrock GLM-5 key expired/busy -> seamlessly switched to Local M6 Qwen4-35B",
                        "model": "glm5->qwen4",
                        "status": "done",
                        "preview": str(exc)[:180],
                    })
                    _update_msg(assistant_msg_id, steps=steps)
                    reply_text, final_prov, final_model = _run_local_qwen4()
            else:
                steps.append({"tool": "failover", "arg": "No AWS Bedrock key set -> using Local M6 Qwen4-35B", "model": "qwen4", "status": "done", "preview": ""})
                reply_text, final_prov, final_model = _run_local_qwen4()

        # 2. OmniRoute (:20128)
        elif provider in ("omniroute", "omni"):
            okey = orchestrator.OMNIROUTE_KEY_FILE.read_text(encoding="utf-8").strip() if orchestrator.OMNIROUTE_KEY_FILE.is_file() else ""
            if okey and orchestrator._omniroute_reachable():
                try:
                    target_m = cfg_model or "auto/best-coding"
                    _update_msg(assistant_msg_id, provider="omniroute", model=target_m)
                    reply_text, final_model = _run_openai_agent_turn(
                        session_id=session_id,
                        msg_id=assistant_msg_id,
                        provider_label="omniroute",
                        base_url=orchestrator.OMNIROUTE_V1_URL,
                        api_key=okey,
                        model=target_m,
                        cwd=cwd,
                        messages=chat_messages,
                        steps=steps,
                        preserve_thought_sig=False,
                    )
                    final_prov = "omniroute"
                except Exception as exc:
                    steps.append({
                        "tool": "failover",
                        "arg": "OmniRoute cloud quota/timeout -> switched instantaneously to Local M6 Qwen4-35B ($0)",
                        "model": "omniroute->qwen4",
                        "status": "done",
                        "preview": str(exc)[:180],
                    })
                    _update_msg(assistant_msg_id, steps=steps)
                    reply_text, final_prov, final_model = _run_local_qwen4()
            else:
                reply_text, final_prov, final_model = _run_local_qwen4()

        # 2b. FreeLLMAPI (:3001)
        elif provider in ("freellmapi", "free", "freeapi"):
            ukey = orchestrator.FREELLMAPI_KEY_FILE.read_text(encoding="utf-8").strip() if orchestrator.FREELLMAPI_KEY_FILE.is_file() else ""
            if ukey and orchestrator._freellmapi_reachable():
                try:
                    target_m = cfg_model or "auto"
                    _update_msg(assistant_msg_id, provider="freellmapi", model=target_m)
                    # Note: preserve_thought_sig=False prevents cross-provider 400 when FreeLLMAPI fails over from Gemini to Nvidia/Groq/Qwen!
                    reply_text, final_model = _run_openai_agent_turn(
                        session_id=session_id,
                        msg_id=assistant_msg_id,
                        provider_label="freellmapi",
                        base_url=orchestrator.FREELLMAPI_V1_URL,
                        api_key=ukey,
                        model=target_m,
                        cwd=cwd,
                        messages=chat_messages,
                        steps=steps,
                        preserve_thought_sig=False,
                    )
                    final_prov = "freellmapi"
                except Exception as exc:
                    steps.append({
                        "tool": "failover",
                        "arg": "FreeLLMAPI cloud quota/timeout -> switched instantaneously to Local M6 Qwen4-35B ($0)",
                        "model": "freellmapi->qwen4",
                        "status": "done",
                        "preview": str(exc)[:180],
                    })
                    _update_msg(assistant_msg_id, steps=steps)
                    reply_text, final_prov, final_model = _run_local_qwen4()
            else:
                reply_text, final_prov, final_model = _run_local_qwen4()

        # 3. Direct Local M6 (`Qwen4-35B-A3B`)
        elif provider == "local":
            reply_text, final_prov, final_model = _run_local_qwen4()

        # 4. Direct Google Gemini (via Antigravity SDK with rolling summary + recent session context, falling back to Local M6 Qwen4)
        elif provider == "gemini":
            history_parts = []
            if rolling_summary:
                history_parts.append(f"ROLLING SUMMARY OF EARLIER TURNS:\n{rolling_summary}")
            if len(prior_msgs) > 1:
                turns_txt = "\n".join(
                    f"{'Aman' if m['role'] == 'user' else 'Assistant'}: {m['content'][:1200]}"
                    for m in prior_msgs[:-1]
                )
                history_parts.append(f"RECENT CONVERSATION IN THIS SESSION:\n{turns_txt}")
            history_block = ("\n\n".join(history_parts) + "\n\nCURRENT MESSAGE FROM AMAN:\n") if history_parts else ""
            full_prompt = history_block + user_text
            _update_msg(assistant_msg_id, provider="gemini", model="gemini-3-flash")
            proc = subprocess.Popen(
                [
                    sys.executable,
                    str(HUB_DIR / "orchestrator.py"),
                    "--agent", agent_id,
                    "--provider", "gemini",
                    "--cwd", str(cwd),
                    "--prompt", full_prompt,
                ],
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            out_lines: list[str] = []
            assert proc.stdout is not None
            for raw in proc.stdout:
                if _cancel_flags.get(session_id):
                    proc.terminate()
                    break
                ln = raw.rstrip("\r\n")
                if not ln:
                    continue
                if ln.startswith("[SDE-3 Tool]"):
                    t_part = ln[len("[SDE-3 Tool]"):].strip()
                    t_name, _, t_arg = t_part.partition(" ")
                    steps.append({"tool": t_name, "arg": t_arg[:110], "model": "gemini", "status": "done", "preview": ""})
                    _update_msg(assistant_msg_id, steps=steps)
                elif ln.startswith("  [Turn ") and "Tool]" in ln:
                    _, _, rest = ln.partition("Tool] ")
                    t_name, _, t_arg = rest.partition("(")
                    steps.append({"tool": t_name.strip(), "arg": t_arg.rstrip(")")[:110], "model": "qwen4-fallback", "status": "done", "preview": ""})
                    _update_msg(assistant_msg_id, steps=steps)
                elif ln.startswith(("[Isolated ", "[SDE-3]", "$ ", "=== [", "[Hot-Swap]")):
                    if "Leasing isolated" in ln and "model=" in ln:
                        m_part = ln.split("model=", 1)[1].rstrip("). ")
                        final_model = m_part
                        _update_msg(assistant_msg_id, model=m_part)
                    continue
                else:
                    out_lines.append(ln)
            proc.wait()
            reply_text = "\n".join(out_lines).strip()
            if not reply_text:
                reply_text, final_prov, final_model = _run_local_qwen4()
            else:
                final_prov = "gemini"
                final_model = final_model or "gemini-flash"

        # 5. Claude Code CLI (with rolling summary + session context + Qwen4 fallback)
        else:
            history_parts = []
            if rolling_summary:
                history_parts.append(f"ROLLING SUMMARY:\n{rolling_summary}")
            if len(prior_msgs) > 1:
                turns_txt = "\n".join(f"{m['role'].upper()}: {m['content'][:1000]}" for m in prior_msgs[:-1])
                history_parts.append(f"RECENT SESSION CONTEXT:\n{turns_txt}")
            history_block = ("\n\n".join(history_parts) + "\n\nNEW USER MESSAGE:\n") if history_parts else ""
            proc = subprocess.run(
                [
                    sys.executable,
                    str(HUB_DIR / "orchestrator.py"),
                    "--agent", agent_id,
                    "--provider", provider,
                    "--cwd", str(cwd),
                    "--prompt", history_block + user_text,
                ],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=300,
            )
            cleaned_lines = [
                ln for ln in (proc.stdout or "").splitlines()
                if not ln.startswith(("[Isolated ", "[SDE-3]", "$ ", "=== [", "[Hot-Swap]", "  [Turn "))
            ]
            reply_text = "\n".join(cleaned_lines).strip() or "✅ Completed."
            final_prov = provider
            final_model = cfg_model or provider

        dur = round(time.time() - t0, 1)
        _update_msg(
            assistant_msg_id,
            content=reply_text,
            steps=steps,
            provider=final_prov,
            model=final_model or final_prov,
            duration_sec=dur,
            status="done",
        )
        con = _db()
        con.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (_now_iso(), session_id))
        con.commit()
        con.close()
    except Exception as exc:
        dur = round(time.time() - t0, 1)
        _update_msg(
            assistant_msg_id,
            content=f"⚠️ Error: `{exc}`",
            steps=steps,
            duration_sec=dur,
            status="error",
        )


def cancel_queued_message(session_id: str, message_id: int) -> bool:
    removed = False
    with _run_lock:
        q = _session_queues.get(session_id) or []
        new_q = [item for item in q if int(item.get("user_msg_id", -1)) != int(message_id)]
        if len(new_q) != len(q):
            _session_queues[session_id] = new_q
            removed = True
    if removed:
        con = _db()
        con.execute("DELETE FROM messages WHERE id = ? AND status = 'queued'", (int(message_id),))
        con.commit()
        con.close()
    return removed


def send_session_message(
    *,
    agent_id: str,
    prompt: str,
    session_id: str = "",
    provider: str = "",
) -> dict[str, Any]:
    clean_prompt = prompt.strip()
    if not clean_prompt:
        raise ValueError("Message cannot be empty")

    con = _db()
    if session_id:
        srow = con.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not srow:
            con.close()
            raise KeyError(f"Unknown session_id: {session_id}")
        agent_id = srow["agent_id"]
    else:
        con.close()
        created = create_session(agent_id, title=clean_prompt[:60])
        session_id = created["id"]
        con = _db()

    now = _now_iso()
    srow = con.execute("SELECT title FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if srow and srow["title"].startswith("New ") and srow["title"].endswith(" Session"):
        con.execute("UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?", (clean_prompt[:60], now, session_id))
    else:
        con.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))

    with _run_lock:
        already_running = session_id in _active_sessions
        if already_running:
            cur_u = con.execute(
                "INSERT INTO messages (session_id, role, content, status, created_at) VALUES (?, 'user', ?, 'queued', ?)",
                (session_id, clean_prompt, now),
            )
            queued_uid = int(cur_u.lastrowid)
            con.commit()
            con.close()
            q_list = _session_queues.setdefault(session_id, [])
            q_list.append({"user_msg_id": queued_uid, "prompt": clean_prompt, "provider": provider})
            return {
                "ok": True,
                "queued": True,
                "queue_position": len(q_list),
                "session_id": session_id,
                "agent_id": agent_id,
                "user_message_id": queued_uid,
            }
        _active_sessions.add(session_id)
        _cancel_flags[session_id] = False

    con.execute(
        "INSERT INTO messages (session_id, role, content, status, created_at) VALUES (?, 'user', ?, 'done', ?)",
        (session_id, clean_prompt, now),
    )
    cur = con.execute(
        "INSERT INTO messages (session_id, role, content, status, created_at) VALUES (?, 'assistant', '', 'running', ?)",
        (session_id, now),
    )
    assistant_msg_id = int(cur.lastrowid)
    con.commit()
    con.close()

    threading.Thread(
        target=_execute_session_turn,
        args=(session_id, agent_id, clean_prompt, assistant_msg_id, provider),
        daemon=True,
    ).start()

    return {
        "ok": True,
        "queued": False,
        "session_id": session_id,
        "agent_id": agent_id,
        "assistant_message_id": assistant_msg_id,
    }
