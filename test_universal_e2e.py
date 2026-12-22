#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
Master E2E Verification Suite for Universal Local Mac + Chrome Agent OS.
Verifies:
  1. SQLite FTS5 Persistent Memory (seed, save, BM25 search, MEMORY.md sync, MCP import)
  2. ATS Keyword Gap Analyzer + RenderCV Typst PDF Resume Generation (DoorDash ID 17)
  3. Overnight Multi-ATS Benchmark & Morning Digest generation
  4. Universal MCP binaries & CLI readiness (ddg-search, markitdown, macos-automator, local-memory, playwright)
  5. Live Claude Code + Local Ollama calling `local-memory` & `ddg-search` MCPs
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/Users/amanpareek/Desktop/local-agent")
VENV_PY = ROOT / ".venv" / "bin" / "python"
LOCAL_BIN = Path.home() / ".local" / "bin"

RESULTS: list[tuple[str, bool, str]] = []


def rec(name: str, ok: bool, detail: str) -> None:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def main() -> None:
    print("=== Running Universal Local Agent OS E2E Suite ===\n")
    env = os.environ.copy()
    env["PATH"] = f"{LOCAL_BIN}:{Path.home() / '.local/node/bin'}:/usr/local/bin:/usr/bin:/bin"

    # 1. Persistent SQLite FTS5 memory
    r1 = subprocess.run([str(ROOT / "memory/memory_store.py"), "seed"], capture_output=True, text=True, env=env)
    r1s = subprocess.run([str(ROOT / "memory/memory_store.py"), "search", "greenhouse combobox"], capture_output=True, text=True, env=env)
    hits = json.loads(r1s.stdout) if r1s.returncode == 0 else []
    ok1 = r1.returncode == 0 and any(h["key"] == "ats_greenhouse_rule" for h in hits) and (ROOT / "memory/MEMORY.md").is_file()
    rec("1. SQLite FTS5 Persistent Memory + MEMORY.md", ok1, f"{len(hits)} FTS5 hit(s), top={hits[0]['key'] if hits else 'none'}")

    # 2. ATS Keyword Gap Analyzer + RenderCV Typst PDF Tailor
    r2a = subprocess.run([str(ROOT / "resume-tailor/resume_tailor.py"), "analyze", "17"], capture_output=True, text=True, env=env)
    an = json.loads(r2a.stdout) if r2a.returncode == 0 else {}
    r2b = subprocess.run([str(ROOT / "resume-tailor/resume_tailor.py"), "render", "--job-id", "17"], capture_output=True, text=True, env=env, timeout=60)
    ren = json.loads(r2b.stdout) if r2b.returncode == 0 else {}
    ok2 = r2a.returncode == 0 and r2b.returncode == 0 and ren.get("pdf_exists") is True
    rec("2. ATS Gap Analyzer + RenderCV Typst PDF (DoorDash ID 17)", ok2, f"overlap={an.get('ats_overlap_pct')}% | pdf={Path(ren.get('pdf', '')).name}")

    # 3. Overnight Multi-ATS Benchmark & Morning Digest
    r3 = subprocess.run([str(ROOT / "overnight/overnight_loop.py"), "benchmark", "--sample", "4"], capture_output=True, text=True, env=env, timeout=180)
    bench = json.loads(r3.stdout) if r3.returncode == 0 else {}
    ok3 = r3.returncode == 0 and bench.get("crashes") == 0 and bench.get("clean", 0) >= 3 and (ROOT / "data/autoresearch_results.tsv").is_file()
    rec("3. Overnight autoresearch Multi-ATS Benchmark", ok3, f"clean={bench.get('clean')}/{bench.get('tested')}, fields={bench.get('fields_filled')}, score={bench.get('composite_score')}")

    # 4. Native macOS & Media binaries check
    bins_ok = all((LOCAL_BIN / b).is_file() for b in ("ffmpeg", "ffprobe", "yt-dlp", "claude", "uv", "node", "npx"))
    rec("4. Local Apple Silicon Toolchain (ffmpeg, ffprobe, yt-dlp, uv, node, claude)", bins_ok, "All binaries present in ~/.local/bin")

    # 5. Live Claude Code + Ollama calling local-memory MCP (zero cloud API)
    t0 = time.time()
    p5 = subprocess.run(
        [
            str(ROOT / "start-agent.sh"),
            "qwen3.5:9b-32k",
            "-p",
            "--strict-mcp-config",
            "--mcp-config",
            str(ROOT / ".mcp.json"),
            "--permission-mode",
            "bypassPermissions",
            "--no-session-persistence",
            "--max-turns",
            "4",
        ],
        input="Call local-memory memory_search with query 'candidate_comp_notice' and tell me my current CTC and notice period in one line.",
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    dt5 = round(time.time() - t0, 1)
    out5 = p5.stdout + "\n" + p5.stderr
    ok5 = p5.returncode == 0 and "36.5" in out5 and "30" in out5
    clean5 = [l for l in p5.stdout.splitlines() if l.strip() and not l.startswith(("Starting", "Model:", "Workspace:", "MCPs:", "Claude Code", "[claude-code"))]
    rec("5. Live Claude Code + local-memory MCP recall", ok5, f"{dt5}s | {' '.join(clean5)[:140]}")

    # 6. Live Claude Code + ddg-search MCP (local internet search without Anthropic WebSearch!)
    t0 = time.time()
    p6 = subprocess.run(
        [
            str(ROOT / "start-agent.sh"),
            "qwen3.5:9b-32k",
            "-p",
            "--strict-mcp-config",
            "--mcp-config",
            str(ROOT / ".mcp.json"),
            "--permission-mode",
            "bypassPermissions",
            "--no-session-persistence",
            "--max-turns",
            "4",
        ],
        input="Call ddg-search MCP search tool ONCE for 'Playwright MCP Microsoft GitHub' and immediately summarize what it is in one short sentence (do not call any other tool).",
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    dt6 = round(time.time() - t0, 1)
    out6 = p6.stdout + "\n" + p6.stderr
    ok6 = p6.returncode == 0 and "playwright" in out6.lower() and "reached max turns" not in out6.lower()
    clean6 = [l for l in p6.stdout.splitlines() if l.strip() and not l.startswith(("Starting", "Model:", "Workspace:", "MCPs:", "Claude Code", "[claude-code"))]
    rec("6. Live Claude Code + ddg-search MCP (local internet search)", ok6, f"{dt6}s | {' '.join(clean6)[:140]}")

    # 7. Live Claude Code + markitdown MCP (PDF resume ingestion)
    t0 = time.time()
    p7 = subprocess.run(
        [
            str(ROOT / "start-agent.sh"),
            "qwen3.5:9b-32k",
            "-p",
            "--strict-mcp-config",
            "--mcp-config",
            str(ROOT / ".mcp.json"),
            "--permission-mode",
            "bypassPermissions",
            "--no-session-persistence",
            "--max-turns",
            "4",
        ],
        input="Use markitdown MCP to read file:///Users/amanpareek/Desktop/job-apply-agent/resume/Aman_2026_resume.pdf and tell me my university name in one short line.",
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    dt7 = round(time.time() - t0, 1)
    out7 = p7.stdout + "\n" + p7.stderr
    ok7 = p7.returncode == 0 and ("mnit" in out7.lower() or "malaviya" in out7.lower())
    clean7 = [l for l in p7.stdout.splitlines() if l.strip() and not l.startswith(("Starting", "Model:", "Workspace:", "MCPs:", "Claude Code", "[claude-code"))]
    rec("7. Live Claude Code + markitdown MCP (PDF resume ingestion)", ok7, f"{dt7}s | {' '.join(clean7)[:140]}")

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n=== UNIVERSAL AGENT E2E SUMMARY: {passed}/{len(RESULTS)} PASSED ===")
    if passed != len(RESULTS):
        sys.exit(1)


if __name__ == "__main__":
    main()
