#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
AmanAgent OS — 24 GB Unified-Memory Specialist Hot-Swap Router.

Core Principle (1 Specialist in RAM at a Time):
  On a 24 GB Apple M6 Mac, loading Coding + Vision + Image-Gen + Writing models simultaneously
  would crash or swap-thrash. Instead, before ANY specialist runs:
    1. All OTHER resident local engines (`llama-server` Qwen4-35B-A3B on :8090 AND resident
       Ollama models on :11434) are evicted immediately so unified GPU memory drops to ~0 GB.
    2. Only the exact task-trained specialist model/engine loads into M6 GPU alongside its
       isolated domain SKILL.md / system prompt:
         - `coding`     -> `qwen4-35b-a3b:q2_k_xl` (`llama-server` Metal + Engram on NVMe SSD + MTP, ~15.5 GB RAM)
         - `vision`     -> `qwen3-vl:8b` (5.4 GB) or `qwen4-35b-a3b:q2_k_xl+mmproj`
         - `imaging`    -> `mflux:z-image-turbo-4bit` / `mflux:flux2-klein-4bit` (Apple MLX)
         - `image_edit` -> `mflux:flux2-klein-edit-4bit` (Apple MLX)
         - `writing`    -> `gemma4:12b-mlx` (Apple MLX via Ollama, 8.0 GB)
         - `video_edit` -> `mlx-whisper+hyperframes+ffmpeg`
         - `fast`       -> `qwen4-35b-a3b:q2_k_xl` (if already warm in RAM!) else `qwen3.5:9b-32k`
    3. Idle 5-minute watchdog automatically unloads `llama-server` (`Qwen4-35B-A3B`) back to 0 MB
       when inactive, matching Ollama's `keep_alive` discipline.
"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from typing import Any

OLLAMA_BASE = "http://127.0.0.1:11434"
QWEN4_PORT = 8090
QWEN4_BASE = f"http://127.0.0.1:{QWEN4_PORT}"
QWEN4_ALIAS = "qwen4-35b-a3b:q2_k_xl"
QWEN4_DIR = Path.home() / ".local-agent" / "models" / "qwen4-35b-a3b-gguf"
QWEN4_PART1 = QWEN4_DIR / "UD-Q2_K_XL" / "Qwen4-35B-A3B-UD-Q2_K_XL-00001-of-00002.gguf"
QWEN4_PART2 = QWEN4_DIR / "UD-Q2_K_XL" / "Qwen4-35B-A3B-UD-Q2_K_XL-00002-of-00002.gguf"
QWEN4_MMPROJ = QWEN4_DIR / "mmproj-F16.gguf"
LLAMA_SERVER_BIN = Path.home() / ".local" / "bin" / "llama-server"
LLAMA_LIB_DIR = Path.home() / ".local" / "opt" / "llama.cpp"

QWEN4_PID_FILE = Path("/tmp/aman_qwen4_llama.pid")
QWEN4_MODE_FILE = Path("/tmp/aman_qwen4_llama.mode")
QWEN4_TOUCH_FILE = Path("/tmp/aman_qwen4_last_used")
QWEN4_LOG_FILE = Path.home() / ".local-agent" / "logs" / "qwen4-llama-server.log"

QWEN38_PORT = 8091
QWEN38_BASE = f"http://127.0.0.1:{QWEN38_PORT}"
QWEN38_ALIAS = "qwen3.8-27b-twin-turbo:nvfp4"
QWEN38_GGUF = (
    Path.home()
    / ".local-agent"
    / "models"
    / "qwen38-twin-turbo-nvfp4"
    / "Qwen3.8-27B-TWIN-TURBO-Fable-Cold-Fusion-709-L-Uncensored-NVFP4-LOW.gguf"
)
QWEN38_PID_FILE = Path("/tmp/aman_qwen38_llama.pid")
QWEN38_TOUCH_FILE = Path("/tmp/aman_qwen38_last_used")
QWEN38_LOG_FILE = Path.home() / ".local-agent" / "logs" / "qwen38-llama-server.log"

LOCAL_AGENT_ROOT = Path("/Users/amanpareek/Desktop/local-agent")
M6_GPU_LOCK_FILE = Path("/tmp/aman_m6_gpu.lock")


