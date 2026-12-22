#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
Overnight Autonomous Self-Improvement & Morning Job-Prep Loop.
Combines Karpathy's autoresearch (TSV metrics + keep/discard git safety),
Ralph Wiggum fresh-context iteration, and Hermes-style SQLite FTS5 memory distillation.

SAFETY GUARANTEE:
  - NEVER clicks final Submit on real job applications unattended.
  - All automated ATS benchmarks run strictly in --dry-run mode.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LOCAL_AGENT = Path("/Users/amanpareek/Desktop/local-agent")
JOB_AGENT = Path("/Users/amanpareek/Desktop/job-apply-agent")
JOBS_DB = JOB_AGENT / "data" / "jobs.db"
RESULTS_TSV = LOCAL_AGENT / "data" / "autoresearch_results.tsv"
DIGEST_MD = LOCAL_AGENT / "data" / "morning_digest.md"

sys.path.insert(0, str(LOCAL_AGENT / "memory"))
sys.path.insert(0, str(LOCAL_AGENT / "resume-tailor"))
from memory_store import save_memory
from resume_tailor import analyze_jd


def send_mac_notification(title: str, message: str) -> None:
    safe_t = title.replace('"', "'")
    safe_m = message.replace('"', "'")[:200]
    subprocess.run(
        ["/usr/bin/osascript", "-e", f'display notification "{safe_m}" with title "{safe_t}"'],
        capture_output=True,
        check=False,
    )


def ensure_tsv_header() -> None:
    RESULTS_TSV.parent.mkdir(parents=True, exist_ok=True)
    if not RESULTS_TSV.exists():
        RESULTS_TSV.write_text(
            "timestamp\tmode\ttested\tclean\tfields_filled\tresumes_uploaded\tlogin_walls\tcrashes\tcomposite_score\tnote\n",
            encoding="utf-8",
        )


def run_ats_benchmark(sample_size: int = 5) -> dict[str, Any]:
    """Run safe --dry-run autofill benchmark across diverse ATS vendors in jobs.db."""
    conn = sqlite3.connect(f"file:{JOBS_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    # Pick diverse ATS vendors first (greenhouse, workday, smartrecruiters, custom)
    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT id, company, title, ats_vendor, score FROM jobs WHERE status='new' AND liveness!='closed' ORDER BY score DESC LIMIT 30"
        ).fetchall()
    ]
    conn.close()

    picked: list[dict[str, Any]] = []
    seen_vendors: set[str] = set()
    for r in rows:
        if r["ats_vendor"] not in seen_vendors and len(picked) < sample_size:
            picked.append(r)
            seen_vendors.add(r["ats_vendor"])
    for r in rows:
        if r not in picked and len(picked) < sample_size:
            picked.append(r)

    tested = len(picked)
    clean = 0
    fields_filled = 0
    resumes_uploaded = 0
    login_walls = 0
    crashes = 0
    details: list[dict[str, Any]] = []

    for j in picked:
        t0 = time.time()
        try:
            res = subprocess.run(
                [str(JOB_AGENT / "job_engine.py"), "apply", str(j["id"]), "--dry-run"],
                capture_output=True,
                text=True,
                timeout=55,
            )
            out = res.stdout + "\n" + res.stderr
            m_fill = re.search(r"Deterministically auto-filled (\d+) fields", out)
            filled_n = int(m_fill.group(1)) if m_fill else 0
            uploaded = "Uploaded resume:" in out
            login_req = "[LOGIN REQUIRED]" in out
            ok = res.returncode == 0 and ("[DRY-RUN COMPLETE]" in out or login_req)
            if ok:
                clean += 1
            else:
                crashes += 1
            fields_filled += filled_n
            if uploaded:
                resumes_uploaded += 1
            if login_req:
                login_walls += 1
            details.append(
                {
                    "id": j["id"],
                    "company": j["company"],
                    "ats": j["ats_vendor"],
                    "ok": ok,
                    "filled": filled_n,
                    "uploaded": uploaded,
                    "login_wall": login_req,
                    "sec": round(time.time() - t0, 1),
                }
            )
        except Exception as e:
            crashes += 1
            details.append({"id": j["id"], "company": j["company"], "ats": j["ats_vendor"], "ok": False, "error": str(e)[:80]})

    # Composite metric for autoresearch optimization
    composite = round((clean * 10.0) + (fields_filled * 2.0) + (resumes_uploaded * 8.0) - (crashes * 20.0), 1)
    ensure_tsv_header()
    now = datetime.now(timezone.utc).isoformat()
    with RESULTS_TSV.open("a", encoding="utf-8") as f:
        f.write(
            f"{now}\tbenchmark\t{tested}\t{clean}\t{fields_filled}\t{resumes_uploaded}\t{login_walls}\t{crashes}\t{composite}\tautomated_dry_run\n"
        )

    save_memory(
        key="latest_ats_benchmark",
        kind="lesson",
        tags="benchmark,ats,overnight",
        content=f"Benchmarked {tested} live ATS jobs: clean={clean}/{tested}, fields_filled={fields_filled}, resumes_uploaded={resumes_uploaded}, login_walls={login_walls}, crashes={crashes}, score={composite}.",
        source="overnight_loop",
    )

    return {
        "tested": tested,
        "clean": clean,
        "fields_filled": fields_filled,
        "resumes_uploaded": resumes_uploaded,
        "login_walls": login_walls,
        "crashes": crashes,
        "composite_score": composite,
        "details": details,
        "tsv": str(RESULTS_TSV),
    }


