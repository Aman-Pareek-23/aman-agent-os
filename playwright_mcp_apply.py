#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
Zero-popup Playwright Extension MCP applier for login-required portals (Microsoft Eightfold).
Talks to the persistent Playwright MCP daemon at http://127.0.0.1:8931/mcp using Aman's
already-logged-in everyday Chrome browser — zero "Allow remote debugging?" popups.
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

MCP_URL = "http://127.0.0.1:8931/mcp"
SID_FILE = Path("/tmp/chrome_mcp_session_id")
BASE_DIR = Path(__file__).resolve().parent
PROOFS_DIR = BASE_DIR / "data" / "proofs"


def mcp_alive(timeout: float = 2.0) -> bool:
    """Return True if the Playwright Extension MCP HTTP daemon is listening on :8931."""
    try:
        req = urllib.request.Request(MCP_URL, method="GET")
        urllib.request.urlopen(req, timeout=timeout)
        return True
    except urllib.error.HTTPError:
        # 400 / 405 from MCP endpoint means the server is up and listening
        return True
    except Exception:
        return False


def _post(payload: dict[str, Any], sid: str | None = None, timeout: int = 60) -> tuple[str | None, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if sid:
        headers["mcp-session-id"] = sid
    req = urllib.request.Request(
        MCP_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.headers.get("mcp-session-id") or sid, resp.read().decode("utf-8", errors="replace")


def _parse_sse(body: str) -> dict[str, Any]:
    for line in reversed(body.splitlines()):
        if line.startswith("data: "):
            try:
                return json.loads(line[6:])
            except json.JSONDecodeError:
                pass
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"raw": body}


def _get_session(force_new: bool = False) -> str:
    if not force_new and SID_FILE.is_file():
        sid = SID_FILE.read_text(encoding="utf-8").strip()
        if sid:
            return sid
    sid, _ = _post({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "job-engine-mcp", "version": "1.0"},
        },
    })
    if not sid:
        raise RuntimeError("No mcp-session-id returned from Playwright Extension MCP daemon")
    SID_FILE.write_text(sid, encoding="utf-8")
    return sid


def call_tool(name: str, args: dict[str, Any], timeout: int = 60) -> str:
    sid = _get_session()
    payload = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": name, "arguments": args},
    }
    try:
        _, body = _post(payload, sid=sid, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            sid = _get_session(force_new=True)
            _, body = _post(payload, sid=sid, timeout=timeout)
        else:
            raise
    data = _parse_sse(body)
    content = data.get("result", {}).get("content")
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if c.get("type") == "text")
    return json.dumps(data)


def _extract_json_result(text: str) -> Any:
    """Parse JSON printed under '### Result' in Playwright MCP output."""
    m = re.search(r"### Result\s*\n(.*?)(?:\n### |\Z)", text, re.S)
    blob = (m.group(1) if m else text).strip()
    try:
        parsed = json.loads(blob)
        if isinstance(parsed, str):
            try:
                return json.loads(parsed)
            except Exception:
                return parsed
        return parsed
    except Exception:
        return {"raw": blob[:1000]}


def _eval_json(js_body: str, timeout: int = 60) -> Any:
    """Run an async/sync JS function via browser_evaluate and reliably decode JSON."""
    wrapped = f"async () => JSON.stringify(await (({js_body})()))"
    return _extract_json_result(call_tool("browser_evaluate", {"function": wrapped}, timeout=timeout))


def _select_tab_matching(needle: str) -> bool:
    tabs_txt = call_tool("browser_tabs", {"action": "list"})
    idx = _find_tab_index(tabs_txt, needle)
    if idx is not None:
        call_tool("browser_tabs", {"action": "select", "index": idx})
        return True
    return False


def _find_tab_index(text: str, needle: str) -> int | None:
    for line in text.splitlines():
        m = re.match(r"-\s*(\d+):\s*(.*)", line.strip())
        if m and needle.lower() in m.group(2).lower():
            return int(m.group(1))
    return None


def _click_ref_from_snapshot(snap_text: str, pattern: str) -> bool:
    """Find a ref (e.g. [ref=e40] or [ref=f5e62]) matching regex pattern on the same line and click it."""
    for line in snap_text.splitlines():
        if re.search(pattern, line, re.I):
            m = re.search(r"\[ref=([a-z0-9]+)\]", line, re.I)
            if m:
                ref = m.group(1)
                try:
                    call_tool("browser_click", {"target": ref})
                except Exception:
                    try:
                        call_tool("browser_click", {"ref": ref, "element": pattern})
                    except Exception:
                        pass
                return True
    return False


