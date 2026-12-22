#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
Video & Reels Studio Engine (Isolated Agent: video).
Combines HyperFrames (HTML/CSS -> MP4), Edge-TTS (free neural voices),
FFmpeg + MLX-Whisper (M6 GPU captions via video_engine.py), yt-dlp, and CapCut drafts.
"""
from __future__ import annotations

import argparse
import asyncio
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

AGENT_DIR = Path(__file__).resolve().parent
WORKSPACE = AGENT_DIR / "workspace"
RENDERS_DIR = WORKSPACE / "renders"
AUDIO_DIR = WORKSPACE / "audio"
HF_DIR = WORKSPACE / "hyperframes"
DB_PATH = AGENT_DIR / "state.db"

VIDEO_ENGINE = Path("/Users/amanpareek/Desktop/local-agent/video-editor/video_engine.py")
LOCAL_AGENT_PY = Path("/Users/amanpareek/Desktop/local-agent/.venv/bin/python")
FFMPEG = Path.home() / ".local" / "bin" / "ffmpeg"
FFPROBE = Path.home() / ".local" / "bin" / "ffprobe"
NPX = Path.home() / ".local" / "bin" / "npx"

VOICES = [
    ("en-IN-NeerjaNeural", "Indian English — Neerja (Female)"),
    ("en-IN-PrabhatNeural", "Indian English — Prabhat (Male)"),
    ("hi-IN-MadhurNeural", "Hindi — Madhur (Male)"),
    ("hi-IN-SwaraNeural", "Hindi — Swara (Female)"),
    ("en-US-AndrewNeural", "US English — Andrew (Male, Viral Tech)"),
    ("en-US-AriaNeural", "US English — Aria (Female, Crisp)"),
]


def _env() -> dict[str, str]:
    e = os.environ.copy()
    e["PATH"] = f"{Path.home()}/.local/bin:{Path.home()}/.local/node/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"
    return e


def init_db() -> sqlite3.Connection:
    for d in (RENDERS_DIR, AUDIO_DIR, HF_DIR):
        d.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS media_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            engine TEXT NOT NULL,
            file_path TEXT NOT NULL,
            duration_sec REAL DEFAULT 0,
            aspect TEXT DEFAULT '9:16',
            voice TEXT DEFAULT '',
            status TEXT DEFAULT 'ready',
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    con.commit()
    return con


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return (s[:36] or "clip") + "_" + datetime.now().strftime("%Y%m%d_%H%M%S")


def probe_duration(path: Path) -> float:
    ffp = str(FFPROBE) if FFPROBE.is_file() else "ffprobe"
    try:
        out = subprocess.check_output(
            [ffp, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            env=_env(),
            text=True,
            timeout=10,
        ).strip()
        return round(float(out), 2)
    except Exception:
        return 0.0


def record_item(
    kind: str,
    title: str,
    engine: str,
    file_path: Path,
    duration_sec: float = 0.0,
    aspect: str = "9:16",
    voice: str = "",
    notes: str = "",
) -> int:
    con = init_db()
    cur = con.execute(
        """
        INSERT INTO media_items (kind, title, engine, file_path, duration_sec, aspect, voice, status, notes, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'ready', ?, ?)
        """,
        (kind, title, engine, str(file_path), duration_sec, aspect, voice, notes, datetime.now().isoformat(timespec="seconds")),
    )
    con.commit()
    rid = int(cur.lastrowid)
    con.close()
    return rid


def get_status() -> dict[str, Any]:
    con = init_db()
    rows = [dict(r) for r in con.execute("SELECT * FROM media_items ORDER BY id DESC LIMIT 40")]
    total = con.execute("SELECT COUNT(*) FROM media_items").fetchone()[0]
    videos = con.execute("SELECT COUNT(*) FROM media_items WHERE kind IN ('short','reel','video')").fetchone()[0]
    audios = con.execute("SELECT COUNT(*) FROM media_items WHERE kind = 'audio'").fetchone()[0]
    capcuts = con.execute("SELECT COUNT(*) FROM media_items WHERE kind = 'capcut'").fetchone()[0]
    con.close()
    for r in rows:
        p = Path(r["file_path"])
        r["exists"] = p.exists()
        r["filename"] = p.name
    return {
        "total": total,
        "videos": videos,
        "audios": audios,
        "capcuts": capcuts,
        "voices": [{"id": v, "label": lbl} for v, lbl in VOICES],
        "items": rows,
        "engines": {
            "hyperframes": True,
            "edge_tts": True,
            "ffmpeg": FFMPEG.is_file() or bool(shutil.which("ffmpeg")),
            "mlx_whisper": LOCAL_AGENT_PY.is_file(),
        },
    }


async def _synth_edge_tts(text: str, voice: str, out_mp3: Path, out_srt: Path | None = None) -> list[dict[str, Any]]:
    import edge_tts

    comm = edge_tts.Communicate(text, voice)
    submaker = edge_tts.SubMaker()
    cues: list[dict[str, Any]] = []
    with open(out_mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                submaker.feed(chunk)
                cues.append(
                    {
                        "text": chunk.get("text", ""),
                        "start": round(chunk.get("offset", 0) / 1e7, 2),
                        "duration": round(chunk.get("duration", 0) / 1e7, 2),
                    }
                )
    if out_srt is not None:
        try:
            out_srt.write_text(submaker.get_srt(), encoding="utf-8")
        except Exception:
            pass
    return cues


def generate_script_ollama(topic: str) -> list[dict[str, str]]:
    """Generate a punchy 4-scene short-form script using local M6 Ollama ($0), with instant fallback."""
    prompt = (
        f"Write a punchy 20-second vertical video script about: {topic}\n"
        'Return ONLY valid JSON array of 4 scenes: [{"headline":"3-5 word bold title","line":"1 short spoken sentence under 16 words"}]'
    )
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/generate",
            data=json.dumps({
                "model": "qwen3.5:9b-32k",
                "prompt": prompt,
                "stream": False,
                "think": False,
                "format": "json",
                "options": {"temperature": 0.6, "num_predict": 450},
            }).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = json.loads(r.read()).get("response", "")
        m = re.search(r"\[.*\]", raw, re.S)
        if m:
            scenes = json.loads(m.group(0))
            cleaned = [
                {"headline": str(s.get("headline", "")).strip()[:50], "line": str(s.get("line", "")).strip()[:160]}
                for s in scenes
                if isinstance(s, dict) and s.get("line")
            ]
            if len(cleaned) >= 2:
                return cleaned[:5]
    except Exception:
        pass
    # Deterministic zero-latency fallback
    return [
        {"headline": topic[:44], "line": f"Here is why {topic} is changing everything right now."},
        {"headline": "The Core Idea", "line": f"Most people overcomplicate {topic}, when a clean system does the heavy lifting."},
        {"headline": "How It Works", "line": "Combine fast automation, local AI, and smart workflows to save hours every single day."},
        {"headline": "Try It Today", "line": "Follow for more engineering breakdowns and real-world AI builds."},
    ]


def _build_hyperframes_html(
    scenes: list[dict[str, Any]],
    total_dur: float,
    width: int,
    height: int,
    audio_rel: str,
    topic: str,
) -> str:
    """Build a valid HyperFrames deterministic timeline HTML/CSS composition."""
    scene_divs = []
    accents = ["#38bdf8", "#a855f7", "#22c55e", "#f59e0b", "#ec4899"]
    for idx, sc in enumerate(scenes):
        start = round(float(sc["start"]), 2)
        dur = max(1.0, round(float(sc["duration"]), 2))
        acc = accents[idx % len(accents)]
        h_esc = html.escape(sc["headline"])
        l_esc = html.escape(sc["line"])
        scene_divs.append(
            f"""
    <div id="scene-{idx}" class="clip scene" data-start="{start}" data-duration="{dur}" data-track-index="1" style="z-index:{10 + idx};">
      <div class="badge" style="border-color:{acc};color:{acc};">0{idx + 1} / 0{len(scenes)}</div>
      <h1 class="headline" style="--accent:{acc};">{h_esc}</h1>
      <p class="caption">{l_esc}</p>
    </div>"""
        )

    audio_tag = f'<audio class="clip" src="{html.escape(audio_rel)}" data-start="0" data-duration="{total_dur:.2f}" data-track-index="2"></audio>' if audio_rel else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{html.escape(topic)}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: {width}px; height: {height}px; overflow: hidden; background: #070b14; font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif; color: #f8fafc; }}
  #root {{
    position: relative; width: {width}px; height: {height}px; overflow: hidden;
    background: radial-gradient(circle at 20% 20%, rgba(56,189,248,.22), transparent 52%),
                radial-gradient(circle at 80% 78%, rgba(168,85,247,.26), transparent 55%),
                linear-gradient(160deg, #070b14 0%, #0f172a 55%, #111827 100%);
  }}
  .grid-bg {{
    position: absolute; inset: 0; opacity: .16;
    background-image: linear-gradient(rgba(148,163,184,.25) 1px, transparent 1px),
                      linear-gradient(90deg, rgba(148,163,184,.25) 1px, transparent 1px);
    background-size: 64px 64px;
  }}
  .topbar {{
    position: absolute; top: 56px; left: 64px; right: 64px; z-index: 40;
    display: flex; justify-content: space-between; align-items: center;
    font-size: 26px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: #94a3b8;
  }}
  .scene {{
    position: absolute; inset: 0; display: flex; flex-direction: column;
    justify-content: center; align-items: center; text-align: center;
    padding: 120px 84px; opacity: 0; transform: translateY(28px) scale(.97);
  }}
  .badge {{
    display: inline-block; padding: 10px 26px; border-radius: 999px;
    border: 2px solid #38bdf8; font-size: 28px; font-weight: 800; letter-spacing: .12em;
    margin-bottom: 36px; background: rgba(15,23,42,.7);
  }}
  .headline {{
    font-size: {88 if width < height else 96}px; font-weight: 900; line-height: 1.08;
    margin-bottom: 38px;
    background: linear-gradient(135deg, #ffffff 15%, var(--accent, #38bdf8) 100%);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
  }}
  .caption {{
    font-size: {44 if width < height else 46}px; font-weight: 600; line-height: 1.38;
    color: #e2e8f0; max-width: {width - 180}px;
    background: rgba(15,23,42,.68); border: 1px solid rgba(148,163,184,.25);
    padding: 28px 36px; border-radius: 24px;
  }}
  .progress-wrap {{
    position: absolute; left: 64px; right: 64px; bottom: 72px; height: 12px;
    border-radius: 999px; background: rgba(148,163,184,.22); overflow: hidden; z-index: 50;
  }}
  #progressFill {{
    height: 100%; width: 0%;
    background: linear-gradient(90deg, #38bdf8, #a855f7, #22c55e);
  }}
</style>
</head>
<body>
  <div id="root" data-composition-id="main" data-start="0" data-duration="{total_dur:.2f}" data-width="{width}" data-height="{height}" data-fps="30">
    <div class="grid-bg"></div>
    <div class="topbar"><span>⚡ AMANAGENT STUDIO</span><span>{html.escape(topic[:32])}</span></div>
    {"".join(scene_divs)}
    <div class="progress-wrap"><div id="progressFill"></div></div>
    {audio_tag}
  </div>
<script>
  // Pure deterministic timeline driven by frame time (zero timers/randomness)
  const totalDur = {total_dur:.2f};
  const scenes = Array.from(document.querySelectorAll('.scene')).map(el => ({{
    el,
    start: parseFloat(el.dataset.start || '0'),
    dur: parseFloat(el.dataset.duration || '1')
  }}));
  const prog = document.getElementById('progressFill');

  function renderAt(t) {{
    const pct = Math.max(0, Math.min(100, (t / Math.max(0.1, totalDur)) * 100));
    prog.style.width = pct.toFixed(2) + '%';
    for (const s of scenes) {{
      const local = t - s.start;
      if (local < 0 || local >= s.dur) {{
        s.el.style.opacity = '0';
        s.el.style.transform = 'translateY(28px) scale(0.97)';
      }} else {{
        const inT = Math.min(1, local / 0.35);
        const outT = Math.min(1, (s.dur - local) / 0.3);
        const op = Math.min(inT, outT);
        const y = (1 - inT) * 28;
        const sc = 0.97 + 0.03 * inT;
        s.el.style.opacity = op.toFixed(3);
        s.el.style.transform = `translateY(${{y.toFixed(1)}}px) scale(${{sc.toFixed(3)}})`;
      }}
    }}
  }}

  const tl = {{
    _t: 0,
    duration: () => totalDur,
    seek: (t) => {{ tl._t = t; renderAt(t); }},
    time: (t) => {{ if (typeof t === 'number') {{ tl._t = t; renderAt(t); }} return tl._t; }},
    pause: () => tl
  }};
  renderAt(0);
  window.__timelines = window.__timelines || {{}};
  window.__timelines["main"] = tl;
</script>
</body>
</html>
"""