@contextlib.contextmanager
def m6_gpu_lock():
    """
    Cross-process exclusive 24 GB Apple M6 GPU scheduler lock (`fcntl.flock`).
    Ensures parallel agents (`sde2-worker`, `story_studio`, `mflux` diffusion, `Qwen3.8`, `Qwen4`)
    time-slice unified memory cleanly one turn at a time instead of evicting each other mid-flight!
    """
    M6_GPU_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(M6_GPU_LOCK_FILE, "a+", encoding="utf-8") as fp:
        fcntl.flock(fp.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fp.fileno(), fcntl.LOCK_UN)


def is_internet_online(timeout: float = 0.6) -> bool:
    """Fast <0.6s offline detector so AmanAgent OS switches instantaneously to 100% local M6 when Wi-Fi/ISP is down."""
    import socket
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def get_wired_limit_mb() -> int:
    try:
        res = subprocess.run(
            ["/usr/sbin/sysctl", "-n", "iogpu.wired_limit_mb"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        return int((res.stdout or "0").strip() or "0")
    except Exception:
        return 0


def is_qwen4_installed() -> bool:
    return (
        LLAMA_SERVER_BIN.is_file()
        and QWEN4_PART1.is_file()
        and QWEN4_PART2.is_file()
        and QWEN4_PART1.stat().st_size > 10_000_000_000
        and QWEN4_PART2.stat().st_size > 8_000_000_000
    )


def get_qwen4_runtime_info() -> dict[str, Any] | None:
    """Return live RAM/status dict if Qwen4-35B-A3B `llama-server` is currently resident on :8090."""
    try:
        with urllib.request.urlopen(f"{QWEN4_BASE}/health", timeout=0.8) as resp:
            if resp.status != 200:
                return None
    except Exception:
        return None

    rss_gb = 15.5
    try:
        ps = subprocess.check_output(["ps", "-axo", "rss,args"], text=True, timeout=2)
        for line in ps.splitlines():
            if "llama-server" in line and str(QWEN4_PORT) in line:
                rss_kb = int(line.strip().split()[0])
                rss_gb = round(rss_kb / (1024 * 1024), 2)
                break
    except Exception:
        pass

    mode = QWEN4_MODE_FILE.read_text(encoding="utf-8").strip() if QWEN4_MODE_FILE.is_file() else "text+mtp+engram-ssd"
    return {
        "name": QWEN4_ALIAS,
        "size_gb": rss_gb,
        "vram_gb": rss_gb,
        "engine": f"llama.cpp ({mode})",
    }


def touch_qwen4_activity() -> None:
    try:
        QWEN4_TOUCH_FILE.write_text(str(time.time()), encoding="utf-8")
    except Exception:
        pass


def stop_qwen4_server() -> bool:
    """Immediately stop `llama-server` (:8090) and return ~15.5 GB unified memory to 0 MB."""
    was_running = get_qwen4_runtime_info() is not None
    pids: set[int] = set()
    if QWEN4_PID_FILE.is_file():
        try:
            pids.add(int(QWEN4_PID_FILE.read_text().strip()))
        except Exception:
            pass
    try:
        ps = subprocess.check_output(["ps", "-axo", "pid,args"], text=True, timeout=2)
        for line in ps.splitlines():
            if "llama-server" in line and str(QWEN4_PORT) in line:
                pids.add(int(line.strip().split()[0]))
    except Exception:
        pass

    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except Exception:
            pass

    if pids:
        for _ in range(25):
            if get_qwen4_runtime_info() is None:
                break
            time.sleep(0.12)
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass

    QWEN4_PID_FILE.unlink(missing_ok=True)
    QWEN4_MODE_FILE.unlink(missing_ok=True)
    return was_running or bool(pids)


def _spawn_qwen4_idle_reaper(idle_timeout_sec: int = 300) -> None:
    """Background reaper (~5 MB) that auto-evicts Qwen4 after `idle_timeout_sec` of inactivity."""
    code = (
        "import os, signal, time\n"
        "from pathlib import Path\n"
        f"pid_f = Path({str(QWEN4_PID_FILE)!r})\n"
        f"touch_f = Path({str(QWEN4_TOUCH_FILE)!r})\n"
        f"timeout_s = {int(idle_timeout_sec)}\n"
        "while pid_f.is_file():\n"
        "    time.sleep(25)\n"
        "    try:\n"
        "        pid = int(pid_f.read_text().strip())\n"
        "        os.kill(pid, 0)\n"
        "    except Exception:\n"
        "        break\n"
        "    try:\n"
        "        last = float(touch_f.read_text().strip()) if touch_f.is_file() else 0.0\n"
        "    except Exception:\n"
        "        last = 0.0\n"
        "    if time.time() - last >= timeout_s:\n"
        "        try:\n"
        "            os.kill(pid, signal.SIGTERM)\n"
        "        except Exception:\n"
        "            pass\n"
        "        pid_f.unlink(missing_ok=True)\n"
        "        break\n"
    )
    subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def ensure_qwen4_server(
    *,
    with_vision: bool = False,
    ctx_size: int = 65536,
    use_mtp: bool = True,
    idle_timeout_sec: int = 300,
) -> str:
    """
    Hot-swap 24 GB Unified RAM -> evict all Ollama models -> start `Qwen4-35B-A3B` (`UD-Q2_K_XL`)
    with Engram SSD offload (`-ot per_layer_token_embd=CPU`) + MTP speculative decoding.
    Returns OpenAI-compatible base URL `http://127.0.0.1:8090/v1`.
    """
    if not is_qwen4_installed():
        raise RuntimeError(f"Qwen4-35B-A3B GGUF or llama-server not installed in {QWEN4_DIR}")

    # 1. Evict ALL Ollama models first (keeping Qwen4 if already warm!)
    unload_ollama_models(except_model=QWEN4_ALIAS)

    cur_info = get_qwen4_runtime_info()
    cur_mode = QWEN4_MODE_FILE.read_text(encoding="utf-8").strip() if QWEN4_MODE_FILE.is_file() else ""
    if cur_info is not None:
        if not with_vision or "vision" in cur_mode:
            touch_qwen4_activity()
            return f"{QWEN4_BASE}/v1"
        # Restart with --mmproj vision projector enabled
        stop_qwen4_server()

    QWEN4_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["DYLD_LIBRARY_PATH"] = f"{LLAMA_LIB_DIR}:{env.get('DYLD_LIBRARY_PATH', '')}".rstrip(":")

    def _start_attempt(enable_mtp: bool) -> bool:
        cmd = [
            str(LLAMA_SERVER_BIN),
            "--model", str(QWEN4_PART1),
            "--alias", QWEN4_ALIAS,
            "--host", "127.0.0.1",
            "--port", str(QWEN4_PORT),
            "--load-mode", "mmap",
            "--lazy-mode", "on",
            "-ot", "per_layer_token_embd=CPU",
            "-ngl", "99",
            "-c", str(ctx_size),
            "--flash-attn", "on",
            "--jinja",
            "--reasoning", "off",
            "--reasoning-budget", "0",
            "--temp", "0.7",
            "--top-p", "0.8",
            "--top-k", "20",
            "--min-p", "0.0",
            "--presence-penalty", "1.2",
        ]
        if enable_mtp:
            cmd.extend(["--spec-type", "draft-mtp", "--spec-draft-n-max", "2"])
        if with_vision and QWEN4_MMPROJ.is_file():
            cmd.extend(["--mmproj", str(QWEN4_MMPROJ)])

        log_fp = open(QWEN4_LOG_FILE, "a", encoding="utf-8")
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=log_fp,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        QWEN4_PID_FILE.write_text(str(proc.pid), encoding="utf-8")
        mode_tag = f"{'vision+' if (with_vision and QWEN4_MMPROJ.is_file()) else ''}{'mtp+' if enable_mtp else ''}engram-ssd"
        QWEN4_MODE_FILE.write_text(mode_tag, encoding="utf-8")
        touch_qwen4_activity()

        # Wait up to 75s for Metal shaders + MoE core mmap warmup
        for _ in range(150):
            if proc.poll() is not None:
                return False
            try:
                with urllib.request.urlopen(f"{QWEN4_BASE}/health", timeout=1.0) as r:
                    if r.status == 200:
                        touch_qwen4_activity()
                        _spawn_qwen4_idle_reaper(idle_timeout_sec=idle_timeout_sec)
                        return True
            except Exception:
                pass
            time.sleep(0.5)
        stop_qwen4_server()
        return False

    if use_mtp and _start_attempt(enable_mtp=True):
        return f"{QWEN4_BASE}/v1"
    if _start_attempt(enable_mtp=False):
        return f"{QWEN4_BASE}/v1"

    tail = QWEN4_LOG_FILE.read_text(encoding="utf-8", errors="replace")[-1200:] if QWEN4_LOG_FILE.is_file() else ""
    raise RuntimeError(f"Failed to start Qwen4-35B-A3B llama-server on :{QWEN4_PORT}. Log tail:\n{tail}")


def is_qwen38_installed() -> bool:
    return (
        LLAMA_SERVER_BIN.is_file()
        and QWEN38_GGUF.is_file()
        and QWEN38_GGUF.stat().st_size > 12_000_000_000
    )


def is_freevideo_installed() -> bool:
    return Path("/Applications/FreeVideo.app").is_dir()


def get_qwen38_runtime_info() -> dict[str, Any] | None:
    """Return live RAM/status dict if Qwen3.8-27B-TWIN-TURBO `llama-server` is resident on :8091."""
    try:
        with urllib.request.urlopen(f"{QWEN38_BASE}/health", timeout=0.8) as resp:
            if resp.status != 200:
                return None
    except Exception:
        return None

    rss_gb = 14.6
    try:
        ps = subprocess.check_output(["ps", "-axo", "rss,args"], text=True, timeout=2)
        for line in ps.splitlines():
            if "llama-server" in line and str(QWEN38_PORT) in line:
                rss_kb = int(line.strip().split()[0])
                rss_gb = round(rss_kb / (1024 * 1024), 2)
                break
    except Exception:
        pass

    return {
        "name": QWEN38_ALIAS,
        "size_gb": rss_gb,
        "vram_gb": rss_gb,
        "engine": "llama.cpp (nvfp4+mtp)",
    }


def touch_qwen38_activity() -> None:
    try:
        QWEN38_TOUCH_FILE.write_text(str(time.time()), encoding="utf-8")
    except Exception:
        pass


def stop_qwen38_server() -> bool:
    """Immediately stop `llama-server` (:8091) and free ~14.6 GiB unified memory to 0 MB."""
    was_running = get_qwen38_runtime_info() is not None
    pids: set[int] = set()
    if QWEN38_PID_FILE.is_file():
        try:
            pids.add(int(QWEN38_PID_FILE.read_text().strip()))
        except Exception:
            pass
    try:
        ps = subprocess.check_output(["ps", "-axo", "pid,args"], text=True, timeout=2)
        for line in ps.splitlines():
            if "llama-server" in line and str(QWEN38_PORT) in line:
                pids.add(int(line.strip().split()[0]))
    except Exception:
        pass

    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass

    if pids:
        for _ in range(25):
            if get_qwen38_runtime_info() is None:
                break
            time.sleep(0.12)
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass

    QWEN38_PID_FILE.unlink(missing_ok=True)
    return was_running or bool(pids)


def _spawn_qwen38_idle_reaper(idle_timeout_sec: int = 300) -> None:
    code = (
        "import os, signal, time\n"
        "from pathlib import Path\n"
        f"pid_f = Path({str(QWEN38_PID_FILE)!r})\n"
        f"touch_f = Path({str(QWEN38_TOUCH_FILE)!r})\n"
        f"timeout_s = {int(idle_timeout_sec)}\n"
        "while pid_f.is_file():\n"
        "    time.sleep(25)\n"
        "    try:\n"
        "        pid = int(pid_f.read_text().strip())\n"
        "        os.kill(pid, 0)\n"
        "    except Exception:\n"
        "        break\n"
        "    try:\n"
        "        last = float(touch_f.read_text().strip()) if touch_f.is_file() else 0.0\n"
        "    except Exception:\n"
        "        last = 0.0\n"
        "    if time.time() - last >= timeout_s:\n"
        "        try:\n"
        "            os.kill(pid, signal.SIGTERM)\n"
        "        except Exception:\n"
        "            pass\n"
        "        pid_f.unlink(missing_ok=True)\n"
        "        break\n"
    )
    subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def ensure_qwen38_server(
    *,
    ctx_size: int = 16384,
    use_mtp: bool = True,
    idle_timeout_sec: int = 300,
) -> str:
    """
    Hot-swap 24 GB Unified RAM -> evict Qwen4 (:8090) & all Ollama models -> start
    `Qwen3.8-27B-TWIN-TURBO-Fable-Cold-Fusion-709-L-Uncensored-NVFP4-LOW.gguf` on `:8091/v1`.
    """
    if not is_qwen38_installed():
        raise RuntimeError(f"Qwen3.8-27B-TWIN-TURBO GGUF not installed at {QWEN38_GGUF}")

    unload_ollama_models(except_model=QWEN38_ALIAS)

    if get_qwen38_runtime_info() is not None:
        touch_qwen38_activity()
        return f"{QWEN38_BASE}/v1"

    QWEN38_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["DYLD_LIBRARY_PATH"] = f"{LLAMA_LIB_DIR}:{env.get('DYLD_LIBRARY_PATH', '')}".rstrip(":")

    def _start_attempt(enable_mtp: bool) -> bool:
        cmd = [
            str(LLAMA_SERVER_BIN),
            "--model", str(QWEN38_GGUF),
            "--alias", QWEN38_ALIAS,
            "--host", "127.0.0.1",
            "--port", str(QWEN38_PORT),
            "--load-mode", "mmap",
            "-ngl", "99",
            "-c", str(ctx_size),
            "--flash-attn", "on",
            "--jinja",
            "--reasoning", "off",
            "--reasoning-budget", "0",
            "--temp", "0.7",
            "--top-p", "0.95",
            "--top-k", "20",
            "--min-p", "0.0",
        ]
        if enable_mtp:
            cmd.extend(["--spec-type", "draft-mtp", "--spec-draft-n-max", "2"])

        log_fp = open(QWEN38_LOG_FILE, "a", encoding="utf-8")
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=log_fp,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        QWEN38_PID_FILE.write_text(str(proc.pid), encoding="utf-8")
        touch_qwen38_activity()

        for _ in range(160):
            if proc.poll() is not None:
                return False
            try:
                with urllib.request.urlopen(f"{QWEN38_BASE}/health", timeout=1.0) as r:
                    if r.status == 200:
                        touch_qwen38_activity()
                        _spawn_qwen38_idle_reaper(idle_timeout_sec=idle_timeout_sec)
                        return True
            except Exception:
                pass
            time.sleep(0.5)
        stop_qwen38_server()
        return False

    if use_mtp and _start_attempt(enable_mtp=True):
        return f"{QWEN38_BASE}/v1"
    if _start_attempt(enable_mtp=False):
        return f"{QWEN38_BASE}/v1"

    tail = QWEN38_LOG_FILE.read_text(encoding="utf-8", errors="replace")[-1200:] if QWEN38_LOG_FILE.is_file() else ""
    raise RuntimeError(f"Failed to start Qwen3.8-27B-TWIN-TURBO llama-server on :{QWEN38_PORT}. Log tail:\n{tail}")


def list_installed_ollama_models() -> list[str]:
    try:
        with urllib.request.urlopen(f"{OLLAMA_BASE}/api/tags", timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
    except Exception:
        return []


def list_loaded_ollama_models() -> list[dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"{OLLAMA_BASE}/api/ps", timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [
            {
                "name": m.get("name", ""),
                "size_gb": round(int(m.get("size", 0)) / (1024**3), 2),
                "vram_gb": round(int(m.get("size_vram", 0)) / (1024**3), 2),
                "engine": "ollama",
            }
            for m in data.get("models", [])
        ]
    except Exception:
        return []


def list_all_loaded_models() -> list[dict[str, Any]]:
    loaded = list_loaded_ollama_models()
    q38 = get_qwen38_runtime_info()
    if q38 is not None:
        loaded.insert(0, q38)
    q4 = get_qwen4_runtime_info()
    if q4 is not None:
        loaded.insert(0, q4)
    return loaded


def unload_ollama_models(except_model: str | None = None) -> list[str]:
    """
    Immediately evict resident local models from 24 GB unified memory (`keep_alive=0` for Ollama,
    `SIGTERM` for `llama-server` Qwen4-35B-A3B (:8090) and Qwen3.8-27B-TWIN-TURBO (:8091)
    unless explicitly exempted by `except_model`).
    """
    evicted: list[str] = []
    if except_model != QWEN4_ALIAS:
        if stop_qwen4_server():
            evicted.append(QWEN4_ALIAS)
    if except_model != QWEN38_ALIAS:
        if stop_qwen38_server():
            evicted.append(QWEN38_ALIAS)

    for m in list_loaded_ollama_models():
        name = m["name"]
        if not name or (except_model and name == except_model):
            continue
        payload = json.dumps({"model": name, "messages": [], "keep_alive": 0}).encode("utf-8")
        req = urllib.request.Request(
            f"{OLLAMA_BASE}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5.0):
                pass
            evicted.append(name)
        except Exception:
            try:
                req2 = urllib.request.Request(
                    f"{OLLAMA_BASE}/api/generate",
                    data=json.dumps({"model": name, "prompt": "", "keep_alive": 0}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req2, timeout=5.0):
                    pass
                evicted.append(name)
            except Exception:
                pass
    return evicted


SPECIALIST_CATALOG: dict[str, dict[str, Any]] = {
    "coding": {
        "name": "Coding & App Dev Specialist",
        "role": "35B MoE (3B active, 1M ctx, MTP + Engram SSD offload) multi-file engineering, tests & git",
        "candidates_20gb": [
            QWEN4_ALIAS,
            "qwen3.8:27b-mlx",
            "qwen3:14b-32k",
            "qwen3.5:9b-32k",
        ],
        "candidates_17gb": [
            QWEN4_ALIAS,
            "qwen3:14b-32k",
            "gemma4:12b-mlx",
            "qwen3.5:9b-32k",
        ],
        "agent_id": "appdev",
        "engine": "llama-cpp-engram+ollama",
    },
    "vision": {
        "name": "Vision, UI QA & OCR Specialist",
        "role": "Reads screenshots, UI layouts, receipts, PDFs, job portal forms & video frames",
        "candidates_20gb": ["qwen3-vl:8b", QWEN4_ALIAS, "gemma4:12b-mlx"],
        "candidates_17gb": ["qwen3-vl:8b", QWEN4_ALIAS, "gemma4:12b-mlx"],
        "agent_id": "imaging",
        "engine": "ollama-vision",
    },
    "imaging": {
        "name": "Image Generation Specialist (Apple MLX)",
        "role": "Generates thumbnails, app icons, Instagram covers, posters & mockups locally on M6 GPU",
        "candidates_20gb": ["mflux:z-image-turbo-4bit", "mflux:flux2-klein-4bit"],
        "candidates_17gb": ["mflux:z-image-turbo-4bit", "mflux:flux2-klein-4bit"],
        "agent_id": "imaging",
        "engine": "mflux-mlx",
    },
    "image_edit": {
        "name": "Image Editing Specialist (Apple MLX)",
        "role": "Instruction-based local image editing, restyling & upscaling via Flux2 Klein Edit",
        "candidates_20gb": ["mflux:flux2-klein-edit-4bit"],
        "candidates_17gb": ["mflux:flux2-klein-edit-4bit"],
        "agent_id": "imaging",
        "engine": "mflux-mlx-edit",
    },
    "writing": {
        "name": "Writing, Hooks & Copy Specialist",
        "role": "Viral social hooks, YouTube/Reel scripts, resume tailoring, cover letters & docs",
        "candidates_20gb": ["gemma4:12b-mlx", QWEN4_ALIAS, "qwen3.5:9b-32k"],
        "candidates_17gb": ["gemma4:12b-mlx", QWEN4_ALIAS, "qwen3.5:9b-32k"],
        "agent_id": "social",
        "engine": "ollama-chat",
    },
    "story": {
        "name": "Story Director & Uncensored Script Specialist",
        "role": "Dense 27B Twin-Turbo Cold-Fusion NVFP4+MTP: breaks raw stories into multi-scene visual prompts & dialogue",
        "candidates_20gb": [QWEN38_ALIAS, QWEN4_ALIAS, "gemma4:12b-mlx"],
        "candidates_17gb": [QWEN38_ALIAS, QWEN4_ALIAS, "gemma4:12b-mlx"],
        "agent_id": "video",
        "engine": "llama.cpp-nvfp4+mtp",
    },
    "video_edit": {
        "name": "Video, Cinema & Motion Specialist",
        "role": "FreeVideo MiniMax H3 (:8188), MLX-Whisper GPU captions, Edge-TTS voiceovers, FFmpeg & HyperFrames",
        "candidates_20gb": ["freevideo-h3+mflux+hyperframes+ffmpeg", "mlx-whisper+hyperframes+ffmpeg", QWEN4_ALIAS],
        "candidates_17gb": ["freevideo-h3+mflux+hyperframes+ffmpeg", "mlx-whisper+hyperframes+ffmpeg", QWEN4_ALIAS],
        "agent_id": "video",
        "engine": "video-pipeline",
    },
    "fast": {
        "name": "Fast Router & Browser Ops Specialist",
        "role": "Low-latency 3B-active MoE triage, job form field mapping & quick shell tasks",
        "candidates_20gb": [QWEN4_ALIAS, "qwen3.5:9b-32k", "gemma4:12b-mlx"],
        "candidates_17gb": [QWEN4_ALIAS, "qwen3.5:9b-32k", "gemma4:12b-mlx"],
        "agent_id": "jobs",
        "engine": "llama-cpp-engram+ollama",
    },
}


def resolve_specialist_model(domain: str) -> str:
    spec = SPECIALIST_CATALOG.get(domain) or SPECIALIST_CATALOG["coding"]
    if spec["engine"].startswith("mflux"):
        mflux_ok = bool(
            shutil.which("mflux-generate-flux2")
            or (Path.home() / ".local/bin/mflux-generate-flux2").is_file()
        )
        return spec["candidates_17gb"][0] if mflux_ok else "not-installed"
    if spec["engine"] == "video-pipeline":
        return "freevideo-h3+mflux+hyperframes+ffmpeg" if is_freevideo_installed() else "mlx-whisper+hyperframes+ffmpeg"

    wired_mb = get_wired_limit_mb()
    installed = set(list_installed_ollama_models())
    if is_qwen4_installed():
        installed.add(QWEN4_ALIAS)
    if is_qwen38_installed():
        installed.add(QWEN38_ALIAS)
    cands = spec["candidates_20gb"] if wired_mb >= 19500 else spec["candidates_17gb"]
    for c in cands:
        if c in installed:
            return c
    return next(iter(installed), "")


def get_specialists_status() -> dict[str, Any]:
    wired_mb = get_wired_limit_mb()
    loaded = list_all_loaded_models()
    installed = list_installed_ollama_models()
    if is_qwen38_installed():
        installed = [QWEN38_ALIAS, *installed]
    if is_qwen4_installed():
        installed = [QWEN4_ALIAS, *installed]
    roster: dict[str, Any] = {}
    for key, meta in SPECIALIST_CATALOG.items():
        resolved = resolve_specialist_model(key)
        is_loaded = any(m["name"] == resolved for m in loaded)
        eng_lbl = meta["engine"]
        if resolved == QWEN4_ALIAS:
            eng_lbl = "llama.cpp-metal+engram-ssd"
        elif resolved == QWEN38_ALIAS:
            eng_lbl = "llama.cpp-metal+nvfp4+mtp"
        roster[key] = {
            "name": meta["name"],
            "role": meta["role"],
            "active_model": resolved or "pending-install",
            "currently_in_ram": is_loaded,
            "agent_id": meta["agent_id"],
            "engine": eng_lbl,
        }

    q4_note = " · Qwen4-35B-A3B UD-Q2_K_XL Ready" if is_qwen4_installed() else ""
    q38_note = " · Qwen3.8-27B Twin-Turbo NVFP4 Ready" if is_qwen38_installed() else ""
    fv_note = " · FreeVideo H3 Installed" if is_freevideo_installed() else ""
    return {
        "ram_gb": 24,
        "wired_limit_mb": wired_mb,
        "qwen4_installed": is_qwen4_installed(),
        "qwen38_installed": is_qwen38_installed(),
        "freevideo_installed": is_freevideo_installed(),
        "gpu_cap_note": (
            f"Unlocked ({wired_mb} MB wired){q4_note}{q38_note}{fv_note}"
            if wired_mb >= 19500
            else f"Default macOS 17.3 GiB GPU cap{q4_note}{q38_note}{fv_note}"
        ),
        "currently_loaded_in_ram": loaded,
        "installed_ollama_models": installed,
        "specialists": roster,
    }


def classify_task_domain(prompt: str, image_path: str | None = None) -> str:
    p = (prompt or "").strip().lower()
    if image_path:
        if re.search(r"\b(edit|change|replace|remove|add|restyle|background|make it|turn into)\b", p):
            return "image_edit"
        return "vision"
    if re.search(r"\b(generate image|create image|draw|thumbnail|poster|app icon|logo|illustration|wallpaper)\b", p):
        return "imaging"
    if re.search(r"\b(screenshot|ocr|read image|inspect ui|what is in this image)\b", p):
        return "vision"
    if re.search(r"\b(storyboard|fable|fiction|story into scenes|break story|scene breakdown)\b", p):
        return "story"
    if re.search(r"\b(video|reel|short|voiceover|tts|transcribe|whisper|ffmpeg|hyperframes|capcut)\b", p):
        return "video_edit"
    if re.search(r"\b(write|caption|hook|hashtag|linkedin post|cover letter|script|essay|blog|email draft|summarize)\b", p):
        return "writing"
    return "coding"


def run_ollama_specialist_chat(
    domain: str,
    prompt: str,
    *,
    system_prompt: str = "",
    image_path: str | None = None,
    keep_alive: str = "2m",
) -> dict[str, Any]:
    """Hot-swap RAM (under exclusive 24 GB GPU scheduler lock) -> run Vision, Story, Writing, or Fast specialist."""
    with m6_gpu_lock():
        return _run_ollama_specialist_chat_locked(
            domain,
            prompt,
            system_prompt=system_prompt,
            image_path=image_path,
            keep_alive=keep_alive,
        )


def _run_ollama_specialist_chat_locked(
    domain: str,
    prompt: str,
    *,
    system_prompt: str = "",
    image_path: str | None = None,
    keep_alive: str = "2m",
) -> dict[str, Any]:
    model = resolve_specialist_model(domain)
    if not model:
        raise RuntimeError(f"No installed local model found for specialist '{domain}'")

    default_sys = {
        "vision": (
            "You are Aman's Vision, UI QA & OCR Specialist running locally on Apple M6 GPU. "
            "Inspect the provided image carefully: extract exact text/numbers, identify UI layout or visual issues, "
            "and answer concisely with structured bullet points."
        ),
        "story": (
            "You are Aman's Story Director & Uncensored Creative Script Specialist running on Qwen3.8-27B Twin-Turbo. "
            "Break raw stories into vivid cinematic visual scenes, tight spoken narration, and gripping hooks."
        ),
        "writing": (
            "You are Aman's Editorial, Viral Copy & Technical Writing Specialist. "
            "Write punchy, high-retention, human-sounding copy without AI cliches or preamble."
        ),
        "fast": "You are a fast, concise local assistant. Answer directly.",
    }.get(domain, "You are a helpful local specialist.")

    # Route through Qwen3.8-27B-TWIN-TURBO-Fable-Cold-Fusion llama-server (:8091) when resolved model is QWEN38_ALIAS
    if model == QWEN38_ALIAS and not image_path:
        evicted = unload_ollama_models(except_model=QWEN38_ALIAS)
        base_v1 = ensure_qwen38_server()
        payload38 = {
            "model": QWEN38_ALIAS,
            "messages": [
                {"role": "system", "content": system_prompt or default_sys},
                {"role": "user", "content": prompt},
            ],
            "chat_template_kwargs": {"enable_thinking": False},
            "temperature": 0.72,
            "top_p": 0.95,
            "max_tokens": 2048,
        }
        req38 = urllib.request.Request(
            f"{base_v1}/chat/completions",
            data=json.dumps(payload38).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req38, timeout=240.0) as resp:
            out38 = json.loads(resp.read().decode("utf-8"))
        touch_qwen38_activity()
        text38 = (((out38.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        return {
            "ok": True,
            "specialist": domain,
            "model": model,
            "evicted": evicted,
            "response": text38,
        }

    # Route through Qwen4-35B-A3B llama-server when resolved model is QWEN4_ALIAS
    if model == QWEN4_ALIAS:
        evicted = unload_ollama_models(except_model=QWEN4_ALIAS)
        base_v1 = ensure_qwen4_server(with_vision=bool(image_path))
        user_content: Any = prompt
        if image_path:
            img_file = Path(image_path).expanduser().resolve()
            if not img_file.is_file():
                raise FileNotFoundError(f"Image not found: {img_file}")
            ext = img_file.suffix.lower().lstrip(".") or "png"
            mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"
            b64 = base64.b64encode(img_file.read_bytes()).decode("ascii")
            user_content = [
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                {"type": "text", "text": prompt},
            ]
        payload = {
            "model": QWEN4_ALIAS,
            "messages": [
                {"role": "system", "content": system_prompt or default_sys},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.3 if domain == "vision" else 0.6,
            "max_tokens": 2048,
        }
        req = urllib.request.Request(
            f"{base_v1}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=240.0) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        touch_qwen4_activity()
        text = (((out.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        return {
            "ok": True,
            "specialist": domain,
            "model": model,
            "evicted": evicted,
            "response": text,
        }

    evicted = unload_ollama_models(except_model=model)
    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt or default_sys}]
    user_msg: dict[str, Any] = {"role": "user", "content": prompt}
    if image_path:
        img_file = Path(image_path).expanduser().resolve()
        if not img_file.is_file():
            raise FileNotFoundError(f"Image not found: {img_file}")
        user_msg["images"] = [base64.b64encode(img_file.read_bytes()).decode("ascii")]
    messages.append(user_msg)

    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": keep_alive,
        "options": {"temperature": 0.3 if domain == "vision" else 0.6},
    }
    if model.startswith("qwen3"):
        body["think"] = False

    req = urllib.request.Request(
        f"{OLLAMA_BASE}/api/chat",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=240.0) as resp:
        out = json.loads(resp.read().decode("utf-8"))

    text = ((out.get("message") or {}).get("content") or "").strip()
    return {
        "ok": True,
        "specialist": domain,
        "model": model,
        "evicted": evicted,
        "response": text,
    }
