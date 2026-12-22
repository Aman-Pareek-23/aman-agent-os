#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
Local AI Video Editing & CapCut Engine for Apple Silicon (macOS arm64).

Zero paid APIs, deterministic-first:
  - inspect       : ffprobe video/audio stream metadata
  - cut-silence   : FFmpeg silencedetect rough-cut (removes dead air with smooth margins)
  - transcribe    : Apple M-series MLX GPU Whisper word-level transcription -> JSON, SRT, Hormozi ASS karaoke
  - reel          : 16:9 -> 9:16 vertical Reel/Short (crop or fit-blur, -14 LUFS loudnorm, optional silence-cut & animated captions)
  - highlights    : Local Ollama picks best viral hook timestamps from transcript -> slices & renders clips
  - capcut-draft  : One-way CapCut macOS draft generator (~/Movies/CapCut/User Data/Projects/com.lveditor.draft/<uuid>/)
  - download      : Download source video via yt-dlp
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

LOCAL_BIN = Path.home() / ".local" / "bin"
FFMPEG = str(LOCAL_BIN / "ffmpeg") if (LOCAL_BIN / "ffmpeg").is_file() else (shutil.which("ffmpeg") or "ffmpeg")
FFPROBE = str(LOCAL_BIN / "ffprobe") if (LOCAL_BIN / "ffprobe").is_file() else (shutil.which("ffprobe") or "ffprobe")
YT_DLP = str(LOCAL_BIN / "yt-dlp") if (LOCAL_BIN / "yt-dlp").is_file() else (shutil.which("yt-dlp") or "yt-dlp")

CAPCUT_DRAFTS_DIR = Path.home() / "Movies" / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft"
DEFAULT_WHISPER_MODEL = "mlx-community/whisper-small-mlx"


def _run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PATH"] = f"{LOCAL_BIN}:/usr/local/bin:/usr/bin:/bin:{env.get('PATH', '')}"
    return subprocess.run(cmd, capture_output=True, text=True, check=check, env=env)


def probe_video(video_path: Path) -> dict[str, Any]:
    res = _run(
        [
            FFPROBE,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ]
    )
    raw = json.loads(res.stdout)
    v_stream = next((s for s in raw.get("streams", []) if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in raw.get("streams", []) if s.get("codec_type") == "audio"), {})
    fmt = raw.get("format", {})
    fps_str = v_stream.get("r_frame_rate", "30/1")
    try:
        num, den = fps_str.split("/")
        fps = round(float(num) / max(float(den), 1.0), 2)
    except Exception:
        fps = 30.0
    return {
        "path": str(video_path.resolve()),
        "duration_sec": round(float(fmt.get("duration", 0.0)), 3),
        "size_mb": round(int(fmt.get("size", 0)) / (1024 * 1024), 2),
        "width": int(v_stream.get("width", 0)),
        "height": int(v_stream.get("height", 0)),
        "fps": fps,
        "video_codec": v_stream.get("codec_name", ""),
        "audio_codec": a_stream.get("codec_name", ""),
        "sample_rate": int(a_stream.get("sample_rate", 0)) if a_stream.get("sample_rate") else 0,
        "has_audio": bool(a_stream),
    }


def detect_speech_segments(
    video_path: Path,
    noise_db: float = -32.0,
    min_silence: float = 0.45,
    margin: float = 0.15,
) -> tuple[list[tuple[float, float]], float]:
    info = probe_video(video_path)
    duration = info["duration_sec"]
    if duration <= 0:
        return [], 0.0

    res = _run(
        [
            FFMPEG,
            "-hide_banner",
            "-i",
            str(video_path),
            "-af",
            f"silencedetect=noise={noise_db}dB:d={min_silence}",
            "-f",
            "null",
            "-",
        ],
        check=False,
    )
    stderr = res.stderr
    starts = [float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", stderr)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([0-9.]+)", stderr)]

    silences: list[tuple[float, float]] = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else duration
        silences.append((max(0.0, s), min(duration, e)))

    if not silences:
        return [(0.0, duration)], duration

    # Invert silences into speech segments, expanding each speech segment by `margin`
    speech: list[tuple[float, float]] = []
    cursor = 0.0
    for s, e in silences:
        if s > cursor + 0.05:
            speech.append((max(0.0, cursor - margin), min(duration, s + margin)))
        cursor = e
    if duration > cursor + 0.05:
        speech.append((max(0.0, cursor - margin), duration))

    # Merge overlapping segments
    merged: list[tuple[float, float]] = []
    for s, e in speech:
        if not merged or s > merged[-1][1]:
            merged.append((round(s, 3), round(e, 3)))
        else:
            merged[-1] = (merged[-1][0], round(max(merged[-1][1], e), 3))

    return merged, duration