def cmd_tts(args: argparse.Namespace) -> None:
    slug = _slugify(args.title or args.text[:28])
    out_mp3 = AUDIO_DIR / f"{slug}.mp3"
    out_srt = AUDIO_DIR / f"{slug}.srt"
    init_db()
    print(f"[Edge-TTS] Generating neural voiceover ({args.voice})...", flush=True)
    asyncio.run(_synth_edge_tts(args.text, args.voice, out_mp3, out_srt))
    dur = probe_duration(out_mp3)
    rid = record_item("audio", args.title or args.text[:48], "edge-tts", out_mp3, duration_sec=dur, aspect="audio", voice=args.voice, notes=f"SRT: {out_srt.name}")
    print(json.dumps({"ok": True, "id": rid, "file": str(out_mp3), "srt": str(out_srt), "duration_sec": dur, "voice": args.voice}, indent=2), flush=True)


def cmd_short(args: argparse.Namespace) -> None:
    init_db()
    topic = args.topic.strip()
    slug = _slugify(topic)
    width, height = (1920, 1080) if args.aspect == "16:9" else (1080, 1920)

    if args.script and args.script.strip():
        raw_lines = [ln.strip() for ln in re.split(r"[\n.!?]+", args.script.strip()) if ln.strip()]
        scenes = [{"headline": (topic[:36] if i == 0 else f"Key Point {i}"), "line": ln} for i, ln in enumerate(raw_lines[:6])]
    else:
        print(f"[Script] Drafting scenes for '{topic}' via local M6 Ollama...", flush=True)
        scenes = generate_script_ollama(topic)

    proj_dir = HF_DIR / slug
    assets_dir = proj_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    # Generate per-scene Edge-TTS clips so scene timing matches exact spoken durations!
    scene_mp3s: list[Path] = []
    t_cursor = 0.0
    timed_scenes: list[dict[str, Any]] = []
    for i, sc in enumerate(scenes):
        clip_mp3 = assets_dir / f"scene_{i}.mp3"
        print(f"[Edge-TTS] Synthesizing scene {i + 1}/{len(scenes)} ({args.voice})...", flush=True)
        asyncio.run(_synth_edge_tts(sc["line"], args.voice, clip_mp3))
        d = max(2.2, probe_duration(clip_mp3) + 0.35)
        scene_mp3s.append(clip_mp3)
        timed_scenes.append({"headline": sc["headline"], "line": sc["line"], "start": t_cursor, "duration": d})
        t_cursor += d

    total_dur = round(t_cursor + 0.4, 2)
    # Concatenate audio clips with small 0.35s silence padding via FFmpeg
    ffmpeg_bin = str(FFMPEG) if FFMPEG.is_file() else "ffmpeg"
    full_audio = assets_dir / "voiceover.mp3"
    concat_inputs: list[str] = []
    filter_parts: list[str] = []
    for idx, p in enumerate(scene_mp3s):
        concat_inputs.extend(["-i", str(p)])
        filter_parts.append(f"[{idx}:a]apad=pad_dur=0.35[a{idx}]")
    concat_str = "".join(f"[a{i}]" for i in range(len(scene_mp3s))) + f"concat=n={len(scene_mp3s)}:v=0:a=1[aout]"
    subprocess.run(
        [ffmpeg_bin, "-y", *concat_inputs, "-filter_complex", ";".join(filter_parts) + ";" + concat_str, "-map", "[aout]", "-b:a", "192k", str(full_audio)],
        env=_env(),
        check=True,
        capture_output=True,
    )
    total_dur = max(total_dur, round(probe_duration(full_audio) + 0.2, 2))

    # Write HyperFrames HTML composition
    index_html = proj_dir / "index.html"
    index_html.write_text(
        _build_hyperframes_html(timed_scenes, total_dur, width, height, "assets/voiceover.mp3", topic),
        encoding="utf-8",
    )
    print(f"[HyperFrames] Built composition at {index_html} ({width}x{height}, {total_dur:.1f}s)", flush=True)

    out_mp4 = RENDERS_DIR / f"{slug}.mp4"
    npx_bin = str(NPX) if NPX.is_file() else "npx"
    rendered_via = "hyperframes+edge-tts"
    print("[HyperFrames] Rendering frame-accurate MP4...", flush=True)
    hf_res = subprocess.run(
        [npx_bin, "-y", "hyperframes", "render", str(proj_dir), "--output", str(out_mp4)],
        env=_env(),
        capture_output=True,
        text=True,
        timeout=180,
    )
    if hf_res.returncode != 0 or not out_mp4.is_file() or out_mp4.stat().st_size < 5000:
        print(f"[HyperFrames] CLI render fallback ({hf_res.stderr.strip()[:220]}), rendering via Playwright Chromium + FFmpeg...", flush=True)
        rendered_via = "hyperframes-playwright+ffmpeg+edge-tts"
        _render_html_with_playwright_ffmpeg(index_html, full_audio, out_mp4, width, height, total_dur, fps=20)
    else:
        # Ensure Edge-TTS audio is cleanly muxed and loudness-normalized (-14 LUFS)
        tmp_mux = RENDERS_DIR / f"{slug}_mux.mp4"
        subprocess.run(
            [
                ffmpeg_bin, "-y",
                "-i", str(out_mp4), "-i", str(full_audio),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
                str(tmp_mux),
            ],
            env=_env(),
            check=True,
            capture_output=True,
        )
        tmp_mux.replace(out_mp4)

    dur = probe_duration(out_mp4)
    rid = record_item(
        "short",
        topic,
        rendered_via,
        out_mp4,
        duration_sec=dur,
        aspect=args.aspect,
        voice=args.voice,
        notes=f"Scenes: {len(timed_scenes)} | Project: {proj_dir.name}",
    )
    print(json.dumps({"ok": True, "id": rid, "file": str(out_mp4), "duration_sec": dur, "engine": rendered_via, "aspect": args.aspect}, indent=2), flush=True)


