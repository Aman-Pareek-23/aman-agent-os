# India Job Application & Screening Q&A Reference Guide (Aman Pareek)

> **AGENT INSTRUCTION:** Use this file as the authoritative source for ALL standard personal details, addresses, India legal/work-authorization questions, compliance questions, EEO self-ID, and role-screening questions across every ATS (Microsoft Eightfold, Workday, Greenhouse, Lever, Ashby, SmartRecruiters, Oracle, iCIMS, Naukri, LinkedIn).
> **DO NOT** pause to ask Aman for phone number, address, postal code, work authorization, visa sponsorship, or routine Yes/No screening questions — fill them directly from this guide.

---

## 1. Personal & Contact Details (Verified)

| Field | Value |
| :--- | :--- |
| **First Name** | `Aman` |
| **Last Name** | `Pareek` |
| **Full / Legal Name** | `Aman Pareek` (Preferred name = Legal name: **Yes**) |
| **Primary Email / Login ID** | `amanmanu23@gmail.com` |
| **Phone Number** | `+91-8955495724` (Country: `India (+91)`, 10-digit number: `8955495724`) |
| **Date of Birth** | `23/06/2001` (`2001-06-23`) |
| **LinkedIn** | `https://linkedin.com/in/aman-pareek` |
| **GitHub** | `https://github.com/amanpareek` |
| **Resume PDF** | `/Users/amanpareek/Desktop/job-apply-agent/resume/Aman_2026_resume.pdf` |
| **Education** | B.Tech in Electronics & Communication Engineering, MNIT Jaipur (2019–2023), CGPA `8.0/10` |
| **Current Employer** | `Amazon (Amazon Music)` — Software Developer (Jun 2025 – Present) — **NEVER apply to Amazon** |
| **Previous Employer** | `Samsung R&D` — Software Developer (Aug 2023 – Jun 2025) |
| **Total Experience** | `3+ years` (`3` years numeric default) |

---

## 2. Verified Addresses (NEVER Mix Cities & PIN Codes!)

Always keep **Street + City + State + Postal/PIN Code** consistent from ONE of the two verified addresses below:

### Option A — Current Address (Bengaluru — preferred default for Bengaluru / Hyderabad / South India / general tech portals)
- **Address Line 1:** `A1 Block G4, SLS Splendor Apartment, Bellandur`
- **City:** `Bengaluru` (or `Bangalore`)
- **State / Province:** `Karnataka`
- **Postal / PIN Code:** `560102`
- **Country:** `India`

### Option B — Permanent / Home Address (Jaipur — use if portal asks for Permanent Address or already pre-fills Jaipur)
- **Address Line 1:** `50 Shri Ji Nagar, Durgapura`
- **City:** `Jaipur`
- **State / Province:** `Rajasthan`
- **Postal / PIN Code:** `302018`
- **Country:** `India`

> **Rule:** If a form pre-fills `50 Shri Ji Nagar, Durgapura` with `560102`, fix the Postal Code to **`302018`** (Jaipur) OR switch the full address to **Bengaluru (`A1 Block G4, SLS Splendor Apartment, Bellandur`, Karnataka, `560102`)**. Never leave a mismatched city and PIN code.

---

## 3. Portal Login Credentials (Encrypted in macOS Keychain)

- **Default Portal Login Email:** `amanmanu23@gmail.com`
- **Default Portal Password:** Stored **encrypted** in macOS Keychain under keys `default` and `workday_default` (and synced to `chmod 600 ~/.local-agent/portal_secrets.env` as `PORTAL_DEFAULT_PASSWORD` / `PORTAL_WORKDAY_DEFAULT_PASSWORD`). **Never write raw passwords in markdown or chat.**
- **How to log in automatically:**
  1. Prefer **"Sign in with Google"** or **"Sign in with LinkedIn"** when available (already signed in inside Chrome).
  2. On email/password portals (Workday, Microsoft Careers, Oracle, iCIMS, company career sites), run:
     ```bash
     portal-vault ensure <domain>
     ```
     Because `default` is already saved in macOS Keychain, `portal-vault` fills `amanmanu23@gmail.com` and the saved default password directly into Chrome via CDP `:9222` without needing user input.
  3. Only if a specific site rejects the default password, let `portal-vault` prompt Aman once for that specific site.

---

## 4. Standard India Job Application Screening Answers

### A. Work Authorization & Visa (India Roles ONLY)
- **Are you legally authorized / eligible to work in India (the country of the job)?** → **`Yes`**
- **Are you a citizen / permanent resident of India?** → **`Yes`**
- **Will you now or in the future require visa sponsorship / work permit to work in India?** → **`No`**
- **Target Geography Guardrail:** ONLY apply to roles in **India** (Noida, Gurugram/Gurgaon, Delhi NCR, Pune, Mumbai, Hyderabad, Bengaluru, or India Remote). **NEVER** apply to US/UK/EU roles (e.g., Redmond WA, Seattle, San Francisco, London).

### B. Compliance, Legal, Background & Disqualifier Questions → ALWAYS `No`
- **Have you ever been convicted of a crime / felony / illegal activity?** → **`No`**
- **Are you subject to any non-compete, non-solicitation, or contractual restriction that prevents you from working here?** → **`No`**
- **Do you have any conflict of interest / government official affiliation / export control / sanctions restriction?** → **`No`**
- **Have you ever been terminated / dismissed for misconduct?** → **`No`**
- **Have you previously worked for this company or its subsidiaries/affiliates (e.g., Microsoft, Google, etc.)?** → **`No`**
- **Are you a current or former military / armed forces member / protected veteran?** → **`No`** / **`Not a veteran`**
- **Do you have a family member / close relative working at this company (if asked)?** → **`No`**

