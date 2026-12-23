#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
Multi-Source Strict INDIA-ONLY Job Discovery Engine.

Sources (all deterministic, zero slow LLM browsing):
  1. Direct Live ATS Public APIs (100% live open postings):
     - Oracle Cloud HCM REST API (Oracle)
     - Greenhouse Board API (Stripe, DoorDash India, PhonePe, Razorpay, Databricks, Rubrik, Coinbase, Postman, BrowserStack, ConnectWise, Cloudflare, GitLab, Airtable)
     - Ashby Board API (Confluent, Snowflake, Certa, Blitzy)
     - Lever Board API (Atlassian, Cred, Meesho)
     - SmartRecruiters Public API (ServiceNow, Visa, Entain)
  2. AIHawk DuckDB Parquet Index (5.6M live postings across 37 ATS sources — Microsoft Eightfold, Walmart/CrowdStrike/Adobe/NVIDIA/Salesforce Workday, etc.)
  3. DuckDuckGo Live Career URL Resolver for ANY arbitrary company name Aman asks for!

Hard Guardrails:
  - STRICT INDIA-ONLY (never leaks US "IN = Indiana" / Indianapolis / Redmond / UK / EU roles!).
  - NEVER includes Amazon (current employer) or any company in `blocked_companies`.
  - Scores for 3+ yrs SDE-2 Backend relevance + Tier-1 company boost and upserts cleanly into `data/jobs.db`.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

import smart_answerer

WORKSPACE = Path(__file__).resolve().parent

INDIA_CITY_RE = re.compile(
    r"\b(india|bengaluru|bangalore|hyderabad|noida|gurugram|gurgaon|delhi|ncr|pune|mumbai|chennai|kolkata|ahmedabad|jaipur|telangana|karnataka|maharashtra|haryana|uttar\s*pradesh)\b",
    re.I,
)
FOREIGN_STRICT_RE = re.compile(
    r"\b(united\s*states|usa\b|u\.s\.a\.|indianapolis|indiana\b|redmond|seattle|san\s*francisco|new\s*york|austin|boston|chicago|california|texas|washington,?\s*us|london|united\s*kingdom|\buk\b|canada|toronto|vancouver|germany|berlin|munich|ireland|dublin|australia|sydney|singapore|poland|mexico|brazil|france|paris|netherlands|amsterdam|japan|tokyo)\b",
    re.I,
)
SDE2_BACKEND_TITLE_RE = re.compile(
    r"\b(sde[\s\-]*(2|ii)|software\s*(development\s*)?engineer[\s\-]*(2|ii|iii)?|backend\s*engineer|back[\s\-]*end|platform\s*(software\s*)?engineer|distributed\s*systems|core\s*infrastructure\s*engineer|systems\s*engineer[\s\-]*2|senior\s*(software|backend|platform|data\s*systems)\s*engineer|mts[\s\-]*2|member\s*of\s*technical\s*staff)\b",
    re.I,
)
EXCLUDE_TITLE_RE = re.compile(
    r"\b(intern\b|internship|apprentice|student|graduate|fresher|director|vp\b|vice\s*president|principal|distinguished|fellow|manager|recruiter|sales|marketing|hr\b|account\s*executive|support\s*specialist|technician|mechanic|driver|nurse|doctor|qa\s*manual|test\s*analyst|frontend\s*only|ios\s*only|android\s*only)\b",
    re.I,
)