def _handle_microsoft_google_sso() -> bool:
    """If Microsoft Eightfold shows the Sign-in modal, complete Google OAuth automatically."""
    chk = _eval_json("""() => {
          const btn = [...document.querySelectorAll('button')].find(b => /sign in using google/i.test((b.innerText || b.getAttribute('aria-label') || '')));
          if (!btn) return { needsLogin: false };
          btn.click();
          return { needsLogin: true };
        }""")
    if not isinstance(chk, dict) or not chk.get("needsLogin"):
        return False

    time.sleep(2.5)
    tabs_txt = call_tool("browser_tabs", {"action": "list"})
    g_idx = _find_tab_index(tabs_txt, "accounts.google.com")
    ms_idx = _find_tab_index(tabs_txt, "apply.careers.microsoft.com")
    if g_idx is not None:
        call_tool("browser_tabs", {"action": "select", "index": g_idx})
        time.sleep(1.5)
        snap = call_tool("browser_snapshot", {})
        if _click_ref_from_snapshot(snap, r"amanmanu23@gmail\.com"):
            time.sleep(2.5)
            snap2 = call_tool("browser_snapshot", {})
            _click_ref_from_snapshot(snap2, r'button "Continue"')
            time.sleep(3.5)
    if not _select_tab_matching("apply.careers.microsoft.com"):
        if ms_idx is not None:
            try:
                call_tool("browser_tabs", {"action": "select", "index": ms_idx})
            except Exception:
                call_tool("browser_tabs", {"action": "select", "index": 0})
    time.sleep(3.5)
    return True


def normalize_microsoft_url(url: str) -> str:
    m = re.search(r"microsoft\.eightfold\.ai/careers/job/(\d+)", url)
    if m:
        return f"https://apply.careers.microsoft.com/careers/apply?pid={m.group(1)}"
    return url