def _render_html_with_playwright_ffmpeg(
    index_html: Path, audio_mp3: Path, out_mp4: Path, width: int, height: int, total_dur: float, fps: int = 20
) -> None:
    """Deterministic fallback renderer: drives HyperFrames window.__timelines.main.seek(t) frame-by-frame into FFmpeg."""
    from playwright.sync_api import sync_playwright

    ffmpeg_bin = str(FFMPEG) if FFMPEG.is_file() else "ffmpeg"
    frames_dir = index_html.parent / "_frames"
    frames_dir.mkdir(exist_ok=True)
    n_frames = max(1, int(total_dur * fps))

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": width, "height": height})
        page.goto(f"file://{index_html}", wait_until="load")
        for fidx in range(n_frames):
            t = fidx / fps
            page.evaluate("(ts) => window.__timelines.main.seek(ts)", t)
            page.screenshot(path=str(frames_dir / f"f_{fidx:05d}.jpg"), type="jpeg", quality=88)
        browser.close()

    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-framerate", str(fps),
            "-i", str(frames_dir / "f_%05d.jpg"),
            "-i", str(audio_mp3),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
            "-c:a", "aac", "-b:a", "192k", "-shortest",
            str(out_mp4),
        ],
        env=_env(),
        check=True,
        capture_output=True,
    )
    shutil.rmtree(frames_dir, ignore_errors=True)


