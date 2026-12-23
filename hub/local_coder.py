#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
AmanAgent OS — Purpose-Built Lean SDE-2 / FreeLLMAPI Coding & Tool Engine (`local_coder.py`).

Supports 3 Backends with the same razor-sharp ~400-token system prompt + SDE-1 self-healing loop:
  1. `qwen4-35b-a3b:q2_k_xl` (`llama-server` Metal + Engram on NVMe SSD + MTP, `http://127.0.0.1:8090/v1`)
  2. `FreeLLMAPI` Unified Cloud Free-Tier Router (`http://127.0.0.1:3001/v1`, uses 35x fewer tokens than `claude -p`)
  3. Native Ollama `/api/chat` (`qwen3:14b-32k`, `qwen3.5:9b-32k`, `gemma4:12b-mlx`)
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any

HUB_DIR = Path(__file__).resolve().parent
if str(HUB_DIR) not in sys.path:
    sys.path.insert(0, str(HUB_DIR))

import specialists  # noqa: E402

OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"

TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in a directory relative to workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "directory": {"type": "string", "description": "Relative directory path (default '.')"},
                    "pattern": {"type": "string", "description": "Optional glob filter like '*.py'"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text file from workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or absolute file path"},
                    "start_line": {"type": "integer", "description": "1-based start line (default 1)"},
                    "end_line": {"type": "integer", "description": "1-based end line (default 250)"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file with contents (parent folders created automatically). For files over ~180 lines, write the first ~180 lines here and append the rest with append_file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or absolute file path"},
                    "content": {"type": "string", "description": "File content to write"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_file",
            "description": "Append additional lines/content to the end of an existing file (use for writing large files cleanly in <180-line chunks without hitting JSON output limits).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or absolute file path"},
                    "content": {"type": "string", "description": "Content chunk to append"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace an exact substring in an existing file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string", "description": "Exact existing text to replace"},
                    "new_text": {"type": "string", "description": "New replacement text"},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_bash",
            "description": "Execute a shell command in the workspace (e.g. pytest, tsc, git status).",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command string to execute"},
                },
                "required": ["command"],
            },
        },
    },
]

SYSTEM_PROMPT = (
    "You are Aman's Software & Automation Engineer. "
    "Solve the task directly by calling tools (`list_files`, `read_file`, `write_file`, `append_file`, `edit_file`, `run_bash`). "
    "Rules:\n"
    "1. NEVER just print code in chat when modifying files — you MUST call `write_file`, `append_file`, or `edit_file` to save changes on disk.\n"
    "2. Keep every single `write_file` / `edit_file` call under ~180 lines so tool-call JSON is never truncated; for larger files, write the first ~180 lines with `write_file` and append remaining sections with `append_file`.\n"
    "3. Write clean, production-grade code with proper type hints and edge-case validation.\n"
    "4. Before finishing coding changes, run tests/verification via `run_bash` and fix any errors until exit code is 0.\n"
    "5. Once verified (or once informational query is answered), reply with a concise summary."
)


def _resolve_path(cwd: Path, raw_path: str) -> Path:
    p = Path(raw_path).expanduser()
    return p.resolve() if p.is_absolute() else (cwd / p).resolve()


