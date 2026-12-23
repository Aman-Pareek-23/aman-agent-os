#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
AmanAgent OS — Multi-Tenant Authentication, User Profiles, Resume Vault & Admin RBAC (`auth.py`).

Features:
  - SQLite user/session store at `~/.local-agent/users.db` (outside git, `0600` permissions)
  - PBKDF2-HMAC-SHA256 password hashing (200,000 iterations, random 16-byte salt)
  - Built-in Admin owner (`amanmanu23@gmail.com`) with full control over all users & tool permissions
  - Public self-service user registration (`/api/auth/register`) & login (`/api/auth/login`)
  - Cross-origin Bearer token + Cookie auth (works seamlessly from `aman-pareek-23.github.io` over Cloudflare HTTPS tunnels on iPhone Safari & Desktop Chrome with zero third-party cookie failures!)
  - Per-user isolated Profile & PDF/DOCX Resume storage (`~/.local-agent/user_resumes/<user_id>/`)
  - Granular Admin Permission Matrix: Admin controls exactly which tools (`jobs`, `chat`, `video`, `imaging`, `social`, `appdev`) each user is allowed to access.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from typing import Any

USERS_DB = Path.home() / ".local-agent" / "users.db"
RESUMES_ROOT = Path.home() / ".local-agent" / "user_resumes"
UPLOADS_ROOT = Path.home() / ".local-agent" / "uploads"

ADMIN_EMAIL = "amanmanu23@gmail.com"
ALL_TOOLS = ("jobs", "chat", "video", "imaging", "social", "appdev")
DEFAULT_USER_TOOLS = ("jobs", "chat", "video", "imaging")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _hash_password(password: str, salt: bytes | None = None) -> str:
    s = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), s, 200_000)
    return f"pbkdf2_sha256$200000${s.hex()}${dk.hex()}"


def _verify_password(password: str, encoded: str) -> bool:
    try:
        algo, iters_s, salt_hex, hash_hex = encoded.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iters_s),
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def _db() -> sqlite3.Connection:
    USERS_DB.parent.mkdir(parents=True, exist_ok=True)
    RESUMES_ROOT.mkdir(parents=True, exist_ok=True)
    UPLOADS_ROOT.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(USERS_DB), timeout=15.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL;")
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            full_name TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT 'user',
            is_active INTEGER NOT NULL DEFAULT 1,
            permissions_json TEXT NOT NULL DEFAULT '[]',
            target_roles TEXT NOT NULL DEFAULT 'Software Engineer II (Backend / Full-Stack)',
            preferred_locations TEXT NOT NULL DEFAULT 'Noida, Gurugram, Delhi NCR, Hyderabad, Pune, Bengaluru',
            skills TEXT NOT NULL DEFAULT '',
            experience_years TEXT NOT NULL DEFAULT '',
            resume_filename TEXT NOT NULL DEFAULT '',
            resume_path TEXT NOT NULL DEFAULT '',
            resume_updated_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            last_login_at TEXT NOT NULL DEFAULT ''
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS auth_sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    con.commit()
    try:
        os.chmod(USERS_DB, 0o600)
    except Exception:
        pass
    return con