def apply_microsoft_via_mcp(
    url: str,
    *,
    preferred_location: str = "",
    do_submit: bool = False,
    job_label: str = "microsoft",
) -> dict[str, Any]:
    """
    Open a Microsoft Eightfold job in Aman's logged-in Chrome via Playwright Extension MCP,
    auto-login via Google SSO if prompted, select the target India location, fill Work Auth,
    Job-Specific questions, and Acknowledgments, and optionally submit + capture proof.
    """
    target_url = normalize_microsoft_url(url)
    PROOFS_DIR.mkdir(parents=True, exist_ok=True)
    safe_label = re.sub(r"[^A-Za-z0-9_-]+", "_", job_label)[:40]

    # Prefer reusing an existing Microsoft tab or the active tab, then navigate & ensure it's selected
    pid_match = re.search(r"pid=(\d+)", target_url)
    tab_needle = pid_match.group(1) if pid_match else "apply.careers.microsoft.com"

    def _ensure_ms_tab() -> None:
        if not _select_tab_matching(tab_needle):
            _select_tab_matching("apply.careers.microsoft.com")

    _select_tab_matching("apply.careers.microsoft.com")
    call_tool("browser_navigate", {"url": target_url})
    time.sleep(4.0)
    _ensure_ms_tab()
    logged_in_now = _handle_microsoft_google_sso()

    # Wait briefly for Eightfold React app to finish hydrating form fields
    state: dict[str, Any] = {}
    for _ in range(8):
        _ensure_ms_tab()
        state = _eval_json("""() => {
              const txt = (document.body?.innerText || '').trim();
              const hasSubmit = [...document.querySelectorAll('button')].some(b => /submit application/i.test(b.innerText || ''));
              const already = /already applied|application has been submitted/i.test(txt);
              const closed = /no longer accepting|position has been filled|job.*not found/i.test(txt);
              return { ready: hasSubmit || already || closed, hasSubmit, already, closed, url: location.href, title: document.title };
            }""")
        if isinstance(state, dict) and state.get("ready"):
            break
        time.sleep(2.0)

    if isinstance(state, dict) and state.get("already"):
        return {
            "ok": True,
            "engine": "playwright_extension_mcp",
            "url": state.get("url") or target_url,
            "already_applied": True,
            "submitted": False,
            "ready_to_submit": False,
            "sso_triggered": logged_in_now,
        }
    if isinstance(state, dict) and state.get("closed"):
        return {
            "ok": False,
            "engine": "playwright_extension_mcp",
            "url": state.get("url") or target_url,
            "blocker": "JOB_CLOSED",
            "submitted": False,
        }

    # Fill location, job-specific questions, acknowledgments, and revealed Work Auth / Self-ID comboboxes
    loc_hint = (preferred_location or "").strip()
    fill_js = f"""async () => {{
      const sleep = ms => new Promise(r => setTimeout(r, ms));
      const locHint = {json.dumps(loc_hint)}.toLowerCase();
      const log = {{ location: null, combos: [], radios: 0, checkboxes: 0 }};

      // 1. Select Application location(s) if empty
      const allCombos = [...document.querySelectorAll('[role="combobox"]')].filter(el => el.name !== 'query');
      const locCombo = allCombos.find(el => !el.value && (/input-11/i.test(el.id) || /where would you like to apply/i.test((el.closest('section, form, div')?.parentElement?.parentElement?.innerText || ''))));
      if (locCombo) {{
        locCombo.scrollIntoView({{ block: 'center' }});
        locCombo.focus();
        locCombo.click();
        await sleep(450);
        const opts = [...document.querySelectorAll('[role="option"]')];
        let pick = null;
        if (locHint) {{
          pick = opts.find(o => (o.innerText || '').toLowerCase().includes(locHint));
        }}
        if (!pick) {{
          pick = opts.find(o => /india/i.test(o.innerText || '')) || opts[0];
        }}
        if (pick) {{
          pick.click();
          log.location = (pick.innerText || '').trim();
          await sleep(700);
        }}
      }}

      // 2. Select "Yes" on all Job-specific radio groups
      const radioGroups = new Map();
      for (const r of document.querySelectorAll('input[type="radio"]')) {{
        if (!radioGroups.has(r.name)) radioGroups.set(r.name, []);
        radioGroups.get(r.name).push(r);
      }}
      for (const [name, radios] of radioGroups.entries()) {{
        const yesRadio = radios.find(r => {{
          const lbl = (r.closest('label')?.innerText || document.querySelector(`label[for="${{r.id}}"]`)?.innerText || r.parentElement?.innerText || '').trim();
          return /^yes$/i.test(lbl);
        }});
        if (yesRadio && !yesRadio.checked) {{
          yesRadio.scrollIntoView({{ block: 'center' }});
          yesRadio.click();
          log.radios++;
        }}
      }}

      // 3. Check all Acknowledgment checkboxes
      for (const cb of document.querySelectorAll('input[type="checkbox"]')) {{
        if (/acknowledgment|disclaimer|conduct|privacy/i.test((cb.name || '') + ' ' + (cb.id || ''))) {{
          if (!cb.checked) {{
            cb.scrollIntoView({{ block: 'center' }});
            cb.click();
            log.checkboxes++;
          }}
        }}
      }}
      await sleep(600);

      // 4. Fill any empty required comboboxes (Work Authorization - India, Self-identification, Candidate questions)
      const emptyCombos = [...document.querySelectorAll('[role="combobox"]')].filter(el => {{
        if (el.name === 'query') return false;
        if (el === locCombo) return false;
        return !(el.value || '').trim();
      }});

      for (let idx = 0; idx < emptyCombos.length; idx++) {{
        const el = emptyCombos[idx];
        // Gather nearby label text
        let ctxText = '';
        let p = el.parentElement;
        for (let k = 0; k < 6 && p; k++) {{
          const t = (p.innerText || '').trim();
          if (t.length > 25 && t.length < 700) {{ ctxText = t; break; }}
          p = p.parentElement;
        }}
        let wanted = 'No';
        if (/legally authorized|authorized to work/i.test(ctxText)) wanted = 'Yes';
        else if (/sponsorship|visa|work permit|immigration/i.test(ctxText)) wanted = 'No';
        else if (/gender/i.test(ctxText)) wanted = 'Male';
        else if (/legal name.*same/i.test(ctxText)) wanted = 'Yes';
        else if (/military|non-compete|worked with microsoft|subsidiary/i.test(ctxText)) wanted = 'No';
        else if (idx === 0 && emptyCombos.length === 2) wanted = 'Yes'; // Work Auth Q1 fallback
        else if (idx === 1 && emptyCombos.length === 2) wanted = 'No';  // Work Auth Q2 fallback

        el.scrollIntoView({{ block: 'center' }});
        el.focus();
        el.click();
        await sleep(350);
        const opts = [...document.querySelectorAll('[role="option"]')];
        const match = opts.find(o => new RegExp(`^${{wanted}}$`, 'i').test((o.innerText || '').trim()))
                   || opts.find(o => new RegExp(wanted, 'i').test((o.innerText || '').trim()));
        if (match) {{
          match.click();
          await sleep(300);
          log.combos.push({{ id: el.id, wanted, selected: el.value || match.innerText.trim() }});
        }} else {{
          log.combos.push({{ id: el.id, wanted, error: 'no_option', available: opts.map(o => o.innerText.trim()).slice(0, 6) }});
        }}
      }}

      const submitBtn = [...document.querySelectorAll('button')].find(b => /submit application/i.test(b.innerText || ''));
      return {{
        ok: true,
        log,
        submitFound: !!submitBtn,
        submitDisabled: submitBtn ? submitBtn.disabled : null,
        url: location.href,
        title: document.title
      }};
    }}"""
    _ensure_ms_tab()
    fill_res = _eval_json(fill_js)

    submitted = False
    final_url = target_url
    confirm_msg = ""
    if do_submit and isinstance(fill_res, dict) and fill_res.get("submitFound") and not fill_res.get("submitDisabled"):
        _ensure_ms_tab()
        _eval_json("""() => {
              const btn = [...document.querySelectorAll('button')].find(b => /submit application/i.test(b.innerText || ''));
              if (btn) { btn.scrollIntoView({ block: 'center' }); btn.click(); return true; }
              return false;
            }""")
        for _ in range(10):
            time.sleep(1.5)
            _ensure_ms_tab()
            chk = _eval_json("""() => {
                  const txt = (document.body?.innerText || '').trim();
                  const ok = /apply\\/success/i.test(location.href) || /application has been submitted/i.test(txt);
                  return { ok, url: location.href, head: txt.slice(0, 400) };
                }""")
            if isinstance(chk, dict) and chk.get("ok"):
                submitted = True
                final_url = chk.get("url") or target_url
                confirm_msg = "Your application has been submitted"
                break

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = "submitted" if submitted else "filled"
    proof_path = PROOFS_DIR / f"{ts}_{safe_label}_{suffix}.png"
    try:
        _ensure_ms_tab()
        call_tool("browser_take_screenshot", {"filename": str(proof_path)})
    except Exception:
        proof_path = Path("")

    return {
        "ok": True,
        "engine": "playwright_extension_mcp",
        "url": final_url,
        "title": fill_res.get("title", "") if isinstance(fill_res, dict) else "",
        "sso_triggered": logged_in_now,
        "fill_log": fill_res.get("log", {}) if isinstance(fill_res, dict) else {},
        "ready_to_submit": bool(isinstance(fill_res, dict) and fill_res.get("submitFound") and not fill_res.get("submitDisabled")),
        "submitted": submitted,
        "confirm_msg": confirm_msg,
        "screenshot": str(proof_path) if proof_path else "",
    }


