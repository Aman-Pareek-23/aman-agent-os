"""Production multi-tenant auth module.

Rules:
- Admin: amanmanu23@gmail.com / Aman@23pareek (hardcoded, cannot be changed)
- Other users can self-register via the frontend
- Sessions are JWT-like signed tokens stored in httpOnly cookies
- Every user sees only their own data
"""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from datetime import datetime, timezone
from typing import Optional

DB_PATH = os.environ.get("JOBS_DB", "data/jobs.db")
SECRET_KEY = os.environ.get("SECRET_KEY", secrets.token_hex(32))
SESSION_EXPIRY_SECONDS = 7 * 24 * 3600  # 7 days

ADMIN_EMAIL = "amanmanu23@gmail.com"
ADMIN_PASSWORD_HASH = hashlib.sha256("Aman@23pareek".encode()).hexdigest()

# Cloud deployment: use persistent volume path
DB_PATH_CLOUD = "/var/data/jobs_cloud.db"

def get_db_path():
    """Return cloud DB path if available, else local."""
    if os.path.exists("/var/data/jobs_cloud.db"):
        return DB_PATH_CLOUD
    return DB_PATH


def _hash_pw(pw: str) -> str:
    return hashlib.sha256(pw.encode()).hexdigest()


def _sign_token(payload: dict) -> str:
    """Create a signed session token."""
    data = json.dumps(payload, separators=(",", ":"))
    sig = hmac.new(SECRET_KEY.encode(), data.encode(), hashlib.sha256).hexdigest()
    return f"{data}.{sig}"


def _verify_token(token: str) -> Optional[dict]:
    """Verify and decode a session token. Returns payload or None."""
    if not token or "." not in token:
        return None
    parts = token.rsplit(".", 1)
    if len(parts) != 2:
        return None
    data, sig = parts
    expected_sig = hmac.new(SECRET_KEY.encode(), data.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        payload = json.loads(data)
    except json.JSONDecodeError:
        return None
    # Check expiry
    if payload.get("exp", 0) < time.time():
        return None
    return payload


def init_db():
    """Initialize database tables."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'user',
            full_name TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_login TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS resumes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT DEFAULT 'My Resume',
            content TEXT NOT NULL DEFAULT '',
            is_primary INTEGER DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP NOT NULL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_tools (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            tool_name TEXT NOT NULL,
            settings TEXT DEFAULT '{}',
            enabled INTEGER DEFAULT 1,
            UNIQUE(user_id, tool_name)
        )
    """)

    # Seed admin user if not exists
    cursor.execute("SELECT id FROM users WHERE email = ?", (ADMIN_EMAIL,))
    if not cursor.fetchone():
        cursor.execute(
            "INSERT INTO users (username, email, password_hash, role, full_name) VALUES (?, ?, ?, ?, ?)",
            (ADMIN_EMAIL, ADMIN_EMAIL, ADMIN_PASSWORD_HASH, "admin", "Aman Pareek")
        )

    conn.commit()
    conn.close()


def authenticate(email: str, password: str) -> Optional[dict]:
    """Authenticate user. Returns user dict or None."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, email, role, password_hash FROM users WHERE email = ?",
        (email.lower().strip(),)
    )
    row = cursor.fetchone()
    if not row:
        conn.close()
        return None

    # Handle corrupted data where id might be None
    user_id = row[0]
    if not user_id:
        # Try to find by email and recreate
        cursor.execute(
            "UPDATE users SET id = ? WHERE id IS NULL AND email = ?",
            (str(hash(email.lower())), email.lower().strip())
        )
        user_id = str(hash(email.lower()))
    
    user_email = row[1]
    role = row[2]
    db_password_hash = row[3]

    # Verify password hash
    entered_hash = _hash_pw(password)
    if db_password_hash != entered_hash:
        conn.close()
        return None

    # Update last login
    cursor.execute(
        "UPDATE users SET last_login = ? WHERE id = ?",
        (datetime.now(timezone.utc).isoformat(), user_id)
    )
    conn.commit()
    conn.close()

    return {"id": user_id, "email": user_email, "role": role}


def register_user(email: str, password: str, full_name: str = "") -> dict:
    """Register a new user. Returns user dict."""
    email = email.lower().strip()

    # Cannot register as admin
    if email == ADMIN_EMAIL:
        raise ValueError("Cannot register with admin email")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Check if exists
    cursor.execute("SELECT id FROM users WHERE email = ?", (email,))
    if cursor.fetchone():
        conn.close()
        raise ValueError("Email already registered")

    cursor.execute(
        "INSERT INTO users (username, email, password_hash, role, full_name) VALUES (?, ?, ?, ?, ?)",
        (email, email, _hash_pw(password), "user", full_name)
    )
    user_id = cursor.lastrowid
    conn.commit()
    conn.close()

    return {"id": user_id, "email": email, "role": "user", "full_name": full_name}


def create_session(user: dict) -> str:
    """Create a signed session token for the user."""
    exp = int(time.time()) + SESSION_EXPIRY_SECONDS
    payload = {
        "uid": user["id"],
        "email": user["email"],
        "role": user["role"],
        "exp": exp,
        "iat": int(time.time())
    }
    token = _sign_token(payload)

    # Store in DB for revocation capability
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    expires_at = datetime.fromtimestamp(exp, tz=timezone.utc).isoformat()
    cursor.execute(
        "INSERT INTO user_sessions (user_id, token, expires_at) VALUES (?, ?, ?)",
        (user["id"], token, expires_at)
    )
    conn.commit()
    conn.close()

    return token


def get_user_from_token(token: str) -> Optional[dict]:
    """Get user from session token."""
    payload = _verify_token(token)
    if not payload:
        return None
    return {
        "id": payload["uid"],
        "email": payload["email"],
        "role": payload["role"],
        "full_name": ""  # Will be fetched from DB if needed
    }


def is_admin(user: Optional[dict]) -> bool:
    """Check if user is admin."""
    return user is not None and user.get("email") == ADMIN_EMAIL


def get_user_profile(user_id: int) -> Optional[dict]:
    """Get full user profile."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, email, role, full_name, created_at, last_login FROM users WHERE id = ?",
        (user_id,)
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return {
        "id": row[0],
        "email": row[1],
        "role": row[2],
        "full_name": row[3],
        "created_at": row[4],
        "last_login": row[5]
    }


