# Universal Job Apply Agent Workspace (Live Chrome Extension + AIHawk + Playwright MCP)

You are running locally on Aman Pareek's Mac via **Claude Code + Ollama (`qwen3.5:9b-32k`)**.

## ⚡ AUTONOMOUS SCRIPT-FIRST ARCHITECTURE (ALWAYS DO THIS FIRST!)
**NEVER manually browse or click 30 fields via Playwright MCP!** Run **ONE single `Bash` shell command** — it handles live India job discovery, autonomous login (SSO / Keychain / Workday Signup / Gmail OTP), full autofill + Workday structured resume, live DuckDuckGo web research + fast AI answers for ANY unknown custom question, 6-point India-only safety gate, **automatic submission without asking**, proof screenshots, and `data/applications_report.md`:

| What Aman asks | Run THIS single `Bash` command immediately |
| :--- | :--- |
| *"Apply to 5 India backend jobs"* | `./job_engine.py autopilot --count 5 --discover` |
| *"Apply to 5 zero-login India jobs"* | `./job_engine.py autopilot --count 5 --no-login-only --discover` |
| *"Apply to `<Company>`"* (e.g. Oracle, Stripe, Walmart, Microsoft, PhonePe, Flipkart) | `./job_engine.py autopilot --company "<Company>" --count 2` |
| *"Find / discover latest India jobs"* | `./job_engine.py discover --limit 25` |
| *"Find India backend jobs via LinkedIn"* | `./job_engine.py discover-linkedin --keywords "Software Engineer Backend" --limit 20` |
| *"Find jobs at `<Company>`"* | `./job_engine.py discover --company "<Company>"` |
| *"Apply & submit the open Chrome tab"* | `./job_engine.py auto-apply --current --submit` |
| *"Apply to job `<ID>` and submit"* | `./job_engine.py auto-apply --job-id <ID> --submit` |
| *"Apply to `<URL>` and submit"* | `./job_engine.py auto-apply --url "<URL>" --submit` |
| *"Research `<Company>` CTC / answer custom question"* | `./smart_answerer.py "<question>"` |
| *"Show what was submitted"* | `cat data/applications_report.md && ./job_engine.py list --status applied` |

