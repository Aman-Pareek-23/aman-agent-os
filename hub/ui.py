#!/usr/bin/env python3
"""
Dark-mode UI templates for AmanAgent OS:
  - Shared Navigation Shell (Desktop Sidebar + Mobile Bottom Nav + Live Console Drawer)
  - Universal Command Hub (/)
  - Dedicated Interactive Dashboards for Jobs (/agent/jobs), Video (/agent/video),
    App Dev (/agent/appdev), and Social Publisher (/agent/social).
"""
from __future__ import annotations

import html
import json
from typing import Any


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def render_shell(
    active_nav: str,
    title: str,
    body_html: str,
    extra_js: str = "",
    embedded: bool = False,
    current_user: dict[str, Any] | None = None,
) -> str:
    is_admin = True if current_user is None else bool(current_user.get("is_admin"))
    allowed_perms = set((current_user or {}).get("permissions") or [])
    user_email = (current_user or {}).get("email") or "amanmanu23@gmail.com"
    role_badge = "ADMIN" if is_admin else "USER"

    raw_nav = [
        ("hub", "⌂", "Overview", "/", ""),
        ("chat", "💬", "Chat", "/chat", "chat"),
        ("jobs", "▤", "Jobs", "/agent/jobs", "jobs"),
        ("video", "▶", "Video", "/agent/video", "video"),
        ("appdev", "⌘", "App Dev", "/agent/appdev", "appdev"),
        ("social", "↗", "Social", "/agent/social", "social"),
        ("imaging", "✦", "Imaging", "/agent/imaging", "imaging"),
        ("profile", "👤", "Profile", "/profile", ""),
    ]
    if is_admin:
        raw_nav.append(("admin", "🛡️", "Admin", "/admin", ""))

    nav_items = [
        (nid, ico, lbl, href)
        for nid, ico, lbl, href, feat in raw_nav
        if is_admin or not feat or feat in allowed_perms
    ]
    sidebar_links = "\n".join(
        f'<a class="nav-link{" active" if nid == active_nav else ""}" href="{href}">'
        f'<span class="nav-ico">{ico}</span><span class="nav-lbl">{lbl}</span></a>'
        for nid, ico, lbl, href in nav_items
    )

    main_style = ' style="padding:0;overflow:hidden;"' if embedded else ""
    topbar_html = "" if embedded else f"""
  <div class="topbar">
    <div>
      <h1>{_esc(title)}</h1>
      <div class="topbar-sub">Unified Apple M6 Control Plane · Signed in as <strong>{_esc(user_email)}</strong> <span class="pill {'pill-purple' if is_admin else 'pill-green'}">{role_badge}</span></div>
    </div>
    <div class="topbar-right">
      <div id="statusPill" class="status-pill"><span class="dot"></span><span id="statusText">Idle</span></div>
      <button id="stopBtn" class="btn btn-danger btn-sm" style="display:none;" onclick="stopGlobalTask()">Stop</button>
      <a class="btn btn-ghost btn-sm" href="/profile">👤 Profile</a>
      {('<a class="btn btn-purple btn-sm" href="/admin">🛡️ Admin</a>' if is_admin else '')}
      <a class="btn btn-ghost btn-sm" href="/auth/logout">Sign Out</a>
    </div>
  </div>"""

    drawer_html = "" if embedded else """
<div id="consoleDrawer" class="console-drawer">
  <div class="console-head" onclick="toggleConsole()">
    <span>Console Output (click to expand)</span>
    <span id="consoleMeta" style="color:var(--muted);font-weight:400;">Idle</span>
  </div>
  <div id="consoleBody" class="console-body">Ready.</div>
</div>"""

    return f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="AmanAgent">