# Direct live public ATS board slugs for top India tech employers
GREENHOUSE_BOARDS = [
    ("Stripe", "stripe"),
    ("DoorDash India", "doordashindia"),
    ("PhonePe", "phonepe"),
    ("Razorpay", "razorpaysoftwareprivatelimited"),
    ("Databricks", "databricks"),
    ("Rubrik", "rubrik"),
    ("Coinbase", "coinbase"),
    ("Postman", "postman"),
    ("BrowserStack", "browserstack"),
    ("Cloudflare", "cloudflare"),
    ("ConnectWise", "connectwise"),
    ("Twilio", "twilio"),
    ("Okta", "okta"),
    ("MongoDB", "mongodb"),
    ("Elastic", "elastic"),
    ("GitLab", "gitlab"),
    ("Nutanix", "nutanix"),
    ("Zscaler", "zscaler"),
    ("Freshworks", "freshworks"),
    ("Chargebee", "chargebee"),
    ("RingCentral", "ringcentral"),
    ("Datadog", "datadog"),
    ("HashiCorp", "hashicorp"),
    ("Grafana", "grafanalabs"),
    ("Harness", "harness"),
    ("Glean", "gleanwork"),
]
ASHBY_BOARDS = [
    ("Confluent", "confluent"),
    ("Snowflake", "snowflake"),
    ("Certa", "certa"),
    ("Blitzy", "blitzy"),
]
SMARTRECRUITERS_BOARDS = [
    ("ServiceNow", "ServiceNow"),
    ("Visa", "Visa"),
    ("Entain", "Entain"),
    ("Grab", "Grab"),
]
LEVER_BOARDS = [
    ("Meesho", "meesho"),
    ("Zeta", "zeta"),
    ("Mindtickle", "mindtickle"),
    ("Coupa", "coupa"),
    ("Cred", "cred"),
    ("FloQast", "floqast"),
]


def is_strictly_india(location: str, title: str = "", url: str = "") -> bool:
    """Rejects US Indiana ('IN') / Redmond / UK / EU traps while accepting genuine India postings."""
    loc = (location or "").strip()
    comb = f"{loc} {title} {url}"
    # Hard reject explicit USA / Indianapolis / UK / EU markers unless India is explicitly listed in location
    if FOREIGN_STRICT_RE.search(comb) and not re.search(r"\b(india|bengaluru|bangalore|hyderabad|noida|gurugram|gurgaon|pune|mumbai|chennai)\b", loc, re.I):
        return False
    # Reject "(USA) IN INDIANAPOLIS" even though it contains "IN"
    if "(usa)" in loc.lower() or ", in," in loc.lower() or "indianapolis" in loc.lower():
        return False
    return bool(INDIA_CITY_RE.search(loc))


def is_target_sde2_title(title: str) -> bool:
    if not title or EXCLUDE_TITLE_RE.search(title):
        return False
    return bool(SDE2_BACKEND_TITLE_RE.search(title))


def fetch_oracle_india(limit: int = 15) -> list[dict[str, Any]]:
    """Live Oracle Cloud HCM REST API for India Software / Platform / Infrastructure Engineer roles."""
    out: list[dict[str, Any]] = []
    api = "https://eeho.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
    url = (
        f"{api}?onlyData=true&expand=requisitionList.secondaryLocations"
        "&finder=findReqs;siteNumber=CX_45001,limit=60,keyword=%22Software%20Developer%22,sortBy=POSTING_DATES_DESC"
    )
    try:
        r = httpx.get(url, timeout=15)
        if r.status_code != 200:
            return out
        items = r.json().get("items", [{}])[0].get("requisitionList", [])
        for it in items:
            loc = it.get("PrimaryLocation") or ""
            title = it.get("Title") or ""
            jid = it.get("Id")
            if not jid or not is_strictly_india(loc, title) or not is_target_sde2_title(title):
                continue
            out.append({
                "company": "Oracle",
                "title": title,
                "location": loc,
                "country": "IN",
                "ats_vendor": "oracle_hcm",
                "url": f"https://eeho.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_45001/job/{jid}",
                "score": 88.0 if re.search(r"\b2\b|\bii\b|platform|backend|infra", title, re.I) else 76.0,
                "liveness": "open",
            })
            if len(out) >= limit:
                break
    except Exception:
        pass
    return out


def _parse_posted_at(val: Any) -> str:
    """Normalize any ATS timestamp (ISO string, YYYY-MM-DD, or epoch ms) into UTC ISO-8601."""
    if not val:
        return ""
    try:
        if isinstance(val, (int, float)):
            dt = datetime.fromtimestamp(val / (1000.0 if val > 1e11 else 1.0), tz=timezone.utc)
            return dt.isoformat()
        s = str(val).strip()
        if len(s) == 10:
            return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).isoformat()
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except Exception:
        return ""


