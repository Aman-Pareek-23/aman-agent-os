/**
 * Universal Deterministic India Job-Application Autofiller (Aman Pareek)
 *
 * Preloaded into every Playwright MCP page via `--init-script` and also invoked
 * directly by `job_engine.py fill-current` / `job_engine.py apply`.
 *
 * Replaces 30+ slow LLM browser_click / browser_type round trips (~60+ mins)
 * with ONE deterministic 1-2 second execution inside the page.
 *
 * Safety:
 *  - NEVER clicks Submit / Send Application.
 *  - NEVER fabricates govt IDs (PAN, Aadhaar, Passport, SSN).
 *  - Flags non-India job locations (US/UK/EU) as a warning.
 *  - Fixes Jaipur (302018) vs Bengaluru (560102) address/PIN mismatches automatically.
 */
(function () {
  if (typeof window === "undefined") return;

  const PROFILE = {
    first_name: "Aman",
    last_name: "Pareek",
    full_name: "Aman Pareek",
    preferred_name: "Aman",
    email: "amanmanu23@gmail.com",
    phone_full: "+91-8955495724",
    phone_10: "8955495724",
    country_code: "+91",
    dob_dmy: "23/06/2001",
    dob_iso: "2001-06-23",
    linkedin: "https://www.linkedin.com/in/aman-pareek",
    github: "https://github.com/amanpareek",
    website: "https://github.com/amanpareek",
    company: "Amazon (Amazon Music)",
    title: "Software Developer",
    school: "Malaviya National Institute of Technology (MNIT), Jaipur",
    degree: "Bachelor of Technology (B.Tech)",
    major: "Electronics and Communication Engineering",
    gpa: "8.0",
    grad_year: "2023",
    exp_years: "3",
    current_ctc_lpa: "36.5",
    current_ctc_inr: "3650000",
    current_base_lpa: "22",
    expected_ctc_lpa: "45",
    expected_ctc_inr: "4500000",
    notice_days: "30",
    notice_text: "30 days",
    gender: "Male",
    race: "Asian",
    source: "LinkedIn",
    bengaluru: {
      street: "A1 Block G4, SLS Splendor Apartment, Bellandur",
      city: "Bengaluru",
      state: "Karnataka",
      postal: "560102",
      country: "India",
    },
    jaipur: {
      street: "50 Shri Ji Nagar, Durgapura",
      city: "Jaipur",
      state: "Rajasthan",
      postal: "302018",
      country: "India",
    },
  };

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function norm(s) {
    return String(s || "")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();
  }

  function isVisible(el, allowZeroOpacity = false) {
    if (!el || el.disabled) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === "none" || style.visibility === "hidden") {
      return false;
    }
    if (!allowZeroOpacity && parseFloat(style.opacity) === 0) {
      return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

  function collectAll(root, selector, out = []) {
    try {
      for (const el of root.querySelectorAll(selector)) out.push(el);
      for (const el of root.querySelectorAll("*")) {
        if (el.shadowRoot) collectAll(el.shadowRoot, selector, out);
      }
    } catch (_) {}
    return out;
  }

  function getFieldLabel(el) {
    const parts = [];
    try {
      if (el.labels && el.labels.length) {
        for (const lb of el.labels) parts.push(lb.innerText || lb.textContent || "");
      }
    } catch (_) {}
    const rootNode = el.getRootNode ? el.getRootNode() : document;
    const getByIdInRoot = (id) => (rootNode.getElementById ? rootNode.getElementById(id) : null) || document.getElementById(id);
    const parentOrHost = (node) => (node ? node.parentElement || (node.getRootNode && node.getRootNode().host) || null : null);

    const ariaLab = el.getAttribute("aria-label");
    if (ariaLab) parts.push(ariaLab);
    const labelledBy = el.getAttribute("aria-labelledby");
    if (labelledBy) {
      for (const id of labelledBy.split(/\s+/)) {
        const ref = getByIdInRoot(id);
        if (ref) parts.push(ref.innerText || ref.textContent || "");
      }
    }
    const describedBy = el.getAttribute("aria-describedby");
    if (describedBy) {
      for (const id of describedBy.split(/\s+/)) {
        const ref = getByIdInRoot(id);
        if (ref) parts.push(ref.innerText || ref.textContent || "");
      }
    }
    if (el.placeholder) parts.push(el.placeholder);

    // Always inspect ancestor question/label container (piercing Shadow DOM host boundaries too, e.g. SmartRecruiters <spl-select> / <oc-screening-question>!)
    if (norm(parts.join(" ")).length < 10) {
      const wdField = el.closest && el.closest("[data-automation-id='formField'], fieldset, [role='group']");
      if (wdField) {
        const wdLabel = wdField.querySelector("label, legend, [data-automation-id='richText'], p");
        if (wdLabel && !wdLabel.contains(el) && (wdLabel.innerText || "").trim().length >= 3) {
          parts.push(wdLabel.innerText || wdLabel.textContent || "");
        }
      }
    }
    if (norm(parts.join(" ")).length < 8) {
      let cur = parentOrHost(el);
      for (let depth = 0; depth < 8 && cur; depth++, cur = parentOrHost(cur)) {
        // Web Components (SmartRecruiters spl-input / spl-select / oc-screening-question) often store label on host attribute or light-DOM sibling/header
        const hostLab = cur.getAttribute && (cur.getAttribute("label") || cur.getAttribute("aria-label"));
        if (hostLab && hostLab.trim().length >= 3 && hostLab.trim() !== "*") {
          parts.push(hostLab.trim());
          if (hostLab.trim().length >= 8) break;
        }
        const q = cur.querySelector && cur.querySelector("legend, label, h3, h4, p[class*='label'], div[class*='label'], span[class*='label'], [class*='question'], [data-automation-id*='label'], [data-test*='question']");
        const qTxt = q ? (q.innerText || q.textContent || "").trim() : "";
        if (q && !q.contains(el) && qTxt.length >= 3 && qTxt !== "*") {
          parts.push(qTxt);
          break;
        }
        const prev = cur.previousElementSibling;
        const pTxt = prev ? (prev.innerText || prev.textContent || "").trim() : "";
        if (prev && pTxt.length >= 3 && pTxt.length < 260) {
          parts.push(pTxt);
          break;
        }
      }
    }

    if (el.name) parts.push(el.name);
    if (el.id) parts.push(el.id);
    if (el.getAttribute("data-test-id")) parts.push(el.getAttribute("data-test-id"));
    return norm(parts.join(" "));
  }

  function getGroupQuestionText(container) {
    if (!container) return "";
    const parts = [];
    const aria = container.getAttribute && container.getAttribute("aria-label");
    if (aria) parts.push(aria);
    const lby = container.getAttribute && container.getAttribute("aria-labelledby");
    if (lby) {
      for (const id of lby.split(/\s+/)) {
        const ref = document.getElementById(id);
        if (ref) parts.push(ref.innerText || ref.textContent || "");
      }
    }
    const legend = container.querySelector && container.querySelector("legend, h2, h3, h4, p, [class*='question'], [class*='label'], [class*='title']");
    if (legend) parts.push(legend.innerText || legend.textContent || "");

    // Fallback: clone text excluding radio/option labels
    if (norm(parts.join(" ")).length < 8 && container.parentElement) {
      let cur = container;
      for (let d = 0; d < 3 && cur; d++, cur = cur.parentElement) {
        const prev = cur.previousElementSibling;
        if (prev && (prev.innerText || "").trim().length > 4) {
          parts.push(prev.innerText);
          break;
        }
      }
    }
    return norm(parts.join(" "));
  }

  function setNativeValue(el, val) {
    const proto =
      el.tagName === "TEXTAREA"
        ? HTMLTextAreaElement.prototype
        : el.tagName === "SELECT"
        ? HTMLSelectElement.prototype
        : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, val);
    else el.value = val;
    el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
    el.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true, composed: true }));
  }

  /**
   * Decide Yes / No / specific value for a screening or demographic question.
   * Returns { kind: "yes" | "no" | "value" | "sensitive" | "unknown", value?: string, alts?: string[] }
   */
  function classifyQuestion(rawLabel) {
    const q = norm(rawLabel);
    if (!q) return { kind: "unknown" };

    // 0. NEVER fabricate sensitive government IDs
    if (/\b(pan\s*(card|number)|aadhaar|aadhar|passport\s*(number|no)|ssn|social\s*security|national\s*id|tax\s*id|uan\s*number)\b/.test(q)) {
      return { kind: "sensitive" };
    }

    // 1. Specific categorical / demographic / dropdown values
    if (/\bgender\b|\bsex\b|what\s+do\s+you\s+identify\s+as/.test(q) && !/transgender/.test(q)) {
      return { kind: "value", value: "Male", alts: ["Man", "M", "He/Him", "Decline to self-identify", "Prefer not to say"] };
    }
    if (/\bpronoun/.test(q)) {
      return { kind: "value", value: "He/Him", alts: ["He / Him", "He"] };
    }
    if (/\brace\b|\bethnicity\b/.test(q)) {
      return { kind: "value", value: "Asian", alts: ["Asian (Not Hispanic or Latino)", "South Asian", "Indian", "Prefer not to say", "Decline", "I don't wish to answer"] };
    }
    if (/how\s+many\s+years\s+of\s+(work\s+|relevant\s+|professional\s+)?experience/.test(q)) {
      return { kind: "value", value: "3", alts: ["3-5", "2-5", "3 - 5", "2 - 5", "3+", "2+", "3 years", "3-4"] };
    }
    if (/current\s*career\s*stage|career\s*level/.test(q)) {
      return { kind: "value", value: "Mid", alts: ["Mid-Level", "Mid Level", "Individual Contributor", "Experienced", "3-5 years", "Associate"] };
    }
    if (/current\s*industry/.test(q)) {
      return { kind: "value", value: "Technology", alts: ["Software", "Internet", "Information Technology", "Computer Software", "E-Commerce", "Other"] };
    }
    if (/how\s+you\s+use\s+ai\s+tools|use\s+ai\s+tools\s+to/.test(q)) {
      return { kind: "value", value: "Daily", alts: ["Regularly", "Frequently", "Every day", "Weekly", "Actively", "Coding", "Work", "Yes"] };
    }
    if (/confirm\s*receipt\s*of.*(privacy|notice|policy)|acknowledge\s*receipt\s*of/.test(q)) {
      return { kind: "value", value: "I confirm", alts: ["Confirm", "I acknowledge", "Acknowledge", "Yes", "I agree", "Agree", "I have read"] };
    }
    if (/current\s*designation/.test(q)) {
      return { kind: "value", value: "Software Engineer", alts: ["Software Developer", "SDE", "Engineer", "Individual Contributor", "Other"] };
    }
    if (/hispanic|latino/.test(q)) {
      return { kind: "no", value: "No", alts: ["Not Hispanic or Latino", "No"] };
    }
    if (/how\s+did\s+you\s+hear|where\s+did\s+you\s+hear|job\s*source|referral\s*source|application\s*source/.test(q)) {
      return { kind: "value", value: "LinkedIn", alts: ["Job Board", "Company Website", "Career Site", "Online Job Board", "Other"] };
    }
    if (/countryregion|country.?region/.test(q)) {
      return { kind: "value", value: "Karnataka", alts: ["Karnataka", "Rajasthan"] };
    }
    if (/phone.?type|device.?type/.test(q)) {
      return { kind: "value", value: "Mobile", alts: ["Mobile", "Cell"] };
    }
    if (/country.?phone.?code|phone.?code/.test(q)) {
      return { kind: "value", value: "India (+91)", alts: ["India (+91)", "+91", "India"] };
    }
    if (/country|region/.test(q) && !/authorized|eligible|work\s+in|visa|sponsor|citizen|phone|code/.test(q)) {
      return { kind: "value", value: "India", alts: ["IN", "Republic of India"] };
    }
    if (/highest\s*(level\s*of\s*)?(education|degree|qualification)|education\s*level|\bdegree\b/.test(q)) {
      return { kind: "value", value: "Bachelor", alts: ["Bachelor's Degree", "Bachelor of Technology", "B.Tech", "B.E.", "Undergraduate", "College/University"] };
    }
    if (/which\s+location\s+are\s+you\s+applying\s+for|opportunitylocationid|preferred\s*location|work\s+location|job\s+location|position\s+location|office\s+location|duty\s+location/.test(q)) {
      return { kind: "value", value: "Bengaluru", alts: ["Bangalore", "Hyderabad", "Pune", "Mumbai", "Noida", "Gurugram", "India", "Remote"] };
    }
    if (/\binstitution\b|school\s*name|\bschool\b|university\s*name|college\s*name/.test(q) && !/location/.test(q)) {
      return { kind: "value", value: "Malaviya National Institute of Technology", alts: ["Malaviya National Institute of Technology Jaipur", "MNIT Jaipur", "MNIT", "Other"] };
    }
    if (/\bdiscipline\b|field\s*of\s*study|\bmajor\b/.test(q)) {
      return { kind: "value", value: "Electronics", alts: ["Electrical and Electronics Engineering", "Electronics and Communication Engineering", "Electrical Engineering", "Computer Science", "Engineering", "Other"] };
    }
    if (/school\s*location/.test(q)) {
      return { kind: "value", value: "Jaipur", alts: ["Jaipur, Rajasthan, India"] };
    }
    if (/\bcity\b/.test(q) && !/university|school|preferred|relocat|citizenship/.test(q)) {
      return { kind: "value", value: "Bengaluru", alts: ["Bengaluru, Karnataka, India", "Bangalore"] };
    }
    if (/\bnationality\b|\bcitizenship\b/.test(q)) {
      return { kind: "value", value: "India", alts: ["Indian", "India", "IN"] };
    }
    if (/indian\s*citizen|oci\s*holder/.test(q)) {
      return { kind: "value", value: "Indian Citizen", alts: ["Indian Citizen", "Yes", "Citizen"] };
    }
    if (/age\s*category|age\s*group|how\s*old|18\s*or\s*older|at\s*least\s*18/.test(q)) {
      return { kind: "value", value: "18 or older", alts: ["18+", "18 years or older", "Over 18", "21 or older", "21+", "25", "18 -", "Yes"] };
    }
    if (/associate\s*status|affiliation|employment\s*status.*with|relationship\s*with\s*(walmart|company)/.test(q)) {
      return { kind: "value", value: "Never worked", alts: ["I have never worked", "Never", "External", "Not an associate", "No", "None"] };
    }
    if (/mobile\s*text\s*message|sms\s*updates|opt-?in/.test(q)) {
      return { kind: "value", value: "Opt-In", alts: ["Opt In", "Yes", "Opt-Out", "Opt Out", "No"] };
    }
    if (/notice\s*period|how\s+soon\s+can\s+you|availability\s+to\s+start|earliest\s+start|timeline\s+for\s+beginning/.test(q) && !/serving\s+notice|currently\s+on\s+notice/.test(q)) {
      return { kind: "value", value: "30 days", alts: ["1 month", "30", "15-30 days", "Within 30 days", "Less than 30 days"] };
    }

    // 2. STRICT "NO" RULES (checked BEFORE "Yes" rules so disqualifiers never flip!)
    const NO_PATTERNS = [
      // Visa & Sponsorship
      /visa\s*sponsor|require.*sponsor|need.*sponsor|sponsorship|work\s*permit|h-?1b|f-?1|opt\b|cpt\b|immigration\s*(support|sponsor)/,
      // Criminal / Illegal / Legal disqualifiers
      /criminal|convict|felony|misdemeanor|illegal|arrest|offense|offence|pending\s*charges|debar|sanction|embargo|export\s*control|restricted\s*part/,
      // Non-compete / Conflict / Misconduct / Contractual restrictions
      /non-?compete|non-?solicit|non-?disclosure|restrictive\s*covenant|post-?employment|contractual.*restriction|other\s*restrictions.*prevent|agreement.*prevent|conflict\s*of\s*interest|terminated|dismissed|fired|misconduct|disciplinary/,
      // Government official / Public sector
      /government\s*(official|employee|entity|agency)|employed\s*by\s*(the\s*)?government|civilian\s*employee|official\s*of\s*any\s*government|public\s*official|politically\s*exposed|state-?owned/,
      // Military / Veteran
      /military|armed\s*forces|veteran|protected\s*veteran|active\s*duty|national\s*guard|reserve\s*component/,
      // Disability
      /disabilit|pwd\b|person\s+with\s+disabilit|differently\s+abled/,
      // Previous employment / subsidiary / relatives / partner / customer / referral
      /ex-?(oracle|microsoft|google|meta|walmart|uber|stripe|adobe|cisco|nvidia|rubrik|databricks|coinbase)|currently\s+or\s+have\s+you\s+(ever|previously)\s+(been\s+employed|worked)\s+(for|by|at|with)|ever\s+been\s+employed\s+by|previously\s+worked\s+(for|at|with)|referred\s+to\s+this\s+position|worked\s*(for|with|at)\s*(us|this\s*company|microsoft|google|meta|uber|atlassian|stripe|oracle|adobe|flipkart|intuit|salesforce|cisco|nvidia|paypal|walmart|doordash|crowdstrike|rubrik|databricks|coinbase)|previously\s*employed|former\s*employee|employed\s*by.*(subsidiar|partner|customer)|subsidiar|affiliate|worked.*before|interned.*before|applied.*past\s*6\s*months|relative|family\s*member|close\s*personal\s*relationship|current\s*user\s*of.*suite|used\s*in\s*the\s*past\s*12\s*months/,
      // Current status checks where Aman is No
      /currently\s*serving\s*notice|currently\s*on\s*notice|currently\s*unemployed|currently\s*enrolled|full-?time\s*student|graduating\s*in\s*202[6-9]|need\s*accommodation/,
      // Require work outside India
      /authorized\s*to\s*work\s*in\s*(the\s*)?(united\s*states|us\b|usa\b|uk\b|united\s*kingdom|canada|europe|germany|australia)/,
    ];
    for (const rx of NO_PATTERNS) {
      if (rx.test(q)) {
        return { kind: "no", value: "No", alts: ["No, I do not", "I am not", "Not a veteran", "Not applicable", "None", "False"] };
      }
    }

    // 3. STRICT "YES" RULES (Work auth India + Legal name + Relocation + Positive Tech/Role Side Questions)
    const YES_PATTERNS = [
      // Legal work authorization (India or generic country of role)
      /legally\s*(authorized|eligible|permitted|entitled)|authorized\s*to\s*work|eligible\s*to\s*work|right\s*to\s*work|permitted\s*to\s*work|citizen.*india|indian\s*citizen|oci\s*holder|resident.*india|reside\s*in\s*india|located\s*in\s*india|based\s*in\s*india/,
      // Legal name / minimum qualifications / age / consent / terms / privacy / AI notice
      /legal\s*name.*(same|match)|preferred\s*name.*same|meet\s*all\s*minimum\s*qualifications|minimum\s*qualifications|18\s*years|legal\s*age|at\s*least\s*18|background\s*(check|verification|screen)|reference\s*check|drug\s*screen|privacy|terms|acknowledge|certify|confirm\s*receipt|confirm|agree|consent\s*to\s*process|understand\s*that.*ai\s*tools/,
      // Relocation / work mode / flexibility
      /willing\s*to\s*relocate|open\s*to\s*relocat|relocat|commute|hybrid|on-?site|in-?office|remote|flexible|on-?call|travel|essential\s*(job\s*)?duties|full-?time/,
      // Education & Experience & Technical / Role side-questions (maximize selection!)
      /bachelor|b\.?\s*tech|b\.?\s*e\.?|engineering\s*degree|computer\s*science|university\s*degree/,
      /years?\s*(of)?\s*(professional|technical|software|backend|development|engineering|industry|relevant|hands-?on)?\s*experience|3\+\s*years|2\+\s*years|1\+\s*years|at\s*least\s*[1-4]\s*years/,
      /do\s+you\s+have\s+(working\s+knowledge|experience|proficiency|knowledge|skills|hands-?on)|have\s+you\s+(designed|built|worked|developed|deployed|led|owned|managed)|are\s+you\s+(proficient|experienced|comfortable|familiar)/,
      /cloud|aws|azure|gcp|distributed|scalable|microservice|backend|full-?stack|platform|system\s*design|api|java|python|c\+\+|sql|nosql|database|kafka|redis|docker|kubernetes|ci\/cd|agile|llm|ai\s*agent/,
    ];
    for (const rx of YES_PATTERNS) {
      if (rx.test(q)) {
        return { kind: "yes", value: "Yes", alts: ["Yes, I am", "Yes, I have", "Yes, I do", "I agree", "I acknowledge", "True"] };
      }
    }

    return { kind: "unknown" };
  }

  function matchOptionExact(optText, decision) {
    const t = norm(optText);
    if (!t || t === "select" || t === "select one" || t === "select..." || t === "choose..." || t === "--" || t === "please select") return false;
    const targets = [decision.value, ...(decision.alts || [])].filter(Boolean).map(norm);
    return targets.some((tgt) => t === tgt);
  }

  function matchOptionText(optText, decision) {
    const t = norm(optText);
    if (!t || t === "select" || t === "select one" || t === "select..." || t === "choose..." || t === "--" || t === "please select") return false;
    const targets = [decision.value, ...(decision.alts || [])].filter(Boolean).map(norm);
    // Exact match first
    for (const tgt of targets) {
      if (t === tgt) return true;
    }
    // Prefix / whole-word boundary match (so "india" NEVER matches "british indian ocean territory"!)
    for (const tgt of targets) {
      if (tgt === "yes" || tgt === "no") {
        if (t === tgt || t.startsWith(tgt + ",") || t.startsWith(tgt + " ") || t.startsWith(tgt + ".")) return true;
      } else if (tgt.length >= 3) {
        const esc = tgt.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        if (new RegExp(`(^|\\b|\\s)${esc}(\\b|\\s|$|,|\\()`).test(t)) return true;
      }
    }
    return false;
  }

  window.__AMAN_CLASSIFY__ = classifyQuestion;

  window.__AMAN_AUTOFILL__ = async function (opts = {}) {
    const resumeAttachedInInput = collectAll(document, "input").some((i) =>
      /aman_2026_resume\.pdf/i.test(i.value || "")
    );
    const resumeAttachedInShadow = collectAll(document, "[class*='file'], [class*='resume'], [class*='attachment'], spl-file-upload, oc-resume-upload, span, div").some((el) => {
      const txt = el.childElementCount === 0 ? (el.textContent || "") : "";
      return /aman_2026_resume\.pdf/i.test(txt);
    });
    const report = {
      url: location.href,
      title: document.title,
      resume_already_attached: resumeAttachedInInput || resumeAttachedInShadow || /aman_2026_resume\.pdf/i.test(document.body?.innerText || ""),
      filled_text: [],
      fixed_mismatches: [],
      filled_selects: [],
      filled_radios: [],
      filled_checkboxes: [],
      filled_comboboxes: [],
      warnings: [],
      needs_human: [],
      remaining_unfilled: [],
    };

    // Detect non-India location warning (e.g. Microsoft Redmond WA trap)
    const bodyText = document.body?.innerText || "";
    if (/united\s+states,\s*washington,\s*redmond|redmond,\s*wa\b|seattle,\s*wa\b|san\s*francisco,\s*ca\b|london,\s*united\s*kingdom/i.test(bodyText) &&
        !/india,\s*(telangana|karnataka|maharashtra|uttar\s*pradesh|haryana|delhi)|hyderabad|bengaluru|bangalore|noida|gurugram|gurgaon|pune|mumbai/i.test(bodyText.slice(0, 3000))) {
      report.warnings.push("NON_INDIA_LOCATION_DETECTED: Page appears to be a US/UK role. Verify location before continuing!");
    }

    // Decide which verified address to use:
    // If street mentions Bengaluru/Bellandur/Splendor/Benglore -> ALWAYS Bengaluru (560102), repairing any leftover Rajasthan/Jaipur/typos!
    // Else if page already pre-filled Jaipur / Durgapura -> Jaipur (302018); else default Bengaluru (560102).
    const allInputs = collectAll(document, "input, textarea");
    let useJaipur = opts.address === "jaipur";
    let hasBengaluruHint = opts.address === "bengaluru";
    if (!opts.address) {
      for (const el of allInputs) {
        const v = norm(el.value);
        if (/bellendur|bellandur|splendor|benglore|bengaluru|bangalore/.test(v)) {
          hasBengaluruHint = true;
          useJaipur = false;
          break;
        }
        if (v.includes("durgapura") || v.includes("durapura") || v.includes("shri ji") || v === "jaipur" || v === "rajasthan" || v === "302018") {
          useJaipur = true;
        }
      }
    }
    const addr = useJaipur ? PROFILE.jaipur : PROFILE.bengaluru;

    // 1. FILL TEXT / EMAIL / TEL / NUMBER / DATE / TEXTAREA INPUTS
    for (const el of allInputs) {
      if (!isVisible(el)) continue;
      const t = (el.type || "text").toLowerCase();
      if (["hidden", "file", "submit", "button", "reset", "image", "checkbox", "radio"].includes(t)) continue;
      if (el.getAttribute("role") === "combobox" || el.getAttribute("role") === "spinbutton" || el.getAttribute("aria-autocomplete") === "list") continue;
      if ((el.getAttribute("data-automation-id") || "").toLowerCase().includes("datesection")) continue;
      if (el.readOnly) continue;
      if ((el.getAttribute("data-automation-id") || "").toLowerCase() === "beecatcher") continue;
      if (/honeypot/.test((el.name || "") + " " + (el.id || "") + " " + (el.className || ""))) continue;

      const label = getFieldLabel(el);
      const curVal = (el.value || "").trim();

      // Fix dirty/typo street address (e.g. "is benglore" or "durapura") or address mismatch even if already filled!
      if (/street|address\s*line\s*1|address\s*1|home\s*address|current\s*address|mailing\s*address|^address\b/.test(label) && !/email|ip|line\s*2|city|state|postal|zip/.test(label)) {
        const isDirty = /is\s*benglore|benglore|bellendur|durapura/i.test(curVal);
        if (!curVal || isDirty || (opts.address && curVal !== addr.street)) {
          setNativeValue(el, addr.street);
          if (curVal) report.fixed_mismatches.push(`address:${curVal.slice(0, 30)}->${addr.street}`);
          else report.filled_text.push(`address=${addr.street}`);
        }
        continue;
      }

      // Fix Jaipur/Bengaluru City, State, and Postal Code consistency even if already filled!
      if (/\bstate\b|province/.test(label) && !/country|united/.test(label)) {
        const mismatch = (addr === PROFILE.bengaluru && /rajasthan/i.test(curVal)) || (addr === PROFILE.jaipur && /karnataka/i.test(curVal));
        if (!curVal || mismatch || (opts.address && curVal !== addr.state)) {
          setNativeValue(el, addr.state);
          if (curVal) report.fixed_mismatches.push(`state:${curVal}->${addr.state}`);
          else report.filled_text.push(`state=${addr.state}`);
        }
        continue;
      }
      if (/\bcity\b|town/.test(label) && !/university|school|preferred|relocat/.test(label)) {
        const mismatch = (addr === PROFILE.bengaluru && /jaipur/i.test(curVal)) || (addr === PROFILE.jaipur && /bengaluru|bangalore/i.test(curVal));
        if (!curVal || mismatch || (opts.address && curVal !== addr.city)) {
          setNativeValue(el, addr.city);
          if (curVal) report.fixed_mismatches.push(`city:${curVal}->${addr.city}`);
          else report.filled_text.push(`city=${addr.city}`);
        }
        continue;
      }
      if (/postal|zip|pin\s*code|pincode/.test(label)) {
        if (curVal !== addr.postal) {
          setNativeValue(el, addr.postal);
          if (curVal) report.fixed_mismatches.push(`postal:${curVal}->${addr.postal}`);
          else report.filled_text.push(`postal=${addr.postal}`);
        }
        continue;
      }

      if (/linkedin/.test(label)) {
        if (!curVal || curVal === "https://linkedin.com/in/aman-pareek") {
          setNativeValue(el, PROFILE.linkedin);
          if (curVal) report.fixed_mismatches.push(`linkedin:added-www`);
          else report.filled_text.push(`linkedin=${PROFILE.linkedin}`);
        }
        continue;
      }

      // Skip already-filled non-empty text fields (except address/city/state/postal/linkedin consistency handled above)
      if (curVal) continue;

      let val = null;
      if (/\b(pan\s*(card|number)|aadhaar|aadhar|passport\s*(number|no)|ssn|social\s*security)\b/.test(label)) {
        report.needs_human.push(label.slice(0, 80));
        continue;
      } else if (/first.?name|given.?name/.test(label) && !/middle|last/.test(label)) val = PROFILE.first_name;
      else if (/last.?name|family.?name|surname/.test(label)) val = PROFILE.last_name;
      else if (/preferred.?name/.test(label)) val = PROFILE.preferred_name;
      else if (/full.?name|^\s*name\b/.test(label) && !/company|employer|school|university|college|file|middle|last|first/.test(label)) val = PROFILE.full_name;
      else if (t === "email" || (/email/.test(label) && !/opt|subscribe|notify|marketing/.test(label))) val = PROFILE.email;
      else if (/10-?digit.*phone|confirm.*mobile.*phone|confirm.*phone\s*number/.test(label)) {
        val = PROFILE.phone_10;
      } else if ((t === "tel" || /phone|mobile|contact\s*number/.test(label)) && !/alt(ernate)?\s*phone|altphone|country\s*code|extension|ext\b|sms|consent/.test(label)) {
        val = /country\s*code|plus|\+/.test(el.placeholder || "") ? PROFILE.phone_full : PROFILE.phone_10;
      } else if (/street|address\s*line\s*1|address\s*1|home\s*address|current\s*address|mailing\s*address|^address\b/.test(label) && !/email|ip|line\s*2|city|state|postal|zip/.test(label)) {
        val = addr.street;
      } else if (/\bcity\b|town|location/.test(label) && !/university|school|preferred|relocat/.test(label)) {
        val = /location/.test(label) && !/city/.test(label) ? `${addr.city}, ${addr.state}, India` : addr.city;
      } else if (/\bstate\b|province|region/.test(label) && !/country|united/.test(label)) val = addr.state;
      else if (/\bcountry\b/.test(label) && !/code|phone|authorized|visa/.test(label)) val = addr.country;
      else if (/linkedin|social\s*network\s*and\s*web\s*links/.test(label)) val = PROFILE.linkedin;
      else if (/github|git.?hub/.test(label)) val = PROFILE.github;
      else if (/portfolio|website|personal\s*url/.test(label)) val = PROFILE.website;
      else if (/date\s*of\s*birth|\bdob\b|birth\s*date/.test(label)) val = t === "date" ? PROFILE.dob_iso : PROFILE.dob_dmy;
      else if (/current\s*(company|employer|organization)|employer\s*name/.test(label)) val = PROFILE.company;
      else if (/current\s*(title|role|designation|position)|job\s*title/.test(label)) val = PROFILE.title;
      else if (/school|university|college|institution/.test(label)) val = PROFILE.school;
      else if (/degree/.test(label)) val = PROFILE.degree;
      else if (/major|field\s*of\s*study|discipline|branch|specialization/.test(label)) val = PROFILE.major;
      else if (/cgpa|\bgpa\b|grade/.test(label)) val = PROFILE.gpa;
      else if (/graduat.*year|year\s*of\s*passing/.test(label)) val = PROFILE.grad_year;
      else if (/current.*(ctc|salary|comp|pay|package)/.test(label)) {
        val = /inr|rupee|annual\s*salary|exact|digits/.test(label) && !/lpa|lakh/.test(label) ? PROFILE.current_ctc_inr : PROFILE.current_ctc_lpa;
      } else if (/expected.*(ctc|salary|comp|pay|package)|desired.*(salary|comp|pay)|salary\s*expectation|compensation\s*expectation/.test(label)) {
        val = /inr|rupee|annual\s*salary|exact|digits/.test(label) && !/lpa|lakh/.test(label) ? PROFILE.expected_ctc_inr : PROFILE.expected_ctc_lpa;
      } else if (/notice\s*period|days\s*notice|joining\s*time|timeline\s*for\s*beginning|earliest\s*start|desired\s*start\s*date/.test(label)) {
        val = t === "number" || /days/.test(label) ? PROFILE.notice_days : PROFILE.notice_text;
      } else if (/years?\s*(of)?\s*.*experience|total\s*experience|relevant\s*experience/.test(label)) {
        val = PROFILE.exp_years;
      } else if (/how\s+did\s+you\s+hear|source/.test(label)) {
        val = PROFILE.source;
      } else if (el.tagName === "TEXTAREA" && /open\s*to\s*relocat|willing\s*to\s*relocat|relocat.*to\b/.test(label)) {
        val = "Yes, I am open to relocating.";
      } else if (el.tagName === "TEXTAREA" && /(legally\s*authorized|authorized\s*to\s*work|require.*sponsor|visa\s*sponsor)/.test(label)) {
        const dec = classifyQuestion(label);
        if (dec.kind === "yes") val = "Yes";
        else if (dec.kind === "no") val = "No";
      }

      if (val !== null) {
        setNativeValue(el, val);
        report.filled_text.push(`${(el.name || el.id || label).slice(0, 35)}=${val}`);
      }
    }

    // 2. FILL NATIVE <select> DROPDOWNS
    for (const sel of collectAll(document, "select")) {
      if (!isVisible(sel)) continue;
      const label = getFieldLabel(sel);
      let decision = classifyQuestion(label);
      if (decision.kind === "unknown") {
        if (/\bstate\b|province/.test(label)) decision = { kind: "value", value: addr.state, alts: [addr.state] };
        else if (/\bcity\b/.test(label)) decision = { kind: "value", value: addr.city, alts: ["Bangalore", "Bengaluru", "Jaipur"] };
        else if (/country/.test(label)) decision = { kind: "value", value: "India", alts: ["IN"] };
      }
      if (decision.kind === "unknown" || decision.kind === "sensitive") continue;

      const curOpt = sel.options[sel.selectedIndex];
      const curText = curOpt ? norm(curOpt.text) : "";
      if (curText && matchOptionText(curText, decision)) continue;

      for (let i = 0; i < sel.options.length; i++) {
        if (matchOptionText(sel.options[i].text, decision)) {
          sel.selectedIndex = i;
          setNativeValue(sel, sel.options[i].value);
          report.filled_selects.push(`${label.slice(0, 38)}=${sel.options[i].text.trim()}`);
          break;
        }
      }
    }

    // 3. FILL NATIVE <input type="radio"> GROUPS
    const radioGroups = new Map();
    for (const r of collectAll(document, "input[type='radio']")) {
      if (r.disabled) continue;
      const key = r.name || (r.closest("fieldset, [role='radiogroup'], div")?.id) || "unnamed";
      if (!radioGroups.has(key)) radioGroups.set(key, []);
      radioGroups.get(key).push(r);
    }
    for (const [gName, radios] of radioGroups.entries()) {
      const container = radios[0].closest("fieldset, [role='radiogroup']") || radios[0].parentElement?.parentElement;
      const qText = getGroupQuestionText(container) + " " + gName;
      const decision = classifyQuestion(qText);
      if (decision.kind === "unknown" || decision.kind === "sensitive") continue;

      const alreadyChecked = radios.find((r) => r.checked);
      if (alreadyChecked && matchOptionText(getFieldLabel(alreadyChecked), decision)) continue;

      for (const r of radios) {
        const optLab = getFieldLabel(r) + " " + (r.value || "");
        if (matchOptionText(optLab, decision)) {
          r.click();
          if (!r.checked) {
            r.checked = true;
            r.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
          }
          report.filled_radios.push(`${qText.slice(0, 42)}=${decision.value}`);
          break;
        }
      }
    }

    // 4. FILL ARIA role="radiogroup" (e.g. Microsoft Eightfold / Workday / React custom radios)
    for (const rg of collectAll(document, "[role='radiogroup']")) {
      if (!isVisible(rg)) continue;
      if (rg.querySelector("input[type='radio']")) continue; // already handled above
      const qText = getGroupQuestionText(rg);
      const decision = classifyQuestion(qText);
      if (decision.kind === "unknown" || decision.kind === "sensitive") continue;
      const opts = Array.from(rg.querySelectorAll("[role='radio']"));
      const checked = opts.find((o) => o.getAttribute("aria-checked") === "true");
      if (checked && matchOptionText(checked.innerText || checked.getAttribute("aria-label") || "", decision)) continue;
      for (const o of opts) {
        if (matchOptionText(o.innerText || o.getAttribute("aria-label") || "", decision)) {
          o.click();
          report.filled_radios.push(`${qText.slice(0, 42)}=${decision.value}`);
          break;
        }
      }
    }

    // 4b. FILL ORACLE HCM / CUSTOM BUTTON YES/NO TOGGLE PAIRS (<button>Yes</button> / <button>No</button>)
    for (const btn of collectAll(document, "button")) {
      if (!isVisible(btn)) continue;
      const t = norm(btn.innerText || "");
      if (t !== "yes" && t !== "no") continue;
      // Walk up to find paired Yes/No question container
      let cur = btn.parentElement;
      let qtxt = "";
      for (let d = 0; d < 7 && cur; d++, cur = cur.parentElement) {
        const s = norm(cur.innerText || "");
        if (s.length > 25 && s.length < 700) {
          qtxt = s;
          break;
        }
      }
      if (!qtxt) continue;
      const decision = classifyQuestion(qtxt);
      if (decision.kind !== "yes" && decision.kind !== "no") continue;
      if (t === decision.kind) {
        const pressed = btn.getAttribute("aria-pressed") === "true" || btn.getAttribute("aria-checked") === "true" || /selected|active/i.test(btn.className || "");
        if (!pressed) {
          btn.click();
          report.filled_radios.push(`${qtxt.slice(0, 42)}=${decision.value}`);
        }
      }
    }

    // 5. CHECK MANDATORY PRIVACY / TERMS / ACKNOWLEDGMENT CHECKBOXES
    for (const cb of collectAll(document, "input[type='checkbox'], [role='checkbox']")) {
      const hasVisibleLabel = cb.labels && cb.labels[0] && isVisible(cb.labels[0]);
      if (!isVisible(cb, true) && !hasVisibleLabel) continue;
      const isNative = cb.tagName === "INPUT";
      const checked = isNative ? cb.checked : cb.getAttribute("aria-checked") === "true";
      if (checked) continue;
      const label = getFieldLabel(cb);
      // Skip optional marketing / SMS / job-alert spam
      if (/marketing|promotional|newsletter|sms\s*alert|text\s*message\s*alert|job\s*alert|future\s*opportunit/.test(label)) {
        continue;
      }
      if (/privacy|terms|acknowledge|acknowledgment|disclaimer|legal|codeofconduct|code\s*of\s*conduct|certify|confirm|agree|consent|data\s*process|accurate|true\s*and\s*complete|background|policy|understand/.test(label) || cb.required || cb.getAttribute("aria-required") === "true") {
        if (hasVisibleLabel) cb.labels[0].click();
        else cb.click();
        report.filled_checkboxes.push(label.slice(0, 45));
      }
    }

    // 6. FILL CUSTOM ARIA COMBOBOXES / DROPDOWNS (Microsoft Eightfold, Workday, React-Select)
    const combos = collectAll(document, "[role='combobox'], button[aria-haspopup='listbox'], div[aria-haspopup='listbox']");
    for (const cb of combos) {
      if (!isVisible(cb)) continue;
      const label = getFieldLabel(cb);
      let decision = classifyQuestion(label);
      if (decision.kind === "unknown") {
        if (/where\s+would\s+you\s+like\s+to\s+apply|application\s+location|work\s+location|job\s+location|position\s+location|office\s+location/.test(label)) {
          decision = { kind: "value", value: "India", alts: ["Hyderabad", "Bengaluru", "Bangalore", "Noida", "Gurugram", "Pune", "Mumbai", "Multiple Locations"] };
        } else if (/\bstate\b|province/.test(label)) decision = { kind: "value", value: addr.state, alts: [addr.state] };
        else if (/\bcity\b/.test(label)) decision = { kind: "value", value: addr.city, alts: ["Bangalore", "Bengaluru", "Jaipur"] };
        else if (/country/.test(label) && !/code/.test(label)) decision = { kind: "value", value: "India", alts: ["IN"] };
      }
      if (decision.kind === "unknown" || decision.kind === "sensitive") continue;

      // Multi-select chip combobox check: NEVER re-click a combobox that already has a selected pill/chip!
      {
        let hasChip = false;
        let w = cb.parentElement;
        for (let d = 0; d < 6 && w; d++, w = w.parentElement) {
          if (w.querySelector("button[aria-label^='Remove '], [class*='multi-select-pill'], [class*='tag-pills']")) {
            hasChip = true;
            break;
          }
        }
        if (hasChip) continue;
      }

      const rsSingle = cb.closest(".select__control, [class*='select__control']")?.querySelector(".select__single-value, [class*='singleValue']");
      const curText = norm(cb.value || rsSingle?.innerText || cb.innerText || cb.textContent || "");
      if (curText && matchOptionText(curText, decision)) continue;

      // Open the custom dropdown (supports Eightfold, Greenhouse React-Select .select__control, Workday)
      try {
        cb.scrollIntoView({ block: "center" });
        const rsControl = cb.closest(".select__control, [class*='select__control']");
        const opener = rsControl || cb;
        opener.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
        cb.focus && cb.focus();
        opener.click();
        cb.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", code: "ArrowDown", keyCode: 40, bubbles: true }));
        await sleep(250);

        // Prefer true [role='option'] buttons/items FIRST, then React-Select & Oracle CX .cx-select__list-item--content
        let listOpts = collectAll(document, "[role='option'], .select__option, [class*='select__option'], .cx-select__list-item--content").filter((e) => isVisible(e));
        if (listOpts.length === 0) {
          listOpts = collectAll(document, "[role='listbox'] li, ul[class*='menu'] li, div[class*='option']").filter((e) => isVisible(e));
        }
        // Two-pass option pick: ALWAYS prefer exact match across ALL options before fuzzy/word-boundary match!
        let picked = false;
        const pickOpt =
          listOpts.find((opt) => matchOptionExact(opt.innerText || opt.textContent || "", decision)) ||
          listOpts.find((opt) => matchOptionText(opt.innerText || opt.textContent || "", decision));
        if (pickOpt) {
          const ot = pickOpt.innerText || pickOpt.textContent || "";
          pickOpt.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
          pickOpt.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, cancelable: true }));
          pickOpt.click();
          report.filled_comboboxes.push(`${label.slice(0, 38)}=${ot.trim().slice(0, 30)}`);
          picked = true;
          await sleep(180);
        }
        if (!picked) {
          document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
          await sleep(80);
        }
      } catch (_) {}
    }

    // 7. COLLECT COMPACT LIST OF REMAINING UNFILLED REQUIRED/VISIBLE FIELDS
    for (const el of collectAll(document, "input, textarea, select, [role='combobox'], button[aria-haspopup='listbox']")) {
      if (!isVisible(el)) continue;
      const t = (el.type || "").toLowerCase();
      if (["hidden", "file", "submit", "reset", "image", "radio", "checkbox"].includes(t)) continue;
      if (el.tagName === "BUTTON" && el.getAttribute("aria-haspopup") !== "listbox") continue;
      if (el.id === "languageSelectorButton" || el.id === "settingsSelectorButton") continue;
      const rsSingleVal = el.closest(".select__control, [class*='select__control']")?.querySelector(".select__single-value, [class*='singleValue']")?.innerText || "";
      const val = (el.value || rsSingleVal || (el.getAttribute("role") === "combobox" || el.getAttribute("aria-haspopup") === "listbox" ? el.innerText : "") || "").trim();
      let empty = !val || /^(select|select one|choose|please select|--)$/i.test(val);
      // Multi-select chip combobox isn't empty if an ancestor wrapper holds a selected chip/pill!
      if (empty && el.getAttribute("role") === "combobox") {
        let w = el.parentElement;
        for (let d = 0; d < 6 && w; d++, w = w.parentElement) {
          if (w.querySelector("button[aria-label^='Remove '], [class*='multi-select-pill'], [class*='tag-pills']")) {
            empty = false;
            break;
          }
        }
      }
      if (empty) {
        const lab = getFieldLabel(el);
        const req = el.required || el.getAttribute("aria-required") === "true" || /\*/.test(lab);
        if (req || report.remaining_unfilled.length < 10) {
          report.remaining_unfilled.push({
            tag: el.tagName.toLowerCase(),
            id: el.id || "",
            name: el.name || "",
            role: el.getAttribute("role") || t,
            required: !!req,
            label: lab.slice(0, 180),
          });
        }
      }
    }

    return report;
  };
})();