<meta name="theme-color" content="#070c18">
<link rel="manifest" href="/manifest.json">
<title>{_esc(title)} — AmanAgent OS</title>
<style>
  :root {{
    --bg: #070c18;
    --sidebar: #0d1424;
    --surface: #111827;
    --card: #182235;
    --card-hover: #21304a;
    --border: #2a3952;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --primary: #3b82f6;
    --success: #22c55e;
    --purple: #a855f7;
    --amber: #f59e0b;
    --danger: #ef4444;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
    line-height: 1.45; min-height: 100vh; display: flex;
  }}
  a {{ color: #60a5fa; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  code {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; background: #0a1020; padding: 2px 6px; border-radius: 5px; font-size: 12px; }}

  /* Left Navigation Rail */
  .sidebar {{
    width: 224px; flex-shrink: 0; background: var(--sidebar);
    border-right: 1px solid var(--border); padding: 18px 12px;
    display: flex; flex-direction: column; justify-content: space-between;
    position: sticky; top: 0; height: 100vh;
  }}
  .brand {{ padding: 4px 10px 16px; border-bottom: 1px solid var(--border); margin-bottom: 12px; }}
  .brand-title {{ font-size: 17px; font-weight: 800; color: #fff; display: flex; align-items: center; gap: 8px; }}
  .brand-sub {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
  .nav-list {{ display: flex; flex-direction: column; gap: 4px; }}
  .nav-link {{
    display: flex; align-items: center; gap: 10px; padding: 9px 12px;
    border-radius: 9px; color: var(--muted); font-size: 13.5px; font-weight: 600;
    transition: all .15s; text-decoration: none !important;
  }}
  .nav-link:hover {{ background: rgba(59,130,246,.12); color: #fff; }}
  .nav-link.active {{ background: linear-gradient(135deg, rgba(59,130,246,.28), rgba(168,85,247,.22)); color: #fff; border: 1px solid rgba(96,165,250,.35); }}
  .nav-ico {{ font-size: 16px; width: 22px; text-align: center; }}
  .sidebar-foot {{ border-top: 1px solid var(--border); padding-top: 12px; font-size: 11px; color: var(--muted); display: flex; flex-direction: column; gap: 6px; }}
  .brain-box {{ background: #0a1020; border: 1px solid var(--border); border-radius: 10px; padding: 10px; margin-bottom: 10px; }}
  .brain-hdr {{ font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin-bottom: 7px; display: flex; justify-content: space-between; align-items: center; }}
  .brain-seg {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 4px; }}
  .brain-btn {{
    padding: 6px 4px; border-radius: 7px; border: 1px solid var(--border); background: #111827;
    color: var(--muted); font-size: 11px; font-weight: 700; cursor: pointer; transition: all .15s; text-align: center;
  }}
  .brain-btn:hover {{ color: #fff; border-color: #60a5fa; }}
  .brain-btn.active {{ background: var(--primary); color: #fff; border-color: var(--primary); }}
  .brain-btn.active.glm5 {{ background: #0ea5e9; border-color: #0ea5e9; }}
  .brain-btn.active.omniroute {{ background: #ec4899; border-color: #ec4899; }}
  .brain-btn.active.freellmapi {{ background: #9333ea; border-color: #9333ea; }}
  .brain-btn.active.claude {{ background: #d97706; border-color: #d97706; }}
  .brain-btn.active.local {{ background: #16a34a; border-color: #16a34a; }}
  .tier-mini {{ margin-top: 8px; padding-top: 7px; border-top: 1px solid rgba(42,57,82,.7); font-size: 10.5px; color: var(--muted); display: flex; flex-direction: column; gap: 3px; }}
  .tier-mini b {{ color: #cbd5e1; }}
  .health-row {{ display: flex; align-items: center; justify-content: space-between; }}
  .h-dot {{ display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: var(--success); margin-right: 6px; }}
  .h-dot.off {{ background: #64748b; }}

  /* Main Area */
  .main {{ flex: 1; min-width: 0; padding: 20px 26px 110px; overflow-x: hidden; }}
  .topbar {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 12px; margin-bottom: 18px; padding-bottom: 14px; border-bottom: 1px solid var(--border);
  }}
  .topbar h1 {{ margin: 0; font-size: 21px; color: #fff; display: flex; align-items: center; gap: 10px; }}
  .topbar-sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
  .topbar-right {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}

  .status-pill {{
    display: inline-flex; align-items: center; gap: 8px; padding: 6px 12px;
    border-radius: 999px; font-size: 12px; font-weight: 600;
    background: #0d1424; border: 1px solid var(--border); color: var(--muted);
  }}
  .status-pill.running {{ border-color: var(--amber); color: #fde68a; background: rgba(245,158,11,.14); }}
  .dot {{ width: 8px; height: 8px; border-radius: 50%; background: var(--success); }}
  .status-pill.running .dot {{ background: var(--amber); animation: pulse 1s infinite; }}
  @keyframes pulse {{ 0%,100% {{ opacity: 1; }} 50% {{ opacity: .25; }} }}

  /* Cards & Grids */
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; margin-bottom: 18px; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; margin-bottom: 18px; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }}
  .card h2 {{ margin: 0 0 10px; font-size: 15px; color: #fff; display: flex; align-items: center; gap: 8px; }}
  .card h3 {{ margin: 0 0 8px; font-size: 14px; color: #fff; }}
  .kpi-label {{ font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; font-weight: 700; }}
  .kpi-value {{ font-size: 26px; font-weight: 800; margin-top: 4px; color: #fff; }}
  .muted {{ color: var(--muted); font-size: 12.5px; }}

  /* Agent Cards on Universal Hub */
  .agent-card {{
    background: linear-gradient(155deg, #182235 0%, #121b2d 100%);
    border: 1px solid var(--border); border-radius: 14px; padding: 18px;
    display: flex; flex-direction: column; justify-content: space-between; gap: 12px;
    transition: border-color .15s, transform .15s;
  }}
  .agent-card:hover {{ border-color: #60a5fa; transform: translateY(-2px); }}
  .agent-head {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }}
  .agent-title {{ font-size: 16px; font-weight: 800; color: #fff; display: flex; align-items: center; gap: 8px; }}
  .iso-badge {{ font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 999px; background: rgba(34,197,94,.14); color: #86efac; border: 1px solid rgba(34,197,94,.35); white-space: nowrap; }}
  .agent-kpi {{ font-size: 24px; font-weight: 800; color: #fff; }}
  .agent-actions {{ display: flex; gap: 8px; flex-wrap: wrap; }}

  /* Forms & Buttons */
  .row {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
  .col {{ display: flex; flex-direction: column; gap: 8px; }}
  .input, .select, .textarea {{
    width: 100%; padding: 9px 12px; border-radius: 8px;
    border: 1px solid var(--border); background: #0a1020; color: var(--text); font-size: 13px;
    font-family: inherit;
  }}
  .textarea {{ min-height: 76px; resize: vertical; }}
  .input:focus, .select:focus, .textarea:focus {{ outline: none; border-color: var(--primary); }}
  .btn {{
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    border: 1px solid transparent; border-radius: 8px; padding: 8px 13px;
    font-size: 12.5px; font-weight: 600; cursor: pointer; transition: all .15s;
    color: #fff; background: #2a3952; text-decoration: none !important; white-space: nowrap;
  }}
  .btn:hover {{ filter: brightness(1.12); transform: translateY(-1px); }}
  .btn:disabled {{ opacity: .45; cursor: not-allowed; transform: none; }}
  .btn-primary {{ background: var(--primary); }}
  .btn-success {{ background: var(--success); color: #052e16; font-weight: 700; }}
  .btn-purple {{ background: #7e22ce; }}
  .btn-amber {{ background: #b45309; }}
  .btn-danger {{ background: var(--danger); }}
  .btn-ghost {{ background: transparent; border-color: var(--border); color: var(--text); }}
  .btn-sm {{ padding: 5px 9px; font-size: 11.5px; }}

  /* Prompt Panel */
  .prompt-box {{
    background: linear-gradient(135deg, #1b1736 0%, #152136 100%);
    border: 1px solid rgba(168,85,247,.5); border-radius: 12px; padding: 14px 16px;
    margin-bottom: 18px; display: flex; flex-direction: column; gap: 10px;
  }}

  /* Kanban & Media */
  .kanban {{ display: grid; grid-template-columns: repeat(4, minmax(220px, 1fr)); gap: 12px; overflow-x: auto; }}
  .k-col {{ background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 10px; min-height: 240px; }}
  .k-col-head {{ font-size: 12px; font-weight: 800; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin-bottom: 10px; display: flex; justify-content: space-between; }}
  .k-card {{ background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 10px; margin-bottom: 8px; }}
  .k-title {{ font-size: 13px; font-weight: 700; color: #fff; margin-bottom: 4px; }}
  .k-meta {{ font-size: 11px; color: var(--muted); margin-bottom: 8px; }}

  .media-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 14px; }}
  .media-card {{ background: #0f172a; border: 1px solid var(--border); border-radius: 10px; overflow: hidden; display: flex; flex-direction: column; }}
  .media-card video {{ width: 100%; max-height: 300px; background: #000; }}
  .media-card audio {{ width: 100%; padding: 12px; }}
  .media-info {{ padding: 12px; display: flex; flex-direction: column; gap: 6px; }}

  .pill {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; background: #0a1020; border: 1px solid var(--border); color: #cbd5e1; }}
  .pill-green {{ border-color: rgba(34,197,94,.45); color: #86efac; background: rgba(34,197,94,.12); }}
  .pill-purple {{ border-color: rgba(168,85,247,.45); color: #d8b4fe; background: rgba(168,85,247,.12); }}
  .pill-amber {{ border-color: rgba(245,158,11,.45); color: #fde68a; background: rgba(245,158,11,.12); }}

  /* Table */
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ padding: 9px 10px; text-align: left; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .05em; }}

  /* Shared Live Console Drawer */
  .console-drawer {{
    position: fixed; left: 240px; right: 18px; bottom: 12px; z-index: 60;
    background: #060a14; border: 1px solid var(--border); border-radius: 10px;
    box-shadow: 0 -8px 28px rgba(0,0,0,.6); overflow: hidden;
  }}
  .console-head {{
    display: flex; align-items: center; justify-content: space-between;
    padding: 8px 14px; background: #101829; cursor: pointer; font-size: 12px; font-weight: 700;
  }}
  .console-body {{
    max-height: 230px; overflow-y: auto; padding: 10px 14px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 11.5px; color: #cbd5e1; white-space: pre-wrap; display: none;
  }}
  .console-drawer.open .console-body {{ display: block; }}

  .toast {{
    position: fixed; top: 18px; right: 20px; z-index: 100;
    background: #182235; border: 1px solid var(--primary); color: #fff;
    padding: 10px 16px; border-radius: 8px; font-size: 13px; font-weight: 600;
    box-shadow: 0 8px 24px rgba(0,0,0,.55); display: none;
  }}
  .toast.show {{ display: block; }}

  .iframe-wrap {{ width: 100%; height: 100vh; border: none; border-radius: 0; overflow: hidden; background: var(--bg); }}
  .iframe-wrap iframe {{ width: 100%; height: 100%; border: none; display: block; }}

  /* Mobile Responsive Bottom Nav */
  @media (max-width: 860px) {{
    body {{ flex-direction: column; }}
    .sidebar {{
      width: 100%; height: auto; position: fixed; top: auto; bottom: 0; left: 0; right: 0; z-index: 80;
      flex-direction: row; padding: 6px 8px; border-right: none; border-top: 1px solid var(--border);
    }}
    .brand, .sidebar-foot {{ display: none; }}
    .nav-list {{ flex-direction: row; width: 100%; justify-content: space-around; }}
    .nav-link {{ flex-direction: column; gap: 2px; padding: 6px 8px; font-size: 10.5px; }}
    .main {{ padding: 14px 14px 150px; }}
    .console-drawer {{ left: 10px; right: 10px; bottom: 64px; }}
    .kanban {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>

<aside class="sidebar">
  <div>
    <div class="brand">
      <div class="brand-title">⚡ AmanAgent OS</div>
      <div class="brand-sub">Isolated Multi-Agent Hub</div>
    </div>
    <nav class="nav-list">
      {sidebar_links}
    </nav>
  </div>
  <div class="sidebar-foot" id="sysHealth">
    <div style="display:{'block' if is_admin else 'none'};">
      <div class="brain-box">
        <div class="brain-hdr">
          <span>SDE-3 Brain</span>
          <span id="brainActiveLbl" style="color:#60a5fa;">Gemini</span>
        </div>
        <div class="brain-seg">
          <button id="btnBrainGemini" class="brain-btn" onclick="switchBrain('gemini')">Gemini</button>
          <button id="btnBrainOmniroute" class="brain-btn omniroute" onclick="switchBrain('omniroute')">OmniRoute</button>
          <button id="btnBrainFreellmapi" class="brain-btn freellmapi" onclick="switchBrain('freellmapi')">FreeAPI</button>
          <button id="btnBrainGlm5" class="brain-btn glm5" onclick="switchBrain('glm5')">GLM-5 AWS</button>
          <button id="btnBrainLocal" class="brain-btn local" onclick="switchBrain('local')">Qwen4 M6</button>
          <button id="btnBrainClaude" class="brain-btn claude" onclick="switchBrain('claude')">Claude</button>
        </div>
        <div class="tier-mini">
          <div><b>SDE-3:</b> <span id="lblTier3">Gemini</span> (Architect)</div>
          <div><b>SDE-2:</b> Qwen4-35B + Qwen3.8-27B ($0)</div>
          <div><b>SDE-1:</b> Local Scripts (0 tok)</div>
        </div>
      </div>
    </div>
    <div class="health-row" style="font-size:11px;color:#e2e8f0;word-break:break-all;"><span>{_esc(user_email)}</span><a href="/auth/logout" style="color:#fca5a5;">Out</a></div>
    <div class="health-row"><span><span class="h-dot" id="dotOllama"></span>Qwen4 / M6</span><span id="lblOllama">…</span></div>
    <div class="health-row"><span><span class="h-dot" id="dotOmni"></span><a href="http://127.0.0.1:20128" target="_blank" style="color:inherit;">OmniRoute</a></span><span id="lblOmni">…</span></div>
    <div class="health-row"><span><span class="h-dot" id="dotFreeApi"></span><a href="http://127.0.0.1:3001" target="_blank" style="color:inherit;">FreeLLMAPI</a></span><span id="lblFreeApi">…</span></div>
    <div class="health-row"><span><span class="h-dot" id="dotChrome"></span>Chrome MCP</span><span id="lblChrome">…</span></div>
    <div class="health-row"><span><span class="h-dot" id="dotSlack"></span>Slack Bot</span><span id="lblSlack">…</span></div>
  </div>
</aside>

<main class="main"{main_style}>
  {topbar_html}
  {body_html}
</main>

{drawer_html}

<div id="lightboxModal" style="display:none;position:fixed;inset:0;z-index:220;background:rgba(4,7,15,.93);align-items:center;justify-content:center;flex-direction:column;padding:18px;" onclick="if(event.target===this)closeLightbox()">
  <div style="display:flex;gap:10px;margin-bottom:12px;flex-wrap:wrap;justify-content:center;">
    <a id="lbDownload" class="btn btn-primary btn-sm" href="#" download>⬇ Download Image</a>
    <button id="lbEditBtn" class="btn btn-amber btn-sm" style="display:none;" onclick="useLightboxForEdit()">🪄 Use in Image Edit / Vision</button>
    <button class="btn btn-ghost btn-sm" onclick="closeLightbox()">✕ Close</button>
  </div>
  <img id="lbImg" src="" style="max-width:95vw;max-height:82vh;object-fit:contain;border-radius:10px;border:1px solid var(--border);box-shadow:0 20px 60px rgba(0,0,0,.8);">
</div>

<div id="toast" class="toast"></div>

<script>
let _pollTimer = null;
let _wasRunning = false;

function esc(s) {{
  return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
}}
function showToast(msg, isErr=false) {{
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.style.borderColor = isErr ? "#ef4444" : "#22c55e";
  t.classList.add("show");
  clearTimeout(window._tTimer);
  window._tTimer = setTimeout(() => t.classList.remove("show"), 3600);
}}
function toggleConsole(force) {{
  const d = document.getElementById("consoleDrawer");
  if (typeof force === "boolean") d.classList.toggle("open", force);
  else d.classList.toggle("open");
}}
async function apiPost(url, body) {{
  const r = await fetch(url, {{
    method: "POST",
    headers: {{"Content-Type": "application/json"}},
    body: JSON.stringify(body || {{}})
  }});
  const d = await r.json();
  if (!r.ok) {{ showToast(d.error || "Request failed", true); return null; }}
  return d;
}}
async function stopGlobalTask() {{
  await apiPost("/api/stop", {{}});
  showToast("⏹ Stop signal sent");
}}
async function sendAgentPrompt(agentId, inputId, tierId, cwdVal="") {{
  const el = document.getElementById(inputId);
  const tier = document.getElementById(tierId)?.value || "sde3";
  const prompt = (el?.value || "").trim();
  if (!prompt) {{ showToast("Type a prompt first", true); return; }}
  const r = await apiPost("/api/agent/" + agentId + "/prompt", {{prompt, tier, cwd: cwdVal}});
  if (r) {{
    el.value = "";
    showToast("🧠 Isolated [" + agentId + "] running (" + tier.toUpperCase() + ")...");
    toggleConsole(true);
    pollGlobalTask();
  }}
}}
async function pollGlobalTask() {{
  try {{
    const r = await fetch("/api/task");
    if (!r.ok) return;
    const t = await r.json();
    const pill = document.getElementById("statusPill");
    const txt = document.getElementById("statusText");
    const stopBtn = document.getElementById("stopBtn");
    const meta = document.getElementById("consoleMeta");
    const body = document.getElementById("consoleBody");
    if (t.running) {{
      pill.classList.add("running");
      txt.textContent = "⚡ " + (t.label || "Running...");
      stopBtn.style.display = "inline-flex";
      meta.textContent = "Running: " + (t.label || "");
    }} else {{
      pill.classList.remove("running");
      txt.textContent = t.exit_code === 0 ? "Idle — Last run OK" : (t.exit_code !== null && t.exit_code !== undefined ? "Idle — Exit " + t.exit_code : "Idle — Ready");
      stopBtn.style.display = "none";
      meta.textContent = t.label ? ("Done: " + t.label + " (exit " + t.exit_code + ")") : "Idle";
    }}
    if (t.logs && t.logs.length) {{
      body.textContent = t.logs.join("\\n");
      body.scrollTop = body.scrollHeight;
    }}
    if (_wasRunning && !t.running) {{
      showToast(t.exit_code === 0 ? "✅ Finished: " + t.label : "⚠️ Exit " + t.exit_code + ": " + t.label, t.exit_code !== 0);
      if (typeof window.onTaskComplete === "function") window.onTaskComplete();
    }}
    _wasRunning = !!t.running;
    if (t.running) {{
      clearTimeout(_pollTimer);
      _pollTimer = setTimeout(pollGlobalTask, 1500);
    }}
  }} catch (e) {{}}
}}
async function loadSidebarHealth() {{
  try {{
    const r = await fetch("/api/hub");
    if (!r.ok) return;
    const d = await r.json();
    const s = d.system || {{}};
    const setH = (dotId, lblId, ok, okTxt, offTxt) => {{
      const dot = document.getElementById(dotId);
      const lbl = document.getElementById(lblId);
      if (dot) dot.classList.toggle("off", !ok);
      if (lbl) lbl.textContent = ok ? okTxt : offTxt;
    }};
    setH("dotOllama", "lblOllama", s.ollama_ok, s.qwen4_ok ? "Qwen4+3.8" : "M6 GPU", "Off");
    setH("dotOmni", "lblOmni", s.omniroute_ok, ":20128", "Off");
    setH("dotFreeApi", "lblFreeApi", s.freellmapi_ok, ":3001", "Off");
    setH("dotChrome", "lblChrome", s.playwright_ext_ok, "Live", "Off");
    setH("dotSlack", "lblSlack", s.slack_ok, "Live", "Off");
  }} catch (e) {{}}
}}
function _renderBrainUI(prov) {{
  const map = {{gemini: "Gemini", omniroute: "OmniRoute", glm5: "GLM-5 (AWS)", freellmapi: "FreeLLMAPI", claude: "Claude Code", local: "Qwen4 M6"}};
  const nice = map[prov] || prov;
  const lbl = document.getElementById("brainActiveLbl");
  const t3 = document.getElementById("lblTier3");
  if (lbl) lbl.textContent = nice;
  if (t3) t3.textContent = nice;
  ["gemini", "omniroute", "glm5", "freellmapi", "claude", "local"].forEach(k => {{
    const el = document.getElementById("btnBrain" + k.charAt(0).toUpperCase() + k.slice(1));
    if (el) el.classList.toggle("active", prov === k);
  }});
  // Also update any SDE-3 dropdown option label on the current page
  document.querySelectorAll('option[value="sde3"]').forEach(opt => {{
    opt.textContent = "🧠 SDE-3 (" + nice + ")";
  }});
  const chatProvSel = document.getElementById("chatProviderSel");
  if (chatProvSel && chatProvSel.value !== prov) chatProvSel.value = prov;
}}
async function loadBrainState() {{
  try {{
    const r = await fetch("/api/brain");
    if (!r.ok) return;
    const d = await r.json();
    _renderBrainUI(d.active_provider || "gemini");
  }} catch (e) {{}}
}}
async function switchBrain(prov) {{
  const r = await apiPost("/api/brain", {{provider: prov}});
  if (r && r.ok) {{
    _renderBrainUI(r.provider);
    const labelMap = {{claude: "Claude Code", omniroute: "OmniRoute (:20128 OAuth CLI)", glm5: "GLM-5 (AWS Bedrock)", freellmapi: "FreeLLMAPI (:3001, $0)", local: "Local M6 Qwen4-35B ($0)", gemini: "Gemini"}};
    showToast("🧠 Switched SDE-3 Brain → " + (labelMap[r.provider] || r.provider));
  }}
}}
let _lbLocalPath = "";
function openLightbox(src, localPath="") {{
  _lbLocalPath = localPath || "";
  document.getElementById("lbImg").src = src;
  document.getElementById("lbDownload").href = src;
  document.getElementById("lbEditBtn").style.display = _lbLocalPath ? "inline-flex" : "none";
  document.getElementById("lightboxModal").style.display = "flex";
}}
function closeLightbox() {{
  document.getElementById("lightboxModal").style.display = "none";
}}
function useLightboxForEdit() {{
  if (_lbLocalPath) {{
    const ep = document.getElementById("editPath");
    const vp = document.getElementById("visPath");
    if (ep) ep.value = _lbLocalPath;
    if (vp) vp.value = _lbLocalPath;
    closeLightbox();
    showToast("✅ Loaded image into Edit & Vision inputs!");
  }}
}}
async function uploadFileToMac(file, endpoint="/api/upload") {{
  return new Promise((resolve) => {{
    if (!file) {{ resolve(null); return; }}
    const reader = new FileReader();
    reader.onload = async () => {{
      const r = await apiPost(endpoint, {{filename: file.name, content_base64: String(reader.result || "")}});
      resolve(r);
    }};
    reader.onerror = () => {{ showToast("Could not read selected file", true); resolve(null); }};
    reader.readAsDataURL(file);
  }});
}}
loadSidebarHealth();
loadBrainState();
if (document.getElementById("statusPill")) pollGlobalTask();
{extra_js}
</script>
</body>
</html>
"""


def render_hub_page(summary: dict[str, Any], current_user: dict[str, Any] | None = None) -> str:
    cards_html = []
    for a in summary["agents"]:
        aid = a["id"]
        kpi = a.get("kpi", {})
        quick_btn = ""
        if aid == "jobs":
            quick_btn = '<button class="btn btn-success btn-sm" onclick="quickJobsBatch()">⚡ Auto-Apply 5</button>'
        elif aid == "video":
            quick_btn = '<a class="btn btn-purple btn-sm" href="/agent/video">🎬 Create Short</a>'
        elif aid == "appdev":
            quick_btn = '<a class="btn btn-primary btn-sm" href="/agent/appdev">🛠️ Open Kanban</a>'
        elif aid == "social":
            quick_btn = '<a class="btn btn-amber btn-sm" href="/agent/social">📣 Draft Post</a>'
        elif aid == "imaging":
            quick_btn = '<a class="btn btn-purple btn-sm" href="/agent/imaging">🎨 Generate Image</a>'

        tools_pills = " ".join(f'<span class="pill">{_esc(t)}</span>' for t in a.get("tools", [])[:4])
        cards_html.append(
            f"""
            <div class="agent-card">
              <div>
                <div class="agent-head">
                  <div class="agent-title">{_esc(a['name'])}</div>
                </div>
                <div class="muted" style="margin:6px 0 12px;">{_esc(a.get('tagline', ''))}</div>
                <div class="agent-kpi">{_esc(kpi.get('primary', 'Ready'))}</div>
                <div class="muted" style="margin-top:2px;">{_esc(kpi.get('secondary', ''))}</div>
              </div>
              <div>
                <div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:10px;">{tools_pills}</div>
                <div class="agent-actions">
                  {quick_btn}
                  <a class="btn btn-primary btn-sm" href="/chat?agent={_esc(aid)}">💬 Session</a>
                  <a class="btn btn-ghost btn-sm" href="{_esc(a['route'])}">Dashboard →</a>
                </div>
              </div>
            </div>
            """
        )

    feed_rows = "\n".join(
        f'<tr><td><span class="pill">{_esc(f["agent"])}</span></td>'
        f'<td><a href="{_esc(f["route"])}">{_esc(f["title"])}</a></td>'
        f'<td class="muted">{_esc(f["time"])}</td></tr>'
        for f in summary.get("feed", [])
    ) or '<tr><td colspan="3" class="muted">No recent activity yet. Trigger any agent above!</td></tr>'

    agent_opts = "\n".join(
        f'<option value="{_esc(a["id"])}">{_esc(a["icon"])} {_esc(a["name"])} (Isolated)</option>'
        for a in summary["agents"]
    )

    spec_info = summary.get("specialists", {})
    spec_rows_list = []
    for skey, sm in (spec_info.get("specialists") or {}).items():
        ram_badge = (
            '<span class="pill pill-green">🟢 Loaded in M6 RAM</span>'
            if sm.get("currently_in_ram")
            else '<span class="pill">⚪ Standby (0 MB)</span>'
        )
        spec_rows_list.append(
            f'<tr><td><strong>{_esc(sm.get("name", skey))}</strong><div class="muted" style="font-size:11px;">{_esc(sm.get("role", ""))}</div></td>'
            f'<td><code>{_esc(sm.get("active_model", ""))}</code></td>'
            f'<td><span class="pill pill-purple">{_esc(sm.get("agent_id", ""))}</span></td>'
            f'<td>{ram_badge}</td></tr>'
        )
    spec_rows_html = "\n".join(spec_rows_list)
    gpu_note = _esc(spec_info.get("gpu_cap_note", ""))

    body = f"""
    <div class="prompt-box">
      <div class="row" style="justify-content:space-between;">
        <strong style="font-size:13.5px;color:#e9d5ff;">💬 Interactive Multi-Turn Agent Session (Persistent Memory + Live Tools)</strong>
        <div class="row">
          <select id="hubAgent" class="select" style="width:auto;">{agent_opts}</select>
          <a class="btn btn-ghost btn-sm" href="/chat">🗂️ All Sessions →</a>
        </div>
      </div>
      <div class="row">
        <input id="hubPrompt" class="input" style="flex:1;" placeholder="Start or continue a live session (e.g. 'How many jobs in Delhi should I apply to?')..." onkeydown="if(event.key==='Enter') dispatchHubPrompt()">
        <button class="btn btn-purple" onclick="dispatchHubPrompt()">💬 Chat in Session</button>
      </div>
    </div>

    <div class="grid-2">
      <div class="card" style="border-color:rgba(59,130,246,.45);">
        <h2>📱 Global 5G Phone Access ($0/mo HTTPS Tunnel)</h2>
        <div class="muted" style="margin-bottom:8px;">Control all agents &amp; chat sessions from your iPhone anywhere (5G or Wi-Fi) while your Mac mini runs the M6 GPU locally.</div>
        <div id="remoteBox" class="muted">Loading tunnel status…</div>
      </div>
      <div class="card" style="border-color:rgba(14,165,233,.45);">
        <h2>☁️ AWS Bedrock GLM-5 (`zai.glm-5` 744B MoE)</h2>
        <div id="bedrockStatus" class="muted" style="margin-bottom:8px;">Checking AWS Bedrock key…</div>
        <div class="row">
          <input id="bedrockKeyInp" type="password" class="input" style="flex:1;" placeholder="Paste Long-Term AWS Bedrock API Key (ABSKQ...)">
          <button class="btn btn-primary btn-sm" onclick="saveBedrockKey()">Save &amp; Verify</button>
        </div>
      </div>
    </div>

    <div class="grid" style="grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));">
      {"".join(cards_html)}
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between;margin-bottom:8px;">
        <div>
          <h2 style="margin:0;">🧬 24 GB Unified-Memory Specialist Hot-Swap Roster (1 Model Loaded at a Time)</h2>
          <div class="muted" style="font-size:11.5px;margin-top:2px;">{gpu_note}</div>
        </div>
        <button class="btn btn-ghost btn-sm" onclick="apiPost('/api/specialists/unload',{{}}).then(r=>{{if(r){{showToast('🧹 Freed 24GB RAM (evicted: '+(r.evicted.join(', ')||'none')+')');setTimeout(()=>location.reload(),700);}}}})">🧹 Unload Active Model (Free RAM)</button>
      </div>
      <table>
        <thead><tr><th>Specialist Domain</th><th>Purpose-Trained Local Model / Engine</th><th>Agent</th><th>24 GB RAM State</th></tr></thead>
        <tbody>{spec_rows_html}</tbody>
      </table>
    </div>

    <div class="card">
      <h2>⚡ Unified Cross-Agent Activity Feed</h2>
      <table>
        <thead><tr><th>Agent</th><th>Event</th><th>Updated</th></tr></thead>
        <tbody>{feed_rows}</tbody>
      </table>
    </div>
    """

    js = """
    async function dispatchHubPrompt() {
      const aid = document.getElementById("hubAgent").value;
      const prompt = (document.getElementById("hubPrompt").value || "").trim();
      if (!prompt) { location.href = "/chat?agent=" + encodeURIComponent(aid); return; }
      const r = await apiPost("/api/sessions/send", {agent_id: aid, prompt});
      if (r && r.session_id) {
        location.href = "/chat?agent=" + encodeURIComponent(aid) + "&session=" + encodeURIComponent(r.session_id);
      }
    }
    async function loadRemoteAndBedrock() {
      try {
        const rr = await fetch("/api/remote");
        if (rr.ok) {
          const rd = await rr.json();
          const box = document.getElementById("remoteBox");
          if (rd.public_url) {
            const portalHtml = rd.portal_url ? ('<div><b>⭐ Permanent Cloud URL (Never Changes):</b> <a href="' + esc(rd.portal_url) + '" target="_blank">' + esc(rd.portal_url) + '</a></div>') : '';
            const spHtml = rd.splitpulse_url ? ('<div style="margin-top:3px;"><b>💸 SplitPulse Pro Live App:</b> <a href="' + esc(rd.splitpulse_url) + '" target="_blank">' + esc(rd.splitpulse_url) + '</a></div>') : '';
            box.innerHTML = portalHtml +
                            '<div style="margin-top:3px;"><b>💬 Live HTTPS Session Chat:</b> <a href="' + esc(rd.chat_url) + '" target="_blank">' + esc(rd.chat_url) + '</a></div>' +
                            spHtml +
                            '<div style="margin-top:5px;"><b>6-Digit Phone PIN:</b> <code>' + esc(rd.pin) + '</code> <span class="pill pill-green">TLS Encrypted · Offline-Safe</span></div>';
          } else {
            box.innerHTML = '<span>📴 Offline / Local Mode active — works 100% without internet at <code>http://127.0.0.1:8787/chat</code> and Home Wi-Fi <code>http://192.168.68.104:8787/chat</code></span>';
          }
        }
      } catch (e) {}
      try {
        const br = await fetch("/api/bedrock/status");
        if (br.ok) {
          const bd = await br.json();
          const el = document.getElementById("bedrockStatus");
          if (bd.valid) {
            el.innerHTML = '<span class="pill pill-green">✅ Active</span> ' + esc(bd.note);
          } else {
            el.innerHTML = '<span class="pill pill-amber">⚠️ Key Expired</span> ' + esc(bd.note);
          }
        }
      } catch (e) {}
    }
    async function saveBedrockKey() {
      const k = (document.getElementById("bedrockKeyInp").value || "").trim();
      if (!k) { showToast("Paste your AWS Bedrock API key first", true); return; }
      const r = await apiPost("/api/bedrock/key", {key: k});
      if (r) {
        document.getElementById("bedrockKeyInp").value = "";
        showToast(r.valid ? "✅ AWS Bedrock GLM-5 Verified & Active!" : "⚠️ Saved key, check status: " + (r.note || ""), !r.valid);
        loadRemoteAndBedrock();
      }
    }
    async function quickJobsBatch() {
      const r = await apiPost("/api/autopilot", {count: 5, no_login_only: true, discover: false});
      if (r) { showToast("⚡ Started 5 zero-login job applications!"); toggleConsole(true); pollGlobalTask(); }
    }
    loadRemoteAndBedrock();
    window.onTaskComplete = () => setTimeout(() => location.reload(), 900);
    """
    return render_shell("hub", "Universal Command Hub", body, extra_js=js, current_user=current_user)


def render_jobs_embedded_page(current_user: dict[str, Any] | None = None) -> str:
    body = """
    <div class="iframe-wrap">
      <iframe src="/raw/jobs" title="Job Apply Command Center"></iframe>
    </div>
    """
    return render_shell("jobs", "Job Apply Agent", body, embedded=True, current_user=current_user)


def render_video_page(vst: dict[str, Any], current_user: dict[str, Any] | None = None) -> str:
    voice_opts = "\n".join(f'<option value="{_esc(v["id"])}">{_esc(v["label"])}</option>' for v in vst.get("voices", []))
    media_cards = []
    for item in vst.get("items", []):
        kind = item["kind"]
        fname = _esc(item["filename"])
        fpath = _esc(item["file_path"])
        if kind in ("short", "reel", "video") and item.get("exists"):
            player = f'<video controls preload="metadata" src="/media/video/{fname}"></video>'
            social_btn = f'<a class="btn btn-amber btn-sm" href="/agent/social?media={fpath}&title={_esc(item["title"])}">📤 Send to Social</a>'
        elif kind == "audio" and item.get("exists"):
            player = f'<audio controls src="/media/audio/{fname}"></audio>'
            social_btn = ""
        else:
            player = '<div style="padding:20px;text-align:center;color:var(--muted);">🎞️ CapCut Draft / Project</div>'
            social_btn = ""
        media_cards.append(
            f"""
            <div class="media-card">
              {player}
              <div class="media-info">
                <div style="font-weight:700;color:#fff;font-size:13.5px;">{_esc(item['title'])}</div>
                <div class="row">
                  <span class="pill pill-purple">{_esc(item['engine'])}</span>
                  <span class="pill">{item.get('duration_sec', 0)}s</span>
                  <span class="pill">{_esc(item.get('aspect', ''))}</span>
                </div>
                <div class="muted" style="font-size:11px;">{_esc(item.get('created_at', ''))}</div>
                <div class="row" style="margin-top:4px;">{social_btn}</div>
              </div>
            </div>
            """
        )

    body = f"""
    <div class="grid">
      <div class="card"><div class="kpi-label">Rendered Videos</div><div class="kpi-value" style="color:var(--purple);">{vst['videos']}</div></div>
      <div class="card"><div class="kpi-label">Edge-TTS Voiceovers</div><div class="kpi-value" style="color:var(--primary);">{vst['audios']}</div></div>
      <div class="card"><div class="kpi-label">CapCut Drafts</div><div class="kpi-value" style="color:var(--amber);">{vst['capcuts']}</div></div>
      <div class="card"><div class="kpi-label">Active Engines</div><div style="margin-top:8px;display:flex;gap:5px;flex-wrap:wrap;">
        <span class="pill pill-green">Qwen3.8 Story</span><span class="pill pill-green">FreeVideo H3</span><span class="pill pill-green">MLX Z-Image</span><span class="pill pill-green">HyperFrames</span><span class="pill pill-green">Edge-TTS</span><span class="pill pill-green">FFmpeg</span><span class="pill pill-green">MLX-Whisper</span>
      </div></div>
    </div>

    <div class="card col" style="margin-bottom:18px;border-color:rgba(168,85,247,.55);background:linear-gradient(145deg,#1c1638 0%,#152035 100%);">
      <div class="row" style="justify-content:space-between;">
        <h2 style="margin:0;">🎬 Autonomous Story → Multi-Scene AI Video, Images &amp; Social Drafts</h2>
        <span class="pill pill-purple">Qwen3.8-27B Twin-Turbo → M6 MLX / FreeVideo H3 → Karaoke MP4 → Social Drafts</span>
      </div>
      <div class="muted">Paste any story, fable, tech breakdown, or idea. Stage 1 breaks it into structured visual scenes (`Qwen3.8-27B Twin-Turbo` / `Qwen4`), Stage 2 evicts LLMs from 24 GB RAM &amp; generates per-scene 9:16 visuals, Stage 3 adds neural voiceover + active-word Hormozi captions, and Stage 4 renders `1080x1920` MP4 + stages ready-to-upload drafts in Social Hub!</div>
      <textarea id="storyText" class="textarea" style="min-height:84px;" placeholder="e.g. 'A lone engineer in Noida loses internet during a storm, boots his 24GB Apple Silicon local AI cluster offline, and wakes up to 3 finished apps and 12 job applications ready to ship...'"></textarea>
      <div class="row">
        <select id="storyScenes" class="select" style="width:140px;">
          <option value="3">3 Scenes (~60s render)</option>
          <option value="4" selected>4 Scenes (~85s render)</option>
          <option value="5">5 Scenes</option>
          <option value="6">6 Scenes</option>
        </select>
        <select id="storyEngine" class="select" style="width:265px;">
          <option value="wan22-turbo">🎥 Wan 2.2 TI2V-5B Turbo (Uncensored Real Motion)</option>
          <option value="mlx-cinema">⚡ Apple MLX Cinema (Z-Image 4-bit + Fast Motion)</option>
          <option value="freevideo-h3">🎞️ FreeVideo MiniMax H3 (:8188 Agent API)</option>
        </select>
        <select id="storyStyle" class="select" style="flex:1;min-width:210px;">
          <option value="cinematic dark moody neo-noir digital illustration, dramatic rim lighting, rich contrast">Neo-Noir Cinematic Illustration</option>
          <option value="photorealistic 35mm cinema still, anamorphic bokeh, volumetric golden hour lighting, ultra detailed">Photorealistic 35mm Cinema</option>
          <option value="studio ghibli & makoto shinkai inspired anime film frame, lush atmospheric lighting, vibrant skies">Anime Film Aesthetic</option>
          <option value="dark futuristic cyberpunk sci-fi concept art, glowing emerald & cyan neon reflections, unreal engine 5">Cyberpunk Sci-Fi Concept</option>
        </select>
        <select id="storyVoice" class="select" style="width:190px;">{voice_opts}</select>
      </div>
      <div class="row" style="justify-content:space-between;">
        <label class="row" style="font-size:12.5px;color:#cbd5e1;"><input type="checkbox" id="storySocial" checked> Auto-stage ready-to-upload drafts in Social Publisher (Instagram Reels + YouTube Shorts)</label>
        <button class="btn btn-purple" onclick="genStoryReel()">🚀 Break Story &amp; Render Multi-Scene Reel ($0 Local M6)</button>
      </div>
    </div>

    <div class="card col" style="margin-bottom:18px;border-color:rgba(236,72,153,.55);background:linear-gradient(145deg,#24132e 0%,#141f35 100%);">
      <div class="row" style="justify-content:space-between;">
        <h2 style="margin:0;">🎥 Uncensored Neural Video Generator (Wan 2.2 TI2V-5B Turbo · Apple Metal)</h2>
        <span class="pill pill-green">Apache-2.0 Open Weights · 100% Uncensored · Text-to-Video &amp; Image-to-Video</span>
      </div>
      <div class="muted">Generates real 3D camera &amp; subject motion locally on your M6 GPU via `stable-diffusion.cpp` Metal (`Wan2_2-TI2V-5B-Turbo-Q4_0` + `UMT5-XXL`). Choose <b>Auto-Keyframe + I2V</b> for ultra-sharp visual fidelity (`Z-Image-Turbo` renders the first frame, then `Wan 2.2` animates it!), or upload any photo from your phone/Mac to animate it.</div>
      <textarea id="wanPrompt" class="textarea" placeholder="e.g. 'Cinematic handheld shot of a lone biker walking through neon-lit rain in Tokyo alley at night, steam rising from wet asphalt, dramatic volumetric reflections, 35mm film'"></textarea>
      <div class="row">
        <select id="wanMode" class="select" style="width:255px;" onchange="document.getElementById('wanImgRow').style.display=(this.value==='custom-i2v'?'flex':'none')">
          <option value="auto-i2v">✨ Auto Z-Image Keyframe → Wan 2.2 I2V (Sharpest)</option>
          <option value="t2v">🎥 Direct Text-to-Video (Pure Wan 2.2 T2V)</option>
          <option value="custom-i2v">🖼️ Animate Uploaded / Existing Image (I2V)</option>
        </select>
        <select id="wanAspect" class="select" style="width:155px;">
          <option value="9:16">9:16 Vertical Reel</option>
          <option value="16:9">16:9 Widescreen</option>
          <option value="1:1">1:1 Square</option>
        </select>
        <select id="wanFrames" class="select" style="width:185px;">
          <option value="17">17 Frames (~1.1s Fast)</option>
          <option value="33" selected>33 Frames (~2.1s Standard)</option>
          <option value="49">49 Frames (~3.1s Long)</option>
        </select>
        <button class="btn btn-purple" onclick="genWanVideo()">🎥 Generate AI Motion Video ($0)</button>
      </div>
      <div id="wanImgRow" class="row" style="display:none;">
        <input id="wanImgPath" class="input" style="flex:1;" placeholder="Image path or upload from phone/Mac...">
        <label class="btn btn-ghost btn-sm" style="cursor:pointer;">
          📱 Upload Photo
          <input type="file" accept="image/*" style="display:none;" onchange="uploadFileToMac(this.files[0]).then(r=>{{if(r){{document.getElementById('wanImgPath').value=r.local_path;showToast('✅ Photo uploaded!');}}}})">
        </label>
      </div>
    </div>

    <div class="prompt-box">
      <div class="row" style="justify-content:space-between;">
        <strong style="font-size:13px;color:#e9d5ff;">🎬 Isolated Video Agent Prompt (Loads ONLY Video + HyperFrames Skills)</strong>
        <select id="vidTier" class="select" style="width:auto;">
          <option value="sde3">🧠 SDE-3 (Antigravity SDK)</option>
          <option value="sde2">🤖 SDE-2 (M6 Qwen3.6, $0)</option>
        </select>
      </div>
      <div class="row">
        <input id="vidPrompt" class="input" style="flex:1;" placeholder="e.g. 'Create a 30s HyperFrames motion-graphics explainer comparing Redis vs Kafka with Indian English voiceover'..." onkeydown="if(event.key==='Enter') sendAgentPrompt('video','vidPrompt','vidTier')">
        <button class="btn btn-purple" onclick="sendAgentPrompt('video','vidPrompt','vidTier')">▶ Run Video Agent</button>
      </div>
    </div>

    <div class="grid-2">
      <div class="card col">
        <h2>✨ Topic → AI Short (HyperFrames + Edge-TTS)</h2>
        <input id="shortTopic" class="input" placeholder="Topic (e.g. How System Design Caching Works in 20 Seconds)">
        <textarea id="shortScript" class="textarea" placeholder="Optional custom script (leave blank to auto-write with local M6 Ollama)..."></textarea>
        <div class="row">
          <select id="shortVoice" class="select" style="flex:1;">{voice_opts}</select>
          <select id="shortAspect" class="select" style="width:150px;">
            <option value="9:16">9:16 Short / Reel</option>
            <option value="16:9">16:9 YouTube</option>
          </select>
        </div>
        <button class="btn btn-purple" onclick="genShort()">🎬 Render HyperFrames MP4 (0 Cloud Tokens)</button>
      </div>

      <div class="card col">
        <h2>✂️ Raw Video / URL → Viral Reel (FFmpeg + MLX-Whisper)</h2>
        <input id="reelInput" class="input" placeholder="Local .mp4 path OR YouTube/Instagram URL (yt-dlp)...">
        <input id="reelTitle" class="input" placeholder="Optional project title">
        <div class="row">
          <select id="reelStyle" class="select" style="flex:1;">
            <option value="crop">9:16 Center Crop + Hormozi Captions</option>
            <option value="fit-blur">9:16 Fit-Blur Background + Captions</option>
          </select>
          <label class="row" style="font-size:12px;color:var(--muted);"><input type="checkbox" id="reelTrim" checked> Cut Silence</label>
        </div>
        <div class="row">
          <button class="btn btn-primary" onclick="genReel()">✂️ Render 9:16 Reel</button>
          <button class="btn btn-ghost" onclick="genCapcut()">🎞️ Export CapCut Draft</button>
        </div>

        <hr style="border:none;border-top:1px solid var(--border);margin:8px 0;">
        <h3>🔊 Instant Neural Voiceover (Edge-TTS)</h3>
        <div class="row">
          <input id="ttsText" class="input" style="flex:1;" placeholder="Type text to synthesize free MP3 + SRT...">
          <button class="btn btn-success btn-sm" onclick="genTts()">🔊 Generate MP3</button>
        </div>
      </div>
    </div>

    <div class="card">
      <h2>🎞️ Rendered Media Library ({len(vst.get('items', []))})</h2>
      <div class="media-grid">
        {"".join(media_cards) or '<div class="muted">No renders yet — try generating your first HyperFrames + Edge-TTS Short above!</div>'}
      </div>
    </div>
    """

    js = """
    async function genWanVideo() {
      const prompt = document.getElementById("wanPrompt").value.trim();
      if (!prompt) { showToast("Enter a video motion prompt first", true); return; }
      const mode = document.getElementById("wanMode").value;
      const image = mode === "custom-i2v" ? document.getElementById("wanImgPath").value.trim() : "";
      if (mode === "custom-i2v" && !image) { showToast("Upload or enter an image to animate", true); return; }
      const r = await apiPost("/api/agent/video/wan", {
        prompt,
        aspect: document.getElementById("wanAspect").value,
        frames: parseInt(document.getElementById("wanFrames").value || "33", 10),
        steps: 4,
        auto_keyframe: mode === "auto-i2v",
        image
      });
      if (r) { showToast("🎥 Generating uncensored Wan 2.2 motion video on M6 Metal..."); toggleConsole(true); pollGlobalTask(); }
    }
    async function genStoryReel() {
      const story = document.getElementById("storyText").value.trim();
      if (!story) { showToast("Enter a story, fable, or idea first", true); return; }
      const r = await apiPost("/api/agent/video/story", {
        story,
        scenes: parseInt(document.getElementById("storyScenes").value || "4", 10),
        engine: document.getElementById("storyEngine").value,
        style: document.getElementById("storyStyle").value,
        voice: document.getElementById("storyVoice").value,
        auto_social: document.getElementById("storySocial").checked
      });
      if (r) { showToast("🎬 Story Director breaking scenes & rendering 9:16 Reel..."); toggleConsole(true); pollGlobalTask(); }
    }
    async function genShort() {
      const topic = document.getElementById("shortTopic").value.trim();
      if (!topic) { showToast("Enter a topic first", true); return; }
      const r = await apiPost("/api/agent/video/short", {
        topic,
        script: document.getElementById("shortScript").value.trim(),
        voice: document.getElementById("shortVoice").value,
        aspect: document.getElementById("shortAspect").value
      });
      if (r) { showToast("🎬 Rendering HyperFrames + Edge-TTS Short..."); toggleConsole(true); pollGlobalTask(); }
    }
    async function genReel() {
      const input = document.getElementById("reelInput").value.trim();
      if (!input) { showToast("Enter a local .mp4 path or URL", true); return; }
      const r = await apiPost("/api/agent/video/reel", {
        input,
        title: document.getElementById("reelTitle").value.trim(),
        style: document.getElementById("reelStyle").value,
        trim_silence: document.getElementById("reelTrim").checked
      });
      if (r) { showToast("✂️ Rendering 9:16 Reel with MLX-Whisper..."); toggleConsole(true); pollGlobalTask(); }
    }
    async function genCapcut() {
      const input = document.getElementById("reelInput").value.trim();
      if (!input) { showToast("Enter a local .mp4 path", true); return; }
      const r = await apiPost("/api/agent/video/capcut", {input, name: document.getElementById("reelTitle").value.trim()});
      if (r) { showToast("🎞️ Exporting CapCut Draft..."); toggleConsole(true); pollGlobalTask(); }
    }
    async function genTts() {
      const text = document.getElementById("ttsText").value.trim();
      if (!text) { showToast("Type voiceover text first", true); return; }
      const r = await apiPost("/api/agent/video/tts", {text, voice: document.getElementById("shortVoice").value});
      if (r) { showToast("🔊 Generating Edge-TTS MP3..."); toggleConsole(true); pollGlobalTask(); }
    }
    window.onTaskComplete = () => setTimeout(() => location.reload(), 900);
    """
    return render_shell("video", "🎬 Video & Reels Studio", body, extra_js=js, current_user=current_user)


def render_appdev_page(dst: dict[str, Any], current_user: dict[str, Any] | None = None) -> str:
    projs = dst.get("projects", [])
    proj_opts = "\n".join(f'<option value="{_esc(p["name"])}" data-path="{_esc(p["path"])}">{_esc(p["name"])} ({_esc(p["git"]["branch"])})</option>' for p in projs)

    proj_cards = []
    for p in projs:
        g = p["git"]
        dirty_badge = f'<span class="pill pill-amber">{g["dirty"]} modified</span>' if g["dirty"] else '<span class="pill pill-green">clean</span>'
        proj_cards.append(
            f"""
            <div class="card">
              <div class="row" style="justify-content:space-between;">
                <strong style="color:#fff;font-size:14px;">📁 {_esc(p['name'])}</strong>
                {dirty_badge}
              </div>
              <div class="muted" style="font-size:11.5px;margin:4px 0 8px;">{_esc(p['description'] or p['path'])}</div>
              <div class="row" style="margin-bottom:8px;">
                <span class="pill">branch: {_esc(g['branch'])}</span>
                <button class="btn btn-ghost btn-sm" onclick="runTests('{_esc(p['name'])}')">🧪 Run Tests</button>
              </div>
              <div class="muted" style="font-size:11px;font-family:ui-monospace,Menlo,monospace;">
                {"<br>".join(_esc(c) for c in g.get("commits", [])[:2]) or "No git commits yet"}
              </div>
            </div>
            """
        )

    cols_meta = [("todo", "📋 Todo"), ("building", "🔨 Building"), ("testing", "🧪 Testing"), ("done", "✅ Done")]
    kanban_cols = []
    for st_key, st_lbl in cols_meta:
        items = [t for t in dst.get("tasks", []) if t["status"] == st_key]
        cards = []
        for t in items:
            tid = t["id"]
            cards.append(
                f"""
                <div class="k-card">
                  <div class="k-title">{_esc(t['title'])}</div>
                  <div class="k-meta">📁 {_esc(t['project_name'])} • #{tid}</div>
                  <div class="row">
                    <button class="btn btn-primary btn-sm" onclick="runKanbanTask({tid}, 'sde2')">🤖 SDE-2 ($0)</button>
                    <button class="btn btn-purple btn-sm" onclick="runKanbanTask({tid}, 'sde3')">🧠 SDE-3</button>
                    {"<button class='btn btn-success btn-sm' onclick=\"moveTask(" + str(tid) + ", 'done')\">✓</button>" if st_key != "done" else ""}
                  </div>
                </div>
                """
            )
        kanban_cols.append(
            f'<div class="k-col"><div class="k-col-head"><span>{st_lbl}</span><span>{len(items)}</span></div>{"".join(cards) or "<div class=muted>Empty</div>"}</div>'
        )

    body = f"""
    <div class="prompt-box">
      <div class="row" style="justify-content:space-between;">
        <strong style="font-size:13px;color:#e9d5ff;">🛠️ Isolated App Dev Prompt (SDE-3 Architect → SDE-2 M6 Qwen3.6-27B → SDE-1 Tests)</strong>
        <div class="row">
          <select id="devProj" class="select" style="width:auto;">{proj_opts}</select>
          <select id="devTier" class="select" style="width:auto;">
            <option value="sde2">🤖 SDE-2 (Local M6 Qwen3.6-27B, $0)</option>
            <option value="sde3">🧠 SDE-3 (Antigravity SDK)</option>
          </select>
        </div>
      </div>
      <div class="row">
        <input id="devPrompt" class="input" style="flex:1;" placeholder="Describe a feature, bug fix, or new app to build in the selected repo..." onkeydown="if(event.key==='Enter') runDevPrompt()">
        <button class="btn btn-primary" onclick="runDevPrompt()">▶ Build</button>
      </div>
    </div>

    <div class="grid">{"".join(proj_cards)}</div>

    <div class="card" style="margin-bottom:18px;">
      <h2>📋 Vibe-Kanban Task Board</h2>
      <div class="row" style="margin-bottom:12px;">
        <select id="taskProj" class="select" style="width:180px;">{proj_opts}</select>
        <input id="taskTitle" class="input" style="flex:1;min-width:180px;" placeholder="New task title (e.g. Add dark-mode export button)">
        <input id="taskSpec" class="input" style="flex:2;min-width:220px;" placeholder="Implementation prompt / acceptance criteria...">
        <button class="btn btn-success" onclick="createTask()">➕ Add Task</button>
      </div>
      <div class="kanban">{"".join(kanban_cols)}</div>
    </div>

    <div class="card">
      <h2>➕ Register or Create New App Workspace</h2>
      <div class="row">
        <input id="newProjName" class="input" style="width:180px;" placeholder="Repo name (e.g. my-saas)">
        <input id="newProjPath" class="input" style="flex:1;" placeholder="/Users/amanpareek/Desktop/my-saas">
        <input id="newProjDesc" class="input" style="flex:1;" placeholder="Short description">
        <label class="row" style="font-size:12px;color:var(--muted);"><input type="checkbox" id="newProjCreate" checked> Create folder + git init</label>
        <button class="btn btn-primary" onclick="registerProject()">➕ Add Repo</button>
      </div>
    </div>
    """

    js = """
    function runDevPrompt() {
      const sel = document.getElementById("devProj");
      const cwd = sel.options[sel.selectedIndex]?.dataset?.path || "";
      sendAgentPrompt("appdev", "devPrompt", "devTier", cwd);
    }
    async function createTask() {
      const title = document.getElementById("taskTitle").value.trim();
      const prompt = document.getElementById("taskSpec").value.trim() || title;
      if (!title) { showToast("Enter task title", true); return; }
      const r = await apiPost("/api/agent/appdev/task", {
        project_name: document.getElementById("taskProj").value,
        title, prompt
      });
      if (r) { showToast("✅ Added to Kanban!"); location.reload(); }
    }
    async function runKanbanTask(tid, tier) {
      const r = await apiPost("/api/agent/appdev/run-task", {task_id: tid, tier});
      if (r) { showToast("🔨 Running task #" + tid + " via " + tier.toUpperCase() + "..."); toggleConsole(true); pollGlobalTask(); }
    }
    async function moveTask(tid, status) {
      const r = await apiPost("/api/agent/appdev/move-task", {task_id: tid, status});
      if (r) location.reload();
    }
    async function runTests(proj) {
      const r = await apiPost("/api/agent/appdev/test", {project_name: proj});
      if (r) { showToast("🧪 Running tests for " + proj + "..."); toggleConsole(true); pollGlobalTask(); }
    }
    async function registerProject() {
      const name = document.getElementById("newProjName").value.trim();
      const path = document.getElementById("newProjPath").value.trim();
      if (!name || !path) { showToast("Enter name and path", true); return; }
      const r = await apiPost("/api/agent/appdev/project", {
        name, path,
        description: document.getElementById("newProjDesc").value.trim(),
        create_dir: document.getElementById("newProjCreate").checked
      });
      if (r) { showToast("📁 Registered " + name); location.reload(); }
    }
    window.onTaskComplete = () => setTimeout(() => location.reload(), 900);
    """
    return render_shell("appdev", "🛠️ App Dev Studio", body, extra_js=js, current_user=current_user)


def render_social_page(
    sst: dict[str, Any],
    video_items: list[dict[str, Any]],
    prefill_media: str = "",
    prefill_title: str = "",
    current_user: dict[str, Any] | None = None,
) -> str:
    ch = sst.get("channels", {})
    ch_cards = []
    labels = [("youtube", "📺 YouTube Shorts"), ("instagram", "📸 Instagram Reels"), ("linkedin", "💼 LinkedIn"), ("postiz", "🗓️ Postiz (30+ Channels)")]
    for key, name in labels:
        info = ch.get(key, {})
        ok = info.get("ready")
        badge = '<span class="pill pill-green">Connected</span>' if ok else '<span class="pill">Optional</span>'
        ch_cards.append(f'<div class="card"><div class="row" style="justify-content:space-between;"><strong>{name}</strong>{badge}</div><div class="muted" style="margin-top:6px;font-size:11.5px;">{_esc(info.get("mode",""))}</div></div>')

    media_opts = ['<option value="">(None — text post or select rendered MP4)</option>']
    for v in video_items:
        if v.get("kind") in ("short", "reel", "video") and v.get("exists"):
            sel = " selected" if prefill_media and v["file_path"] == prefill_media else ""
            media_opts.append(f'<option value="{_esc(v["file_path"])}"{sel}>{_esc(v["title"])} ({v.get("duration_sec",0)}s)</option>')

    post_rows = []
    for p in sst.get("posts", []):
        pid = p["id"]
        post_rows.append(
            f'<tr><td>#{pid}</td><td><span class="pill pill-amber">{_esc(p["platform"])}</span></td>'
            f'<td><strong>{_esc(p["title"])}</strong><div class="muted" style="font-size:11px;">{_esc(p["caption"][:90])}</div></td>'
            f'<td><span class="pill">{_esc(p["status"])}</span></td>'
            f'<td><button class="btn btn-primary btn-sm" onclick="openStudio({pid})">🚀 Open in Studio (Draft Safe)</button></td></tr>'
        )

    body = f"""
    <div class="grid">{"".join(ch_cards)}</div>

    <div class="prompt-box">
      <div class="row" style="justify-content:space-between;">
        <strong style="font-size:13px;color:#e9d5ff;">📣 Isolated Social Agent Prompt (Loads ONLY Social Publishing Skills)</strong>
        <select id="socTier" class="select" style="width:auto;">
          <option value="sde3">🧠 SDE-3 (Antigravity SDK)</option>
          <option value="sde2-fast">⚡ SDE-2 Fast (M6 Qwen 9B, $0)</option>
        </select>
      </div>
      <div class="row">
        <input id="socPrompt" class="input" style="flex:1;" placeholder="e.g. 'Write a 3-part LinkedIn + YouTube Shorts launch thread for my local AI agent OS'..." onkeydown="if(event.key==='Enter') sendAgentPrompt('social','socPrompt','socTier')">
        <button class="btn btn-amber" onclick="sendAgentPrompt('social','socPrompt','socTier')">▶ Run Social Agent</button>
      </div>
    </div>

    <div class="card col" style="margin-bottom:18px;">
      <h2>✍️ Draft-First Multi-Platform Composer</h2>
      <div class="row">
        <select id="socPlatform" class="select" style="width:190px;">
          <option value="youtube">📺 YouTube Shorts</option>
          <option value="instagram">📸 Instagram Reels</option>
          <option value="linkedin">💼 LinkedIn</option>
        </select>
        <select id="socMedia" class="select" style="flex:1;">{"".join(media_opts)}</select>
        <button class="btn btn-purple" onclick="aiCopy()">✨ AI Write Hook &amp; Hashtags ($0)</button>
      </div>
      <input id="socTitle" class="input" value="{_esc(prefill_title)}" placeholder="Title / Hook">
      <textarea id="socCaption" class="textarea" placeholder="Caption / Description..."></textarea>
      <input id="socTags" class="input" placeholder="#ai #coding #automation #shorts">
      <div class="row">
        <button class="btn btn-success" onclick="savePost(false)">💾 Save Draft</button>
        <button class="btn btn-primary" onclick="savePost(true)">🚀 Save &amp; Open Studio in Chrome (Draft Safe)</button>
      </div>
    </div>

    <div class="card">
      <h2>📬 Drafts &amp; Publishing Queue ({len(sst.get('posts', []))})</h2>
      <table>
        <thead><tr><th>ID</th><th>Platform</th><th>Post</th><th>Status</th><th>Action</th></tr></thead>
        <tbody>{"".join(post_rows) or '<tr><td colspan="5" class="muted">No drafts yet. Create one above or send a video from Video Studio!</td></tr>'}</tbody>
      </table>
    </div>
    """

    js = """
    async function aiCopy() {
      const topic = document.getElementById("socTitle").value.trim() || "Local AI Coding & Video Agent on Apple Silicon";
      const platform = document.getElementById("socPlatform").value;
      showToast("✨ Writing hook & hashtags on M6 Ollama ($0)...");
      const r = await apiPost("/api/agent/social/generate-copy", {topic, platform});
      if (r) {
        document.getElementById("socTitle").value = r.title || topic;
        document.getElementById("socCaption").value = r.caption || "";
        document.getElementById("socTags").value = r.hashtags || "";
        showToast("✅ Generated platform copy!");
      }
    }
    async function savePost(openAfter) {
      const title = document.getElementById("socTitle").value.trim();
      const caption = document.getElementById("socCaption").value.trim() || title;
      if (!title) { showToast("Enter a title first", true); return; }
      const r = await apiPost("/api/agent/social/post", {
        platform: document.getElementById("socPlatform").value,
        title, caption,
        hashtags: document.getElementById("socTags").value.trim(),
        media_path: document.getElementById("socMedia").value
      });
      if (r && r.ok) {
        if (openAfter) {
          await openStudio(r.id);
        } else {
          showToast("💾 Saved draft #" + r.id);
          location.reload();
        }
      }
    }
    async function openStudio(pid) {
      const r = await apiPost("/api/agent/social/open-studio", {post_id: pid});
      if (r) { showToast("🚀 Opening Studio in Chrome + copied caption to clipboard!"); toggleConsole(true); pollGlobalTask(); }
    }
    """
    return render_shell("social", "📣 Social Publisher", body, extra_js=js, current_user=current_user)


def render_imaging_page(ist: dict[str, Any], current_user: dict[str, Any] | None = None) -> str:
    gallery = []
    for it in ist.get("items", []):
        kind = it.get("kind", "generate")
        fname = it.get("filename", "")
        fpath_raw = it.get("file_path", "")
        badge_cls = "pill-green" if kind == "generate" else ("pill-amber" if kind == "edit" else "pill-purple")
        img_url = f"/media/imaging/{_esc(fname)}"
        img_tag = (
            f'<img src="{img_url}" style="width:100%;max-height:260px;object-fit:cover;background:#000;cursor:zoom-in;" loading="lazy" onclick="openLightbox(\'{img_url}\', \'{_esc(fpath_raw)}\')" title="Click for full screen">'
            if kind in ("generate", "edit") and fname
            else ""
        )
        analysis_html = (
            f'<div style="font-size:12px;color:#cbd5e1;background:#0a1020;padding:8px;border-radius:6px;max-height:140px;overflow:auto;white-space:pre-wrap;">{_esc(it.get("result_text", ""))}</div>'
            if it.get("result_text")
            else ""
        )
        full_btn = (
            f'<button class="btn btn-ghost btn-sm" onclick="openLightbox(\'{img_url}\', \'{_esc(fpath_raw)}\')">⛶ Full</button>'
            if kind in ("generate", "edit") and fname
            else ""
        )
        use_edit_btn = (
            f'<button class="btn btn-ghost btn-sm" onclick="document.getElementById(\'editPath\').value=\'{_esc(fpath_raw)}\';document.getElementById(\'visPath\').value=\'{_esc(fpath_raw)}\';showToast(\'Selected image for Edit / Vision!\')">🪄 Edit</button>'
            if fpath_raw
            else ""
        )
        delete_btn = (
            f'<button class="btn btn-danger btn-sm" onclick="deleteImagingItem({int(it.get("id", 0))})">🗑️</button>'
            if it.get("id")
            else ""
        )
        gallery.append(
            f"""
            <div class="media-card">
              {img_tag}
              <div class="media-info">
                <div class="row" style="justify-content:space-between;">
                  <span class="pill {badge_cls}">{_esc(kind.upper())} · {_esc(it.get('engine', ''))}</span>
                  <span class="muted" style="font-size:11px;">{_esc(it.get('duration_sec', 0))}s</span>
                </div>
                <div style="font-size:13px;font-weight:600;">{_esc(it.get('prompt', ''))}</div>
                {analysis_html}
                <div class="row" style="margin-top:6px;gap:6px;">{full_btn}{use_edit_btn}{delete_btn}</div>
              </div>
            </div>
            """
        )

    body = f"""
    <div class="grid" style="grid-template-columns: repeat(auto-fit, minmax(310px, 1fr));">
      <div class="card">
        <h2>🎨 Generate Image (Apple MLX Hot-Swap)</h2>
        <div class="muted" style="margin-bottom:10px;">Evicts LLMs from 24GB RAM → renders locally on M6 GPU ($0).</div>
        <select id="imgEngine" class="select" style="margin-bottom:8px;">
          <option value="z-image">⚡ Z-Image Turbo 4-bit (~6 GB RAM · Uncensored &amp; Fast)</option>
          <option value="flux2">✨ FLUX.2 Klein 4B 4-bit (~8 GB RAM · High Detail)</option>
        </select>
        <textarea id="imgPrompt" class="textarea" placeholder="Sleek dark obsidian fintech app icon with glowing emerald rupee symbol, 3D glassmorphism, studio lighting..."></textarea>
        <div class="row" style="margin-top:8px;">
          <select id="imgSize" class="select" style="width:auto;">
            <option value="768x768">768 × 768 (Square)</option>
            <option value="1024x1024">1024 × 1024 (HD Square)</option>
            <option value="576x1024">576 × 1024 (9:16 Reel Cover)</option>
            <option value="1024x576">1024 × 576 (16:9 YouTube Thumb)</option>
          </select>
          <button class="btn btn-purple" onclick="genImg()">🎨 Render on M6 GPU</button>
        </div>
      </div>

      <div class="card">
        <h2>🪄 Edit Existing Image (Z-Image 4-bit + FLUX.3 + Qwen)</h2>
        <div class="muted" style="margin-bottom:8px;">Upload from your iPhone/Mac or pick any gallery image below.</div>
        <select id="editEngine" class="select" style="margin-bottom:8px;" onchange="document.getElementById('strengthWrap').style.display=(this.value==='z-image'?'flex':'none')">
          <option value="z-image">⚡ Z-Image Turbo 4-bit (Fast Uncensored Img2Img Restyle)</option>
          <option value="flux2-edit">✨ FLUX.2 Klein Edit 4-bit (Surgical Instruction Edit)</option>
          <option value="flux3-edit">🚀 FLUX.3 Edit 4-bit (Next-Gen Instruction Edit)</option>
          <option value="qwen-edit">🧠 Qwen-Image 2.1 Edit 4-bit (Scene &amp; Text Edit)</option>
        </select>
        <div class="row" style="margin-bottom:8px;">
          <input id="editPath" class="input" style="flex:1;" placeholder="Upload photo or select from gallery...">
          <label class="btn btn-ghost btn-sm" style="cursor:pointer;">
            📱 Upload Photo
            <input type="file" accept="image/*" style="display:none;" onchange="uploadFileToMac(this.files[0]).then(r=>{{if(r){{document.getElementById('editPath').value=r.local_path;document.getElementById('visPath').value=r.local_path;showToast('✅ Photo uploaded from device!');}}}})">
          </label>
        </div>
        <div id="strengthWrap" class="row" style="margin-bottom:8px;font-size:12px;color:var(--muted);">
          <span>Z-Image Edit Strength:</span>
          <input id="editStrength" type="range" min="0.25" max="0.90" step="0.05" value="0.65" style="flex:1;" oninput="document.getElementById('strVal').textContent=this.value">
          <code id="strVal">0.65</code>
        </div>
        <textarea id="editPrompt" class="textarea" placeholder="Describe the restyled scene or edit instruction (e.g. 'Cyberpunk neon night rain version, glowing reflections')..."></textarea>
        <div class="row" style="margin-top:8px;">
          <button class="btn btn-amber" onclick="editImg()">🪄 Run Local Image Edit</button>
        </div>
      </div>

      <div class="card">
        <h2>👁️ Vision QA &amp; OCR Specialist (Qwen3-VL 8B)</h2>
        <div class="muted" style="margin-bottom:10px;">Upload any screenshot, receipt, or form from phone/Mac for local GPU OCR &amp; inspection.</div>
        <div class="row" style="margin-bottom:8px;">
          <input id="visPath" class="input" style="flex:1;" placeholder="Upload photo or enter image path...">
          <label class="btn btn-ghost btn-sm" style="cursor:pointer;">
            📱 Upload
            <input type="file" accept="image/*" style="display:none;" onchange="uploadFileToMac(this.files[0]).then(r=>{{if(r){{document.getElementById('visPath').value=r.local_path;showToast('✅ Image uploaded for Vision QA!');}}}})">
          </label>
        </div>
        <textarea id="visPrompt" class="textarea" placeholder="Audit this UI screenshot: extract the KPI numbers and flag any visual clipping or contrast issues."></textarea>
        <div class="row" style="margin-top:8px;">
          <button class="btn btn-primary" onclick="inspectImg()">👁️ Run Vision Specialist</button>
        </div>
      </div>
    </div>

    <div class="card">
      <h2 style="display:flex;align-items:center;justify-content:space-between;">
        <span>🖼️ Local Gallery &amp; Vision Audit History ({len(ist.get('items', []))}) — Tap any image for Full Screen</span>
        <button class="btn btn-danger btn-sm" onclick="clearAllImaging()">🗑️ Clear All</button>
      </h2>
      <div class="media-grid">
        {"".join(gallery) or '<div class="muted">No generated images or vision audits yet. Try rendering one above!</div>'}
      </div>
    </div>
    """

    js = """
    async function genImg() {
      const prompt = document.getElementById("imgPrompt").value.trim();
      if (!prompt) { showToast("Enter an image prompt first", true); return; }
      const engine = document.getElementById("imgEngine").value;
      const [w, h] = document.getElementById("imgSize").value.split("x").map(Number);
      const r = await apiPost("/api/agent/imaging/generate", {prompt, engine, width: w, height: h});
      if (r) { showToast("🎨 Rendering on M6 GPU (evicted LLMs first)..."); toggleConsole(true); pollGlobalTask(); }
    }
    async function editImg() {
      const image = document.getElementById("editPath").value.trim();
      const prompt = document.getElementById("editPrompt").value.trim();
      const engine = document.getElementById("editEngine").value;
      const strength = parseFloat(document.getElementById("editStrength").value || "0.65");
      if (!image || !prompt) { showToast("Upload/select an image and enter an edit prompt", true); return; }
      const r = await apiPost("/api/agent/imaging/edit", {image, prompt, engine, strength});
      if (r) { showToast("🪄 Editing image via " + engine + "..."); toggleConsole(true); pollGlobalTask(); }
    }
    async function inspectImg() {
      const image = document.getElementById("visPath").value.trim();
      const prompt = document.getElementById("visPrompt").value.trim() || "Describe this image in detail and check for UI bugs.";
      if (!image) { showToast("Upload or select an image to inspect", true); return; }
      const r = await apiPost("/api/agent/imaging/inspect", {image, prompt});
      if (r) { showToast("👁️ Hot-swapping Qwen3-VL 8B Vision Specialist..."); toggleConsole(true); pollGlobalTask(); }
    }
    async function deleteImagingItem(id) {
      if (!confirm("Delete this image and its history entry? This cannot be undone.")) return;
      const r = await apiPost("/api/agent/imaging/delete", {id});
      if (r && r.ok) {
        showToast("🗑️ Deleted item #" + id);
        setTimeout(() => location.reload(), 600);
      } else {
        showToast("Failed to delete item #" + id, true);
      }
    }
    async function clearAllImaging() {
      if (!confirm("⚠️ Delete ALL imaging history and output files? This cannot be undone.")) return;
      const r = await apiPost("/api/agent/imaging/clear", {delete_files: true});
      if (r && r.ok) {
        showToast("🗑️ Cleared " + r.entries_deleted + " entries, removed " + r.files_removed + " files");
        setTimeout(() => location.reload(), 600);
      } else {
        showToast("Failed to clear history", true);
      }
    }
    window.onTaskComplete = () => setTimeout(() => location.reload(), 900);
    """
    return render_shell("imaging", "🎨 Imaging & Vision Studio", body, extra_js=js, current_user=current_user)


def render_remote_login_page(error_msg: str = "") -> str:
    err_html = (
        f'<div id="serverErr" style="color:#fca5a5;background:rgba(239,68,68,.15);border:1px solid #ef4444;'
        f'padding:10px 12px;border-radius:9px;font-size:13px;margin-bottom:14px;">{_esc(error_msg)}</div>'
        if error_msg
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>Sign In — AmanAgent OS</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
    background: radial-gradient(circle at top, #172542 0%, #070c18 72%); color: #e2e8f0;
    font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif; padding: 20px;
  }}
  .box {{
    width: 100%; max-width: 420px; background: rgba(19, 28, 46, 0.96); border: 1px solid #2a3952;
    border-radius: 18px; padding: 28px 24px; box-shadow: 0 24px 60px rgba(0,0,0,.65);
  }}
  .brand-badge {{
    display: inline-flex; align-items: center; gap: 7px; padding: 4px 10px; border-radius: 999px;
    background: rgba(59,130,246,.15); border: 1px solid rgba(96,165,250,.35); color: #93c5fd;
    font-size: 11px; font-weight: 700; letter-spacing: .04em; margin-bottom: 10px;
  }}
  h1 {{ margin: 0 0 6px; font-size: 22px; color: #fff; font-weight: 800; }}
  p.sub {{ margin: 0 0 18px; font-size: 13px; color: #94a3b8; line-height: 1.48; }}
  .tabs {{
    display: grid; grid-template-columns: 1fr 1fr; gap: 6px; background: #0a1020;
    padding: 4px; border-radius: 11px; border: 1px solid #223049; margin-bottom: 16px;
  }}
  .tab-btn {{
    padding: 9px; border-radius: 8px; border: none; background: transparent; color: #94a3b8;
    font-size: 13px; font-weight: 700; cursor: pointer; transition: all .15s;
  }}
  .tab-btn.active {{ background: #2563eb; color: #fff; }}
  label {{ display: block; font-size: 11.5px; font-weight: 700; color: #cbd5e1; margin: 0 0 5px; }}
  .field {{ margin-bottom: 13px; }}
  input {{
    width: 100%; padding: 11px 13px; border-radius: 10px; border: 1px solid #2a3952;
    background: #080e1c; color: #fff; font-size: 14px;
  }}
  input:focus {{ outline: none; border-color: #3b82f6; box-shadow: 0 0 0 3px rgba(59,130,246,.18); }}
  .submit-btn {{
    width: 100%; padding: 12px; border-radius: 10px; border: none;
    background: linear-gradient(135deg, #2563eb, #7c3aed);
    color: #fff; font-size: 14.5px; font-weight: 700; cursor: pointer; margin-top: 4px;
  }}
  .submit-btn:disabled {{ opacity: .55; cursor: wait; }}
  .msg-err {{
    display: none; color: #fca5a5; background: rgba(239,68,68,.15); border: 1px solid #ef4444;
    padding: 10px 12px; border-radius: 9px; font-size: 12.5px; margin-bottom: 13px;
  }}
  .foot {{
    margin-top: 16px; padding-top: 13px; border-top: 1px solid #1e293b;
    font-size: 11.5px; color: #64748b; text-align: center; line-height: 1.45;
  }}
</style>
</head>
<body>
  <div class="box">
    <div class="brand-badge">⚡ APPLE M6 UNIFIED CONTROL PLANE</div>
    <h1>AmanAgent OS</h1>
    <p class="sub">Sign in with your account or create a profile to access permitted AI Studios, Resume Vault, and Sessions.</p>
    {err_html}
    <div id="errBox" class="msg-err"></div>

    <div class="tabs">
      <button type="button" id="tabLogin" class="tab-btn active" onclick="setAuthMode('login')">Sign In</button>
      <button type="button" id="tabReg" class="tab-btn" onclick="setAuthMode('register')">Create Account</button>
    </div>

    <form id="authForm" onsubmit="submitAuth(event)">
      <div class="field" id="nameField" style="display:none;">
        <label for="inpName">Full Name</label>
        <input id="inpName" type="text" placeholder="Your full name" autocomplete="name">
      </div>
      <div class="field">
        <label for="inpEmail">Email Address</label>
        <input id="inpEmail" type="email" name="email" placeholder="you@example.com" autocomplete="email" autofocus required>
      </div>
      <div class="field">
        <label for="inpPass">Password</label>
        <input id="inpPass" type="password" name="password" placeholder="Enter password" autocomplete="current-password" required>
      </div>
      <button id="subBtn" type="submit" class="submit-btn">Sign In →</button>
    </form>

    <div class="foot">
      Unified Models: Qwen4-35B M6 · Qwen3.8-27B · OmniRoute · FreeLLMAPI · GLM-5 · Wan 2.2 Video · Z-Image-Turbo 4-bit
    </div>
  </div>

<script>
let _mode = "login";
function setAuthMode(m) {{
  _mode = m;
  document.getElementById("tabLogin").classList.toggle("active", m === "login");
  document.getElementById("tabReg").classList.toggle("active", m === "register");
  document.getElementById("nameField").style.display = m === "register" ? "block" : "none";
  document.getElementById("subBtn").textContent = m === "register" ? "Create Account & Enter →" : "Sign In →";
  document.getElementById("inpPass").setAttribute("autocomplete", m === "register" ? "new-password" : "current-password");
  document.getElementById("errBox").style.display = "none";
}}

async function submitAuth(ev) {{
  ev.preventDefault();
  const btn = document.getElementById("subBtn");
  const err = document.getElementById("errBox");
  err.style.display = "none";
  const email = document.getElementById("inpEmail").value.trim();
  const password = document.getElementById("inpPass").value;
  const full_name = document.getElementById("inpName").value.trim();
  btn.disabled = true;
  try {{
    const url = _mode === "register" ? "/api/auth/register" : "/api/auth/login";
    const r = await fetch(url, {{
      method: "POST",
      headers: {{"Content-Type": "application/json"}},
      body: JSON.stringify({{email, password, full_name}})
    }});
    const d = await r.json();
    if (!r.ok || !d.ok) {{
      err.textContent = d.error || d.detail || "Authentication failed.";
      err.style.display = "block";
      btn.disabled = false;
      return;
    }}
    try {{ localStorage.setItem("aman_auth_token", d.token || ""); }} catch (e) {{}}
    window.location.href = d.landing || "/chat";
  }} catch (e) {{
    err.textContent = "Network error contacting Mac mini Hub.";
    err.style.display = "block";
    btn.disabled = false;
  }}
}}
</script>
</body>
</html>"""


def render_forbidden_page(user: dict[str, Any] | None, feature_name: str) -> str:
    email = (user or {}).get("email", "your account")
    perms = (user or {}).get("permissions") or []
    perm_badges = " ".join(f'<span class="pill pill-green">{_esc(p)}</span>' for p in perms) or '<span class="muted">None assigned yet</span>'
    body = f"""
    <div class="card" style="max-width:560px;margin:36px auto;text-align:center;padding:28px 24px;">
      <div style="font-size:38px;margin-bottom:10px;">🔒</div>
      <h2 style="justify-content:center;font-size:19px;margin-bottom:8px;">Feature Restricted: {_esc(feature_name)}</h2>
      <p class="muted" style="font-size:13.5px;line-height:1.55;margin-bottom:16px;">
        Signed in as <strong>{_esc(email)}</strong>. Access to <strong>{_esc(feature_name)}</strong> has not been enabled for your account yet.
        Only the platform administrator can grant or revoke tool permissions from the Admin Portal.
      </p>
      <div style="margin-bottom:18px;">
        <div class="kpi-label" style="margin-bottom:6px;">Your Enabled Features</div>
        <div>{perm_badges}</div>
      </div>
      <div class="row" style="justify-content:center;gap:10px;">
        <a class="btn btn-primary" href="/profile">👤 Open My Profile &amp; Resume</a>
        <a class="btn btn-ghost" href="/auth/logout">Sign Out</a>
      </div>
    </div>
    """
    return render_shell("profile", "🔒 Access Restricted", body, current_user=user)


def render_profile_page(user: dict[str, Any]) -> str:
    perms = user.get("permissions") or []
    perm_pills = " ".join(f'<span class="pill pill-green">{_esc(p.upper())}</span>' for p in perms) or '<span class="pill pill-amber">Profile Only</span>'
    has_res = bool(user.get("has_resume"))
    res_name = user.get("resume_filename") or ("Aman_2026_resume.pdf" if has_res else "No resume uploaded yet")
    res_badge = (
        f'<span class="pill pill-green">✅ {_esc(res_name)}</span> '
        f'<a class="btn btn-ghost btn-sm" href="/media/my-resume" target="_blank">📄 View / Download PDF</a>'
        if has_res
        else '<span class="pill pill-amber">⚠️ No Resume Uploaded</span>'
    )

    body = f"""
    <div class="grid-2">
      <div class="card">
        <h2>👤 Account &amp; Career Preferences</h2>
        <div class="muted" style="margin-bottom:12px;">
          Email: <strong style="color:#fff;">{_esc(user.get("email", ""))}</strong> ·
          Role: <span class="pill {'pill-purple' if user.get('is_admin') else 'pill-green'}">{'ADMIN' if user.get('is_admin') else 'USER'}</span>
        </div>
        <div style="margin-bottom:14px;">
          <div class="kpi-label" style="margin-bottom:6px;">Permitted Studios</div>
          <div class="row" style="gap:6px;">{perm_pills}</div>
        </div>
        <div class="col" style="gap:10px;">
          <div>
            <div class="kpi-label" style="margin-bottom:4px;">Full Name</div>
            <input id="pfName" class="input" value="{_esc(user.get('full_name', ''))}" placeholder="Your full name">
          </div>
          <div class="row">
            <div style="flex:2;min-width:200px;">
              <div class="kpi-label" style="margin-bottom:4px;">Target Roles</div>
              <input id="pfRoles" class="input" value="{_esc(user.get('target_roles', ''))}" placeholder="SDE-2, Backend Engineer, Full Stack">
            </div>
            <div style="flex:1;min-width:120px;">
              <div class="kpi-label" style="margin-bottom:4px;">Experience (Years)</div>
              <input id="pfExp" class="input" value="{_esc(user.get('experience_years', ''))}" placeholder="e.g. 3.5">
            </div>
          </div>
          <div>
            <div class="kpi-label" style="margin-bottom:4px;">Preferred Locations</div>
            <input id="pfLocs" class="input" value="{_esc(user.get('preferred_locations', ''))}" placeholder="Noida, Gurugram, Delhi, Hyderabad, Pune, Bengaluru">
          </div>
          <div>
            <div class="kpi-label" style="margin-bottom:4px;">Core Skills</div>
            <textarea id="pfSkills" class="textarea" style="min-height:66px;" placeholder="Java, Python, Distributed Systems, AWS, React, Kubernetes…">{_esc(user.get('skills', ''))}</textarea>
          </div>
          <div>
            <div class="kpi-label" style="margin-bottom:4px;">Change Password (optional)</div>
            <input id="pfPass" type="password" class="input" placeholder="Leave blank to keep current password">
          </div>
          <button class="btn btn-primary" onclick="saveProfile()">💾 Save Profile Settings</button>
        </div>
      </div>

      <div class="card">
        <h2>📄 Personal Resume Vault</h2>
        <p class="muted" style="margin:0 0 12px;line-height:1.5;">
          Upload your latest Resume (<code>.pdf</code>, <code>.doc</code>, or <code>.docx</code>). Works directly from iPhone/Android Files or desktop browser and is stored privately for your user ID.
        </p>
        <div style="padding:14px;background:#0a1020;border:1px solid var(--border);border-radius:10px;margin-bottom:14px;">
          <div class="kpi-label" style="margin-bottom:6px;">Current Stored Resume</div>
          <div id="resStatusBox" class="row" style="gap:8px;">{res_badge}</div>
        </div>
        <div class="col" style="gap:10px;">
          <input id="pfResumeFile" type="file" accept=".pdf,.doc,.docx,application/pdf" class="input" style="padding:10px;">
          <button id="btnUpResume" class="btn btn-success" onclick="uploadMyResume()">⬆️ Upload &amp; Activate Resume</button>
        </div>
      </div>
    </div>
    """

    js = """
    async function saveProfile() {
      const payload = {
        full_name: document.getElementById("pfName").value.trim(),
        target_roles: document.getElementById("pfRoles").value.trim(),
        experience_years: document.getElementById("pfExp").value.trim(),
        preferred_locations: document.getElementById("pfLocs").value.trim(),
        skills: document.getElementById("pfSkills").value.trim(),
      };
      const np = document.getElementById("pfPass").value;
      if (np) payload.new_password = np;
      const r = await apiPost("/api/profile", payload);
      if (r && r.ok) {
        document.getElementById("pfPass").value = "";
        showToast("✅ Profile saved!");
      }
    }

    async function uploadMyResume() {
      const inp = document.getElementById("pfResumeFile");
      const file = inp.files && inp.files[0];
      if (!file) { showToast("Choose a PDF/DOCX resume first", true); return; }
      const btn = document.getElementById("btnUpResume");
      btn.disabled = true;
      btn.textContent = "⏳ Uploading…";
      const r = await uploadFileToMac(file, "/api/profile/resume");
      btn.disabled = false;
      btn.textContent = "⬆️ Upload & Activate Resume";
      if (r && r.ok) {
        showToast("✅ Resume uploaded: " + (r.user?.resume_filename || file.name));
        setTimeout(() => location.reload(), 600);
      }
    }
    """
    return render_shell("profile", "👤 My Profile & Resume Vault", body, extra_js=js, current_user=user)


def render_admin_page(current_user: dict[str, Any], users: list[dict[str, Any]], all_tools: list[str]) -> str:
    total_u = len(users)
    active_u = sum(1 for u in users if u.get("is_active"))
    resume_u = sum(1 for u in users if u.get("has_resume"))

    tool_CreateChecks = " ".join(
        f'<label style="display:inline-flex;align-items:center;gap:5px;padding:5px 9px;background:#0a1020;border:1px solid var(--border);border-radius:8px;font-size:12px;cursor:pointer;">'
        f'<input type="checkbox" class="new-u-perm" value="{_esc(t)}" {"checked" if t in ("chat", "imaging") else ""}> {_esc(t.upper())}</label>'
        for t in all_tools
    )

    rows_html = []
    for u in users:
        uid = int(u["id"])
        is_adm = bool(u.get("is_admin"))
        u_perms = set(u.get("permissions") or [])
        if is_adm:
            checks = '<span class="pill pill-purple">👑 Full Owner Access (All Studios + System + Admin)</span>'
            act_cell = '<span class="pill pill-green">Owner · Locked</span>'
        else:
            c_items = []
            for t in all_tools:
                chk = "checked" if t in u_perms else ""
                c_items.append(
                    f'<label style="display:inline-flex;align-items:center;gap:4px;margin-right:8px;font-size:12px;cursor:pointer;">'
                    f'<input type="checkbox" class="perm-cb-{uid}" value="{_esc(t)}" {chk} onchange="saveUserAccess({uid})"> {_esc(t)}</label>'
                )
            checks = "".join(c_items)
            act_chk = "checked" if u.get("is_active") else ""
            act_cell = (
                f'<div class="row" style="gap:6px;">'
                f'<label style="display:inline-flex;align-items:center;gap:4px;font-size:12px;cursor:pointer;">'
                f'<input type="checkbox" id="act_{uid}" {act_chk} onchange="saveUserAccess({uid})"> Active</label>'
                f'<button class="btn btn-danger btn-sm" onclick="deleteUserAccount({uid}, \'{_esc(u["email"])}\')">Delete</button>'
                f'</div>'
            )

        res_pill = (
            f'<span class="pill pill-green" title="{_esc(u.get("resume_filename"))}">📄 {_esc((u.get("resume_filename") or "PDF")[:18])}</span>'
            if u.get("has_resume")
            else '<span class="muted">—</span>'
        )
        rows_html.append(f"""
        <tr>
          <td>
            <div style="font-weight:700;color:#fff;">{_esc(u.get("full_name") or "—")}</div>
            <div class="muted" style="font-size:11.5px;">{_esc(u.get("email"))}</div>
          </td>
          <td><span class="pill {'pill-purple' if is_adm else 'pill-green'}">{_esc(u.get("role", "user").upper())}</span></td>
          <td>{res_pill}</td>
          <td>{checks}</td>
          <td class="muted" style="font-size:11.5px;">{_esc(u.get("last_login_at") or u.get("created_at") or "—")}</td>
          <td>{act_cell}</td>
        </tr>
        """)

    body = f"""
    <div class="grid">
      <div class="card"><div class="kpi-label">Registered Accounts</div><div class="kpi-value">{total_u}</div></div>
      <div class="card"><div class="kpi-label">Active Accounts</div><div class="kpi-value" style="color:#86efac;">{active_u}</div></div>
      <div class="card"><div class="kpi-label">Resumes in Vault</div><div class="kpi-value" style="color:#93c5fd;">{resume_u}</div></div>
      <div class="card"><div class="kpi-label">Single Admin ID</div><div style="font-size:13.5px;font-weight:800;color:#d8b4fe;margin-top:8px;">{_esc(current_user.get("email"))}</div></div>
    </div>

    <div class="card" style="margin-bottom:18px;">
      <h2>➕ Provision New User Account</h2>
      <div class="row" style="gap:10px;margin-bottom:10px;">
        <input id="nuEmail" type="email" class="input" style="flex:2;min-width:200px;" placeholder="user@example.com">
        <input id="nuName" type="text" class="input" style="flex:1.5;min-width:160px;" placeholder="Full Name">
        <input id="nuPass" type="password" class="input" style="flex:1.5;min-width:150px;" placeholder="Initial Password (min 6 chars)">
      </div>
      <div class="row" style="justify-content:space-between;gap:10px;">
        <div class="row" style="gap:6px;">
          <span class="kpi-label" style="margin-right:4px;">Allowed Features:</span>
          {tool_CreateChecks}
        </div>
        <button class="btn btn-primary" onclick="createAdminUser()">＋ Create User</button>
      </div>
    </div>

    <div class="card" style="overflow-x:auto;">
      <h2>🛡️ User Access &amp; Feature Permissions Matrix</h2>
      <p class="muted" style="margin:0 0 12px;">Toggle any studio checkbox below to grant or revoke live access immediately. Non-admin users only see the tabs and chat agents you enable here.</p>
      <table>
        <thead>
          <tr>
            <th>User</th>
            <th>Role</th>
            <th>Resume</th>
            <th>Enabled Features (Live Toggle)</th>
            <th>Last Activity</th>
            <th>Controls</th>
          </tr>
        </thead>
        <tbody>
          {''.join(rows_html)}
        </tbody>
      </table>
    </div>
    """

    js = """
    async function saveUserAccess(uid) {
      const perms = Array.from(document.querySelectorAll(".perm-cb-" + uid + ":checked")).map(cb => cb.value);
      const actEl = document.getElementById("act_" + uid);
      const is_active = actEl ? !!actEl.checked : true;
      const r = await apiPost("/api/admin/permissions", {user_id: uid, permissions: perms, is_active: is_active});
      if (r && r.ok) {
        showToast("✅ Updated permissions for " + (r.user?.email || ("User #" + uid)));
      }
    }

    async function createAdminUser() {
      const email = document.getElementById("nuEmail").value.trim();
      const full_name = document.getElementById("nuName").value.trim();
      const password = document.getElementById("nuPass").value;
      const permissions = Array.from(document.querySelectorAll(".new-u-perm:checked")).map(cb => cb.value);
      if (!email || !password) { showToast("Enter email and password", true); return; }
      const r = await apiPost("/api/admin/users", {email, full_name, password, permissions});
      if (r && r.ok) {
        showToast("✅ Created user " + email);
        setTimeout(() => location.reload(), 500);
      }
    }

    async function deleteUserAccount(uid, email) {
      if (!confirm("Permanently delete user " + email + " and revoke active sessions?")) return;
      const r = await apiPost("/api/admin/delete-user", {user_id: uid});
      if (r && r.ok) {
        showToast("🗑️ Deleted " + email);
        setTimeout(() => location.reload(), 450);
      }
    }
    """
    return render_shell("admin", "🛡️ Admin Access Control Portal", body, extra_js=js, current_user=current_user)


def render_chat_page(
    initial_agent: str = "jobs",
    initial_session: str = "",
    current_user: dict[str, Any] | None = None,
) -> str:
    is_admin = True if current_user is None else bool(current_user.get("is_admin"))
    allowed_perms = set((current_user or {}).get("permissions") or ["jobs", "chat", "video", "imaging", "social", "appdev"])

    all_agent_pills = [
        ("jobs", "💼 Jobs"),
        ("appdev", "🛠️ App Dev"),
        ("video", "🎬 Video"),
        ("social", "📣 Social"),
        ("imaging", "🎨 Imaging"),
        ("system", "⚙️ System"),
    ]
    visible_pills = [
        (aid, lbl)
        for aid, lbl in all_agent_pills
        if is_admin or (aid != "system" and aid in allowed_perms)
    ]
    if not visible_pills:
        visible_pills = [("jobs", "💼 Jobs")]

    valid_ids = [aid for aid, _ in visible_pills]
    if initial_agent not in valid_ids:
        initial_agent = valid_ids[0]

    pills_html = "\n".join(
        f'<button class="apill" data-agent="{aid}" onclick="selectChatAgent(\'{aid}\')">{lbl}</button>'
        for aid, lbl in visible_pills
    )

    provider_sel_style = "width:auto;padding:5px 9px;font-size:12px;" if is_admin else "display:none;"

    body = f"""
    <style>
      #consoleDrawer {{ display: none !important; }}
      .main {{ padding-bottom: 18px !important; }}
      .chat-layout {{
        display: grid; grid-template-columns: 256px 1fr; gap: 14px;
        height: calc(100dvh - 108px); min-height: 440px;
      }}
      .sess-rail {{
        background: #0d1424; border: 1px solid var(--border); border-radius: 12px;
        padding: 12px; display: flex; flex-direction: column; gap: 10px; overflow: hidden;
      }}
      .sess-list {{ flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 5px; }}
      .sess-item {{
        padding: 9px 10px; border-radius: 9px; border: 1px solid transparent; cursor: pointer;
        background: #131d31; color: var(--text); font-size: 12.5px; display: flex;
        justify-content: space-between; align-items: center; gap: 6px;
      }}
      .sess-item:hover {{ border-color: #3b82f6; }}
      .sess-item.active {{ background: rgba(59,130,246,.22); border-color: #60a5fa; color: #fff; font-weight: 600; }}
      .sess-title {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }}
      .sess-del {{ opacity: .5; background: none; border: none; color: #fca5a5; cursor: pointer; font-size: 13px; padding: 2px 5px; }}
      .sess-del:hover {{ opacity: 1; }}

      .chat-stage {{
        position: relative;
        background: #0d1424; border: 1px solid var(--border); border-radius: 12px;
        display: flex; flex-direction: column; overflow: hidden; min-width: 0;
      }}
      .chat-toolbar {{
        padding: 10px 14px; border-bottom: 1px solid var(--border); background: #111a2e;
        display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between;
      }}
      .thread-ctx-bar {{
        padding: 6px 14px; border-bottom: 1px solid rgba(42,57,82,.65); background: #0a1120;
        display: flex; align-items: center; justify-content: space-between; gap: 8px;
        font-size: 11.5px; color: #94a3b8;
      }}
      .ctx-sum-box {{
        display: none; padding: 8px 14px; border-bottom: 1px solid var(--border);
        background: #091326; color: #cbd5e1; font-size: 11.5px; line-height: 1.45;
        white-space: pre-wrap; max-height: 130px; overflow-y: auto;
      }}
      .agent-pills {{ display: flex; gap: 5px; overflow-x: auto; padding-bottom: 2px; }}
      .apill {{
        padding: 6px 11px; border-radius: 999px; border: 1px solid var(--border);
        background: #0a1020; color: var(--muted); font-size: 12px; font-weight: 700;
        cursor: pointer; white-space: nowrap;
      }}
      .apill.active {{ background: var(--primary); border-color: var(--primary); color: #fff; }}

      .msg-stream {{
        flex: 1; overflow-y: auto; padding: 16px; display: flex; flex-direction: column; gap: 14px;
        overscroll-behavior: contain;
      }}
      .msg-row {{ display: flex; flex-direction: column; max-width: 88%; }}
      .msg-row.user {{ align-self: flex-end; align-items: flex-end; }}
      .msg-row.assistant {{ align-self: flex-start; align-items: flex-start; width: 100%; }}
      .bubble {{
        padding: 11px 15px; border-radius: 14px; font-size: 13.8px; line-height: 1.55;
        word-break: break-word;
      }}
      .msg-row.user .bubble {{
        background: linear-gradient(135deg, #2563eb, #7c3aed); color: #fff;
        border-bottom-right-radius: 4px; white-space: pre-wrap;
      }}
      .msg-row.user.queued .bubble {{
        background: linear-gradient(135deg, rgba(124,58,237,.35), rgba(37,99,235,.32));
        border: 1px dashed #a855f7;
      }}
      .queued-meta {{
        display: flex; align-items: center; gap: 8px; margin-top: 4px; font-size: 11px; color: #d8b4fe;
      }}
      .msg-row.assistant .bubble {{
        background: #162033; border: 1px solid var(--border); color: var(--text);
        border-bottom-left-radius: 4px; width: 100%;
      }}
      .bubble pre {{
        background: #080d1a; border: 1px solid #24324a; border-radius: 8px;
        padding: 10px 12px; overflow-x: auto; font-size: 12px; margin: 8px 0;
      }}
      .bubble ul, .bubble ol {{ margin: 6px 0; padding-left: 20px; }}
      .bubble p {{ margin: 0 0 8px; }}
      .bubble p:last-child {{ margin-bottom: 0; }}

      .trace-box {{
        margin-bottom: 7px; width: 100%; background: #0a1020; border: 1px solid #223049;
        border-radius: 9px; font-size: 11.5px; overflow: hidden;
      }}
      .trace-sum {{
        padding: 6px 11px; cursor: pointer; color: #93c5fd; font-weight: 600;
        display: flex; align-items: center; justify-content: space-between; gap: 8px;
      }}
      .trace-body {{
        padding: 8px 11px; border-top: 1px solid #1e293b; display: none;
        flex-direction: column; gap: 6px; color: #94a3b8; font-family: ui-monospace, monospace;
      }}
      .trace-box.open .trace-body {{ display: flex; }}
      .t-step {{ padding: 5px 8px; background: #0f172a; border-radius: 6px; border-left: 3px solid #3b82f6; }}
      .t-step.running {{ border-left-color: #f59e0b; }}
      .t-step.error {{ border-left-color: #ef4444; }}

      .jump-bottom-btn {{
        display: none; position: absolute; right: 18px; bottom: 74px; z-index: 25;
        padding: 7px 13px; border-radius: 999px; border: 1px solid #60a5fa;
        background: rgba(15, 23, 42, 0.94); color: #93c5fd; font-size: 12px; font-weight: 700;
        cursor: pointer; box-shadow: 0 8px 22px rgba(0,0,0,.55);
      }}

      .composer {{
        padding: 10px 14px; border-top: 1px solid var(--border); background: #111a2e;
        display: flex; gap: 8px; align-items: flex-end;
      }}
      .composer textarea {{
        flex: 1; min-height: 44px; max-height: 140px; resize: none; padding: 10px 12px;
        border-radius: 10px; border: 1px solid var(--border); background: #080e1c;
        color: #fff; font-size: 14px; font-family: inherit;
      }}
      .composer textarea:focus {{ outline: none; border-color: var(--primary); }}
      .starter-chips {{ display: flex; flex-wrap: wrap; gap: 7px; margin-top: 10px; }}
      .chip {{
        padding: 7px 11px; border-radius: 9px; border: 1px solid var(--border);
        background: #131d31; color: #cbd5e1; font-size: 12px; cursor: pointer;
      }}
      .chip:hover {{ border-color: #60a5fa; color: #fff; }}

      @media (max-width: 860px) {{
        .main {{ padding: 8px 8px 72px !important; }}
        .topbar {{ margin-bottom: 8px; padding-bottom: 6px; }}
        .topbar h1 {{ font-size: 16px; }}
        .chat-layout {{ grid-template-columns: 1fr; height: calc(100dvh - 150px); min-height: 380px; }}
        .sess-rail {{ display: none; }}
        .sess-rail.mobile-open {{ display: flex; max-height: 200px; }}
        .msg-row {{ max-width: 96%; }}
      }}
    </style>

    <div class="chat-layout">
      <div id="sessRail" class="sess-rail">
        <button class="btn btn-primary" style="width:100%;" onclick="newChatSession()">＋ New Session</button>
        <div class="kpi-label" style="margin-top:4px;">Threaded History</div>
        <div id="sessList" class="sess-list"></div>
      </div>

      <div class="chat-stage">
        <div class="chat-toolbar">
          <div class="agent-pills" id="agentPills">
            {pills_html}
          </div>
          <div class="row" style="gap:6px;">
            <button class="btn btn-ghost btn-sm" onclick="document.getElementById('sessRail').classList.toggle('mobile-open')">🗂️ Threads</button>
            <button class="btn btn-ghost btn-sm" onclick="newChatSession()">＋ New</button>
            <select id="chatProviderSel" class="select" style="{provider_sel_style}" onchange="switchBrain(this.value)">
              <option value="local">🟢 Qwen4-35B M6 ($0 · Fast)</option>
              <option value="omniroute">🌐 OmniRoute (:20128 OAuth CLI)</option>
              <option value="freellmapi">🟣 FreeLLMAPI (:3001)</option>
              <option value="gemini">🔵 Gemini SDE-3</option>
              <option value="glm5">💠 GLM-5 (AWS Bedrock)</option>
              <option value="claude">🟠 Claude Code</option>
            </select>
          </div>
        </div>

        <div id="threadCtxBar" class="thread-ctx-bar">
          <span id="threadCtxTitle">💬 Fresh isolated thread</span>
          <div class="row" style="gap:6px;">
            <span id="threadSummaryBadge" class="pill pill-purple" style="display:none;cursor:pointer;" onclick="toggleSummaryDrawer()" title="Click to inspect rolling compacted memory">🧠 Auto-Summarized ▾</span>
            <span id="threadQueueBadge" class="pill pill-amber" style="display:none;"></span>
          </div>
        </div>
        <div id="ctxSumBox" class="ctx-sum-box"></div>

        <div id="msgStream" class="msg-stream"></div>
        <button id="jumpBottomBtn" class="jump-bottom-btn" onclick="jumpChatBottom()">↓ Live activity — Jump to bottom</button>

        <div class="composer">
          <input id="chatFileInp" type="file" accept="image/*,.pdf,.txt,.md,.json,.csv" style="display:none;" onchange="attachChatFile(this)">
          <button class="btn btn-ghost" style="height:44px;padding:0 11px;" title="Upload image or file from phone/Mac" onclick="document.getElementById('chatFileInp').click()">📎</button>
          <textarea id="chatInput" rows="1" placeholder="Message this session (remembers context · auto-summarizes · supports queued prompts)…" onkeydown="handleChatKey(event)"></textarea>
          <button id="chatStopBtn" class="btn btn-danger" style="display:none;height:44px;" onclick="stopChatTurn()">⏹ Stop</button>
          <button id="chatSendBtn" class="btn btn-primary" style="height:44px;padding:0 18px;" onclick="sendChatTurn()">Send ↑</button>
        </div>
      </div>
    </div>
    """

    js = f"""
    let _chatAgent = {json.dumps(initial_agent or "jobs")};
    let _chatSessionId = {json.dumps(initial_session or "")};
    let _chatPoll = null;
    let _openTraces = new Set();
    let _userScrolledUp = false;
    let _lastRenderSig = "";
    let _sessRunning = false;

    const STARTERS = {{
      jobs: [
        "How many unapplied jobs are in Noida, Gurugram, Delhi, or Hyderabad right now?",
        "Show me the last 5 jobs we applied to and their ATS status",
        "Discover fresh Microsoft, Google, Oracle & Visa India SDE-2 jobs"
      ],
      appdev: [
        "List active repos and open Kanban tasks in App Dev Studio",
        "Run backend health & test checks across our workspace"
      ],
      video: [
        "Generate a 5-second Wan 2.2 Turbo AI video of a cyberpunk neon street in rain",
        "Break a 4-line story into scenes with Z-Image-Turbo + Wan 2.2 motion"
      ],
      social: [
        "Show all queued social drafts across Instagram, YouTube & LinkedIn",
        "Write 3 viral hooks + hashtags for our local Apple M6 AI OS"
      ],
      imaging: [
        "Generate a photorealistic emerald glass app icon with Z-Image-Turbo 4-bit",
        "List recent generated images and edit capabilities"
      ],
      system: [
        "Check health of Qwen4-35B, Qwen3.8-27B, Wan 2.2 Video, OmniRoute & FreeLLMAPI",
        "Show current disk space and loaded 24GB M6 unified memory"
      ]
    }};

    const _streamEl = document.getElementById("msgStream");
    _streamEl.addEventListener("scroll", () => {{
      const dist = _streamEl.scrollHeight - _streamEl.scrollTop - _streamEl.clientHeight;
      _userScrolledUp = dist > 95;
      if (!_userScrolledUp) {{
        document.getElementById("jumpBottomBtn").style.display = "none";
      }}
    }}, {{passive: true}});

    function jumpChatBottom() {{
      _userScrolledUp = false;
      _streamEl.scrollTop = _streamEl.scrollHeight;
      document.getElementById("jumpBottomBtn").style.display = "none";
    }}

    function toggleSummaryDrawer() {{
      const b = document.getElementById("ctxSumBox");
      b.style.display = b.style.display === "block" ? "none" : "block";
    }}

    async function attachChatFile(inp) {{
      const f = inp.files && inp.files[0];
      if (!f) return;
      showToast("⏳ Uploading " + f.name + "…");
      const r = await uploadFileToMac(f, "/api/upload");
      inp.value = "";
      if (r && r.path) {{
        const box = document.getElementById("chatInput");
        const prefix = box.value ? (box.value.trimEnd() + "\\n") : "";
        box.value = prefix + "[Attached file: " + r.path + "] ";
        box.focus();
        showToast("✅ Attached " + f.name);
      }}
    }}

    function renderMarkdown(md) {{
      if (!md) return "";
      const codeBlocks = [];
      let s = String(md).replace(/```([a-zA-Z0-9_-]*)\\n([\\s\\S]*?)```/g, (_, lang, code) => {{
        const idx = codeBlocks.length;
        codeBlocks.push('<pre><code>' + esc(code.replace(/\\n$/, "")) + '</code></pre>');
        return "\\x00CODE" + idx + "\\x00";
      }});
      s = esc(s);
      s = s.replace(/`([^`\\n]+)`/g, "<code>$1</code>");
      s = s.replace(/\\*\\*([^*\\n]+)\\*\\*/g, "<strong>$1</strong>");
      s = s.replace(/(https?:\\/\\/[^\\s<)]+)/g, '<a href="$1" target="_blank">$1</a>');

      const lines = s.split("\\n");
      let out = [];
      let inList = false;
      for (const ln of lines) {{
        const mBullet = ln.match(/^\\s*(?:[-*•]|\\d+\\.)\\s+(.+)$/);
        if (mBullet) {{
          if (!inList) {{ out.push("<ul>"); inList = true; }}
          out.push("<li>" + mBullet[1] + "</li>");
        }} else {{
          if (inList) {{ out.push("</ul>"); inList = false; }}
          if (ln.startsWith("### ")) out.push("<strong style='display:block;margin-top:8px;color:#fff;'>" + ln.slice(4) + "</strong>");
          else if (ln.startsWith("## ")) out.push("<strong style='display:block;font-size:15px;margin-top:10px;color:#fff;'>" + ln.slice(3) + "</strong>");
          else if (ln.trim() === "") out.push("");
          else out.push("<p>" + ln + "</p>");
        }}
      }}
      if (inList) out.push("</ul>");
      let htmlOut = out.join("");
      htmlOut = htmlOut.replace(/\\x00CODE(\\d+)\\x00/g, (_, i) => codeBlocks[Number(i)] || "");
      return htmlOut;
    }}

    function toggleTrace(msgId) {{
      const el = document.getElementById("trace_" + msgId);
      if (!el) return;
      const open = el.classList.toggle("open");
      if (open) _openTraces.add(msgId); else _openTraces.delete(msgId);
    }}

    function updateAgentPills() {{
      document.querySelectorAll("#agentPills .apill").forEach(b => {{
        b.classList.toggle("active", b.dataset.agent === _chatAgent);
      }});
    }}

    async function selectChatAgent(aid) {{
      _chatAgent = aid;
      _chatSessionId = "";
      _lastRenderSig = "";
      _userScrolledUp = false;
      updateAgentPills();
      history.replaceState(null, "", "/chat?agent=" + encodeURIComponent(aid));
      await refreshSessionsList(true);
    }}

    async function refreshSessionsList(autoPick=false) {{
      const r = await fetch("/api/sessions?agent=" + encodeURIComponent(_chatAgent));
      if (!r.ok) return;
      const d = await r.json();
      const list = d.sessions || [];
      if (autoPick && !_chatSessionId && list.length) {{
        _chatSessionId = list[0].id;
      }}
      const box = document.getElementById("sessList");
      if (!list.length) {{
        box.innerHTML = '<div class="muted" style="font-size:12px;padding:6px;">No sessions yet — send a message to start!</div>';
        renderEmptyStage();
        return;
      }}
      box.innerHTML = list.map(s => {{
        const qTag = s.queued_count ? (' <span class="pill pill-amber" style="font-size:10px;padding:1px 5px;">+' + s.queued_count + '</span>') : '';
        return '<div class="sess-item' + (s.id === _chatSessionId ? ' active' : '') + '" onclick="openSession(\\'' + esc(s.id) + '\\')">' +
          '<span class="sess-title">' + (s.running ? '⚡ ' : '💬 ') + esc(s.title) + qTag + '</span>' +
          '<button class="sess-del" title="Delete session" onclick="event.stopPropagation();removeSession(\\'' + esc(s.id) + '\\')">✕</button>' +
          '</div>';
      }}).join("");
      if (_chatSessionId) await loadSessionMessages(autoPick);
      else renderEmptyStage();
    }}

    function renderEmptyStage() {{
      _lastRenderSig = "__empty__" + _chatAgent;
      document.getElementById("threadCtxTitle").textContent = "💬 Fresh isolated " + _chatAgent.toUpperCase() + " thread";
      document.getElementById("threadSummaryBadge").style.display = "none";
      document.getElementById("threadQueueBadge").style.display = "none";
      document.getElementById("ctxSumBox").style.display = "none";
      const chips = (STARTERS[_chatAgent] || []).map(q =>
        '<button class="chip" onclick="useStarter(this.textContent)">' + esc(q) + '</button>'
      ).join("");
      document.getElementById("msgStream").innerHTML =
        '<div style="margin:auto;max-width:560px;text-align:center;padding:24px;">' +
        '<div style="font-size:28px;margin-bottom:8px;">⚡</div>' +
        '<h2 style="margin:0 0 6px;color:#fff;">Isolated ' + esc(_chatAgent.toUpperCase()) + ' Session</h2>' +
        '<div class="muted">Multi-turn memory · Auto-summarizing context window · Free scroll while executing · Live queued follow-ups.</div>' +
        '<div class="starter-chips" style="justify-content:center;margin-top:16px;">' + chips + '</div>' +
        '</div>';
    }}

    function useStarter(txt) {{
      const inp = document.getElementById("chatInput");
      inp.value = txt;
      sendChatTurn();
    }}

    async function newChatSession() {{
      const r = await apiPost("/api/sessions/new", {{agent_id: _chatAgent}});
      if (r && r.id) {{
        _chatSessionId = r.id;
        _lastRenderSig = "";
        _userScrolledUp = false;
        history.replaceState(null, "", "/chat?agent=" + encodeURIComponent(_chatAgent) + "&session=" + encodeURIComponent(_chatSessionId));
        await refreshSessionsList(false);
      }}
    }}

    async function openSession(sid) {{
      _chatSessionId = sid;
      _lastRenderSig = "";
      _userScrolledUp = false;
      document.getElementById("sessRail").classList.remove("mobile-open");
      history.replaceState(null, "", "/chat?agent=" + encodeURIComponent(_chatAgent) + "&session=" + encodeURIComponent(sid));
      await refreshSessionsList(false);
      await loadSessionMessages(true);
    }}

    async function removeSession(sid) {{
      await apiPost("/api/sessions/delete", {{session_id: sid}});
      if (_chatSessionId === sid) {{
        _chatSessionId = "";
        _lastRenderSig = "";
      }}
      await refreshSessionsList(true);
    }}

    async function cancelQueuedTurn(msgId) {{
      if (!_chatSessionId || !msgId) return;
      const r = await apiPost("/api/sessions/cancel-queued", {{session_id: _chatSessionId, message_id: msgId}});
      if (r && r.cancelled) {{
        showToast("🗑️ Removed queued message");
        _lastRenderSig = "";
        await loadSessionMessages(false);
      }}
    }}

    async function loadSessionMessages(forceBottom=false) {{
      if (!_chatSessionId) return;
      const r = await fetch("/api/sessions/detail?session_id=" + encodeURIComponent(_chatSessionId));
      if (!r.ok) return;
      const sess = await r.json();
      const msgs = sess.messages || [];
      const stream = document.getElementById("msgStream");
      _sessRunning = !!sess.running;

      // Update active thread context bar & rolling summary indicator
      const turnCnt = msgs.filter(m => m.role === "user").length;
      document.getElementById("threadCtxTitle").textContent =
        "🧵 " + (sess.title || "Session") + " · " + turnCnt + " turn" + (turnCnt === 1 ? "" : "s");

      const sumBadge = document.getElementById("threadSummaryBadge");
      const sumBox = document.getElementById("ctxSumBox");
      if (sess.summary && String(sess.summary).trim()) {{
        sumBadge.style.display = "inline-block";
        sumBox.textContent = "🧠 Rolling Thread Memory (auto-injected into older turns so context never overflows):\\n" + sess.summary;
      }} else {{
        sumBadge.style.display = "none";
        sumBox.style.display = "none";
      }}

      const qCount = Number(sess.queued_count || msgs.filter(m => m.status === "queued").length || 0);
      const qBadge = document.getElementById("threadQueueBadge");
      if (qCount > 0) {{
        qBadge.style.display = "inline-block";
        qBadge.textContent = "⏳ " + qCount + " queued";
      }} else {{
        qBadge.style.display = "none";
      }}

      // Build lightweight signature so we NEVER touch DOM or scroll position if nothing changed!
      const sig = JSON.stringify([
        sess.id,
        sess.running,
        qCount,
        msgs.map(m => [m.id, m.status, (m.content || "").length, (m.tool_steps || []).length, m.duration_sec])
      ]);

      if (sig !== _lastRenderSig) {{
        const prevScrollTop = stream.scrollTop;
        _lastRenderSig = sig;

        if (!msgs.length) {{
          renderEmptyStage();
        }} else {{
          stream.innerHTML = msgs.map(m => {{
            if (m.role === "user") {{
              const isQueued = m.status === "queued";
              const qHtml = isQueued
                ? ('<div class="queued-meta"><span>⏳ Queued — runs automatically next</span>' +
                   '<button class="btn btn-ghost btn-sm" style="padding:2px 7px;font-size:10.5px;" onclick="cancelQueuedTurn(' + m.id + ')">✕ Cancel</button></div>')
                : '';
              return '<div class="msg-row user' + (isQueued ? ' queued' : '') + '"><div class="bubble">' + esc(m.content) + '</div>' + qHtml + '</div>';
            }}
            const steps = m.tool_steps || [];
            const isRunning = m.status === "running";
            const isOpen = _openTraces.has(m.id) || (isRunning && !_userScrolledUp && steps.length <= 6);
            let traceHtml = "";
            if (steps.length || isRunning) {{
              const metaBadge = (m.model ? esc(m.model) : "working") + (m.duration_sec ? " · " + m.duration_sec + "s" : "");
              const sumLbl = isRunning
                ? ("⚡ Executing (" + steps.length + " tool step" + (steps.length === 1 ? "" : "s") + ") · " + metaBadge)
                : ("🔧 " + steps.length + " tool step" + (steps.length === 1 ? "" : "s") + " · " + metaBadge);
              const stepsRows = steps.map(st =>
                '<div class="t-step ' + esc(st.status || "") + '">' +
                '<div><b>' + esc(st.tool) + '</b>(<code>' + esc(st.arg || "") + '</code>)</div>' +
                (st.preview ? '<div style="margin-top:3px;color:#64748b;white-space:pre-wrap;">' + esc(st.preview.slice(0, 180)) + '</div>' : '') +
                '</div>'
              ).join("") || '<div class="muted">Thinking &amp; planning tool calls…</div>';
              traceHtml =
                '<div id="trace_' + m.id + '" class="trace-box' + (isOpen ? ' open' : '') + '">' +
                '<div class="trace-sum" onclick="toggleTrace(' + m.id + ')"><span>' + sumLbl + '</span><span>▾</span></div>' +
                '<div class="trace-body">' + stepsRows + '</div></div>';
            }}
            const bodyHtml = m.content
              ? renderMarkdown(m.content)
              : (isRunning ? '<span class="muted">Thinking…</span>' : '<span class="muted">(no text output)</span>');
            return '<div class="msg-row assistant">' + traceHtml + '<div class="bubble">' + bodyHtml + '</div></div>';
          }}).join("");
        }}

        if (forceBottom) {{
          _userScrolledUp = false;
          stream.scrollTop = stream.scrollHeight;
          document.getElementById("jumpBottomBtn").style.display = "none";
        }} else if (_userScrolledUp) {{
          // Respect user's scroll position! Do NOT yank back to bottom.
          stream.scrollTop = prevScrollTop;
          document.getElementById("jumpBottomBtn").style.display = "inline-flex";
        }} else {{
          stream.scrollTop = stream.scrollHeight;
        }}
      }}

      // Never disable Send while running — switch cleanly into Queue mode!
      const sendBtn = document.getElementById("chatSendBtn");
      const inp = document.getElementById("chatInput");
      document.getElementById("chatStopBtn").style.display = sess.running ? "inline-flex" : "none";
      sendBtn.disabled = false;
      if (sess.running) {{
        sendBtn.textContent = "Queue ↑";
        sendBtn.classList.remove("btn-primary");
        sendBtn.classList.add("btn-purple");
        inp.placeholder = "Agent is working — send a follow-up message to queue next…";
      }} else {{
        sendBtn.textContent = "Send ↑";
        sendBtn.classList.remove("btn-purple");
        sendBtn.classList.add("btn-primary");
        inp.placeholder = "Message this session (remembers context · auto-summarizes · supports queued prompts)…";
      }}

      clearTimeout(_chatPoll);
      if (sess.running || qCount > 0) {{
        _chatPoll = setTimeout(() => loadSessionMessages(false), 850);
      }}
    }}

    function handleChatKey(e) {{
      if (e.key === "Enter" && !e.shiftKey) {{
        e.preventDefault();
        sendChatTurn();
      }}
    }}

    async function sendChatTurn() {{
      const inp = document.getElementById("chatInput");
      const prompt = (inp.value || "").trim();
      if (!prompt) return;
      const provEl = document.getElementById("chatProviderSel");
      const prov = provEl ? provEl.value : "local";
      inp.value = "";
      const r = await apiPost("/api/sessions/send", {{
        agent_id: _chatAgent,
        session_id: _chatSessionId,
        prompt: prompt,
        provider: prov
      }});
      if (r && r.session_id) {{
        _chatSessionId = r.session_id;
        _lastRenderSig = "";
        history.replaceState(null, "", "/chat?agent=" + encodeURIComponent(_chatAgent) + "&session=" + encodeURIComponent(_chatSessionId));
        if (r.queued) {{
          showToast("⏳ Queued (#" + r.queue_position + ") — will execute right after current turn!");
        }}
        await refreshSessionsList(false);
        await loadSessionMessages(!_userScrolledUp);
      }}
    }}

    async function stopChatTurn() {{
      if (!_chatSessionId) return;
      await apiPost("/api/sessions/stop", {{session_id: _chatSessionId}});
      showToast("⏹ Stopping active turn…");
    }}

    updateAgentPills();
    refreshSessionsList(true);
    """
    return render_shell("chat", "💬 Interactive Agent Sessions", body, extra_js=js, current_user=current_user)

