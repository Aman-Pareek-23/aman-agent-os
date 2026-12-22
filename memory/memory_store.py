#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
Persistent SQLite FTS5 Episodic, Skill & Preference Memory Engine.
Inspired by NousResearch/hermes-agent and basic-memory.

Supports:
  - Full-text BM25 search (SQLite FTS5) over skills, lessons, Q&A answers, preferences, and ATS quirks
  - Automatic sync to human-readable memory/MEMORY.md
  - Zero extra RAM / zero external vector DB overhead
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MEMORY_DIR = Path(__file__).resolve().parent
DB_PATH = MEMORY_DIR / "agent_memory.db"
MARKDOWN_PATH = MEMORY_DIR / "MEMORY.md"

VALID_KINDS = ("skill", "preference", "lesson", "qa", "ats_quirk", "video_preset", "fact")


def connect() -> sqlite3.Connection:
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT UNIQUE NOT NULL,
            kind TEXT NOT NULL DEFAULT 'lesson',
            tags TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'agent',
            hit_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
            key, kind, tags, content,
            content='memories',
            content_rowid='id'
        );

        CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
            INSERT INTO memories_fts(rowid, key, kind, tags, content)
            VALUES (new.id, new.key, new.kind, new.tags, new.content);
        END;

        CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
            INSERT INTO memories_fts(memories_fts, rowid, key, kind, tags, content)
            VALUES ('delete', old.id, old.key, old.kind, old.tags, old.content);
        END;

        CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
            INSERT INTO memories_fts(memories_fts, rowid, key, kind, tags, content)
            VALUES ('delete', old.id, old.key, old.kind, old.tags, old.content);
            INSERT INTO memories_fts(rowid, key, kind, tags, content)
            VALUES (new.id, new.key, new.kind, new.tags, new.content);
        END;
        """
    )
    conn.commit()
    return conn


def sync_markdown(conn: sqlite3.Connection | None = None) -> None:
    close = False
    if conn is None:
        conn = connect()
        close = True
    try:
        rows = conn.execute(
            "SELECT key, kind, tags, content, updated_at FROM memories ORDER BY kind, updated_at DESC"
        ).fetchall()
        lines = [
            "# Local Agent Persistent Memory",
            "",
            f"_Auto-synced from SQLite FTS5 (`agent_memory.db`) — {len(rows)} memories._",
            "",
        ]
        current_kind = None
        for r in rows:
            if r["kind"] != current_kind:
                current_kind = r["kind"]
                lines.append(f"## {current_kind.replace('_', ' ').title()}")
                lines.append("")
            tag_str = f" `[{r['tags']}]`" if r["tags"] else ""
            lines.append(f"- **{r['key']}**{tag_str}: {r['content']}")
        lines.append("")
        MARKDOWN_PATH.write_text("\n".join(lines), encoding="utf-8")
    finally:
        if close:
            conn.close()


def save_memory(
    key: str,
    content: str,
    kind: str = "lesson",
    tags: str = "",
    source: str = "agent",
) -> dict[str, Any]:
    kind = kind.strip().lower()
    if kind not in VALID_KINDS:
        kind = "lesson"
    now = datetime.now(timezone.utc).isoformat()
    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO memories (key, kind, tags, content, source, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                kind=excluded.kind,
                tags=excluded.tags,
                content=excluded.content,
                source=excluded.source,
                updated_at=excluded.updated_at
            """,
            (key.strip(), kind, tags.strip(), content.strip(), source, now, now),
        )
        conn.commit()
        sync_markdown(conn)
        row = conn.execute("SELECT * FROM memories WHERE key = ?", (key.strip(),)).fetchone()
        return dict(row)
    finally:
        conn.close()


