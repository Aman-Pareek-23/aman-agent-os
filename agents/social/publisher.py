#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
Social Publisher Agent Engine (Isolated Agent: social).
Draft-first safe publishing for YouTube Shorts, Instagram Reels, LinkedIn, and optional Postiz API.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

AGENT_DIR = Path(__file__).resolve().parent
DB_PATH = AGENT_DIR / "state.db"
CFG_PATH = Path.home() / ".local-agent" / "social_config.json"
CHROME_MCP = Path.home() / ".local" / "bin" / "chrome-mcp-call"


def init_db() -> sqlite3.Connection:
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            title TEXT NOT NULL,
            caption TEXT NOT NULL,
            hashtags TEXT DEFAULT '',
            media_path TEXT DEFAULT '',
            visibility TEXT DEFAULT 'draft',
            status TEXT DEFAULT 'draft',
            post_url TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    con.commit()
    return con


def load_config() -> dict[str, Any]:
    if not CFG_PATH.is_file():
        return {}
    return json.loads(CFG_PATH.read_text(encoding="utf-8"))


def save_config(cfg: dict[str, Any]) -> None:
    CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CFG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.chmod(CFG_PATH, 0o600)


def get_status() -> dict[str, Any]:
    con = init_db()
    posts = [dict(r) for r in con.execute("SELECT * FROM posts ORDER BY id DESC LIMIT 50")]
    drafts = sum(1 for p in posts if p["status"] == "draft")
    published = sum(1 for p in posts if p["status"] == "published")
    con.close()
    cfg = load_config()
    return {
        "total": len(posts),
        "drafts": drafts,
        "published": published,
        "channels": {
            "youtube": {"mode": "Playwright Chrome Studio + YouTube Data API v3", "ready": CHROME_MCP.exists()},
            "instagram": {"mode": "Playwright Chrome Extension (Logged-in Profile)", "ready": CHROME_MCP.exists()},
            "linkedin": {"mode": "Playwright Chrome Extension (Logged-in Profile)", "ready": CHROME_MCP.exists()},
            "postiz": {"mode": cfg.get("postiz_url") or "Not configured", "ready": bool(cfg.get("postiz_api_key"))},
        },
        "posts": posts,
    }


def generate_copy(topic: str, platform: str = "youtube") -> dict[str, str]:
    """Generate platform-specific viral title, hook caption, and hashtags via Writing Specialist ($0)."""
    prompt = (
        f"You are a growth strategist for {platform.upper()}.\n"
        f"Topic: {topic}\n"
        'Return ONLY valid JSON: {"title":"max 70 chars punchy title","caption":"2-3 short engaging lines with CTA","hashtags":"#tag1 #tag2 #tag3 #tag4 #tag5"}'
    )
    try:
        hub_dir = str(Path(__file__).resolve().parent.parent.parent / "hub")
        if hub_dir not in sys.path:
            sys.path.insert(0, hub_dir)
        import specialists
        writer_model = specialists.resolve_specialist_model("writing") or "qwen3.5:9b-32k"
        specialists.unload_ollama_models(except_model=writer_model)
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/generate",
            data=json.dumps({
                "model": writer_model,
                "prompt": prompt,
                "stream": False,
                "think": False,
                "format": "json",
                "options": {"temperature": 0.7, "num_predict": 320},
            }).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = json.loads(r.read()).get("response", "")
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            d = json.loads(m.group(0))
            return {
                "title": str(d.get("title", topic[:65])).strip(),
                "caption": str(d.get("caption", f"Deep dive into {topic}.")).strip(),
                "hashtags": str(d.get("hashtags", "#ai #tech #coding #automation #shorts")).strip(),
            }
    except Exception:
        pass
    return {
        "title": f"{topic[:58]} — Explained!",
        "caption": f"Built & tested: {topic}.\nSave this for later and comment if you want the GitHub setup!",
        "hashtags": "#ai #coding #automation #softwareengineering #shorts",
    }


def create_post(platform: str, title: str, caption: str, hashtags: str = "", media_path: str = "", visibility: str = "draft") -> dict[str, Any]:
    con = init_db()
    now = datetime.now().isoformat(timespec="seconds")
    cur = con.execute(
        """
        INSERT INTO posts (platform, title, caption, hashtags, media_path, visibility, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?)
        """,
        (platform.lower(), title.strip(), caption.strip(), hashtags.strip(), media_path.strip(), visibility, now, now),
    )
    con.commit()
    pid = int(cur.lastrowid)
    con.close()
    return {"ok": True, "id": pid}


def open_studio_upload(post_id: int, publish_public: bool = False) -> dict[str, Any]:
    """
    Safe Draft-First Studio Uploader via your already-logged-in Chrome Playwright Extension.
    Opens YouTube Studio / Instagram / LinkedIn composer in a new tab & prepares the post cleanly.
    """
    con = init_db()
    row = con.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    if not row:
        con.close()
        raise ValueError(f"Post #{post_id} not found")
    post = dict(row)
    con.close()

    platform = post["platform"].lower()
    studio_urls = {
        "youtube": "https://studio.youtube.com/",
        "instagram": "https://www.instagram.com/",
        "linkedin": "https://www.linkedin.com/feed/",
    }
    target_url = studio_urls.get(platform, "https://studio.youtube.com/")

    if not CHROME_MCP.exists():
        return {"ok": False, "error": "chrome-mcp-call not found"}

    print(f"[Social] Opening {platform.title()} in your logged-in Chrome via Playwright Extension (zero popups)...", flush=True)
    subprocess.run([str(CHROME_MCP), "browser_tabs", json.dumps({"action": "new"})], check=False)
    res = subprocess.run([str(CHROME_MCP), "browser_navigate", json.dumps({"url": target_url})], capture_output=True, text=True)
    print(res.stdout[:600], flush=True)

    full_caption = f"{post['caption']}\n\n{post['hashtags']}".strip()
    # Copy caption to macOS clipboard so user can also paste with Cmd+V instantaneously!
    try:
        subprocess.run(["/usr/bin/pbcopy"], input=full_caption, text=True, check=False)
        print("[Social] Copied ready-to-paste caption + hashtags to macOS clipboard!", flush=True)
    except Exception:
        pass

    con = init_db()
    new_status = "opened_studio" if not publish_public else "ready_to_publish"
    con.execute("UPDATE posts SET status = ?, updated_at = ? WHERE id = ?", (new_status, datetime.now().isoformat(timespec="seconds"), post_id))
    con.commit()
    con.close()
    return {
        "ok": True,
        "post_id": post_id,
        "platform": platform,
        "studio_url": target_url,
        "media_path": post["media_path"],
        "clipboard_ready": True,
        "safety_mode": "draft_first" if not publish_public else "publish_requested",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Social Publisher CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_st = sub.add_parser("status")
    p_st.set_defaults(func=lambda a: print(json.dumps(get_status(), indent=2)))

    p_cp = sub.add_parser("generate-copy")
    p_cp.add_argument("--topic", required=True)
    p_cp.add_argument("--platform", default="youtube")
    p_cp.set_defaults(func=lambda a: print(json.dumps(generate_copy(a.topic, a.platform), indent=2)))

    p_up = sub.add_parser("open-studio")
    p_up.add_argument("--post-id", type=int, required=True)
    p_up.add_argument("--public", action="store_true")
    p_up.set_defaults(func=lambda a: print(json.dumps(open_studio_upload(a.post_id, publish_public=a.public), indent=2)))

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