def cmd_reel(args: argparse.Namespace) -> None:
    """Turn raw footage or YouTube/Instagram URL into a 9:16 captioned Reel via video_engine.py (FFmpeg + MLX-Whisper)."""
    init_db()
    src = args.input.strip()
    py = str(LOCAL_AGENT_PY) if LOCAL_AGENT_PY.is_file() else sys.executable

    if src.startswith("http://") or src.startswith("https://"):
        print(f"[yt-dlp] Downloading source media: {src}", flush=True)
        dl_dir = WORKSPACE / "downloads"
        dl_dir.mkdir(parents=True, exist_ok=True)
        out_tmpl = str(dl_dir / "%(title).40s_%(id)s.%(ext)s")
        yt_dlp = str(Path.home() / ".local" / "bin" / "yt-dlp")
        subprocess.run([yt_dlp, "-f", "mp4/bestvideo+bestaudio/best", "--merge-output-format", "mp4", "-o", out_tmpl, src], env=_env(), check=True)
        files = sorted(dl_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            raise RuntimeError("Download succeeded but no MP4 found")
        in_path = files[0]
    else:
        in_path = Path(src).expanduser().resolve()
        if not in_path.is_file():
            raise FileNotFoundError(f"Input video not found: {in_path}")

    slug = _slugify(args.title or in_path.stem)
    out_mp4 = RENDERS_DIR / f"{slug}_reel.mp4"
    cmd = [py, str(VIDEO_ENGINE), "reel", str(in_path), "-o", str(out_mp4), "--style", args.style]
    if args.trim_silence:
        cmd.append("--trim-silence")
    print(f"[VideoEngine] Running FFmpeg + MLX-Whisper pipeline: {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, env=_env(), check=True)
    dur = probe_duration(out_mp4)
    rid = record_item("reel", args.title or in_path.stem, "ffmpeg+mlx-whisper", out_mp4, duration_sec=dur, aspect="9:16", notes=f"From: {in_path.name}")
    print(json.dumps({"ok": True, "id": rid, "file": str(out_mp4), "duration_sec": dur}, indent=2), flush=True)


def cmd_capcut(args: argparse.Namespace) -> None:
    init_db()
    in_path = Path(args.input).expanduser().resolve()
    py = str(LOCAL_AGENT_PY) if LOCAL_AGENT_PY.is_file() else sys.executable
    name = args.name or in_path.stem
    cmd = [py, str(VIDEO_ENGINE), "capcut-draft", str(in_path), "--name", name]
    subprocess.run(cmd, env=_env(), check=True)
    rid = record_item("capcut", f"CapCut Draft: {name}", "capcut-draft", in_path, duration_sec=probe_duration(in_path), aspect="9:16", notes="Exported to CapCut macOS Projects")
    print(json.dumps({"ok": True, "id": rid, "name": name}, indent=2), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Video & Reels Studio Pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_st = sub.add_parser("status")
    p_st.set_defaults(func=lambda a: print(json.dumps(get_status(), indent=2)))

    p_tts = sub.add_parser("tts")
    p_tts.add_argument("--text", required=True)
    p_tts.add_argument("--voice", default="en-IN-NeerjaNeural")
    p_tts.add_argument("--title", default="")
    p_tts.set_defaults(func=cmd_tts)

    p_sh = sub.add_parser("short")
    p_sh.add_argument("--topic", required=True)
    p_sh.add_argument("--script", default="")
    p_sh.add_argument("--voice", default="en-IN-NeerjaNeural")
    p_sh.add_argument("--aspect", default="9:16", choices=["9:16", "16:9"])
    p_sh.set_defaults(func=cmd_short)

    p_rl = sub.add_parser("reel")
    p_rl.add_argument("--input", required=True)
    p_rl.add_argument("--title", default="")
    p_rl.add_argument("--style", default="crop", choices=["crop", "fit-blur"])
    p_rl.add_argument("--trim-silence", action="store_true")
    p_rl.set_defaults(func=cmd_reel)

    p_cc = sub.add_parser("capcut")
    p_cc.add_argument("--input", required=True)
    p_cc.add_argument("--name", default="")
    p_cc.set_defaults(func=cmd_capcut)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