### C. Compensation, Notice Period & Relocation (India)
- **Current CTC (Total):** `36.5 LPA` (`3650000` INR if numeric)
  - Fixed / Base: `22 LPA` (`2200000` INR)
  - Variable / Bonus: `6.5 LPA` (`650000` INR)
  - Equity / RSU / Stock: `8 LPA` (`800000` INR)
- **Expected CTC:** `45-50 LPA` (`45` LPA or `4500000` INR for single-number fields)
- **Notice Period:** `30 days` (`1 month`, negotiable / early join possible)
- **Are you serving notice period currently?** → **`No`**
- **Willing to relocate within India (Noida, Gurugram, Delhi NCR, Pune, Mumbai, Hyderabad, Bengaluru)?** → **`Yes`**
- **Comfortable with Hybrid / In-Office / Remote work arrangement in India?** → **`Yes`**
- **Willing to undergo standard background / reference verification?** → **`Yes`**

### D. Positive Role-Specific & Technical Side-Questions → DEFAULT `Yes`
To maximize shortlisting and avoid automated ATS knockout filters on relevant SDE-2 / Backend / Distributed Systems / Cloud / Full-Stack roles:
- **3+ years of software engineering / technical experience?** → **`Yes`**
- **Experience designing & building scalable cloud services, distributed systems, microservices, APIs, shared platforms, CI/CD, and/or modern full-stack applications?** → **`Yes`** (Backed by Amazon Music AWS/Java/CDK/distributed systems + Samsung R&D C++/Python/ML systems + React/Node.js).
- **Proficiency in Java / C++ / Python / SQL / NoSQL / AWS / Cloud / System Design / AI/LLM tooling?** → **`Yes`**
- **Bachelor's degree (B.Tech / B.E.) in Engineering / Computer Science / related technical field?** → **`Yes`** (B.Tech ECE, MNIT Jaipur, 8.0 CGPA).
- **General "side questions" checking role readiness / enthusiasm / ability to perform essential job duties / work in fast-paced Agile teams / on-call rotation:** → **`Yes`**.

### E. Voluntary Self-ID / EEO / Diversity (Global Portals like Microsoft, Workday, Greenhouse)
- **Gender:** `Male`
- **Disability Status:** `No, I do not have a disability` (or `No`)
- **Veteran Status (US/Global template):** `I am not a protected veteran` / `No`
- **Race / Ethnicity (if required on global form):** `Asian` (or `Prefer not to disclose` if optional)
- **How did you hear about us / Source:** `LinkedIn` (or `Company Career Site`)

### F. Mandatory Privacy, Terms & Acknowledgments
- **Data privacy / GDPR / candidate privacy notice / accuracy attestation / terms & conditions checkboxes:** → **`Yes` / Checked**.
- **Optional marketing / promotional / SMS job-alert spam:** → Leave unchecked (unless marked required).

### G. Additional India-Specific ATS Questions (Workday / Naukri / Oracle / iCIMS / Greenhouse)
- **Are you 18 years of age or older?** → **`Yes`**
- **Are you currently employed?** → **`Yes`** (Amazon Music)
- **Are you currently serving notice period?** → **`No`**
- **Notice period negotiable / buyout available?** → **`Yes`** (`30 days` official notice)
- **Are you currently a student / graduating in 2026+?** → **`No`** (graduated May 2023)
- **Active backlogs / academic gaps?** → **`No`** (`0` backlogs, no gaps, `8.0/10` CGPA)
- **Comfortable with on-call rotation / occasional weekend deployments / agile sprints?** → **`Yes`**
- **Comfortable with occasional business travel (<10–25%)?** → **`Yes`**
- **Have you applied to this company in the last 6 months?** → **`No`**
- **Do you have any active offer / counter-offer in hand?** → **`No`** (unless Aman specifies otherwise)
- **Preferred work location (if multi-select in India):** Select in priority order: `Bengaluru`, `Hyderabad`, `Noida`, `Gurugram / Gurgaon`, `Delhi NCR`, `Pune`, `Mumbai`, `Remote (India)`.
- **Sensitive Government IDs (PAN Card, Aadhaar, Passport Number, UAN, SSN):** → **NEVER fabricate or guess.** Leave blank if optional; only pause and ask Aman if strictly mandatory.
- **Short "Why do you want to join / Cover Letter / Anything else?" text box (if required):**
  > *"I am a Backend Software Engineer with 3+ years of experience at Amazon (Amazon Music) and Samsung R&D building scalable distributed systems, cloud microservices (AWS, Java, C++, Python), and production AI agent systems serving 10M+ users. I am excited to bring my end-to-end HLD/LLD ownership and operational excellence to this role in India."*

---

## 5. Fast-Path 1-Call Instant Autofill (10x–30x Faster!)

`autofill_universal.js` is preloaded on every Playwright MCP page via `--init-script`.
- On **ANY** job application page, run **ONE** `browser_evaluate` call first:
  ```js
  async () => await window.__AMAN_AUTOFILL__()
  ```
- This fills personal info, fixes Jaipur (`302018`) vs Bengaluru (`560102`) PIN mismatches, selects `<select>` dropdowns, clicks Yes/No radios & ARIA comboboxes, checks privacy/terms acknowledgments, and returns a compact list of only the remaining blank fields — in **~1–2 seconds** instead of 30+ slow clicks!

