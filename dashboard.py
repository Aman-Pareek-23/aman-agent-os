#!/usr/bin/env python3
"""Interactive Job Applications Command Center: CLI summary, HTML report, and live Apply server."""

from __future__ import annotations

import argparse
import html
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parent
ZERO_LOGIN_ATS = {"greenhouse", "ashby", "lever", "smartrecruiters", "workable"}
VENV_PYTHON = ROOT_DIR / "smart-job-apply-mcp" / ".venv" / "bin" / "python"
JOB_ENGINE = ROOT_DIR / "job_engine.py"


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    s = str(ts).strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None


def _is_recent_hours(row: dict[str, Any], hours: int = 24) -> bool:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=hours)
    for key in ("posted_at", "discovered_at", "updated_at"):
        dt = _parse_iso(row.get(key))
        if dt is not None:
            return dt >= cutoff
    return False


def load_stats(db_path: str | Path) -> dict[str, Any]:
    """Load aggregated stats and job rows from the SQLite jobs table."""
    db_path = Path(db_path).resolve()
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    cur.execute("SELECT COUNT(*) FROM jobs")
    total = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM jobs WHERE status = 'applied'")
    applied = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM jobs WHERE status = 'new'")
    new = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM jobs WHERE status = 'skipped'")
    skipped = cur.fetchone()[0]

    cur.execute(
        """
        SELECT COUNT(*) FROM jobs
        WHERE status = 'new'
          AND lower(ats_vendor) IN (SELECT value FROM json_each(?))
          AND liveness IN ('open', 'unchecked')
        """,
        (json.dumps(list(ZERO_LOGIN_ATS)),),
    )
    ready_zero_login = cur.fetchone()[0]

    cur.execute(
        """
        SELECT COALESCE(NULLIF(ats_vendor, ''), 'unknown') AS vendor, COUNT(*) AS cnt
        FROM jobs
        GROUP BY COALESCE(NULLIF(ats_vendor, ''), 'unknown')
        ORDER BY cnt DESC
        """
    )
    by_ats_raw = {row["vendor"]: row["cnt"] for row in cur.fetchall()}
    by_ats = dict(sorted(by_ats_raw.items(), key=lambda x: -x[1]))

    cur.execute(
        """
        SELECT id, company, title, location, ats_vendor, score, url, posted_at,
               discovered_at, updated_at, liveness, status, notes
        FROM jobs
        WHERE status = 'applied'
        ORDER BY updated_at DESC
        LIMIT 50
        """
    )
    recent_applied = [dict(row) for row in cur.fetchall()]

    cur.execute(
        """
        SELECT id, company, title, location, ats_vendor, score, url, posted_at,
               discovered_at, updated_at, liveness, status, notes
        FROM jobs
        WHERE status = 'new'
        ORDER BY
            CASE WHEN lower(ats_vendor) IN (SELECT value FROM json_each(?)) THEN 0 ELSE 1 END,
            score DESC,
            updated_at DESC
        """,
        (json.dumps(list(ZERO_LOGIN_ATS)),),
    )
    top_queued_raw = [dict(row) for row in cur.fetchall()]
    for r in top_queued_raw:
        r["ats_vendor"] = r.get("ats_vendor") or "unknown"
        r["zero_login"] = r["ats_vendor"].lower() in ZERO_LOGIN_ATS
        r["is_recent_24h"] = _is_recent_hours(r, 24)

    top_queued = [
        {
            "id": r["id"],
            "company": r["company"],
            "title": r["title"],
            "location": r["location"],
            "ats_vendor": r["ats_vendor"],
            "score": r["score"],
            "url": r["url"],
            "posted_at": r.get("posted_at") or "",
            "liveness": r.get("liveness") or "unchecked",
            "notes": r.get("notes") or "",
            "zero_login": r["zero_login"],
            "is_recent_24h": r["is_recent_24h"],
        }
        for r in top_queued_raw[:150]
    ]

    cur.execute(
        """
        SELECT id, company, title, location, ats_vendor, score, url, posted_at,
               discovered_at, updated_at, liveness, status, notes
        FROM jobs
        WHERE status NOT IN ('new', 'applied')
        ORDER BY updated_at DESC
        LIMIT 80
        """
    )
    other_jobs = [dict(row) for row in cur.fetchall()]
    for r in other_jobs:
        r["ats_vendor"] = r.get("ats_vendor") or "unknown"
        r["zero_login"] = r["ats_vendor"].lower() in ZERO_LOGIN_ATS
        r["is_recent_24h"] = _is_recent_hours(r, 24)

    recent_24h_count = sum(1 for r in top_queued_raw if r["is_recent_24h"])

    con.close()

    return {
        "total": total,
        "applied": applied,
        "new": new,
        "skipped": skipped,
        "ready_zero_login": ready_zero_login,
        "recent_24h": recent_24h_count,
        "by_ats": by_ats,
        "recent_applied": recent_applied,
        "top_queued": top_queued,
        "other_jobs": other_jobs,
    }


def render_cli(stats: dict[str, Any]) -> str:
    """Render a clean terminal summary."""
    lines = [
        "=" * 56,
        "JOB APPLICATIONS DASHBOARD",
        f"Total: {stats['total']:,} | Applied: {stats['applied']:,} | New: {stats['new']:,}",
        f"Skipped: {stats['skipped']:,} | Ready Zero-Login: {stats['ready_zero_login']:,} | <24h: {stats.get('recent_24h', 0):,}",
        "=" * 56,
    ]

    if stats["by_ats"]:
        lines.append("\nATS Breakdown:")
        for vendor, count in stats["by_ats"].items():
            pct = (count / stats["total"]) * 100 if stats["total"] else 0
            bar = "#" * int(pct / 2)
            lines.append(f"  {vendor:18} {count:5,} ({pct:5.1f}%) [{bar}]")

    lines.append("\nRecent Applied Jobs:")
    for job in stats["recent_applied"][:5]:
        lines.append(
            f"  • {job['company']} — {job['title']} | {job['location']} ({job['ats_vendor']})"
        )

    return "\n".join(lines)


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def render_html(stats: dict[str, Any], live_mode: bool = False) -> str:
    """Render the dark-mode Job Command Center with live Apply buttons, batch controls, and console."""
    ats_items = list(stats["by_ats"].items())
    max_count = max(ats_items, key=lambda x: x[1])[1] if ats_items else 1

    bar_items = []
    for vendor, count in ats_items:
        w = max(5, int((count / max_count) * 100)) if max_count else 0
        v_esc = _esc(vendor)
        bar_items.append(
            f'<div class="bar-row" data-ats="{v_esc}" onclick="toggleAtsFilter(\'{v_esc}\')" title="Click to filter by {v_esc}">'
            f'<span class="bar-label">{v_esc}</span>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{w}%;">{count:,}</div></div>'
            f"</div>"
        )
    bars_html = "\n".join(bar_items)

    queued_rows = []
    for job in stats["top_queued"]:
        jid = int(job["id"])
        vendor = job.get("ats_vendor") or "unknown"
        is_zl = vendor.lower() in ZERO_LOGIN_ATS
        is_24h = bool(job.get("is_recent_24h"))
        score_val = job.get("score")
        score_str = f"{score_val:.0f}" if isinstance(score_val, (int, float)) else _esc(score_val)
        badges = []
        if is_zl:
            badges.append('<span class="badge badge-zl">⚡ Zero-Login</span>')
        else:
            badges.append('<span class="badge badge-login">🔐 Login</span>')
        if is_24h:
            badges.append('<span class="badge badge-24h">🔥 &lt;24h</span>')
        badges_html = " ".join(badges)
        queued_rows.append(
            f'<tr data-id="{jid}" data-status="new" data-ats="{_esc(vendor.lower())}" '
            f'data-zl="{"1" if is_zl else "0"}" data-recent="{"1" if is_24h else "0"}">'
            f'<td class="col-chk"><input type="checkbox" class="job-chk" value="{jid}" onchange="updateSelectedBar()"></td>'
            f'<td class="col-id">#{jid}</td>'
            f'<td><div class="company-cell"><a href="{_esc(job.get("url", ""))}" target="_blank" rel="noopener noreferrer">{_esc(job.get("company", ""))}</a></div>'
            f'<div class="badges-row">{badges_html}</div></td>'
            f'<td class="title-cell"><a href="{_esc(job.get("url", ""))}" target="_blank" rel="noopener noreferrer">{_esc(job.get("title", ""))}</a></td>'
            f'<td>{_esc(job.get("location", ""))}</td>'
            f'<td><span class="score-pill">{score_str}</span></td>'
            f'<td><span class="ats-pill">{_esc(vendor)}</span></td>'
            f'<td class="actions-cell">'
            f'<button class="btn btn-apply" data-apply-btn="{jid}" onclick="applyOne({jid}, true)" title="Auto-fill &amp; submit this job">⚡ Apply</button>'
            f'<button class="btn btn-fill" onclick="applyOne({jid}, false)" title="Auto-fill without clicking final submit">📝 Fill</button>'
            f'<button class="btn btn-skip" onclick="markJob({jid}, \'skipped\')" title="Skip this job">⏭</button>'
            f"</td>"
            f"</tr>"
        )

    recent_rows = []
    for job in stats["recent_applied"]:
        jid = int(job["id"])
        vendor = job.get("ats_vendor") or "unknown"
        recent_rows.append(
            f'<tr data-id="{jid}" data-status="applied" data-ats="{_esc(vendor.lower())}">'
            f'<td class="col-id">#{jid}</td>'
            f'<td><a href="{_esc(job.get("url", ""))}" target="_blank" rel="noopener noreferrer">{_esc(job.get("company", ""))}</a></td>'
            f'<td><a href="{_esc(job.get("url", ""))}" target="_blank" rel="noopener noreferrer">{_esc(job.get("title", ""))}</a></td>'
            f'<td>{_esc(job.get("location", ""))}</td>'
            f'<td><span class="ats-pill">{_esc(vendor)}</span></td>'
            f'<td>{_esc(str(job.get("updated_at") or "")[:19])}</td>'
            f'<td class="actions-cell">'
            f'<span class="badge badge-applied">✓ Applied</span>'
            f'<button class="btn btn-ghost" onclick="markJob({jid}, \'new\')" title="Move back to Ready queue">↩</button>'
            f"</td>"
            f"</tr>"
        )

    other_rows = []
    for job in stats.get("other_jobs", []):
        jid = int(job["id"])
        vendor = job.get("ats_vendor") or "unknown"
        st = job.get("status") or "skipped"
        other_rows.append(
            f'<tr data-id="{jid}" data-status="{_esc(st)}" data-ats="{_esc(vendor.lower())}">'
            f'<td class="col-id">#{jid}</td>'
            f'<td><a href="{_esc(job.get("url", ""))}" target="_blank" rel="noopener noreferrer">{_esc(job.get("company", ""))}</a></td>'
            f'<td>{_esc(job.get("title", ""))}</td>'
            f'<td>{_esc(job.get("location", ""))}</td>'
            f'<td><span class="ats-pill">{_esc(vendor)}</span></td>'
            f'<td><span class="badge badge-muted">{_esc(st)}</span></td>'
            f'<td class="actions-cell">'
            f'<button class="btn btn-apply" onclick="applyOne({jid}, true)">⚡ Apply</button>'
            f'<button class="btn btn-ghost" onclick="markJob({jid}, \'new\')" title="Restore to queue">↩ Restore</button>'
            f"</td>"
            f"</tr>"
        )

    live_flag_js = "true" if live_mode else "false"
    static_banner = (
        ""
        if live_mode
        else '<div id="staticBanner" class="banner-warn">Static HTML snapshot — start the live server (<code>./dashboard.py --serve</code>) and open <a href="http://127.0.0.1:8787">http://127.0.0.1:8787</a> to trigger real Apply buttons.</div>'
    )

    return f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="AmanAgent">