def search_memories(query: str, kind: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
    conn = connect()
    try:
        tokens = [t for t in query.replace("-", " ").split() if t.strip()]
        if not tokens:
            return list_memories(kind=kind, limit=limit)
        # Safe FTS5 prefix OR query so natural-language searches never crash on syntax chars
        safe_tokens = ["".join(ch for ch in t if ch.isalnum() or ch == "_") for t in tokens]
        safe_tokens = [t for t in safe_tokens if t]
        if not safe_tokens:
            return list_memories(kind=kind, limit=limit)
        fts_query = " OR ".join(f"{t}*" for t in safe_tokens)

        sql = """
            SELECT m.*, bm25(memories_fts) AS rank
            FROM memories_fts
            JOIN memories m ON m.id = memories_fts.rowid
            WHERE memories_fts MATCH ?
        """
        params: list[Any] = [fts_query]
        if kind:
            sql += " AND m.kind = ?"
            params.append(kind.strip().lower())
        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        for r in rows:
            conn.execute("UPDATE memories SET hit_count = hit_count + 1 WHERE id = ?", (r["id"],))
        conn.commit()
        return rows
    finally:
        conn.close()


def list_memories(kind: str | None = None, limit: int = 25) -> list[dict[str, Any]]:
    conn = connect()
    try:
        if kind:
            rows = conn.execute(
                "SELECT * FROM memories WHERE kind = ? ORDER BY updated_at DESC LIMIT ?",
                (kind.strip().lower(), limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM memories ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def delete_memory(key: str) -> bool:
    conn = connect()
    try:
        cur = conn.execute("DELETE FROM memories WHERE key = ?", (key.strip(),))
        conn.commit()
        sync_markdown(conn)
        return cur.rowcount > 0
    finally:
        conn.close()


def seed_defaults() -> None:
    """Seed Aman's verified baseline preferences and learned lessons."""
    defaults = [
        ("candidate_target_role", "preference", "job,sde2,backend", "Target 3+ yr SDE-2 Backend roles across naming conventions (SDE II, Backend Engineer II, Software Engineer II, Senior SWE 3-5y, MTS-2). Avoid Amazon (current employer), SDE-1, frontend-only, mobile, Staff/Principal/Manager, 6+ yrs."),
        ("candidate_locations", "preference", "job,location", "Preferred locations: Noida, Gurugram/Gurgaon, Delhi NCR, Pune, Mumbai, Hyderabad, Remote."),
        ("candidate_comp_notice", "qa", "job,ctc,notice", "Current CTC: 36.5 LPA (22 base + 6.5 bonus + 8 stock). Expected CTC: 45-50 LPA (use 45 for numeric fields). Notice period: 30 days. DOB: 23/06/2001."),
        ("ats_greenhouse_rule", "ats_quirk", "job,greenhouse,playwright", "Greenhouse forms render directly on the page (#first_name, #last_name, #email, #phone, #resume). Skip role=combobox inputs in plain-text autofill so React-Select dropdowns are not corrupted."),
        ("ats_workday_rule", "ats_quirk", "job,workday,playwright", "Workday uses SPA hydration: wait for [data-automation-id='adventureButton'], click Apply Manually, and handle company-specific Sign In / Create Account before filling My Information."),
        ("ats_smartrecruiters_rule", "ats_quirk", "job,smartrecruiters,playwright", "SmartRecruiters uses OneTrust cookie banner (#onetrust-reject-all-handler), #st-apply ('I'm interested'), and Shadow DOM inputs (#first-name-input, #email-input, #confirm-email-input)."),
        ("chrome_profile_rule", "skill", "chrome,playwright,login", "Use shared real Google Chrome profile at ~/.local-agent/chrome-profile (--remote-debugging-port=9222). Log in once via Google Sign-In/OTP; never store raw passwords in plaintext."),
        ("video_capcut_mac_path", "video_preset", "video,capcut,macos", "CapCut International macOS drafts live at ~/Movies/CapCut/User Data/Projects/com.lveditor.draft/<uuid>/ with os='mac' and timings in microseconds. Generate drafts one-way and export via CapCut or headless FFmpeg."),
        ("ollama_24gb_model_rule", "lesson", "ollama,mlx,mac", "On 24 GB Apple M6, keep active models in 4B-14B MLX range (qwen3.5:4b-32k or qwen3.5:9b-32k) for 100% GPU speed alongside Chrome. Always disable WebSearch/WebFetch/auto-mode on local Ollama Claude Code."),
    ]
    conn = connect()
    try:
        existing = {r[0] for r in conn.execute("SELECT key FROM memories").fetchall()}
        for key, kind, tags, content in defaults:
            if key not in existing:
                save_memory(key=key, content=content, kind=kind, tags=tags, source="seed")
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="SQLite FTS5 Local Agent Memory CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_seed = sub.add_parser("seed")
    p_seed.set_defaults(func=lambda _: (seed_defaults(), print(f"Seeded {DB_PATH} & synced {MARKDOWN_PATH}")))

    p_save = sub.add_parser("save")
    p_save.add_argument("key")
    p_save.add_argument("content")
    p_save.add_argument("--kind", default="lesson", choices=VALID_KINDS)
    p_save.add_argument("--tags", default="")
    p_save.set_defaults(func=lambda a: print(json.dumps(save_memory(a.key, a.content, a.kind, a.tags), indent=2)))

    p_search = sub.add_parser("search")
    p_search.add_argument("query")
    p_search.add_argument("--kind", default=None)
    p_search.add_argument("--limit", type=int, default=8)
    p_search.set_defaults(func=lambda a: print(json.dumps(search_memories(a.query, a.kind, a.limit), indent=2)))

    p_list = sub.add_parser("list")
    p_list.add_argument("--kind", default=None)
    p_list.add_argument("--limit", type=int, default=25)
    p_list.set_defaults(func=lambda a: print(json.dumps(list_memories(a.kind, a.limit), indent=2)))

    p_del = sub.add_parser("delete")
    p_del.add_argument("key")
    p_del.set_defaults(func=lambda a: print(json.dumps({"deleted": delete_memory(a.key)})))

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
