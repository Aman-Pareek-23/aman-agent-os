# ⚡ AmanAgent OS — Apple M6 Local Multi-Agent Control Plane

**Permanent Live Cloud Control Portal:** [**`https://aman-pareek-23.github.io/aman-agent-os/`**](https://aman-pareek-23.github.io/aman-agent-os/)

A **100% offline-capable**, privacy-first Multi-Agent Operating System built for a **24 GB Apple M6 Mac mini**, pairing **3-tier engineering (`SDE-3 → SDE-2 → SDE-1`)** with **24 GB Unified-Memory Specialist Hot-Swapping** and a permanent **GitHub Pages Global Control Portal** that survives ISP drops, tunnel rotations, and reboots automatically.

---

## Architecture Highlights

1. **Always-On Global Control Website (`docs/index.html`)**
   - Bookmark **`https://aman-pareek-23.github.io/aman-agent-os/`** once on iPhone, iPad, or Mac.
   - Features **native built-in Multi-Turn Session Chat**, **1-click Brain Switcher**, **Quick Job Autopilot**, **Proof Screenshot Gallery**, and **SplitPulse Pro Launcher** directly on the GitHub Pages site via CORS + `X-Aman-Pin` header auth (zero third-party cookie or iframe issues on iOS Safari / Chrome).
   - Queries GitHub's live raw Contents API (`0.0s` zero-CDN-lag discovery) whenever `hub/remote_tunnel.py` rotates Cloudflare Edge HTTPS tunnels.

2. **24 GB Unified-Memory Specialist Hot-Swap (`hub/specialists.py`)**
   - Enforces **1 specialist model in M6 GPU RAM at a time** (`0 MB` idle footprint):
     - **Coding & Fast Agentic Ops:** `Qwen4-35B-A3B` (`UD-Q2_K_XL` Dynamic 2-bit + `11.5 GB` Engram SSD Offload + MTP Speculative Decoding via `llama-server` Metal — `53–70 tok/s`, `64k` active context).
     - **Image Generation & Editing:** Apple MLX `mflux` (`Z-Image-Turbo` 4-bit & `FLUX.2 Klein Edit` 4-bit).
     - **Vision QA & OCR:** `qwen3-vl:8b`.
     - **Editorial & Social Hooks:** `gemma4:12b-mlx`.
     - **Video & Voice:** `mlx-whisper` + `HyperFrames` + `Edge-TTS` + `FFmpeg`.

3. **5 Strictly Isolated Domain Agents (`agents/*`) + SplitPulse Pro**
   - **Jobs (`/agent/jobs`):** India SDE-2 Discovery, Tailored PDF Resume Renderer & Zero-Popup Playwright Extension MCP Auto-Apply.
   - **App Dev (`/agent/appdev`):** Multi-Repo Kanban + Lean Local SDE-2 Coder (`hub/local_coder.py` with automatic `py_compile` syntax rollback guard).
   - **Video (`/agent/video`):** Programmatic Shorts/Reels, Karaoke Captions & CapCut Drafts.
   - **Social (`/agent/social`):** Instagram, YouTube & LinkedIn Draft Queue.
   - **Imaging (`/agent/imaging`):** Local Apple MLX Studio & Vision Inspector.

4. **Self-Healing 45s Watchdog & Zero-Internet Offline Mode (`hub/watchdog.py`)**
   - `launchd` runs `watchdog.py` every 45 seconds to auto-heal any stopped port/daemon and execute owner-verified `[REMOTE-RESTART]` GitHub Issue triggers.
   - When internet is disconnected, all agents switch in `0.0s` to **100% local M6 offline execution**.