def ensure_admin_seeded(admin_password: str | None = None) -> None:
    """Ensure `amanmanu23@gmail.com` exists with `role='admin'` and full permissions."""
    con = _db()
    row = con.execute("SELECT * FROM users WHERE lower(email) = ?", (ADMIN_EMAIL.lower(),)).fetchone()
    now = _now_iso()
    full_perms = json.dumps(list(ALL_TOOLS))
    default_resume = Path("/Users/amanpareek/Desktop/job-apply-agent/resume/Aman_2026_resume.pdf")
    r_name = default_resume.name if default_resume.is_file() else ""
    r_path = str(default_resume) if default_resume.is_file() else ""

    if row is None:
        pw = admin_password or os.environ.get("AMAN_ADMIN_INIT_PW") or secrets.token_urlsafe(18)
        con.execute(
            """
            INSERT INTO users (
                email, password_hash, full_name, role, is_active, permissions_json,
                target_roles, preferred_locations, skills, experience_years,
                resume_filename, resume_path, resume_updated_at, created_at, last_login_at
            ) VALUES (?, ?, ?, 'admin', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ADMIN_EMAIL,
                _hash_password(pw),
                "Aman Pareek",
                full_perms,
                "SDE-2 / Senior Software Engineer (Backend, Distributed Systems, AI)",
                "Noida, Gurugram, Delhi NCR, Hyderabad, Pune, Bengaluru",
                "Java, Python, Go, Distributed Systems, Kafka, Redis, AWS, Microservices",
                "3+ years",
                r_name,
                r_path,
                now if r_path else "",
                now,
                now,
            ),
        )
        con.commit()
    elif admin_password:
        con.execute(
            "UPDATE users SET password_hash = ?, role = 'admin', is_active = 1, permissions_json = ? WHERE id = ?",
            (_hash_password(admin_password), full_perms, row["id"]),
        )
        con.commit()
    con.close()


def _serialize_user(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    is_adm = (d.get("role") == "admin") or (str(d.get("email", "")).lower() == ADMIN_EMAIL.lower())
    try:
        perms = json.loads(d.get("permissions_json") or "[]")
    except Exception:
        perms = list(DEFAULT_USER_TOOLS)
    if is_adm:
        perms = list(ALL_TOOLS)
    rpath = d.get("resume_path") or ""
    has_res = bool(rpath and Path(rpath).is_file())
    return {
        "id": d["id"],
        "email": d["email"],
        "full_name": d.get("full_name") or d["email"].split("@")[0],
        "role": "admin" if is_adm else "user",
        "is_admin": is_adm,
        "is_active": bool(d.get("is_active", 1)),
        "permissions": perms,
        "target_roles": d.get("target_roles") or "",
        "preferred_locations": d.get("preferred_locations") or "",
        "skills": d.get("skills") or "",
        "experience_years": d.get("experience_years") or "",
        "has_resume": has_res,
        "resume_filename": d.get("resume_filename") if has_res else "",
        "resume_updated_at": d.get("resume_updated_at") or "",
        "created_at": d.get("created_at") or "",
        "last_login_at": d.get("last_login_at") or "",
    }


def create_session_for_user(user_id: int, days: int = 30) -> str:
    tok = f"aman_u_{secrets.token_urlsafe(32)}"
    now = datetime.now()
    exp = (now + timedelta(days=days)).isoformat(timespec="seconds")
    con = _db()
    con.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now.isoformat(timespec="seconds"),))
    con.execute(
        "INSERT INTO auth_sessions (token, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (tok, user_id, exp, now.isoformat(timespec="seconds")),
    )
    con.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now.isoformat(timespec="seconds"), user_id))
    con.commit()
    con.close()
    return tok


def authenticate_user(email: str, password: str) -> tuple[dict[str, Any], str]:
    clean_email = (email or "").strip().lower()
    if not clean_email or not password:
        raise ValueError("Email and password are required")
    con = _db()
    row = con.execute("SELECT * FROM users WHERE lower(email) = ?", (clean_email,)).fetchone()
    con.close()
    if not row or not _verify_password(password, row["password_hash"]):
        raise PermissionError("Invalid email or password")
    if not int(row["is_active"]):
        raise PermissionError("Your account has been disabled by the administrator")
    user = _serialize_user(row)
    tok = create_session_for_user(int(row["id"]))
    return user, tok


def register_new_user(email: str, password: str, full_name: str = "") -> tuple[dict[str, Any], str]:
    clean_email = (email or "").strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", clean_email):
        raise ValueError("Please enter a valid email address")
    if len(password or "") < 6:
        raise ValueError("Password must be at least 6 characters")
    con = _db()
    existing = con.execute("SELECT id FROM users WHERE lower(email) = ?", (clean_email,)).fetchone()
    if existing:
        con.close()
        raise ValueError("An account with this email already exists — please Sign In")
    role = "admin" if clean_email == ADMIN_EMAIL.lower() else "user"
    perms = list(ALL_TOOLS) if role == "admin" else list(DEFAULT_USER_TOOLS)
    now = _now_iso()
    cur = con.execute(
        """
        INSERT INTO users (
            email, password_hash, full_name, role, is_active, permissions_json, created_at, last_login_at
        ) VALUES (?, ?, ?, ?, 1, ?, ?, ?)
        """,
        (
            clean_email,
            _hash_password(password),
            (full_name or clean_email.split("@")[0]).strip()[:80],
            role,
            json.dumps(perms),
            now,
            now,
        ),
    )
    uid = int(cur.lastrowid)
    row = con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    con.commit()
    con.close()
    assert row is not None
    tok = create_session_for_user(uid)
    return _serialize_user(row), tok


def get_user_by_token(token: str) -> dict[str, Any] | None:
    tok = (token or "").strip()
    if not tok:
        return None
    now = _now_iso()
    con = _db()
    srow = con.execute(
        "SELECT user_id, expires_at FROM auth_sessions WHERE token = ?",
        (tok,),
    ).fetchone()
    if not srow or srow["expires_at"] < now:
        con.close()
        return None
    urow = con.execute("SELECT * FROM users WHERE id = ?", (srow["user_id"],)).fetchone()
    con.close()
    if not urow or not int(urow["is_active"]):
        return None
    return _serialize_user(urow)


def get_admin_user() -> dict[str, Any]:
    ensure_admin_seeded()
    con = _db()
    row = con.execute("SELECT * FROM users WHERE lower(email) = ?", (ADMIN_EMAIL.lower(),)).fetchone()
    con.close()
    assert row is not None
    return _serialize_user(row)


def revoke_session(token: str) -> None:
    if not token:
        return
    con = _db()
    con.execute("DELETE FROM auth_sessions WHERE token = ?", (token.strip(),))
    con.commit()
    con.close()


def update_profile(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    con = _db()
    row = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        con.close()
        raise KeyError("User not found")
    full_name = str(data.get("full_name", row["full_name"])).strip()[:80]
    target_roles = str(data.get("target_roles", row["target_roles"])).strip()[:200]
    pref_locs = str(data.get("preferred_locations", row["preferred_locations"])).strip()[:240]
    skills = str(data.get("skills", row["skills"])).strip()[:400]
    exp_yrs = str(data.get("experience_years", row["experience_years"])).strip()[:40]
    con.execute(
        """
        UPDATE users
        SET full_name = ?, target_roles = ?, preferred_locations = ?, skills = ?, experience_years = ?
        WHERE id = ?
        """,
        (full_name, target_roles, pref_locs, skills, exp_yrs, user_id),
    )
    if data.get("new_password"):
        npw = str(data["new_password"])
        if len(npw) < 6:
            con.close()
            raise ValueError("New password must be at least 6 characters")
        con.execute("UPDATE users SET password_hash = ? WHERE id = ?", (_hash_password(npw), user_id))
    updated = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    con.commit()
    con.close()
    assert updated is not None
    return _serialize_user(updated)


def save_user_resume_base64(user_id: int, filename: str, content_b64: str) -> dict[str, Any]:
    raw_b64 = content_b64.split(",", 1)[-1].strip()
    raw_bytes = base64.b64decode(raw_b64)
    if len(raw_bytes) < 64:
        raise ValueError("Uploaded resume file is empty")
    if len(raw_bytes) > 15 * 1024 * 1024:
        raise ValueError("Resume file must be under 15 MB")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename or "Resume.pdf").name)[:90]
    if not safe_name.lower().endswith((".pdf", ".doc", ".docx", ".txt", ".md")):
        safe_name += ".pdf"
    udir = RESUMES_ROOT / f"user_{user_id}"
    udir.mkdir(parents=True, exist_ok=True)
    dest = udir / safe_name
    dest.write_bytes(raw_bytes)

    now = _now_iso()
    con = _db()
    con.execute(
        "UPDATE users SET resume_filename = ?, resume_path = ?, resume_updated_at = ? WHERE id = ?",
        (safe_name, str(dest), now, user_id),
    )
    updated = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    con.commit()
    con.close()
    assert updated is not None
    return _serialize_user(updated)


def save_uploaded_media_base64(user_id: int, filename: str, content_b64: str) -> dict[str, Any]:
    """Save an uploaded image/file from mobile or desktop for Image Edit, Vision QA, or Chat."""
    raw_b64 = content_b64.split(",", 1)[-1].strip()
    raw_bytes = base64.b64decode(raw_b64)
    if len(raw_bytes) < 16:
        raise ValueError("Uploaded file is empty")
    if len(raw_bytes) > 25 * 1024 * 1024:
        raise ValueError("File must be under 25 MB")
    ext = Path(filename or "upload.png").suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".txt", ".md", ".json", ".csv"):
        ext = ".png"
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(filename or "upload").stem)[:40] or "upload"
    final_name = f"u{user_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{stem}{ext}"
    UPLOADS_ROOT.mkdir(parents=True, exist_ok=True)
    dest = UPLOADS_ROOT / final_name
    dest.write_bytes(raw_bytes)
    return {
        "ok": True,
        "filename": final_name,
        "local_path": str(dest),
        "path": str(dest),
        "url": f"/media/uploads/{final_name}",
        "size_kb": round(len(raw_bytes) / 1024, 1),
    }


def list_all_users() -> list[dict[str, Any]]:
    ensure_admin_seeded()
    con = _db()
    rows = con.execute("SELECT * FROM users ORDER BY role ASC, id ASC").fetchall()
    con.close()
    return [_serialize_user(r) for r in rows]


def admin_update_user_permissions(
    target_user_id: int,
    *,
    permissions: list[str] | None = None,
    is_active: bool | None = None,
    role: str | None = None,
) -> dict[str, Any]:
    con = _db()
    row = con.execute("SELECT * FROM users WHERE id = ?", (target_user_id,)).fetchone()
    if not row:
        con.close()
        raise KeyError("Target user not found")
    if row["email"].lower() == ADMIN_EMAIL.lower():
        # Never allow locking out the primary owner account
        is_active = True
        role = "admin"
        permissions = list(ALL_TOOLS)

    if permissions is not None:
        clean_p = [p for p in permissions if p in ALL_TOOLS]
        con.execute("UPDATE users SET permissions_json = ? WHERE id = ?", (json.dumps(clean_p), target_user_id))
    if is_active is not None:
        con.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if is_active else 0, target_user_id))
    if role in ("admin", "user"):
        con.execute("UPDATE users SET role = ? WHERE id = ?", (role, target_user_id))
    updated = con.execute("SELECT * FROM users WHERE id = ?", (target_user_id,)).fetchone()
    con.commit()
    con.close()
    assert updated is not None
    return _serialize_user(updated)


def admin_create_user(email: str, password: str, full_name: str = "", role: str = "user", permissions: list[str] | None = None) -> dict[str, Any]:
    user, _ = register_new_user(email, password, full_name=full_name)
    if permissions is not None or role == "admin":
        user = admin_update_user_permissions(user["id"], permissions=permissions or list(DEFAULT_USER_TOOLS), role=role)
    return user


def admin_delete_user(target_user_id: int) -> bool:
    con = _db()
    row = con.execute("SELECT email FROM users WHERE id = ?", (target_user_id,)).fetchone()
    if not row:
        con.close()
        return False
    if row["email"].lower() == ADMIN_EMAIL.lower():
        con.close()
        raise ValueError("Cannot delete the primary owner admin account")
    con.execute("DELETE FROM auth_sessions WHERE user_id = ?", (target_user_id,))
    cur = con.execute("DELETE FROM users WHERE id = ?", (target_user_id,))
    con.commit()
    con.close()
    return cur.rowcount > 0


def has_tool_permission(user: dict[str, Any] | None, tool: str) -> bool:
    if not user:
        return False
    if user.get("is_admin") or user.get("role") == "admin":
        return True
    return tool in (user.get("permissions") or [])
