#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
Deterministic Job Discovery, Scoring, Liveness & Autofill Engine.

Integrates:
  1. AIHawk's public 5.6M-job DuckDB/Parquet index (37 ATS sources, rebuilt every 5h)
  2. AIHawk's fast HTTP liveness check (drops closed jobs before opening Chrome)
  3. AIHawk's 17 ATS playbooks (Jobs_Applier_AI_Agent/src/aihawk/plugins/*.md)
  4. Shared persistent real Google Chrome profile (~/.local-agent/chrome-profile)
     so Google Sign-In works seamlessly across Python Playwright & @playwright/mcp
  5. Local SQLite state (data/jobs.db) + self-learning Q&A bank (data/qa_memory.json)

Zero LLM hallucinations for searching, filtering, deduplication, and standard form fills.
"""

from __future__ import annotations

import argparse
import asyncio
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import duckdb
import httpx

import job_discovery
import smart_answerer

WORKSPACE = Path(__file__).resolve().parent
AIHAWK_PLUGINS_DIR = WORKSPACE / "Jobs_Applier_AI_Agent" / "src" / "aihawk" / "plugins"
DATA_DIR = WORKSPACE / "data"
CACHE_DIR = DATA_DIR / "aihawk_cache"
DB_PATH = DATA_DIR / "jobs.db"
QA_MEMORY_PATH = DATA_DIR / "qa_memory.json"
SHORTLIST_JSON = DATA_DIR / "shortlist.json"
REPORT_MD_PATH = DATA_DIR / "applications_report.md"
PROFILE_PATH = WORKSPACE / "candidate_profile.json"
AUTOFILL_JS_PATH = WORKSPACE / "autofill_universal.js"
PROOFS_DIR = DATA_DIR / "proofs"
PORTAL_VAULT_BIN = Path("/Users/amanpareek/Desktop/local-agent/bin/portal-vault")
MCP_CONFIG_PATH = Path.home() / ".smart-job-apply-mcp" / "config.json"
CHROME_PROFILE_DIR = Path.home() / ".local-agent" / "chrome-profile"

MANIFEST_URL = "https://huggingface.co/datasets/feder-cr/jobs/resolve/main/library/manifest.json"
CHUNK_BASE_URL = "https://huggingface.co/datasets/feder-cr/jobs/resolve/main/library/"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# ---------------------------------------------------------------------------
# Deterministic Targeting Rules for Aman Pareek (3+ yrs SDE-2 Backend)
# ---------------------------------------------------------------------------
PREFERRED_CITIES = (
    "noida", "gurugram", "gurgaon", "delhi", "new delhi", "ncr",
    "pune", "mumbai", "navi mumbai", "thane", "hyderabad",
)
INDIA_TOKENS = ("india", "bengaluru", "bangalore", "chennai", "kolkata", "jaipur", "ahmedabad", *PREFERRED_CITIES)

TITLE_INCLUDE_RE = re.compile(
    r"\b("
    r"sde\s*[-]?\s*(?:2|ii)|sde2|swe\s*[-]?\s*(?:2|ii)|"
    r"software\s+(?:development\s+)?engineer(?:\s*[-]?\s*(?:2|ii))?|"
    r"software\s+developer(?:\s*[-]?\s*(?:2|ii))?|"
    r"back[\s-]?end(?:\s+(?:software\s+)?)?(?:engineer|developer)|"
    r"distributed\s+systems?\s+engineer|"
    r"platform\s+engineer|"
    r"member\s+of\s+technical\s+staff|mts(?:\s*[-]?\s*(?:2|ii))?|"
    r"systems?\s+engineer|api\s+engineer|server\s+engineer|"
    r"(?:java|python|c\+\+|golang|go|node\.?js)\s+(?:back[\s-]?end\s+)?(?:engineer|developer)"
    r")\b",
    re.IGNORECASE,
)

TITLE_EXCLUDE_RE = re.compile(
    r"\b("
    r"sde\s*[-]?\s*(?:1|i)(?!i)|sde1|swe\s*[-]?\s*(?:1|i)(?!i)|"
    r"software\s+engineer\s+(?:1|i)(?!i)|junior|jr\.?|entry[\s-]?level|fresher|intern|internship|trainee|graduate|"
    r"principal|staff\s+(?:software|backend|systems|platform|engineer|developer)|distinguished|fellow|"
    r"architect|director|manager|vp|vice\s+president|head\s+of|lead\s+engineer|tech\s+lead|engineering\s+lead|"
    r"front[\s-]?end|ui\s+(?:engineer|developer)|ux|angular|vue|react\s+developer|"
    r"android|ios|swift|flutter|react\s+native|mobile|"
    r"qa|sdet|test\s+automation|manual\s+testing|quality\s+assurance|"
    r"devops\s+support|helpdesk|support\s+engineer|technical\s+support|customer\s+support|"
    r"data\s+analyst|business\s+analyst|sales|recruiter|marketing|product\s+manager|"
    r"firmware|embedded|vlsi|asic|hardware|mechanical|civil|electrical|sap|salesforce\s+admin|servicenow|workday\s+consultant"
    r")\b",
    re.IGNORECASE,
)

# High-value backend / resume skills with weights
SKILL_WEIGHTS: dict[str, float] = {
    "java": 2.5,
    "c++": 2.0,
    "python": 2.0,
    "spring boot": 2.0,
    "aws": 2.5,
    "distributed systems": 3.0,
    "microservices": 2.5,
    "kafka": 2.5,
    "redis": 2.0,
    "dynamodb": 2.0,
    "postgresql": 1.5,
    "postgres": 1.5,
    "mysql": 1.5,
    "sql": 1.0,
    "docker": 1.5,
    "system design": 2.0,
    "rest api": 1.5,
    "api gateway": 1.5,
    "lambda": 1.5,
    "sqs": 1.5,
    "sns": 1.5,
    "event-driven": 2.0,
    "backend": 2.0,
    "back-end": 2.0,
    "high throughput": 1.5,
    "scalab": 1.5,
    "llm": 1.5,
    "ai agent": 2.0,
    "mcp": 2.0,
    "node.js": 1.0,
    "kotlin": 1.0,
    "rust": 1.0,
    "ci/cd": 1.0,
}

# Experience range checks
EXP_MIN_TOO_HIGH_RE = re.compile(
    r"(?:minimum|at\s+least|min\.?|requires?)\s*([6-9]|\d{2})\s*\+?\s*(?:years?|yrs?)|"
    r"\b([6-9]|\d{2})\s*\+\s*(?:years?|yrs?)\s+(?:of\s+)?(?:relevant\s+|industry\s+|software\s+|backend\s+|professional\s+)?exp|"
    r"\b([6-9]|\d{2})\s*(?:to|-)\s*\d+\s*(?:years?|yrs?)\s+(?:of\s+)?(?:relevant\s+|industry\s+|software\s+)?exp",
    re.IGNORECASE,
)
EXP_SWEET_SPOT_RE = re.compile(
    r"\b(?:2|3|4)\s*(?:\+|to|-)\s*(?:5|6|7)?\s*(?:years?|yrs?)\b|"
    r"\b3\+\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Database & Memory Helpers
# ---------------------------------------------------------------------------
def init_db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT UNIQUE NOT NULL,
            company TEXT NOT NULL,
            title TEXT NOT NULL,
            location TEXT NOT NULL,
            country TEXT,
            posted_at TEXT,
            ats_vendor TEXT,
            score REAL DEFAULT 0.0,
            matched_skills TEXT,
            exp_signal TEXT,
            liveness TEXT DEFAULT 'unchecked',
            status TEXT DEFAULT 'new',
            notes TEXT DEFAULT '',
            description TEXT,
            discovered_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS blocked_companies (
            company_lower TEXT PRIMARY KEY,
            reason TEXT DEFAULT '',
            added_at TEXT NOT NULL
        );
        """
    )
    # Seed current employer Amazon as blocked by default
    conn.execute(
        "INSERT OR IGNORE INTO blocked_companies (company_lower, reason, added_at) VALUES (?, ?, ?)",
        ("amazon", "Current employer", datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    return conn


def load_qa_memory() -> dict[str, str]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not QA_MEMORY_PATH.exists():
        QA_MEMORY_PATH.write_text(
            json.dumps(
                {
                    "authorized_to_work_in_india": "Yes",
                    "require_visa_sponsorship_india": "No",
                    "willing_to_relocate": "Yes (Noida, Gurugram, Delhi NCR, Pune, Mumbai, Hyderabad, or Remote)",
                    "current_ctc_lpa": "36.5 LPA (22 LPA base + 6.5 LPA bonus + 8 LPA stock)",
                    "expected_ctc_lpa": "45-50 LPA",
                    "notice_period": "30 days",
                    "highest_education": "B.Tech in Electronics and Communication Engineering, MNIT Jaipur (2023, 8.0/10 CGPA)",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    return json.loads(QA_MEMORY_PATH.read_text(encoding="utf-8"))


def save_qa_memory(data: dict[str, str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    QA_MEMORY_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def detect_ats_vendor(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    mapping = [
        ("greenhouse.io", "greenhouse"),
        ("lever.co", "lever"),
        ("myworkdayjobs.com", "workday"),
        ("ashbyhq.com", "ashby"),
        ("smartrecruiters.com", "smartrecruiters"),
        ("bamboohr.com", "bamboohr"),
        ("workable.com", "workable"),
        ("icims.com", "icims"),
        ("teamtailor.com", "teamtailor"),
        ("paylocity.com", "paylocity"),
        ("personio.", "personio"),
        ("recruitee.com", "recruitee"),
        ("breezy.hr", "breezy"),
        ("applytojob.com", "jazzhr"),
    ]
    for domain, vendor in mapping:
        if domain in host:
            return vendor
    return "custom"


def playbook_path_for(vendor: str) -> str:
    p = AIHAWK_PLUGINS_DIR / f"{vendor}.md"
    return str(p) if p.is_file() else ""


# ---------------------------------------------------------------------------
# AIHawk Parquet Download & Deterministic DuckDB Query
# ---------------------------------------------------------------------------
def download_chunks(num_chunks: int = 3, force_manifest: bool = False) -> list[Path]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    manifest_file = CACHE_DIR / "manifest.json"
    if force_manifest or not manifest_file.exists() or (
        datetime.now().timestamp() - manifest_file.stat().st_mtime > 3600 * 4
    ):
        print(f"Fetching live AIHawk job manifest ({MANIFEST_URL})...")
        req = urllib.request.Request(MANIFEST_URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp:
            manifest_file.write_bytes(resp.read())

    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    print(
        f"Manifest built at {manifest.get('built_at')} — "
        f"{manifest.get('rows_out', 0):,} total live postings across 37 ATS sources."
    )

    base_url = manifest.get("base_url") or CHUNK_BASE_URL.rstrip("/")
    chunks = [c for c in manifest.get("chunks", []) if not c.get("titles_only")][:num_chunks]
    local_files: list[Path] = []
    for c in chunks:
        name = c["name"]
        dest = CACHE_DIR / name
        expected_bytes = c.get("bytes", 0)
        if not dest.exists() or (expected_bytes and dest.stat().st_size != expected_bytes):
            url = f"{base_url.rstrip('/')}/{name}"
            mb = expected_bytes / (1024 * 1024)
            print(f"Downloading {name} ({mb:.1f} MB, {c.get('oldest', '')[:10]} -> {c.get('newest', '')[:10]})...")
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            tmp = dest.with_suffix(".tmp")
            with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
                while chunk := resp.read(262144):
                    out.write(chunk)
            tmp.replace(dest)
        else:
            print(f"Using cached {name} ({dest.stat().st_size / (1024 * 1024):.1f} MB)")
        local_files.append(dest)
    return local_files


FOREIGN_LOC_RE = re.compile(
    r"\b(united states|usa|u\.s\.a?\.?|redmond|seattle|san francisco|bay area|new york|austin|boston|chicago|"
    r"california|washington|texas|virginia|canada|toronto|vancouver|united kingdom|uk|london|europe|emea|"
    r"germany|berlin|munich|france|paris|ireland|dublin|netherlands|amsterdam|australia|sydney|melbourne|"
    r"singapore|tokyo|japan|korea|seoul|latam|brazil|mexico|poland|spain|italy|israel|dubai|uae)\b",
    re.IGNORECASE,
)


def location_match(location: str, country: str, description: str) -> tuple[bool, float, str]:
    """Strict INDIA-ONLY location matcher (preferred Indian cities + India Remote)."""
    loc_l = (location or "").lower()
    ctry_l = (country or "").lower()
    combined = f"{loc_l} {ctry_l}"

    # Hard reject non-India countries/cities unless an Indian city/India is explicitly co-listed
    has_india_city = any(re.search(rf"\b{re.escape(city)}\b", loc_l) for city in PREFERRED_CITIES)
    has_india = has_india_city or ("india" in combined) or ctry_l == "in"
    if not has_india:
        return False, 0.0, ""
    if FOREIGN_LOC_RE.search(loc_l) and not has_india_city:
        return False, 0.0, ""

    # Direct preferred Indian city hit
    for city in PREFERRED_CITIES:
        if re.search(rf"\b{re.escape(city)}\b", loc_l):
            return True, 1.0, city.title()

    # Remote specifically in India
    if "remote" in combined and has_india:
        return True, 0.95, "Remote (India)"

    # Explicit "India" with unspecified city (excluding non-preferred Indian cities)
    if loc_l.strip() in ("india", "in") or (
        has_india
        and not re.search(
            r"\b(bengaluru|bangalore|karnataka|chennai|tamil nadu|kolkata|west bengal|ahmedabad|gujarat|jaipur|rajasthan|kochi|kerala|coimbatore|indore|chandigarh)\b",
            loc_l,
        )
    ):
        return True, 0.75, "India"

    return False, 0.0, ""


def score_posting(
    title: str, company: str, location: str, country: str, description: str
) -> tuple[float, list[str], str] | None:
    """Return (score_0_to_100, matched_skills, exp_signal) or None if excluded."""
    if not title or not TITLE_INCLUDE_RE.search(title):
        return None
    if TITLE_EXCLUDE_RE.search(title):
        return None

    loc_ok, loc_score, loc_label = location_match(location, country, description)
    if not loc_ok:
        return None

    desc = description or ""
    desc_l = desc.lower()
    title_l = title.lower()

    # Reject if JD explicitly requires >= 6 years minimum
    if EXP_MIN_TOO_HIGH_RE.search(desc_l):
        return None

    # Reject pure frontend/mobile/QA roles disguised under generic "Software Engineer" title
    if "software engineer" in title_l or "software developer" in title_l:
        if re.search(r"\b(react|angular|vue|css|html5)\b", desc_l) and not re.search(
            r"\b(backend|back-end|microservices|distributed|kafka|java|spring|c\+\+|python|aws|api|database|sql|postgres|mysql|redis)\b",
            desc_l,
        ):
            return None

    # Experience sweet spot signal
    exp_signal = "unspecified"
    exp_bonus = 0.0
    m_sweet = EXP_SWEET_SPOT_RE.search(desc_l)
    if m_sweet:
        exp_signal = m_sweet.group(0).strip()
        exp_bonus = 18.0
    elif re.search(r"\b(sde\s*[-]?\s*(?:2|ii)|sde2|engineer\s+(?:2|ii)|mts\s*[-]?\s*2)\b", title_l):
        exp_signal = "SDE-2 title"
        exp_bonus = 20.0
    elif "senior" in title_l:
        exp_signal = "Senior title (<=5y)"
        exp_bonus = 10.0

    # Skill overlap scoring
    matched: list[str] = []
    skill_pts = 0.0
    combined_text = f"{title_l}\n{desc_l}"
    for skill, weight in SKILL_WEIGHTS.items():
        pat = rf"(?<![a-z0-9]){re.escape(skill)}(?![a-z0-9])" if skill != "scalab" else r"scalab"
        if re.search(pat, combined_text):
            matched.append(skill)
            skill_pts += weight

    # Require at least 2 real backend/cloud/language signals when description is present
    if len(desc) > 200 and len(matched) < 2:
        return None

    # Title bonus for strong SDE-2 / Backend titles
    title_bonus = 0.0
    if re.search(r"\b(sde\s*[-]?\s*(?:2|ii)|sde2|software\s+(?:development\s+)?engineer\s+(?:2|ii))\b", title_l):
        title_bonus = 22.0
    elif re.search(r"\b(back[\s-]?end|distributed|platform|mts|member\s+of\s+technical\s+staff)\b", title_l):
        title_bonus = 18.0
    else:
        title_bonus = 10.0

    # Normalize skill points (cap at 45) + location (cap at 15) + title (22) + exp (18) = 100
    total = min(45.0, skill_pts * 2.8) + (loc_score * 15.0) + title_bonus + exp_bonus
    return round(min(100.0, total), 1), matched[:12], f"{exp_signal} | {loc_label}"


# ---------------------------------------------------------------------------
# Fast HTTP Liveness Check (from AIHawk's liveness.py)
# ---------------------------------------------------------------------------
async def check_single_liveness(client: httpx.AsyncClient, url: str, vendor: str) -> str:
    try:
        if vendor == "greenhouse":
            parts = urlsplit(url)
            m = re.match(r"^/([^/]+)/jobs/(\d+)", parts.path)
            if m and (parts.hostname or "").lower() in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
                api = f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}"
                r = await client.get(api, timeout=8.0)
                if r.status_code == 200:
                    return "open"
                if r.status_code == 404:
                    return "closed"
        if vendor == "workday":
            parts = urlsplit(url)
            host = (parts.hostname or "").lower()
            path = re.sub(r"/(?:apply|applyManually)/?$", "", parts.path)
            m = re.match(r"^/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/job/(.+)$", path)
            if m and host.endswith(".myworkdayjobs.com"):
                api = f"https://{host}/wday/cxs/{host.split('.')[0]}/{m.group(1)}/job/{m.group(2)}"
                r = await client.get(api, timeout=8.0)
                if r.status_code == 200:
                    return "open"
                if r.status_code in (403, 404) and ("S22" in r.text or r.status_code == 404):
                    return "closed"
        r = await client.get(url, follow_redirects=True, timeout=8.0)
        final_url = str(r.url).lower()
        body_head = r.text[:15000].lower()
        if r.status_code == 404:
            if vendor in ("lever", "ashby", "greenhouse", "bamboohr"):
                return "closed"
        if "error=true" in final_url or "workable.com/oops" in final_url or "jobnotfound" in final_url:
            return "closed"
        if "no longer available" in body_head or "job has been closed" in body_head or "position has been filled" in body_head:
            return "closed"
        if r.status_code == 200:
            return "open"
    except Exception:
        return "unclear"
    return "unclear"


async def verify_liveness_batch(rows: list[dict[str, Any]]) -> dict[str, str]:
    sem = asyncio.Semaphore(15)
    results: dict[str, str] = {}

    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}) as client:
        async def _one(row: dict[str, Any]) -> None:
            async with sem:
                results[row["url"]] = await check_single_liveness(client, row["url"], row["ats_vendor"])

        await asyncio.gather(*(_one(r) for r in rows))
    return results


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def cmd_sync(args: argparse.Namespace) -> None:
    conn = init_db()
    blocked = {r[0] for r in conn.execute("SELECT company_lower FROM blocked_companies").fetchall()}
    parquet_files = download_chunks(num_chunks=args.chunks, force_manifest=args.refresh)

    file_list_sql = "[" + ", ".join(f"'{p.as_posix()}'" for p in parquet_files) + "]"
    print("Querying DuckDB locally (0 LLM tokens)...")
    dcon = duckdb.connect()
    # Broad fast SQL pre-filter on India/Remote + tech titles before fine-grained Python scoring
    query = f"""
        SELECT DISTINCT ON (url)
            url, title, company, location, country, posted_at, description
        FROM read_parquet({file_list_sql})
        WHERE (
            lower(coalesce(country, '')) IN ('in', 'india', '', 'remote', 'global', 'worldwide')
            OR regexp_matches(lower(coalesce(location, '')), 'india|noida|gurugram|gurgaon|delhi|ncr|pune|mumbai|hyderabad|remote')
        )
        AND regexp_matches(lower(coalesce(title, '')), 'sde|swe|software|backend|back-end|back end|distributed|platform|technical staff|mts|java|python|c\\+\\+|systems|server|api')
    """
    raw_rows = dcon.execute(query).fetchall()
    dcon.close()
    print(f"SQL pre-filter returned {len(raw_rows):,} candidates. Running deterministic SDE-2 Backend scorer...")

    candidates: list[dict[str, Any]] = []
    for url, title, company, location, country, posted_at, description in raw_rows:
        comp_str = (company or "Unknown").strip()
        if any(b in comp_str.lower() for b in blocked):
            continue
        res = score_posting(title or "", comp_str, location or "", country or "", description or "")
        if res is None:
            continue
        score, skills, exp_signal = res
        if score < args.min_score:
            continue
        candidates.append(
            {
                "url": url,
                "company": comp_str,
                "title": (title or "").strip(),
                "location": (location or "").strip(),
                "country": (country or "").strip(),
                "posted_at": str(posted_at or ""),
                "ats_vendor": detect_ats_vendor(url),
                "score": score,
                "matched_skills": ", ".join(skills),
                "exp_signal": exp_signal,
                "description": (description or "")[:8000],
            }
        )

    candidates.sort(key=lambda r: (r["score"], r["posted_at"]), reverse=True)
    # Deduplicate identical (company, title, location) postings from multi-region boards
    seen_keys: set[tuple[str, str, str]] = set()
    deduped: list[dict[str, Any]] = []
    for c in candidates:
        k = (c["company"].lower(), c["title"].lower(), c["location"].lower())
        if k not in seen_keys:
            seen_keys.add(k)
            deduped.append(c)
    top_candidates = deduped[: args.limit]
    print(f"Deterministic scorer matched {len(deduped)} unique relevant SDE-2 Backend roles; verifying live status on top {len(top_candidates)}...")

    live_map = asyncio.run(verify_liveness_batch(top_candidates)) if top_candidates and not args.skip_liveness else {}

    now = datetime.now(timezone.utc).isoformat()
    open_count = 0
    closed_count = 0
    for c in top_candidates:
        status_live = live_map.get(c["url"], "unchecked")
        c["liveness"] = status_live
        if status_live == "closed":
            closed_count += 1
            continue
        open_count += 1
        conn.execute(
            """
            INSERT INTO jobs (url, company, title, location, country, posted_at, ats_vendor, score, matched_skills, exp_signal, liveness, status, description, discovered_at, updated_at)
            VALUES (:url, :company, :title, :location, :country, :posted_at, :ats_vendor, :score, :matched_skills, :exp_signal, :liveness, 'new', :description, :now, :now)
            ON CONFLICT(url) DO UPDATE SET
                score=excluded.score,
                matched_skills=excluded.matched_skills,
                exp_signal=excluded.exp_signal,
                liveness=excluded.liveness,
                updated_at=excluded.updated_at
            """,
            {**c, "now": now},
        )
    conn.commit()
    print(f"Saved {open_count} live/open jobs (filtered out {closed_count} closed postings).")

    # Export clean shortlist JSON for Claude Code / Playwright MCP
    shortlist = [
        {
            **dict(r),
            "playbook": playbook_path_for(r["ats_vendor"]),
        }
        for r in conn.execute(
            """
            SELECT id, company, title, location, ats_vendor, score, matched_skills, exp_signal, liveness, status, posted_at, url
            FROM jobs
            WHERE status = 'new' AND liveness != 'closed'
            ORDER BY score DESC, posted_at DESC
            LIMIT 40
            """
        ).fetchall()
    ]
    SHORTLIST_JSON.write_text(json.dumps(shortlist, indent=2), encoding="utf-8")
    print(f"Shortlist exported to {SHORTLIST_JSON}\n")
    _print_table(shortlist[:20])


def _print_table(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("No matching jobs found.")
        return
    print(f"{'ID':>4} | {'Score':>5} | {'ATS':<12} | {'Company':<22} | {'Title':<38} | {'Location':<22} | {'Live'}")
    print("-" * 122)
    for r in rows:
        print(
            f"{r['id']:>4} | {r['score']:>5.1f} | {r['ats_vendor']:<12} | "
            f"{r['company'][:22]:<22} | {r['title'][:38]:<38} | {r['location'][:22]:<22} | {r['liveness']}"
        )


def cmd_list(args: argparse.Namespace) -> None:
    conn = init_db()
    if getattr(args, "no_login_only", False):
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, company, title, location, ats_vendor, score, matched_skills, exp_signal, liveness, status, posted_at, url
                FROM jobs
                WHERE status = ? AND liveness != 'closed'
                  AND ats_vendor IN ('greenhouse', 'lever', 'ashby', 'smartrecruiters', 'bamboohr', 'workable')
                ORDER BY score DESC, posted_at DESC
                LIMIT ?
                """,
                (args.status, args.limit),
            ).fetchall()
        ]
    else:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, company, title, location, ats_vendor, score, matched_skills, exp_signal, liveness, status, posted_at, url
                FROM jobs
                WHERE status = ? AND liveness != 'closed'
                ORDER BY score DESC, posted_at DESC
                LIMIT ?
                """,
                (args.status, args.limit),
            ).fetchall()
        ]
    _print_table(rows)
    if args.urls:
        print("\nURLs:")
        for r in rows:
            print(f"  [{r['id']}] {r['company']} - {r['title']}: {r['url']}")


def cmd_show(args: argparse.Namespace) -> None:
    conn = init_db()
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (args.job_id,)).fetchone()
    if not row:
        print(f"Job ID {args.job_id} not found.")
        sys.exit(1)
    r = dict(row)
    pb = playbook_path_for(r["ats_vendor"])
    print(f"ID:       {r['id']}")
    print(f"Company:  {r['company']}")
    print(f"Title:    {r['title']}")
    print(f"Location: {r['location']}")
    print(f"ATS:      {r['ats_vendor']}" + (f" (playbook: {pb})" if pb else ""))
    print(f"Score:    {r['score']} | Signal: {r['exp_signal']}")
    print(f"Skills:   {r['matched_skills']}")
    print(f"Status:   {r['status']} | Liveness: {r['liveness']}")
    print(f"URL:      {r['url']}")
    print("\n--- Description (first 1500 chars) ---")
    clean_desc = re.sub(r"<[^>]+>", " ", html.unescape(r["description"] or ""))
    clean_desc = re.sub(r"\s+", " ", clean_desc).strip()
    print(clean_desc[:1500])


def cmd_login(args: argparse.Namespace) -> None:
    CHROME_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    chrome_bin = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if not Path(chrome_bin).exists():
        print("Google Chrome not found at /Applications/Google Chrome.app")
        sys.exit(1)
    urls = [
        "https://accounts.google.com/",
        "https://www.linkedin.com/login",
        "https://www.naukri.com/nlogin/login",
        "https://wellfound.com/login",
    ]
    print(f"Launching real Google Chrome with shared agent profile: {CHROME_PROFILE_DIR}")
    print("Remote debugging enabled on http://127.0.0.1:9222 so job_engine.py can reuse this live window without profile-lock errors.")
    print("Sign in with Google / OTP once. You can keep this Chrome open (for job_engine.py) or close it (for @playwright/mcp).")
    subprocess.Popen(
        [
            chrome_bin,
            f"--user-data-dir={CHROME_PROFILE_DIR}",
            "--remote-debugging-port=9222",
            "--no-first-run",
            *urls,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _detect_page_blocker(page: Any) -> str:
    """Detect login walls or CAPTCHAs before attempting form autofill."""
    url = (page.url or "").lower()
    if any(k in url for k in ("/login", "/signin", "/sign-in", "authwall", "accounts.google.com", "checkpoint/challenge")):
        return "LOGIN_REQUIRED"
    try:
        body = (page.inner_text("body") or "")[:4000].lower()
    except Exception:
        body = ""
    if any(m in body for m in ("verify you are human", "just a moment...", "cloudflare", "captcha", "i'm not a robot")):
        return "CAPTCHA_DETECTED"
    if any(
        m in body
        for m in (
            "sign in to apply",
            "log in to apply",
            "login to apply",
            "sign in to continue",
            "create account",
            "sign in with your workday",
            "already have an account? sign in",
        )
    ):
        # Only flag as login blocker if there is no visible email/first-name application input yet
        try:
            has_app_form = page.locator("input[name*='first_name'], input[id*='first_name'], input[type='file']").count() > 0
        except Exception:
            has_app_form = False
        if not has_app_form:
            return "LOGIN_REQUIRED"
    return ""


def cmd_apply(args: argparse.Namespace) -> None:
    """Open job in persistent Chrome via Playwright and deterministically autofill standard fields."""
    from playwright.sync_api import sync_playwright

    conn = init_db()
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (args.job_id,)).fetchone()
    if not row:
        print(f"Job ID {args.job_id} not found.")
        sys.exit(1)
    job = dict(row)
    profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    mcp_cfg = json.loads(MCP_CONFIG_PATH.read_text(encoding="utf-8"))
    af = mcp_cfg.get("autofill", {})
    p = profile["personal"]
    resume_path = p["resume_pdf"]
    if not Path(resume_path).is_file():
        resume_path = str(Path.home() / "Downloads" / "Aman_2026_resume.pdf")

    CHROME_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    dry_run = bool(getattr(args, "dry_run", False))
    print(f"\nOpening [{job['id']}] {job['company']} — {job['title']} ({job['ats_vendor']})" + (" [DRY-RUN]" if dry_run else ""))
    print(f"URL: {job['url']}")
    if pb := playbook_path_for(job["ats_vendor"]):
        print(f"AIHawk ATS Playbook available: {pb}")

    with sync_playwright() as pw:
        browser = None
        cdp_attached = False
        context = None
        cdp_ep, _ = _resolve_cdp_endpoint()

        if cdp_ep and not dry_run:
            browser = pw.chromium.connect_over_cdp(cdp_ep, timeout=45000)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            cdp_attached = True
        else:
            try:
                context = pw.chromium.launch_persistent_context(
                    user_data_dir=str(CHROME_PROFILE_DIR),
                    channel="chrome",
                    headless=dry_run,
                    viewport={"width": 1360, "height": 900},
                )
                page = context.pages[0] if context.pages else context.new_page()
            except Exception as e:
                if "ProcessSingleton" in str(e) or "SingletonLock" in str(e):
                    if dry_run:
                        # Fallback to ephemeral headless Chrome so dry-run QA never conflicts with an open browser window
                        browser = pw.chromium.launch(channel="chrome", headless=True)
                        context = browser.new_context(viewport={"width": 1360, "height": 900})
                        page = context.new_page()
                    else:
                        print(
                            "\n[CHROME PROFILE LOCKED] Another Chrome window is already using ~/.local-agent/chrome-profile.\n"
                            "Close that Chrome window (or restart it via './job_engine.py login' which enables port 9222) and re-run."
                        )
                        sys.exit(1)
                else:
                    raise

        def _cleanup() -> None:
            if cdp_attached:
                try:
                    page.close()
                except Exception:
                    pass
            else:
                try:
                    if context:
                        context.close()
                except Exception:
                    pass
                try:
                    if browser:
                        browser.close()
                except Exception:
                    pass
        page.goto(job["url"], wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)

        # Dismiss common cookie banners first (e.g. SmartRecruiters OneTrust)
        for cookie_sel in ["#onetrust-reject-all-handler", "#onetrust-accept-btn-handler", "button:has-text('Accept Cookies')"]:
            try:
                loc = page.locator(cookie_sel).first
                if loc.is_visible(timeout=600):
                    loc.click()
                    page.wait_for_timeout(500)
                    break
            except Exception:
                pass

        # ATS-specific apply-flow entry (from AIHawk playbooks)
        if job["ats_vendor"] == "smartrecruiters":
            try:
                page.locator("#st-apply, a:has-text(\"I'm interested\")").first.wait_for(state="visible", timeout=8000)
                page.locator("#st-apply, a:has-text(\"I'm interested\")").first.click()
                page.wait_for_timeout(3500)
            except Exception:
                pass
        elif job["ats_vendor"] == "workday":
            try:
                page.locator('[data-automation-id="adventureButton"], a:has-text("Apply")').first.wait_for(state="visible", timeout=10000)
                page.locator('[data-automation-id="adventureButton"], a:has-text("Apply")').first.click()
                page.wait_for_timeout(2500)
                manual_btn = page.locator('[data-automation-id="applyManually"], a:has-text("Apply Manually"), button:has-text("Apply Manually")').first
                if manual_btn.is_visible(timeout=4000):
                    manual_btn.click()
                    page.wait_for_timeout(3000)
            except Exception:
                pass
        else:
            # Generic / Greenhouse / Lever / Ashby apply trigger (skip if form is already visible on Greenhouse)
            if page.locator("input#first_name, input[name='first_name']").count() == 0:
                for sel in [
                    "a:has-text('Apply for this job')",
                    "button:has-text('Apply for this job')",
                    "a:has-text('Apply Now')",
                    "button:has-text('Apply Now')",
                    "button:has-text('Apply')",
                    "a:has-text('Apply')",
                ]:
                    try:
                        loc = page.locator(sel).first
                        if loc.is_visible(timeout=800):
                            loc.click()
                            page.wait_for_timeout(2500)
                            break
                    except Exception:
                        pass

        blocker = _detect_page_blocker(page)
        if blocker == "LOGIN_REQUIRED":
            print(f"[LOGIN REQUIRED] {job['company']} ({job['ats_vendor']}) requires signing in first (URL: {page.url}).")
            if dry_run:
                _cleanup()
                return
            print("Please sign in inside the open Chrome window (or run './job_engine.py login'), then press Enter to continue autofill...")
            input()
        elif blocker == "CAPTCHA_DETECTED":
            print(f"[CAPTCHA DETECTED] Human verification required on {page.url}.")
            if dry_run:
                _cleanup()
                return
            print("Solve the CAPTCHA in Chrome, then press Enter to continue autofill...")
            input()

        # Handle ATS forms embedded in iframes (only switch if main_frame has no form inputs)
        target_frame = page.main_frame
        if page.main_frame.locator("input[type='email'], input[name*='first'], input[id*='first'], input[type='file']").count() == 0:
            for f in page.frames:
                if f != page.main_frame and f.locator("input[type='email'], input[name*='first'], input[id*='first'], input[type='file']").count() > 0:
                    target_frame = f
                    break

        # Deterministic Universal Autofill (0 LLM calls, ~2s, covers text/select/radio/combobox/checkbox/PIN-repair)
        report = _run_universal_autofill(target_frame, resume_path)
        print(json.dumps(report, indent=2))

        if dry_run:
            print("[DRY-RUN COMPLETE] Form NOT submitted.")
            _cleanup()
            return

        print("\nReview the form in Chrome, complete any custom/captcha fields, and click Submit.")
        ans = input("Mark status in DB? [a=applied / s=skipped / enter=leave as new]: ").strip().lower()
        now = datetime.now(timezone.utc).isoformat()
        if ans == "a":
            conn.execute("UPDATE jobs SET status='applied', updated_at=? WHERE id=?", (now, job["id"]))
            conn.commit()
            print(f"Marked job {job['id']} as APPLIED.")
        elif ans == "s":
            conn.execute("UPDATE jobs SET status='skipped', updated_at=? WHERE id=?", (now, job["id"]))
            conn.commit()
            print(f"Marked job {job['id']} as SKIPPED.")
        _cleanup()


def cmd_search(args: argparse.Namespace) -> None:
    """Search local SQLite + cached AIHawk Parquet chunks for a specific company or keyword."""
    conn = init_db()
    comp = (args.company or "").strip().lower()
    kw = (args.query or "").strip().lower()

    # 1. Search SQLite jobs.db
    rows = conn.execute(
        """
        SELECT id, company, title, location, ats_vendor, score, liveness, status, url
        FROM jobs
        WHERE (? = '' OR lower(company) LIKE ?)
          AND (? = '' OR lower(title) LIKE ? OR lower(coalesce(description, '')) LIKE ?)
        ORDER BY score DESC
        LIMIT ?
        """,
        (comp, f"%{comp}%", kw, f"%{kw}%", f"%{kw}%", args.limit),
    ).fetchall()
    found = [dict(r) for r in rows]

    # 2. Also scan cached AIHawk Parquet chunks directly for broader company matches
    parquets = sorted(CACHE_DIR.glob("jobs_*.parquet"))
    if parquets and len(found) < args.limit:
        dcon = duckdb.connect()
        flist = "[" + ", ".join(f"'{p.as_posix()}'" for p in parquets) + "]"
        p_rows = dcon.execute(
            f"""
            SELECT DISTINCT ON (url) company, title, location, country, url
            FROM read_parquet({flist}, union_by_name=true)
            WHERE (? = '' OR lower(coalesce(company, '')) LIKE ?)
              AND (? = '' OR lower(coalesce(title, '')) LIKE ?)
              AND (
                lower(coalesce(country, '')) IN ('in', 'india', 'remote')
                OR regexp_matches(lower(coalesce(location, '')), 'india|noida|gurugram|gurgaon|delhi|ncr|pune|mumbai|hyderabad|remote')
              )
            LIMIT ?
            """,
            [comp, f"%{comp}%", kw, f"%{kw}%", args.limit],
        ).fetchall()
        dcon.close()
        existing_urls = {r["url"] for r in found}
        for c, t, loc, _, url in p_rows:
            if url not in existing_urls and job_discovery.is_strictly_india(loc or "", t or "", url or ""):
                found.append(
                    {
                        "id": 0,
                        "company": c or "",
                        "title": t or "",
                        "location": loc or "",
                        "ats_vendor": detect_ats_vendor(url),
                        "score": 0.0,
                        "liveness": "parquet",
                        "status": "new",
                        "url": url,
                    }
                )

    if found:
        _print_table(found[: args.limit])
        print("\nURLs:")
        for r in found[: args.limit]:
            print(f"  {r['company']} — {r['title']} ({r['location']}): {r['url']}")
    else:
        q = "+".join(filter(None, [args.company, args.query or "Software Engineer II Backend"])).replace(" ", "+")
        print(f"No cached AIHawk postings found for company='{args.company}' query='{args.query}'.")
        print("Use Playwright MCP in your live logged-in Chrome to search directly (NO Easy Apply filter!):")
        print(f"  LinkedIn (external + all): https://www.linkedin.com/jobs/search/?keywords={q}&location=India")
        if comp:
            print(f"  Direct careers search:     use ddg-search for '{args.company} careers software engineer II India'")


def cmd_status(args: argparse.Namespace) -> None:
    """Deterministic health & login status check across Ollama, Chrome profile, sessions, and SQLite."""
    conn = init_db()
    qa = load_qa_memory()

    # 1. Ollama health
    ollama_ok = False
    models: list[str] = []
    try:
        r = httpx.get("http://127.0.0.1:11434/api/tags", timeout=3.0)
        if r.status_code == 200:
            ollama_ok = True
            models = [m["name"] for m in r.json().get("models", [])]
    except Exception:
        pass

    # 2. Check real auth cookies in shared Chrome profile + smart-job-apply-mcp sessions
    def _cookie_check(cookies_db: Path, host_like: str, name_exact: str | None = None) -> bool:
        if not cookies_db.is_file():
            return False
        try:
            c = sqlite3.connect(f"file:{cookies_db}?mode=ro", uri=True)
            if name_exact:
                row = c.execute("SELECT 1 FROM cookies WHERE host_key LIKE ? AND name = ? LIMIT 1", (host_like, name_exact)).fetchone()
            else:
                row = c.execute("SELECT 1 FROM cookies WHERE host_key LIKE ? LIMIT 1", (host_like,)).fetchone()
            c.close()
            return row is not None
        except Exception:
            return False

    shared_cookies = CHROME_PROFILE_DIR / "Default" / "Cookies"
    smart_li_cookies = Path.home() / ".smart-job-apply-mcp" / "browser-profiles" / "linkedin" / "Default" / "Cookies"
    google_logged = _cookie_check(shared_cookies, "%google.com%", "SID")
    li_logged = _cookie_check(shared_cookies, "%linkedin.com%", "li_at") or _cookie_check(smart_li_cookies, "%linkedin.com%", "li_at")
    naukri_sess = (Path.home() / ".smart-job-apply-mcp" / "sessions" / "naukri.json").is_file() or _cookie_check(shared_cookies, "%naukri.com%")

    # 3. DB stats
    counts = dict(conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
    blocked = [r[0] for r in conn.execute("SELECT company_lower FROM blocked_companies").fetchall()]
    resume_ok = (WORKSPACE / "resume" / "Aman_2026_resume.pdf").is_file()

    print("=== Job Apply Agent Health & Status ===")
    print(f"Ollama API (11434): {'OK' if ollama_ok else 'DOWN'} | Models: {', '.join(models) if models else 'none'}")
    print(f"Resume PDF:         {'OK' if resume_ok else 'MISSING'} ({WORKSPACE / 'resume' / 'Aman_2026_resume.pdf'})")
    print(f"Google Login:       {'LOGGED IN' if google_logged else 'NOT LOGGED IN (run ./job_engine.py login)'}")
    print(f"LinkedIn Login:     {'LOGGED IN (li_at verified)' if li_logged else 'NOT LOGGED IN (run ./job_engine.py login)'}")
    print(f"Naukri Login:       {'LOGGED IN' if naukri_sess else 'NOT LOGGED IN (run ./job_engine.py login)'}")
    print(f"Jobs in SQLite DB:  new={counts.get('new', 0)}, applied={counts.get('applied', 0)}, skipped={counts.get('skipped', 0)}")
    print(f"Blocked companies:  {', '.join(blocked) if blocked else 'none'}")
    print(f"Learned Q&A items:  {len(qa)} ({QA_MEMORY_PATH})")


def cmd_mark(args: argparse.Namespace) -> None:
    conn = init_db()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("UPDATE jobs SET status=?, notes=?, updated_at=? WHERE id=?", (args.status, args.notes or "", now, args.job_id))
    conn.commit()
    print(f"Updated job {args.job_id} -> {args.status}")


def cmd_block(args: argparse.Namespace) -> None:
    conn = init_db()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR REPLACE INTO blocked_companies (company_lower, reason, added_at) VALUES (?, ?, ?)",
        (args.company.strip().lower(), args.reason or "User blocked", now),
    )
    conn.execute("UPDATE jobs SET status='skipped', updated_at=? WHERE lower(company) LIKE ?", (now, f"%{args.company.strip().lower()}%"))
    conn.commit()
    print(f"Blocked company '{args.company}' and skipped existing matching jobs.")


def _run_universal_autofill(
    target_frame: Any,
    resume_path: str,
    address_pref: str = "",
    company_hint: str = "",
    title_hint: str = "",
    use_smart_ai: bool = True,
) -> dict[str, Any]:
    """Inject autofill_universal.js and execute window.__AMAN_AUTOFILL__() in ~1-2 seconds."""
    js_src = AUTOFILL_JS_PATH.read_text(encoding="utf-8")
    opts = {"address": address_pref} if address_pref else {}
    report = target_frame.evaluate(
        """async ([src, opts]) => {
            (0, eval)(src);
            const r1 = await window.__AMAN_AUTOFILL__(opts);
            // If comboboxes (e.g. Application location) were filled, a dynamic section (e.g. Work Auth) may have appeared -> quick 2nd pass!
            if ((r1.filled_comboboxes || []).length > 0) {
                await new Promise(r => setTimeout(r, 700));
                const r2 = await window.__AMAN_AUTOFILL__(opts);
                for (const k of ['filled_text', 'fixed_mismatches', 'filled_selects', 'filled_radios', 'filled_checkboxes', 'filled_comboboxes']) {
                    r2[k] = [...(r1[k] || []), ...(r2[k] || [])];
                }
                return r2;
            }
            return r1;
        }""",
        [js_src, opts],
    )
    # Trusted Playwright dropdown/searchBox fallback for React-Select v5 (Greenhouse/Lever/Ashby), SmartRecruiters Shadow DOM spl-autocomplete & Workday listboxes
    def _field_locator(item: dict[str, Any]) -> Any:
        fid = item.get("id") or ""
        fname = item.get("name") or ""
        if fid:
            # Always use [id="..."] instead of #id so numeric/UUID IDs (e.g. DoorDash "74710", Ashby "5877dcec-...") NEVER throw CSS SyntaxError!
            safe_id = fid.replace("\\", "\\\\").replace('"', '\\"')
            return target_frame.locator(f'[id="{safe_id}"]').first
        if fname:
            safe_name = fname.replace("\\", "\\\\").replace('"', '\\"')
            return target_frame.locator(f'[name="{safe_name}"]').first
        return None

    rem_combos = [
        r for r in report.get("remaining_unfilled", [])
        if (r.get("role") in ("combobox", "button") or r.get("tag") == "button" or "search" in r.get("label", "") or "phonecode" in r.get("id", "").lower() or "source" in r.get("id", "").lower())
        and (r.get("id") or r.get("name"))
    ]
    if rem_combos:
        filled_pw_combos = []
        opt_sel = "[role='option'], .select__option, [class*='select__option'], [data-automation-id='promptOption'], .cx-select__list-item--content, spl-select-item, .c-spl-select-item, [class*='autocomplete-item']"
        for rc in rem_combos:
            cid = rc.get("id") or rc.get("name") or ""
            dec = target_frame.evaluate("(lab) => window.__AMAN_CLASSIFY__ ? window.__AMAN_CLASSIFY__(lab) : {kind:'unknown'}", rc["label"] + " " + cid)
            if dec.get("kind") in ("unknown", "sensitive"):
                continue
            targets = [dec.get("value"), *(dec.get("alts") or [])]
            targets = [t for t in targets if t]
            if not targets:
                continue
            try:
                loc = _field_locator(rc)
                if loc is None or loc.count() == 0:
                    continue
                loc.scroll_into_view_if_needed()
                # For React-Select v5 (Greenhouse), clicking .select__control guarantees focus & opens the menu cleanly
                try:
                    ctrl = loc.locator("xpath=ancestor::div[contains(@class,'select__control')][1]").first
                    if ctrl.count() > 0 and ctrl.is_visible(timeout=250):
                        ctrl.click(force=True, timeout=1500)
                    else:
                        loc.click(force=True, timeout=2000)
                except Exception:
                    loc.click(force=True, timeout=2000)
                target_frame.page.wait_for_timeout(350)
                picked = False
                for tgt in targets:
                    opt = target_frame.locator(opt_sel).filter(has_text=re.compile(rf"^{re.escape(tgt)}$", re.I)).first
                    if opt.count() == 0 or not opt.is_visible(timeout=250):
                        try:
                            loc.focus(timeout=1000)
                            target_frame.page.keyboard.press("Meta+A")
                            target_frame.page.keyboard.press("Backspace")
                            target_frame.page.keyboard.type(tgt, delay=25)
                            # React-Select / SmartRecruiters / Google Places remote typeahead need ~800ms to filter
                            target_frame.page.wait_for_timeout(850)
                        except Exception:
                            pass
                        opt = target_frame.locator(opt_sel).filter(has_text=re.compile(rf"^{re.escape(tgt)}$", re.I)).first
                        if opt.count() == 0 or not opt.is_visible(timeout=250):
                            opt = target_frame.locator(opt_sel).filter(has_text=re.compile(rf"^{re.escape(tgt)}(\b|,|\s|$)", re.I)).first
                        if opt.count() == 0 or not opt.is_visible(timeout=250):
                            opt = target_frame.locator(opt_sel).filter(has_text=re.compile(rf"{re.escape(tgt)}", re.I)).first
                        if opt.count() == 0 or not opt.is_visible(timeout=250):
                            opt = target_frame.locator(opt_sel).first
                    if opt.count() > 0 and opt.is_visible(timeout=500):
                        opt.click(force=True, timeout=1500)
                        filled_pw_combos.append(f"{cid}={tgt}")
                        picked = True
                        target_frame.page.wait_for_timeout(250)
                        break
                if not picked:
                    try:
                        target_frame.page.keyboard.press("Meta+A")
                        target_frame.page.keyboard.press("Backspace")
                    except Exception:
                        pass
                    target_frame.page.keyboard.press("Escape")
            except Exception:
                pass
        if filled_pw_combos:
            # Re-check remaining_unfilled cleanly after trusted clicks
            report2 = target_frame.evaluate("(opts) => window.__AMAN_AUTOFILL__(opts)", opts)
            report2["filled_comboboxes"] = [*(report.get("filled_comboboxes") or []), *filled_pw_combos]
            for k in ("filled_text", "fixed_mismatches", "filled_selects", "filled_radios", "filled_checkboxes"):
                report2[k] = [*(report.get(k) or []), *(report2.get(k) or [])]
            report = report2

    # Smart Web-Search + Fast Local AI (`think: false`, ~1.5s) fallback for ANY remaining unknown required fields!
    if use_smart_ai:
        rem_unknown = [
            r for r in report.get("remaining_unfilled", [])
            if r.get("required") and (r.get("id") or r.get("name")) and r.get("role") != "spinbutton"
        ]
        ai_filled: list[str] = []
        comp_name = company_hint or (urlsplit(target_frame.page.url).hostname or "").split(".")[0]
        j_title = title_hint or target_frame.page.title()
        for item in rem_unknown[:6]:
            fid = item.get("id") or item.get("name") or ""
            flab = item.get("label") or ""
            ftype = item.get("role") or item.get("tag") or "text"
            try:
                loc = _field_locator(item)
                if loc is None or loc.count() == 0 or not loc.is_visible(timeout=400):
                    continue
                # Extract options if it's a select / combobox / listbox button
                opts_list: list[str] = []
                if item.get("tag") == "select":
                    opts_list = loc.evaluate("(el) => Array.from(el.options || []).map(o => o.text.trim())")
                elif ftype in ("combobox", "button") or item.get("tag") == "button":
                    loc.scroll_into_view_if_needed(timeout=1500)
                    loc.click(force=True, timeout=1500)
                    target_frame.page.wait_for_timeout(300)
                    opts_list = target_frame.evaluate("""() => Array.from(document.querySelectorAll('[role="option"], [data-automation-id="promptOption"], .cx-select__list-item--content, .select__option, spl-select-item')).filter(e => e.getBoundingClientRect().height > 0).slice(0, 30).map(e => (e.innerText||'').trim())""")

                ans_res = smart_answerer.answer_unknown_question(
                    question=flab,
                    company=comp_name,
                    job_title=j_title,
                    options=opts_list or None,
                    field_type=ftype,
                )
                if ans_res.get("skip_sensitive"):
                    target_frame.page.keyboard.press("Escape")
                    continue
                ans = ans_res.get("answer") or ""
                if not ans:
                    target_frame.page.keyboard.press("Escape")
                    continue

                if item.get("tag") == "select":
                    loc.select_option(label=ans)
                    ai_filled.append(f"{fid}={ans[:35]} ({ans_res.get('source')})")
                elif opts_list:
                    opt_loc = target_frame.locator("[role='option'], [data-automation-id='promptOption'], .cx-select__list-item--content, .select__option").filter(has_text=re.compile(re.escape(ans), re.I)).first
                    if opt_loc.count() > 0 and opt_loc.is_visible(timeout=400):
                        opt_loc.click(timeout=1500)
                        ai_filled.append(f"{fid}={ans[:35]} ({ans_res.get('source')})")
                        target_frame.page.wait_for_timeout(180)
                    else:
                        target_frame.page.keyboard.press("Escape")
                else:
                    loc.scroll_into_view_if_needed(timeout=1500)
                    loc.click(timeout=1500)
                    loc.fill(ans, timeout=2000)
                    ai_filled.append(f"{fid}={ans[:40]} ({ans_res.get('source')})")
            except Exception:
                try:
                    target_frame.page.keyboard.press("Escape")
                except Exception:
                    pass
        if ai_filled:
            report2 = target_frame.evaluate("(opts) => window.__AMAN_AUTOFILL__(opts)", opts)
            report2["ai_web_filled"] = ai_filled
            for k in ("filled_text", "fixed_mismatches", "filled_selects", "filled_radios", "filled_checkboxes", "filled_comboboxes"):
                report2[k] = [*(report.get(k) or []), *(report2.get(k) or [])]
            report = report2

    # Only upload resume if not already attached (prevents file-chooser modal lock!)
    if not report.get("resume_already_attached") and Path(resume_path).is_file():
        try:
            fi = target_frame.locator("input[type='file']").first
            if fi.count() > 0:
                fi.set_input_files(resume_path)
                report["resume_uploaded"] = resume_path
        except Exception as e:
            report["resume_upload_note"] = str(e)[:120]
    return report


def cmd_fill_current(args: argparse.Namespace) -> None:
    """Attach to the connected Playwright Extension tab (:8931, zero popups) and run universal autofill in ~2 seconds."""
    try:
        import playwright_mcp_apply as _mcp_apply
        if _mcp_apply.mcp_alive():
            res = _mcp_apply.autofill_current_tab_via_mcp(
                url_contains=args.url_contains or "",
                address_pref=args.address or "",
                do_submit=False,
            )
            print(json.dumps(res, indent=2))
            return
    except Exception:
        pass

    from playwright.sync_api import sync_playwright

    profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    resume_path = profile["personal"]["resume_pdf"]
    if not Path(resume_path).is_file():
        resume_path = str(Path.home() / "Downloads" / "Aman_2026_resume.pdf")

    cdp_ep, _ = _resolve_cdp_endpoint()
    if not cdp_ep:
        print(json.dumps({
            "ok": False,
            "error": "No live Chrome CDP endpoint found. Toggle ON chrome://inspect/#remote-debugging in your everyday Chrome OR run './job_engine.py ensure-chrome --restart'.",
        }))
        sys.exit(1)

    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(cdp_ep, timeout=45000)
        ctx = browser.contexts[0] if browser.contexts else None
        if not ctx or not ctx.pages:
            print(json.dumps({"ok": False, "error": "No open Chrome tabs found."}))
            sys.exit(1)
        hint = (args.url_contains or "").strip().lower()
        page = None
        if hint:
            for p in reversed(ctx.pages):
                if hint in (p.url or "").lower():
                    page = p
                    break
        if page is None:
            page = ctx.pages[-1]

        target_frame = page.main_frame
        if page.main_frame.locator("input, select, [role='combobox']").count() < 2:
            for f in page.frames:
                if f != page.main_frame and f.locator("input, select, [role='combobox']").count() >= 2:
                    target_frame = f
                    break

        report = _run_universal_autofill(target_frame, resume_path, address_pref=args.address or "")
        print(json.dumps({"ok": True, **report}, indent=2))


EVERYDAY_CHROME_PORT_FILE = Path.home() / "Library" / "Application Support" / "Google" / "Chrome" / "DevToolsActivePort"


def _resolve_cdp_endpoint() -> tuple[str, str]:
    """
    Detect optional dedicated Agent Chrome (:9222).
    Deliberately NEVER touches everyday Chrome's DevToolsActivePort (Chrome 158)
    so Chrome NEVER shows the "Allow remote debugging?" popup. Everyday logged-in Chrome
    tabs are controlled strictly via the zero-popup Playwright Extension MCP daemon (:8931).
    """
    try:
        if httpx.get("http://127.0.0.1:9222/json/version", timeout=1.0).status_code == 200:
            return "http://127.0.0.1:9222", "agent_chrome"
    except Exception:
        pass
    return "", ""


def _cdp_alive() -> bool:
    ep, _ = _resolve_cdp_endpoint()
    return bool(ep)


def _ensure_cdp_chrome(restart_if_no_cdp: bool = False) -> dict[str, Any]:
    """Prefer everyday Chrome 158 (Option B via chrome://inspect/#remote-debugging), else fallback to agent Chrome :9222."""
    ep, mode = _resolve_cdp_endpoint()
    if ep:
        return {"ok": True, "status": f"{mode}_connected", "mode": mode, "cdp": ep}

    CHROME_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    chrome_bin = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    prof_flag = f"user-data-dir={CHROME_PROFILE_DIR}"
    running = subprocess.run(["pgrep", "-f", prof_flag], capture_output=True, text=True).returncode == 0

    if running and not restart_if_no_cdp:
        return {
            "ok": False,
            "status": "running_without_cdp",
            "note": "Chrome is open on ~/.local-agent/chrome-profile without port 9222. Re-run with --restart to relaunch with --restore-last-session and CDP :9222.",
        }

    if running and restart_if_no_cdp:
        subprocess.run(["pkill", "-f", prof_flag], capture_output=True)
        for _ in range(15):
            if subprocess.run(["pgrep", "-f", prof_flag], capture_output=True).returncode != 0:
                break
            time.sleep(0.25)

    cmd = [
        chrome_bin,
        f"--user-data-dir={CHROME_PROFILE_DIR}",
        "--remote-debugging-port=9222",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if running:
        cmd.append("--restore-last-session")

    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(28):
        if _cdp_alive():
            return {"ok": True, "status": "launched_with_cdp", "cdp": "http://127.0.0.1:9222"}
        time.sleep(0.25)
    return {"ok": False, "status": "timeout_waiting_for_cdp"}


def cmd_ensure_chrome(args: argparse.Namespace) -> None:
    res = _ensure_cdp_chrome(restart_if_no_cdp=bool(getattr(args, "restart", False)))
    print(json.dumps(res, indent=2))
    if not res.get("ok"):
        sys.exit(1)


def _auto_login_page(page: Any, ctx: Any = None) -> tuple[bool, str]:
    """
    Universal autonomous portal sign-in (works across Google Careers, Eightfold, Workday, Oracle, iCIMS):
      1. Prefer 1-click Google SSO (already logged into Chrome — zero email OTP!), then LinkedIn SSO.
      2. Otherwise fill email + encrypted password from macOS Keychain (`portal-vault`) and click Sign In.
      3. On Workday tenants where no account exists yet, automatically switch to Create Account,
         fill email + password + verify password from Keychain, check consent, and submit!
    Returns (attempted_login: bool, remaining_blocker: str).
    """
    attempted = False

    # 1. Try 1-click Google / LinkedIn SSO first (avoids email OTP walls!)
    sso_selectors = [
        "button:has-text('Sign in with Google')",
        "button:has-text('Sign in using Google')",
        "button:has-text('Continue with Google')",
        "a:has-text('Sign in with Google')",
        "a:has-text('Continue with Google')",
        "button:has-text('Sign in with LinkedIn')",
        "button:has-text('Sign in using LinkedIn')",
        "button:has-text('Continue with LinkedIn')",
    ]
    for sel in sso_selectors:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=500):
                attempted = True
                btn.click()
                page.wait_for_timeout(3000)
                # Handle Google account chooser (in same tab or popup tab)
                pages_to_check = list(ctx.pages) if ctx else [page]
                for p in reversed(pages_to_check):
                    if "accounts.google.com" in (p.url or "").lower():
                        try:
                            acct = p.locator("text=amanmanu23@gmail.com").first
                            if acct.is_visible(timeout=2500):
                                acct.click()
                                p.wait_for_timeout(2500)
                            cont = p.locator("button:has-text('Continue'), button:has-text('Allow')").first
                            if cont.is_visible(timeout=2000):
                                cont.click()
                                p.wait_for_timeout(3000)
                        except Exception:
                            pass
                page.wait_for_timeout(2500)
                if _detect_page_blocker(page) == "":
                    return True, ""
                break
        except Exception:
            pass

    # 2. Email + Password via encrypted macOS Keychain (portal-vault)
    if PORTAL_VAULT_BIN.is_file():
        host = (urlsplit(page.url).hostname or "").lower()
        is_workday = ("workday" in host or "myworkdayjobs" in host)

        # On Workday: click "Sign in with email" if present, or switch from "Create Account" -> "Sign In" first!
        if is_workday:
            try:
                swe = page.locator("[data-automation-id='SignInWithEmailButton'], button:has-text('Sign in with email')").first
                if swe.is_visible(timeout=800):
                    swe.click()
                    page.wait_for_timeout(1500)
            except Exception:
                pass
            try:
                if page.locator("[data-automation-id='verifyPassword']").count() > 0:
                    sil = page.locator("[data-automation-id='signInLink'], button:has-text('Sign In')").first
                    if sil.is_visible(timeout=800):
                        sil.click()
                        page.wait_for_timeout(1500)
            except Exception:
                pass

        pv = subprocess.run([str(PORTAL_VAULT_BIN), "fill", host or "default"], capture_output=True, text=True, timeout=20)
        if pv.returncode == 0 and '"ok": true' in pv.stdout.lower():
            attempted = True
            for sign_sel in [
                "[data-automation-id='signInSubmitButton']",
                "[data-automation-id='click_filter']",
                "button[type='submit']:has-text('Sign In')",
                "button:has-text('Sign In')",
                "button:has-text('Sign in')",
                "button:has-text('Log In')",
                "button:has-text('Next')",
            ]:
                try:
                    btn = page.locator(sign_sel).first
                    if btn.is_visible(timeout=700):
                        btn.click(force=True)
                        page.wait_for_timeout(4000)
                        break
                except Exception:
                    pass

            blocker = _detect_page_blocker(page)
            if blocker == "":
                return True, ""

            # 3. Workday auto-Create Account fallback if Sign In failed (first time on this company's Workday tenant)
            if is_workday:
                try:
                    create_link = page.locator("[data-automation-id='createAccountLink'], button:has-text('Create Account'), a:has-text('Create Account')").first
                    if create_link.is_visible(timeout=1500):
                        create_link.click()
                        page.wait_for_timeout(2000)
                        subprocess.run([str(PORTAL_VAULT_BIN), "fill", host], capture_output=True, text=True, timeout=20)
                        cb = page.locator("[data-automation-id='createAccountCheckbox'], input[type='checkbox']").first
                        if cb.count() > 0 and not cb.is_checked():
                            cb.click(force=True)
                        sub = page.locator("[data-automation-id='createAccountSubmitButton'], button:has-text('Create Account')").first
                        if sub.is_visible(timeout=1000):
                            sub.click(force=True)
                            page.wait_for_timeout(4500)
                except Exception:
                    pass

    return attempted, _detect_page_blocker(page)


def _fill_workday_source(page: Any) -> bool:
    """Handle Workday's 2-level hierarchical 'How Did You Hear About Us?' (#source--source) prompt."""
    try:
        src = page.locator("#source--source").first
        if src.count() == 0 or not src.is_visible(timeout=400):
            return False
        # Skip if an item is already selected (chip/pill exists next to #source--source)
        already = page.evaluate("""() => {
            const el = document.getElementById('source--source');
            const wrap = el?.closest('[data-automation-id="multiSelectContainer"]') || el?.parentElement?.parentElement?.parentElement;
            return !!(wrap && wrap.querySelector('[data-automation-id="selectedItem"]'));
        }""")
        if already:
            return False

        src.scroll_into_view_if_needed()
        src.click(force=True)
        page.wait_for_timeout(200)
        src.fill("")
        page.keyboard.press("Enter")
        page.wait_for_timeout(500)

        # Level 1: pick Social Media / Job Board / LinkedIn / Online / Career
        for pref in ("LinkedIn", "Social Media", "Job Board", "Online", "Career", "Other"):
            o = page.locator(f"[data-automation-id='promptOption']:has-text('{pref}')").first
            if o.count() > 0 and o.is_visible(timeout=300):
                o.click()
                page.wait_for_timeout(500)
                break

        # Level 2 (if clicking Level 1 opened sub-categories like Social Media -> LinkedIn):
        selected_now = page.evaluate("""() => {
            const el = document.getElementById('source--source');
            const wrap = el?.closest('[data-automation-id="multiSelectContainer"]') || el?.parentElement?.parentElement?.parentElement;
            return !!(wrap && wrap.querySelector('[data-automation-id="selectedItem"]'));
        }""")
        if not selected_now:
            for sub_pref in ("LinkedIn", "Indeed", "Naukri", "Glassdoor", "Company", "Other"):
                so = page.locator(f"[data-automation-id='promptOption']:has-text('{sub_pref}')").first
                if so.count() > 0 and so.is_visible(timeout=300):
                    so.click()
                    page.wait_for_timeout(400)
                    break
            else:
                first_leaf = page.locator("[data-automation-id='promptOption']").first
                if first_leaf.count() > 0 and first_leaf.is_visible(timeout=300):
                    first_leaf.click()
                    page.wait_for_timeout(400)
        page.keyboard.press("Escape")
        return True
    except Exception:
        return False


def _fill_workday_experience(page: Any, profile: dict[str, Any]) -> dict[str, int]:
    """
    Populate Workday Step 2 ('My Experience'):
      - Work Experience (Amazon Music + Samsung R&D from candidate_profile.json)
      - Education (MNIT Jaipur, B.Tech ECE, 8.0, 2019-2023)
      - Languages (English — Fluent)
      - Skills (Java, Python, C++, AWS, Distributed Systems, Microservices, Spring Boot, SQL, Redis, Kafka, Docker)
    Idempotent: skips any section that is already populated.
    """
    stats = {"work": 0, "education": 0, "languages": 0, "skills": 0}
    body_low = (page.inner_text("body") or "").lower()
    if "my experience" not in body_low:
        return stats

    def _pick_listbox(btn_loc: Any, prefs: tuple[str, ...]) -> bool:
        try:
            if btn_loc.count() == 0 or not btn_loc.is_visible(timeout=500):
                return False
            cur = (btn_loc.inner_text() or "").strip().lower()
            if cur and cur != "select one":
                return True
            btn_loc.scroll_into_view_if_needed()
            btn_loc.click(force=True)
            page.wait_for_timeout(300)
            for pref in prefs:
                opt = page.locator("[role='option']").filter(has_text=re.compile(pref, re.I)).first
                if opt.count() > 0 and opt.is_visible(timeout=300):
                    opt.click()
                    page.wait_for_timeout(200)
                    return True
            # Fallback: pick first real non-"Select One" option
            opts = page.locator("[role='option']")
            for idx in range(min(opts.count(), 6)):
                o = opts.nth(idx)
                t = (o.inner_text() or "").strip().lower()
                if t and t != "select one" and o.is_visible(timeout=200):
                    o.click()
                    page.wait_for_timeout(200)
                    return True
            page.keyboard.press("Escape")
        except Exception:
            pass
        return False

    def _type_spin(loc: Any, text: str) -> None:
        if loc.count() == 0:
            return
        try:
            loc.scroll_into_view_if_needed(timeout=1500)
            loc.focus(timeout=1500)
            page.wait_for_timeout(80)
            page.keyboard.type(text, delay=35)
            page.wait_for_timeout(100)
        except Exception:
            pass

    # 1. WORK EXPERIENCE (both roles from candidate_profile.json)
    roles = profile.get("work_experience", [])
    existing_sm = page.locator("input[id*='workExperience'][id*='startDate-dateSectionMonth-input']")
    already_filled_work = False
    if existing_sm.count() >= len(roles) and len(roles) > 0:
        try:
            v0 = (existing_sm.first.input_value() or "").strip()
            already_filled_work = v0.isdigit() and int(v0) in range(1, 13)
        except Exception:
            pass

    if not already_filled_work and roles:
        for idx, role in enumerate(roles):
            # Ensure block idx exists (click Add / Add Another in Work Experience)
            if page.locator("input[name='jobTitle']").count() <= idx:
                add_we = page.locator("[aria-labelledby*='Work-Experience'] button[data-automation-id='add-button'], div[role='group']:has-text('Work Experience') button[data-automation-id='add-button']").first
                if add_we.count() > 0 and add_we.is_visible(timeout=800):
                    add_we.scroll_into_view_if_needed(timeout=1500)
                    add_we.click(timeout=1500)
                    page.wait_for_timeout(600)
            if page.locator("input[name='jobTitle']").count() <= idx:
                break
            try:
                jt = page.locator("input[name='jobTitle']").nth(idx)
                co = page.locator("input[name='companyName']").nth(idx)
                lo = page.locator("input[name='location']").nth(idx)
                cw = page.locator("input[name='currentlyWorkHere']").nth(idx)
                desc = page.locator("textarea[id*='roleDescription']").nth(idx)

                jt.fill(role["title"].split(" (")[0], timeout=2000)
                co.fill(role["company"], timeout=2000)
                lo.fill(role.get("location", "Bengaluru, India"), timeout=2000)

                # Dates: YYYY-MM (Workday uses ARIA spinbuttons -> click + keyboard.type!)
                sy, sm = role["start_date"].split("-")
                _type_spin(page.locator("input[id*='workExperience'][id*='startDate-dateSectionMonth-input']").nth(idx), sm)
                _type_spin(page.locator("input[id*='workExperience'][id*='startDate-dateSectionYear-input']").nth(idx), sy)

                if str(role.get("end_date", "")).lower() == "present":
                    if cw.count() > 0 and not cw.is_checked():
                        cw.click(force=True, timeout=1500)
                        page.wait_for_timeout(200)
                else:
                    ey, em = role["end_date"].split("-")
                    _type_spin(page.locator("input[id*='workExperience'][id*='endDate-dateSectionMonth-input']").last, em)
                    _type_spin(page.locator("input[id*='workExperience'][id*='endDate-dateSectionYear-input']").last, ey)

                bullets = "\n".join(f"- {h}" for h in role.get("highlights", [])[:3])
                if desc.count() > 0:
                    desc.fill(bullets, timeout=2000)
                stats["work"] += 1
            except Exception:
                pass

    # 2. EDUCATION (MNIT Jaipur)
    edus = profile.get("education", [])
    existing_ly = page.locator("input[id*='lastYearAttended-dateSectionYear-input']")
    already_filled_edu = False
    if existing_ly.count() > 0:
        try:
            already_filled_edu = bool((existing_ly.first.input_value() or "").strip())
        except Exception:
            pass

    if not already_filled_edu and edus:
        edu = edus[0]
        if page.locator("input[name='schoolName']").count() == 0:
            add_ed = page.locator("[aria-labelledby*='Education'] button[data-automation-id='add-button'], div[role='group']:has-text('Education') button[data-automation-id='add-button']").first
            if add_ed.count() > 0 and add_ed.is_visible(timeout=800):
                add_ed.scroll_into_view_if_needed(timeout=1500)
                add_ed.click(timeout=1500)
                page.wait_for_timeout(600)
        if page.locator("input[name='schoolName']").count() > 0:
            try:
                page.locator("input[name='schoolName']").first.fill(edu["institution"], timeout=2000)
                _pick_listbox(page.locator("button[name='degree']").first, (r"Bachelor", r"B\.?Tech", r"Undergraduate"))
                fos = page.locator("input[id*='fieldOfStudy']").first
                if fos.count() > 0 and fos.is_visible(timeout=400):
                    fos.click(force=True, timeout=1500)
                    fos.fill("Electronics", timeout=2000)
                    page.keyboard.press("Enter")
                    page.wait_for_timeout(450)
                    opt = page.locator("[data-automation-id='promptOption']").first
                    if opt.count() > 0 and opt.is_visible(timeout=400):
                        opt.click(timeout=1500)
                        page.wait_for_timeout(200)
                    else:
                        page.keyboard.press("Escape")
                gpa = page.locator("input[name='gradeAverage']").first
                if gpa.count() > 0:
                    gpa.fill(str(edu.get("cgpa", "8.0")).split("/")[0], timeout=2000)
                _type_spin(page.locator("input[id*='firstYearAttended-dateSectionYear-input']").first, edu["start_date"].split("-")[0])
                _type_spin(page.locator("input[id*='lastYearAttended-dateSectionYear-input']").first, edu["end_date"].split("-")[0])
                stats["education"] = 1
            except Exception:
                pass

    # 3. LANGUAGES (English — Fluent)
    if page.locator("button[name='language']").count() == 0:
        add_lg = page.locator("[aria-labelledby*='Languages'] button[data-automation-id='add-button'], div[role='group']:has-text('Languages') button[data-automation-id='add-button']").first
        if add_lg.count() > 0 and add_lg.is_visible(timeout=500):
            add_lg.scroll_into_view_if_needed(timeout=1500)
            add_lg.click(timeout=1500)
            page.wait_for_timeout(500)
    if page.locator("button[name='language']").count() > 0:
        try:
            _pick_listbox(page.locator("button[name='language']").first, (r"^English$", r"English"))
            nat = page.locator("input[name='native']").first
            if nat.count() > 0 and not nat.is_checked():
                nat.click(force=True, timeout=1500)
            prof_btns = page.locator("button[id^='language-'][aria-haspopup='listbox']")
            for i in range(prof_btns.count()):
                b = prof_btns.nth(i)
                if b.get_attribute("name") == "language":
                    continue
                _pick_listbox(b, (r"Fluent", r"Native", r"Advanced", r"Proficient", r"5", r"4"))
            stats["languages"] = 1
        except Exception:
            pass

    # 4. SKILLS (top backend/cloud skills from resume)
    sk_box = page.locator("#skills--skills").first
    if sk_box.count() > 0 and sk_box.is_visible(timeout=500):
        existing_sk = page.evaluate("""() => {
            const el = document.getElementById('skills--skills');
            const w = el?.closest('[data-automation-id="multiSelectContainer"]') || el?.parentElement?.parentElement?.parentElement;
            return w ? w.querySelectorAll('[data-automation-id="selectedItem"]').length : 0;
        }""")
        if existing_sk < 3:
            for sk in ("Java", "Python", "C++", "Amazon Web Services", "Distributed Systems", "Microservices", "Spring Boot", "SQL", "Redis", "Apache Kafka"):
                try:
                    sk_box.scroll_into_view_if_needed(timeout=1500)
                    sk_box.click(force=True, timeout=1500)
                    sk_box.fill(sk, timeout=1500)
                    page.keyboard.press("Enter")
                    page.wait_for_timeout(400)
                    opt = page.locator("[data-automation-id='promptOption']").filter(has_text=re.compile(re.escape(sk), re.I)).first
                    if opt.count() > 0 and opt.is_visible(timeout=350):
                        opt.click(timeout=1500)
                        stats["skills"] += 1
                        page.wait_for_timeout(120)
                    else:
                        opt0 = page.locator("[data-automation-id='promptOption']").first
                        if opt0.count() > 0 and opt0.is_visible(timeout=250):
                            opt0.click(timeout=1500)
                            stats["skills"] += 1
                            page.wait_for_timeout(120)
                except Exception:
                    pass
            page.keyboard.press("Escape")

    return stats


def _fetch_otp_from_gmail(ctx: Any, keyword: str = "verification") -> str:
    """If Gmail is logged in inside Chrome, read the latest 4-8 char OTP matching keyword and close the tab."""
    if ctx is None:
        return ""
    gp = None
    try:
        gp = ctx.new_page()
        gp.goto("https://mail.google.com/mail/u/0/#inbox", wait_until="domcontentloaded", timeout=20000)
        gp.wait_for_timeout(3000)
        if "accounts.google.com" in (gp.url or "").lower():
            return ""
        # Click the newest matching inbox row
        row = gp.locator(f"tr.zA:has-text('{keyword}'), tr.zA:has-text('code'), tr.zA:has-text('PIN'), tr.zA:has-text('verify')").first
        if row.count() == 0:
            row = gp.locator("tr.zA").first
        if row.count() == 0:
            return ""
        row.click()
        gp.wait_for_timeout(2000)
        body = gp.inner_text("div[role='main']") or ""
        # Prefer explicit code patterns (e.g. "code: 123456" or standalone 6-8 digit / alphanumeric PIN)
        for pat in (
            r"(?:verification\s*code|security\s*code|passcode|pin|code)\s*(?:is|:)?\s*\n?\s*([A-Z0-9]{6,8})\b",
            r"\b(\d{6})\b",
            r"\b(\d{8})\b",
        ):
            m = re.search(pat, body, re.I)
            if m:
                return m.group(1).strip()
    except Exception:
        return ""
    finally:
        if gp is not None:
            try:
                gp.close()
            except Exception:
                pass
    return ""


def _handle_oracle_hcm_entry(page: Any, ctx: Any = None) -> tuple[bool, str]:
    """
    Handle Oracle Cloud HCM `/apply/email` flow (Oracle, JPMorgan, Goldman Sachs, Mastercard, Intel, Citi):
      1. Fill amanmanu23@gmail.com (skipping honeypot).
      2. Check #legal-disclaimer-checkbox -> click AGREE in Terms modal -> click NEXT.
      3. If Confirm Your Identity OTP screen appears -> auto-fetch OTP from Gmail (if signed in) and click VERIFY.
    """
    if "oraclecloud.com" not in (page.url or "").lower():
        return False, ""
    if "/apply/email" not in (page.url or "").lower():
        return False, ""

    # Step A: Email + Terms modal + NEXT (if on email entry screen)
    email_in = page.locator("input[type='email'], input[id*='email']").first
    if email_in.count() > 0 and email_in.is_visible(timeout=800):
        if not (email_in.input_value() or "").strip():
            email_in.fill("amanmanu23@gmail.com")
        page.evaluate("""() => {
            const cb = document.getElementById('legal-disclaimer-checkbox');
            if (cb && !cb.checked) cb.click();
        }""")
        page.wait_for_timeout(500)
        ag = page.locator("button:has-text('AGREE'), button.app-dialog__footer-button").first
        if ag.count() > 0 and ag.is_visible(timeout=1200):
            ag.click()
            page.wait_for_timeout(500)
        nxt = page.locator("button:has-text('NEXT'), button:has-text('Next')").first
        if nxt.count() > 0 and nxt.is_visible(timeout=1200):
            nxt.click()
            page.wait_for_timeout(4000)

    # Step B: Confirm Your Identity (OTP) screen
    body_low = (page.inner_text("body") or "").lower()
    if "verification code" in body_low or "confirm your identity" in body_low:
        code = _fetch_otp_from_gmail(ctx, keyword="Oracle")
        if code:
            pin_in = page.locator("input[type='text']:visible, input[type='number']:visible, input[id*='pin'], input[id*='code']").first
            if pin_in.count() > 0:
                pin_in.fill(code)
                ver = page.locator("button:has-text('VERIFY'), button:has-text('Verify')").first
                if ver.count() > 0:
                    ver.click()
                    page.wait_for_timeout(4500)
                    return True, ""
        return True, "EMAIL_OTP_REQUIRED"
    return True, ""


def _fill_oracle_section1_address(page: Any) -> None:
    """Fill Oracle Cloud HCM Section 1 dependent Country -> State -> Pin Code/City + Address Line 1."""
    if "oraclecloud.com" not in (page.url or "").lower() or "/apply/section/1" not in (page.url or "").lower():
        return
    try:
        def _pick_cx(sel: str, fill_txt: str, rx_str: str) -> None:
            loc = page.locator(sel).first
            if loc.count() == 0 or not loc.is_visible(timeout=500):
                return
            if re.search(rx_str, loc.input_value() or "", re.I):
                return
            loc.scroll_into_view_if_needed(timeout=1500)
            loc.click(timeout=1500)
            loc.fill(fill_txt, timeout=1500)
            page.wait_for_timeout(900)
            opt = page.locator(".cx-select__list-item--content, [role='option'], li").filter(has_text=re.compile(rx_str, re.I)).first
            if opt.count() > 0 and opt.is_visible(timeout=700):
                opt.click(timeout=1500)
                page.wait_for_timeout(900)

        _pick_cx("input[id^='country-']:not([id*='codes'])", "India", r"^India$")
        a1 = page.locator("input[id^='addressLine1-']").first
        if a1.count() > 0 and a1.is_visible(timeout=500) and not (a1.input_value() or "").strip():
            a1.fill("A1 Block G4, SLS Splendor Apartment, Bellandur")
        _pick_cx("input[id^='region2-']", "Karnataka", r"^KARNATAKA$")
        _pick_cx("input[id^='postalCode-']", "560102", r"560102")
    except Exception:
        pass


def _append_application_report(entry: dict[str, Any]) -> None:
    """Append every submitted application to data/applications_report.md for a clean audit trail."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not REPORT_MD_PATH.exists():
        REPORT_MD_PATH.write_text(
            "# Automated India Job Applications Report\n\n"
            "| Timestamp (Local) | Company | Title | Location | ATS | Status | URL | Proof |\n"
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |\n",
            encoding="utf-8",
        )
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    status = "Submitted (Confirmed)" if entry.get("submission_confirmed") else ("Submitted" if entry.get("submitted") else f"Paused ({entry.get('blocker') or entry.get('submit_blocked_reason') or 'review'})")
    row = (
        f"| {ts} | {entry.get('company', '')} | {str(entry.get('job_title', entry.get('title', '')))[:45]} "
        f"| {str(entry.get('location', 'India'))[:28]} | {entry.get('ats_vendor', '')} "
        f"| {status} | {entry.get('url', '')} | `{Path(entry.get('post_submit_screenshot') or entry.get('screenshot') or '').name}` |\n"
    )
    with REPORT_MD_PATH.open("a", encoding="utf-8") as fh:
        fh.write(row)


def _auto_apply_one_page(
    page: Any,
    resume_path: str,
    vendor: str = "custom",
    do_submit: bool = False,
    address_pref: str = "",
    job_label: str = "current",
    ctx: Any = None,
) -> dict[str, Any]:
    """Run full deterministic flow on an already-navigated page (~3-10s, zero LLM calls)."""
    # 1. Dismiss cookie banners (OneTrust, Workable, SAP SuccessFactors, generic)
    for cookie_sel in [
        "#onetrust-reject-all-handler",
        "#onetrust-accept-btn-handler",
        'button[data-ui="cookie-consent-accept"]',
        "#cookie-accept",
        "button:has-text('Accept Cookies')",
        "button:has-text('Accept all')",
    ]:
        try:
            loc = page.locator(cookie_sel).first
            if loc.is_visible(timeout=500):
                loc.click()
                page.wait_for_timeout(300)
                break
        except Exception:
            pass

    # 2. If on a JD page (not yet on an application form), click Apply / Apply Now / Apply Manually / Workable Application tab
    has_form = page.locator("input[type='email'], input[name*='first'], input[id*='first'], select, [role='combobox']").count() >= 2
    if not has_form:
        apply_selectors = [
            'a[data-ui="application-form-tab"]',
            'button[data-ui="application-form-tab"]',
            '[data-ui="overview-apply-now-button"]',
            "#st-apply",
            "a:has-text(\"I'm interested\")",
            '[data-automation-id="adventureButton"]',
            'a[aria-label="Apply"]',
            'a[href*="/apply"]:has-text("Apply")',
            "button:has-text('Apply now')",
            "a:has-text('Apply now')",
            "button:has-text('Apply Now')",
            "a:has-text('Apply Now')",
            "button:has-text('Apply for this job')",
            "a:has-text('Apply for this job')",
            "button:has-text('Apply')",
            "a:has-text('Apply')",
        ]
        for sel in apply_selectors:
            try:
                loc = page.locator(sel).first
                if loc.is_visible(timeout=600):
                    pages_before = list(ctx.pages) if ctx else []
                    loc.click()
                    page.wait_for_timeout(2500)
                    # If clicking Apply opened a new tab (target="_blank" — Coinbase, Databricks, Stripe, Rubrik, Phenom), switch directly to it!
                    if ctx and len(ctx.pages) > len(pages_before):
                        new_tabs = [p for p in ctx.pages if p not in pages_before]
                        if new_tabs:
                            page = new_tabs[-1]
                            try:
                                page.wait_for_load_state("domcontentloaded", timeout=15000)
                            except Exception:
                                pass
                            page.wait_for_timeout(2500)
                    # SmartRecruiters OneClick UI (Stencil/Angular Shadow DOM) needs hydration wait before inputs mount
                    if "smartrecruiters.com/oneclick-ui" in (page.url or "").lower():
                        try:
                            page.locator("input[type='file'], spl-input, oc-input").first.wait_for(state="attached", timeout=8000)
                            page.wait_for_timeout(1500)
                        except Exception:
                            page.wait_for_timeout(3000)
                    # SAP SuccessFactors RMK opens a dropdown menu after "Apply now" containing a visible "Apply Now" item
                    sf_sub = page.locator("a:has-text('Apply Now'):visible").first
                    if "successfactors" in (page.url or "").lower() or page.locator("a:has-text('Start applying with LinkedIn'):visible").count() > 0:
                        if sf_sub.is_visible(timeout=1000):
                            sf_sub.click()
                            page.wait_for_timeout(2500)
                    break
            except Exception:
                pass
        # Workday "Apply Manually" step
        try:
            mb = page.locator('[data-automation-id="applyManually"], button:has-text("Apply Manually"), a:has-text("Apply Manually")').first
            if mb.is_visible(timeout=1500):
                mb.click()
                page.wait_for_timeout(2200)
        except Exception:
            pass

    # 2b. Oracle Cloud HCM `/apply/email` entry (Email -> Terms AGREE modal -> NEXT -> auto Gmail OTP)
    if "oraclecloud.com" in (page.url or "").lower() and "/apply/email" in (page.url or "").lower():
        _, ora_blocker = _handle_oracle_hcm_entry(page, ctx=ctx)
        if ora_blocker == "EMAIL_OTP_REQUIRED":
            return {
                "ok": False,
                "blocker": "EMAIL_OTP_REQUIRED",
                "url": page.url,
                "title": page.title(),
                "next_action": "Oracle sent a verification code to amanmanu23@gmail.com. Type it in Chrome (or sign into mail.google.com ONCE in this Chrome window so future OTPs are read automatically!), then run: ./job_engine.py auto-apply --current",
            }

    # 3. Dead / expired job posting guard (avoid wasting cycles on closed links!)
    body_low_top = (page.inner_text("body") or "")[:2200].lower()
    cur_path = (urlsplit(page.url).path or "").rstrip("/").lower()
    is_closed_redirect = cur_path.endswith(("/open-positions", "/careers/search", "/careers/jobs"))
    if is_closed_redirect or any(p in body_low_top for p in (
        "job you are looking for is no longer",
        "page you are looking for doesn't exist",
        "this position has been filled",
        "job is no longer available",
        "no longer accepting applications",
        "requisition is no longer open",
        "sorry, this job has expired",
        "this job has expired",
        "job has been closed",
    )):
        return {
            "ok": False,
            "blocker": "JOB_CLOSED",
            "url": page.url,
            "title": page.title(),
        }

    # 3b. Auto-handle SSO (Google/LinkedIn) + Keychain email/password + Workday auto-signup!
    blocker = _detect_page_blocker(page)
    login_attempted = False
    if blocker == "LOGIN_REQUIRED":
        login_attempted, blocker = _auto_login_page(page, ctx=ctx)

    if blocker in ("LOGIN_REQUIRED", "CAPTCHA_DETECTED"):
        return {
            "ok": False,
            "blocker": blocker,
            "login_attempted": login_attempted,
            "url": page.url,
            "title": page.title(),
            "next_action": "Complete SSO/MFA/CAPTCHA once in Chrome, then re-run: ./job_engine.py auto-apply --current",
        }

    # 4. ALWAYS prefer embedded ATS iframe (Databricks/Coinbase/Stripe/Rubrik Greenhouse embeds, iCIMS, Lever, Ashby) BEFORE main_frame!
    target_frame = page.main_frame
    ats_iframe_domains = ("greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com", "icims.com", "workable.com")
    for f in page.frames:
        f_url = (f.url or "").lower()
        if f != page.main_frame and any(d in f_url for d in ats_iframe_domains):
            try:
                if f.locator("input, select, [role='combobox']").count() >= 2:
                    target_frame = f
                    break
            except Exception:
                pass
    if target_frame == page.main_frame and page.main_frame.locator("input, select, [role='combobox']").count() < 2:
        for f in page.frames:
            try:
                if f != page.main_frame and f.locator("input, select, [role='combobox']").count() >= 2:
                    target_frame = f
                    break
            except Exception:
                pass

    # 5. Run instant universal autofill (~0.3s) — with Workday & Oracle HCM multi-step wizard auto-advance (stops cleanly before Submit!)
    is_workday_page = "workday" in (page.url or "").lower()
    is_oracle_page = "oraclecloud.com" in (page.url or "").lower() and "/apply/section/" in (page.url or "").lower()
    profile_data = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    if is_workday_page:
        # Ensure Workday step content finished hydrating after Sign In
        page.wait_for_timeout(1500)
        _fill_workday_source(page)
        _fill_workday_experience(page, profile_data)
    if is_oracle_page:
        _fill_oracle_section1_address(page)
    report = _run_universal_autofill(target_frame, resume_path, address_pref=address_pref, company_hint=job_label)

    # Multi-step wizard loop for Oracle Cloud HCM (/apply/section/1 -> 2 -> 3)
    if is_oracle_page:
        for _step in range(5):
            nxt = page.locator("button.apply-flow-pagination__button:has-text('Next'), button.apply-flow-pagination__button:has-text('NEXT'), button[title='Next']").first
            if nxt.count() == 0 or not nxt.is_visible(timeout=600) or nxt.is_disabled():
                break
            prev_url = page.url
            nxt.scroll_into_view_if_needed(timeout=1500)
            nxt.click(timeout=2000)
            page.wait_for_timeout(3000)
            if page.url == prev_url:
                break
            _fill_oracle_section1_address(page)
            r_next = _run_universal_autofill(target_frame, resume_path, address_pref=address_pref, company_hint=job_label)
            for k in ("filled_text", "fixed_mismatches", "filled_selects", "filled_radios", "filled_checkboxes", "filled_comboboxes"):
                r_next[k] = [*(report.get(k) or []), *(r_next.get(k) or [])]
            report = r_next

    # Multi-step wizard loop for SmartRecruiters OneClick UI (Step 1 Personal Info -> Step 2 Screening -> Review)
    if "smartrecruiters.com" in (page.url or "").lower():
        for _step in range(3):
            nxt = page.locator("button:has-text('Next'), spl-button:has-text('Next')").first
            if nxt.count() == 0 or not nxt.is_visible(timeout=600):
                break
            nxt_txt = (nxt.inner_text() or "").strip().lower()
            if "submit" in nxt_txt:
                break
            prev_h = (page.inner_text("body") or "")[:200]
            try:
                nxt.scroll_into_view_if_needed(timeout=1500)
                nxt.click(timeout=2000)
                page.wait_for_timeout(2500)
            except Exception:
                break
            if (page.inner_text("body") or "")[:200] == prev_h and page.locator("[aria-invalid='true'], .error-message:visible").count() > 0:
                break
            r_next = _run_universal_autofill(target_frame, resume_path, address_pref=address_pref, company_hint=job_label)
            for k in ("filled_text", "fixed_mismatches", "filled_selects", "filled_radios", "filled_checkboxes", "filled_comboboxes"):
                r_next[k] = [*(report.get(k) or []), *(r_next.get(k) or [])]
            report = r_next

    workday_steps_completed = 0
    if is_workday_page:
        for _step in range(5):
            next_btn = page.locator("[data-automation-id='pageFooterNextButton'], [data-automation-id='bottom-navigation-next-button']").first
            if next_btn.count() == 0 or not next_btn.is_visible(timeout=600):
                break
            btn_txt = (next_btn.inner_text() or "").strip().lower()
            # Stop right on the Review / Submit step!
            if "submit" in btn_txt:
                break
            if "save and continue" not in btn_txt and "next" not in btn_txt:
                break
            prev_step = re.search(r"current step\s+(\d+\s+of\s+\d+)", (page.inner_text("body") or "").lower())
            prev_step_s = prev_step.group(1) if prev_step else ""
            next_btn.scroll_into_view_if_needed()
            next_btn.click()
            page.wait_for_timeout(2800)
            new_step = re.search(r"current step\s+(\d+\s+of\s+\d+)", (page.inner_text("body") or "").lower())
            new_step_s = new_step.group(1) if new_step else ""
            # If Workday stayed on the exact same step (validation error), stop looping immediately!
            if prev_step_s and new_step_s == prev_step_s:
                break
            workday_steps_completed += 1
            _fill_workday_experience(page, profile_data)
            r_next = _run_universal_autofill(target_frame, resume_path, address_pref=address_pref)
            for k in ("filled_text", "fixed_mismatches", "filled_selects", "filled_radios", "filled_checkboxes", "filled_comboboxes"):
                r_next[k] = [*(report.get(k) or []), *(r_next.get(k) or [])]
            report = r_next

    # Save pre-submit proof screenshot
    PROOFS_DIR.mkdir(parents=True, exist_ok=True)
    safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", job_label)[:40]
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    shot_path = PROOFS_DIR / f"{ts}_{safe_slug}.png"
    try:
        page.screenshot(path=str(shot_path), full_page=False)
    except Exception:
        shot_path = None

    remaining_req = [r for r in report.get("remaining_unfilled", []) if r.get("required")]
    has_foreign_warn = any("NON_INDIA" in w for w in report.get("warnings", []))
    total_filled_any = sum(
        len(report.get(k, []))
        for k in ("filled_text", "filled_selects", "filled_radios", "filled_comboboxes", "filled_checkboxes")
    )
    has_app_form = (
        total_filled_any > 0
        or bool(report.get("resume_already_attached"))
        or bool(report.get("resume_uploaded"))
        or target_frame.locator("input[type='email'], input[name*='first'], input[id*='first'], input[type='file']").count() > 0
    )
    ready_to_submit = has_app_form and (len(remaining_req) == 0) and (not has_foreign_warn) and (len(report.get("needs_human", [])) == 0)

    out: dict[str, Any] = {
        "ok": True,
        "url": page.url,
        "title": page.title(),
        "resume_already_attached": report.get("resume_already_attached", False),
        "resume_uploaded": report.get("resume_uploaded", ""),
        "filled_counts": {
            "text": len(report.get("filled_text", [])),
            "selects": len(report.get("filled_selects", [])),
            "radios": len(report.get("filled_radios", [])),
            "comboboxes": len(report.get("filled_comboboxes", [])),
            "checkboxes": len(report.get("filled_checkboxes", [])),
        },
        "fixed_mismatches": report.get("fixed_mismatches", []),
        "warnings": report.get("warnings", []),
        "needs_human": report.get("needs_human", []),
        "remaining_required": remaining_req,
        "ready_to_submit": ready_to_submit,
        "submitted": False,
        "screenshot": str(shot_path) if shot_path else "",
    }

    # 6. Optional Submit (ONLY when --submit is explicitly passed AND safety checks pass!)
    if do_submit:
        if not ready_to_submit:
            out["submit_blocked_reason"] = "Safety gate: remaining_required > 0, foreign location warning, or sensitive field requires review."
            return out
        submit_selectors = [
            "button:has-text('Submit application')",
            "button:has-text('Submit Application')",
            "input[type='submit'][value*='Submit' i]",
            "#submit_app",
            "#edit-submit-button",
            "button[data-automation-id='bottom-navigation-next-button']:has-text('Submit')",
            "button[type='submit']:has-text('Submit')",
            "input[type='submit'][value*='Apply' i]",
            "input[type='submit'][value*='Send' i]",
            "button:has-text('Send Application')",
            "button:has-text('Submit')",
            "spl-button:has-text('Submit')",
        ]
        clicked = False
        for sel in submit_selectors:
            try:
                btn = target_frame.locator(sel).first
                if btn.is_visible(timeout=800) and btn.is_enabled():
                    btn.scroll_into_view_if_needed()
                    btn.click()
                    clicked = True
                    break
            except Exception:
                pass
        if not clicked:
            out["submit_blocked_reason"] = "Submit button not found or disabled on page."
            return out

        confirmed = False
        for _ in range(12):
            page.wait_for_timeout(1000)
            parts = [(page.inner_text("body") or "")[:3000].lower()]
            if target_frame != page.main_frame:
                try:
                    parts.append((target_frame.inner_text("body") or "")[:3000].lower())
                except Exception:
                    pass
            confirm_text = " ".join(parts)
            confirmed = ("/apply/success" in (page.url or "").lower()) or any(k in confirm_text for k in (
                "thank you for applying", "application submitted", "application has been submitted",
                "your application has been submitted", "we have received your application",
                "successfully submitted", "application received", "thanks for applying", "submission confirmed",
                "thank you for your interest", "we received your application",
            ))
            if confirmed:
                break
        out["submitted"] = True
        out["submission_confirmed"] = confirmed
        out["post_submit_url"] = page.url
        try:
            post_shot = PROOFS_DIR / f"{ts}_{safe_slug}_submitted.png"
            page.screenshot(path=str(post_shot), full_page=False)
            out["post_submit_screenshot"] = str(post_shot)
        except Exception:
            pass

    return out


def cmd_auto_apply(args: argparse.Namespace) -> None:
    """1-command autonomous shell job applier (~5-10s/job, zero slow LLM clicking)."""
    from playwright.sync_api import sync_playwright

    conn = init_db()
    profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    resume_path = profile["personal"]["resume_pdf"]
    if not Path(resume_path).is_file():
        resume_path = str(Path.home() / "Downloads" / "Aman_2026_resume.pdf")

    # Zero-login jobs (--no-login-only, OR single zero-login --job-id / --url) don't need personal Chrome cookies ->
    # run clean unattended headless Chrome (zero "Allow remote debugging?" popup, 3x faster!).
    # Microsoft Eightfold jobs route through the zero-popup Playwright Extension MCP daemon (http://127.0.0.1:8931/mcp)
    # whenever it is running, so Aman never hits a Chrome remote-debugging popup or blank-session login wall!
    try:
        import playwright_mcp_apply as _mcp_apply
        _mcp_ready = _mcp_apply.mcp_alive()
    except Exception:
        _mcp_apply = None
        _mcp_ready = False

    def _is_microsoft_job(u: str, comp: str = "", vendor: str = "") -> bool:
        lu = (u or "").lower()
        return ("careers.microsoft.com" in lu or "microsoft.eightfold.ai" in lu or (vendor.lower() == "eightfold" and "microsoft" in (comp or "").lower()))

    # Zero-popup architecture:
    # - Microsoft Eightfold (logged-in Google SSO) routes through the permanent Playwright Extension MCP daemon
    #   at http://127.0.0.1:8931/mcp using PLAYWRIGHT_MCP_EXTENSION_TOKEN (NEVER triggers Chrome's "Allow remote debugging?" popup).
    # - All other automated jobs (Greenhouse/Ashby/Lever/SmartRecruiters/Workable/Workday/etc.) run in clean
    #   unattended headless Chrome (NEVER touches everyday Chrome's DevToolsActivePort -> ZERO popups!).
    # - CDP is ONLY used if the user explicitly runs `--current` to inspect/fill an already-open tab.
    use_unattended_headless = not args.current
    use_mcp_only = False
    if not args.current and _mcp_ready:
        if args.url and _is_microsoft_job(args.url):
            use_mcp_only = True
        elif args.job_id is not None:
            _row = conn.execute("SELECT ats_vendor, url, company FROM jobs WHERE id = ?", (args.job_id,)).fetchone()
            if _row and _is_microsoft_job(_row["url"] or "", _row["company"] or "", _row["ats_vendor"] or ""):
                use_mcp_only = True
        elif args.company:
            _comp_c, _ = job_discovery.parse_company_location(args.company, getattr(args, "location", ""))
            if "microsoft" in _comp_c.lower():
                use_mcp_only = True
    cdp_ep = ""
    if args.current:
        if _mcp_ready and _mcp_apply is not None:
            res = _mcp_apply.autofill_current_tab_via_mcp(
                url_contains=args.url_contains or "",
                address_pref=args.address or "",
                do_submit=args.submit,
            )
            print(json.dumps(res, indent=2))
            return
        chrome_res = _ensure_cdp_chrome(restart_if_no_cdp=bool(getattr(args, "restart_chrome", True)))
        if not chrome_res.get("ok"):
            print(json.dumps({"ok": False, "error": "Could not connect to Playwright Extension MCP or Chrome CDP", "chrome": chrome_res}, indent=2))
            sys.exit(1)
        cdp_ep = chrome_res.get("cdp") or "http://127.0.0.1:9222"

    with sync_playwright() as pw:
        launched_local = False
        browser = None
        ctx = None
        if use_mcp_only:
            pass
        elif use_unattended_headless:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            ctx = browser.new_context(viewport={"width": 1360, "height": 900})
            launched_local = True
        else:
            try:
                browser = pw.chromium.connect_over_cdp(cdp_ep, timeout=45000)
                ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            except Exception:
                # If Chrome 158 "Allow debugging?" dialog timed out while user was away, fall back cleanly to headless Chrome
                if not args.current:
                    browser = pw.chromium.launch(channel="chrome", headless=True)
                    ctx = browser.new_context(viewport={"width": 1360, "height": 900})
                    launched_local = True
                else:
                    raise

        # Mode 1: --current (operate on already-open form tab)
        if args.current:
            if not ctx.pages:
                print(json.dumps({"ok": False, "error": "No open Chrome tabs found."}))
                sys.exit(1)
            hint = (args.url_contains or "").strip().lower()
            page = next((p for p in reversed(ctx.pages) if hint and hint in (p.url or "").lower()), None)
            if page is None:
                # Prefer an open career/apply tab over blank/extension tabs
                page = next(
                    (p for p in reversed(ctx.pages) if any(k in (p.url or "").lower() for k in ("apply", "careers", "greenhouse", "lever", "ashby", "workday", "smartrecruiters", "eightfold"))),
                    ctx.pages[-1],
                )
            res = _auto_apply_one_page(page, resume_path, do_submit=args.submit, address_pref=args.address or "", job_label="current", ctx=ctx)
            print(json.dumps(res, indent=2))
            return

        # Build job queue from --url, --job-id, --company, or --batch
        queue: list[dict[str, Any]] = []
        blocked = {r["company_lower"] for r in conn.execute("SELECT company_lower FROM blocked_companies")}

        if args.url:
            low_u = args.url.lower()
            if any(b in low_u for b in blocked):
                print(json.dumps({"ok": False, "error": f"Blocked company URL: {args.url}"}))
                sys.exit(1)
            queue.append({"id": None, "company": "direct", "title": "Direct URL", "location": "India", "ats_vendor": detect_ats_vendor(args.url), "url": args.url})
        elif args.job_id is not None:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (args.job_id,)).fetchone()
            if not row:
                print(json.dumps({"ok": False, "error": f"Job ID {args.job_id} not found in data/jobs.db"}))
                sys.exit(1)
            queue.append(dict(row))
        elif args.company or getattr(args, "location", ""):
            comp_clean, loc_clean = job_discovery.parse_company_location(args.company or "", getattr(args, "location", ""))
            if comp_clean:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE status='new' AND liveness IN ('open','unchecked') AND lower(company) LIKE ? ORDER BY score DESC, posted_at DESC",
                    (f"%{comp_clean.lower()}%",),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM jobs
                    WHERE status='new' AND liveness IN ('open','unchecked')
                    ORDER BY CASE
                               WHEN ats_vendor IN ('greenhouse','ashby','lever','smartrecruiters','workable') THEN 0
                               WHEN ats_vendor = 'eightfold' AND lower(company) LIKE '%microsoft%' THEN 1
                               ELSE 2
                             END,
                             score DESC, posted_at DESC
                    """
                ).fetchall()
            all_comp = [
                dict(r) for r in rows
                if job_discovery.is_strictly_india(r["location"] or "", r["title"] or "", r["url"] or "")
            ]
            if loc_clean:
                # Prefer exact city match first (e.g. 'noida'), then broader NCR/state aliases (e.g. 'gurugram'/'ncr')
                exact_loc = [r for r in all_comp if loc_clean.lower() in (r.get("location") or "").lower()]
                alias_loc = [
                    r for r in all_comp
                    if r not in exact_loc and job_discovery.location_matches(r.get("location") or "", loc_clean)
                ]
                if not exact_loc and loc_clean.lower() in ("noida", "delhi"):
                    # If Noida has fewer open roles, also allow Delhi NCR / Gurugram zero-login boards
                    ncr_loc = [
                        r for r in all_comp
                        if r not in exact_loc and r not in alias_loc and job_discovery.location_matches(r.get("location") or "", "ncr")
                    ]
                    alias_loc.extend(ncr_loc)
                matched_loc = exact_loc + alias_loc
                queue = matched_loc[: max(1, args.batch or 1)]
            else:
                queue = all_comp[: max(1, args.batch or 1)]
        else:
            limit = max(1, args.batch or 1)
            recent_hours = int(getattr(args, "recent_hours", 0) or 0)
            cutoff_iso = ""
            if recent_hours > 0:
                from datetime import timedelta
                cutoff_iso = (datetime.now(timezone.utc) - timedelta(hours=recent_hours)).isoformat()
            if args.no_login_only:
                zero_login = ("greenhouse", "ashby", "lever", "smartrecruiters", "workable")
                placeholders = ",".join("?" for _ in zero_login)
                if cutoff_iso:
                    rows = conn.execute(
                        f"SELECT * FROM jobs WHERE status='new' AND liveness IN ('open','unchecked') AND ats_vendor IN ({placeholders}) AND posted_at >= ? ORDER BY posted_at DESC, score DESC LIMIT ?",
                        (*zero_login, cutoff_iso, limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        f"SELECT * FROM jobs WHERE status='new' AND liveness IN ('open','unchecked') AND ats_vendor IN ({placeholders}) ORDER BY score DESC LIMIT ?",
                        (*zero_login, limit),
                    ).fetchall()
            else:
                # Prioritize zero-login portals (Greenhouse/Ashby/Lever/SmartRecruiters/Workable) first for maximum submission rate
                if cutoff_iso:
                    rows = conn.execute(
                        """
                        SELECT * FROM jobs
                        WHERE status='new' AND liveness IN ('open','unchecked') AND posted_at >= ?
                        ORDER BY CASE WHEN ats_vendor IN ('greenhouse','ashby','lever','smartrecruiters','workable') THEN 0 ELSE 1 END,
                                 posted_at DESC, score DESC
                        LIMIT ?
                        """,
                        (cutoff_iso, limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT * FROM jobs
                        WHERE status='new' AND liveness IN ('open','unchecked')
                        ORDER BY CASE WHEN ats_vendor IN ('greenhouse','ashby','lever','smartrecruiters','workable') THEN 0 ELSE 1 END,
                                 score DESC
                        LIMIT ?
                        """,
                        (limit,),
                    ).fetchall()
            queue = [dict(r) for r in rows]

        if not queue:
            print(json.dumps({"ok": False, "error": "No matching unapplied India jobs found. Run './job_engine.py sync' first."}))
            sys.exit(1)

        results = []
        loc_pref = getattr(args, "location", "") or ""
        if not loc_pref and args.company:
            _, loc_pref = job_discovery.parse_company_location(args.company, "")
        for job in queue:
            if job.get("company", "").lower() in blocked:
                results.append({"job_id": job.get("id"), "company": job.get("company"), "skipped": "blocked_company"})
                continue
            target_url = job["url"]
            # Normalize Microsoft Eightfold mirror URLs to Aman's logged-in apply.careers.microsoft.com domain
            m_msft = re.search(r"microsoft\.eightfold\.ai/careers/job/(\d+)", target_url)
            if m_msft:
                target_url = f"https://apply.careers.microsoft.com/careers/apply?pid={m_msft.group(1)}"
            # Route Microsoft Eightfold directly through zero-popup Playwright Extension MCP when available!
            if _mcp_ready and _mcp_apply is not None and _is_microsoft_job(target_url, job.get("company", ""), job.get("ats_vendor", "")):
                label = f"{job.get('id') or 'url'}_{job.get('company', '')}"
                try:
                    res = _mcp_apply.apply_microsoft_via_mcp(
                        target_url,
                        preferred_location=loc_pref or (job.get("location") or ""),
                        do_submit=args.submit,
                        job_label=label,
                    )
                    res["job_id"] = job.get("id")
                    res["company"] = job.get("company")
                    res["job_title"] = job.get("title")
                    res["location"] = job.get("location")
                    res["ats_vendor"] = job.get("ats_vendor", "eightfold")
                    if (res.get("submitted") or res.get("already_applied")) and job.get("id") is not None:
                        now = datetime.now(timezone.utc).isoformat()
                        note = "already_applied" if res.get("already_applied") else "submitted via Playwright Extension MCP"
                        conn.execute("UPDATE jobs SET status='applied', notes=?, updated_at=? WHERE id=?", (note, now, job["id"]))
                        conn.commit()
                    elif res.get("blocker") == "JOB_CLOSED" and job.get("id") is not None:
                        now = datetime.now(timezone.utc).isoformat()
                        conn.execute("UPDATE jobs SET status='skipped', liveness='closed', updated_at=? WHERE id=?", (now, job["id"]))
                        conn.commit()
                    if res.get("submitted"):
                        res["submission_confirmed"] = True
                        _append_application_report(res)
                    results.append(res)
                except Exception as e:
                    results.append({"job_id": job.get("id"), "company": job.get("company"), "ok": False, "engine": "playwright_extension_mcp", "error": str(e)[:200]})
                continue
            if ctx is None:
                browser = pw.chromium.launch(channel="chrome", headless=True)
                ctx = browser.new_context(viewport={"width": 1360, "height": 900})
                launched_local = True
            # For Greenhouse companies whose marketing wrapper (coinbase/databricks/stripe/rubrik) triggers Cloudflare or redirects,
            # open Greenhouse's official embed form directly: https://job-boards.greenhouse.io/embed/job_app?for=<slug>&token=<jid>
            m_gh = re.search(r"job-boards\.greenhouse\.io/([^/]+)/jobs/(\d+)", target_url)
            if m_gh and m_gh.group(1).lower() in ("coinbase", "databricks", "stripe", "rubrik"):
                target_url = f"https://job-boards.greenhouse.io/embed/job_app?for={m_gh.group(1)}&token={m_gh.group(2)}"
            tabs_before_job = list(ctx.pages)
            page = ctx.new_page()
            try:
                page.goto(target_url, wait_until="domcontentloaded", timeout=35000)
                page.wait_for_timeout(4500)
                label = f"{job.get('id') or 'url'}_{job.get('company', '')}"
                res = _auto_apply_one_page(
                    page,
                    resume_path,
                    vendor=job.get("ats_vendor", "custom"),
                    do_submit=args.submit,
                    address_pref=args.address or "",
                    job_label=label,
                    ctx=ctx,
                )
                res["job_id"] = job.get("id")
                res["company"] = job.get("company")
                res["job_title"] = job.get("title")
                res["location"] = job.get("location")
                if res.get("submitted") and job.get("id") is not None:
                    now = datetime.now(timezone.utc).isoformat()
                    conn.execute("UPDATE jobs SET status='applied', updated_at=? WHERE id=?", (now, job["id"]))
                    conn.commit()
                elif res.get("blocker") == "JOB_CLOSED" and job.get("id") is not None:
                    now = datetime.now(timezone.utc).isoformat()
                    conn.execute("UPDATE jobs SET status='skipped', liveness='closed', updated_at=? WHERE id=?", (now, job["id"]))
                    conn.commit()
                res["ats_vendor"] = job.get("ats_vendor", "")
                if res.get("submitted"):
                    _append_application_report(res)
                results.append(res)
            except Exception as e:
                results.append({"job_id": job.get("id"), "company": job.get("company"), "ok": False, "error": str(e)[:200]})
            finally:
                # Close all tabs opened for this job during batch runs (including target="_blank" child tabs) so Chrome NEVER leaks tabs!
                if len(queue) > 1 or (results and results[-1].get("submitted")):
                    for pg in list(ctx.pages):
                        if pg not in tabs_before_job:
                            try:
                                pg.close()
                            except Exception:
                                pass

        # Always persist full JSON to disk; print compact <1.5KB summary for batch runs so local LLMs NEVER overflow context!
        run_log = DATA_DIR / "last_autopilot_run.json"
        run_log.write_text(json.dumps({"ok": True, "processed": len(results), "results": results}, indent=2), encoding="utf-8")
        if len(results) <= 3:
            print(json.dumps({"ok": True, "processed": len(results), "results": results}, indent=2))
        else:
            submitted = [r for r in results if r.get("submitted")]
            blockers: dict[str, int] = {}
            for r in results:
                if r.get("submitted"):
                    k = "submitted"
                elif r.get("blocker"):
                    k = f"blocker:{r['blocker']}"
                elif r.get("submit_blocked_reason"):
                    k = "remaining_required" if r.get("remaining_required") else ("non_india_warning" if r.get("warnings") else "no_form_or_submit")
                elif r.get("error"):
                    k = "error"
                else:
                    k = "other"
                blockers[k] = blockers.get(k, 0) + 1
            compact = {
                "ok": True,
                "processed": len(results),
                "submitted_count": len(submitted),
                "breakdown": blockers,
                "submitted": [
                    {"id": r.get("job_id"), "company": r.get("company"), "title": (r.get("job_title") or "")[:40], "ats": r.get("ats_vendor"), "confirmed": bool(r.get("submission_confirmed"))}
                    for r in submitted[:25]
                ],
                "full_log": str(run_log),
                "report_md": str(REPORT_MD_PATH),
            }
            print(json.dumps(compact, indent=2))


def _upsert_discovered_jobs(conn: sqlite3.Connection, jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Upsert discovered strict-India jobs into data/jobs.db and return rows with assigned IDs."""
    now = datetime.now(timezone.utc).isoformat()
    blocked = {r["company_lower"] for r in conn.execute("SELECT company_lower FROM blocked_companies")}
    saved = []
    for j in jobs:
        comp = (j.get("company") or "").strip()
        if not comp or comp.lower() in blocked or "amazon" in comp.lower():
            continue
        if not job_discovery.is_strictly_india(j.get("location", ""), j.get("title", ""), j.get("url", "")):
            continue
        conn.execute(
            """
            INSERT INTO jobs (url, company, title, location, country, posted_at, ats_vendor, score,
                              matched_skills, exp_signal, liveness, status, notes, description, discovered_at, updated_at)
            VALUES (?, ?, ?, ?, 'IN', ?, ?, ?, '', '3+ years', ?, 'new', 'live_api', '', ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                posted_at = CASE WHEN excluded.posted_at != '' THEN excluded.posted_at ELSE jobs.posted_at END,
                score = MAX(jobs.score, excluded.score),
                liveness = excluded.liveness,
                updated_at = CASE WHEN jobs.status = 'applied' THEN jobs.updated_at ELSE excluded.updated_at END
            """,
            (
                j["url"],
                comp,
                j.get("title", ""),
                j.get("location", "India"),
                j.get("posted_at") or now,
                j.get("ats_vendor", detect_ats_vendor(j["url"])),
                float(j.get("score", 80.0)),
                j.get("liveness", "open"),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM jobs WHERE url = ?", (j["url"],)).fetchone()
        if row:
            saved.append(dict(row))
    conn.commit()
    return saved


def cmd_discover(args: argparse.Namespace) -> None:
    """Discover fresh live strict-INDIA SDE-2 Backend roles across public ATS APIs + Microsoft + DuckDuckGo and save to jobs.db."""
    conn = init_db()
    rh = int(getattr(args, "recent_hours", 0) or 0)
    comp_clean, loc_clean = job_discovery.parse_company_location(args.company or "", getattr(args, "location", ""))
    raw = job_discovery.discover_jobs(company=comp_clean, tier1=bool(args.tier1), limit=args.limit, recent_hours=rh, location=loc_clean)
    saved = _upsert_discovered_jobs(conn, raw)
    if not saved:
        print(f"No live India SDE-2 Backend roles discovered for company='{comp_clean or 'all'}', location='{loc_clean or 'India'}' (recent_hours={rh}).")
        return
    _print_table(saved)
    print(f"\nSaved/updated {len(saved)} live India jobs in {DB_PATH} (recent_hours={rh}).")


def cmd_discover_linkedin(args: argparse.Namespace) -> None:
    """Discover fresh India SDE-2 Backend roles via LinkedIn India search & resolve external ATS portals."""
    conn = init_db()
    rh = int(getattr(args, "recent_hours", 0) or 0)
    raw = job_discovery.discover_linkedin_india(
        keywords=args.keywords,
        location=args.location,
        limit=args.limit,
        recent_hours=rh,
    )
    saved = _upsert_discovered_jobs(conn, raw)
    if not saved:
        print(f"No live LinkedIn India roles found for keywords='{args.keywords}', location='{args.location}', recent_hours={rh}.")
        return
    _print_table(saved)
    ats_counts: dict[str, int] = {}
    for j in saved:
        v = j.get("ats_vendor") or "custom"
        ats_counts[v] = ats_counts.get(v, 0) + 1
    print(f"\nSaved/updated {len(saved)} live LinkedIn India jobs in {DB_PATH}. ATS breakdown: {json.dumps(ats_counts)}")


def cmd_autopilot(args: argparse.Namespace) -> None:
    """
    Fully autonomous script-first India Job Apply Autopilot:
      1. Discovers fresh live India SDE-2 Backend roles (public ATS APIs + Parquet + DuckDuckGo).
      2. Filters strict India-only + No-Amazon + Deduplication.
      3. Opens each job in live Chrome CDP -> Auto-Login (SSO / Keychain / Workday Signup / Gmail OTP).
      4. Fills ALL fields + Workday structured resume + Oracle Section 1/3 + Smart Web-Search/AI custom answers.
      5. Runs 6-Point Safety Gate -> Auto-Submits without asking (unless --dry-run) -> Verifies confirmation.
      6. Logs proof screenshots + SQLite applied status + data/applications_report.md + macOS notification!
    """
    conn = init_db()
    rh = int(getattr(args, "recent_hours", 0) or 0)
    comp_clean, loc_clean = job_discovery.parse_company_location(args.company or "", getattr(args, "location", ""))
    if args.discover or comp_clean or loc_clean or rh > 0:
        raw = job_discovery.discover_jobs(company=comp_clean, limit=max(20, args.count * 3), recent_hours=rh, location=loc_clean)
        _upsert_discovered_jobs(conn, raw)

    # Delegate execution to cmd_auto_apply with submit enabled unless --dry-run!
    aa_args = argparse.Namespace(
        current=False,
        url_contains="",
        job_id=None,
        company=comp_clean,
        location=loc_clean,
        url="",
        batch=args.count,
        no_login_only=bool(args.no_login_only),
        recent_hours=rh,
        address="",
        submit=not bool(args.dry_run),
        restart_chrome=not bool(args.no_restart_chrome),
    )
    cmd_auto_apply(aa_args)

    # Send a clean macOS desktop notification when autopilot batch finishes
    try:
        msg = f"Autopilot finished ({args.count} jobs, company={args.company or 'Top India'}). Check data/applications_report.md"
        subprocess.run(
            ["/usr/bin/osascript", "-e", f'display notification "{msg}" with title "Job Apply Autopilot"'],
            capture_output=True,
            timeout=5,
        )
    except Exception:
        pass


def cmd_learn(args: argparse.Namespace) -> None:
    qa = load_qa_memory()
    qa[args.key] = args.answer
    save_qa_memory(qa)
    print(f"Saved learned answer '{args.key}' -> '{args.answer}' in {QA_MEMORY_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Deterministic Job Engine (AIHawk DuckDB + Liveness + Persistent Chrome)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sync = sub.add_parser("sync", help="Download latest AIHawk Parquet chunks, score SDE-2 Backend jobs, verify live status")
    p_sync.add_argument("--chunks", type=int, default=3, help="Number of newest Parquet chunks (50k jobs each, default 3 = ~150k latest jobs)")
    p_sync.add_argument("--min-score", type=float, default=50.0, help="Minimum deterministic score (0-100)")
    p_sync.add_argument("--limit", type=int, default=60, help="Top N candidates to liveness-check and save")
    p_sync.add_argument("--refresh", action="store_true", help="Force re-fetch manifest.json")
    p_sync.add_argument("--skip-liveness", action="store_true", help="Skip HTTP liveness checks")
    p_sync.set_defaults(func=cmd_sync)

    p_list = sub.add_parser("list", help="List discovered jobs from local SQLite")
    p_list.add_argument("--status", default="new", choices=["new", "applied", "skipped"])
    p_list.add_argument("--limit", type=int, default=25)
    p_list.add_argument("--no-login-only", action="store_true", help="Show ONLY zero-login ATS portals (Greenhouse, Lever, Ashby, SmartRecruiters)")
    p_list.add_argument("--urls", action="store_true", help="Also print direct application URLs")
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", help="Show full details & AIHawk ATS playbook for a job ID")
    p_show.add_argument("job_id", type=int)
    p_show.set_defaults(func=cmd_show)

    p_login = sub.add_parser("login", help="Open real Chrome with shared persistent profile to sign in with Google/LinkedIn/Naukri once")
    p_login.set_defaults(func=cmd_login)

    p_apply = sub.add_parser("apply", help="Open job in persistent Chrome & deterministically autofill standard fields + upload resume")
    p_apply.add_argument("job_id", type=int)
    p_apply.add_argument("--dry-run", action="store_true", help="Run headless verification without submitting or prompting")
    p_apply.set_defaults(func=cmd_apply)

    p_fill = sub.add_parser("fill-current", help="Instantly autofill the currently open Chrome tab via CDP (:9222) in ~2s")
    p_fill.add_argument("--url-contains", default="", help="Optional substring to pick a specific tab (e.g. microsoft, workday)")
    p_fill.add_argument("--address", default="", choices=["", "bengaluru", "jaipur"], help="Override address choice")
    p_fill.set_defaults(func=cmd_fill_current)

    p_ec = sub.add_parser("ensure-chrome", help="Ensure shared Chrome profile is running with CDP :9222 enabled")
    p_ec.add_argument("--restart", action="store_true", help="Relaunch Chrome profile with --restore-last-session if running without :9222")
    p_ec.set_defaults(func=cmd_ensure_chrome)

    p_aa = sub.add_parser("auto-apply", help="1-command fast shell job applier (~5-10s/job, zero slow LLM clicking)")
    p_aa.add_argument("--current", action="store_true", help="Fill (and optionally submit) the currently open form tab in Chrome")
    p_aa.add_argument("--url-contains", default="", help="With --current, pick tab matching substring")
    p_aa.add_argument("--job-id", type=int, default=None, help="Apply to a specific job ID from data/jobs.db")
    p_aa.add_argument("--company", default="", help="Apply to top India job(s) for this company (e.g. Microsoft or 'Microsoft Noida')")
    p_aa.add_argument("--location", default="", help="Optional India city filter (e.g. Noida, Gurugram, Hyderabad, Bengaluru)")
    p_aa.add_argument("--url", default="", help="Apply directly to a specific India career URL")
    p_aa.add_argument("--batch", type=int, default=1, help="Number of jobs to process in one command")
    p_aa.add_argument("--no-login-only", action="store_true", help="Pick only zero-login portals (Greenhouse/Lever/Ashby/SmartRecruiters)")
    p_aa.add_argument("--recent-hours", type=int, default=0, help="Only apply to jobs posted/updated in last N hours (e.g. 24 or 48)")
    p_aa.add_argument("--address", default="", choices=["", "bengaluru", "jaipur"], help="Override address choice")
    p_aa.add_argument("--submit", action="store_true", help="Click Submit automatically if 0 required fields remain and India-only passes")
    p_aa.add_argument("--no-restart-chrome", dest="restart_chrome", action="store_false", help="Do not restart Chrome if CDP :9222 is missing")
    p_aa.set_defaults(func=cmd_auto_apply, restart_chrome=True)

    p_disc = sub.add_parser("discover", help="Discover live strict-India SDE-2 Backend jobs via Microsoft/Oracle/Greenhouse/Ashby/Lever/SmartRecruiters APIs + DuckDuckGo")
    p_disc.add_argument("--company", default="", help="Optional specific company (e.g. Microsoft, Oracle, Stripe, MongoDB, DoorDash)")
    p_disc.add_argument("--location", default="", help="Optional India city filter (e.g. Noida, Gurugram, Hyderabad, Bengaluru)")
    p_disc.add_argument("--tier1", action="store_true", help="Prioritize Tier-1 high-CTC India companies")
    p_disc.add_argument("--recent-hours", type=int, default=0, help="Only include roles posted/updated within last N hours (e.g. 24)")
    p_disc.add_argument("--limit", type=int, default=25)
    p_disc.set_defaults(func=cmd_discover)

    p_dli = sub.add_parser("discover-linkedin", help="Discover live India SDE-2 Backend jobs via LinkedIn India search & resolve ATS portals")
    p_dli.add_argument("--keywords", default="Software Engineer Backend", help="Search keywords (default: 'Software Engineer Backend')")
    p_dli.add_argument("--location", default="India", help="India location filter (default: India)")
    p_dli.add_argument("--recent-hours", type=int, default=0, help="Filter LinkedIn recency in hours (e.g. 24 -> r86400)")
    p_dli.add_argument("--limit", type=int, default=20)
    p_dli.set_defaults(func=cmd_discover_linkedin)

    p_ap = sub.add_parser("autopilot", help="Fully autonomous end-to-end India apply: discover -> login -> fill + AI/web Q&A -> safe auto-submit -> audit report")
    p_ap.add_argument("--count", type=int, default=3, help="Number of India jobs to apply and submit in this run (default 3)")
    p_ap.add_argument("--company", default="", help="Optional specific company to discover & apply to (supports 'Microsoft Noida')")
    p_ap.add_argument("--location", default="", help="Optional India city filter (e.g. Noida, Gurugram, Hyderabad, Bengaluru)")
    p_ap.add_argument("--no-login-only", action="store_true", help="Only run zero-login ATS portals (Greenhouse/Lever/Ashby/SmartRecruiters)")
    p_ap.add_argument("--recent-hours", type=int, default=0, help="Only discover & apply to jobs posted/updated within last N hours (e.g. 24 or 48)")
    p_ap.add_argument("--discover", action="store_true", help="Fetch fresh live jobs from public ATS APIs before applying")
    p_ap.add_argument("--dry-run", action="store_true", help="Fill everything & verify safety gates, but do NOT click Submit")
    p_ap.add_argument("--no-restart-chrome", action="store_true", help="Do not restart Chrome if CDP :9222 is missing")
    p_ap.set_defaults(func=cmd_autopilot)

    p_search = sub.add_parser("search", help="Search local DB + AIHawk Parquet cache for a specific company or keyword")
    p_search.add_argument("--company", default="", help="Company name substring (e.g. microsoft, google, stripe)")
    p_search.add_argument("--query", default="", help="Optional title/keyword filter")
    p_search.add_argument("--limit", type=int, default=15)
    p_search.set_defaults(func=cmd_search)

    p_status = sub.add_parser("status", help="Check Ollama, Chrome login cookies, resume PDF, and SQLite job stats")
    p_status.set_defaults(func=cmd_status)

    p_mark = sub.add_parser("mark", help="Mark a job as applied/skipped/new")
    p_mark.add_argument("job_id", type=int)
    p_mark.add_argument("status", choices=["new", "applied", "skipped"])
    p_mark.add_argument("--notes", default="")
    p_mark.set_defaults(func=cmd_mark)

    p_block = sub.add_parser("block-company", help="Permanently exclude a company from future runs")
    p_block.add_argument("company")
    p_block.add_argument("--reason", default="")
    p_block.set_defaults(func=cmd_block)

    p_learn = sub.add_parser("learn", help="Save a learned form Q&A answer to data/qa_memory.json")
    p_learn.add_argument("key")
    p_learn.add_argument("answer")
    p_learn.set_defaults(func=cmd_learn)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
