# SDE-3 Task Spec: Job Applications CLI & HTML Dashboard (`dashboard.py`)

## Objective
Create `/Users/amanpareek/Desktop/job-apply-agent/dashboard.py` using Python 3 standard library only (`sqlite3`, `argparse`, `html`, `json`, `pathlib`, `datetime`). Do NOT install external packages and do NOT modify any existing files.

## Exact Public API (must pass `tests/test_dashboard.py`)
1. `ZERO_LOGIN_ATS = {"greenhouse", "ashby", "lever", "smartrecruiters", "workable"}`
2. `load_stats(db_path: str | Path) -> dict`:
   - Reads `jobs` table (`id, url, company, title, location, ats_vendor, score, liveness, status, updated_at`) from `db_path`.
   - Returns a dict with keys:
     - `total`: int (total rows)
     - `applied`: int (`status == 'applied'`)
     - `new`: int (`status == 'new'`)
     - `skipped`: int (`status == 'skipped'`)
     - `ready_zero_login`: int (`status == 'new'` AND `lower(ats_vendor) in ZERO_LOGIN_ATS` AND `liveness in ('open', 'unchecked')`)
     - `by_ats`: dict[str, int] (counts grouped by `ats_vendor or 'unknown'`, sorted descending by count)
     - `recent_applied`: list[dict] (up to 20 rows where `status == 'applied'`, ordered by `updated_at DESC`, each containing `id, company, title, location, ats_vendor, url, updated_at`)
     - `top_queued`: list[dict] (up to 30 rows where `status == 'new'`, ordered by zero-login first then `score DESC`, each containing `id, company, title, location, ats_vendor, score, url`)
3. `render_cli(stats: dict) -> str`:
   - Returns a clean multi-line terminal summary containing counts (`Total`, `Applied`, `Ready Zero-Login`), ATS breakdown, and recent applied jobs.
4. `render_html(stats: dict) -> str`:
   - Returns a complete, self-contained dark-mode HTML5 document (`<!DOCTYPE html>...`) with:
     - KPI cards (`Total`, `Applied`, `Ready Zero-Login`, `ATS Platforms`)
     - Visual CSS bar chart of `by_ats`
     - Searchable table (client-side `<input id="search">` JS filter) of `recent_applied` and `top_queued` jobs with clickable links (`target="_blank" rel="noopener noreferrer"`).
     - **Security:** Escape ALL dynamic DB fields (`company`, `title`, `location`, `ats_vendor`, `url`) with `html.escape(..., quote=True)` so `<script>` injection is impossible.
5. CLI Entrypoint (`main()`):
   - `--db` (default `data/jobs.db`)
   - `--cli` (flag: print `render_cli(stats)`)
   - `--html <path>` (optional output path: write `render_html(stats)` to `<path>`, creating parent dirs if needed, and print confirmation)
   - `--json` (flag: print `json.dumps(stats, indent=2)`)
   - If no mode flag is passed, default to printing `--cli`.

## Acceptance Test (SDE-1 Verification)
Run:
```bash
python3 tests/test_dashboard.py && python3 dashboard.py --cli && python3 dashboard.py --html data/dashboard.html
```
All assertions must pass with exit code 0.