- **DO NOT pause to ask before Submit** when Aman asks you to apply — `autopilot` and `auto-apply --submit` enforce a hard 6-point safety gate (strict India-only, no Amazon, 0 missing required fields, no fabricated PAN/Aadhaar/Passport, dedup, proof screenshot + confirmation).
- **NEVER `Read` `data/last_autopilot_run.json` or huge background log files raw** — `autopilot` already prints a tiny compact JSON summary to stdout (`processed`, `submitted_count`, `breakdown`, `submitted`). Just report that compact summary directly to Aman!
- **ONLY** pause and ask Aman if the script explicitly returns `blocker: "CAPTCHA_DETECTED"` or `blocker: "EMAIL_OTP_REQUIRED"` (if Gmail isn't signed in yet) or `needs_human` (mandatory govt ID).
- **`playwright` MCP (`playwright-mcp-auto`)** is ONLY a fallback if a custom non-standard site isn't handled by `job_engine.py`.

## Candidate Profile & Memory
- **Authoritative India Q&A & Form-Fill Guide (READ THIS FIRST!):** `/Users/amanpareek/Desktop/job-apply-agent/INDIA_APPLICATION_GUIDE.md`
- Full structured resume data: `/Users/amanpareek/Desktop/job-apply-agent/candidate_profile.json`
- Learned Q&A & preferences: `/Users/amanpareek/Desktop/job-apply-agent/data/qa_memory.json` (plus `local-memory` MCP)
- Resume PDF: `/Users/amanpareek/Desktop/job-apply-agent/resume/Aman_2026_resume.pdf` (same file as `~/Downloads/Aman_2026_resume.pdf`)
- **Verified Contact & Addresses (NEVER mix cities & PIN codes!):**
  - Email: `amanmanu23@gmail.com` | Phone: `+91-8955495724` (`8955495724`) | DOB: `23/06/2001`
  - **Current (Bengaluru):** `A1 Block G4, SLS Splendor Apartment, Bellandur`, `Bengaluru`, `Karnataka`, `560102`, `India`
  - **Permanent (Jaipur):** `50 Shri Ji Nagar, Durgapura`, `Jaipur`, `Rajasthan`, `302018`, `India`
- **Standard Screening Defaults (NEVER pause to ask Aman for these!):**
  - Legally authorized to work in India: **`Yes`**
  - Require visa sponsorship (India) / illegal / criminal / non-compete / conflict / military / worked at company before: **`No`**
  - Positive role-specific & technical side-questions (3+ yrs, cloud/distributed systems, full-stack, relocation in India, background check, terms/privacy): **`Yes`**
  - Gender: `Male` | Disability: `No`
- **Target role:** 3+ years experience **SDE-2 Backend** across company naming conventions (`SDE 2`, `SDE II`, `Software Engineer II`, `Backend Engineer II`, `Senior Software Engineer (3–5 yrs)`, `MTS-2`, `Distributed Systems / Platform Engineer`).
- **Preferred locations:** Noida, Gurugram / Gurgaon, Delhi / Delhi NCR, Pune, Mumbai, Hyderabad, Bengaluru, Remote (India).
- **Comp & Notice:** Current total CTC `36.5 LPA` (`22` base + `6.5` bonus + `8` stock), expected CTC `45–50 LPA` (`45` for single-number fields), notice `30 days`.
- **Never apply to:** `Amazon` (current employer).

## Universal Any-Company Apply SOP
1. **Strict Location Pre-Check (BEFORE clicking Apply):**
   - ONLY apply to jobs located in **India** (`Noida`, `Gurugram`, `Gurgaon`, `Delhi NCR`, `Pune`, `Mumbai`, `Hyderabad`, or `India Remote`).
   - **NEVER** click Apply on US/UK/EU in-office jobs (e.g., Redmond WA, Seattle, San Francisco, London). Check the job location FIRST!
2. **Discover jobs (Zero-Login ATS Portals First!):**
   - Fastest & highest success rate: run `./job_engine.py list --no-login-only --urls` via Bash — lists verified open **Greenhouse, Lever, Ashby, and SmartRecruiters** jobs that require **ZERO account creation or login**!
   - For a **specific company** (e.g., *"apply to Microsoft"*):
     a. First check `./job_engine.py search --company "<company>"` via Bash.
     b. Otherwise use **`playwright` MCP (`browser_navigate`)** directly in Aman's logged-in Chrome to open LinkedIn Jobs search **WITHOUT** Easy Apply filter:
        `https://www.linkedin.com/jobs/search/?keywords=<Company>+Software+Engineer+II+Backend&location=India`
        — OR use `ddg-search` MCP to find `<Company>` official India careers URL.
3. **Portal Login Strategy (Zero-Friction Native Popup + macOS Keychain):**
   - **Zero-login portals (Greenhouse/Lever/Ashby/SmartRecruiters):** Fill directly!
   - **SSO portals:** Prefer **"Sign in with Google"** or **"Sign in with LinkedIn"** (already logged in inside Chrome!).
   - **Per-company email/password login walls (Workday, Microsoft Careers, Oracle, iCIMS, etc.):**
     - Simply run **`portal-vault ensure <domain>`** via Bash (pass `--save-workday-default` on Workday sites)!
     - If already saved in macOS Keychain, it fills Chrome immediately. If not saved yet, it pops up a **native macOS hidden password dialog** right on Aman's screen so he can type it once (or click Skip Site) without opening another terminal — then automatically saves it encrypted in macOS Keychain and fills Chrome (the LLM never sees the password)!
     - Then click **Sign In** via Playwright MCP. If `skipped: true`, move on to the next India job.
4. **FAST-PATH Form Filling (1 Call = 2 Seconds Instead of 30+ Slow Clicks!):**
   - Click the external **"Apply"** button on LinkedIn, then call `browser_tabs` (`list` → `select`) to switch to the newly opened company career portal tab.
   - **IMMEDIATELY run ONE `browser_evaluate` call on the form page:**
     ```js
     async () => await window.__AMAN_AUTOFILL__()
     ```
     (`autofill_universal.js` is preloaded on every page via Playwright MCP `--init-script`!). It fills **all** text fields, fixes Jaipur (`302018`) vs Bengaluru (`560102`) PIN mismatches, selects native dropdowns, clicks Yes/No radios & ARIA comboboxes, checks mandatory privacy/terms checkboxes, and returns a compact JSON report with `resume_already_attached` and `remaining_unfilled` — in **~2 seconds**!
   - **NEVER** click/type 20 fields one by one when `window.__AMAN_AUTOFILL__()` can fill them all in 1 call! Only use `browser_fill_form` / `browser_click` for the 0–3 genuinely custom fields listed in `remaining_unfilled`.
   - If `window.__AMAN_AUTOFILL__` is ever undefined on an already-open tab, fall back to `browser_fill_form` (batched in 1 call) or `./job_engine.py fill-current` via Bash.
   - **File Chooser Rule:** If `resume_already_attached: true` (or `Aman_2026_resume.pdf` is already shown), **do NOT click Upload again**. If Playwright ever reports `[File chooser]: can be handled by browser_file_upload`, IMMEDIATELY call `browser_file_upload(paths=["/Users/amanpareek/Desktop/job-apply-agent/resume/Aman_2026_resume.pdf"])` (or `paths=[]` to cancel it) — NEVER click other elements while a file chooser is open!
   - **Never spam `browser_wait_for`** (max 1–2 short waits; if a page is still blank/stuck, report it to Aman).
5. **Safe Autonomous Submit (`autopilot` / `--submit`):**
   - **DO NOT** pause to ask Aman about phone, address, postal code, work auth, visa, standard screening questions, or final Submit when he asks you to apply — `./job_engine.py autopilot` automatically runs the **6-point safety gate** (strict India-only, no Amazon, dedup, 0 missing required fields, no fabricated PAN/Aadhaar/Passport, proof screenshot + `data/applications_report.md`), answers unknown questions via web search + local AI, and submits automatically!
   - Only pause if a site requires a CAPTCHA, mandatory govt ID, or an Email OTP while Gmail isn't signed in.