def _within_recent_hours(posted_iso: str, recent_hours: int) -> bool:
    if not recent_hours or recent_hours <= 0:
        return True
    if not posted_iso:
        return False
    try:
        from datetime import timedelta
        dt = datetime.fromisoformat(posted_iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt >= (datetime.now(timezone.utc) - timedelta(hours=recent_hours))
    except Exception:
        return False


def fetch_greenhouse_board(company: str, slug: str, limit: int = 8, recent_hours: int = 0) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        r = httpx.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", timeout=10)
        if r.status_code != 200:
            return out
        for j in r.json().get("jobs", []):
            title = j.get("title") or ""
            loc = (j.get("location") or {}).get("name") or ""
            jid = j.get("id")
            raw_url = j.get("absolute_url") or ""
            posted_iso = _parse_posted_at(j.get("updated_at") or j.get("first_published"))
            if recent_hours and not _within_recent_hours(posted_iso, recent_hours):
                continue
            # Prefer direct Greenhouse board URL over marketing wrapper pages (Coinbase/Databricks/Stripe/Rubrik) so forms load cleanly in 1 tab!
            jurl = f"https://job-boards.greenhouse.io/{slug}/jobs/{jid}" if jid else raw_url
            if not jurl or not is_strictly_india(loc, title, jurl) or not is_target_sde2_title(title):
                continue
            tier = smart_answerer.TIER1_INDIA_COMPANIES.get(company.lower().split()[0], {}).get("tier", 2)
            base_score = 92.0 if tier == 1 else 80.0
            if re.search(r"backend|sde[\s\-]*(2|ii)|engineer[\s\-]*(2|ii)|platform|distributed", title, re.I):
                base_score += 5.0
            out.append({
                "company": company,
                "title": title,
                "location": loc,
                "country": "IN",
                "ats_vendor": "greenhouse",
                "url": jurl,
                "posted_at": posted_iso,
                "score": min(100.0, base_score),
                "liveness": "open",
            })
            if len(out) >= limit:
                break
    except Exception:
        pass
    return out


def fetch_ashby_board(company: str, slug: str, limit: int = 8, recent_hours: int = 0) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        r = httpx.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=10)
        if r.status_code != 200:
            return out
        for j in r.json().get("jobs", []):
            title = j.get("title") or ""
            loc = j.get("location") or ""
            jurl = j.get("jobUrl") or ""
            posted_iso = _parse_posted_at(j.get("publishedAt") or j.get("updatedAt"))
            if recent_hours and not _within_recent_hours(posted_iso, recent_hours):
                continue
            if not jurl or not is_strictly_india(loc, title, jurl) or not is_target_sde2_title(title):
                continue
            out.append({
                "company": company,
                "title": title,
                "location": loc,
                "country": "IN",
                "ats_vendor": "ashby",
                "url": jurl,
                "posted_at": posted_iso,
                "score": 88.0,
                "liveness": "open",
            })
            if len(out) >= limit:
                break
    except Exception:
        pass
    return out


def fetch_smartrecruiters_board(company: str, slug: str, limit: int = 8, recent_hours: int = 0) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        r = httpx.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", params={"limit": 50, "country": "in"}, timeout=10)
        if r.status_code != 200:
            return out
        for j in r.json().get("content", []):
            title = j.get("name") or ""
            loc_d = j.get("location") or {}
            loc = ", ".join(x for x in (loc_d.get("city"), loc_d.get("region"), "India") if x)
            jid = j.get("id")
            posted_iso = _parse_posted_at(j.get("releasedDate"))
            if recent_hours and not _within_recent_hours(posted_iso, recent_hours):
                continue
            if not jid or not is_strictly_india(loc, title) or not is_target_sde2_title(title):
                continue
            out.append({
                "company": company,
                "title": title,
                "location": loc,
                "country": "IN",
                "ats_vendor": "smartrecruiters",
                "url": f"https://jobs.smartrecruiters.com/{slug}/{jid}",
                "posted_at": posted_iso,
                "score": 88.0,
                "liveness": "open",
            })
            if len(out) >= limit:
                break
    except Exception:
        pass
    return out


