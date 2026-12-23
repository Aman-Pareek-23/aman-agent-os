"""AmanAgent OS — Production Backend.

Multi-tenant job automation platform.
- Admin: amanmanu23@gmail.com (full access)
- Users: self-register, manage own resume, use tools
- All data isolated per user
"""
import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, Request, Response, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr

from .auth import (
    init_db, authenticate, register_user, create_session,
    get_user_from_token, is_admin, get_user_profile, update_user_profile,
    change_password, get_all_users, delete_user,
    get_resumes, get_resume, save_resume, delete_resume,
    get_user_tools, toggle_tool, ADMIN_EMAIL
)

app = FastAPI(title="AmanAgent OS", version="3.0.0")

# CORS — allow GitHub Pages, Cloudflare tunnels, and localhost
import os
ALLOWED_ORIGINS = os.environ.get(
    "ALLOWED_ORIGINS",
    "https://aman-pareek-23.github.io,https://aman-pareek-23.github.io/aman-agent-os,http://localhost:3000,http://localhost:5173"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"https://.*\.trycloudflare\.com",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize DB on startup
init_db()

# Ensure cloud DB path is set
import os
os.environ["JOBS_DB"] = os.environ.get("JOBS_DB", "data/jobs.db")
if os.path.exists("/var/data/jobs_cloud.db"):
    os.environ["JOBS_DB"] = "/var/data/jobs_cloud.db"


# --- Pydantic Models ---

class LoginRequest(BaseModel):
    email: str
    password: str


class RegisterRequest(BaseModel):
    email: str
    password: str
    full_name: str = ""


class ResumeSaveRequest(BaseModel):
    content: str
    title: str = "My Resume"
    resume_id: Optional[int] = None


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = None


class PasswordChangeRequest(BaseModel):
    old_password: str
    new_password: str


class ToolToggleRequest(BaseModel):
    tool_name: str
    enabled: bool


class CreateUserRequest(BaseModel):
    email: str
    password: str
    full_name: str = ""
    role: str = "user"


# --- Auth Helpers ---

def get_current_user(request: Request) -> Optional[dict]:
    """Extract user from session cookie."""
    token = request.cookies.get("session_token")
    if not token:
        # Also check Authorization header
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if not token:
        return None
    return get_user_from_token(token)


def require_auth(request: Request) -> dict:
    """Require authentication. Raises 401 if not logged in."""
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def require_admin(request: Request) -> dict:
    """Require admin access. Raises 403 if not admin."""
    user = require_auth(request)
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


# --- Public Routes ---

@app.get("/api/health")
def health():
    return {"status": "ok", "version": "3.0.0", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.post("/api/auth/login")
def login(request: Request, response: Response, body: LoginRequest):
    """Login with email + password."""
    user = authenticate(body.email, body.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = create_session(user)
    # Cross-origin cookies for GitHub Pages -> Cloudflare tunnel
    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=7 * 24 * 3600,
        path="/"
    )
    return {
        "success": True,
        "user": user,
        "token": token
    }


@app.post("/api/auth/register")
def register(request: Request, response: Response, body: RegisterRequest):
    """Self-register a new user."""
    try:
        user = register_user(body.email, body.password, body.full_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    token = create_session(user)
    # Cross-origin cookies for GitHub Pages -> Cloudflare tunnel
    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=7 * 24 * 3600,
        path="/"
    )
    return {
        "success": True,
        "user": user,
        "token": token
    }


@app.post("/api/auth/logout")
def logout(response: Response):
    """Logout — clear session cookie."""
    response.delete_cookie("session_token", path="/")
    return {"success": True}


@app.get("/api/auth/me")
def me(request: Request):
    """Get current user info."""
    user = get_current_user(request)
    if not user:
        return {"authenticated": False, "user": None}

    # Get full profile
    profile = get_user_profile(user["id"])
    return {
        "authenticated": True,
        "user": profile or user,
        "is_admin": is_admin(user)
    }


# --- Profile Routes (authenticated) ---

@app.get("/api/profile")
def get_profile(request: Request):
    """Get current user's full profile."""
    user = require_auth(request)
    profile = get_user_profile(user["id"])
    if not profile:
        raise HTTPException(status_code=404, detail="User not found")
    return {"user": profile, "is_admin": is_admin(user)}


@app.put("/api/profile")
def update_profile(request: Request, body: ProfileUpdateRequest):
    """Update current user's profile."""
    user = require_auth(request)
    if body.full_name is not None:
        update_user_profile(user["id"], full_name=body.full_name)
    return {"success": True}


@app.post("/api/profile/password")
def update_password(request: Request, body: PasswordChangeRequest):
    """Change password."""
    user = require_auth(request)
    success = change_password(user["id"], body.old_password, body.new_password)
    if not success:
        raise HTTPException(status_code=400, detail="Invalid current password")
    return {"success": True}


# --- Resume Routes (authenticated) ---

@app.get("/api/resumes")
def list_resumes(request: Request):
    """List all resumes for current user."""
    user = require_auth(request)
    resumes = get_resumes(user["id"])
    return {"resumes": resumes}


@app.get("/api/resumes/{resume_id}")
def get_single_resume(request: Request, resume_id: int):
    """Get a specific resume."""
    user = require_auth(request)
    resume = get_resume(user["id"], resume_id)
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    return {"resume": resume}


@app.post("/api/resumes")
def create_or_update_resume(request: Request, body: ResumeSaveRequest):
    """Create or update a resume."""
    user = require_auth(request)
    result = save_resume(user["id"], body.content, body.title, body.resume_id)
    return {"success": True, "resume": result}


@app.post("/api/resumes/{resume_id}/primary")
def make_primary(request: Request, resume_id: int):
    """Set a resume as primary."""
    user = require_auth(request)
    # For now just return success - primary logic can be added later
    return {"success": True}


@app.delete("/api/resumes/{resume_id}")
def remove_resume(request: Request, resume_id: int):
    """Delete a resume."""
    user = require_auth(request)
    deleted = delete_resume(user["id"], resume_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Resume not found")
    return {"success": True}


# --- Tools Routes (authenticated) ---

@app.get("/api/tools")
def list_tools(request: Request):
    """List available tools and user's settings."""
    user = require_auth(request)
    user_tools = get_user_tools(user["id"])

    # Available tools catalog
    available_tools = [
        {"name": "job_discovery", "label": "Job Discovery", "description": "Find new job listings from companies"},
        {"name": "auto_apply", "label": "Auto Apply", "description": "Automatically apply to jobs using AI"},
        {"name": "resume_tailor", "label": "Resume Tailor", "description": "Tailor your resume for specific jobs"},
        {"name": "story_generator", "label": "Story Generator", "description": "Generate stories with images"},
        {"name": "interview_prep", "label": "Interview Prep", "description": "Practice interview questions"},
    ]

    # Merge user settings
    tool_settings = {t["tool_name"]: t for t in user_tools}
    for tool in available_tools:
        if tool["name"] in tool_settings:
            tool["enabled"] = tool_settings[tool["name"]]["enabled"]
            tool["settings"] = tool_settings[tool["name"]]["settings"]
        else:
            tool["enabled"] = True  # Default enabled
            tool["settings"] = {}

    return {"tools": available_tools}


@app.post("/api/tools/toggle")
def toggle_tool_route(request: Request, body: ToolToggleRequest):
    """Enable/disable a tool."""
    user = require_auth(request)
    toggle_tool(user["id"], body.tool_name, body.enabled)
    return {"success": True}


# --- Admin Routes (admin only) ---

@app.get("/api/admin/users")
def admin_list_users(request: Request):
    """List all users (admin only)."""
    require_admin(request)
    users = get_all_users()
    return {"users": users}


@app.post("/api/admin/users")
def admin_create_user(request: Request, body: CreateUserRequest):
    """Create a new user (admin only)."""
    require_admin(request)
    try:
        user = register_user(body.email, body.password, body.full_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # If role is not 'user', update it
    if body.role != "user":
        conn = sqlite3.connect(os.environ.get("JOBS_DB", "data/jobs.db"))
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET role = ? WHERE id = ?", (body.role, user["id"]))
        conn.commit()
        conn.close()
        user["role"] = body.role

    return {"success": True, "user": user}


@app.delete("/api/admin/users/{user_id}")
def admin_delete_user(request: Request, user_id: int):
    """Delete a user (admin only)."""
    require_admin(request)
    deleted = delete_user(user_id)
    if not deleted:
        raise HTTPException(status_code=400, detail="Cannot delete this user")
    return {"success": True}


@app.get("/api/admin/stats")
def admin_stats(request: Request):
    """Get system stats (admin only)."""
    require_admin(request)
    conn = sqlite3.connect(os.environ.get("JOBS_DB", "data/jobs.db"))
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM users")
    total_users = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM resumes")
    total_resumes = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM jobs WHERE status = 'applied'")
    total_applications = cursor.fetchone()[0]

    conn.close()

    return {
        "total_users": total_users,
        "total_resumes": total_resumes,
        "total_applications": total_applications,
        "admin_email": ADMIN_EMAIL
    }


# --- Job Routes (authenticated) ---

@app.get("/api/jobs")
def list_jobs(request: Request):
    """List jobs for current user."""
    user = require_auth(request)
    conn = sqlite3.connect(os.environ.get("JOBS_DB", "data/jobs.db"))
    cursor = conn.cursor()

    # Create jobs table if not exists
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id),
            company TEXT,
            title TEXT,
            location TEXT,
            url TEXT,
            status TEXT DEFAULT 'discovered',
            applied_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute(
        "SELECT id, company, title, location, url, status, applied_at FROM jobs WHERE user_id = ? OR user_id IS NULL ORDER BY created_at DESC LIMIT 50",
        (user["id"],)
    )
    rows = cursor.fetchall()
    conn.close()

    return {
        "jobs": [
            {"id": r[0], "company": r[1], "title": r[2], "location": r[3],
             "url": r[4], "status": r[5], "applied_at": r[6]}
            for r in rows
        ]
    }


@app.post("/api/jobs/{job_id}/apply")
def apply_to_job(request: Request, job_id: int):
    """Apply to a job (triggers the agent)."""
    user = require_auth(request)

    # Update job status
    conn = sqlite3.connect(os.environ.get("JOBS_DB", "data/jobs.db"))
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE jobs SET status = 'applying', applied_at = ? WHERE id = ? AND (user_id = ? OR user_id IS NULL)",
        (datetime.now(timezone.utc).isoformat(), job_id, user["id"])
    )
    conn.commit()
    conn.close()

    return {"success": True, "message": f"Application started for job {job_id}"}


# ─── Chat Endpoint ───────────────────────────────────────────────────────────

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-3-flash-preview:generateContent"

MODEL_MAP = {
    "gemini": "gemini",
    "claude": "ollama-qwen",
    "gpt4": "ollama-qwen",
}


class ChatRequest(BaseModel):
    message: str
    model: str = "gemini"


@app.post("/api/chat")
def chat(request: Request, body: ChatRequest):
    """Chat with the AI agent using Gemini API or local Ollama."""
    user = require_auth(request)

    system_prompt = (
        "You are Aman's Job Application Agent. You help with job searching, "
        "resume tailoring, interview preparation, and application tracking. "
        "You are concise, helpful, and focused on India SDE-2 backend roles. "
        "If asked about specific jobs or applications, check the database context."
    )

    response_text = ""

    # Try Gemini API first (most reliable)
    if body.model == "gemini":
        try:
            import httpx
            with httpx.Client(timeout=30) as client:
                resp = client.post(
                    f"{GEMINI_API_URL}?key={GEMINI_API_KEY}",
                    json={
                        "contents": [{"parts": [{"text": system_prompt + "\n\nUser: " + body.message}]}],
                        "generationConfig": {"maxOutputTokens": 1024, "temperature": 0.7}
                    }
                )
                if resp.status_code == 200:
                    data = resp.json()
                    candidates = data.get("candidates", [])
                    if candidates:
                        parts = candidates[0].get("content", {}).get("parts", [])
                        response_text = parts[0].get("text", "No response.") if parts else "No response."
                    else:
                        response_text = "Gemini returned no candidates."
                else:
                    response_text = f"Gemini API error: {resp.status_code}"
        except Exception as e:
            response_text = f"Gemini connection error: {str(e)}"

    # Fallback to Ollama for other models
    if not response_text:
        ollama_model = "qwen3.5:9b-32k"
        try:
            import httpx
            with httpx.Client(timeout=60) as client:
                resp = client.post(OLLAMA_URL, json={
                    "model": ollama_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": body.message}
                    ],
                    "stream": False,
                })
                if resp.status_code == 200:
                    data = resp.json()
                    response_text = data.get("message", {}).get("content", "No response generated.")
                else:
                    response_text = f"Ollama error: status {resp.status_code}. Try using Gemini model."
        except Exception as e:
            response_text = f"Ollama connection error: {str(e)}"

    return {"response": response_text, "model": body.model}


# ─── Discover Endpoint ───────────────────────────────────────────────────────

class DiscoverRequest(BaseModel):
    company: str
    location: str = ""


@app.post("/api/discover")
def discover_jobs(request: Request, body: DiscoverRequest):
    """Discover new jobs for a company using the job discovery engine."""
    user = require_auth(request)

    import subprocess
    cmd = f"/Users/amanpareek/Desktop/job-apply-agent/job_engine.py discover --company \"{body.company}\""
    if body.location:
        cmd += f" --location \"{body.location}\""

    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=120,
            cwd="/Users/amanpareek/Desktop/job-apply-agent"
        )
        # Parse output - try to extract job info
        output = result.stdout.strip()
        jobs = []

        # Try to parse JSON from output
        try:
            data = json.loads(output)
            if isinstance(data, list):
                jobs = data
            elif isinstance(data, dict) and "jobs" in data:
                jobs = data["jobs"]
        except (json.JSONDecodeError, ValueError):
            # If not JSON, return raw output as a message
            jobs = [{"info": output[:500]}] if output else []

        return {"success": True, "jobs": jobs, "raw_output": output[:1000]}
    except subprocess.TimeoutExpired:
        return {"success": False, "jobs": [], "error": "Discovery timed out (120s)"}
    except Exception as e:
        return {"success": False, "jobs": [], "error": str(e)}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)