def _exec_bash(cwd: Path, command: str, timeout: int = 90) -> tuple[int, str]:
    bad_patterns = ("rm -rf /", "rm -rf ~", "mkfs.", ":(){ :|:& };:")
    if any(b in command for b in bad_patterns):
        return 126, "ERROR: Blocked destructive root/home command."
    env = dict(os.environ)
    local_venv = cwd / ".venv" / "bin"
    fallback_venv = Path("/Users/amanpareek/Desktop/local-agent/.venv/bin")
    venv_prefix = f"{local_venv}:" if local_venv.is_dir() else ""
    env["PATH"] = f"{venv_prefix}{Path.home() / '.local' / 'bin'}:{Path.home() / '.local' / 'node' / 'bin'}:{fallback_venv}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"
    try:
        res = subprocess.run(
            ["/bin/zsh", "-lc", command],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = ((res.stdout or "") + ("\n" + res.stderr if res.stderr else "")).strip()
        return res.returncode, (out[-3500:] if len(out) > 3500 else out) or "(no output)"
    except subprocess.TimeoutExpired:
        return 124, f"Command timed out after {timeout}s"


def _dispatch_tool(cwd: Path, name: str, args: dict[str, Any]) -> str:
    try:
        if name == "list_files":
            d = _resolve_path(cwd, str(args.get("directory") or "."))
            pat = str(args.get("pattern") or "*")
            if not d.is_dir():
                return f"ERROR: Directory not found: {d}"
            ignore = {".git", "node_modules", ".venv", "__pycache__", ".expo", "dist"}
            items: list[str] = []
            for root, dirs, files in os.walk(d):
                dirs[:] = [x for x in dirs if x not in ignore]
                for f in sorted(files):
                    if fnmatch.fnmatch(f, pat):
                        rel = os.path.relpath(os.path.join(root, f), cwd)
                        items.append(rel)
                        if len(items) >= 120:
                            break
                if len(items) >= 120:
                    break
            return "\n".join(items) if items else "(empty)"

        if name == "read_file":
            fp = _resolve_path(cwd, str(args["path"]))
            if not fp.is_file():
                return f"ERROR: File not found: {fp}"
            lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
            s = max(1, int(args.get("start_line") or 1))
            e = min(len(lines), int(args.get("end_line") or (s + 249)))
            numbered = [f"{i}: {lines[i - 1]}" for i in range(s, e + 1)]
            return f"File: {fp} (lines {s}-{e} of {len(lines)})\n" + "\n".join(numbered)

        if name == "write_file":
            fp = _resolve_path(cwd, str(args["path"]))
            content = str(args["content"])
            prev_content = fp.read_text(encoding="utf-8", errors="replace") if fp.is_file() else None
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(content, encoding="utf-8")
            if fp.suffix == ".py":
                chk = subprocess.run([sys.executable, "-m", "py_compile", str(fp)], capture_output=True, text=True)
                if chk.returncode != 0:
                    if prev_content is not None:
                        fp.write_text(prev_content, encoding="utf-8")
                    else:
                        fp.unlink(missing_ok=True)
                    return f"ERROR: Python SyntaxError in {fp} (write rolled back so server never crashes!):\n{chk.stderr}"
            return f"OK: Wrote {len(content)} chars ({len(content.splitlines())} lines) to {fp}"

        if name == "append_file":
            fp = _resolve_path(cwd, str(args["path"]))
            chunk = str(args["content"])
            fp.parent.mkdir(parents=True, exist_ok=True)
            prev = fp.read_text(encoding="utf-8", errors="replace") if fp.is_file() else ""
            fp.write_text(prev + chunk, encoding="utf-8")
            return f"OK: Appended {len(chunk)} chars to {fp} (total {len(prev) + len(chunk)} chars)"

        if name == "edit_file":
            fp = _resolve_path(cwd, str(args["path"]))
            if not fp.is_file():
                return f"ERROR: File not found: {fp}"
            old_t = str(args["old_text"])
            new_t = str(args["new_text"])
            cur = fp.read_text(encoding="utf-8")
            if old_t not in cur:
                return f"ERROR: old_text not found in {fp}. Call read_file first to check exact text."
            fp.write_text(cur.replace(old_t, new_t, 1), encoding="utf-8")
            if fp.suffix == ".py":
                chk = subprocess.run([sys.executable, "-m", "py_compile", str(fp)], capture_output=True, text=True)
                if chk.returncode != 0:
                    fp.write_text(cur, encoding="utf-8")
                    return f"ERROR: Python SyntaxError in {fp} (edit rolled back so server never crashes!):\n{chk.stderr}"
            return f"OK: Edited {fp}"

        if name == "run_bash":
            cmd = str(args["command"])
            rc, out = _exec_bash(cwd, cmd)
            return f"exit_code={rc}\n{out}"

        return f"ERROR: Unknown tool '{name}'"
    except Exception as exc:
        return f"ERROR executing {name}: {exc}"


def _ollama_chat(model: str, messages: list[dict[str, Any]], num_ctx: int = 16384) -> tuple[dict[str, Any], str]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "tools": TOOLS_SCHEMA,
        "stream": False,
        "think": False,
        "keep_alive": "5m",
        "options": {
            "num_ctx": num_ctx,
            "temperature": 0.1,
        },
    }
    req = urllib.request.Request(
        OLLAMA_CHAT_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=300.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data.get("message") or {}, model


def estimate_tokens(messages: list[dict[str, Any]]) -> int:
    """Fast conservative token estimate (~3.4 chars/token including JSON tool call payloads)."""
    total_chars = 0
    for m in messages:
        total_chars += len(str(m.get("content") or ""))
        tcs = m.get("tool_calls") or []
        if tcs:
            total_chars += len(json.dumps(tcs))
    return max(1, int(total_chars / 3.4))


def _build_structured_digest(slice_msgs: list[dict[str, Any]]) -> str:
    """Deterministic fallback summary preserving every touched file, command result, and user request."""
    user_goals: list[str] = []
    files_touched: list[str] = []
    cmds_run: list[str] = []
    notes: list[str] = []
    for m in slice_msgs:
        role = m.get("role", "")
        content = str(m.get("content") or "").strip()
        if role == "user" and not content.startswith("[ROLLING CONTEXT SUMMARY]"):
            user_goals.append(content[:280])
        elif role == "assistant":
            for tc in (m.get("tool_calls") or []):
                fn = tc.get("function") or {}
                name = fn.get("name", "")
                raw_a = fn.get("arguments") or "{}"
                try:
                    ad = json.loads(raw_a) if isinstance(raw_a, str) else raw_a
                except Exception:
                    ad = {}
                if isinstance(ad, dict):
                    if name in ("write_file", "append_file", "edit_file", "read_file") and ad.get("path"):
                        entry = f"{name}:{ad['path']}"
                        if entry not in files_touched:
                            files_touched.append(entry)
                    elif name == "run_bash" and ad.get("command"):
                        cmds_run.append(str(ad["command"])[:110])
            if content:
                notes.append(content[:240])
        elif role == "tool" and ("ERROR" in content[:60] or "exit_code=1" in content[:30]):
            notes.append(f"Tool error observed: {content[:180]}")

    parts = []
    if user_goals:
        parts.append("Earlier user instructions: " + " | ".join(user_goals[-4:]))
    if files_touched:
        parts.append("Files read/modified: " + ", ".join(files_touched[-20:]))
    if cmds_run:
        parts.append("Commands executed: " + " ; ".join(cmds_run[-10:]))
    if notes:
        parts.append("Key findings/progress: " + " | ".join(notes[-5:]))
    return "\n".join(f"- {p}" for p in parts) or "- Earlier exploration steps completed."


def summarize_messages_rolling(
    messages: list[dict[str, Any]],
    *,
    base_url: str = "",
    model: str = "",
    api_key: str = "",
    token_budget: int = 12500,
    force: bool = False,
) -> list[dict[str, Any]]:
    """
    Universal Rolling Context Summarizer across ALL models (Qwen4 M6, Qwen3.8, OmniRoute, FreeLLMAPI, GLM-5, Ollama).
    Whenever `messages` exceeds `token_budget` (or >20 messages, or `force=True`), summarizes older turns
    into a compact `[ROLLING CONTEXT SUMMARY]` checkpoint while keeping `messages[0]` (system) + the latest
    6-8 messages intact without breaking `assistant(tool_calls)` -> `tool` message pairs!
    """
    est = estimate_tokens(messages)
    if not force and est <= token_budget and len(messages) <= 20:
        return messages
    if len(messages) <= 6:
        return messages

    # Keep system message (index 0) and find a clean split point for the recent tail (last ~6 messages)
    # Never start the tail on a 'tool' message (must start on 'user' or 'assistant' without orphaned tool results)
    tail_idx = max(2, len(messages) - 6)
    while tail_idx < len(messages) - 2 and messages[tail_idx].get("role") == "tool":
        tail_idx += 1
    if tail_idx <= 1:
        return messages

    middle = messages[1:tail_idx]
    tail = messages[tail_idx:]

    # Trim individual bulky tool outputs in tail if needed (>2800 chars)
    clean_tail: list[dict[str, Any]] = []
    for tm in tail:
        if tm.get("role") == "tool":
            c = str(tm.get("content") or "")
            if len(c) > 2800:
                tm = {**tm, "content": c[:2600] + f"\n...[trimmed {len(c) - 2600} chars]"}
        clean_tail.append(tm)

    digest = _build_structured_digest(middle)

    # Attempt fast LLM-authored abstractive summary (no tools schema -> small & fast) on the active provider
    llm_summary = ""
    if base_url:
        try:
            transcript_lines = []
            for m in middle[-24:]:
                r = m.get("role", "")
                c = str(m.get("content") or "")[:500]
                tcs = [((tc.get("function") or {}).get("name", "")) for tc in (m.get("tool_calls") or [])]
                tc_s = f" [tools: {','.join(tcs)}]" if tcs else ""
                transcript_lines.append(f"{r.upper()}{tc_s}: {c}")
            sum_prompt = (
                "Summarize the following earlier agent work into <=10 concise bullet points. "
                "Preserve exact file paths modified, commands tested, errors resolved, and the active user objective:\n\n"
                + "\n".join(transcript_lines)[-7500:]
            )
            url = base_url.rstrip("/") + "/chat/completions"
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            sum_payload = {
                "model": model or "auto",
                "messages": [
                    {"role": "system", "content": "You are a precise technical context compactor. Output concise bullet points only."},
                    {"role": "user", "content": sum_prompt},
                ],
                "temperature": 0.1,
                "max_tokens": 550,
            }
            req = urllib.request.Request(url, data=json.dumps(sum_payload).encode("utf-8"), headers=headers, method="POST")
            if "127.0.0.1:8090" in url or "localhost:8090" in url:
                with specialists.m6_gpu_lock():
                    specialists.ensure_qwen4_server()
                    with urllib.request.urlopen(req, timeout=35.0) as resp:
                        sdata = json.loads(resp.read().decode("utf-8"))
            else:
                with urllib.request.urlopen(req, timeout=22.0) as resp:
                    sdata = json.loads(resp.read().decode("utf-8"))
            llm_summary = (((sdata.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        except Exception:
            llm_summary = ""

    combined_summary = (
        "[ROLLING CONTEXT SUMMARY — Earlier turns compacted automatically to prevent token overflow]\n"
        + (f"{llm_summary}\n" if llm_summary else "")
        + f"Structured Ledger:\n{digest}"
    )
    compacted = [messages[0], {"role": "user", "content": combined_summary}, *clean_tail]
    new_est = estimate_tokens(compacted)
    print(f"  [Context Summarizer] Compacted {len(messages)} -> {len(compacted)} msgs (~{est} -> ~{new_est} tokens)", flush=True)
    return compacted


def _openai_chat(
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    api_key: str = "",
) -> tuple[dict[str, Any], str]:
    url = base_url.rstrip("/") + "/chat/completions"
    is_local_m6 = "127.0.0.1:8090" in url or "localhost:8090" in url or "127.0.0.1:8091" in url
    # Auto-summarize before sending if context grew large!
    work_messages = summarize_messages_rolling(
        messages,
        base_url=base_url,
        model=model,
        api_key=api_key,
        token_budget=14000 if is_local_m6 else 12000,
    )
    payload: dict[str, Any] = {
        "model": model,
        "messages": work_messages,
        "tools": TOOLS_SCHEMA,
        "temperature": 0.2,
        "max_tokens": 16384 if is_local_m6 else 4096,
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    def _do_post(cur_payload: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(cur_payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=300.0) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _is_recoverable_parse_or_ctx_err(code: int, body_txt: str) -> bool:
        low_b = body_txt.lower()
        return code in (400, 422, 500) and any(
            k in low_b
            for k in (
                "parse tool call",
                "parse_error",
                "tool_use_failed",
                "invalid json",
                "missing closing quote",
                "exceed_context_size",
                "exceeds the available context",
                "context_length_exceeded",
                "maximum context length",
            )
        )

    def _build_recovery_payload(err_body: str, attempt: int) -> dict[str, Any]:
        shrunk = summarize_messages_rolling(
            work_messages,
            base_url="",  # instant deterministic compaction during error recovery
            model=model,
            token_budget=6000,
            force=True,
        )
        hint = (
            "[SYSTEM AUTO-RECOVERY] Your previous tool-call JSON failed to parse or hit token limits "
            f"(attempt {attempt}/2). DO NOT send huge >150-line strings in a single tool call: "
            "write the first <=150 lines with `write_file`, then append remaining sections with `append_file`, "
            "and ensure all quotes/newlines in JSON arguments are valid."
        )
        return {**payload, "messages": [*shrunk, {"role": "user", "content": hint}]}

    if is_local_m6:
        import specialists as _sp
        with _sp.m6_gpu_lock():
            if "8091" in url:
                _sp.ensure_qwen38_server()
            else:
                _sp.ensure_qwen4_server()
            try:
                data = _do_post(payload)
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")[:650]
                if _is_recoverable_parse_or_ctx_err(exc.code, err_body):
                    try:
                        data = _do_post(_build_recovery_payload(err_body, 1))
                    except urllib.error.HTTPError as exc2:
                        err_body2 = exc2.read().decode("utf-8", errors="replace")[:650]
                        if _is_recoverable_parse_or_ctx_err(exc2.code, err_body2):
                            # Final fallback: answer without tools for 1 turn or emit ultra-small step
                            data = _do_post(_build_recovery_payload(err_body2, 2))
                        else:
                            raise RuntimeError(f"HTTP {exc2.code} from {url}: {err_body2}") from exc2
                else:
                    raise RuntimeError(f"HTTP {exc.code} from {url}: {err_body}") from exc
            except urllib.error.URLError:
                if "8091" in url:
                    _sp.ensure_qwen38_server()
                else:
                    _sp.ensure_qwen4_server()
                data = _do_post(payload)
    else:
        try:
            data = _do_post(payload)
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:600]
            if _is_recoverable_parse_or_ctx_err(exc.code, err_body):
                data = _do_post(_build_recovery_payload(err_body, 1))
            else:
                raise RuntimeError(f"HTTP {exc.code} from {url}: {err_body}") from exc

    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"Empty choices from {url}: {str(data)[:300]}")
    msg = choices[0].get("message") or {}
    content_txt = str(msg.get("content") or "")
    if "################" in content_txt and content_txt.count("#") > max(120, len(content_txt) // 2):
        raise RuntimeError(f"Upstream free model returned degenerate '#' repetition loop from {url}")
    routed_model = str(data.get("model") or model)
    return msg, routed_model


def run_coding_task(
    *,
    model: str,
    cwd: Path,
    prompt: str,
    verify_cmd: str = "",
    max_turns: int = 16,
    base_url: str = "",
    api_key: str = "",
    extra_system: str = "",
) -> int:
    use_openai = bool(base_url) or model == specialists.QWEN4_ALIAS or model.startswith("qwen4")

    if not base_url and (model == specialists.QWEN4_ALIAS or model.startswith("qwen4")):
        evicted = specialists.unload_ollama_models(except_model=specialists.QWEN4_ALIAS)
        if evicted:
            print(f"[Hot-Swap] Evicted resident models from 24GB RAM: {', '.join(evicted)}", flush=True)
        print(f"[Hot-Swap] Warming Qwen4-35B-A3B (UD-Q2_K_XL + Engram SSD offload + MTP) on Metal...", flush=True)
        base_url = specialists.ensure_qwen4_server(with_vision=False)
        use_openai = True
    elif not use_openai:
        evicted = specialists.unload_ollama_models(except_model=model)
        if evicted:
            print(f"[Hot-Swap] Evicted resident models from 24GB RAM: {', '.join(evicted)}", flush=True)

    t0 = time.time()
    tier_tag = "FreeLLMAPI Router" if "3001" in base_url else ("Qwen4-35B-A3B Metal+Engram" if "8090" in base_url else "Lean Local Coder")
    print(f"=== [{tier_tag}] model={model} | cwd={cwd} ===", flush=True)

    sys_content = SYSTEM_PROMPT + (f"\n\nDOMAIN SKILL:\n{extra_system}" if extra_system else "")
    user_content = prompt
    if verify_cmd:
        user_content += f"\n\nMANDATORY VERIFICATION COMMAND:\n`{verify_cmd}`"

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_content},
        {"role": "user", "content": user_content},
    ]

    verify_retries = 0
    wrote_anything = False

    for turn in range(1, max_turns + 1):
        messages = summarize_messages_rolling(
            messages,
            base_url=base_url if use_openai else "",
            model=model,
            api_key=api_key,
            token_budget=13500,
        )
        if use_openai:
            msg, actual_model = _openai_chat(base_url, model, messages, api_key=api_key)
            if "8090" in base_url:
                specialists.touch_qwen4_activity()
        else:
            msg, actual_model = _ollama_chat(model, messages)

        tool_calls = msg.get("tool_calls") or []
        content = (msg.get("content") or "").strip()

        # Strip Google-only `thought_signature` when routing through multi-provider gateways (:3001 / :8090)
        # so cross-provider failover (e.g. Gemini -> Nvidia/Groq/Qwen) never gets rejected with 400!
        if "3001" in base_url or "8090" in base_url or "bedrock-mantle" in base_url:
            clean_msg: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
            if tool_calls:
                clean_msg["tool_calls"] = [
                    {
                        "id": tc.get("id") or f"call_{turn}_{i}",
                        "type": "function",
                        "function": {
                            "name": (tc.get("function") or {}).get("name", ""),
                            "arguments": (tc.get("function") or {}).get("arguments", "{}"),
                        },
                    }
                    for i, tc in enumerate(tool_calls)
                ]
            messages.append(clean_msg)
        else:
            messages.append(msg)

        if tool_calls:
            for idx, tc in enumerate(tool_calls):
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
                short_arg = raw_args.get("path") or raw_args.get("command") or raw_args.get("directory") or ""
                model_badge = f" [{actual_model}]" if actual_model != model else ""
                print(f"  [Turn {turn}{model_badge} Tool] {t_name}({str(short_arg)[:80]})", flush=True)
                if t_name in ("write_file", "edit_file"):
                    wrote_anything = True
                result = _dispatch_tool(cwd, t_name, raw_args)
                if use_openai:
                    messages.append({"role": "tool", "tool_call_id": tc_id, "name": t_name, "content": result})
                else:
                    messages.append({"role": "tool", "content": result})
            continue

        # Model stopped calling tools — enforce SDE-1 verification gate if configured!
        if verify_cmd:
            print(f"  [SDE-1 Gate] Running: {verify_cmd}", flush=True)
            rc, v_out = _exec_bash(cwd, verify_cmd, timeout=120)
            if rc == 0:
                dur = round(time.time() - t0, 1)
                if content:
                    print(content, flush=True)
                print(f"VERIFY_STATUS=PASS ({dur}s, model={actual_model})", flush=True)
                return 0
            verify_retries += 1
            print(f"  [SDE-1 FAIL #{verify_retries}] {v_out[:240]}", flush=True)
            if verify_retries >= 3:
                print("VERIFY_STATUS=FAIL (max retries reached)", flush=True)
                return 1
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Verification failed (`{verify_cmd}`, exit {rc}):\n```\n{v_out}\n```\n"
                        "Fix the files using `write_file` or `edit_file` and re-run verification."
                    ),
                }
            )
            continue

        if (
            not wrote_anything
            and turn == 1
            and any(w in prompt.lower() for w in ("create ", "write ", "implement ", "build ", "fix ", "edit "))
            and ("def " in content or "function " in content or "export " in content)
        ):
            messages.append(
                {
                    "role": "user",
                    "content": "You printed code in text instead of calling `write_file`. Call `write_file` now to save the file(s) to disk.",
                }
            )
            continue

        dur = round(time.time() - t0, 1)
        if content:
            print(content, flush=True)
        print(f"=== [Done in {dur}s via {actual_model}] ===", flush=True)
        return 0

    if verify_cmd:
        rc, v_out = _exec_bash(cwd, verify_cmd, timeout=120)
        if rc == 0:
            print("VERIFY_STATUS=PASS", flush=True)
            return 0
        print(f"VERIFY_STATUS=FAIL\n{v_out}", flush=True)
        return 1
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Lean Apple M6 / FreeLLMAPI Coding & Tool Engine")
    p.add_argument("--model", default="")
    p.add_argument("--cwd", default=str(Path.cwd()))
    p.add_argument("--prompt", required=True)
    p.add_argument("--verify", default="")
    p.add_argument("--max-turns", type=int, default=60)
    p.add_argument("--base-url", default="", help="Optional OpenAI-compatible /v1 base URL (e.g. FreeLLMAPI or llama-server)")
    p.add_argument("--api-key-file", default="", help="Path to file containing API key (avoids ps aux leak)")
    p.add_argument("--extra-system", default="", help="Optional isolated agent SKILL.md instructions")
    args = p.parse_args()

    api_key = ""
    if args.api_key_file:
        kf = Path(args.api_key_file).expanduser()
        if kf.is_file():
            api_key = kf.read_text(encoding="utf-8").strip()

    model = args.model.strip()
    if not model:
        model = "auto" if args.base_url else specialists.resolve_specialist_model("coding")
    if not model:
        print("ERROR: No coding model resolved.", file=sys.stderr)
        return 1

    try:
        return run_coding_task(
            model=model,
            cwd=Path(args.cwd).expanduser().resolve(),
            prompt=args.prompt,
            verify_cmd=args.verify,
            max_turns=args.max_turns,
            base_url=args.base_url.strip(),
            api_key=api_key,
            extra_system=args.extra_system,
        )
    except Exception as exc:
        print(f"[Provider Notice] {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
