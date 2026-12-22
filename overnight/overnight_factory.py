#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
AmanAgent OS — Autonomous 6-7 Hour Multi-Task Local Build Factory (SDE-3 -> SDE-2 -> SDE-1).

Architecture:
  - SDE-3 (Antigravity Architect) plans ARCHITECTURE.md + seeds 50-100 granular, verifiable tasks
    into a persistent SQLite backlog (`factory.db`).
  - SDE-2 (Local Apple M6 GPU via `sde2-worker`: qwen3.6:27b-coding-16k / qwen3.5:9b-32k, $0)
    executes each task sequentially with fresh context (no context-window rot, no 24GB OOM thrash).
  - SDE-1 (Deterministic Verification: pytest, tsc --noEmit, jest/vitest, expo export, Playwright)
    gates every task: PASS -> atomic git commit; FAIL -> feed exact error back to SDE-2 (up to 3x),
    else revert cleanly and log for SDE-3 review without halting the overnight run.
  - Posts periodic progress reports + screenshots directly to Aman's Slack DM (`D0CRQ70J95M`).
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

LOCAL_AGENT = Path("/Users/amanpareek/Desktop/local-agent")
SDE2_WORKER = Path.home() / ".local" / "bin" / "sde2-worker"
SLACK_CFG = Path.home() / ".local-agent" / "slack_config.json"

_STOP_REQUESTED = False


def _on_signal(signum: int, _frame: Any) -> None:
    global _STOP_REQUESTED
    _STOP_REQUESTED = True
    print(f"\n[Factory] Signal {signum} received — stopping gracefully after current task.", flush=True)


signal.signal(signal.SIGTERM, _on_signal)
signal.signal(signal.SIGINT, _on_signal)


def init_factory_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_idx INTEGER NOT NULL,
            phase TEXT NOT NULL,
            title TEXT NOT NULL,
            spec TEXT NOT NULL,
            verify_cmd TEXT NOT NULL,
            mode TEXT DEFAULT 'coder',
            status TEXT DEFAULT 'pending',
            attempts INTEGER DEFAULT 0,
            max_attempts INTEGER DEFAULT 3,
            commit_sha TEXT DEFAULT '',
            duration_sec REAL DEFAULT 0.0,
            last_output TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS meta (
            k TEXT PRIMARY KEY,
            v TEXT NOT NULL
        )
        """
    )
    con.commit()
    return con


def slack_notify(text: str, image_path: Path | None = None) -> None:
    if not SLACK_CFG.is_file():
        return
    try:
        from slack_sdk import WebClient

        cfg = json.loads(SLACK_CFG.read_text(encoding="utf-8"))
        client = WebClient(token=cfg["bot_token"])
        ch = cfg.get("aman_dm_channel") or "D0CRQ70J95M"
        if image_path and image_path.is_file():
            client.files_upload_v2(
                channel=ch,
                file=str(image_path),
                filename=image_path.name,
                title=image_path.name,
                initial_comment=text,
            )
        else:
            client.chat_postMessage(channel=ch, text=text)
    except Exception as exc:
        print(f"[Factory] Slack notify skipped: {exc}", flush=True)


def seed_tasks(db_path: Path, tasks_json: Path, reset: bool = False) -> int:
    con = init_factory_db(db_path)
    if reset:
        con.execute("DELETE FROM tasks")
    items = json.loads(tasks_json.read_text(encoding="utf-8"))
    now = datetime.now().isoformat(timespec="seconds")
    added = 0
    for idx, t in enumerate(items, 1):
        exists = con.execute("SELECT id FROM tasks WHERE title = ?", (t["title"],)).fetchone()
        if exists:
            continue
        con.execute(
            """
            INSERT INTO tasks (order_idx, phase, title, spec, verify_cmd, mode, max_attempts, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(t.get("order_idx", idx)),
                str(t.get("phase", "Phase 1")),
                str(t["title"]),
                str(t["spec"]),
                str(t.get("verify_cmd", "true")),
                str(t.get("mode", "coder")),
                int(t.get("max_attempts", 3)),
                now,
            ),
        )
        added += 1
    con.commit()
    con.close()
    return added


