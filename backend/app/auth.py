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

# Use get_db_path() to determine DB location
SECRET_KEY = os.environ.get("SECRET_KEY", "aman-job-agent-secret-key-2024-fixed-do-not-change")
SESSION_EXPIRY_SECONDS = 7 * 24 * 3600  # 7 days

ADMIN_EMAIL = "amanmanu23@gmail.com"
ADMIN_PASSWORD_HASH = hashlib.sha256("Aman@23pareek".encode()).hexdigest()

def get_db_path():
    """Return cloud DB path if available, else local."""
    if os.path.exists("/var/data/jobs_cloud.db"):
        return "/var/data/jobs_cloud.db"
    return os.environ.get("JOBS_DB", "data/jobs.db")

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
    
    # Create users table with email (fixing schema)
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
    
    # Create resumes table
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
    
    # Create user_sessions table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP NOT NULL
        )
    """)
    
    # Create user_tools table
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
            "INSERT INTO users (email, password_hash, role, full_name) VALUES (?, ?, ?, ?)",
            (ADMIN_EMAIL, ADMIN_PASSWORD_HASH, "admin", "Aman Pareek")
        )
    
    conn.commit()
    conn.close()

def authenticate(email: str, password: str) -> Optional[dict]:
    """Authenticate user. Returns user dict or None."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, email, role, password_hash FROM users WHERE email = ?",
        (email.lower().strip(),)
    )
    row = cursor.fetchone()
    if not row:
        conn.close()
        return None

    user_id = row[0]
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

    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # Check if exists
    cursor.execute("SELECT id FROM users WHERE email = ?", (email,))
    if cursor.fetchone():
        conn.close()
        raise ValueError("Email already registered")

    cursor.execute(
        "INSERT INTO users (email, password_hash, role, full_name) VALUES (?, ?, ?, ?)",
        (email, _hash_pw(password), "user", full_name)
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
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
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
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT email, full_name FROM users WHERE id = ?",
        (user_id,)
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return {"email": row[0], "full_name": row[1]}

def update_user_profile(user_id: int, full_name: Optional[str] = None) -> None:
    """Update current user's profile."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    if full_name is not None:
        cursor.execute(
            "UPDATE users SET full_name = ? WHERE id = ?",
            (full_name, user_id)
        )
    conn.commit()
    conn.close()

def change_password(user_id: int, old_password: str, new_password: str) -> bool:
    """Change password."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    # Verify old password
    cursor.execute(
        "SELECT password_hash FROM users WHERE id = ?",
        (user_id,)
    )
    row = cursor.fetchone()
    if not row:
        conn.close()
        return False
    if _hash_pw(old_password) != row[0]:
        conn.close()
        return False
    # Update password
    cursor.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (_hash_pw(new_password), user_id)
    )
    conn.commit()
    conn.close()
    return True

def get_all_users() -> list:
    """Get all users."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT id, email, role, full_name FROM users")
    rows = cursor.fetchall()
    conn.close()
    return [{"id": r[0], "email": r[1], "role": r[2], "full_name": r[3]} for r in rows]

def delete_user(user_id: int) -> None:
    """Delete a user."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()

def get_resumes(user_id: int) -> list:
    """List all resumes for current user."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, title, content, is_primary, updated_at FROM resumes WHERE user_id = ?",
        (user_id,)
    )
    rows = cursor.fetchall()
    conn.close()
    return [{"id": r[0], "title": r[1], "content": r[2], "is_primary": r[3], "updated_at": r[4]} for r in rows]

def get_resume(user_id: int, resume_id: int) -> Optional[dict]:
    """Get a specific resume."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, title, content, is_primary, updated_at FROM resumes WHERE user_id = ? AND id = ?",
        (user_id, resume_id)
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return {"id": row[0], "title": row[1], "content": row[2], "is_primary": row[3], "updated_at": row[4]}

def save_resume(user_id: int, content: str, title: str = "My Resume", resume_id: Optional[int] = None) -> int:
    """Save a resume."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    if resume_id is None:
        cursor.execute(
            "INSERT INTO resumes (user_id, title, content) VALUES (?, ?, ?)",
            (user_id, title, content)
        )
        resume_id = cursor.lastrowid
    else:
        cursor.execute(
            "UPDATE resumes SET title = ?, content = ?, updated_at = CURRENT_TIMESTAMP WHERE user_id = ? AND id = ?",
            (title, content, resume_id)
        )
    conn.commit()
    conn.close()
    return resume_id

def delete_resume(user_id: int, resume_id: int) -> None:
    """Delete a resume."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM resumes WHERE user_id = ? AND id = ?",
        (user_id, resume_id)
    )
    conn.commit()
    conn.close()

def get_user_tools(user_id: int) -> list:
    """Get all tools for current user."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT tool_name, settings, enabled FROM user_tools WHERE user_id = ?",
        (user_id,)
    )
    rows = cursor.fetchall()
    conn.close()
    return [{"tool_name": r[0], "settings": r[1], "enabled": r[2]} for r in rows]

def toggle_tool(user_id: int, tool_name: str, enabled: bool) -> None:
    """Toggle a tool for current user."""
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR REPLACE INTO user_tools (user_id, tool_name, settings, enabled) VALUES (?, ?, ?, ?)",
        (user_id, tool_name, '{}', int(enabled))
    )
    conn.commit()
    conn.close()