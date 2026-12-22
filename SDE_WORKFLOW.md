# 3-Tier Engineering OS: SDE-3 → SDE-2 → SDE-1

Aman's Mac (Apple M6 · 24 GB RAM) is configured as a 3-tier AI engineering stack so frontier cloud tokens are spent ONLY on high-leverage architecture & review, while local M6 GPU models and deterministic scripts do the bulk building and execution for **$0**.

| Tier | Who Runs It | Model / Runtime | Responsibility |
| :--- | :--- | :--- | :--- |
| **SDE-3 (Architect & Reviewer)** | Antigravity / Claude Pro / Gemini Pro (Cloud) | Frontier reasoning model | Designs system architecture, DB schemas, API contracts, writes `TASK.md` + acceptance tests, reviews `git diff`, fixes subtle bugs, saves lessons to `CLAUDE.md` / `local-memory`. |
| **SDE-2 (Local Builder)** | `sde2-worker` on Mac M6 (`$0`, unlimited tokens) | **`qwen3.6:27b-coding`** (`--coder`, 77.2% SWE-bench) or **`qwen3.5:9b-32k`** (`--fast`, 1–3s/turn, Chrome-safe) | Implements features, UI components, API routes, refactors, fixes failing tests, and answers novel form questions (`smart_answerer.py`). |
| **SDE-1 (Deterministic Scripts)** | Local CLI / Python / JS / Playwright | Zero LLM cost, sub-second, 100% repeatable | `job_engine.py`, `autofill_universal.js`, `job_discovery.py`, `pytest`, `npm test`, `py_compile`, `tsc`, `eslint`, FFmpeg/video pipelines. |

---

## How to Use It on ANY New App or Repo

1. **SDE-3 writes a clean `TASK.md`** in the repo with:
   - Goal & exact files to create/edit
   - Constraints (never break existing APIs, keep diffs small)
   - Exact SDE-1 verification command (e.g. `pytest -q` or `npm run build && npm test`)
2. **Delegate to SDE-2 in 1 command (runs locally on your M6 for `$0`):**
   ```bash
   # Heavy coding / app building (uses qwen3.6:27b-coding once downloaded):
   sde2-worker --coder --task TASK.md --verify "pytest -q"

   # Fast lightweight edit / while Chrome is running (uses qwen3.5:9b-32k):
   sde2-worker --fast --prompt "Add pagination to /api/jobs" --verify "pytest -q"
   ```
3. **SDE-1 verifies objectively** (`VERIFY_STATUS=PASS` or `FAIL`) and prints `git diff --stat`.
4. **SDE-3 reviews the diff** — if anything needs architectural polish or a tricky bug fix, SDE-3 guides/corrects it and records the rule so SDE-2 never repeats the mistake!