def autofill_current_tab_via_mcp(
    url_contains: str = "",
    *,
    address_pref: str = "",
    do_submit: bool = False,
) -> dict[str, Any]:
    """
    Attach to the already-connected Playwright Extension tab (http://127.0.0.1:8931/mcp,
    zero "Allow remote debugging?" popups!), run autofill_universal.js on the active/matching
    application tab, and optionally submit + capture proof screenshot.
    """
    tabs_txt = call_tool("browser_tabs", {"action": "list"})
    chosen = False
    if url_contains.strip():
        chosen = _select_tab_matching(url_contains.strip())
    if not chosen:
        for kw in ("careers.microsoft.com", "apply", "greenhouse", "ashby", "lever", "workday", "oraclecloud", "smartrecruiters", "eightfold"):
            if _select_tab_matching(kw):
                chosen = True
                break

    page_info = _eval_json("() => ({url: location.href, title: document.title})")
    cur_url = page_info.get("url", "") if isinstance(page_info, dict) else ""
    if "careers.microsoft.com" in cur_url.lower() or "microsoft.eightfold.ai" in cur_url.lower():
        return apply_microsoft_via_mcp(cur_url, preferred_location="", do_submit=do_submit, job_label="current_msft")

    autofill_js_path = BASE_DIR / "autofill_universal.js"
    profile_path = BASE_DIR / "candidate_profile.json"
    js_src = autofill_js_path.read_text(encoding="utf-8") if autofill_js_path.is_file() else ""
    prof = json.loads(profile_path.read_text(encoding="utf-8")) if profile_path.is_file() else {}
    if address_pref:
        prof["_address_pref"] = address_pref

    report = _eval_json(f"""async () => {{
      window.__AMAN_PROFILE = {json.dumps(prof)};
      {js_src}
      if (typeof window.__amanAutofill === 'function') {{
        return await window.__amanAutofill(window.__AMAN_PROFILE);
      }}
      return {{ ok: true, url: location.href, title: document.title, note: 'injected' }};
    }}""")

    PROOFS_DIR.mkdir(parents=True, exist_ok=True)
    proof_path = PROOFS_DIR / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_current_mcp.png"
    try:
        call_tool("browser_take_screenshot", {"filename": str(proof_path)})
    except Exception:
        proof_path = Path("")

    return {
        "ok": True,
        "engine": "playwright_extension_mcp",
        "url": cur_url,
        "title": page_info.get("title", "") if isinstance(page_info, dict) else "",
        "report": report,
        "screenshot": str(proof_path) if proof_path else "",
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Apply to Microsoft Eightfold job via Playwright Extension MCP")
    p.add_argument("--url", required=True)
    p.add_argument("--location", default="")
    p.add_argument("--submit", action="store_true")
    p.add_argument("--label", default="microsoft")
    args = p.parse_args()
    res = apply_microsoft_via_mcp(
        args.url,
        preferred_location=args.location,
        do_submit=args.submit,
        job_label=args.label,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
