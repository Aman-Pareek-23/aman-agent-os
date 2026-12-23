#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
Strictly Isolated Per-Agent Orchestrator with Pluggable AI Brain Providers.

Supported SDE-3 Brain Providers (persisted in ~/.local-agent/brain_config.json):
  - gemini     : Google Antigravity SDK (gemini-3-flash-preview -> gemini-flash-latest -> gemini-3.1-flash-lite -> FreeLLMAPI/M6 fallback)
  - freellmapi : Native Local FreeLLMAPI Gateway (:3001, stacks up to 87 free-tier cloud providers -> auto-failover to M6 Qwen4-35B-A3B)
  - claude     : Claude Code CLI (~/.local/bin/claude -p, uses Claude Pro/Max login or ANTHROPIC_API_KEY)
  - local      : 100% Local Apple M6 GPU via sde2-worker (Qwen4-35B-A3B UD-Q2_K_XL + Engram SSD + MTP, $0 forever)
  - opencode   : OpenCode CLI (~/.opencode/bin/opencode run, 75+ providers + free models)
  - codex      : OpenAI Codex CLI (codex exec, if installed)

Zero Cross-Agent Context Sharing:
  - Loads ONLY agents/<agent_id>/SKILL.md
  - Restricts workspace to the target agent's workspace (except '--agent system' self-fix mode)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import Any

HUB_DIR = Path(__file__).resolve().parent
LOCAL_AGENT_ROOT = HUB_DIR.parent
JOB_AGENT_ROOT = Path("/Users/amanpareek/Desktop/job-apply-agent")
if str(HUB_DIR) not in sys.path:
    sys.path.insert(0, str(HUB_DIR))

import registry  # noqa: E402
import specialists  # noqa: E402

GEMINI_KEY_FILE = Path.home() / ".local-agent" / "gemini_api_key"
FREELLMAPI_KEY_FILE = Path.home() / ".local-agent" / "freellmapi_unified_key"
FREELLMAPI_V1_URL = "http://127.0.0.1:3001/v1"
OMNIROUTE_KEY_FILE = Path.home() / ".local-agent" / "omniroute_api_key"
OMNIROUTE_V1_URL = "http://127.0.0.1:20128/v1"
BRAIN_CFG_FILE = Path.home() / ".local-agent" / "brain_config.json"
SDE2_WORKER = Path.home() / ".local" / "bin" / "sde2-worker"
LOCAL_CODER = HUB_DIR / "local_coder.py"
CLAUDE_BIN = Path.home() / ".local" / "bin" / "claude"
OPENCODE_BIN = Path.home() / ".opencode" / "bin" / "opencode"
COOLDOWN_FILE = Path("/tmp/aman_model_cooldown.json")

BEDROCK_KEY_FILE = Path.home() / ".local-agent" / "bedrock_api_key"
BEDROCK_MANTLE_V1_URL = "https://bedrock-mantle.us-east-1.api.aws/v1"
SUPPORTED_PROVIDERS = ("gemini", "glm5", "omniroute", "freellmapi", "claude", "local", "opencode", "codex")


def _ensure_bedrock_key_file() -> Path | None:
    if BEDROCK_KEY_FILE.is_file() and BEDROCK_KEY_FILE.read_text(encoding="utf-8").strip():
        return BEDROCK_KEY_FILE
    try:
        res = subprocess.run(["security", "find-generic-password", "-s", "bedrock-key", "-w"], capture_output=True, text=True, timeout=3)
        if res.returncode == 0 and res.stdout.strip():
            BEDROCK_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
            BEDROCK_KEY_FILE.write_text(res.stdout.strip() + "\n", encoding="utf-8")
            os.chmod(BEDROCK_KEY_FILE, 0o600)
            return BEDROCK_KEY_FILE
    except Exception:
        pass
    return None


def _freellmapi_reachable() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 3001), timeout=0.6):
            return FREELLMAPI_KEY_FILE.is_file()
    except Exception:
        return False


