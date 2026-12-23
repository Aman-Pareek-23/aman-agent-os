#!/usr/bin/env python3
"""SDE-1 Deterministic Acceptance Tests for dashboard.py (authored by SDE-3)."""

import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import dashboard  # noqa: E402


def _make_sample_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute(
        """
        CREATE TABLE jobs (
            id INTEGER PRIMARY KEY,
            url TEXT,
            company TEXT,
            title TEXT,
            location TEXT,
            country TEXT,
            posted_at TEXT,
            ats_vendor TEXT,
            score REAL,
            matched_skills TEXT,
            exp_signal TEXT,
            liveness TEXT,
            status TEXT,
            notes TEXT,
            description TEXT,
            discovered_at TEXT,
            updated_at TEXT
        )
        """
    )
    rows = [
        (1, "https://job-boards.greenhouse.io/stripe/jobs/1", "Stripe", "SDE 2 Backend", "Bengaluru, India", "IN", "", "greenhouse", 95.0, "", "", "open", "applied", "", "", "2026-11-26", "2026-11-27T10:00:00"),
        (2, "https://jobs.lever.co/meesho/2", "<script>alert(1)</script>Meesho", "Backend Engineer", "Bengaluru", "IN", "", "lever", 90.0, "", "", "open", "new", "", "", "2026-11-26", "2026-11-26T10:00:00"),
        (3, "https://walmart.wd5.myworkdayjobs.com/3", "Walmart", "Software Engineer III", "Bengaluru", "IN", "", "workday", 92.0, "", "", "open", "new", "", "", "2026-11-26", "2026-11-26T09:00:00"),
        (4, "https://jobs.ashbyhq.com/certa/4", "Certa", "SDE-2", "India", "IN", "", "ashby", 88.0, "", "", "closed", "skipped", "", "", "2026-11-25", "2026-11-25T09:00:00"),
    ]
    con.executemany("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()


def test_load_stats_and_renders() -> None:
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "test.db"
        _make_sample_db(db)
        st = dashboard.load_stats(db)

        assert st["total"] == 4, f"Expected total=4, got {st['total']}"
        assert st["applied"] == 1
        assert st["new"] == 2
        assert st["skipped"] == 1
        assert st["ready_zero_login"] == 1, f"Only Lever open/new should count, got {st['ready_zero_login']}"
        assert st["by_ats"]["greenhouse"] == 1
        assert len(st["recent_applied"]) == 1 and st["recent_applied"][0]["company"] == "Stripe"
        # Zero-login (lever) MUST rank ahead of login-wall (workday) in top_queued
        assert st["top_queued"][0]["ats_vendor"] == "lever", f"Expected zero-login first, got {st['top_queued']}"

        cli_out = dashboard.render_cli(st)
        assert "Stripe" in cli_out and "greenhouse" in cli_out.lower()

        html_out = dashboard.render_html(st)
        assert "<!doctype html>" in html_out.lower()
        assert "<script>alert(1)</script>" not in html_out, "XSS NOT ESCAPED!"
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
        assert 'id="search"' in html_out or "id='search'" in html_out

        out_html = Path(td) / "out" / "dash.html"
        r = subprocess.run(
            [sys.executable, str(ROOT / "dashboard.py"), "--db", str(db), "--html", str(out_html)],
            capture_output=True,
            text=True,
            check=True,
        )
        assert out_html.is_file() and out_html.stat().st_size > 500, f"HTML not written: {r.stdout}"


def test_real_jobs_db() -> None:
    real_db = ROOT / "data" / "jobs.db"
    assert real_db.is_file(), "Real data/jobs.db missing"
    st = dashboard.load_stats(real_db)
    assert st["total"] > 50
    assert st["applied"] >= 10
    assert len(st["by_ats"]) >= 5


def test_live_server_api() -> None:
    import json
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "live.db"
        _make_sample_db(db)
        runner = dashboard.TaskRunner(db)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), dashboard.make_handler(db, runner))
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
                page = r.read().decode("utf-8")
                assert 'data-apply-btn="2"' in page, "Per-job Apply button missing!"
                assert "Auto-Apply 10 (Zero-Login)" in page
                assert "LIVE_MODE = true;" in page

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/data", timeout=5) as r:
                data = json.loads(r.read())
                assert data["stats"]["total"] == 4
                assert data["task"]["running"] is False

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/mark",
                data=json.dumps({"job_id": 2, "status": "skipped"}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as r:
                res = json.loads(r.read())
                assert res["ok"] is True and res["status"] == "skipped"

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/data", timeout=5) as r:
                data2 = json.loads(r.read())
                assert data2["stats"]["skipped"] == 2
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    test_load_stats_and_renders()
    test_real_jobs_db()
    test_live_server_api()
    print("ALL SDE-1 DASHBOARD ACCEPTANCE TESTS PASSED!")