def update_user_profile(user_id: int, full_name: str = None):
    """Update user profile fields."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    if full_name is not None:
        cursor.execute("UPDATE users SET full_name = ? WHERE id = ?", (full_name, user_id))
    conn.commit()
    conn.close()


def change_password(user_id: int, old_password: str, new_password: str) -> bool:
    """Change user password. Returns True on success."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,))
    row = cursor.fetchone()
    if not row or row[0] != _hash_pw(old_password):
        conn.close()
        return False
    cursor.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (_hash_pw(new_password), user_id)
    )
    conn.commit()
    conn.close()
    return True


def get_all_users() -> list:
    """Get all users (admin only)."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, email, role, full_name, created_at, last_login FROM users ORDER BY created_at DESC"
    )
    rows = cursor.fetchall()
    conn.close()
    return [
        {"id": r[0], "email": r[1], "role": r[2], "full_name": r[3],
         "created_at": r[4], "last_login": r[5]}
        for r in rows
    ]


def delete_user(user_id: int) -> bool:
    """Delete a user (admin only). Cannot delete admin."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT email FROM users WHERE id = ?", (user_id,))
    row = cursor.fetchone()
    if not row or row[0] == ADMIN_EMAIL:
        conn.close()
        return False
    cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()
    return True


# --- Resume Management ---

def get_resumes(user_id: int) -> list:
    """Get all resumes for a user."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, title, content, is_primary, updated_at FROM resumes WHERE user_id = ? ORDER BY is_primary DESC, updated_at DESC",
        (user_id,)
    )
    rows = cursor.fetchall()
    conn.close()
    return [
        {"id": r[0], "title": r[1], "content": r[2], "is_primary": bool(r[3]), "updated_at": r[4]}
        for r in rows
    ]


def get_resume(user_id: int, resume_id: int = None) -> Optional[dict]:
    """Get a specific resume or the primary one."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    if resume_id:
        cursor.execute(
            "SELECT id, title, content, is_primary, updated_at FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user_id)
        )
    else:
        cursor.execute(
            "SELECT id, title, content, is_primary, updated_at FROM resumes WHERE user_id = ? ORDER BY is_primary DESC LIMIT 1",
            (user_id,)
        )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return {"id": row[0], "title": row[1], "content": row[2], "is_primary": bool(row[3]), "updated_at": row[4]}


def save_resume(user_id: int, content: str, title: str = "My Resume", resume_id: int = None) -> dict:
    """Save or update a resume."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    if resume_id:
        cursor.execute(
            "UPDATE resumes SET content = ?, title = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (content, title, datetime.now(timezone.utc).isoformat(), resume_id, user_id)
        )
        rid = resume_id
    else:
        cursor.execute(
            "INSERT INTO resumes (user_id, title, content, updated_at) VALUES (?, ?, ?, ?)",
            (user_id, title, content, datetime.now(timezone.utc).isoformat())
        )
        rid = cursor.lastrowid
    conn.commit()
    conn.close()
    return {"id": rid, "title": title, "content": content}


def set_primary_resume(user_id: int, resume_id: int):
    """Set a resume as primary."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE resumes SET is_primary = 0 WHERE user_id = ?", (user_id,))
    cursor.execute("UPDATE resumes SET is_primary = 1 WHERE id = ? AND user_id = ?", (resume_id, user_id))
    conn.commit()
    conn.close()


def delete_resume(user_id: int, resume_id: int) -> bool:
    """Delete a resume."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id))
    deleted = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return deleted


# --- Tools Management ---

def get_user_tools(user_id: int) -> list:
    """Get enabled tools for a user."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT tool_name, settings, enabled FROM user_tools WHERE user_id = ?",
        (user_id,)
    )
    rows = cursor.fetchall()
    conn.close()
    return [{"tool_name": r[0], "settings": json.loads(r[1]), "enabled": bool(r[2])} for r in rows]


def toggle_tool(user_id: int, tool_name: str, enabled: bool):
    """Enable/disable a tool for a user."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR REPLACE INTO user_tools (user_id, tool_name, enabled) VALUES (?, ?, ?)",
        (user_id, tool_name, 1 if enabled else 0)
    )
    conn.commit()
    conn.close()