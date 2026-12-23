#!/usr/bin/env python3
"""
Auto-discovering Agent Plugin Registry for AmanAgent OS.
Reads agents/*/agent.json and aggregates zero-token SQLite KPIs for the Universal Hub.
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

LOCAL_AGENT_ROOT = Path("/Users/amanpareek/Desktop/local-agent")
AGENTS_DIR = LOCAL_AGENT_ROOT / "agents"
JOB_AGENT_ROOT = Path("/Users/amanpareek/Desktop/job-apply-agent")

# Allow importing isolated adapters without polluting global context
for p in (str(LOCAL_AGENT_ROOT / "hub"), str(JOB_AGENT_ROOT), str(AGENTS_DIR / "video"), str(AGENTS_DIR / "appdev"), str(AGENTS_DIR / "social"), str(AGENTS_DIR / "imaging")):
    if p not in sys.path:
        sys.path.insert(0, p)


def discover_agents() -> list[dict[str, Any]]:
    order = {"jobs": 0, "video": 1, "appdev": 2, "social": 3, "imaging": 4}
    agents: list[dict[str, Any]] = []
    if not AGENTS_DIR.is_dir():
        return agents
    for manifest in sorted(AGENTS_DIR.glob("*/agent.json")):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            skill_file = manifest.parent / "SKILL.md"
            data["skill_path"] = str(skill_file) if skill_file.is_file() else ""
            data["skill_chars"] = len(skill_file.read_text(encoding="utf-8")) if skill_file.is_file() else 0
            agents.append(data)
        except Exception:
            continue
    agents.sort(key=lambda a: (order.get(a.get("id", ""), 99), a.get("name", "")))
    return agents


def get_agent(agent_id: str) -> dict[str, Any] | None:
    for a in discover_agents():
        if a.get("id") == agent_id:
            return a
    return None


def load_isolated_skill(agent_id: str) -> str:
    """Load ONLY the target agent's SKILL.md — strict zero context leakage across agents."""
    a = get_agent(agent_id)
    if not a or not a.get("skill_path"):
        return ""
    p = Path(a["skill_path"])
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def get_system_health() -> dict[str, Any]:
    ollama_ok = False
    ollama_models: list[str] = []
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.5) as r:
            d = json.loads(r.read())
            ollama_ok = True
            ollama_models = [m.get("name", "") for m in d.get("models", [])]
    except Exception:
        pass

    import socket
    pw_ext_ok = False
    try:
        with socket.create_connection(("127.0.0.1", 8931), timeout=0.5):
            pw_ext_ok = True
    except Exception:
        pass

    freellmapi_ok = False
    try:
        with socket.create_connection(("127.0.0.1", 3001), timeout=0.5):
            freellmapi_ok = True
    except Exception:
        pass

    omniroute_ok = False
    try:
        with socket.create_connection(("127.0.0.1", 20128), timeout=0.5):
            omniroute_ok = True
    except Exception:
        pass

    import specialists as _sp
    qwen4_ok = _sp.is_qwen4_installed()
    qwen38_ok = _sp.is_qwen38_installed()
    freevideo_ok = _sp.is_freevideo_installed()
    gemini_ok = (Path.home() / ".local-agent" / "gemini_api_key").is_file()
    slack_ok = (Path.home() / ".local-agent" / "slack_config.json").is_file()
    telegram_ok = (Path.home() / ".local-agent" / "telegram_bridge.json").is_file()

    return {
        "ollama_ok": ollama_ok or qwen4_ok,
        "qwen4_ok": qwen4_ok,
        "qwen38_ok": qwen38_ok,
        "freevideo_ok": freevideo_ok,
        "freellmapi_ok": freellmapi_ok,
        "omniroute_ok": omniroute_ok,
        "ollama_models": ollama_models,
        "playwright_ext_ok": pw_ext_ok,
        "sde3_sdk_ok": gemini_ok,
        "slack_ok": slack_ok,
        "telegram_ok": telegram_ok,
    }


def _pl(n: int, singular: str, plural: str | None = None) -> str:
    return f"{n} {singular if n == 1 else (plural or singular + 's')}"