def get_status(db_path: Path) -> dict[str, Any]:
    con = init_factory_db(db_path)
    rows = [dict(r) for r in con.execute("SELECT * FROM tasks ORDER BY order_idx ASC, id ASC").fetchall()]
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    running = next((r for r in rows if r["status"] == "running"), None)
    recent_done = [r for r in rows if r["status"] == "done"][-5:]
    failed = [r for r in rows if r["status"] == "failed"]
    con.close()
    return {
        "total": len(rows),
        "counts": counts,
        "running": {"id": running["id"], "order_idx": running["order_idx"], "phase": running["phase"], "title": running["title"]} if running else None,
        "recent_done": [{"order_idx": r["order_idx"], "title": r["title"], "sec": r["duration_sec"], "sha": r["commit_sha"]} for r in recent_done],
        "failed": [{"order_idx": r["order_idx"], "title": r["title"], "error": r["last_error"][:160]} for r in failed[:10]],
    }


def _git_cmd(repo: Path, args: list[str]) -> tuple[int, str]:
    res = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True)
    return res.returncode, (res.stdout + res.stderr).strip()


def _run_verify(repo: Path, cmd: str, timeout: int = 180) -> tuple[bool, str]:
    env = dict(os.environ)
    env["PATH"] = f"{Path.home() / '.local' / 'bin'}:{Path.home() / '.local' / 'node' / 'bin'}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"
    try:
        res = subprocess.run(["/bin/zsh", "-lc", cmd], cwd=str(repo), env=env, capture_output=True, text=True, timeout=timeout)
        out = (res.stdout or "") + ("\n" + res.stderr if res.stderr else "")
        return res.returncode == 0, out.strip()[-3000:]
    except subprocess.TimeoutExpired:
        return False, f"Verification timed out after {timeout}s: {cmd}"