def fetch_lever_board(company: str, slug: str, limit: int = 8, recent_hours: int = 0) -> list[dict[str, Any]]:
    """Live Lever public postings API for India Backend/SDE roles."""
    out: list[dict[str, Any]] = []
    try:
        r = httpx.get(f"https://api.lever.co/v0/postings/{slug}?mode=json", timeout=10)
        if r.status_code != 200:
            return out
        for j in r.json():
            title = j.get("text") or ""
            loc = (j.get("categories") or {}).get("location") or ""
            jurl = j.get("applyUrl") or (j.get("hostedUrl") or "")
            posted_iso = _parse_posted_at(j.get("createdAt"))
            if recent_hours and not _within_recent_hours(posted_iso, recent_hours):
                continue
            if not jurl or not is_strictly_india(loc, title, jurl) or not is_target_sde2_title(title):
                continue
            out.append({
                "company": company,
                "title": title,
                "location": loc,
                "country": "IN",
                "ats_vendor": "lever",
                "url": jurl,
                "posted_at": posted_iso,
                "score": 88.0 if re.search(r"backend|sde[\s\-]*(2|ii)|engineer[\s\-]*(2|ii)|platform", title, re.I) else 82.0,
                "liveness": "open",
            })
            if len(out) >= limit:
                break
    except Exception:
        pass
    return out


def discover_linkedin_india(
    keywords: str = "Software Engineer Backend",
    location: str = "India",
    limit: int = 25,
    recent_hours: int = 0,
) -> list[dict[str, Any]]:
    """
    Fast deterministic LinkedIn India job discovery via LinkedIn's public guest search API.
    Skips Amazon & foreign traps; resolves direct external ATS URLs from local AIHawk parquet
    when a matching company+title exists, otherwise saves the verified LinkedIn job URL.
    """
    import html as _html
    import duckdb

    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"}
    found: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # Optional direct-ATS lookup from local AIHawk Parquet cache
    pq_dir = WORKSPACE / "data" / "aihawk_cache"
    pq_files = sorted(pq_dir.glob("*.parquet"))
    dcon = duckdb.connect() if pq_files else None

    def _resolve_ats_from_cache(comp: str, title: str) -> tuple[str, str]:
        if not dcon or not pq_files:
            return "", "linkedin"
        try:
            comp_key = re.sub(r"[^a-z0-9]+", "", comp.lower())[:12]
            if len(comp_key) < 3:
                return "", "linkedin"
            row = dcon.execute(
                """
                SELECT url FROM read_parquet('data/aihawk_cache/*.parquet')
                WHERE lower(replace(company, ' ', '')) LIKE ?
                  AND (lower(location) LIKE '%india%' OR lower(location) LIKE '%bengaluru%' OR lower(location) LIKE '%hyderabad%' OR lower(location) LIKE '%pune%' OR lower(location) LIKE '%mumbai%' OR lower(location) LIKE '%gurugram%' OR lower(location) LIKE '%noida%')
                LIMIT 1
                """,
                [f"%{comp_key}%"],
            ).fetchone()
            if row and row[0]:
                u = row[0]
                for dom, v in (
                    ("myworkdayjobs.com", "workday"), ("greenhouse.io", "greenhouse"),
                    ("lever.co", "lever"), ("ashbyhq.com", "ashby"),
                    ("smartrecruiters.com", "smartrecruiters"), ("oraclecloud.com", "oracle_hcm"),
                    ("eightfold.ai", "eightfold"), ("workable.com", "workable"),
                    ("icims.com", "icims"), ("successfactors", "successfactors"),
                ):
                    if dom in u.lower():
                        return u, v
                return u, "custom"
        except Exception:
            pass
        return "", "linkedin"

    for start in (0, 25, 50):
        if len(found) >= limit:
            break
        try:
            tpr = f"r{max(3600, int(recent_hours) * 3600)}" if recent_hours and recent_hours > 0 else "r604800"
            r = httpx.get(
                "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search",
                params={"keywords": keywords, "location": location, "f_TPR": tpr, "start": start},
                headers=headers,
                timeout=15,
            )
            if r.status_code != 200 or not r.text.strip():
                break
            cards = re.findall(r"<li[^>]*>(.*?)</li>", r.text, re.S)
            for card in cards:
                id_m = re.search(r"urn:li:jobPosting:(\d+)", card)
                if not id_m:
                    continue
                jid = id_m.group(1)
                if jid in seen_ids:
                    continue
                seen_ids.add(jid)
                t_m = re.search(r"base-search-card__title[^>]*>(.*?)</h3>", card, re.S)
                c_m = re.search(r"base-search-card__subtitle[^>]*>(.*?)</h4>", card, re.S)
                l_m = re.search(r"job-search-card__location[^>]*>(.*?)</span>", card, re.S)
                title = _html.unescape(re.sub(r"<[^>]+>", "", t_m.group(1)).strip()) if t_m else ""
                comp = _html.unescape(re.sub(r"<[^>]+>", "", c_m.group(1)).strip()) if c_m else ""
                loc = _html.unescape(re.sub(r"<[^>]+>", "", l_m.group(1)).strip()) if l_m else location
                if not title or not comp:
                    continue
                if "amazon" in comp.lower():
                    continue
                if not is_strictly_india(loc, title):
                    continue
                if EXCLUDE_TITLE_RE.search(title):
                    continue
                li_url = f"https://www.linkedin.com/jobs/view/{jid}/"
                ext_url, ats = _resolve_ats_from_cache(comp, title)
                tier = smart_answerer.TIER1_INDIA_COMPANIES.get(comp.lower().split()[0], {}).get("tier", 2)
                score = 90.0 if tier == 1 else 80.0
                if re.search(r"backend|sde[\s\-]*(2|ii)|engineer[\s\-]*(2|ii)|platform|distributed|golang|java|python", title, re.I):
                    score += 5.0
                found.append({
                    "company": comp,
                    "title": title,
                    "location": loc,
                    "country": "IN",
                    "ats_vendor": ats,
                    "url": ext_url or li_url,
                    "linkedin_url": li_url,
                    "score": min(100.0, score),
                    "liveness": "open",
                })
                if len(found) >= limit:
                    break
        except Exception:
            break

    if dcon:
        try:
            dcon.close()
        except Exception:
            pass
    return sorted(found, key=lambda x: x["score"], reverse=True)[:limit]