def _omniroute_reachable() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 20128), timeout=0.6):
            return OMNIROUTE_KEY_FILE.is_file()
    except Exception:
        return False


def _is_sensitive_private_task(prompt: str, cwd: Path) -> bool:
    """
    Privacy boundary for free-tier cloud endpoints (some `:free` tiers train on prompts).
    Keep private bank SMS, Gmail OAuth sync, passwords, and `.env` credentials strictly on 100% local M6!
    """
    p = (prompt or "").lower()
    sensitive_re = re.compile(
        r"\b(bank\s*sms|gmail\s*sync|gmail\s*oauth|credit\s*card\s*statement|password|passcode|otp|secret\s*key|\.env\b|private\s*inbox)\b",
        re.I,
    )
    return bool(sensitive_re.search(p))


def load_brain_config() -> dict[str, Any]:
    default = {"provider": "gemini", "model": ""}
    if BRAIN_CFG_FILE.is_file():
        try:
            data = json.loads(BRAIN_CFG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("provider") in SUPPORTED_PROVIDERS:
                return {**default, **data}
        except Exception:
            pass
    return default


def save_brain_config(provider: str, model: str = "") -> dict[str, Any]:
    provider = provider.strip().lower()
    aliases = {
        "ollama": "local",
        "qwen4": "local",
        "m6": "local",
        "free": "freellmapi",
        "freeapi": "freellmapi",
        "omni": "omniroute",
        "glm": "glm5",
        "glm-5": "glm5",
        "bedrock": "glm5",
    }
    provider = aliases.get(provider, provider)
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"Unsupported provider '{provider}'. Choose from: {', '.join(SUPPORTED_PROVIDERS)}")
    BRAIN_CFG_FILE.parent.mkdir(parents=True, exist_ok=True)
    cfg = {"provider": provider, "model": model.strip()}
    BRAIN_CFG_FILE.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.chmod(BRAIN_CFG_FILE, 0o600)
    return cfg


def get_provider_status() -> dict[str, Any]:
    cfg = load_brain_config()
    codex_bin = shutil.which("codex") or ""
    free_ok = _freellmapi_reachable()
    omni_ok = _omniroute_reachable()
    bkey_f = _ensure_bedrock_key_file()
    local_m = specialists.resolve_specialist_model("coding") or "qwen4-35b-a3b:q2_k_xl"
    return {
        "active_provider": cfg["provider"],
        "active_model": cfg.get("model") or "auto",
        "providers": {
            "gemini": {
                "installed": True,
                "ready": bool(_load_gemini_key()),
                "note": "gemini-3-flash-preview -> flash-latest -> FreeLLMAPI -> M6 fallback",
            },
            "glm5": {
                "installed": bkey_f is not None,
                "ready": bkey_f is not None,
                "note": "AWS Bedrock Mantle zai.glm-5 (us-east-1 /v1 -> auto-failover to M6 Qwen4)",
            },
            "omniroute": {
                "installed": OMNIROUTE_KEY_FILE.is_file(),
                "ready": omni_ok,
                "note": "OmniRoute Gateway (:20128, OAuth CLI subscriptions: Amazon Kiro, Gemini CLI, Antigravity, Copilot, Qwen -> M6 fallback)",
            },
            "freellmapi": {
                "installed": FREELLMAPI_KEY_FILE.is_file(),
                "ready": free_ok,
                "note": "Native FreeLLMAPI Gateway (:3001, stacks free API keys -> auto-failover to M6; privacy-guarded)",
            },
            "claude": {
                "installed": CLAUDE_BIN.is_file(),
                "ready": CLAUDE_BIN.is_file(),
                "note": "Claude Code CLI (run `claude login` for Claude Pro/Max or `claude-free` for FreeLLMAPI)",
            },
            "local": {
                "installed": SDE2_WORKER.is_file(),
                "ready": SDE2_WORKER.is_file(),
                "note": f"Apple M6 GPU ({local_m}, Engram SSD + MTP, $0 forever)",
            },
            "opencode": {
                "installed": OPENCODE_BIN.is_file(),
                "ready": OPENCODE_BIN.is_file(),
                "note": "OpenCode CLI (75+ providers & free models)",
            },
            "codex": {
                "installed": bool(codex_bin),
                "ready": bool(codex_bin),
                "note": "OpenAI Codex CLI (install via `npm i -g @openai/codex`)",
            },
        },
    }


