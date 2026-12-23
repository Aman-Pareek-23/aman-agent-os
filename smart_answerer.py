#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
Smart Web-Research + Fast Local AI Answerer (`think: false`, ~1.5s/call) + Self-Learning Q&A Memory.

Used by `job_engine.py` whenever an ATS form contains an unknown custom question,
company-specific essay ("Why do you want to join <Company>?"), or when researching
a company's India SDE-2 compensation/products before applying.

Safety:
  - NEVER fabricates sensitive government IDs (PAN, Aadhaar, Passport, SSN, UAN).
  - Always adheres to Aman's INDIA_APPLICATION_GUIDE.md rules:
      * Authorized to work in India = Yes
      * Visa sponsorship / illegal / non-compete / conflict / worked-before / military = No
      * Positive role/technical/cloud/experience side-questions = Yes
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.request
from pathlib import Path
from typing import Any

import httpx

WORKSPACE = Path(__file__).resolve().parent
DATA_DIR = WORKSPACE / "data"
PROFILE_PATH = WORKSPACE / "candidate_profile.json"
QA_MEMORY_PATH = DATA_DIR / "qa_memory.json"
COMPANY_CACHE_PATH = DATA_DIR / "company_research.json"

OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"
OLLAMA_MODEL = "qwen3.5:9b-32k"

SENSITIVE_ID_RE = re.compile(
    r"\b(pan\s*(card|number|no)|aadhaar|aadhar|passport\s*(number|no)|ssn|social\s*security|national\s*id|tax\s*id|uan\s*number|driving\s*licen[cs]e)\b",
    re.I,
)

