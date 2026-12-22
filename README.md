# Universal Local Mac + Chrome + Video + Job AI Agent OS

A 100% local, zero-paid-API AI agent operating system built for your **24 GB Apple M6 Mac mini** combining **deterministic Python engines** with **Claude Code + Ollama MLX + 6 Universal MCP servers**.

## Launch Your Universal Agent
```zsh
cd /Users/amanpareek/Desktop/local-agent
./start-agent.sh
```
*(Automatically selects `qwen3.5:9b-32k` once installed, or falls back to `qwen3.5:4b-32k` — both 100% GPU MLX.)*

## Integrated Engines & Skills
1. **Job Applications (`/Users/amanpareek/Desktop/job-apply-agent/job_engine.py`)**
   - AIHawk 5.6M-job DuckDB/Parquet index + HTTP liveness + 17 ATS playbooks + persistent Chrome + hard circuit-breaker hooks
2. **ATS Resume Tailor (`resume-tailor/resume_tailor.py`)**
   - Deterministic ATS keyword gap analyzer + **RenderCV** Typst PDF compiler (`master_resume.yaml` → tailored PDF in < 1s)
3. **AI Video Editing & CapCut Engine (`video-editor/video_engine.py`)**
   - Apple Silicon native `ffmpeg` / `ffprobe` / `yt-dlp`
   - `cut-silence`: automatic dead-air rough cutting
   - `transcribe`: Apple M6 GPU **`mlx-whisper`** word-level timestamps → JSON, SRT, and **Hormozi-style animated `.ass` karaoke captions**
   - `reel`: 16:9 → 9:16 vertical Short/Reel (`1080x1920`, `-14 LUFS` loudnorm, optional silence trim + burned-in animated captions)
   - `highlights`: local Ollama viral clip timestamp selector
   - `capcut-draft`: one-way CapCut International macOS draft generator (`~/Movies/CapCut/User Data/Projects/com.lveditor.draft/`)
4. **Persistent SQLite FTS5 Memory (`memory/memory_store.py` + `local-memory` MCP)**
   - Inspired by `NousResearch/hermes-agent` + `basic-memory`; BM25 search + auto-synced `memory/MEMORY.md`
5. **Universal MCP Stack (`.mcp.json`)**
   - `playwright` (real Chrome + shared persistent profile `~/.local-agent/chrome-profile`)
   - `ddg-search` (local DuckDuckGo search — replaces cloud-only WebSearch!)
   - `markitdown` (PDF/DOCX/PPTX/XLSX → Markdown)
   - `macos-automator` (native AppleScript/JXA + macOS Shortcuts + Finder + Notifications)
   - `local-memory` (SQLite FTS5 episodic/skill memory)
   - `smart-job-apply-mcp` (8 Indian job boards)
6. **Overnight Self-Improvement & Morning Prep (`overnight/overnight_loop.py`)**
   - `benchmark`: Karpathy `autoresearch`-style multi-ATS dry-run benchmark logged to `data/autoresearch_results.tsv`
   - `sync-and-prep`: Refreshes live jobs + ATS keyword match + writes `data/morning_digest.md` + macOS Notification

## Verify Everything Anytime
```zsh
/Users/amanpareek/Desktop/job-apply-agent/test_e2e.py
/Users/amanpareek/Desktop/local-agent/video-editor/test_video_e2e.py
/Users/amanpareek/Desktop/local-agent/test_universal_e2e.py
```