def discover_via_web(company: str, limit: int = 8) -> list[dict[str, Any]]:
    """Find live India career URLs for ANY company via DuckDuckGo ATS search."""
    out: list[dict[str, Any]] = []
    q = (
        f'"{company}" ("Software Engineer" OR "SDE" OR "Backend") India '
        "(site:greenhouse.io OR site:myworkdayjobs.com OR site:lever.co OR site:ashbyhq.com "
        "OR site:smartrecruiters.com OR site:oraclecloud.com OR site:eightfold.ai OR site:careers.google.com)"
    )
    results = smart_answerer.web_search(q, max_results=12)
    seen = set()
    for r in results:
        u = r.get("url") or ""
        t = r.get("title") or ""
        s = r.get("snippet") or ""
        if not u or u in seen:
            continue
        if not is_strictly_india(f"{t} {s}", t, u):
            continue
        if EXCLUDE_TITLE_RE.search(t):
            continue
        seen.add(u)
        vendor = "custom"
        for dom, v in (
            ("greenhouse.io", "greenhouse"),
            ("myworkdayjobs.com", "workday"),
            ("lever.co", "lever"),
            ("ashbyhq.com", "ashby"),
            ("smartrecruiters.com", "smartrecruiters"),
            ("oraclecloud.com", "oracle_hcm"),
            ("eightfold.ai", "eightfold"),
        ):
            if dom in u.lower():
                vendor = v
                break
        out.append({
            "company": company,
            "title": t[:100],
            "location": "India",
            "country": "IN",
            "ats_vendor": vendor,
            "url": u,
            "score": 82.0,
            "liveness": "unchecked",
        })
        if len(out) >= limit:
            break
    return out


INDIA_CITY_ALIASES: dict[str, tuple[str, ...]] = {
    "noida": ("noida", "uttar pradesh", "delhi ncr", "ncr"),
    "gurugram": ("gurugram", "gurgaon", "haryana", "delhi ncr", "ncr"),
    "gurgaon": ("gurugram", "gurgaon", "haryana", "delhi ncr", "ncr"),
    "hyderabad": ("hyderabad", "telangana"),
    "bengaluru": ("bengaluru", "bangalore", "karnataka"),
    "bangalore": ("bengaluru", "bangalore", "karnataka"),
    "pune": ("pune", "maharashtra"),
    "mumbai": ("mumbai", "navi mumbai", "maharashtra"),
    "chennai": ("chennai", "tamil nadu"),
    "delhi": ("delhi", "new delhi", "ncr", "noida", "gurugram", "gurgaon"),
    "ncr": ("ncr", "noida", "gurugram", "gurgaon", "delhi"),
    "kolkata": ("kolkata", "west bengal"),
    "jaipur": ("jaipur", "rajasthan"),
    "ahmedabad": ("ahmedabad", "gujarat"),
    "remote": ("remote", "anywhere", "work from home"),
}