def get_hub_summary() -> dict[str, Any]:
    """Zero-token aggregated KPI snapshot across all registered isolated agents."""
    try:
        import dashboard as jobs_dashboard
        jobs_st = jobs_dashboard.load_stats(JOB_AGENT_ROOT / "data" / "jobs.db")
    except Exception:
        jobs_st = {"total": 0, "applied": 0, "ready_zero_login": 0, "recent_applied": []}
    import pipeline as video_pipeline
    import adapter as appdev_adapter
    import publisher as social_publisher
    import studio as imaging_studio
    import specialists
    video_st = video_pipeline.get_status()
    dev_st = appdev_adapter.get_status()
    social_st = social_publisher.get_status()
    img_st = imaging_studio.get_status()
    spec_st = specialists.get_specialists_status()

    agents = discover_agents()
    kpis = {
        "jobs": {
            "primary": f"{jobs_st['applied']} Applied",
            "secondary": f"{jobs_st['ready_zero_login']} zero-login ready · {jobs_st['total']} tracked",
            "metrics": {
                "total": jobs_st["total"],
                "applied": jobs_st["applied"],
                "ready_zero_login": jobs_st["ready_zero_login"],
            },
        },
        "video": {
            "primary": _pl(video_st["videos"], "Video"),
            "secondary": f"{_pl(video_st['audios'], 'voiceover')} · {video_st['capcuts']} CapCut · HyperFrames",
            "metrics": {
                "videos": video_st["videos"],
                "audios": video_st["audios"],
                "capcuts": video_st["capcuts"],
            },
        },
        "appdev": {
            "primary": _pl(dev_st["project_count"], "Repo"),
            "secondary": f"{dev_st['task_counts']['todo']} todo · {dev_st['task_counts']['done']} done · Qwen4-35B-A3B M6",
            "metrics": {
                "projects": dev_st["project_count"],
                "todo": dev_st["task_counts"]["todo"],
                "done": dev_st["task_counts"]["done"],
            },
        },
        "social": {
            "primary": _pl(social_st["drafts"], "Draft"),
            "secondary": f"{social_st['published']} published · Instagram · YouTube · LinkedIn",
            "metrics": {
                "drafts": social_st["drafts"],
                "published": social_st["published"],
            },
        },
        "imaging": {
            "primary": _pl(img_st["generated"] + img_st["edited"], "Image"),
            "secondary": f"{img_st['inspected']} vision audits · Z-Image · FLUX.2 Klein · Qwen3-VL",
            "metrics": {
                "generated": img_st["generated"],
                "edited": img_st["edited"],
                "inspected": img_st["inspected"],
            },
        },
    }

    for a in agents:
        a["kpi"] = kpis.get(a["id"], {"primary": "Ready", "secondary": "", "metrics": {}})

    # Cross-agent recent feed (real verified activity only, cleanly formatted timestamps)
    def _fmt_ts(ts: Any) -> str:
        s = str(ts or "").replace("T", " ")
        return s[:16]

    feed: list[dict[str, str]] = []
    for j in jobs_st.get("recent_applied", [])[:6]:
        feed.append({"agent": "Jobs", "title": f"Applied: {j['company']} — {j['title']}", "time": _fmt_ts(j.get("updated_at")), "route": "/agent/jobs"})
    for v in video_st.get("items", [])[:4]:
        feed.append({"agent": "Video", "title": f"Rendered ({v['engine']}): {v['title']}", "time": _fmt_ts(v.get("created_at")), "route": "/agent/video"})
    for t in dev_st.get("tasks", [])[:4]:
        feed.append({"agent": "App Dev", "title": f"[{t['status']}] {t['project_name']}: {t['title']}", "time": _fmt_ts(t.get("updated_at")), "route": "/agent/appdev"})
    for p in social_st.get("posts", [])[:4]:
        feed.append({"agent": "Social", "title": f"[{p['platform']}/{p['status']}] {p['title']}", "time": _fmt_ts(p.get("updated_at")), "route": "/agent/social"})
    for im in img_st.get("items", [])[:4]:
        feed.append({"agent": "Imaging", "title": f"[{im['kind']}/{im['engine']}] {im['prompt'][:52]}", "time": _fmt_ts(im.get("created_at")), "route": "/agent/imaging"})
    feed.sort(key=lambda x: x["time"], reverse=True)

    return {
        "agents": agents,
        "system": get_system_health(),
        "specialists": spec_st,
        "feed": feed[:12],
    }