def _load_cooldowns() -> dict[str, float]:
    try:
        if COOLDOWN_FILE.is_file():
            data = json.loads(COOLDOWN_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                now = time.time()
                return {k: float(v) for k, v in data.items() if float(v) > now}
    except Exception:
        pass
    return {}


def _set_cooldown(model_name: str, seconds: int) -> None:
    cd = _load_cooldowns()
    cd[model_name] = time.time() + seconds
    try:
        COOLDOWN_FILE.write_text(json.dumps(cd), encoding="utf-8")
    except Exception:
        pass


def _load_gemini_key() -> str:
    k = os.environ.get("GEMINI_API_KEY", "").strip()
    if k:
        return k
    if GEMINI_KEY_FILE.is_file():
        return GEMINI_KEY_FILE.read_text(encoding="utf-8").strip()
    return ""


def _stream_cmd(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> int:
    print(f"$ {' '.join(cmd[:5])}{' ...' if len(cmd) > 5 else ''}", flush=True)
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
    return proc.wait()


def run_isolated_sde2(agent_id: str, prompt: str, cwd: Path, skill_text: str, fast: bool = False) -> int:
    print(f"[Isolated SDE-2 | provider=local-m6 | agent={agent_id} | skill={len(skill_text)} chars]", flush=True)
    scoped_prompt = (
        f"[ISOLATED AGENT: {agent_id.upper()}]\n"
        f"{skill_text}\n\n"
        f"USER TASK:\n{prompt}"
    )
    flag = "--fast" if fast else "--coder"
    return _stream_cmd([str(SDE2_WORKER), flag, "--prompt", scoped_prompt], cwd=cwd)


def run_via_glm5(agent_id: str, prompt: str, cwd: Path, skill_text: str, model: str = "") -> int:
    print(f"[Isolated SDE-3 | provider=aws-bedrock-glm5 | agent={agent_id} | skill={len(skill_text)} chars]", flush=True)
    kf = _ensure_bedrock_key_file()
    if not kf:
        print("[SDE-3] No AWS Bedrock key found -> falling back to local M6 SDE-2 ($0)...", flush=True)
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)
    target_model = model.strip() or "zai.glm-5"
    cmd = [
        sys.executable,
        str(LOCAL_CODER),
        "--base-url", BEDROCK_MANTLE_V1_URL,
        "--api-key-file", str(kf),
        "--model", target_model,
        "--cwd", str(cwd),
        "--extra-system", skill_text,
        "--prompt", prompt,
    ]
    rc = _stream_cmd(cmd, cwd=cwd)
    if rc != 0:
        print("\n[SDE-3] AWS Bedrock GLM-5 key expired/busy -> failing over seamlessly to local M6 Qwen4-35B ($0)...", flush=True)
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)
    return 0


def run_via_freellmapi(agent_id: str, prompt: str, cwd: Path, skill_text: str, model: str = "") -> int:
    print(f"[Isolated SDE-3 | provider=freellmapi (:3001) | agent={agent_id} | skill={len(skill_text)} chars]", flush=True)
    if _is_sensitive_private_task(prompt, cwd):
        print(
            "[Privacy Guard] Private financial/credential task detected -> keeping 100% local on M6 GPU ($0, 0 external logging)!",
            flush=True,
        )
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)

    if not _freellmapi_reachable():
        print("[SDE-3] FreeLLMAPI (:3001) unreachable -> falling back to local M6 SDE-2 ($0)...", flush=True)
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)

    target_model = model.strip() or "auto"
    cmd = [
        sys.executable,
        str(LOCAL_CODER),
        "--base-url", FREELLMAPI_V1_URL,
        "--api-key-file", str(FREELLMAPI_KEY_FILE),
        "--model", target_model,
        "--cwd", str(cwd),
        "--extra-system", skill_text,
        "--prompt", prompt,
    ]
    rc = _stream_cmd(cmd, cwd=cwd)
    if rc != 0:
        print("\n[SDE-3] FreeLLMAPI exhausted/failed -> failing over seamlessly to local M6 SDE-2 ($0)...", flush=True)
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)
    return 0