def run_factory(
    repo: Path,
    db_path: Path,
    *,
    max_hours: float = 7.0,
    task_timeout_sec: int = 600,
    notify_every: int = 3,
    max_tasks: int = 0,
) -> dict[str, Any]:
    con = init_factory_db(db_path)
    # Reset any crashed 'running' task back to pending on resume
    con.execute("UPDATE tasks SET status='pending' WHERE status='running'")
    con.commit()

    start_epoch = time.time()
    deadline = start_epoch + (max_hours * 3600.0)
    arch_file = repo / "ARCHITECTURE.md"

    st0 = get_status(db_path)
    slack_notify(
        f"🏭 *Overnight Local Build Factory Started* (`{repo.name}`)\n"
        f"• *Queue:* `{st0['counts'].get('pending', 0)}` pending / `{st0['total']}` total tasks\n"
        f"• *Budget:* up to `{max_hours}h` · Local Apple M6 GPU (`qwen3.6:27b-coding`, `$0` cloud tokens)\n"
        f"• *Safety:* SDE-1 tests + atomic git commit after every passing task. Text `factory status` or `factory stop` anytime!"
    )

    completed_this_run = 0
    failed_this_run = 0
    last_notify_ts = time.time()

    while not _STOP_REQUESTED and time.time() < deadline:
        if max_tasks > 0 and (completed_this_run + failed_this_run) >= max_tasks:
            break

        row = con.execute(
            "SELECT * FROM tasks WHERE status='pending' ORDER BY order_idx ASC, id ASC LIMIT 1"
        ).fetchone()
        if not row:
            print("[Factory] All queued tasks finished!", flush=True)
            break

        task = dict(row)
        tid = task["id"]
        oidx = task["order_idx"]
        title = task["title"]
        phase = task["phase"]
        verify_cmd = task["verify_cmd"]
        mode = task["mode"] if task["mode"] in ("coder", "fast") else "coder"
        max_att = int(task["max_attempts"] or 3)

        now = datetime.now().isoformat(timespec="seconds")
        con.execute("UPDATE tasks SET status='running', updated_at=? WHERE id=?", (now, tid))
        con.commit()
        print(f"\n=== [Task #{oidx} | {phase}] {title} (mode={mode}) ===", flush=True)

        # Save clean baseline SHA before task attempts
        _, base_sha = _git_cmd(repo, ["rev-parse", "HEAD"])
        t_start = time.time()
        passed = False
        last_err = ""
        last_out = ""
        attempts_done = int(task["attempts"] or 0)

        arch_snippet = ""
        if arch_file.is_file():
            arch_snippet = arch_file.read_text(encoding="utf-8", errors="ignore")[:3200]

        for attempt in range(attempts_done + 1, max_att + 1):
            if _STOP_REQUESTED or time.time() >= deadline:
                break
            print(f"  -> Attempt {attempt}/{max_att} via local M6 sde2-worker (--{mode})...", flush=True)

            retry_section = ""
            if last_err:
                retry_section = (
                    f"\n\nPREVIOUS ATTEMPT FAILED VERIFICATION (`{verify_cmd}`):\n"
                    f"```\n{last_err[-1800:]}\n```\n"
                    "Fix the exact root cause above without breaking existing passing tests."
                )

            prompt = (
                f"You are executing Task #{oidx} ({phase}) in repo `{repo}`.\n\n"
                f"## ARCHITECTURE CONTRACT\n{arch_snippet}\n\n"
                f"## TASK #{oidx}: {title}\n{task['spec']}\n\n"
                f"## MANDATORY SDE-1 VERIFICATION COMMAND\n`{verify_cmd}`\n"
                "Write clean, production-grade TypeScript/Python code (no mock stubs or placeholders). "
                "Run the verification command before finishing and ensure it exits 0."
                f"{retry_section}"
            )

            flag = "--fast" if mode == "fast" else "--coder"
            try:
                proc = subprocess.run(
                    [str(SDE2_WORKER), flag, "--cwd", str(repo), "--prompt", prompt],
                    cwd=str(repo),
                    capture_output=True,
                    text=True,
                    timeout=task_timeout_sec,
                )
                last_out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-3000:]
            except subprocess.TimeoutExpired:
                last_out = f"sde2-worker timed out after {task_timeout_sec}s"

            # Objective SDE-1 gate! Also guard against regressions in existing tests/types
            guard_cmd = verify_cmd
            if "apps/api" in verify_cmd and "pytest" in verify_cmd and "pytest -q" not in verify_cmd:
                guard_cmd = f"{verify_cmd} && (cd apps/api && .venv/bin/python -m pytest -q)"
            ok_v, v_out = _run_verify(repo, guard_cmd)
            attempts_done = attempt
            if ok_v:
                passed = True
                last_err = ""
                print(f"  [PASS] Task #{oidx} verified cleanly!", flush=True)
                break
            else:
                last_err = v_out or last_out
                print(f"  [FAIL] Attempt {attempt} failed verification: {last_err[:240]}", flush=True)

        dur = round(time.time() - t_start, 1)
        now_end = datetime.now().isoformat(timespec="seconds")

        if passed:
            _git_cmd(repo, ["add", "-A"])
            _git_cmd(repo, ["commit", "-m", f"feat(task-{oidx}): {title[:65]}"])
            _, new_sha = _git_cmd(repo, ["rev-parse", "--short", "HEAD"])
            con.execute(
                "UPDATE tasks SET status='done', attempts=?, commit_sha=?, duration_sec=?, last_output=?, last_error='', updated_at=? WHERE id=?",
                (attempts_done, new_sha, dur, last_out, now_end, tid),
            )
            con.commit()
            completed_this_run += 1
        else:
            # Revert broken uncommitted work so subsequent tasks always start from a clean green commit!
            if base_sha and len(base_sha) >= 7:
                _git_cmd(repo, ["reset", "--hard", base_sha])
                _git_cmd(repo, ["clean", "-fd", "-e", ".factory/"])
            con.execute(
                "UPDATE tasks SET status='failed', attempts=?, duration_sec=?, last_output=?, last_error=?, updated_at=? WHERE id=?",
                (attempts_done, dur, last_out, last_err, now_end, tid),
            )
            con.commit()
            failed_this_run += 1

        # Periodic Slack heartbeat (every N completed tasks OR every 30 min)
        if (completed_this_run > 0 and completed_this_run % notify_every == 0) or (time.time() - last_notify_ts > 1800):
            st = get_status(db_path)
            hrs = round((time.time() - start_epoch) / 3600.0, 2)
            done_tot = st["counts"].get("done", 0)
            fail_tot = st["counts"].get("failed", 0)
            pend_tot = st["counts"].get("pending", 0)
            recent_str = "\n".join(f"  • `#{r['order_idx']}` {r['title']} (`{r['sha']}`, `{r['sec']}s`)" for r in st["recent_done"][-3:])
            slack_notify(
                f"🏭 *Overnight Factory Checkpoint* (`{repo.name}` · `{hrs}h` elapsed)\n"
                f"• Progress: *{done_tot}* done | *{fail_tot}* failed | *{pend_tot}* pending (total {st['total']})\n"
                f"• Latest commits:\n{recent_str}"
            )
            last_notify_ts = time.time()

        # Brief 5s thermal/memory breather on Apple M6
        time.sleep(5)

    con.close()
    final_st = get_status(db_path)
    hrs_tot = round((time.time() - start_epoch) / 3600.0, 2)
    slack_notify(
        f"🏁 *Overnight Factory Finished* (`{repo.name}` · `{hrs_tot}h`)\n"
        f"• *Done:* {final_st['counts'].get('done', 0)}/{final_st['total']} | *Failed:* {final_st['counts'].get('failed', 0)} | *Pending:* {final_st['counts'].get('pending', 0)}\n"
        f"• Run `factory status` in Slack for detailed log."
    )
    return final_st