# Curated Tier-1 / High-Comp India Backend Employers (pays >= 40-50+ LPA for SDE-2)
TIER1_INDIA_COMPANIES: dict[str, dict[str, Any]] = {
    "microsoft": {"tier": 1, "est_sde2_lpa": "45-65", "ats": "eightfold"},
    "google": {"tier": 1, "est_sde2_lpa": "55-80", "ats": "google"},
    "walmart": {"tier": 1, "est_sde2_lpa": "40-55", "ats": "workday"},
    "oracle": {"tier": 1, "est_sde2_lpa": "38-55", "ats": "oracle_hcm"},
    "atlassian": {"tier": 1, "est_sde2_lpa": "55-75", "ats": "lever"},
    "stripe": {"tier": 1, "est_sde2_lpa": "70-100", "ats": "greenhouse", "slug": "stripe"},
    "uber": {"tier": 1, "est_sde2_lpa": "55-75", "ats": "custom"},
    "doordash": {"tier": 1, "est_sde2_lpa": "55-75", "ats": "greenhouse", "slug": "doordashindia"},
    "phonepe": {"tier": 1, "est_sde2_lpa": "45-60", "ats": "greenhouse", "slug": "phonepe"},
    "flipkart": {"tier": 1, "est_sde2_lpa": "45-60", "ats": "custom"},
    "swiggy": {"tier": 1, "est_sde2_lpa": "42-58", "ats": "custom"},
    "razorpay": {"tier": 1, "est_sde2_lpa": "42-58", "ats": "greenhouse", "slug": "razorpaysoftwareprivatelimited"},
    "cred": {"tier": 1, "est_sde2_lpa": "45-65", "ats": "lever", "slug": "cred"},
    "crowdstrike": {"tier": 1, "est_sde2_lpa": "42-58", "ats": "workday"},
    "databricks": {"tier": 1, "est_sde2_lpa": "60-90", "ats": "greenhouse", "slug": "databricks"},
    "rubrik": {"tier": 1, "est_sde2_lpa": "55-80", "ats": "greenhouse", "slug": "rubrik"},
    "confluent": {"tier": 1, "est_sde2_lpa": "50-70", "ats": "ashby", "slug": "confluent"},
    "snowflake": {"tier": 1, "est_sde2_lpa": "55-80", "ats": "ashby", "slug": "snowflake"},
    "adobe": {"tier": 1, "est_sde2_lpa": "42-58", "ats": "workday"},
    "salesforce": {"tier": 1, "est_sde2_lpa": "45-65", "ats": "workday"},
    "nvidia": {"tier": 1, "est_sde2_lpa": "50-75", "ats": "workday"},
    "paypal": {"tier": 1, "est_sde2_lpa": "40-55", "ats": "workday"},
    "intuit": {"tier": 1, "est_sde2_lpa": "45-60", "ats": "custom"},
    "linkedin": {"tier": 1, "est_sde2_lpa": "55-75", "ats": "smartrecruiters"},
    "servicenow": {"tier": 1, "est_sde2_lpa": "42-58", "ats": "smartrecruiters", "slug": "ServiceNow"},
    "rippling": {"tier": 1, "est_sde2_lpa": "55-80", "ats": "ats"},
    "coinbase": {"tier": 1, "est_sde2_lpa": "55-80", "ats": "greenhouse", "slug": "coinbase"},
    "postman": {"tier": 1, "est_sde2_lpa": "42-58", "ats": "greenhouse", "slug": "postman"},
    "browserstack": {"tier": 1, "est_sde2_lpa": "40-55", "ats": "greenhouse", "slug": "browserstack"},
    "goldman sachs": {"tier": 1, "est_sde2_lpa": "42-58", "ats": "custom"},
    "jpmorgan": {"tier": 1, "est_sde2_lpa": "38-52", "ats": "oracle_hcm"},
    "zepto": {"tier": 1, "est_sde2_lpa": "45-65", "ats": "custom"},
    "zomato": {"tier": 1, "est_sde2_lpa": "42-58", "ats": "custom"},
    "groww": {"tier": 1, "est_sde2_lpa": "42-58", "ats": "custom"},
    "meesho": {"tier": 1, "est_sde2_lpa": "42-58", "ats": "lever", "slug": "meesho"},
    "cloudflare": {"tier": 1, "est_sde2_lpa": "45-65", "ats": "greenhouse", "slug": "cloudflare"},
    "gitlab": {"tier": 1, "est_sde2_lpa": "45-65", "ats": "greenhouse", "slug": "gitlab"},
    "airtable": {"tier": 1, "est_sde2_lpa": "50-70", "ats": "greenhouse", "slug": "airtable"},
    "de shaw": {"tier": 1, "est_sde2_lpa": "55-75", "ats": "custom"},
    "arcesium": {"tier": 1, "est_sde2_lpa": "50-70", "ats": "custom"},
    "visa": {"tier": 1, "est_sde2_lpa": "38-52", "ats": "smartrecruiters", "slug": "Visa"},
    "factset": {"tier": 2, "est_sde2_lpa": "32-45", "ats": "workday"},
    "connectwise": {"tier": 2, "est_sde2_lpa": "30-42", "ats": "greenhouse", "slug": "connectwise"},
    "entain": {"tier": 2, "est_sde2_lpa": "32-45", "ats": "smartrecruiters", "slug": "Entain"},
    "certa": {"tier": 2, "est_sde2_lpa": "35-48", "ats": "ashby", "slug": "certa"},
}


def web_search(query: str, max_results: int = 4) -> list[dict[str, str]]:
    """Fast free web search via DuckDuckGo HTML endpoint (<1.5s, zero API key)."""
    try:
        r = httpx.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            },
            timeout=10.0,
            follow_redirects=True,
        )
        if r.status_code != 200:
            return []
        titles = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', r.text, re.S)
        snips = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', r.text, re.S)
        out = []
        for idx, (href, raw_t) in enumerate(titles[:max_results]):
            # Unwrap DDG redirect url if present
            m_u = re.search(r"uddg=([^&]+)", href)
            url = urllib.request.unquote(m_u.group(1)) if m_u else href
            title = html.unescape(re.sub(r"<[^>]+>", "", raw_t)).strip()
            snippet = html.unescape(re.sub(r"<[^>]+>", "", snips[idx])).strip() if idx < len(snips) else ""
            out.append({"title": title, "url": url, "snippet": snippet})
        return out
    except Exception:
        return []


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def research_company(company: str) -> dict[str, Any]:
    """Lookup cached or live web-researched company summary & India SDE-2 CTC estimate."""
    clean = re.sub(r"/.*$", "", (company or "").strip()).lower()
    if not clean:
        return {"company": "", "tier": 2, "summary": "", "est_sde2_lpa": ""}

    cache = _load_json(COMPANY_CACHE_PATH)
    if clean in cache and (time.time() - cache[clean].get("ts", 0)) < 7 * 86400:
        return cache[clean]

    base = {}
    for k, v in TIER1_INDIA_COMPANIES.items():
        if k in clean or clean in k:
            base = dict(v)
            break

    # Live web search for products/engineering + India SDE-2 salary
    prod_res = web_search(f"{clean} software engineering products tech stack India", max_results=3)
    ctc_res = web_search(f"{clean} India SDE 2 Software Engineer II salary LPA", max_results=2)
    prod_summary = " | ".join(r["snippet"][:180] for r in prod_res if r.get("snippet"))[:500]
    ctc_summary = " | ".join(r["snippet"][:160] for r in ctc_res if r.get("snippet"))[:350]

    info = {
        "company": clean,
        "tier": base.get("tier", 2),
        "est_sde2_lpa": base.get("est_sde2_lpa", ""),
        "products_summary": prod_summary,
        "ctc_snippets": ctc_summary,
        "ts": int(time.time()),
    }
    cache[clean] = info
    _save_json(COMPANY_CACHE_PATH, cache)
    return info