def run_via_omniroute(agent_id: str, prompt: str, cwd: Path, skill_text: str, model: str = "") -> int:
    print(f"[Isolated SDE-3 | provider=omniroute (:20128) | agent={agent_id} | skill={len(skill_text)} chars]", flush=True)
    if _is_sensitive_private_task(prompt, cwd):
        print(
            "[Privacy Guard] Private financial/credential task detected -> keeping 100% local on M6 GPU ($0, 0 external logging)!",
            flush=True,
        )
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)

    if not _omniroute_reachable():
        print("[SDE-3] OmniRoute (:20128) unreachable -> falling back to FreeLLMAPI / local M6 SDE-2 ($0)...", flush=True)
        return run_via_freellmapi(agent_id, prompt, cwd, skill_text, model=model)

    target_model = model.strip() or "auto/best-coding"
    cmd = [
        sys.executable,
        str(LOCAL_CODER),
        "--base-url", OMNIROUTE_V1_URL,
        "--api-key-file", str(OMNIROUTE_KEY_FILE),
        "--model", target_model,
        "--cwd", str(cwd),
        "--extra-system", skill_text,
        "--prompt", prompt,
    ]
    rc = _stream_cmd(cmd, cwd=cwd)
    if rc != 0:
        print("\n[SDE-3] OmniRoute providers busy/exhausted -> failing over seamlessly to local M6 SDE-2 ($0)...", flush=True)
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)
    return 0


def run_via_claude(agent_id: str, prompt: str, cwd: Path, skill_text: str, extra_dirs: list[Path], model: str = "") -> int:
    print(f"[Isolated SDE-3 | provider=claude-code | agent={agent_id} | skill={len(skill_text)} chars]", flush=True)
    if not CLAUDE_BIN.is_file():
        print("[SDE-3] Claude Code CLI not installed -> falling back to local M6 SDE-2...", flush=True)
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)

    env = dict(os.environ)
    for k in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN"):
        env.pop(k, None)
    env["PATH"] = f"{Path.home() / '.local' / 'bin'}:{Path.home() / '.local' / 'node' / 'bin'}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"

    cmd = [
        str(CLAUDE_BIN),
        "-p", prompt,
        "--dangerously-skip-permissions",
        "--append-system-prompt", skill_text,
    ]
    if model:
        cmd.extend(["--model", model])
    for d in extra_dirs:
        if d.is_dir():
            cmd.extend(["--add-dir", str(d)])
    rc = _stream_cmd(cmd, cwd=cwd, env=env)
    if rc != 0:
        print("\n[SDE-3] Claude Code exited non-zero (run `claude login` in Terminal if not signed in). Falling back to local M6 SDE-2...", flush=True)
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)
    return rc


def run_via_opencode(agent_id: str, prompt: str, cwd: Path, skill_text: str, model: str = "") -> int:
    print(f"[Isolated SDE-3 | provider=opencode | agent={agent_id} | skill={len(skill_text)} chars]", flush=True)
    if not OPENCODE_BIN.is_file():
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)
    full_prompt = f"[ISOLATED AGENT: {agent_id.upper()}]\n{skill_text}\n\nUSER TASK:\n{prompt}"
    cmd = [str(OPENCODE_BIN), "run", full_prompt]
    if model:
        cmd.extend(["--model", model])
    return _stream_cmd(cmd, cwd=cwd)