def main() -> None:
    p = argparse.ArgumentParser(description="Autonomous 6-7h Local M6 Multi-Task Build Factory")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_seed = sub.add_parser("seed", help="Seed tasks from JSON file into factory.db")
    p_seed.add_argument("--db", required=True)
    p_seed.add_argument("--tasks", required=True)
    p_seed.add_argument("--reset", action="store_true")

    p_run = sub.add_parser("run", help="Run the autonomous local M6 factory loop")
    p_run.add_argument("--repo", required=True)
    p_run.add_argument("--db", required=True)
    p_run.add_argument("--max-hours", type=float, default=7.0)
    p_run.add_argument("--task-timeout", type=int, default=600)
    p_run.add_argument("--notify-every", type=int, default=3)
    p_run.add_argument("--max-tasks", type=int, default=0)

    p_st = sub.add_parser("status", help="Show factory queue status")
    p_st.add_argument("--db", required=True)

    args = p.parse_args()
    if args.cmd == "seed":
        n = seed_tasks(Path(args.db), Path(args.tasks), reset=args.reset)
        print(json.dumps({"ok": True, "seeded": n}))
    elif args.cmd == "status":
        print(json.dumps(get_status(Path(args.db)), indent=2))
    elif args.cmd == "run":
        st = run_factory(
            Path(args.repo).resolve(),
            Path(args.db).resolve(),
            max_hours=args.max_hours,
            task_timeout_sec=args.task_timeout,
            notify_every=args.notify_every,
            max_tasks=args.max_tasks,
        )
        print(json.dumps(st, indent=2))


if __name__ == "__main__":
    main()