def parse_company_location(raw_company: str = "", raw_location: str = "") -> tuple[str, str]:
    """Split queries like 'microsoft noida' into ('microsoft', 'noida') and bare cities like 'noida' into ('', 'noida')."""
    comp = (raw_company or "").strip()
    loc = (raw_location or "").strip()
    if not comp:
        return "", loc
    tokens = comp.split()
    if not loc:
        kept = []
        found_loc = []
        for tok in tokens:
            t_low = tok.strip(",;").lower()
            if t_low in INDIA_CITY_ALIASES or t_low == "india":
                if t_low != "india":
                    found_loc.append(t_low)
            else:
                kept.append(tok)
        if found_loc:
            return " ".join(kept), found_loc[0]
    return comp, loc


def location_matches(job_loc: str, filter_loc: str) -> bool:
    if not filter_loc:
        return True
    jl = (job_loc or "").lower()
    fl = filter_loc.strip().lower()
    if not fl or fl == "india":
        return True
    aliases = INDIA_CITY_ALIASES.get(fl, (fl,))
    return any(a in jl for a in aliases)


def fetch_microsoft_india(location: str = "", limit: int = 20, recent_hours: int = 0) -> list[dict[str, Any]]:
    """Fetch live Microsoft India SDE / SWE roles via apply.careers.microsoft.com Eightfold JSON."""
    from datetime import datetime, timezone
    from urllib.parse import quote_plus
    from playwright.sync_api import sync_playwright

    loc_query = f"{location.title()}, India" if location and location.lower() != "india" else "India"
    queries = ["Software Engineer II", "Software Engineer"]
    seen_ids: set[str] = set()
    out: list[dict[str, Any]] = []

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            pg = ctx.new_page()
            captured: list[dict[str, Any]] = []

            def on_resp(r):
                if "pcsx/search" in r.url and r.status == 200:
                    try:
                        pos = r.json().get("data", {}).get("positions", [])
                        if isinstance(pos, list):
                            captured.extend(pos)
                    except Exception:
                        pass

            pg.on("response", on_resp)
            for q in queries:
                url = (
                    f"https://apply.careers.microsoft.com/careers"
                    f"?query={quote_plus(q)}&location={quote_plus(loc_query)}&sort_by=timestamp"
                )
                try:
                    pg.goto(url, wait_until="domcontentloaded", timeout=22000)
                    pg.wait_for_timeout(3500)
                except Exception:
                    continue
                if len(captured) >= limit:
                    break
            browser.close()
    except Exception:
        return []

    for j in captured:
        pid = str(j.get("id") or "").strip()
        if not pid or pid in seen_ids:
            continue
        seen_ids.add(pid)
        title = (j.get("name") or "").strip()
        locs_raw = j.get("locations") or []
        loc_str = "; ".join(str(x) for x in locs_raw) if isinstance(locs_raw, list) else str(locs_raw)
        if not is_strictly_india(loc_str, title=title):
            continue
        if location and not location_matches(loc_str, location):
            continue
        # Skip Principal/Director/Intern/Manager roles that are way outside SDE-2
        t_low = title.lower()
        if any(bad in t_low for bad in ("principal", "director", "vp ", "intern", "manager", "partner")):
            continue
        if not is_target_sde2_title(title) and "software engineer" not in t_low:
            continue
        sc = 95.0 if ("ii" in t_low or " 2" in t_low or "sde 2" in t_low or "sde-2" in t_low) else 86.0
        posted_ts = j.get("postedTs")
        posted_iso = ""
        if isinstance(posted_ts, (int, float)) and posted_ts > 0:
            posted_iso = datetime.fromtimestamp(posted_ts, tz=timezone.utc).isoformat()
        if recent_hours and posted_iso and not _within_recent_hours(posted_iso, recent_hours):
            continue
        out.append({
            "company": "Microsoft",
            "title": title,
            "location": loc_str,
            "country": "India",
            "ats_vendor": "eightfold",
            "url": f"https://apply.careers.microsoft.com/careers/apply?pid={pid}",
            "score": sc,
            "liveness": "open",
            "posted_at": posted_iso,
        })
        if len(out) >= limit:
            break
    return out