def run_via_codex(agent_id: str, prompt: str, cwd: Path, skill_text: str, model: str = "") -> int:
    print(f"[Isolated SDE-3 | provider=codex | agent={agent_id} | skill={len(skill_text)} chars]", flush=True)
    codex_bin = shutil.which("codex")
    if not codex_bin:
        print("[SDE-3] Codex CLI not installed (`npm i -g @openai/codex`) -> falling back to local M6 SDE-2...", flush=True)
        return run_isolated_sde2(agent_id, prompt, cwd, skill_text, fast=False)
    full_prompt = f"[ISOLATED AGENT: {agent_id.upper()}]\n{skill_text}\n\nUSER TASK:\n{prompt}"
    cmd = [codex_bin, "exec", "--full-auto", full_prompt]
    if model:
        cmd.extend(["-m", model])
    return _stream_cmd(cmd, cwd=cwd)


async def run_via_gemini(
    agent_id: str,
    prompt: str,
    cwd: Path,
    skill_text: str,
    skills_dir: Path | None,
    extra_dirs: list[Path],
    model_override: str = "",
) -> int:
    print(f"[Isolated SDE-3 | provider=gemini | agent={agent_id} | skill={len(skill_text)} chars | 0 cross-agent context]", flush=True)
    api_key = _load_gemini_key()
    if not api_key:
        print("[SDE-3] No GEMINI_API_KEY found -> routing smoothly to FreeLLMAPI / local M6 SDE-2 ($0)...", flush=True)
        return run_via_freellmapi(agent_id, prompt, cwd, skill_text)

    try:
        from google.antigravity import Agent, CapabilitiesConfig, LocalAgentConfig
        from google.antigravity.hooks import policy
    except Exception as exc:
        print(f"[SDE-3] SDK unavailable ({exc}) -> falling back to FreeLLMAPI / SDE-2...", flush=True)
        return run_via_freellmapi(agent_id, prompt, cwd, skill_text)

    os.chdir(str(cwd))
    env_m = (model_override or os.environ.get("AMAN_SDE3_MODEL", "")).strip()
    candidate_models = [m for m in (env_m, "gemini-3-flash-preview", "gemini-flash-latest", "gemini-3.1-flash-lite") if m]
    skills_paths = [str(skills_dir)] if (skills_dir and skills_dir.is_dir()) else None
    workspaces = list(dict.fromkeys([str(cwd), *[str(d) for d in extra_dirs if d.is_dir()]]))

    safe_policies = [
        policy.allow_all(),
        policy.deny(
            "run_command",
            when=lambda args: any(bad in str(args) for bad in ("rm -rf /", "rm -rf ~", "mkfs.", ":(){ :|:& };:")),
            reason="Blocked destructive root/home command",
        ),
    ]

    cooldowns = _load_cooldowns()
    for model_name in dict.fromkeys(candidate_models):
        if model_name in cooldowns:
            rem = int(cooldowns[model_name] - time.time())
            print(f"[SDE-3] Skipping {model_name} (quota cooldown {rem}s remaining)...", flush=True)
            continue
        try:
            print(f"[SDE-3] Leasing isolated '{agent_id}' agent (model={model_name})...", flush=True)
            config = LocalAgentConfig(
                system_instructions=skill_text,
                capabilities=CapabilitiesConfig(),
                policies=safe_policies,
                workspaces=workspaces,
                skills_paths=skills_paths,
                app_data_dir=str(Path.home() / ".gemini" / "antigravity"),
                api_key=api_key,
                model=model_name,
            )
            async with Agent(config) as agent:
                resp = await agent.chat(prompt)

                async def _pump_tools() -> None:
                    if hasattr(resp, "tool_calls"):
                        try:
                            async for call in resp.tool_calls:
                                print(f"\n[SDE-3 Tool] {getattr(call, 'name', call)} {str(getattr(call, 'args', ''))[:160]}", flush=True)
                        except Exception:
                            pass

                tt = asyncio.create_task(_pump_tools())
                got = False
                async for tok in resp:
                    got = True
                    sys.stdout.write(str(tok))
                    sys.stdout.flush()
                print("", flush=True)
                try:
                    await asyncio.wait_for(tt, timeout=2.0)
                except Exception:
                    tt.cancel()
                if got:
                    return 0
        except Exception as exc:
            err_s = str(exc)
            if "PerDay" in err_s or "per day" in err_s.lower():
                _set_cooldown(model_name, 6 * 3600)
            elif "429" in err_s or "RESOURCE_EXHAUSTED" in err_s:
                _set_cooldown(model_name, 60)
            print(f"\n[SDE-3] {model_name} busy/error ({err_s[:130]}), trying next...", flush=True)

    print("[SDE-3] Direct Gemini quota busy -> failing over to FreeLLMAPI (:3001) -> M6 SDE-2 ($0)...", flush=True)
    return run_via_freellmapi(agent_id, prompt, cwd, skill_text)


