#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
Imaging & Vision Specialist Studio (Apple MLX mflux + Ollama Qwen3-VL).
Automatically evicts resident Ollama LLMs before running heavy MLX image generation/editing!
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from typing import Any

STUDIO_DIR = Path(__file__).resolve().parent
OUT_DIR = STUDIO_DIR / "outputs"
DB_PATH = STUDIO_DIR / "state.db"
HUB_DIR = STUDIO_DIR.parent.parent / "hub"
if str(HUB_DIR) not in sys.path:
    sys.path.insert(0, str(HUB_DIR))

import specialists  # noqa: E402


def init_db() -> sqlite3.Connection:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            engine TEXT NOT NULL,
            prompt TEXT NOT NULL,
            file_path TEXT NOT NULL,
            source_image TEXT DEFAULT '',
            result_text TEXT DEFAULT '',
            duration_sec REAL DEFAULT 0.0,
            created_at TEXT NOT NULL
        )
        """
    )
    con.commit()
    return con


def get_status() -> dict[str, Any]:
    con = init_db()
    rows = [dict(r) for r in con.execute("SELECT * FROM items ORDER BY id DESC LIMIT 30").fetchall()]
    gen_cnt = con.execute("SELECT COUNT(*) FROM items WHERE kind='generate'").fetchone()[0]
    edit_cnt = con.execute("SELECT COUNT(*) FROM items WHERE kind='edit'").fetchone()[0]
    vis_cnt = con.execute("SELECT COUNT(*) FROM items WHERE kind='vision'").fetchone()[0]
    con.close()
    for r in rows:
        p = Path(r["file_path"]) if r.get("file_path") else None
        r["filename"] = p.name if p else ""
    return {
        "generated": gen_cnt,
        "edited": edit_cnt,
        "inspected": vis_cnt,
        "total": gen_cnt + edit_cnt + vis_cnt,
        "items": rows,
    }


def generate_image(
    prompt: str,
    *,
    engine: str = "z-image",
    width: int = 768,
    height: int = 768,
    steps: int = 4,
    quantize: int = 4,
) -> dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_file = OUT_DIR / f"gen_{engine.replace('-', '')}_{ts}.png"

    bin_dir = Path.home() / ".local" / "bin"
    if engine in ("flux2", "flux2-klein"):
        exe = str(bin_dir / "mflux-generate-flux2")
        cmd = [
            exe,
            "--prompt", prompt,
            "--quantize", str(quantize),
            "--small-text-encoder",
            "--low-ram",
            "--mlx-cache-limit-gb", "10",
            "--width", str(width),
            "--height", str(height),
            "--steps", str(steps),
            "--output", str(out_file),
        ]
    else:
        exe = str(bin_dir / "mflux-generate-z-image-turbo")
        cmd = [
            exe,
            "--model", "filipstrand/Z-Image-Turbo-mflux-4bit",
            "--prompt", prompt,
            "--low-ram",
            "--mlx-cache-limit-gb", "10",
            "--width", str(width),
            "--height", str(height),
            "--steps", str(max(steps, 8) if engine == "z-image-hq" else steps),
            "--output", str(out_file),
        ]

    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"
    env["HF_HUB_ENABLE_HF_TRANSFER"] = "1"
    if not specialists.is_internet_online():
        env["HF_HUB_OFFLINE"] = "1"

    t0 = time.time()
    with specialists.m6_gpu_lock():
        evicted = specialists.unload_ollama_models()
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600)
    dur = round(time.time() - t0, 1)
    if res.returncode != 0 or not out_file.is_file():
        raise RuntimeError(f"mflux generation failed (exit {res.returncode}): {(res.stdout + res.stderr)[-1200:]}")

    con = init_db()
    con.execute(
        "INSERT INTO items (kind, engine, prompt, file_path, duration_sec, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        ("generate", engine, prompt, str(out_file), dur, datetime.now().isoformat(timespec="seconds")),
    )
    con.commit()
    con.close()

    return {
        "ok": True,
        "kind": "generate",
        "engine": engine,
        "evicted_ollama_models": evicted,
        "output_path": str(out_file),
        "duration_sec": dur,
    }


def edit_image(
    image_path: str,
    prompt: str,
    *,
    engine: str = "z-image",
    strength: float = 0.65,
    width: int = 768,
    height: int = 768,
    steps: int = 4,
    quantize: int = 4,
) -> dict[str, Any]:
    src = Path(image_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Source image not found: {src}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    eng = (engine or "z-image").strip().lower()
    strength = max(0.20, min(0.95, float(strength or 0.65)))

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bin_dir = Path.home() / ".local" / "bin"

    if eng in ("z-image", "z-image-turbo"):
        eng_label = "z-image-turbo-edit"
        out_file = OUT_DIR / f"edit_zimage_{ts}.png"
        exe = str(bin_dir / "mflux-generate-z-image-turbo")
        cmd = [
            exe,
            "--model", "filipstrand/Z-Image-Turbo-mflux-4bit",
            "--image-path", str(src),
            "--image-strength", f"{strength:.2f}",
            "--prompt", prompt,
            "--low-ram",
            "--mlx-cache-limit-gb", "10",
            "--width", str(width),
            "--height", str(height),
            "--steps", str(max(4, steps)),
            "--output", str(out_file),
        ]
    elif eng in ("flux3", "flux3-edit"):
        eng_label = "flux3-edit-4bit"
        out_file = OUT_DIR / f"edit_flux3_{ts}.png"
        exe = str(bin_dir / "mflux-generate-flux3-edit")
        cmd = [
            exe,
            "--image-paths", str(src),
            "--prompt", prompt,
            "--quantize", str(quantize),
            "--low-ram",
            "--mlx-cache-limit-gb", "10",
            "--width", str(width),
            "--height", str(height),
            "--steps", str(steps),
            "--output", str(out_file),
        ]
    elif eng in ("qwen", "qwen-edit", "qwen-2.1-edit"):
        eng_label = "qwen-2.1-edit-4bit"
        out_file = OUT_DIR / f"edit_qwen21_{ts}.png"
        exe = str(bin_dir / "mflux-generate-qwen-2.1-edit")
        cmd = [
            exe,
            "--image-paths", str(src),
            "--prompt", prompt,
            "--quantize", str(quantize),
            "--low-ram",
            "--mlx-cache-limit-gb", "10",
            "--width", str(width),
            "--height", str(height),
            "--steps", str(steps),
            "--output", str(out_file),
        ]
    else:
        eng_label = "flux2-klein-edit-4bit"
        out_file = OUT_DIR / f"edit_flux2_{ts}.png"
        exe = str(bin_dir / "mflux-generate-flux2-edit")
        cmd = [
            exe,
            "--image-paths", str(src),
            "--prompt", prompt,
            "--quantize", str(quantize),
            "--small-text-encoder",
            "--low-ram",
            "--mlx-cache-limit-gb", "10",
            "--width", str(width),
            "--height", str(height),
            "--steps", str(steps),
            "--output", str(out_file),
        ]

    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"
    env["HF_HUB_ENABLE_HF_TRANSFER"] = "1"
    if not specialists.is_internet_online():
        env["HF_HUB_OFFLINE"] = "1"

    t0 = time.time()
    with specialists.m6_gpu_lock():
        evicted = specialists.unload_ollama_models()
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600)
    dur = round(time.time() - t0, 1)
    if res.returncode != 0 or not out_file.is_file():
        raise RuntimeError(f"mflux edit ({eng_label}) failed (exit {res.returncode}): {(res.stdout + res.stderr)[-1200:]}")

    con = init_db()
    con.execute(
        "INSERT INTO items (kind, engine, prompt, file_path, source_image, duration_sec, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("edit", eng_label, prompt, str(out_file), str(src), dur, datetime.now().isoformat(timespec="seconds")),
    )
    con.commit()
    con.close()

    return {
        "ok": True,
        "kind": "edit",
        "engine": eng_label,
        "evicted_ollama_models": evicted,
        "source_image": str(src),
        "output_path": str(out_file),
        "duration_sec": dur,
    }


def delete_item(item_id: int) -> dict[str, Any]:
    """Delete a single imaging item: removes its output file (if it exists) and its history row."""
    con = init_db()
    row = con.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        con.close()
        raise FileNotFoundError(f"No imaging item with id={item_id}")

    file_path = row["file_path"]
    removed_file = False
    if file_path:
        p = Path(file_path)
        if p.is_file():
            try:
                p.unlink()
                removed_file = True
            except OSError as exc:
                con.close()
                raise RuntimeError(f"Could not delete file {p}: {exc}")

    con.execute("DELETE FROM items WHERE id = ?", (item_id,))
    con.commit()
    con.close()

    return {
        "ok": True,
        "deleted_id": item_id,
        "kind": row["kind"],
        "filename": Path(file_path).name if file_path else "",
        "file_removed": removed_file,
    }


def clear_history(*, delete_files: bool = True, kind: str | None = None) -> dict[str, Any]:
    """Delete multiple/all imaging history entries.

    - delete_files=True also removes the on-disk output PNGs.
    - kind optionally restricts to a single kind ('generate'/'edit'/'vision').
    """
    con = init_db()
    sql = "SELECT id, file_path FROM items"
    params: list[Any] = []
    if kind:
        sql += " WHERE kind = ?"
        params.append(kind)
    rows = [dict(r) for r in con.execute(sql, params).fetchall()]

    files_removed = 0
    if delete_files:
        for r in rows:
            fp = r.get("file_path")
            if fp:
                p = Path(fp)
                if p.is_file():
                    try:
                        p.unlink()
                        files_removed += 1
                    except OSError:
                        pass

    con.execute("DELETE FROM items" + (" WHERE kind = ?" if kind else ""), params)
    con.commit()
    con.close()

    return {
        "ok": True,
        "entries_deleted": len(rows),
        "files_removed": files_removed,
        "scope": kind or "all",
    }


def inspect_image(image_path: str, prompt: str) -> dict[str, Any]:
    src = Path(image_path).expanduser().resolve()
    t0 = time.time()
    out = specialists.run_ollama_specialist_chat("vision", prompt, image_path=str(src))
    dur = round(time.time() - t0, 1)

    con = init_db()
    con.execute(
        "INSERT INTO items (kind, engine, prompt, file_path, source_image, result_text, duration_sec, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("vision", out["model"], prompt, str(src), str(src), out["response"], dur, datetime.now().isoformat(timespec="seconds")),
    )
    con.commit()
    con.close()

    return {
        "ok": True,
        "kind": "vision",
        "model": out["model"],
        "evicted_ollama_models": out.get("evicted", []),
        "image_path": str(src),
        "analysis": out["response"],
        "duration_sec": dur,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="AmanAgent OS — Local Apple MLX Imaging & Vision Specialist")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_gen = sub.add_parser("generate")
    p_gen.add_argument("--prompt", required=True)
    p_gen.add_argument("--engine", default="z-image", choices=["z-image", "z-image-hq", "flux2"])
    p_gen.add_argument("--width", type=int, default=768)
    p_gen.add_argument("--height", type=int, default=768)
    p_gen.add_argument("--steps", type=int, default=4)

    p_ed = sub.add_parser("edit")
    p_ed.add_argument("--image", required=True)
    p_ed.add_argument("--prompt", required=True)
    p_ed.add_argument("--engine", default="z-image", choices=["z-image", "flux2-edit", "flux3-edit", "qwen-edit"])
    p_ed.add_argument("--strength", type=float, default=0.65)
    p_ed.add_argument("--width", type=int, default=768)
    p_ed.add_argument("--height", type=int, default=768)
    p_ed.add_argument("--steps", type=int, default=4)

    p_ins = sub.add_parser("inspect")
    p_ins.add_argument("--image", required=True)
    p_ins.add_argument("--prompt", default="Describe this image in detail, extract key text, and flag any UI issues.")

    sub.add_parser("status")

    p_del = sub.add_parser("delete", help="Delete a single imaging item by id (removes file + history)")
    p_del.add_argument("--id", type=int, required=True, dest="item_id")

    p_clr = sub.add_parser("clear", help="Delete all (or one kind of) imaging history and output files")
    p_clr.add_argument("--kind", choices=["generate", "edit", "vision"], default=None,
                       help="Restrict deletion to a single kind (default: all)")
    p_clr.add_argument("--keep-files", action="store_true",
                       help="Remove history rows but keep the output PNG files on disk")

    args = p.parse_args()
    if args.cmd == "status":
        print(json.dumps(get_status(), indent=2))
    elif args.cmd == "generate":
        print(json.dumps(generate_image(args.prompt, engine=args.engine, width=args.width, height=args.height, steps=args.steps), indent=2))
    elif args.cmd == "edit":
        print(json.dumps(edit_image(args.image, args.prompt, engine=args.engine, strength=args.strength, width=args.width, height=args.height, steps=args.steps), indent=2))
    elif args.cmd == "inspect":
        print(json.dumps(inspect_image(args.image, args.prompt), indent=2))
    elif args.cmd == "delete":
        print(json.dumps(delete_item(args.item_id), indent=2))
    elif args.cmd == "clear":
        print(json.dumps(clear_history(delete_files=not args.keep_files, kind=args.kind), indent=2))


if __name__ == "__main__":
    main()