def run_sync_and_prep(chunks: int = 3, limit: int = 50) -> dict[str, Any]:
    """Safe overnight job sync + ATS keyword gap scoring + morning digest."""
    subprocess.run(
        [str(JOB_AGENT / "job_engine.py"), "sync", "--chunks", str(chunks), "--limit", str(limit)],
        check=True,
    )
    conn = sqlite3.connect(f"file:{JOBS_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM jobs WHERE status='new' AND liveness!='closed' ORDER BY score DESC, posted_at DESC LIMIT 20"
        ).fetchall()
    ]
    conn.close()

    now_local = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        f"# Morning SDE-2 Backend Job Digest ({now_local})",
        "",
        "Generated deterministically (0 LLM hallucinations, live HTTP-verified open jobs).",
        "",
        "| ID | Score | ATS Match % | ATS Vendor | Company | Title | Location | Quick Command |",
        "|---:|---:|---:|:---|:---|:---|:---|:---|",
    ]
    enriched: list[dict[str, Any]] = []
    for r in rows:
        gap = analyze_jd(f"{r['title']}\n{r['description']}")
        enriched.append({**r, "ats_overlap_pct": gap["ats_overlap_pct"], "missing_skills": gap["missing_from_resume"]})
        lines.append(
            f"| {r['id']} | {r['score']:.1f} | {gap['ats_overlap_pct']:.0f}% | `{r['ats_vendor']}` | "
            f"{r['company'][:24]} | [{r['title'][:40]}]({r['url']}) | {r['location'][:22]} | `./job_engine.py apply {r['id']}` |"
        )
    lines.append("")
    lines.append("## Top Missing Keywords Across Today's Shortlist")
    miss_counts: dict[str, int] = {}
    for e in enriched:
        for m in e["missing_skills"]:
            miss_counts[m] = miss_counts.get(m, 0) + 1
    top_missing = sorted(miss_counts.items(), key=lambda kv: kv[1], reverse=True)[:10]
    for skill, cnt in top_missing:
        lines.append(f"- **{skill}**: mentioned in {cnt}/{len(enriched)} top JDs")
    lines.append("")

    DIGEST_MD.parent.mkdir(parents=True, exist_ok=True)
    DIGEST_MD.write_text("\n".join(lines), encoding="utf-8")
    send_mac_notification("Morning Job Digest Ready", f"{len(enriched)} live SDE-2 Backend roles ranked in morning_digest.md")
    return {"jobs_in_digest": len(enriched), "digest_path": str(DIGEST_MD), "top_missing_keywords": top_missing[:5]}


def main() -> None:
    parser = argparse.ArgumentParser(description="Overnight Self-Improvement & Morning Job-Prep Loop")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_b = sub.add_parser("benchmark", help="Run safe --dry-run multi-ATS benchmark & log to autoresearch_results.tsv")
    p_b.add_argument("--sample", type=int, default=5)
    p_b.set_defaults(func=lambda a: print(json.dumps(run_ats_benchmark(a.sample), indent=2)))

    p_s = sub.add_parser("sync-and-prep", help="Sync live AIHawk jobs + ATS keyword gap analysis + morning digest")
    p_s.add_argument("--chunks", type=int, default=3)
    p_s.add_argument("--limit", type=int, default=50)
    p_s.set_defaults(func=lambda a: print(json.dumps(run_sync_and_prep(a.chunks, a.limit), indent=2)))

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
