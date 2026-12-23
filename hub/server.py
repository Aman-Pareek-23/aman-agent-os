#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
AmanAgent OS Unified Server (:8787)
- Universal Hub (/) + Isolated Agent Dashboards (/agent/jobs, /agent/video, /agent/appdev, /agent/social)
- Strict Zero-Context-Sharing Orchestrator (/api/agent/<id>/prompt)
- 100% Backwards-Compatible Job Apply APIs (/api/data, /api/apply, /api/autopilot, /api/discover, /api/mark, /api/prompt, /api/task, /api/stop)
- Inline HTML5 Media Streaming (/media/video/<file>, /media/audio/<file>)
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import signal
import sqlite3
import subprocess
import sys
import threading
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

HUB_DIR = Path(__file__).resolve().parent
LOCAL_AGENT_ROOT = HUB_DIR.parent
JOB_AGENT_ROOT = Path("/Users/amanpareek/Desktop/job-apply-agent")
VENV_PY = LOCAL_AGENT_ROOT / ".venv" / "bin" / "python"
JOB_ENGINE = JOB_AGENT_ROOT / "job_engine.py"
JOBS_DB = JOB_AGENT_ROOT / "data" / "jobs.db"
ORCHESTRATOR = HUB_DIR / "orchestrator.py"
VIDEO_PIPELINE = LOCAL_AGENT_ROOT / "agents" / "video" / "pipeline.py"
STORY_STUDIO = LOCAL_AGENT_ROOT / "agents" / "video" / "story_studio.py"
WAN_VIDEO = LOCAL_AGENT_ROOT / "agents" / "video" / "wan_video.py"
SOCIAL_PUBLISHER = LOCAL_AGENT_ROOT / "agents" / "social" / "publisher.py"
IMAGING_STUDIO = LOCAL_AGENT_ROOT / "agents" / "imaging" / "studio.py"

for p in (str(HUB_DIR), str(JOB_AGENT_ROOT), str(LOCAL_AGENT_ROOT / "agents" / "video"), str(LOCAL_AGENT_ROOT / "agents" / "appdev"), str(LOCAL_AGENT_ROOT / "agents" / "social"), str(LOCAL_AGENT_ROOT / "agents" / "imaging")):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    import dashboard as jobs_dashboard  # noqa: E402
except Exception as _j_exc:
    print(f"[WARN] job-apply-agent/dashboard.py failed to import ({_j_exc}); using safe fallback.", flush=True)
    class _FallbackJobsDashboard:
        @staticmethod
        def load_stats(db_path: Path) -> dict[str, Any]:
            return {"total": 0, "applied": 0, "ready_zero_login": 0, "recent_applied": []}
        @staticmethod
        def render_html(stats: Any, live_mode: bool = True) -> str:
            return f"<html><body style='background:#070c18;color:#fca5a5;padding:24px;font-family:sans-serif;'><h2>Jobs Dashboard Import Error</h2><pre>{_j_exc}</pre><p>Open <a href='/chat?agent=system' style='color:#60a5fa;'>/chat?agent=system</a> to auto-heal.</p></body></html>"
    jobs_dashboard = _FallbackJobsDashboard()  # type: ignore[assignment]
import registry  # noqa: E402
import ui  # noqa: E402
import pipeline as video_pipeline  # noqa: E402
import adapter as appdev_adapter  # noqa: E402
import publisher as social_publisher  # noqa: E402
import studio as imaging_studio  # noqa: E402
import specialists  # noqa: E402
import sessions  # noqa: E402
import remote_tunnel  # noqa: E402
import auth  # noqa: E402
import wan_video  # noqa: E402

auth.ensure_admin_seeded()