<meta name="theme-color" content="#0b1120">
<link rel="manifest" href="/manifest.json">
<title>AmanAgent — Job Apply &amp; AI Command Center</title>
<style>
  :root {{
    --bg: #0b1120;
    --surface: #111827;
    --card: #1e293b;
    --card-hover: #263449;
    --border: #334155;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --primary: #3b82f6;
    --primary-hover: #2563eb;
    --success: #22c55e;
    --success-hover: #16a34a;
    --purple: #a855f7;
    --amber: #f59e0b;
    --danger: #ef4444;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    padding: 20px 24px 120px;
    line-height: 1.45;
  }}
  code {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; background: #0f172a; padding: 2px 6px; border-radius: 4px; font-size: 12px; }}
  a {{ color: #60a5fa; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}

  /* Header */
  .header {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 12px; margin-bottom: 18px; padding-bottom: 14px; border-bottom: 1px solid var(--border);
  }}
  .header-title h1 {{ font-size: 22px; margin: 0; color: #fff; display: flex; align-items: center; gap: 10px; }}
  .header-sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
  .header-right {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
  .status-pill {{
    display: inline-flex; align-items: center; gap: 8px; padding: 6px 12px;
    border-radius: 999px; font-size: 12px; font-weight: 600;
    background: #0f172a; border: 1px solid var(--border); color: var(--muted);
  }}
  .status-pill.running {{ border-color: var(--amber); color: #fde68a; background: rgba(245,158,11,.12); }}
  .dot {{ width: 8px; height: 8px; border-radius: 50%; background: var(--success); }}
  .status-pill.running .dot {{ background: var(--amber); animation: pulse 1s infinite; }}
  @keyframes pulse {{ 0%,100% {{ opacity: 1; }} 50% {{ opacity: .25; }} }}

  .banner-warn {{
    background: rgba(245,158,11,.12); border: 1px solid rgba(245,158,11,.4);
    color: #fde68a; padding: 10px 14px; border-radius: 8px; margin-bottom: 16px; font-size: 13px;
  }}

  /* KPI Grid */
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 14px; margin-bottom: 18px; }}
  .card {{ background: var(--card); border: 1px solid rgba(51,65,85,.7); border-radius: 10px; padding: 14px 16px; }}
  .kpi-label {{ font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; font-weight: 600; }}
  .kpi-value {{ font-size: 28px; font-weight: 800; margin-top: 4px; font-variant-numeric: tabular-nums; }}

  /* Command Bar */
  .cmd-panel {{
    background: linear-gradient(135deg, #1e293b 0%, #172033 100%);
    border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
    margin-bottom: 18px; display: flex; flex-direction: column; gap: 12px;
  }}
  .cmd-row {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
  .cmd-input {{
    flex: 1; min-width: 190px; padding: 8px 12px; border-radius: 7px;
    border: 1px solid var(--border); background: #0f172a; color: var(--text); font-size: 13px;
  }}
  .cmd-input:focus {{ outline: none; border-color: var(--primary); }}

  /* Buttons */
  .btn {{
    display: inline-flex; align-items: center; gap: 5px;
    border: 1px solid transparent; border-radius: 7px; padding: 7px 12px;
    font-size: 12px; font-weight: 600; cursor: pointer; transition: all .15s;
    color: #fff; background: #334155; white-space: nowrap;
  }}
  .btn:hover {{ filter: brightness(1.12); transform: translateY(-1px); }}
  .btn:disabled {{ opacity: .45; cursor: not-allowed; transform: none; }}
  .btn-apply {{ background: var(--success); color: #052e16; font-weight: 700; padding: 5px 10px; }}
  .btn-apply:hover {{ background: var(--success-hover); color: #fff; }}
  .btn-fill {{ background: #1d4ed8; color: #dbeafe; padding: 5px 9px; }}
  .btn-skip {{ background: transparent; border-color: var(--border); color: var(--muted); padding: 5px 8px; }}
  .btn-skip:hover {{ border-color: var(--danger); color: #fca5a5; }}
  .btn-primary {{ background: var(--primary); }}
  .btn-purple {{ background: #7e22ce; }}
  .btn-amber {{ background: #b45309; }}
  .btn-danger {{ background: var(--danger); }}
  .btn-ghost {{ background: transparent; border-color: var(--border); color: var(--text); padding: 5px 9px; }}

  /* Bar chart */
  .bar-chart {{ margin-bottom: 18px; background: var(--card); border: 1px solid rgba(51,65,85,.7); padding: 14px 16px; border-radius: 10px; }}
  .bar-chart-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }}
  .bar-chart h2 {{ margin: 0; font-size: 15px; color: #fff; }}
  .bar-row {{ display: flex; align-items: center; gap: 8px; margin: 5px 0; cursor: pointer; padding: 2px 4px; border-radius: 6px; }}
  .bar-row:hover, .bar-row.active {{ background: rgba(59,130,246,.15); }}
  .bar-label {{ width: 135px; font-size: 12px; color: var(--text); font-family: ui-monospace, Menlo, monospace; }}
  .bar-track {{ flex: 1; background: #0f172a; height: 20px; border-radius: 999px; overflow: hidden; }}
  .bar-fill {{ background: linear-gradient(90deg, #3b82f6, #6366f1); height: 100%; display: flex; align-items: center; padding-left: 8px; font-size: 11px; color: #fff; font-weight: 700; }}

  /* Filters & Tabs */
  .toolbar {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 12px; }}
  .tabs {{ display: inline-flex; background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 3px; gap: 3px; }}
  .tab {{
    background: transparent; border: none; color: var(--muted); padding: 6px 12px;
    border-radius: 6px; font-size: 12px; font-weight: 600; cursor: pointer;
  }}
  .tab.active {{ background: var(--primary); color: #fff; }}
  #search {{
    flex: 1; min-width: 240px; padding: 8px 12px; border: 1px solid var(--border);
    border-radius: 8px; background: var(--card); color: var(--text); font-size: 13px;
  }}
  .toggle-chip {{
    display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600;
    padding: 6px 10px; border-radius: 8px; background: var(--card); border: 1px solid var(--border);
    cursor: pointer; user-select: none; color: var(--muted);
  }}
  .toggle-chip.active {{ border-color: var(--purple); color: #e9d5ff; background: rgba(168,85,247,.16); }}
  .selected-bar {{
    display: none; align-items: center; justify-content: space-between;
    background: rgba(34,197,94,.12); border: 1px solid rgba(34,197,94,.45);
    padding: 8px 14px; border-radius: 8px; margin-bottom: 12px; font-size: 13px;
  }}
  .selected-bar.show {{ display: flex; }}

  /* Tables */
  .table-wrap {{ overflow-x: auto; border-radius: 10px; border: 1px solid var(--border); background: var(--card); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ padding: 9px 11px; text-align: left; border-bottom: 1px solid rgba(51,65,85,.7); vertical-align: middle; }}
  th {{ background: #162032; color: #cbd5e1; font-weight: 600; font-size: 11px; text-transform: uppercase; letter-spacing: .05em; }}
  tbody tr:hover {{ background: var(--card-hover); }}
  .col-chk {{ width: 32px; text-align: center; }}
  .col-id {{ width: 58px; color: var(--muted); font-family: ui-monospace, Menlo, monospace; font-size: 12px; }}
  .company-cell {{ font-weight: 700; font-size: 13px; }}
  .title-cell {{ max-width: 320px; }}
  .badges-row {{ margin-top: 3px; display: flex; gap: 4px; flex-wrap: wrap; }}
  .badge {{ display: inline-block; padding: 1px 6px; border-radius: 999px; font-size: 10px; font-weight: 700; }}
  .badge-zl {{ background: rgba(168,85,247,.2); color: #d8b4fe; border: 1px solid rgba(168,85,247,.4); }}
  .badge-login {{ background: rgba(148,163,184,.15); color: #cbd5e1; }}
  .badge-24h {{ background: rgba(245,158,11,.2); color: #fcd34d; border: 1px solid rgba(245,158,11,.4); }}
  .badge-applied {{ background: rgba(34,197,94,.2); color: #86efac; border: 1px solid rgba(34,197,94,.4); padding: 3px 8px; font-size: 11px; }}
  .badge-muted {{ background: rgba(148,163,184,.15); color: #94a3b8; padding: 2px 7px; }}
  .score-pill {{ background: #0f172a; border: 1px solid var(--border); padding: 2px 7px; border-radius: 6px; font-weight: 700; font-family: ui-monospace, Menlo, monospace; font-size: 12px; color: #93c5fd; }}
  .ats-pill {{ background: #0f172a; padding: 2px 7px; border-radius: 6px; font-size: 11px; font-family: ui-monospace, Menlo, monospace; color: #cbd5e1; }}
  .actions-cell {{ display: flex; gap: 6px; align-items: center; white-space: nowrap; }}
  .section-panel {{ display: none; }}
  .section-panel.active {{ display: block; }}

  /* Live Console Drawer */
  .console-drawer {{
    position: fixed; left: 16px; right: 16px; bottom: 12px; z-index: 50;
    background: #090e1a; border: 1px solid var(--border); border-radius: 10px;
    box-shadow: 0 -6px 28px rgba(0,0,0,.55); overflow: hidden;
  }}
  .console-head {{
    display: flex; align-items: center; justify-content: space-between;
    padding: 8px 14px; background: #111827; cursor: pointer; font-size: 12px; font-weight: 700;
  }}
  .console-body {{
    max-height: 220px; overflow-y: auto; padding: 10px 14px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 11.5px; color: #cbd5e1; white-space: pre-wrap; display: none;
  }}
  .console-drawer.open .console-body {{ display: block; }}
  .toast {{
    position: fixed; top: 18px; right: 20px; z-index: 100;
    background: #1e293b; border: 1px solid var(--primary); color: #fff;
    padding: 10px 16px; border-radius: 8px; font-size: 13px; font-weight: 600;
    box-shadow: 0 8px 24px rgba(0,0,0,.5); display: none;
  }}
  .toast.show {{ display: block; }}
</style>
</head>
<body>

<div class="header">
  <div class="header-title">
    <h1>⚡ Job Apply Command Center</h1>
    <div class="header-sub">Strict India SDE-2 Backend • Local Deterministic Playwright Engine + Live Apply Controls</div>
  </div>
  <div class="header-right">
    <div id="statusPill" class="status-pill"><span class="dot"></span><span id="statusText">Idle — Ready</span></div>
    <button id="stopBtn" class="btn btn-danger" style="display:none;" onclick="stopTask()">⏹ Stop</button>
    <button class="btn btn-ghost" onclick="refreshData()">🔄 Refresh</button>
  </div>
</div>

{static_banner}

<div class="grid">
  <div class="card"><div class="kpi-label">Total Discovered</div><div class="kpi-value" id="kpiTotal">{stats['total']:,}</div></div>
  <div class="card"><div class="kpi-label">Applied</div><div class="kpi-value" id="kpiApplied" style="color:var(--success)">{stats['applied']:,}</div></div>
  <div class="card"><div class="kpi-label">Ready Zero-Login</div><div class="kpi-value" id="kpiZeroLogin" style="color:var(--purple)">{stats['ready_zero_login']:,}</div></div>
  <div class="card"><div class="kpi-label">Fresh &lt;24h Queue</div><div class="kpi-value" id="kpiRecent24h" style="color:var(--amber)">{stats.get('recent_24h', 0):,}</div></div>
  <div class="card"><div class="kpi-label">ATS Platforms</div><div class="kpi-value" id="kpiAts">{len(stats['by_ats'])}</div></div>
</div>

<!-- Universal SDE-3 -> SDE-2 -> SDE-1 Prompt Bar -->
<div class="cmd-panel" style="border-color:rgba(168,85,247,.5);background:linear-gradient(135deg,#1b1736 0%,#172033 100%);">
  <div class="cmd-row" style="justify-content:space-between;">
    <strong style="font-size:13px;color:#e9d5ff;">🧠 Universal Agent Prompt (Desktop &amp; Phone → SDE-3 / SDE-2 / SDE-1)</strong>
    <select id="tierSelect" class="cmd-input" style="flex:0 0 auto;max-width:250px;padding:5px 10px;font-size:12px;">
      <option value="sde3">🧠 SDE-3 (Antigravity SDK → SDE-2 → SDE-1)</option>
      <option value="sde2">🤖 SDE-2 (Local M6 Qwen 27B, $0)</option>
      <option value="sde2-fast">⚡ SDE-2 Fast (Local M6 Qwen 9B, $0)</option>
      <option value="auto">✨ Auto Route</option>
    </select>
  </div>
  <div class="cmd-row">
    <input type="text" id="promptInput" class="cmd-input" placeholder="Give ANY task (e.g. 'Apply to 3 Microsoft Noida roles and fix any ATS issues', 'Build a script...', 'Summarize my inbox')..." onkeydown="if(event.key==='Enter') runUniversalPrompt()">
    <button class="btn btn-purple" onclick="runUniversalPrompt()">▶ Send Prompt</button>
  </div>
</div>

<!-- One-Click Apply & Discovery Command Bar -->
<div class="cmd-panel">
  <div class="cmd-row">
    <button class="btn btn-apply" onclick="runAutopilot({{count:5, no_login_only:true, recent_hours:72, discover:true}})">⚡ Auto-Apply 5 (Fresh 72h)</button>
    <button class="btn btn-primary" onclick="runAutopilot({{count:10, no_login_only:true, discover:false}})">🚀 Auto-Apply 10 (Zero-Login)</button>
    <button class="btn btn-purple" onclick="runDiscover({{recent_hours:24}})">🔍 Discover &lt;24h</button>
    <button class="btn btn-purple" onclick="runDiscover({{recent_hours:168}})">🌐 Discover Fresh (7d)</button>
    <button class="btn btn-amber" onclick="runDiscover({{linkedin:true}})">💼 LinkedIn India Scan</button>
    <button class="btn btn-ghost" onclick="runAutopilot({{count:5, no_login_only:true, dry_run:true}})">🧪 Dry-Run 5 (No Submit)</button>
  </div>
  <div class="cmd-row">
    <input type="text" id="companyInput" class="cmd-input" placeholder="Company (e.g. Microsoft Noida, Stripe, MongoDB, DoorDash, Okta)...">
    <input type="text" id="locationInput" class="cmd-input" style="max-width:170px;min-width:120px;" placeholder="City (optional)">
    <button class="btn btn-purple" onclick="findCompany()">🔍 Find Company</button>
    <button class="btn btn-primary" onclick="applyByCompany()">🎯 Discover &amp; Apply</button>
    <input type="text" id="urlInput" class="cmd-input" placeholder="Paste any India job URL to auto-fill &amp; apply...">
    <button class="btn btn-apply" onclick="applyByUrl(true)">⚡ Apply URL</button>
    <button class="btn btn-fill" onclick="applyByUrl(false)">📝 Fill URL</button>
  </div>
</div>

<div class="bar-chart">
  <div class="bar-chart-head">
    <h2>Applications by ATS Platform <span style="font-size:11px;color:var(--muted);font-weight:400;">(click a bar to filter)</span></h2>
    <button id="clearAtsBtn" class="btn btn-ghost" style="display:none;padding:3px 8px;font-size:11px;" onclick="toggleAtsFilter('')">Clear ATS Filter</button>
  </div>
  <div id="atsBars">{bars_html}</div>
</div>

<div class="toolbar">
  <div class="tabs">
    <button class="tab active" data-tab="queued" onclick="switchTab('queued')">Ready to Apply (<span id="tabQueuedCnt">{stats['new']:,}</span>)</button>
    <button class="tab" data-tab="applied" onclick="switchTab('applied')">Applied (<span id="tabAppliedCnt">{stats['applied']:,}</span>)</button>
    <button class="tab" data-tab="other" onclick="switchTab('other')">Skipped / Other (<span id="tabOtherCnt">{stats['skipped']:,}</span>)</button>
  </div>
  <input type="text" id="search" placeholder="Filter by company, title, location, or ATS...">
  <label id="chipZl" class="toggle-chip" onclick="toggleChip('zl')">⚡ Zero-Login Only</label>
  <label id="chip24h" class="toggle-chip" onclick="toggleChip('24h')">🔥 &lt;24h Only</label>
</div>

<div id="selectedBar" class="selected-bar">
  <span><strong id="selectedCount">0</strong> jobs selected</span>
  <div style="display:flex;gap:8px;">
    <button class="btn btn-apply" onclick="applySelected(true)">⚡ Apply Selected (Auto-Submit)</button>
    <button class="btn btn-fill" onclick="applySelected(false)">📝 Fill Selected (Review First)</button>
    <button class="btn btn-ghost" onclick="clearSelection()">Clear</button>
  </div>
</div>

<!-- Ready Queue -->
<div id="panel-queued" class="section-panel active">
  <div class="table-wrap">
    <table id="queued">
      <thead>
        <tr>
          <th class="col-chk"><input type="checkbox" id="chkAll" onchange="toggleAllVisible(this.checked)"></th>
          <th>ID</th>
          <th>Company</th>
          <th>Title</th>
          <th>Location</th>
          <th>Score</th>
          <th>ATS</th>
          <th>Actions</th>
        </tr>
      </thead>
      <tbody id="queuedBody">{"".join(queued_rows)}</tbody>
    </table>
  </div>
</div>

<!-- Applied -->
<div id="panel-applied" class="section-panel">
  <div class="table-wrap">
    <table id="recent">
      <thead>
        <tr><th>ID</th><th>Company</th><th>Title</th><th>Location</th><th>ATS</th><th>Applied At</th><th>Status</th></tr>
      </thead>
      <tbody id="recentBody">{"".join(recent_rows)}</tbody>
    </table>
  </div>
</div>

<!-- Skipped / Other -->
<div id="panel-other" class="section-panel">
  <div class="table-wrap">
    <table id="other">
      <thead>
        <tr><th>ID</th><th>Company</th><th>Title</th><th>Location</th><th>ATS</th><th>Status</th><th>Actions</th></tr>
      </thead>
      <tbody id="otherBody">{"".join(other_rows)}</tbody>
    </table>
  </div>
</div>

<!-- Live Console Drawer -->
<div id="consoleDrawer" class="console-drawer">
  <div class="console-head" onclick="toggleConsole()">
    <span id="consoleTitle">🖥 Live Agent Console (click to expand)</span>
    <span style="display:flex;gap:8px;">
      <span id="consoleMeta" style="color:var(--muted);font-weight:400;">Idle</span>
    </span>
  </div>
  <div id="consoleBody" class="console-body">Ready. Click any ⚡ Apply button or batch action above to run the agent live.</div>
</div>

<div id="toast" class="toast"></div>

<script>
const LIVE_MODE = {live_flag_js};
const ZERO_LOGIN = new Set(["greenhouse", "ashby", "lever", "smartrecruiters", "workable"]);
let filterZl = false;
let filter24h = false;
let filterAts = "";
let activeTab = "queued";
let pollTimer = null;
let wasRunning = false;

function esc(s) {{
  return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
}}

function showToast(msg, isError=false) {{
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.style.borderColor = isError ? "#ef4444" : "#22c55e";
  t.classList.add("show");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => t.classList.remove("show"), 3500);
}}

function switchTab(tab) {{
  activeTab = tab;
  document.querySelectorAll(".tab").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".section-panel").forEach(p => p.classList.remove("active"));
  document.getElementById("panel-" + tab).classList.add("active");
  applyFilters();
}}

function toggleChip(kind) {{
  if (kind === "zl") {{
    filterZl = !filterZl;
    document.getElementById("chipZl").classList.toggle("active", filterZl);
  }} else if (kind === "24h") {{
    filter24h = !filter24h;
    document.getElementById("chip24h").classList.toggle("active", filter24h);
  }}
  applyFilters();
}}

function toggleAtsFilter(vendor) {{
  const v = (vendor || "").toLowerCase();
  filterAts = (filterAts === v) ? "" : v;
  document.querySelectorAll(".bar-row").forEach(el => {{
    el.classList.toggle("active", el.dataset.ats.toLowerCase() === filterAts && filterAts !== "");
  }});
  document.getElementById("clearAtsBtn").style.display = filterAts ? "inline-flex" : "none";
  applyFilters();
}}

function applyFilters() {{
  const q = (document.getElementById("search").value || "").toLowerCase().trim();
  document.querySelectorAll("#queuedBody tr, #recentBody tr, #otherBody tr").forEach(row => {{
    let ok = true;
    if (q && !row.textContent.toLowerCase().includes(q)) ok = false;
    if (filterAts && (row.dataset.ats || "") !== filterAts) ok = false;
    if (row.parentElement.id === "queuedBody") {{
      if (filterZl && row.dataset.zl !== "1") ok = false;
      if (filter24h && row.dataset.recent !== "1") ok = false;
    }}
    row.style.display = ok ? "" : "none";
  }});
}}

document.getElementById("search").addEventListener("input", applyFilters);

function updateSelectedBar() {{
  const checked = Array.from(document.querySelectorAll(".job-chk:checked"));
  document.getElementById("selectedCount").textContent = checked.length;
  document.getElementById("selectedBar").classList.toggle("show", checked.length > 0);
}}

function toggleAllVisible(checked) {{
  document.querySelectorAll("#queuedBody tr").forEach(row => {{
    if (row.style.display !== "none") {{
      const chk = row.querySelector(".job-chk");
      if (chk) chk.checked = checked;
    }}
  }});
  updateSelectedBar();
}}

function clearSelection() {{
  document.querySelectorAll(".job-chk").forEach(c => c.checked = false);
  const all = document.getElementById("chkAll");
  if (all) all.checked = false;
  updateSelectedBar();
}}

function toggleConsole(forceOpen) {{
  const d = document.getElementById("consoleDrawer");
  if (typeof forceOpen === "boolean") d.classList.toggle("open", forceOpen);
  else d.classList.toggle("open");
}}

async function apiPost(path, payload) {{
  if (!LIVE_MODE && location.protocol === "file:") {{
    showToast("Open http://127.0.0.1:8787 (./dashboard.py --serve) to use live Apply buttons!", true);
    return null;
  }}
  const res = await fetch(path, {{
    method: "POST",
    headers: {{"Content-Type": "application/json"}},
    body: JSON.stringify(payload || {{}})
  }});
  const data = await res.json();
  if (!res.ok) {{
    showToast(data.error || "Request failed", true);
    return null;
  }}
  return data;
}}

async function applyOne(jobId, submit) {{
  const r = await apiPost("/api/apply", {{job_id: jobId, submit: submit}});
  if (r) {{
    showToast((submit ? "⚡ Applying to #" : "📝 Filling #") + jobId + "...");
    toggleConsole(true);
    pollTask();
  }}
}}

async function applySelected(submit) {{
  const ids = Array.from(document.querySelectorAll(".job-chk:checked")).map(c => Number(c.value));
  if (!ids.length) return;
  const r = await apiPost("/api/apply", {{job_ids: ids, submit: submit}});
  if (r) {{
    showToast("⚡ Started batch for " + ids.length + " selected jobs!");
    clearSelection();
    toggleConsole(true);
    pollTask();
  }}
}}

async function findCompany() {{
  const company = (document.getElementById("companyInput").value || "").trim();
  const location = (document.getElementById("locationInput").value || "").trim();
  if (!company) {{ showToast("Enter a company name first", true); return; }}
  const r = await apiPost("/api/discover", {{company: company, location: location}});
  if (r) {{
    showToast("🔍 Searching live India jobs for " + company + (location ? " (" + location + ")" : "") + "...");
    toggleConsole(true);
    pollTask();
  }}
}}

async function applyByCompany() {{
  const company = (document.getElementById("companyInput").value || "").trim();
  const location = (document.getElementById("locationInput").value || "").trim();
  if (!company) {{ showToast("Enter a company name first", true); return; }}
  const r = await apiPost("/api/autopilot", {{company: company, location: location, count: 3, discover: true}});
  if (r) {{
    showToast("🎯 Discovering & applying to " + company + (location ? " (" + location + ")" : "") + "...");
    toggleConsole(true);
    pollTask();
  }}
}}

async function applyByUrl(submit) {{
  const url = (document.getElementById("urlInput").value || "").trim();
  if (!url || !url.startsWith("http")) {{ showToast("Paste a valid https:// career URL", true); return; }}
  const r = await apiPost("/api/apply", {{url: url, submit: submit}});
  if (r) {{
    showToast((submit ? "⚡ Applying to URL..." : "📝 Filling URL..."));
    toggleConsole(true);
    pollTask();
  }}
}}

async function runUniversalPrompt() {{
  const prompt = (document.getElementById("promptInput").value || "").trim();
  const tier = document.getElementById("tierSelect").value || "sde3";
  if (!prompt) {{ showToast("Type a prompt first", true); return; }}
  const r = await apiPost("/api/prompt", {{prompt: prompt, tier: tier}});
  if (r) {{
    showToast("🧠 Running (" + tier.toUpperCase() + ")...");
    document.getElementById("promptInput").value = "";
    toggleConsole(true);
    pollTask();
  }}
}}

async function runAutopilot(opts) {{
  const r = await apiPost("/api/autopilot", opts);
  if (r) {{
    showToast("🚀 Autopilot started!");
    toggleConsole(true);
    pollTask();
  }}
}}

async function runDiscover(opts) {{
  const r = await apiPost("/api/discover", opts);
  if (r) {{
    showToast("🔍 Job discovery started...");
    toggleConsole(true);
    pollTask();
  }}
}}

async function markJob(jobId, status) {{
  const r = await apiPost("/api/mark", {{job_id: jobId, status: status}});
  if (r) {{
    showToast("Updated #" + jobId + " → " + status);
    refreshData();
  }}
}}

async function stopTask() {{
  const r = await apiPost("/api/stop", {{}});
  if (r) showToast("⏹ Stop signal sent");
}}

function renderRows(stats) {{
  document.getElementById("kpiTotal").textContent = stats.total.toLocaleString();
  document.getElementById("kpiApplied").textContent = stats.applied.toLocaleString();
  document.getElementById("kpiZeroLogin").textContent = stats.ready_zero_login.toLocaleString();
  document.getElementById("kpiRecent24h").textContent = (stats.recent_24h || 0).toLocaleString();
  document.getElementById("kpiAts").textContent = Object.keys(stats.by_ats || {{}}).length;
  document.getElementById("tabQueuedCnt").textContent = stats.new.toLocaleString();
  document.getElementById("tabAppliedCnt").textContent = stats.applied.toLocaleString();
  document.getElementById("tabOtherCnt").textContent = stats.skipped.toLocaleString();

  // ATS bars
  const entries = Object.entries(stats.by_ats || {{}});
  const maxC = entries.length ? Math.max(...entries.map(e => e[1])) : 1;
  document.getElementById("atsBars").innerHTML = entries.map(([v, c]) => {{
    const w = Math.max(5, Math.round((c / maxC) * 100));
    const act = filterAts === v.toLowerCase() ? " active" : "";
    return `<div class="bar-row${{act}}" data-ats="${{esc(v)}}" onclick="toggleAtsFilter('${{esc(v)}}')">`
      + `<span class="bar-label">${{esc(v)}}</span>`
      + `<div class="bar-track"><div class="bar-fill" style="width:${{w}}%;">${{c.toLocaleString()}}</div></div></div>`;
  }}).join("");

  // Queued table
  document.getElementById("queuedBody").innerHTML = (stats.top_queued || []).map(j => {{
    const v = j.ats_vendor || "unknown";
    const isZl = ZERO_LOGIN.has(v.toLowerCase());
    const is24 = !!j.is_recent_24h;
    const score = typeof j.score === "number" ? Math.round(j.score) : esc(j.score);
    const badges = (isZl ? '<span class="badge badge-zl">⚡ Zero-Login</span>' : '<span class="badge badge-login">🔐 Login</span>')
      + (is24 ? ' <span class="badge badge-24h">🔥 &lt;24h</span>' : '');
    return `<tr data-id="${{j.id}}" data-status="new" data-ats="${{esc(v.toLowerCase())}}" data-zl="${{isZl?1:0}}" data-recent="${{is24?1:0}}">`
      + `<td class="col-chk"><input type="checkbox" class="job-chk" value="${{j.id}}" onchange="updateSelectedBar()"></td>`
      + `<td class="col-id">#${{j.id}}</td>`
      + `<td><div class="company-cell"><a href="${{esc(j.url)}}" target="_blank" rel="noopener noreferrer">${{esc(j.company)}}</a></div><div class="badges-row">${{badges}}</div></td>`
      + `<td class="title-cell"><a href="${{esc(j.url)}}" target="_blank" rel="noopener noreferrer">${{esc(j.title)}}</a></td>`
      + `<td>${{esc(j.location)}}</td>`
      + `<td><span class="score-pill">${{score}}</span></td>`
      + `<td><span class="ats-pill">${{esc(v)}}</span></td>`
      + `<td class="actions-cell">`
      + `<button class="btn btn-apply" data-apply-btn="${{j.id}}" onclick="applyOne(${{j.id}}, true)">⚡ Apply</button>`
      + `<button class="btn btn-fill" onclick="applyOne(${{j.id}}, false)">📝 Fill</button>`
      + `<button class="btn btn-skip" onclick="markJob(${{j.id}}, 'skipped')" title="Skip">⏭</button>`
      + `</td></tr>`;
  }}).join("");

  // Applied table
  document.getElementById("recentBody").innerHTML = (stats.recent_applied || []).map(j => {{
    const v = j.ats_vendor || "unknown";
    return `<tr data-id="${{j.id}}" data-status="applied" data-ats="${{esc(v.toLowerCase())}}">`
      + `<td class="col-id">#${{j.id}}</td>`
      + `<td><a href="${{esc(j.url)}}" target="_blank" rel="noopener noreferrer">${{esc(j.company)}}</a></td>`
      + `<td><a href="${{esc(j.url)}}" target="_blank" rel="noopener noreferrer">${{esc(j.title)}}</a></td>`
      + `<td>${{esc(j.location)}}</td>`
      + `<td><span class="ats-pill">${{esc(v)}}</span></td>`
      + `<td>${{esc(String(j.updated_at || "").slice(0, 19))}}</td>`
      + `<td class="actions-cell"><span class="badge badge-applied">✓ Applied</span>`
      + `<button class="btn btn-ghost" onclick="markJob(${{j.id}}, 'new')" title="Requeue">↩</button></td></tr>`;
  }}).join("");

  // Other table
  document.getElementById("otherBody").innerHTML = (stats.other_jobs || []).map(j => {{
    const v = j.ats_vendor || "unknown";
    return `<tr data-id="${{j.id}}" data-status="${{esc(j.status)}}" data-ats="${{esc(v.toLowerCase())}}">`
      + `<td class="col-id">#${{j.id}}</td>`
      + `<td><a href="${{esc(j.url)}}" target="_blank" rel="noopener noreferrer">${{esc(j.company)}}</a></td>`
      + `<td>${{esc(j.title)}}</td>`
      + `<td>${{esc(j.location)}}</td>`
      + `<td><span class="ats-pill">${{esc(v)}}</span></td>`
      + `<td><span class="badge badge-muted">${{esc(j.status)}}</span></td>`
      + `<td class="actions-cell"><button class="btn btn-apply" onclick="applyOne(${{j.id}}, true)">⚡ Apply</button>`
      + `<button class="btn btn-ghost" onclick="markJob(${{j.id}}, 'new')">↩ Restore</button></td></tr>`;
  }}).join("");

  applyFilters();
  updateSelectedBar();
}}

async function refreshData() {{
  if (location.protocol === "file:") return;
  try {{
    const res = await fetch("/api/data");
    if (!res.ok) return;
    const data = await res.json();
    renderRows(data.stats);
    updateTaskUi(data.task);
  }} catch (e) {{
    console.error(e);
  }}
}}

function updateTaskUi(task) {{
  if (!task) return;
  const pill = document.getElementById("statusPill");
  const stxt = document.getElementById("statusText");
  const stopBtn = document.getElementById("stopBtn");
  const cMeta = document.getElementById("consoleMeta");
  const cBody = document.getElementById("consoleBody");
  if (task.running) {{
    pill.classList.add("running");
    stxt.textContent = "⚡ " + (task.label || "Running...");
    stopBtn.style.display = "inline-flex";
    cMeta.textContent = "Running: " + (task.label || "");
  }} else {{
    pill.classList.remove("running");
    stxt.textContent = task.exit_code === 0 ? "Idle — Last run succeeded" : (task.exit_code !== null && task.exit_code !== undefined ? "Idle — Last run exited " + task.exit_code : "Idle — Ready");
    stopBtn.style.display = "none";
    cMeta.textContent = task.label ? ("Done: " + task.label + " (exit " + task.exit_code + ")") : "Idle";
  }}
  if (task.logs && task.logs.length) {{
    cBody.textContent = task.logs.join("\\n");
    cBody.scrollTop = cBody.scrollHeight;
  }}
  // Highlight active row button if applying a single job
  document.querySelectorAll("[data-apply-btn]").forEach(btn => {{
    const bid = Number(btn.dataset.applyBtn);
    if (task.running && task.active_job_id === bid) {{
      btn.textContent = "⏳ Applying...";
      btn.disabled = true;
    }} else {{
      btn.textContent = "⚡ Apply";
      btn.disabled = !!task.running;
    }}
  }});
  if (wasRunning && !task.running) {{
    refreshData();
    showToast(task.exit_code === 0 ? "✅ Finished: " + task.label : "⚠️ Finished with exit " + task.exit_code, task.exit_code !== 0);
  }}
  wasRunning = !!task.running;
}}

async function pollTask() {{
  if (location.protocol === "file:") return;
  try {{
    const res = await fetch("/api/task");
    if (res.ok) {{
      const task = await res.json();
      updateTaskUi(task);
      if (task.running) {{
        clearTimeout(pollTimer);
        pollTimer = setTimeout(pollTask, 1500);
      }}
    }}
  }} catch (e) {{}}
}}

if (LIVE_MODE && location.protocol !== "file:") {{
  pollTask();
  setInterval(() => {{ if (!wasRunning) refreshData(); }}, 15000);
}}
</script>
</body>
</html>
"""


class TaskRunner:
    """Single-worker background runner for job_engine.py commands with live log streaming."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._stop_requested = False
        self.running = False
        self.label = ""
        self.active_job_id: int | None = None
        self.exit_code: int | None = None
        self.started_at: str | None = None
        self.logs: deque[str] = deque(maxlen=400)

    def _python_bin(self) -> str:
        if VENV_PYTHON.is_file():
            return str(VENV_PYTHON)
        return sys.executable

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self.running,
                "label": self.label,
                "active_job_id": self.active_job_id,
                "exit_code": self.exit_code,
                "started_at": self.started_at,
                "logs": list(self.logs),
            }

    def start_sequence(self, label: str, commands: list[tuple[int | None, list[str]]]) -> tuple[bool, str]:
        with self._lock:
            if self.running:
                return False, f"Already running: {self.label}. Click Stop first."
            self.running = True
            self._stop_requested = False
            self.label = label
            self.active_job_id = commands[0][0] if commands else None
            self.exit_code = None
            self.started_at = datetime.now().strftime("%H:%M:%S")
            self.logs.clear()
            self.logs.append(f"[{self.started_at}] Starting: {label}")

        t = threading.Thread(target=self._run_worker, args=(commands,), daemon=True)
        t.start()
        return True, "Started"

    def start_raw(self, label: str, full_cmd: list[str], cwd: Path | None = None) -> tuple[bool, str]:
        with self._lock:
            if self.running:
                return False, f"Already running: {self.label}. Click Stop first."
            self.running = True
            self._stop_requested = False
            self.label = label
            self.active_job_id = None
            self.exit_code = None
            self.started_at = datetime.now().strftime("%H:%M:%S")
            self.logs.clear()
            self.logs.append(f"[{self.started_at}] Starting: {label}")

        t = threading.Thread(target=self._run_raw_worker, args=(full_cmd, cwd or ROOT_DIR), daemon=True)
        t.start()
        return True, "Started"

    def _run_raw_worker(self, full_cmd: list[str], cwd: Path) -> None:
        last_rc = 0
        try:
            proc = subprocess.Popen(
                full_cmd,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
            with self._lock:
                self._proc = proc
            assert proc.stdout is not None
            for line in proc.stdout:
                clean = line.rstrip("\r\n")
                if clean:
                    with self._lock:
                        self.logs.append(clean)
            last_rc = proc.wait()
            with self._lock:
                self._proc = None
                self.logs.append(f"[exit {last_rc}]")
        except Exception as exc:
            last_rc = 1
            with self._lock:
                self.logs.append(f"[ERROR] {exc}")
        finally:
            with self._lock:
                self._proc = None
                self.running = False
                self.active_job_id = None
                self.exit_code = last_rc

    def _run_worker(self, commands: list[tuple[int | None, list[str]]]) -> None:
        last_rc = 0
        py = self._python_bin()
        try:
            for job_id, args in commands:
                with self._lock:
                    if self._stop_requested:
                        self.logs.append("[STOPPED] Cancelled by user.")
                        last_rc = 130
                        break
                    self.active_job_id = job_id
                full_cmd = [py, str(JOB_ENGINE)] + args
                with self._lock:
                    self.logs.append(f"$ job_engine.py {' '.join(args)}")
                proc = subprocess.Popen(
                    full_cmd,
                    cwd=str(ROOT_DIR),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    start_new_session=True,
                )
                with self._lock:
                    self._proc = proc
                assert proc.stdout is not None
                for line in proc.stdout:
                    clean = line.rstrip("\r\n")
                    if clean:
                        with self._lock:
                            self.logs.append(clean)
                rc = proc.wait()
                last_rc = rc
                with self._lock:
                    self._proc = None
                    self.logs.append(f"[exit {rc}]")
        except Exception as exc:
            last_rc = 1
            with self._lock:
                self.logs.append(f"[ERROR] {exc}")
        finally:
            with self._lock:
                self._proc = None
                self.running = False
                self.active_job_id = None
                self.exit_code = last_rc

    def stop(self) -> bool:
        with self._lock:
            self._stop_requested = True
            proc = self._proc
        if proc and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except Exception:
                proc.terminate()
            return True
        return False


def make_handler(db_path: Path, runner: TaskRunner):
    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # Keep server output clean

        def _send_json(self, data: Any, status: int = 200) -> None:
            raw = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            body = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                val = json.loads(body)
                return val if isinstance(val, dict) else {}
            except json.JSONDecodeError:
                return {}

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return

            if parsed.path == "/manifest.json":
                self._send_json(
                    {
                        "name": "AmanAgent — Job Apply & AI Command Center",
                        "short_name": "AmanAgent",
                        "start_url": "/",
                        "display": "standalone",
                        "background_color": "#0b1120",
                        "theme_color": "#0b1120",
                    }
                )
                return

            if parsed.path == "/api/health":
                self._send_json({"ok": True, "service": "aman-agent-dashboard", "running": runner.running})
                return

            if parsed.path in ("/", "/index.html"):
                stats = load_stats(db_path)
                raw = render_html(stats, live_mode=True).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return

            if parsed.path == "/api/data":
                self._send_json({"stats": load_stats(db_path), "task": runner.snapshot()})
                return

            if parsed.path == "/api/task":
                self._send_json(runner.snapshot())
                return

            if parsed.path == "/agent/imaging":
                proofs_dir = ROOT_DIR / "data" / "proofs"
                images = []
                if proofs_dir.exists():
                    for img_file in sorted(proofs_dir.glob("*.png"), reverse=True):
                        stat = img_file.stat()
                        images.append({
                            "name": img_file.name,
                            "path": f"/agent/proof/{img_file.name}",
                            "size": stat.st_size,
                            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                        })
                html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Agent Imaging Gallery</title>
<style>
  :root {{
    --bg: #0b1120;
    --surface: #111827;
    --card: #1e293b;
    --border: #334155;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --primary: #3b82f6;
    --danger: #ef4444;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Inter", sans-serif;
    background: var(--bg);
    color: var(--text);
    padding: 20px;
  }}
  .header {{
    display: flex; justify-content: space-between; align-items: center;
    margin-bottom: 24px; padding-bottom: 16px; border-bottom: 1px solid var(--border);
  }}
  h1 {{ font-size: 24px; color: #fff; }}
  .btn {{
    display: inline-flex; align-items: center; gap: 6px;
    padding: 8px 14px; border-radius: 7px; font-size: 13px; font-weight: 600;
    cursor: pointer; border: none; transition: all .15s;
  }}
  .btn-primary {{ background: var(--primary); color: #fff; }}
  .btn-danger {{ background: var(--danger); color: #fff; }}
  .btn:hover {{ filter: brightness(1.12); transform: translateY(-1px); }}
  .gallery {{
    display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
    gap: 16px;
  }}
  .image-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 10px;
    overflow: hidden; transition: transform .2s;
  }}
  .image-card:hover {{ transform: translateY(-4px); box-shadow: 0 8px 24px rgba(0,0,0,.4); }}
  .image-preview {{
    width: 100%; height: 200px; object-fit: cover; cursor: pointer;
    background: #0f172a;
  }}
  .image-info {{
    padding: 12px; font-size: 12px; color: var(--muted);
  }}
  .image-name {{
    font-weight: 600; color: var(--text); margin-bottom: 4px;
    word-break: break-all;
  }}
  .image-actions {{
    display: flex; gap: 8px; margin-top: 8px;
  }}
  .modal {{
    display: none; position: fixed; top: 0; left: 0; right: 0; bottom: 0;
    background: rgba(0,0,0,.96); z-index: 1000; align-items: center; justify-content: center;
    flex-direction: column;
  }}
  .modal.show {{ display: flex; }}
  .modal:fullscreen {{ background: #000; }}
  .modal-viewport {{
    flex: 1; width: 100%; display: flex; align-items: center; justify-content: center;
    overflow: hidden; cursor: grab; position: relative;
  }}
  .modal-viewport.dragging {{ cursor: grabbing; }}
  .modal img {{
    max-width: 95vw; max-height: 92vh; object-fit: contain;
    transition: transform .15s ease-out;
    user-select: none; -webkit-user-drag: none;
  }}
  .modal img.zoomed {{ transition: none; cursor: zoom-in; }}
  .modal-close {{
    position: absolute; top: 20px; right: 20px; font-size: 32px;
    color: #fff; cursor: pointer; background: rgba(0,0,0,.5);
    width: 48px; height: 48px; border-radius: 50%; display: flex;
    align-items: center; justify-content: center; z-index: 1010;
  }}
  .modal-toolbar {{
    display: flex; gap: 10px; align-items: center; justify-content: center;
    padding: 14px; background: rgba(15,23,42,.92); border-top: 1px solid var(--border);
    flex-wrap: wrap;
  }}
  .modal-toolbar .btn {{ font-size: 12px; padding: 7px 12px; }}
  .modal-caption {{
    font-size: 12px; color: var(--muted); max-width: 60vw; overflow: hidden;
    text-overflow: ellipsis; white-space: nowrap;
  }}
  .zoom-indicator {{
    position: absolute; top: 16px; left: 16px; background: rgba(0,0,0,.6);
    color: #fff; font-size: 12px; font-weight: 600; padding: 6px 10px; border-radius: 6px;
    z-index: 1010; display: none;
  }}
  .zoom-indicator.show {{ display: block; }}
</style>
</head>
<body>
<div class="header">
  <h1>🖼️ Agent Imaging Gallery ({len(images)} images)</h1>
  <button class="btn btn-primary" onclick="location.reload()">🔄 Refresh</button>
  <button class="btn btn-primary" onclick="togglePageFullscreen()">⛶ Page Fullscreen</button>
</div>

<div class="gallery">
{"".join([f'''<div class="image-card">
  <img src="{img["path"]}" alt="{img["name"]}" class="image-preview" onclick="openFullscreen('{img["path"]}')" onerror="this.src='data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 width=%22280%22 height=%22200%22%3E%3Crect fill=%22%231e293b%22 width=%22280%22 height=%22200%22/%3E%3Ctext fill=%22%2394a3b8%22 font-family=%22sans-serif%22 font-size=%2216%22 x=%2250%25%22 y=%2250%25%22 text-anchor=%22middle%22 dominant-baseline=%22middle%22%3EImage not found%3C/text%3E%3C/svg%3E'">
  <div class="image-info">
    <div class="image-name">{img["name"]}</div>
    <div>{img["size"] / 1024:.1f} KB • {img["modified"][:19].replace("T", " ")}</div>
    <div class="image-actions">
      <button class="btn btn-primary" onclick="openFullscreen('{img["path"]}')" style="font-size:11px;padding:5px 10px;">🔍 Full Screen</button>
      <button class="btn btn-danger" onclick="deleteImage('{img["name"]}')" style="font-size:11px;padding:5px 10px;">🗑️ Delete</button>
    </div>
  </div>
</div>''' for img in images])}
</div>

<div id="fullscreenModal" class="modal" onclick="closeFullscreen(event)">
  <span class="modal-close" onclick="closeFullscreen(event, true)">✕</span>
  <div class="zoom-indicator" id="zoomIndicator">100%</div>
  <div class="modal-viewport" id="modalViewport">
    <img id="fullscreenImg" src="" alt="Fullscreen" draggable="false">
  </div>
  <div class="modal-toolbar">
    <button class="btn btn-primary" onclick="toggleBrowserFullscreen()" title="F">⛶ Fullscreen</button>
    <button class="btn btn-primary" onclick="zoomBy(1.25)" title="+">➕ Zoom In</button>
    <button class="btn btn-primary" onclick="resetZoom()" title="0">↺ Reset</button>
    <button class="btn btn-primary" onclick="zoomBy(0.8)" title="-">➖ Zoom Out</button>
    <button class="btn btn-primary" onclick="navImage(-1)" title="←">⬅ Prev</button>
    <button class="btn btn-primary" onclick="navImage(1)" title="→">➡ Next</button>
    <button class="btn btn-primary" onclick="downloadCurrent()" title="D">⬇ Download</button>
    <span class="modal-caption" id="modalCaption"></span>
  </div>
</div>

<script>
let currentImages = {json.dumps([img["path"] for img in images])};
let currentIndex = -1;
let zoomLevel = 1;
let panX = 0, panY = 0;
let isDragging = false, dragStartX = 0, dragStartY = 0;

function applyTransform() {{
  const img = document.getElementById('fullscreenImg');
  img.style.transform = `translate(${{panX}}px, ${{panY}}px) scale(${{zoomLevel}})`;
  const zi = document.getElementById('zoomIndicator');
  zi.textContent = Math.round(zoomLevel * 100) + '%';
  zi.classList.toggle('show', zoomLevel !== 1);
  img.classList.toggle('zoomed', zoomLevel !== 1);
}}

function openFullscreen(path) {{
  currentIndex = currentImages.indexOf(path);
  if (currentIndex === -1) {{ currentImages.push(path); currentIndex = currentImages.length - 1; }}
  zoomLevel = 1; panX = 0; panY = 0;
  const img = document.getElementById('fullscreenImg');
  img.src = path;
  document.getElementById('modalCaption').textContent = decodeURIComponent(path.split('/').pop());
  document.getElementById('fullscreenModal').classList.add('show');
  applyTransform();
  requestBrowserFullscreen();
}}

function requestBrowserFullscreen() {{
  const modal = document.getElementById('fullscreenModal');
  if (document.fullscreenElement !== modal) {{
    modal.requestFullscreen?.().catch(() => {{}});
  }}
}}

function toggleBrowserFullscreen() {{
  const modal = document.getElementById('fullscreenModal');
  if (document.fullscreenElement === modal) {{
    document.exitFullscreen?.();
  }} else {{
    modal.requestFullscreen?.().catch(() => {{}});
  }}
}}

function closeFullscreen(event, force) {{
  if (force || !event || event.target.id === 'fullscreenModal' || event.target.classList.contains('modal-close')) {{
    if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {{}});
    document.getElementById('fullscreenModal').classList.remove('show');
    zoomLevel = 1; panX = 0; panY = 0;
  }}
}}

function togglePageFullscreen() {{
  if (!document.fullscreenElement) {{
    document.documentElement.requestFullscreen?.();
  }} else {{
    document.exitFullscreen?.();
  }}
}}

function navImage(dir) {{
  if (currentIndex === -1 || currentImages.length === 0) return;
  currentIndex = (currentIndex + dir + currentImages.length) % currentImages.length;
  zoomLevel = 1; panX = 0; panY = 0;
  const path = currentImages[currentIndex];
  document.getElementById('fullscreenImg').src = path;
  document.getElementById('modalCaption').textContent = decodeURIComponent(path.split('/').pop());
  applyTransform();
}}

function zoomBy(factor) {{
  zoomLevel = Math.min(8, Math.max(0.2, zoomLevel * factor));
  if (zoomLevel === 1) {{ panX = 0; panY = 0; }}
  applyTransform();
}}

function resetZoom() {{
  zoomLevel = 1; panX = 0; panY = 0;
  applyTransform();
}}

function downloadCurrent() {{
  if (currentIndex === -1) return;
  const path = currentImages[currentIndex];
  const a = document.createElement('a');
  a.href = path;
  a.download = decodeURIComponent(path.split('/').pop());
  a.click();
}}

// Wheel zoom inside modal
document.getElementById('modalViewport').addEventListener('wheel', (e) => {{
  e.preventDefault();
  zoomBy(e.deltaY < 0 ? 1.15 : 0.87);
}}, {{ passive: false }});

// Drag-to-pan when zoomed
const viewport = document.getElementById('modalViewport');
viewport.addEventListener('mousedown', (e) => {{
  if (zoomLevel === 1) return;
  isDragging = true; dragStartX = e.clientX - panX; dragStartY = e.clientY - panY;
  viewport.classList.add('dragging');
  e.preventDefault();
}});
window.addEventListener('mousemove', (e) => {{
  if (!isDragging) return;
  panX = e.clientX - dragStartX; panY = e.clientY - dragStartY;
  applyTransform();
}});
window.addEventListener('mouseup', () => {{
  isDragging = false;
  viewport.classList.remove('dragging');
}});

document.addEventListener('keydown', (e) => {{
  if (!document.getElementById('fullscreenModal').classList.contains('show')) return;
  if (e.key === 'Escape') closeFullscreen(null, true);
  else if (e.key === 'ArrowLeft') navImage(-1);
  else if (e.key === 'ArrowRight') navImage(1);
  else if (e.key === '+' || e.key === '=') zoomBy(1.25);
  else if (e.key === '-') zoomBy(0.8);
  else if (e.key === '0') resetZoom();
  else if (e.key === 'f' || e.key === 'F') toggleBrowserFullscreen();
  else if (e.key === 'd' || e.key === 'D') downloadCurrent();
}});
</script>

<script>

async function deleteImage(filename) {{
  if (!confirm('Delete ' + filename + '?')) return;
  
  try {{
    const res = await fetch('/agent/delete/' + encodeURIComponent(filename), {{method: 'DELETE'}});
    const data = await res.json();
    if (data.ok) {{
      showToast('✅ Deleted ' + filename);
      setTimeout(() => location.reload(), 500);
    }} else {{
      showToast('❌ ' + (data.error || 'Delete failed'), true);
    }}
  }} catch (e) {{
    showToast('❌ Network error', true);
  }}
}}

function showToast(msg, isError=false) {{
  const t = document.createElement('div');
  t.textContent = msg;
  t.style.cssText = 'position:fixed;top:20px;right:20px;z-index:2000;background:#1e293b;border:1px solid ' + (isError ? '#ef4444' : '#22c55e') + ';color:#fff;padding:12px 18px;border-radius:8px;font-size:13px;font-weight:600;box-shadow:0 8px 24px rgba(0,0,0,.5);';
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3000);
}}

document.addEventListener('keydown', (e) => {{
  if (e.key === 'Escape') closeFullscreen(null, true);
}});
</script>
</body>
</html>"""
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html_content.encode("utf-8"))))
                self.end_headers()
                self.wfile.write(html_content.encode("utf-8"))
                return

            if parsed.path.startswith("/agent/proof/"):
                filename = parsed.path.split("/")[-1]
                proofs_dir = ROOT_DIR / "data" / "proofs"
                img_path = proofs_dir / filename
                if img_path.exists() and img_path.is_file():
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Cache-Control", "public, max-age=3600")
                    self.end_headers()
                    with open(img_path, "rb") as f:
                        self.wfile.write(f.read())
                else:
                    self.send_response(404)
                    self.end_headers()
                return

            self._send_json({"error": "Not found"}, status=404)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            body = self._read_json()

            if parsed.path == "/api/prompt":
                prompt = str(body.get("prompt", "")).strip()
                tier = str(body.get("tier", "sde3")).strip().lower()
                if tier not in ("auto", "sde3", "sde2", "sde2-fast", "sde1"):
                    tier = "sde3"
                if not prompt:
                    self._send_json({"error": "Prompt cannot be empty"}, status=400)
                    return
                orchestrator = Path.home() / ".local" / "bin" / "aman-agent-run"
                if not orchestrator.exists():
                    self._send_json({"error": f"Orchestrator missing: {orchestrator}"}, status=500)
                    return
                label = f"{tier.upper()}: {prompt[:48]}"
                ok, msg = runner.start_raw(label, [str(orchestrator), "--tier", tier, "--prompt", prompt])
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if parsed.path == "/api/apply":
                submit = bool(body.get("submit", True))
                cmds: list[tuple[int | None, list[str]]] = []
                if body.get("url"):
                    url = str(body["url"]).strip()
                    args = ["auto-apply", "--url", url, "--no-restart-chrome"]
                    if submit:
                        args.append("--submit")
                    cmds.append((None, args))
                    label = f"{'Apply' if submit else 'Fill'} URL"
                elif body.get("job_ids"):
                    ids = [int(x) for x in body["job_ids"] if str(x).isdigit()]
                    if not ids:
                        self._send_json({"error": "No valid job_ids provided"}, status=400)
                        return
                    for jid in ids:
                        args = ["auto-apply", "--job-id", str(jid), "--no-restart-chrome"]
                        if submit:
                            args.append("--submit")
                        cmds.append((jid, args))
                    label = f"{'Apply' if submit else 'Fill'} {len(ids)} selected jobs"
                elif body.get("job_id") is not None:
                    jid = int(body["job_id"])
                    args = ["auto-apply", "--job-id", str(jid), "--no-restart-chrome"]
                    if submit:
                        args.append("--submit")
                    cmds.append((jid, args))
                    label = f"{'Apply' if submit else 'Fill'} job #{jid}"
                else:
                    self._send_json({"error": "Provide job_id, job_ids, or url"}, status=400)
                    return

                ok, msg = runner.start_sequence(label, cmds)
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if parsed.path == "/api/autopilot":
                count = max(1, min(25, int(body.get("count", 5))))
                args = ["autopilot", "--count", str(count), "--no-restart-chrome"]
                if body.get("no_login_only"):
                    args.append("--no-login-only")
                if body.get("recent_hours"):
                    args.extend(["--recent-hours", str(int(body["recent_hours"]))])
                if body.get("company"):
                    args.extend(["--company", str(body["company"]).strip()])
                if body.get("location"):
                    args.extend(["--location", str(body["location"]).strip()])
                if body.get("discover"):
                    args.append("--discover")
                if body.get("dry_run"):
                    args.append("--dry-run")
                label = f"Autopilot ({body.get('company') or f'{count} jobs'})"
                ok, msg = runner.start_sequence(label, [(None, args)])
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if parsed.path == "/api/discover":
                if body.get("linkedin"):
                    args = ["discover-linkedin", "--limit", "25"]
                    label = "LinkedIn India Discovery"
                else:
                    args = ["discover", "--limit", "50"]
                    if body.get("recent_hours"):
                        args.extend(["--recent-hours", str(int(body["recent_hours"]))])
                    if body.get("company"):
                        args.extend(["--company", str(body["company"]).strip()])
                    if body.get("location"):
                        args.extend(["--location", str(body["location"]).strip()])
                    label = f"Discover ({body.get('company') or (str(body.get('recent_hours') or 'all') + 'h')})"
                ok, msg = runner.start_sequence(label, [(None, args)])
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if parsed.path == "/api/mark":
                jid = body.get("job_id")
                status = str(body.get("status", "")).strip()
                if jid is None or status not in ("new", "applied", "skipped"):
                    self._send_json({"error": "Invalid job_id or status"}, status=400)
                    return
                con = sqlite3.connect(str(db_path))
                con.execute(
                    "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
                    (status, datetime.now().isoformat(timespec="seconds"), int(jid)),
                )
                con.commit()
                con.close()
                self._send_json({"ok": True, "job_id": int(jid), "status": status})
                return

            if parsed.path == "/api/stop":
                stopped = runner.stop()
                self._send_json({"ok": True, "stopped": stopped})
                return

            self._send_json({"error": "Not found"}, status=404)

    return DashboardHandler


def serve(db_path: str | Path, host: str = "127.0.0.1", port: int = 8787) -> None:
    resolved_db = Path(db_path).resolve()
    runner = TaskRunner(resolved_db)
    server = ThreadingHTTPServer((host, port), make_handler(resolved_db, runner))
    print(f"Job Apply Command Center listening at http://{host}:{port} (DB: {resolved_db})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Job Applications CLI, HTML & Live Interactive Dashboard")
    parser.add_argument("--db", default=str(ROOT_DIR / "data" / "jobs.db"), help="Path to SQLite jobs.db")
    parser.add_argument("--cli", action="store_true", help="Print terminal summary")
    parser.add_argument("--html", default="", help="Write dark-mode HTML dashboard to path")
    parser.add_argument("--json", action="store_true", help="Print raw JSON stats")
    parser.add_argument("--serve", action="store_true", help="Run live interactive dashboard server with Apply buttons")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host for --serve (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="Bind port for --serve (default 8787)")
    args = parser.parse_args()

    if args.serve:
        serve(args.db, host=args.host, port=args.port)
        return

    stats = load_stats(args.db)
    if args.json:
        print(json.dumps(stats, indent=2))
    if args.html:
        out_path = Path(args.html)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_html(stats, live_mode=False), encoding="utf-8")
        print(f"Wrote HTML dashboard to {out_path}")
    if args.cli or (not args.json and not args.html):
        print(render_cli(stats))


if __name__ == "__main__":
    main()