def cut_silence_video(
    video_path: Path,
    output_path: Path,
    noise_db: float = -32.0,
    min_silence: float = 0.45,
    margin: float = 0.15,
) -> dict[str, Any]:
    segments, orig_dur = detect_speech_segments(video_path, noise_db, min_silence, margin)
    info = probe_video(video_path)
    if not segments:
        shutil.copy2(video_path, output_path)
        return {"input_duration": orig_dur, "output_duration": orig_dur, "segments": 1, "saved_sec": 0.0}

    filter_parts: list[str] = []
    concat_inputs: list[str] = []
    for idx, (s, e) in enumerate(segments):
        filter_parts.append(f"[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS[v{idx}]")
        if info["has_audio"]:
            filter_parts.append(f"[0:a]atrim=start={s}:end={e},asetpts=PTS-STARTPTS[a{idx}]")
            concat_inputs.append(f"[v{idx}][a{idx}]")
        else:
            concat_inputs.append(f"[v{idx}]")

    if info["has_audio"]:
        filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(segments)}:v=1:a=1[vout][aout]")
        map_args = ["-map", "[vout]", "-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    else:
        filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(segments)}:v=1:a=0[vout]")
        map_args = ["-map", "[vout]"]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            FFMPEG,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video_path),
            "-filter_complex",
            ";".join(filter_parts),
            *map_args,
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    out_info = probe_video(output_path)
    return {
        "input_duration": orig_dur,
        "output_duration": out_info["duration_sec"],
        "segments_kept": len(segments),
        "saved_sec": round(max(0.0, orig_dur - out_info["duration_sec"]), 2),
        "output": str(output_path.resolve()),
    }