def _ollama_fast_json(system_prompt: str, user_prompt: str, max_tokens: int = 180) -> dict[str, Any]:
    """Call local Ollama qwen3.5:9b-32k with think=false (~1.5-4s) and parse JSON."""
    payload = {
        "model": OLLAMA_MODEL,
        "think": False,
        "stream": False,
        "keep_alive": "10m",
        "options": {"temperature": 0.15, "num_predict": max_tokens, "num_ctx": 4096},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        OLLAMA_CHAT_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw = (data.get("message", {}).get("content") or "").strip()
    # Extract JSON object even if wrapped in code fences
    m = re.search(r"\{.*\}", raw, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return {"answer": raw.strip('" ')}


def _norm_q_key(q: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (q or "").lower()).strip("_")
    return s[:90]


def answer_unknown_question(
    question: str,
    company: str = "",
    job_title: str = "Software Engineer II",
    options: list[str] | None = None,
    field_type: str = "text",
) -> dict[str, Any]:
    """
    Answer any unknown ATS question using:
      1. Sensitive-ID guardrail (never fabricate PAN/Aadhaar/Passport/SSN)
      2. Cached qa_memory.json
      3. Live DuckDuckGo web research (for company/role/topic questions)
      4. Fast local Ollama (think=false, ~1.5s) grounded in Aman's profile & India ATS rules
      5. Auto-save reusable non-company-specific answers to qa_memory.json
    """
    q_clean = re.sub(r"\s+", " ", (question or "").strip())
    if not q_clean:
        return {"ok": False, "answer": "", "source": "empty"}

    if SENSITIVE_ID_RE.search(q_clean):
        return {"ok": False, "skip_sensitive": True, "answer": "", "source": "sensitive_guard"}

    qa_mem = _load_json(QA_MEMORY_PATH)
    q_key = _norm_q_key(q_clean)
    is_company_specific = bool(company) and (
        company.lower() in q_clean.lower()
        or any(k in q_clean.lower() for k in ("why do you want", "why us", "why this", "our product", "our mission", "about us", "interest in"))
    )

    if not is_company_specific and q_key in qa_mem and not options:
        return {"ok": True, "answer": str(qa_mem[q_key]), "source": "qa_memory"}

    # Web search for company context or unfamiliar technical/regulatory terms
    web_ctx = ""
    if is_company_specific and company:
        comp_info = research_company(company)
        web_ctx = f"Company web info ({company}): {comp_info.get('products_summary', '')} | Salary info: {comp_info.get('ctc_snippets', '')}"
    elif len(q_clean) > 25 and any(k in q_clean.lower() for k in ("what is", "how would", "describe", "experience with", "familiar with", "salary", "ctc", "notice")):
        sr = web_search(f"{company} {q_clean[:80]} India software engineer".strip(), max_results=2)
        if sr:
            web_ctx = "Web context: " + " | ".join(r["snippet"][:160] for r in sr if r.get("snippet"))

    profile = _load_json(PROFILE_PATH)
    p = profile.get("personal", {})
    comp = profile.get("job_preferences", {}).get("compensation", {})

    candidate_brief = (
        f"Candidate: {p.get('full_name', 'Aman Pareek')}, B.Tech ECE MNIT Jaipur (2023, 8.0 CGPA), 3+ yrs Backend SDE.\n"
        f"Current: Software Developer at Amazon (Amazon Music, Jun 2025-Present, Bengaluru): HLD/LLD across 6+ teams, Sonar production AI agent system (13 LLM agents + MCP), 10M+ user India email infra, AWS CDK/AppConfig/Lambda/DynamoDB/Apple Pay.\n"
        f"Previous: Software Developer at Samsung R&D (Aug 2023-Jun 2025, Bengaluru): SpanLite Galaxy AI S25 (92% F1), Python/Jenkins automation (-90% effort), C++ VTune optimization (-25% latency).\n"
        f"Skills: Java, C++, Python, Spring Boot, AWS, Distributed Systems, Microservices, Kafka, Redis, SQL, Docker, React, Node.js, LLM Agents.\n"
        f"Addresses: Bengaluru (A1 Block G4, SLS Splendor Apartment, Bellandur, Karnataka 560102) | Jaipur (50 Shri Ji Nagar, Durgapura, Rajasthan 302018).\n"
        f"Comp & Notice: Current CTC {comp.get('current_total_ctc_lpa', 36.5)} LPA (22 base + 6.5 bonus + 8 stock), Expected CTC 45-50 LPA (45 numeric default), Notice 30 days, DOB 23/06/2001.\n"
        f"Hard Rules: Authorized to work in India = Yes. Visa sponsorship / illegal / criminal / non-compete / conflict / military / worked-at-company-before = No. "
        f"Positive role/technical/cloud/experience/relocation side-questions = Yes (maximize selection!). Gender = Male, Nationality = Indian."
    )

    if options:
        clean_opts = [o.strip() for o in options if o and o.strip() and o.strip().lower() not in ("select", "select one", "select...", "choose...", "--")]
        sys_prompt = (
            "You are filling an Indian job application form for Aman Pareek. "
            "You MUST choose ONE EXACT option from the provided `options` list. "
            'Return ONLY valid JSON: {"answer": "<exact option from list>"}'
        )
        usr_prompt = (
            f"{candidate_brief}\n\n"
            f"Company: {company or 'Unknown'} | Role: {job_title}\n"
            f"{web_ctx}\n"
            f"Question: {q_clean}\n"
            f"Options: {json.dumps(clean_opts[:30])}\n"
            "Pick the best exact option."
        )
    else:
        sys_prompt = (
            "You are filling an Indian job application form for Aman Pareek. "
            "Provide a direct, truthful, concise value matching the field type "
            "(number only if numeric/CTC/years, 1-2 crisp tailored sentences if open-ended essay). "
            'Return ONLY valid JSON: {"answer": "<value>", "reusable": true|false}'
        )
        usr_prompt = (
            f"{candidate_brief}\n\n"
            f"Company: {company or 'Unknown'} | Role: {job_title} | Field type: {field_type}\n"
            f"{web_ctx}\n"
            f"Question: {q_clean}"
        )

    try:
        res = _ollama_fast_json(sys_prompt, usr_prompt, max_tokens=160)
        ans = str(res.get("answer") or "").strip()
        if options and ans:
            # Snap to exact option if case differs
            clean_opts = [o.strip() for o in options if o and o.strip()]
            exact = next((o for o in clean_opts if o.lower() == ans.lower()), None)
            if not exact:
                exact = next((o for o in clean_opts if ans.lower() in o.lower() or o.lower() in ans.lower()), None)
            if exact:
                ans = exact
        if ans and not is_company_specific and not options and res.get("reusable", False):
            qa_mem[q_key] = ans
            _save_json(QA_MEMORY_PATH, qa_mem)
        return {"ok": bool(ans), "answer": ans, "source": "ollama_web" if web_ctx else "ollama"}
    except Exception as e:
        return {"ok": False, "answer": "", "error": str(e)[:120], "source": "error"}


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "Why do you want to join Stripe India?"
    print(json.dumps(answer_unknown_question(q, company="Stripe", job_title="Backend Engineer II"), indent=2))
