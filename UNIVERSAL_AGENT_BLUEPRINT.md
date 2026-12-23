# Universal Local Mac + Chrome Agent Blueprint (Apple M6, 24 GB)

Design principle: **Deterministic code does the reliable, repetitive work (0 tokens, 0 hallucinations); the local LLM + MCP servers handle planning, routing, and unstructured/changing UIs.**

```
                   +-------------------------------------------+
                   |      Orchestrator (Claude Code / CLI)     |
                   |   Local Ollama MLX (100% GPU on M6 24GB)  |
                   |   - Fast default: qwen3.5:4b-32k (5 GB)   |
                   |   - Best quality: qwen3.5:9b    (~8 GB)   |
                   +---------------------+---------------------+
                                         |
        +--------------------------------+--------------------------------+
        |                                |                                |
        v                                v                                v
+--------------------+      +-------------------------+      +-------------------------+
|  Browser Layer     |      |   macOS Desktop Layer   |      |   Task Skill Packs      |
|  @playwright/mcp   |      |  - zsh / python / brew  |      |  (Deterministic CLIs)   |
|  Real Chrome +     |      |  - osascript / AppleScr |      |  1. job-apply/          |
|  Shared Persistent |      |  - macOS Shortcuts CLI  |      |     job_engine.py       |
|  Profile (~/.local |      |  - Optional GUI MCP:    |      |     AIHawk DuckDB +     |
|  -agent/chrome-    |      |    macos-automator /    |      |     17 ATS playbooks +  |
|  profile)          |      |    peekaboo             |      |     smart-job-apply-mcp |
|  Google Sign-In    |      +-------------------------+      |  2. video-edit/         |
|  shared across all |                                       |     ffmpeg +            |
|  tasks (0 pwds!)   |                                       |     mlx-whisper +       |
+--------------------+                                       |     auto-cut/captions   |
                                                             |  3. future-task/        |
                                                             |     Python CLI + SOP    |
                                                             +-------------------------+
                                         |
                                         v
                   +-------------------------------------------+
                   |      Persistent Memory & State Layer      |
                   |  - SQLite trackers (jobs.db, etc.)        |
                   |  - Q&A & Preference Memory (qa_memory.json|
                   |  - SOPs & Playbooks (CLAUDE.md, *.md)     |
                   +-------------------------------------------+
```

## Why This Architecture Works on a 24 GB Mac
1. **Zero Hallucinations on Structured Work:** Searching 5.6M jobs, filtering by 3+ yrs SDE-2 Backend, checking liveness, cutting silence in videos, or organizing Mac files happens in **deterministic Python / DuckDB / ffmpeg** in milliseconds.
2. **Resilient to UI Changes:** Whenever a job portal (Workday, Greenhouse, Lever, LinkedIn, Naukri) or web studio (YouTube Studio, Canva, etc.) changes its DOM, `@playwright/mcp` reads live **accessibility snapshots** instead of brittle CSS selectors.
3. **One Persistent Chrome Profile (No Passwords in Plaintext):** `~/.local-agent/chrome-profile` runs real Google Chrome (`--browser chrome`). Log in once via Google Sign-In / OTP / 2FA — every Python Playwright script and Playwright MCP tool automatically inherits your sessions.
4. **100% GPU Local Inference (Zero API Cost):** Keep models in the **4B–14B MLX range** so they stay 100% on your M6 GPU alongside Chrome + Playwright.
5. **Pluggable Skills (Easy to Expand):**
   - **Task 1 — Job Apply (Live now):** `job_engine.py` (AIHawk DuckDB 5.6M-job feed + HTTP liveness + 17 ATS playbooks + Playwright autofill) + `smart-job-apply-mcp` (India job boards).
   - **Task 2 — Video Editing (Next):** `ffmpeg` + `mlx-whisper` (Apple Silicon GPU transcription) + Python scripts for silence removal, auto-subtitles, aspect-ratio crops, and thumbnail/clip extraction.
   - **Task 3 — General Mac Control:** AppleScript (`osascript`), macOS `shortcuts run`, Finder/Calendar/Mail/Notes automation, and Chrome tasks through the same shared Playwright MCP profile.
