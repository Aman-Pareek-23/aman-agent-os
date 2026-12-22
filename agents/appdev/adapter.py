#!/usr/bin/env python3
"""
App Dev Studio Adapter (Isolated Agent: appdev).
Vibe-Kanban + Opcode inspired local repository registry, Kanban tasks, Git status/diff, and test runner.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

AGENT_DIR = Path(__file__).resolve().parent
DB_PATH = AGENT_DIR / "state.db"

DEFAULT_REPOS = [
    ("firstproject", "/Users/amanpareek/Desktop/firstproject", "AlgoSprint Web App (HTML/CSS/JS)"),
    ("job-apply-agent", "/Users/amanpareek/Desktop/job-apply-agent", "Autonomous India Job Apply Engine"),
    ("local-agent", "/Users/amanpareek/Desktop/local-agent", "AmanAgent OS Multi-Agent Suite"),
]


def init_db() -> sqlite3.Connection:
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            path TEXT NOT NULL,
            description TEXT DEFAULT '',
            test_cmd TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_name TEXT NOT NULL,
            title TEXT NOT NULL,
            prompt TEXT NOT NULL,
            status TEXT DEFAULT 'todo',
            tier TEXT DEFAULT 'sde2',
            last_output TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    now = datetime.now().isoformat(timespec="seconds")
    for name, path, desc in DEFAULT_REPOS:
        if Path(path).is_dir():
            test_cmd = "python3 tests/test_dashboard.py" if name == "job-apply-agent" else ""
            con.execute(
                "INSERT OR IGNORE INTO projects (name, path, description, test_cmd, created_at) VALUES (?, ?, ?, ?, ?)",
                (name, path, desc, test_cmd, now),
            )
    con.commit()
    return con


def _git_info(repo_path: Path) -> dict[str, Any]:
    if not (repo_path / ".git").exists():
        return {"is_git": False, "branch": "-", "dirty": 0, "status": [], "commits": []}
    try:
        branch = subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=str(repo_path), text=True, stderr=subprocess.DEVNULL, timeout=4).strip()
        st = subprocess.check_output(["git", "status", "--short"], cwd=str(repo_path), text=True, stderr=subprocess.DEVNULL, timeout=4).splitlines()
        log = subprocess.check_output(["git", "log", "-n", "5", "--pretty=format:%h %s (%cr)"], cwd=str(repo_path), text=True, stderr=subprocess.DEVNULL, timeout=4).splitlines()
        return {"is_git": True, "branch": branch, "dirty": len(st), "status": st[:15], "commits": log}
    except Exception:
        return {"is_git": True, "branch": "?", "dirty": 0, "status": [], "commits": []}


def get_status() -> dict[str, Any]:
    con = init_db()
    projs = [dict(r) for r in con.execute("SELECT * FROM projects ORDER BY id ASC")]
    for p in projs:
        rp = Path(p["path"])
        p["exists"] = rp.is_dir()
        p["git"] = _git_info(rp) if p["exists"] else {"is_git": False, "branch": "-", "dirty": 0, "status": [], "commits": []}
    tasks = [dict(r) for r in con.execute("SELECT * FROM tasks ORDER BY id DESC LIMIT 60")]
    counts = {st: sum(1 for t in tasks if t["status"] == st) for st in ("todo", "building", "testing", "done")}
    con.close()
    return {
        "projects": projs,
        "tasks": tasks,
        "project_count": len(projs),
        "task_counts": counts,
    }


def add_project(name: str, path: str, description: str = "", test_cmd: str = "", create_dir: bool = False) -> dict[str, Any]:
    rp = Path(path).expanduser().resolve()
    if create_dir:
        rp.mkdir(parents=True, exist_ok=True)
        if not (rp / ".git").exists():
            subprocess.run(["git", "init"], cwd=str(rp), capture_output=True)
    if not rp.is_dir():
        raise ValueError(f"Directory does not exist: {rp}")
    con = init_db()
    con.execute(
        "INSERT OR REPLACE INTO projects (name, path, description, test_cmd, created_at) VALUES (?, ?, ?, ?, ?)",
        (name.strip(), str(rp), description.strip(), test_cmd.strip(), datetime.now().isoformat(timespec="seconds")),
    )
    con.commit()
    con.close()
    return {"ok": True, "name": name.strip(), "path": str(rp)}


def add_task(project_name: str, title: str, prompt: str, tier: str = "sde2") -> dict[str, Any]:
    con = init_db()
    cur = con.execute(
        "INSERT INTO tasks (project_name, title, prompt, status, tier, updated_at) VALUES (?, ?, ?, 'todo', ?, ?)",
        (project_name.strip(), title.strip(), prompt.strip(), tier.strip(), datetime.now().isoformat(timespec="seconds")),
    )
    con.commit()
    tid = int(cur.lastrowid)
    con.close()
    return {"ok": True, "id": tid}


def update_task_status(task_id: int, status: str) -> dict[str, Any]:
    if status not in ("todo", "building", "testing", "done"):
        raise ValueError("Invalid task status")
    con = init_db()
    con.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?", (status, datetime.now().isoformat(timespec="seconds"), task_id))
    con.commit()
    con.close()
    return {"ok": True, "id": task_id, "status": status}


def get_project_path(project_name: str) -> Path:
    con = init_db()
    row = con.execute("SELECT path FROM projects WHERE name = ?", (project_name,)).fetchone()
    con.close()
    if not row:
        raise ValueError(f"Unknown project: {project_name}")
    return Path(row["path"])