class HubRunner:
    """Single active task runner with live streaming stdout/stderr for all agents."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._stop_requested = False
        self.running = False
        self.label = ""
        self.agent_id = ""
        self.active_job_id: int | None = None
        self.exit_code: int | None = None
        self.started_at: str | None = None
        self.logs: deque[str] = deque(maxlen=500)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self.running,
                "label": self.label,
                "agent_id": self.agent_id,
                "active_job_id": self.active_job_id,
                "exit_code": self.exit_code,
                "started_at": self.started_at,
                "logs": list(self.logs),
            }

    def start(
        self,
        label: str,
        commands: list[tuple[int | None, list[str], Path]],
        agent_id: str = "hub",
        on_done: Any = None,
    ) -> tuple[bool, str]:
        with self._lock:
            if self.running:
                return False, f"Already running: {self.label}. Click Stop first."
            self.running = True
            self._stop_requested = False
            self.label = label
            self.agent_id = agent_id
            self.active_job_id = commands[0][0] if commands else None
            self.exit_code = None
            self.started_at = datetime.now().strftime("%H:%M:%S")
            self.logs.clear()
            self.logs.append(f"[{self.started_at}] [{agent_id.upper()}] Starting: {label}")

        threading.Thread(target=self._worker, args=(commands, on_done), daemon=True).start()
        return True, "Started"

    def _worker(self, commands: list[tuple[int | None, list[str], Path]], on_done: Any) -> None:
        last_rc = 0
        try:
            for job_id, full_cmd, cwd in commands:
                with self._lock:
                    if self._stop_requested:
                        self.logs.append("[STOPPED] Cancelled by user.")
                        last_rc = 130
                        break
                    self.active_job_id = job_id
                    self.logs.append(f"$ {' '.join(full_cmd[:4])}{' ...' if len(full_cmd) > 4 else ''}")
                proc = subprocess.Popen(
                    full_cmd,
                    cwd=str(cwd),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    start_new_session=True,
                )
                with self._lock:
                    self._proc = proc
                assert proc.stdout is not None
                for line in proc.stdout:
                    clean = line.rstrip("\r\n")
                    if clean:
                        with self._lock:
                            self.logs.append(clean)
                last_rc = proc.wait()
                with self._lock:
                    self._proc = None
                    self.logs.append(f"[exit {last_rc}]")
        except Exception as exc:
            last_rc = 1
            with self._lock:
                self.logs.append(f"[ERROR] {exc}")
        finally:
            if on_done:
                try:
                    on_done(last_rc)
                except Exception:
                    pass
            with self._lock:
                self._proc = None
                self.running = False
                self.active_job_id = None
                self.exit_code = last_rc

    def stop(self) -> bool:
        with self._lock:
            self._stop_requested = True
            proc = self._proc
        if proc and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except Exception:
                proc.terminate()
            return True
        return False


def make_handler(runner: HubRunner):
    py = str(VENV_PY) if VENV_PY.is_file() else sys.executable

    class AmanOSHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _add_cors_headers(self) -> None:
            origin = self.headers.get("Origin", "")
            self.send_header("Access-Control-Allow-Origin", origin if origin else "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Aman-Pin, Authorization")
            if origin:
                self.send_header("Access-Control-Allow-Credentials", "true")
                self.send_header("Vary", "Origin")

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self._add_cors_headers()
            self.send_header("Access-Control-Max-Age", "86400")
            self.end_headers()

        def _send_bytes(self, raw: bytes, ctype: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self._add_cors_headers()
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, html_str: str) -> None:
            self._send_bytes(html_str.encode("utf-8"), "text/html; charset=utf-8")

        def _send_json(self, data: Any, status: int = 200) -> None:
            self._send_bytes(json.dumps(data).encode("utf-8"), "application/json; charset=utf-8", status=status)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            try:
                val = json.loads(self.rfile.read(length).decode("utf-8", errors="replace"))
                return val if isinstance(val, dict) else {}
            except json.JSONDecodeError:
                return {}

        def _serve_media(self, base_dir: Path, filename: str) -> None:
            safe_name = Path(unquote(filename)).name
            fpath = (base_dir / safe_name).resolve()
            if not fpath.is_file() or base_dir.resolve() not in fpath.parents:
                self._send_json({"error": "File not found"}, status=404)
                return
            ctype = mimetypes.guess_type(str(fpath))[0] or "application/octet-stream"
            size = fpath.stat().st_size
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                spec = rng[6:].split(",")[0].strip()
                start_s, _, end_s = spec.partition("-")
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else size - 1
                end = min(end, size - 1)
                length = max(0, end - start + 1)
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(length))
                self._add_cors_headers()
                self.end_headers()
                with open(fpath, "rb") as f:
                    f.seek(start)
                    self.wfile.write(f.read(length))
            else:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(size))
                self._add_cors_headers()
                self.end_headers()
                self.wfile.write(fpath.read_bytes())

        def _is_remote_tunnel_request(self) -> bool:
            return bool(self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For"))

        def _extract_cookie(self, name: str) -> str:
            raw = self.headers.get("Cookie", "")
            for part in raw.split(";"):
                k, _, v = part.strip().partition("=")
                if k.strip() == name:
                    return v.strip()
            return ""

        def _resolve_user(self) -> dict[str, Any] | None:
            # 1. Authorization: Bearer <token>
            ah = (self.headers.get("Authorization") or "").strip()
            if ah.lower().startswith("bearer "):
                u = auth.get_user_by_token(ah[7:].strip())
                if u:
                    return u
            # 2. Cookie aman_auth_token
            ctok = self._extract_cookie("aman_auth_token")
            if ctok:
                u = auth.get_user_by_token(ctok)
                if u:
                    return u
            # 3. Legacy 6-digit PIN header / remote session cookie (used by Slack screenshot bot & CLI)
            hdr_pin = (self.headers.get("X-Aman-Pin") or "").strip()
            if hdr_pin and remote_tunnel.verify_pin(hdr_pin):
                return auth.get_admin_user()
            qs_pin = (parse_qs(urlparse(self.path).query).get("pin") or [""])[0].strip()
            if qs_pin and remote_tunnel.verify_pin(qs_pin):
                return auth.get_admin_user()
            if remote_tunnel.verify_cookie(self.headers.get("Cookie", "")):
                return auth.get_admin_user()
            # 4. Local physical Mac loopback convenience (unless user explicitly clicked Sign Out)
            if not self._is_remote_tunnel_request() and self._extract_cookie("aman_logged_out") != "1":
                return auth.get_admin_user()
            return None

        def _require_user(self, is_api: bool = False, feature: str = "", admin_only: bool = False) -> dict[str, Any] | None:
            u = self._resolve_user()
            if not u:
                if is_api:
                    self._send_json({"error": "Authentication required. Please sign in."}, status=401)
                else:
                    self._send_html(ui.render_remote_login_page())
                return None
            if admin_only and not u.get("is_admin"):
                if is_api:
                    self._send_json({"error": "Admin access required (amanmanu23@gmail.com only)."}, status=403)
                else:
                    self._send_html(ui.render_forbidden_page(u, "Admin Portal"))
                return None
            if feature and not auth.has_tool_permission(u, feature):
                if is_api:
                    self._send_json({"error": f"Feature '{feature}' is not enabled for {u['email']}. Ask Admin ({auth.ADMIN_EMAIL}) to grant access."}, status=403)
                else:
                    self._send_html(ui.render_forbidden_page(u, feature.upper()))
                return None
            return u

        def _default_landing_for_user(self, u: dict[str, Any]) -> str:
            if u.get("is_admin"):
                return "/chat"
            perms = u.get("permissions") or []
            route_map = [
                ("chat", "/chat"),
                ("jobs", "/agent/jobs"),
                ("video", "/agent/video"),
                ("imaging", "/agent/imaging"),
                ("social", "/agent/social"),
                ("appdev", "/agent/appdev"),
            ]
            for key, rt in route_map:
                if key in perms:
                    return rt
            return "/profile"

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return

            if path in ("/api/ping", "/api/public-info"):
                import orchestrator as _orch
                p_st = _orch.get_provider_status()
                sp_st = specialists.get_specialists_status()
                payload = {
                    "ok": True,
                    "service": "aman-agent-os",
                    "ts": datetime.now().isoformat(timespec="seconds"),
                    "active_provider": p_st.get("active_provider", "local"),
                    "providers": {k: {"ready": v.get("ready"), "note": v.get("note")} for k, v in (p_st.get("providers") or {}).items()},
                    "specialists": {k: v.get("active_model") for k, v in (sp_st.get("specialists") or {}).items()},
                    "wan22": wan_video.get_wan_status(),
                }
                self._send_json(payload)
                return

            if path == "/manifest.json":
                self._send_json({
                    "name": "AmanAgent OS — Multi-Agent Hub",
                    "short_name": "AmanAgent",
                    "start_url": "/chat",
                    "display": "standalone",
                    "background_color": "#070c18",
                    "theme_color": "#070c18",
                })
                return

            if path == "/auth/login":
                self._send_html(ui.render_remote_login_page())
                return

            if path == "/auth/logout":
                ctok = self._extract_cookie("aman_auth_token")
                if ctok:
                    auth.revoke_session(ctok)
                cookie_flags = "SameSite=None; Secure; Partitioned" if self._is_remote_tunnel_request() else "SameSite=Lax"
                self.send_response(302)
                self._add_cors_headers()
                self.send_header("Set-Cookie", f"aman_auth_token=; Path=/; Max-Age=0; HttpOnly; {cookie_flags}")
                self.send_header("Set-Cookie", "aman_logged_out=1; Path=/; Max-Age=2592000; SameSite=Lax")
                self.send_header("Location", "/auth/login")
                self.end_headers()
                return

            if path == "/auth/token-jump":
                tok_q = (qs.get("token") or [""])[0].strip()
                u = auth.get_user_by_token(tok_q)
                if u:
                    nxt = (qs.get("next") or [""])[0].strip()
                    if not nxt or not nxt.startswith("/"):
                        nxt = self._default_landing_for_user(u)
                    cookie_flags = "SameSite=None; Secure; Partitioned" if self._is_remote_tunnel_request() else "SameSite=Lax"
                    self.send_response(302)
                    self._add_cors_headers()
                    self.send_header("Set-Cookie", f"aman_auth_token={tok_q}; Path=/; Max-Age=2592000; HttpOnly; {cookie_flags}")
                    self.send_header("Set-Cookie", "aman_logged_out=; Path=/; Max-Age=0; SameSite=Lax")
                    self.send_header("Location", nxt)
                    self.end_headers()
                else:
                    self._send_html(ui.render_remote_login_page("Session expired — please sign in again."))
                return

            if path == "/auth/jump":
                pin_q = (qs.get("pin") or [""])[0].strip()
                nxt = (qs.get("next") or ["/chat"])[0].strip()
                if not nxt.startswith("/"):
                    nxt = "/chat"
                if remote_tunnel.verify_pin(pin_q):
                    adm = auth.get_admin_user()
                    tok = auth.create_session_for_user(int(adm["id"]))
                    cookie_flags = "SameSite=None; Secure; Partitioned" if self._is_remote_tunnel_request() else "SameSite=Lax"
                    self.send_response(302)
                    self._add_cors_headers()
                    self.send_header("Set-Cookie", f"aman_auth_token={tok}; Path=/; Max-Age=2592000; HttpOnly; {cookie_flags}")
                    self.send_header("Location", nxt)
                    self.end_headers()
                else:
                    self._send_html(ui.render_remote_login_page("Invalid Session Code."))
                return

            # Map route to required feature permission
            req_feat = ""
            need_admin = False
            if path.startswith("/admin") or path.startswith("/api/admin"):
                need_admin = True
            elif path in ("/chat",) or path.startswith("/api/sessions"):
                req_feat = "chat"
            elif path in ("/agent/jobs", "/jobs", "/raw/jobs", "/api/data", "/api/proofs") or path.startswith("/agent/proof/"):
                req_feat = "jobs"
            elif path in ("/agent/video", "/video", "/api/agent/video/status") or path.startswith("/media/video/") or path.startswith("/media/audio/"):
                req_feat = "video"
            elif path in ("/agent/imaging", "/imaging", "/api/agent/imaging/status") or path.startswith("/media/imaging/"):
                req_feat = "imaging"
            elif path in ("/agent/social", "/social", "/api/agent/social/status"):
                req_feat = "social"
            elif path in ("/agent/appdev", "/appdev", "/app-dev", "/api/agent/appdev/status"):
                req_feat = "appdev"
            elif path in ("/api/bedrock/status", "/api/remote"):
                need_admin = True

            cur_user = self._require_user(is_api=path.startswith("/api/"), feature=req_feat, admin_only=need_admin)
            if not cur_user:
                return

            if path in ("/api/auth/verify", "/api/auth/me"):
                self._send_json({"ok": True, "authenticated": True, "user": cur_user})
                return

            if path == "/api/profile":
                self._send_json({"ok": True, "user": cur_user})
                return

            if path == "/api/admin/users":
                self._send_json({"ok": True, "users": auth.list_all_users(), "all_tools": list(auth.ALL_TOOLS)})
                return

            if path == "/api/proofs":
                pdir = JOB_AGENT_ROOT / "data" / "proofs"
                items = []
                if pdir.is_dir():
                    for pf in sorted(pdir.glob("*.png"), key=lambda x: x.stat().st_mtime, reverse=True)[:40]:
                        st_f = pf.stat()
                        items.append({
                            "name": pf.name,
                            "url": f"/agent/proof/{pf.name}",
                            "size_kb": round(st_f.st_size / 1024, 1),
                            "modified": datetime.fromtimestamp(st_f.st_mtime).strftime("%Y-%m-%d %H:%M"),
                        })
                self._send_json({"proofs": items})
                return

            if path == "/api/remote":
                st = remote_tunnel.get_remote_status()
                if self._is_remote_tunnel_request():
                    st["pin"] = "••••••"
                self._send_json(st)
                return

            if path == "/api/bedrock/status":
                self._send_json(sessions.probe_bedrock_key())
                return

            if path == "/api/sessions":
                aid = (qs.get("agent") or [""])[0].strip()
                self._send_json({"sessions": sessions.list_sessions(aid)})
                return

            if path == "/api/sessions/detail":
                sid = (qs.get("session_id") or [""])[0].strip()
                try:
                    self._send_json(sessions.get_session_detail(sid))
                except KeyError as exc:
                    self._send_json({"error": str(exc)}, status=404)
                return

            if path == "/api/health":
                self._send_json({"ok": True, "service": "aman-agent-os", "running": runner.running})
                return

            if path == "/api/hub":
                summary = registry.get_hub_summary()
                if not cur_user.get("is_admin"):
                    allowed = set(cur_user.get("permissions") or [])
                    summary["agents"] = [a for a in summary.get("agents", []) if a.get("id") in allowed]
                summary["current_user"] = cur_user
                self._send_json(summary)
                return

            if path == "/api/brain":
                import orchestrator as _orch
                self._send_json(_orch.get_provider_status())
                return

            if path in ("/api/task", "/api/status"):
                self._send_json(runner.snapshot())
                return

            # Backwards-compatible Job Apply data endpoint
            if path == "/api/data":
                self._send_json({"stats": jobs_dashboard.load_stats(JOBS_DB), "task": runner.snapshot()})
                return

            if path == "/api/agent/video/status":
                import story_studio as _ss
                vst = video_pipeline.get_status()
                vst["freevideo"] = _ss.is_freevideo_running()
                vst["wan22"] = wan_video.get_wan_status()
                self._send_json(vst)
                return

            if path == "/api/agent/appdev/status":
                self._send_json(appdev_adapter.get_status())
                return

            if path == "/api/agent/social/status":
                self._send_json(social_publisher.get_status())
                return

            if path == "/api/agent/imaging/status":
                self._send_json(imaging_studio.get_status())
                return

            if path == "/api/specialists":
                self._send_json(specialists.get_specialists_status())
                return

            # Media streaming for HTML5 <video>/<audio>/<img>
            if path.startswith("/media/video/"):
                self._serve_media(video_pipeline.RENDERS_DIR, path[len("/media/video/"):])
                return
            if path.startswith("/media/audio/"):
                self._serve_media(video_pipeline.AUDIO_DIR, path[len("/media/audio/"):])
                return
            if path.startswith("/media/imaging/"):
                self._serve_media(imaging_studio.OUT_DIR, path[len("/media/imaging/"):])
                return
            if path.startswith("/media/uploads/"):
                self._serve_media(auth.UPLOADS_ROOT, path[len("/media/uploads/"):])
                return
            if path == "/media/my-resume":
                con_u = auth._db()
                ru = con_u.execute("SELECT resume_path FROM users WHERE id = ?", (cur_user["id"],)).fetchone()
                con_u.close()
                if ru and ru["resume_path"] and Path(ru["resume_path"]).is_file():
                    rp = Path(ru["resume_path"])
                    self._serve_media(rp.parent, rp.name)
                else:
                    self._send_json({"error": "No resume uploaded yet"}, status=404)
                return
            if path.startswith("/agent/proof/"):
                self._serve_media(JOB_AGENT_ROOT / "data" / "proofs", path[len("/agent/proof/"):])
                return

            # HTML Dashboards (filtered by current_user permissions!)
            if path in ("/", "/index.html"):
                summary = registry.get_hub_summary()
                if not cur_user.get("is_admin"):
                    allowed = set(cur_user.get("permissions") or [])
                    summary["agents"] = [a for a in summary.get("agents", []) if a.get("id") in allowed]
                self._send_html(ui.render_hub_page(summary, current_user=cur_user))
                return
            if path == "/chat":
                init_agent = (qs.get("agent") or ["jobs"])[0].strip() or "jobs"
                if not cur_user.get("is_admin"):
                    allowed = cur_user.get("permissions") or []
                    if init_agent not in allowed:
                        init_agent = next((x for x in allowed if x in ("jobs", "video", "imaging", "social", "appdev")), "jobs")
                init_sess = (qs.get("session") or [""])[0].strip()
                self._send_html(ui.render_chat_page(initial_agent=init_agent, initial_session=init_sess, current_user=cur_user))
                return
            if path == "/profile":
                self._send_html(ui.render_profile_page(cur_user))
                return
            if path == "/admin":
                self._send_html(ui.render_admin_page(cur_user, auth.list_all_users(), list(auth.ALL_TOOLS)))
                return
            if path in ("/agent/jobs", "/jobs"):
                self._send_html(ui.render_jobs_embedded_page(current_user=cur_user))
                return
            if path == "/raw/jobs":
                self._send_html(jobs_dashboard.render_html(jobs_dashboard.load_stats(JOBS_DB), live_mode=True))
                return
            if path in ("/agent/video", "/video"):
                vst = video_pipeline.get_status()
                vst["wan22"] = wan_video.get_wan_status()
                self._send_html(ui.render_video_page(vst, current_user=cur_user))
                return
            if path in ("/agent/appdev", "/app-dev", "/appdev"):
                self._send_html(ui.render_appdev_page(appdev_adapter.get_status(), current_user=cur_user))
                return
            if path in ("/agent/social", "/social"):
                prefill_media = (qs.get("media") or [""])[0]
                prefill_title = (qs.get("title") or [""])[0]
                v_items = video_pipeline.get_status().get("items", [])
                self._send_html(ui.render_social_page(social_publisher.get_status(), v_items, prefill_media, prefill_title, current_user=cur_user))
                return
            if path in ("/agent/imaging", "/imaging"):
                self._send_html(ui.render_imaging_page(imaging_studio.get_status(), current_user=cur_user))
                return

            self._send_json({"error": "Not found"}, status=404)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path in ("/api/auth/login", "/api/auth/register"):
                body_auth = self._read_json()
                email = str(body_auth.get("email") or body_auth.get("username") or "").strip()
                pw = str(body_auth.get("password") or "")
                fname = str(body_auth.get("full_name") or "").strip()
                try:
                    if path == "/api/auth/register":
                        u, tok = auth.register_new_user(email, pw, full_name=fname)
                    else:
                        u, tok = auth.authenticate_user(email, pw)
                except PermissionError as exc:
                    self._send_json({"ok": False, "success": False, "error": str(exc), "detail": str(exc)}, status=401)
                    return
                except Exception as exc:
                    self._send_json({"ok": False, "success": False, "error": str(exc), "detail": str(exc)}, status=400)
                    return

                landing = self._default_landing_for_user(u)
                cookie_flags = "SameSite=None; Secure; Partitioned" if self._is_remote_tunnel_request() else "SameSite=Lax"
                raw_resp = json.dumps({
                    "ok": True,
                    "success": True,
                    "token": tok,
                    "user": u,
                    "landing": landing,
                    "jump_path": f"/auth/token-jump?token={tok}&next={landing}",
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw_resp)))
                self.send_header("Cache-Control", "no-store")
                self._add_cors_headers()
                self.send_header("Set-Cookie", f"aman_auth_token={tok}; Path=/; Max-Age=2592000; HttpOnly; {cookie_flags}")
                self.send_header("Set-Cookie", "aman_logged_out=; Path=/; Max-Age=0; SameSite=Lax")
                self.end_headers()
                self.wfile.write(raw_resp)
                return

            if path == "/api/auth/logout":
                ah = (self.headers.get("Authorization") or "").strip()
                if ah.lower().startswith("bearer "):
                    auth.revoke_session(ah[7:].strip())
                ctok = self._extract_cookie("aman_auth_token")
                if ctok:
                    auth.revoke_session(ctok)
                cookie_flags = "SameSite=None; Secure; Partitioned" if self._is_remote_tunnel_request() else "SameSite=Lax"
                raw_resp = json.dumps({"ok": True}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw_resp)))
                self._add_cors_headers()
                self.send_header("Set-Cookie", f"aman_auth_token=; Path=/; Max-Age=0; HttpOnly; {cookie_flags}")
                self.send_header("Set-Cookie", "aman_logged_out=1; Path=/; Max-Age=2592000; SameSite=Lax")
                self.end_headers()
                self.wfile.write(raw_resp)
                return

            if path == "/auth/login":
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else ""
                form = parse_qs(raw)
                email_f = (form.get("email") or [""])[0].strip()
                pw_f = (form.get("password") or [""])[0]
                pin = (form.get("pin") or [""])[0].strip()
                if email_f and pw_f:
                    try:
                        u, tok = auth.authenticate_user(email_f, pw_f)
                        landing = self._default_landing_for_user(u)
                        cookie_flags = "SameSite=None; Secure; Partitioned" if self._is_remote_tunnel_request() else "SameSite=Lax"
                        self.send_response(302)
                        self._add_cors_headers()
                        self.send_header("Set-Cookie", f"aman_auth_token={tok}; Path=/; Max-Age=2592000; HttpOnly; {cookie_flags}")
                        self.send_header("Set-Cookie", "aman_logged_out=; Path=/; Max-Age=0; SameSite=Lax")
                        self.send_header("Location", landing)
                        self.end_headers()
                    except Exception as exc:
                        self._send_html(ui.render_remote_login_page(str(exc)))
                    return
                if pin and remote_tunnel.verify_pin(pin):
                    adm = auth.get_admin_user()
                    tok = auth.create_session_for_user(int(adm["id"]))
                    cookie_flags = "SameSite=None; Secure; Partitioned" if self._is_remote_tunnel_request() else "SameSite=Lax"
                    self.send_response(302)
                    self._add_cors_headers()
                    self.send_header("Set-Cookie", f"aman_auth_token={tok}; Path=/; Max-Age=2592000; HttpOnly; {cookie_flags}")
                    self.send_header("Location", "/chat")
                    self.end_headers()
                else:
                    self._send_html(ui.render_remote_login_page("Invalid email or password."))
                return

            # Enforce feature & admin RBAC on POST routes
            req_feat = ""
            need_admin = False
            if path.startswith("/api/admin") or path in ("/api/bedrock/key", "/api/system/restart", "/api/brain"):
                need_admin = True
            elif path.startswith("/api/sessions"):
                req_feat = "chat"
            elif path in ("/api/apply", "/api/autopilot", "/api/discover", "/api/mark"):
                req_feat = "jobs"
            elif path.startswith("/api/agent/video/"):
                req_feat = "video"
            elif path.startswith("/api/agent/imaging/"):
                req_feat = "imaging"
            elif path.startswith("/api/agent/social/"):
                req_feat = "social"
            elif path.startswith("/api/agent/appdev/"):
                req_feat = "appdev"

            cur_user = self._require_user(is_api=True, feature=req_feat, admin_only=need_admin)
            if not cur_user:
                return

            body = self._read_json()

            if path == "/api/profile":
                try:
                    updated = auth.update_profile(int(cur_user["id"]), body)
                    self._send_json({"ok": True, "user": updated})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/profile/resume":
                try:
                    updated = auth.save_user_resume_base64(
                        int(cur_user["id"]),
                        str(body.get("filename", "Resume.pdf")),
                        str(body.get("content_base64", "")),
                    )
                    self._send_json({"ok": True, "user": updated})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/upload":
                try:
                    res_up = auth.save_uploaded_media_base64(
                        int(cur_user["id"]),
                        str(body.get("filename", "upload.png")),
                        str(body.get("content_base64", "")),
                    )
                    self._send_json(res_up)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/admin/users":
                try:
                    created_u = auth.admin_create_user(
                        email=str(body.get("email", "")),
                        password=str(body.get("password", "")),
                        full_name=str(body.get("full_name", "")),
                        role=str(body.get("role", "user")),
                        permissions=body.get("permissions") if isinstance(body.get("permissions"), list) else None,
                    )
                    self._send_json({"ok": True, "user": created_u})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/admin/permissions":
                try:
                    updated_u = auth.admin_update_user_permissions(
                        int(body["user_id"]),
                        permissions=body.get("permissions") if isinstance(body.get("permissions"), list) else None,
                        is_active=body.get("is_active") if isinstance(body.get("is_active"), bool) else None,
                        role=str(body["role"]) if body.get("role") in ("admin", "user") else None,
                    )
                    self._send_json({"ok": True, "user": updated_u})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/admin/delete-user":
                try:
                    deleted = auth.admin_delete_user(int(body["user_id"]))
                    self._send_json({"ok": True, "deleted": deleted})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/sessions/cancel-queued":
                sid = str(body.get("session_id", "")).strip()
                mid = int(body.get("message_id", 0) or 0)
                self._send_json({"ok": True, "cancelled": sessions.cancel_queued_message(sid, mid)})
                return

            if path == "/api/bedrock/key":
                try:
                    res = sessions.save_bedrock_key(str(body.get("key", "")))
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/sessions/new":
                aid = str(body.get("agent_id", "jobs")).strip() or "jobs"
                title = str(body.get("title", "")).strip()
                self._send_json(sessions.create_session(aid, title=title))
                return

            if path == "/api/sessions/send":
                try:
                    res = sessions.send_session_message(
                        agent_id=str(body.get("agent_id", "jobs")).strip() or "jobs",
                        session_id=str(body.get("session_id", "")).strip(),
                        prompt=str(body.get("prompt", "")),
                        provider=str(body.get("provider", "")).strip(),
                    )
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=409)
                return

            if path == "/api/sessions/stop":
                sid = str(body.get("session_id", "")).strip()
                self._send_json({"ok": True, "stopped": sessions.stop_session_run(sid)})
                return

            if path == "/api/sessions/delete":
                sid = str(body.get("session_id", "")).strip()
                self._send_json({"ok": True, "deleted": sessions.delete_session(sid)})
                return

            if path == "/api/stop":
                self._send_json({"ok": True, "stopped": runner.stop()})
                return

            if path == "/api/system/restart":
                import watchdog as _wd
                restarted = _wd.restart_all_services(include_dashboard=False)
                # Schedule self-restart of :8787 1.2s after sending HTTP response
                threading.Thread(
                    target=lambda: (subprocess.run(["/bin/sleep", "1.2"]), _wd._kickstart_label("com.amanpareek.aman-agent-dashboard")),
                    daemon=True,
                ).start()
                self._send_json({"ok": True, "restarted": [*restarted, "com.amanpareek.aman-agent-dashboard"]})
                return

            if path == "/api/brain":
                import orchestrator as _orch
                try:
                    cfg = _orch.save_brain_config(str(body.get("provider", "gemini")), str(body.get("model", "")))
                    self._send_json({"ok": True, **cfg})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            # Isolated Per-Agent Prompt Endpoint (Zero Shared Context!)
            if path.startswith("/api/agent/") and path.endswith("/prompt"):
                agent_id = path.split("/")[3]
                prompt = str(body.get("prompt", "")).strip()
                tier = str(body.get("tier", "sde3")).strip().lower()
                cwd_override = str(body.get("cwd", "")).strip()
                if not prompt:
                    self._send_json({"error": "Prompt cannot be empty"}, status=400)
                    return
                if not registry.get_agent(agent_id):
                    self._send_json({"error": f"Unknown agent: {agent_id}"}, status=404)
                    return
                cmd = [py, str(ORCHESTRATOR), "--agent", agent_id, "--tier", tier, "--prompt", prompt]
                if cwd_override:
                    cmd.extend(["--cwd", cwd_override])
                ok, msg = runner.start(f"[{agent_id}] {tier.upper()}: {prompt[:42]}", [(None, cmd, LOCAL_AGENT_ROOT)], agent_id=agent_id)
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            # Backwards-compatible global /api/prompt (defaults to jobs agent)
            if path == "/api/prompt":
                agent_id = str(body.get("agent", "jobs")).strip()
                prompt = str(body.get("prompt", "")).strip()
                tier = str(body.get("tier", "sde3")).strip().lower()
                if tier in ("auto", "sde1"):
                    tier = "sde3"
                if not prompt:
                    self._send_json({"error": "Prompt cannot be empty"}, status=400)
                    return
                cmd = [py, str(ORCHESTRATOR), "--agent", agent_id, "--tier", tier, "--prompt", prompt]
                ok, msg = runner.start(f"[{agent_id}] {tier.upper()}: {prompt[:42]}", [(None, cmd, LOCAL_AGENT_ROOT)], agent_id=agent_id)
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            # --- JOB APPLY AGENT ROUTES (100% backwards compatible) ---
            if path == "/api/apply":
                submit = bool(body.get("submit", True))
                cmds: list[tuple[int | None, list[str], Path]] = []
                if body.get("url"):
                    args = ["auto-apply", "--url", str(body["url"]).strip(), "--no-restart-chrome"] + (["--submit"] if submit else [])
                    cmds.append((None, [py, str(JOB_ENGINE), *args], JOB_AGENT_ROOT))
                    label = f"{'Apply' if submit else 'Fill'} URL"
                elif body.get("job_ids"):
                    ids = [int(x) for x in body["job_ids"] if str(x).isdigit()]
                    for jid in ids:
                        args = ["auto-apply", "--job-id", str(jid), "--no-restart-chrome"] + (["--submit"] if submit else [])
                        cmds.append((jid, [py, str(JOB_ENGINE), *args], JOB_AGENT_ROOT))
                    label = f"{'Apply' if submit else 'Fill'} {len(ids)} selected jobs"
                elif body.get("job_id") is not None:
                    jid = int(body["job_id"])
                    args = ["auto-apply", "--job-id", str(jid), "--no-restart-chrome"] + (["--submit"] if submit else [])
                    cmds.append((jid, [py, str(JOB_ENGINE), *args], JOB_AGENT_ROOT))
                    label = f"{'Apply' if submit else 'Fill'} job #{jid}"
                else:
                    self._send_json({"error": "Provide job_id, job_ids, or url"}, status=400)
                    return
                ok, msg = runner.start(label, cmds, agent_id="jobs")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/autopilot":
                count = max(1, min(25, int(body.get("count", 5))))
                args = ["autopilot", "--count", str(count), "--no-restart-chrome"]
                if body.get("no_login_only"):
                    args.append("--no-login-only")
                if body.get("recent_hours"):
                    args.extend(["--recent-hours", str(int(body["recent_hours"]))])
                if body.get("company"):
                    args.extend(["--company", str(body["company"]).strip()])
                if body.get("location"):
                    args.extend(["--location", str(body["location"]).strip()])
                if body.get("discover"):
                    args.append("--discover")
                if body.get("dry_run"):
                    args.append("--dry-run")
                label = f"Autopilot ({body.get('company') or f'{count} jobs'})"
                ok, msg = runner.start(label, [(None, [py, str(JOB_ENGINE), *args], JOB_AGENT_ROOT)], agent_id="jobs")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/discover":
                if body.get("linkedin"):
                    args = ["discover-linkedin", "--limit", "25"]
                    label = "LinkedIn India Discovery"
                else:
                    args = ["discover", "--limit", "50"]
                    if body.get("recent_hours"):
                        args.extend(["--recent-hours", str(int(body["recent_hours"]))])
                    if body.get("company"):
                        args.extend(["--company", str(body["company"]).strip()])
                    if body.get("location"):
                        args.extend(["--location", str(body["location"]).strip()])
                    label = f"Discover ({body.get('company') or (str(body.get('recent_hours') or 'all') + 'h')})"
                ok, msg = runner.start(label, [(None, [py, str(JOB_ENGINE), *args], JOB_AGENT_ROOT)], agent_id="jobs")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/mark":
                jid = body.get("job_id")
                status = str(body.get("status", "")).strip()
                if jid is None or status not in ("new", "applied", "skipped"):
                    self._send_json({"error": "Invalid job_id or status"}, status=400)
                    return
                con = sqlite3.connect(str(JOBS_DB))
                con.execute("UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?", (status, datetime.now().isoformat(timespec="seconds"), int(jid)))
                con.commit()
                con.close()
                self._send_json({"ok": True, "job_id": int(jid), "status": status})
                return

            # --- VIDEO STUDIO AGENT ROUTES ---
            if path == "/api/agent/video/wan":
                prompt = str(body.get("prompt", "")).strip()
                if not prompt:
                    self._send_json({"error": "Video prompt is required"}, status=400)
                    return
                aspect = str(body.get("aspect", "9:16")).strip()
                frames = max(17, min(65, int(body.get("frames", 33) or 33)))
                steps = max(4, min(10, int(body.get("steps", 4) or 4)))
                img = str(body.get("image", "")).strip()
                auto_kf = bool(body.get("auto_keyframe", False))
                cmd = [
                    py,
                    str(WAN_VIDEO),
                    "--prompt", prompt,
                    "--aspect", aspect,
                    "--frames", str(frames),
                    "--steps", str(steps),
                ]
                if img:
                    cmd.extend(["--image", img])
                elif auto_kf:
                    cmd.append("--auto-keyframe")
                ok, msg = runner.start(f"Wan 2.2 AI Video ({aspect} · {frames}f): {prompt[:30]}", [(None, cmd, WAN_VIDEO.parent)], agent_id="video")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/agent/video/story":
                story = str(body.get("story", "")).strip()
                if not story:
                    self._send_json({"error": "Story or idea is required"}, status=400)
                    return
                scenes_n = max(2, min(8, int(body.get("scenes", 4) or 4)))
                voice = str(body.get("voice", "en-US-AndrewNeural")).strip()
                eng = str(body.get("engine", "mlx-cinema")).strip()
                style = str(body.get("style", "")).strip()
                cmd = [
                    py,
                    str(STORY_STUDIO),
                    "--story", story,
                    "--scenes", str(scenes_n),
                    "--voice", voice,
                    "--engine", eng,
                ]
                if style:
                    cmd.extend(["--style", style])
                if body.get("auto_social") is False:
                    cmd.append("--no-social")
                ok, msg = runner.start(f"Story Reel ({scenes_n} scenes · {eng}): {story[:32]}", [(None, cmd, STORY_STUDIO.parent)], agent_id="video")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/agent/video/short":
                topic = str(body.get("topic", "")).strip()
                if not topic:
                    self._send_json({"error": "Topic is required"}, status=400)
                    return
                cmd = [py, str(VIDEO_PIPELINE), "short", "--topic", topic, "--voice", str(body.get("voice", "en-IN-NeerjaNeural")), "--aspect", str(body.get("aspect", "9:16"))]
                if body.get("script"):
                    cmd.extend(["--script", str(body["script"])])
                ok, msg = runner.start(f"Render Short: {topic[:36]}", [(None, cmd, VIDEO_PIPELINE.parent)], agent_id="video")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/agent/video/tts":
                text = str(body.get("text", "")).strip()
                if not text:
                    self._send_json({"error": "Text is required"}, status=400)
                    return
                cmd = [py, str(VIDEO_PIPELINE), "tts", "--text", text, "--voice", str(body.get("voice", "en-IN-NeerjaNeural"))]
                ok, msg = runner.start(f"Edge-TTS: {text[:32]}", [(None, cmd, VIDEO_PIPELINE.parent)], agent_id="video")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/agent/video/reel":
                inp = str(body.get("input", "")).strip()
                if not inp:
                    self._send_json({"error": "Input path or URL required"}, status=400)
                    return
                cmd = [py, str(VIDEO_PIPELINE), "reel", "--input", inp, "--style", str(body.get("style", "crop"))]
                if body.get("title"):
                    cmd.extend(["--title", str(body["title"]).strip()])
                if body.get("trim_silence"):
                    cmd.append("--trim-silence")
                ok, msg = runner.start(f"Reel: {inp[:36]}", [(None, cmd, VIDEO_PIPELINE.parent)], agent_id="video")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/agent/video/capcut":
                inp = str(body.get("input", "")).strip()
                if not inp:
                    self._send_json({"error": "Input .mp4 path required"}, status=400)
                    return
                cmd = [py, str(VIDEO_PIPELINE), "capcut", "--input", inp]
                if body.get("name"):
                    cmd.extend(["--name", str(body["name"]).strip()])
                ok, msg = runner.start(f"CapCut Draft", [(None, cmd, VIDEO_PIPELINE.parent)], agent_id="video")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            # --- APP DEV STUDIO AGENT ROUTES ---
            if path == "/api/agent/appdev/project":
                try:
                    res = appdev_adapter.add_project(
                        str(body.get("name", "")),
                        str(body.get("path", "")),
                        str(body.get("description", "")),
                        str(body.get("test_cmd", "")),
                        bool(body.get("create_dir", False)),
                    )
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/agent/appdev/task":
                res = appdev_adapter.add_task(str(body.get("project_name", "")), str(body.get("title", "")), str(body.get("prompt", "")), str(body.get("tier", "sde2")))
                self._send_json(res)
                return

            if path == "/api/agent/appdev/move-task":
                try:
                    res = appdev_adapter.update_task_status(int(body["task_id"]), str(body["status"]))
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/agent/appdev/run-task":
                tid = int(body["task_id"])
                tier = str(body.get("tier", "sde2")).strip()
                st = appdev_adapter.get_status()
                task = next((t for t in st["tasks"] if t["id"] == tid), None)
                if not task:
                    self._send_json({"error": f"Task #{tid} not found"}, status=404)
                    return
                repo_path = appdev_adapter.get_project_path(task["project_name"])
                appdev_adapter.update_task_status(tid, "building")
                cmd = [py, str(ORCHESTRATOR), "--agent", "appdev", "--tier", tier, "--cwd", str(repo_path), "--prompt", task["prompt"]]
                ok, msg = runner.start(
                    f"Dev #{tid}: {task['title'][:36]}",
                    [(None, cmd, repo_path)],
                    agent_id="appdev",
                    on_done=lambda rc: appdev_adapter.update_task_status(tid, "done" if rc == 0 else "testing"),
                )
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/agent/appdev/test":
                proj = str(body.get("project_name", "")).strip()
                try:
                    rp = appdev_adapter.get_project_path(proj)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=404)
                    return
                if (rp / "tests" / "test_dashboard.py").is_file():
                    cmd = [py, str(rp / "tests" / "test_dashboard.py")]
                elif (rp / "pytest.ini").is_file() or (rp / "tests").is_dir():
                    cmd = [py, "-m", "pytest", "-q"]
                elif (rp / "package.json").is_file():
                    cmd = [str(Path.home() / ".local" / "bin" / "npm"), "test"]
                else:
                    cmd = ["git", "status"]
                ok, msg = runner.start(f"Tests: {proj}", [(None, cmd, rp)], agent_id="appdev")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            # --- SOCIAL PUBLISHER AGENT ROUTES ---
            if path == "/api/agent/social/generate-copy":
                res = social_publisher.generate_copy(str(body.get("topic", "")), str(body.get("platform", "youtube")))
                self._send_json(res)
                return

            if path == "/api/agent/social/post":
                res = social_publisher.create_post(
                    str(body.get("platform", "youtube")),
                    str(body.get("title", "")),
                    str(body.get("caption", "")),
                    str(body.get("hashtags", "")),
                    str(body.get("media_path", "")),
                )
                self._send_json(res)
                return

            if path == "/api/agent/social/open-studio":
                pid = int(body["post_id"])
                cmd = [py, str(SOCIAL_PUBLISHER), "open-studio", "--post-id", str(pid)]
                ok, msg = runner.start(f"Open Studio for Post #{pid}", [(None, cmd, SOCIAL_PUBLISHER.parent)], agent_id="social")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            # --- SPECIALIST HOT-SWAP & IMAGING/VISION ROUTES ---
            if path == "/api/specialists/unload":
                evicted = specialists.unload_ollama_models()
                self._send_json({"ok": True, "evicted": evicted})
                return

            if path == "/api/agent/imaging/generate":
                prompt = str(body.get("prompt", "")).strip()
                if not prompt:
                    self._send_json({"error": "Prompt is required"}, status=400)
                    return
                eng = str(body.get("engine", "z-image")).strip()
                w = int(body.get("width", 768))
                h = int(body.get("height", 768))
                cmd = [py, str(IMAGING_STUDIO), "generate", "--prompt", prompt, "--engine", eng, "--width", str(w), "--height", str(h)]
                ok, msg = runner.start(f"MLX Image ({eng}): {prompt[:34]}", [(None, cmd, IMAGING_STUDIO.parent)], agent_id="imaging")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/agent/imaging/edit":
                img = str(body.get("image", "")).strip()
                prompt = str(body.get("prompt", "")).strip()
                eng = str(body.get("engine", "z-image")).strip() or "z-image"
                strength = float(body.get("strength", 0.65) or 0.65)
                if not img or not prompt:
                    self._send_json({"error": "image and prompt are required"}, status=400)
                    return
                cmd = [py, str(IMAGING_STUDIO), "edit", "--image", img, "--prompt", prompt, "--engine", eng, "--strength", f"{strength:.2f}"]
                ok, msg = runner.start(f"MLX Edit ({eng}): {prompt[:32]}", [(None, cmd, IMAGING_STUDIO.parent)], agent_id="imaging")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/agent/imaging/inspect":
                img = str(body.get("image", "")).strip()
                prompt = str(body.get("prompt", "Describe this image in detail and check for UI issues.")).strip()
                if not img:
                    self._send_json({"error": "image is required"}, status=400)
                    return
                cmd = [py, str(IMAGING_STUDIO), "inspect", "--image", img, "--prompt", prompt]
                ok, msg = runner.start(f"Vision QA: {Path(img).name[:28]}", [(None, cmd, IMAGING_STUDIO.parent)], agent_id="imaging")
                self._send_json({"ok": ok, "message": msg} if ok else {"error": msg}, status=200 if ok else 409)
                return

            if path == "/api/agent/imaging/delete":
                try:
                    item_id = int(body.get("id", 0))
                except (TypeError, ValueError):
                    self._send_json({"error": "id must be an integer"}, status=400)
                    return
                if item_id <= 0:
                    self._send_json({"error": "a valid id is required"}, status=400)
                    return
                try:
                    result = imaging_studio.delete_item(item_id)
                except FileNotFoundError as exc:
                    self._send_json({"error": str(exc)}, status=404)
                    return
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": str(exc)}, status=500)
                    return
                self._send_json(result)
                return

            if path == "/api/agent/imaging/clear":
                delete_files = bool(body.get("delete_files", True))
                kind = body.get("kind")
                kind = str(kind).strip() if kind else None
                try:
                    result = imaging_studio.clear_history(delete_files=delete_files, kind=kind)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": str(exc)}, status=500)
                    return
                self._send_json(result)
                return

            self._send_json({"error": "Not found"}, status=404)

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if not self._require_user(is_api=True, admin_only=True):
                return
            if path.startswith("/agent/delete/"):
                safe_name = Path(unquote(path[len("/agent/delete/"):])).name
                pfile = (JOB_AGENT_ROOT / "data" / "proofs" / safe_name).resolve()
                pdir = (JOB_AGENT_ROOT / "data" / "proofs").resolve()
                if pfile.is_file() and pdir in pfile.parents:
                    pfile.unlink()
                    self._send_json({"ok": True, "deleted": safe_name})
                else:
                    self._send_json({"error": "Proof image not found"}, status=404)
                return
            self._send_json({"error": "Not found"}, status=404)

    return AmanOSHandler


def serve(host: str = "0.0.0.0", port: int = 8787) -> None:
    runner = HubRunner()
    srv = ThreadingHTTPServer((host, port), make_handler(runner))
    print(f"AmanAgent OS Multi-Agent Hub listening at http://{host}:{port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="AmanAgent OS Unified Multi-Agent Server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    serve(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