def main() -> None:
    parser = argparse.ArgumentParser(description="Isolated Per-Agent Multi-Provider Orchestrator")
    parser.add_argument("--agent", required=True, help="Agent ID (jobs, video, appdev, social, imaging, system)")
    parser.add_argument("--tier", default="sde3", choices=["sde3", "sde2", "sde2-fast"])
    parser.add_argument("--provider", default="", help="Override brain provider (gemini, freellmapi, claude, local, opencode, codex)")
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--cwd", default="", help="Optional override workspace directory")
    args = parser.parse_args()

    extra_dirs: list[Path] = []
    skills_dir: Path | None = None

    if args.agent == "system":
        sys_skill = LOCAL_AGENT_ROOT / "agents" / "system" / "SKILL.md"
        skill_text = sys_skill.read_text(encoding="utf-8") if sys_skill.is_file() else "You are AmanAgent OS self-fix engineer."
        cwd = Path(args.cwd).expanduser().resolve() if args.cwd else LOCAL_AGENT_ROOT
        extra_dirs = [LOCAL_AGENT_ROOT, JOB_AGENT_ROOT]
    else:
        meta = registry.get_agent(args.agent)
        if not meta:
            print(f"ERROR: Unknown agent '{args.agent}'", file=sys.stderr)
            sys.exit(2)
        skill_text = registry.load_isolated_skill(args.agent)
        cwd = Path(args.cwd).expanduser().resolve() if args.cwd else Path(meta["workspace"]).resolve()
        skills_dir = Path(meta["skills_dir"]) / "skills" if meta.get("skills_dir") else None

    if args.tier == "sde2-fast":
        sys.exit(run_isolated_sde2(args.agent, args.prompt, cwd, skill_text, fast=True))
    if args.tier == "sde2":
        sys.exit(run_isolated_sde2(args.agent, args.prompt, cwd, skill_text, fast=False))

    bcfg = load_brain_config()
    provider = (args.provider or bcfg["provider"] or "gemini").strip().lower()
    model = bcfg.get("model", "")

    if provider in ("glm5", "glm", "glm-5", "bedrock"):
        rc = run_via_glm5(args.agent, args.prompt, cwd, skill_text, model=model)
    elif provider in ("omniroute", "omni"):
        rc = run_via_omniroute(args.agent, args.prompt, cwd, skill_text, model=model)
    elif provider in ("freellmapi", "free", "freeapi"):
        rc = run_via_freellmapi(args.agent, args.prompt, cwd, skill_text, model=model)
    elif provider == "claude":
        rc = run_via_claude(args.agent, args.prompt, cwd, skill_text, extra_dirs, model=model)
    elif provider == "local":
        rc = run_isolated_sde2(args.agent, args.prompt, cwd, skill_text, fast=False)
    elif provider == "opencode":
        rc = run_via_opencode(args.agent, args.prompt, cwd, skill_text, model=model)
    elif provider == "codex":
        rc = run_via_codex(args.agent, args.prompt, cwd, skill_text, model=model)
    else:
        rc = asyncio.run(run_via_gemini(args.agent, args.prompt, cwd, skill_text, skills_dir, extra_dirs, model_override=model))
    sys.exit(rc)


if __name__ == "__main__":
    main()