def _fmt_srt_time(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _fmt_ass_time(sec: float) -> str:
    cs = int(round(max(0.0, sec) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def write_srt_and_hormozi_ass(
    words: list[dict[str, Any]],
    srt_path: Path,
    ass_path: Path,
    words_per_chunk: int = 3,
    play_res_x: int = 1080,
    play_res_y: int = 1920,
) -> None:
    """Write standard SRT + Hormozi-style animated word-pop ASS subtitles."""
    # Group words into punchy 3-word chunks
    chunks: list[list[dict[str, Any]]] = []
    for i in range(0, len(words), words_per_chunk):
        chunk = [w for w in words[i : i + words_per_chunk] if str(w.get("word", "")).strip()]
        if chunk:
            chunks.append(chunk)

    # 1. Standard SRT
    srt_lines: list[str] = []
    for idx, ch in enumerate(chunks, 1):
        start = float(ch[0]["start"])
        end = max(float(ch[-1]["end"]), start + 0.25)
        text = " ".join(str(w["word"]).strip() for w in ch)
        srt_lines.append(f"{idx}\n{_fmt_srt_time(start)} --> {_fmt_srt_time(end)}\n{text}\n")
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")

    # 2. Hormozi-style ASS (active word highlights bright yellow & scales up slightly)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_res_x}
PlayResY: {play_res_y}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Hormozi,Arial Black,76,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,3,2,60,60,340,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    for ch in chunks:
        for active_idx, active_w in enumerate(ch):
            ws = float(active_w["start"])
            we = max(float(active_w["end"]), ws + 0.12)
            # Prevent overlap with next word
            if active_idx + 1 < len(ch):
                we = min(we, max(ws + 0.08, float(ch[active_idx + 1]["start"])))
            parts: list[str] = []
            for j, w in enumerate(ch):
                word_txt = str(w["word"]).strip().upper().replace("{", "").replace("}", "")
                if j == active_idx:
                    parts.append(r"{\c&H0000FFFF&\fscx112\fscy112}" + word_txt + r"{\c&H00FFFFFF&\fscx100\fscy100}")
                else:
                    parts.append(word_txt)
            line_text = " ".join(parts)
            events.append(f"Dialogue: 0,{_fmt_ass_time(ws)},{_fmt_ass_time(we)},Hormozi,,0,0,0,,{line_text}")

    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def transcribe_video(
    video_path: Path,
    model_repo: str = DEFAULT_WHISPER_MODEL,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    import mlx_whisper

    out_dir = out_dir or video_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = video_path.stem

    # Ensure ffmpeg is on PATH for mlx_whisper's audio loader
    os.environ["PATH"] = f"{LOCAL_BIN}:/usr/local/bin:/usr/bin:/bin:{os.environ.get('PATH', '')}"

    t0 = time.time()
    result = mlx_whisper.transcribe(
        str(video_path),
        path_or_hf_repo=model_repo,
        word_timestamps=True,
    )
    elapsed = round(time.time() - t0, 2)

    words: list[dict[str, Any]] = []
    for seg in result.get("segments", []):
        for w in seg.get("words", []) or []:
            words.append(
                {
                    "word": str(w.get("word", "")).strip(),
                    "start": round(float(w.get("start", seg.get("start", 0.0))), 3),
                    "end": round(float(w.get("end", seg.get("end", 0.0))), 3),
                }
            )
        if not seg.get("words") and seg.get("text", "").strip():
            words.append(
                {
                    "word": seg["text"].strip(),
                    "start": round(float(seg.get("start", 0.0)), 3),
                    "end": round(float(seg.get("end", 0.0)), 3),
                }
            )

    words_json = out_dir / f"{stem}_words.json"
    srt_path = out_dir / f"{stem}.srt"
    ass_path = out_dir / f"{stem}.ass"

    words_json.write_text(
        json.dumps({"text": result.get("text", "").strip(), "language": result.get("language", ""), "words": words}, indent=2),
        encoding="utf-8",
    )
    write_srt_and_hormozi_ass(words, srt_path, ass_path)

    return {
        "text": result.get("text", "").strip(),
        "language": result.get("language", ""),
        "word_count": len(words),
        "elapsed_sec": elapsed,
        "words_json": str(words_json.resolve()),
        "srt": str(srt_path.resolve()),
        "ass": str(ass_path.resolve()),
    }


def render_vertical_reel(
    video_path: Path,
    output_path: Path,
    style: str = "crop",
    trim_silence: bool = False,
    burn_captions: bool = True,
    whisper_model: str = DEFAULT_WHISPER_MODEL,
) -> dict[str, Any]:
    work_video = video_path
    silence_report = None
    tmp_files: list[Path] = []

    if trim_silence:
        tmp_cut = output_path.with_name(output_path.stem + "_nosilence.mp4")
        silence_report = cut_silence_video(video_path, tmp_cut)
        work_video = tmp_cut
        tmp_files.append(tmp_cut)

    transcribe_report = None
    ass_path: Path | None = None
    if burn_captions:
        transcribe_report = transcribe_video(work_video, model_repo=whisper_model, out_dir=output_path.parent)
        ass_path = Path(transcribe_report["ass"])

    # Build 9:16 (1080x1920) filtergraph
    if style == "fit-blur":
        vf_base = (
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:5[bg];"
            "[0:v]scale=1080:1920:force_original_aspect_ratio=decrease[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2"
        )
        complex_mode = True
    else:
        vf_base = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
        complex_mode = False

    if ass_path and ass_path.is_file():
        # Escape colons/backslashes for FFmpeg libass filter
        esc_ass = str(ass_path.resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
        sub_filter = f"ass='{esc_ass}'"
    else:
        sub_filter = ""

    info = probe_video(work_video)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(work_video)]

    if complex_mode:
        fc = vf_base + (f",{sub_filter}[vout]" if sub_filter else "[vout]")
        cmd += ["-filter_complex", fc, "-map", "[vout]"]
        if info["has_audio"]:
            cmd += ["-map", "0:a", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
    else:
        vf = vf_base + (f",{sub_filter}" if sub_filter else "")
        cmd += ["-vf", vf]
        if info["has_audio"]:
            cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]

    cmd += ["-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p"]
    if info["has_audio"]:
        cmd += ["-c:a", "aac", "-b:a", "192k"]
    cmd += ["-movflags", "+faststart", str(output_path)]

    _run(cmd)
    for tf in tmp_files:
        tf.unlink(missing_ok=True)

    out_info = probe_video(output_path)
    return {
        "output": str(output_path.resolve()),
        "resolution": f"{out_info['width']}x{out_info['height']}",
        "duration_sec": out_info["duration_sec"],
        "size_mb": out_info["size_mb"],
        "silence_cut": silence_report,
        "transcription": transcribe_report,
    }


def _parse_srt(srt_path: Path) -> list[dict[str, Any]]:
    text = srt_path.read_text(encoding="utf-8")
    blocks = re.split(r"\n\s*\n", text.strip())
    items: list[dict[str, Any]] = []
    time_re = re.compile(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)")
    for b in blocks:
        lines = [l.strip() for l in b.splitlines() if l.strip()]
        if len(lines) < 3:
            continue
        m = time_re.search(lines[1])
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, m.groups())
        start_us = ((h1 * 3600 + m1 * 60 + s1) * 1000 + ms1) * 1000
        end_us = ((h2 * 3600 + m2 * 60 + s2) * 1000 + ms2) * 1000
        items.append({"start_us": start_us, "duration_us": max(100000, end_us - start_us), "text": " ".join(lines[2:])})
    return items


def generate_capcut_mac_draft(
    video_path: Path,
    project_name: str,
    srt_path: Path | None = None,
    width: int = 1080,
    height: int = 1920,
    drafts_root: Path = CAPCUT_DRAFTS_DIR,
) -> dict[str, Any]:
    """
    Generate a clean, unencrypted CapCut International macOS draft folder
    compatible with ~/Movies/CapCut/User Data/Projects/com.lveditor.draft/<uuid>/.
    """
    info = probe_video(video_path)
    duration_us = max(1_000_000, int(round(info["duration_sec"] * 1_000_000)))
    draft_id = str(uuid.uuid4()).upper()
    draft_dir = drafts_root / draft_id
    draft_dir.mkdir(parents=True, exist_ok=True)

    video_mat_id = str(uuid.uuid4()).upper()
    video_seg_id = str(uuid.uuid4()).upper()
    video_track_id = str(uuid.uuid4()).upper()

    materials_videos = [
        {
            "id": video_mat_id,
            "type": "video",
            "path": str(video_path.resolve()),
            "material_name": video_path.name,
            "width": info["width"] or width,
            "height": info["height"] or height,
            "duration": duration_us,
            "has_audio": info["has_audio"],
        }
    ]
    tracks: list[dict[str, Any]] = [
        {
            "id": video_track_id,
            "type": "video",
            "attribute": 0,
            "flag": 0,
            "segments": [
                {
                    "id": video_seg_id,
                    "material_id": video_mat_id,
                    "source_timerange": {"start": 0, "duration": duration_us},
                    "target_timerange": {"start": 0, "duration": duration_us},
                    "speed": 1.0,
                    "volume": 1.0,
                    "visible": True,
                }
            ],
        }
    ]

    materials_texts: list[dict[str, Any]] = []
    if srt_path and srt_path.is_file():
        sub_items = _parse_srt(srt_path)
        text_segments: list[dict[str, Any]] = []
        for item in sub_items:
            tid = str(uuid.uuid4()).upper()
            sid = str(uuid.uuid4()).upper()
            text_payload = json.dumps(
                {
                    "text": item["text"],
                    "styles": [{"fill": {"content": {"solid": {"color": [1.0, 1.0, 1.0]}}}, "size": 9.0, "bold": True}],
                }
            )
            materials_texts.append({"id": tid, "type": "subtitle", "content": text_payload})
            text_segments.append(
                {
                    "id": sid,
                    "material_id": tid,
                    "target_timerange": {"start": item["start_us"], "duration": item["duration_us"]},
                    "visible": True,
                }
            )
        if text_segments:
            tracks.append({"id": str(uuid.uuid4()).upper(), "type": "text", "attribute": 0, "flag": 0, "segments": text_segments})

    now_us = int(time.time() * 1_000_000)
    draft_content = {
        "id": draft_id,
        "name": project_name,
        "fps": info["fps"] or 30.0,
        "duration": duration_us,
        "canvas_config": {"width": width, "height": height, "ratio": "9:16" if height > width else "16:9"},
        "platform": {"app_id": 359289, "app_source": "cc", "app_version": "6.0.0", "os": "mac", "os_version": "15.0"},
        "materials": {
            "videos": materials_videos,
            "audios": [],
            "texts": materials_texts,
            "stickers": [],
            "effects": [],
            "transitions": [],
        },
        "tracks": tracks,
        "create_time": now_us,
        "update_time": now_us,
    }

    draft_meta = {
        "draft_id": draft_id,
        "draft_name": project_name,
        "draft_fold_path": str(draft_dir),
        "draft_root_path": str(drafts_root),
        "tm_draft_create": now_us,
        "tm_draft_modified": now_us,
        "tm_duration": duration_us,
    }

    (draft_dir / "draft_content.json").write_text(json.dumps(draft_content, indent=2), encoding="utf-8")
    (draft_dir / "draft_info.json").write_text(json.dumps(draft_content, indent=2), encoding="utf-8")
    (draft_dir / "draft_meta_info.json").write_text(json.dumps(draft_meta, indent=2), encoding="utf-8")

    return {
        "draft_id": draft_id,
        "draft_dir": str(draft_dir),
        "tracks": len(tracks),
        "subtitle_segments": len(materials_texts),
        "duration_sec": round(duration_us / 1_000_000, 2),
    }


def find_highlights_with_ollama(
    words_json_path: Path,
    model: str = "qwen3.5:9b-32k",
    max_clips: int = 3,
) -> list[dict[str, Any]]:
    data = json.loads(words_json_path.read_text(encoding="utf-8"))
    words = data.get("words", [])
    if not words:
        return []
    # Compact timestamped transcript lines (every ~8 words)
    lines: list[str] = []
    for i in range(0, len(words), 8):
        chunk = words[i : i + 8]
        s = chunk[0]["start"]
        e = chunk[-1]["end"]
        txt = " ".join(w["word"] for w in chunk)
        lines.append(f"[{s:.1f}s - {e:.1f}s] {txt}")
    transcript = "\n".join(lines)[:12000]

    prompt = (
        f"Pick up to {max_clips} engaging highlight clips from this timestamped video transcript. "
        "Return ONLY valid JSON array of objects with keys: start (float seconds), end (float seconds), title (short string).\n\n"
        f"{transcript}"
    )
    resp = httpx.post(
        "http://127.0.0.1:11434/api/chat",
        json={
            "model": model,
            "stream": False,
            "think": False,
            "options": {"temperature": 0.2},
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=90.0,
    )
    resp.raise_for_status()
    content = resp.json().get("message", {}).get("content", "")
    m = re.search(r"\[.*\]", content, flags=re.DOTALL)
    if not m:
        return []
    clips = json.loads(m.group(0))
    return [c for c in clips if isinstance(c, dict) and "start" in c and "end" in c]


def main() -> None:
    parser = argparse.ArgumentParser(description="Local AI Video Editing & CapCut Engine (Apple Silicon)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect video/audio streams with ffprobe")
    p_ins.add_argument("video", type=Path)
    p_ins.set_defaults(func=lambda a: print(json.dumps(probe_video(a.video), indent=2)))

    p_cut = sub.add_parser("cut-silence", help="Remove silent dead air via FFmpeg silencedetect")
    p_cut.add_argument("video", type=Path)
    p_cut.add_argument("-o", "--output", type=Path, required=True)
    p_cut.add_argument("--noise-db", type=float, default=-32.0)
    p_cut.add_argument("--min-silence", type=float, default=0.45)
    p_cut.add_argument("--margin", type=float, default=0.15)
    p_cut.set_defaults(func=lambda a: print(json.dumps(cut_silence_video(a.video, a.output, a.noise_db, a.min_silence, a.margin), indent=2)))

    p_tr = sub.add_parser("transcribe", help="Word-level GPU transcription via mlx-whisper -> JSON, SRT, Hormozi ASS")
    p_tr.add_argument("video", type=Path)
    p_tr.add_argument("--model", default=DEFAULT_WHISPER_MODEL)
    p_tr.add_argument("--out-dir", type=Path, default=None)
    p_tr.set_defaults(func=lambda a: print(json.dumps(transcribe_video(a.video, a.model, a.out_dir), indent=2)))

    p_reel = sub.add_parser("reel", help="Convert video into 9:16 vertical Reel/Short with loudnorm + animated captions")
    p_reel.add_argument("video", type=Path)
    p_reel.add_argument("-o", "--output", type=Path, required=True)
    p_reel.add_argument("--style", choices=["crop", "fit-blur"], default="crop")
    p_reel.add_argument("--trim-silence", action="store_true")
    p_reel.add_argument("--no-captions", action="store_true")
    p_reel.add_argument("--model", default=DEFAULT_WHISPER_MODEL)
    p_reel.set_defaults(
        func=lambda a: print(
            json.dumps(
                render_vertical_reel(a.video, a.output, a.style, a.trim_silence, not a.no_captions, a.model),
                indent=2,
            )
        )
    )

    p_cc = sub.add_parser("capcut-draft", help="Generate CapCut International macOS draft folder")
    p_cc.add_argument("video", type=Path)
    p_cc.add_argument("--name", default="AI_Edited_Project")
    p_cc.add_argument("--srt", type=Path, default=None)
    p_cc.add_argument("--width", type=int, default=1080)
    p_cc.add_argument("--height", type=int, default=1920)
    p_cc.add_argument("--drafts-root", type=Path, default=CAPCUT_DRAFTS_DIR)
    p_cc.set_defaults(
        func=lambda a: print(
            json.dumps(generate_capcut_mac_draft(a.video, a.name, a.srt, a.width, a.height, a.drafts_root), indent=2)
        )
    )

    p_hi = sub.add_parser("highlights", help="Use local Ollama to pick best viral hook clips from words.json")
    p_hi.add_argument("words_json", type=Path)
    p_hi.add_argument("--model", default="qwen3.5:4b-32k")
    p_hi.add_argument("--max-clips", type=int, default=3)
    p_hi.set_defaults(func=lambda a: print(json.dumps(find_highlights_with_ollama(a.words_json, a.model, a.max_clips), indent=2)))

    p_dl = sub.add_parser("download", help="Download a video via yt-dlp")
    p_dl.add_argument("url")
    p_dl.add_argument("-o", "--out-dir", type=Path, default=Path.cwd())
    p_dl.set_defaults(
        func=lambda a: (
            a.out_dir.mkdir(parents=True, exist_ok=True),
            _run([YT_DLP, "-f", "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b", "-o", str(a.out_dir / "%(title)s.%(ext)s"), a.url]),
            print(f"Downloaded to {a.out_dir}"),
        )
    )

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