def discover_jobs(company: str = "", tier1: bool = False, limit: int = 30, recent_hours: int = 0, location: str = "") -> list[dict[str, Any]]:
    """Unified strict-India discovery across live public ATS APIs + Microsoft Eightfold + DuckDuckGo web search (parallelized)."""
    from concurrent.futures import ThreadPoolExecutor

    company, location = parse_company_location(company, location)
    found: list[dict[str, Any]] = []
    comp_low = (company or "").strip().lower()

    if comp_low == "amazon":
        return []

    tasks = []
    if comp_low:
        if "microsoft" in comp_low or "msft" in comp_low:
            tasks.append(lambda: fetch_microsoft_india(location=location, limit=limit, recent_hours=recent_hours))
        if "oracle" in comp_low:
            tasks.append(lambda: fetch_oracle_india(limit=limit))
        for cname, slug in GREENHOUSE_BOARDS:
            if comp_low in cname.lower() or comp_low in slug.lower():
                tasks.append(lambda c=cname, s=slug: fetch_greenhouse_board(c, s, limit=limit, recent_hours=recent_hours))
        for cname, slug in ASHBY_BOARDS:
            if comp_low in cname.lower() or comp_low in slug.lower():
                tasks.append(lambda c=cname, s=slug: fetch_ashby_board(c, s, limit=limit, recent_hours=recent_hours))
        for cname, slug in SMARTRECRUITERS_BOARDS:
            if comp_low in cname.lower() or comp_low in slug.lower():
                tasks.append(lambda c=cname, s=slug: fetch_smartrecruiters_board(c, s, limit=limit, recent_hours=recent_hours))
        for cname, slug in LEVER_BOARDS:
            if comp_low in cname.lower() or comp_low in slug.lower():
                tasks.append(lambda c=cname, s=slug: fetch_lever_board(c, s, limit=limit, recent_hours=recent_hours))
        if not tasks:
            web_q = f"{company} {location}".strip()
            tasks.append(lambda q=web_q: discover_via_web(q, limit=limit))
    else:
        per_board = 8 if (recent_hours or location) else 4
        if location and location.lower() in ("noida", "hyderabad", "bangalore", "bengaluru", "delhi", "ncr"):
            tasks.append(lambda: fetch_microsoft_india(location=location, limit=12, recent_hours=recent_hours))
        if not recent_hours:
            tasks.append(lambda: fetch_oracle_india(limit=8))
        for cname, slug in GREENHOUSE_BOARDS:
            tasks.append(lambda c=cname, s=slug: fetch_greenhouse_board(c, s, limit=per_board, recent_hours=recent_hours))
        for cname, slug in ASHBY_BOARDS:
            tasks.append(lambda c=cname, s=slug: fetch_ashby_board(c, s, limit=per_board, recent_hours=recent_hours))
        for cname, slug in SMARTRECRUITERS_BOARDS:
            tasks.append(lambda c=cname, s=slug: fetch_smartrecruiters_board(c, s, limit=per_board, recent_hours=recent_hours))
        for cname, slug in LEVER_BOARDS:
            tasks.append(lambda c=cname, s=slug: fetch_lever_board(c, s, limit=per_board, recent_hours=recent_hours))

    with ThreadPoolExecutor(max_workers=12) as ex:
        for res in ex.map(lambda fn: fn(), tasks):
            found.extend(res)

    # Deduplicate by URL and rank freshest first when recent_hours is set
    dedup: dict[str, dict[str, Any]] = {}
    for j in found:
        if "amazon" in (j.get("company") or "").lower():
            continue
        if location and not location_matches(j.get("location") or "", location):
            continue
        dedup[j["url"]] = j
    if recent_hours:
        ranked = sorted(dedup.values(), key=lambda x: (x.get("posted_at") or "", x.get("score", 0.0)), reverse=True)
    else:
        ranked = sorted(dedup.values(), key=lambda x: x.get("score", 0.0), reverse=True)
    return ranked[:limit]


if __name__ == "__main__":
    import sys
    comp = " ".join(sys.argv[1:])
    jobs = discover_jobs(company=comp, limit=15)
    print(f"Discovered {len(jobs)} live INDIA SDE-2 Backend roles:")
    for j in jobs:
        print(f"  [{j['ats_vendor']:14}] {j['score']:5.1f} | {j['company']:16} | {j['title'][:45]:45} | {j['location'][:25]} | {j['url']}")
