#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
AmanAgent OS — Autonomous Story-to-Multi-Scene Video, Images & Social Draft Producer (`story_studio.py`).

End-to-End Pipeline (24 GB Unified-Memory Hot-Swapped Stage-by-Stage):
  Stage 1 [LLM Story Director]:
    Uses `Qwen3.8-27B-TWIN-TURBO-Fable-Cold-Fusion` (or `Qwen4-35B` / `OmniRoute` / `FreeLLMAPI`)
    to break ANY raw story/idea/topic into N structured cinematic scenes (`narration`, `image_prompt`,
    `video_prompt`, `camera_motion`) + viral Instagram/YouTube title, caption & hashtags.
  Stage 2 [Hot-Swap -> Evict LLMs (0 MB) -> Per-Scene Visual Generation]:
    - `mlx-cinema` (default fast ~90s mode, 100% offline-capable): generates custom 9:16 vertical
      artwork per scene on Apple M6 GPU via `mflux` (`Z-Image-Turbo` 4-bit).
    - `freevideo-h3` (full generative motion mode): submits 9:16 `MiniMax H3` video jobs to
      `FreeVideo` (`http://127.0.0.1:8188/freevideo/agent/v1/jobs`), falling back to `mlx-cinema`
      automatically if FreeVideo.app is not currently running on `:8188`.
  Stage 3 [Neural Voiceover + Word-Synced Karaoke `.ass` Subtitles]:
    Synthesizes exact per-scene neural narration (`Edge-TTS` with word boundaries, or offline macOS
    `say` + `mlx-whisper` fallback) and builds Hormozi-style `1080x1920` `.ass` karaoke captions.
  Stage 4 [Cinema Compositor + Social Hub Auto-Drafting]:
    Renders smooth 30fps `1080x1920` Ken Burns camera motion per scene, stitches with `-14 LUFS`
    audio normalization & burned-in animated captions, and stages ready-to-upload Drafts in
    Social Publisher (`Instagram Reels` + `YouTube Shorts`).
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from typing import Any

VIDEO_AGENT_DIR = Path(__file__).resolve().parent
LOCAL_AGENT_ROOT = VIDEO_AGENT_DIR.parent.parent
HUB_DIR = LOCAL_AGENT_ROOT / "hub"
IMAGING_DIR = LOCAL_AGENT_ROOT / "agents" / "imaging"
SOCIAL_DIR = LOCAL_AGENT_ROOT / "agents" / "social"

for p in (str(HUB_DIR), str(VIDEO_AGENT_DIR), str(IMAGING_DIR), str(SOCIAL_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import pipeline as video_pipeline  # noqa: E402
import publisher as social_publisher  # noqa: E402
import specialists  # noqa: E402
import studio as imaging_studio  # noqa: E402

STORYBOARDS_DIR = video_pipeline.WORKSPACE / "storyboards"
FREEVIDEO_PORT = 8188
FREEVIDEO_BASE = f"http://127.0.0.1:{FREEVIDEO_PORT}"


def _find_freevideo_token() -> str:
    candidates = [
        Path.home() / "FreeVideo" / "agent" / "token",
        Path.home() / "Documents" / "FreeVideo" / "agent" / "token",
        Path.home() / "Library" / "Application Support" / "FreeVideo" / "agent" / "token",
    ]
    # Also check launcher.json if FreeVideo installed custom root
    for ljson in (
        Path.home() / "Documents" / "FreeVideo" / "launcher.json",
        Path.home() / "Library" / "Application Support" / "FreeVideo" / "launcher.json",
    ):
        if ljson.is_file():
            try:
                d = json.loads(ljson.read_text(encoding="utf-8"))
                root = d.get("install_dir") or d.get("root")
                if root:
                    candidates.insert(0, Path(root) / "agent" / "token")
            except Exception:
                pass
    for c in candidates:
        if c.is_file():
            return c.read_text(encoding="utf-8").strip()
    return ""


def is_freevideo_running() -> dict[str, Any]:
    app_installed = Path("/Applications/FreeVideo.app").is_dir()
    api_up = False
    try:
        with urllib.request.urlopen(f"{FREEVIDEO_BASE}/freevideo/agent?lang=en", timeout=1.2) as r:
            api_up = r.status == 200
    except Exception:
        pass
    return {
        "app_installed": app_installed,
        "server_running": api_up,
        "has_token": bool(_find_freevideo_token()),
        "endpoint": f"{FREEVIDEO_BASE}/freevideo/agent/v1",
    }


def _call_story_director_llm(story_input: str, num_scenes: int, style: str) -> dict[str, Any]:
    """
    Stage 1: Break raw story/topic into structured multi-scene visual + narration storyboard.
    Prefers `story` specialist (`Qwen3.8-27B-TWIN-TURBO-Fable-Cold-Fusion` or `Qwen4-35B-A3B`)
    or active cloud router (`OmniRoute` :20128 / `FreeLLMAPI` :3001).
    """
    sys_prompt = (
        "You are an elite viral short-form Film Director & Storyboard Artist for Instagram Reels and YouTube Shorts.\n"
        "Break the user's story or topic into a high-retention vertical video storyboard.\n"
        "Return STRICTLY valid JSON (no markdown fences, no commentary) matching this exact schema:\n"
        "{\n"
        '  "title": "Punchy viral title under 65 chars",\n'
        '  "caption": "Engaging 2-3 line social media caption with hook & CTA",\n'
        '  "hashtags": "#tag1 #tag2 #tag3 #tag4 #tag5",\n'
        '  "scenes": [\n'
        "    {\n"
        '      "scene_number": 1,\n'
        '      "badge": "2-3 WORD HOOK LABEL",\n'
        '      "narration": "1 vivid spoken sentence (10 to 17 words max, natural human storytelling)",\n'
        '      "image_prompt": "Detailed vertical 9:16 visual description: subject, lighting, mood, composition, style (NO text in image)",\n'
        '      "video_prompt": "Cinematic camera movement and subject motion description for AI video generator",\n'
        '      "camera_motion": "zoom_in"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        f"Rules: Create EXACTLY {num_scenes} scenes. Visual style for every image_prompt: {style}. "
        'Allowed camera_motion values: "zoom_in", "zoom_out", "pan_up", "pan_down".'
    )
    user_prompt = f"Create a {num_scenes}-scene viral short film storyboard from this story/idea:\n\n{story_input}"

    raw_text = ""
    used_model = ""

    # 1. Try local Story Specialist (`Qwen3.8-27B-TWIN-TURBO` or `Qwen4-35B-A3B` or `Gemma4-12B`)
    try:
        out = specialists.run_ollama_specialist_chat(
            "story",
            user_prompt,
            system_prompt=sys_prompt,
        )
        raw_text = out.get("response", "")
        used_model = out.get("model", "local-story")
    except Exception as exc:
        print(f"[Story Director] Local story specialist fallback ({exc})...", flush=True)

    # Parse JSON object cleanly
    if raw_text:
        # Strip accidental <think>...</think> blocks if model emitted reasoning
        cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.S).strip()
        m = re.search(r"\{.*\}", cleaned, flags=re.S)
        if m:
            try:
                parsed = json.loads(m.group(0))
                if isinstance(parsed.get("scenes"), list) and len(parsed["scenes"]) >= 2:
                    parsed["_director_model"] = used_model
                    return parsed
            except Exception:
                pass

    # Deterministic fallback storyboard if JSON parse ever fails
    sentences = [s.strip() for s in re.split(r"[.!?]+", story_input) if s.strip()]
    motions = ["zoom_in", "pan_up", "zoom_out", "pan_down"]
    fallback_scenes = []
    for idx in range(num_scenes):
        line = sentences[idx] if idx < len(sentences) else f"Part {idx + 1} of {story_input[:55]} reveals what happens next"
        fallback_scenes.append({
            "scene_number": idx + 1,
            "badge": f"PART {idx + 1}",
            "narration": line[:120],
            "image_prompt": f"{style}, dramatic vertical 9:16 composition depicting: {line[:120]}, ultra detailed cinematic lighting, 8k",
            "video_prompt": f"Slow cinematic camera push in, {style}: {line[:120]}",
            "camera_motion": motions[idx % len(motions)],
        })
    return {
        "title": story_input[:60].strip(),
        "caption": f"{story_input[:140].strip()}\n\nFollow for more AI-crafted stories!",
        "hashtags": "#storytime #reels #shorts #aiart #cinematic",
        "scenes": fallback_scenes,
        "_director_model": used_model or "fallback",
    }


def _synth_scene_voice(text: str, voice: str, out_mp3: Path) -> tuple[float, list[dict[str, Any]]]:
    """Synthesize per-scene narration with word timestamps; falls back to macOS `say` if offline."""
    cues: list[dict[str, Any]] = []
    if specialists.is_internet_online():
        try:
            cues = asyncio.run(video_pipeline._synth_edge_tts(text, voice, out_mp3))
        except Exception as exc:
            print(f"  [TTS] Edge-TTS error ({exc}), falling back to offline macOS neural voice...", flush=True)

    if not out_mp3.is_file() or out_mp3.stat().st_size < 500:
        aiff = out_mp3.with_suffix(".aiff")
        subprocess.run(["/usr/bin/say", "-v", "Samantha", "-r", "178", "-o", str(aiff), text], check=True)
        ffmpeg = str(video_pipeline.FFMPEG) if video_pipeline.FFMPEG.is_file() else "ffmpeg"
        subprocess.run([ffmpeg, "-y", "-i", str(aiff), "-codec:a", "libmp3lame", "-qscale:a", "2", str(out_mp3)], check=True, capture_output=True)
        aiff.unlink(missing_ok=True)

    dur = max(1.8, video_pipeline.probe_duration(out_mp3))
    if not cues:
        words = text.split()
        step = dur / max(1, len(words))
        cues = [{"text": w, "start": round(i * step, 2), "duration": round(step, 2)} for i, w in enumerate(words)]
    return dur, cues


def _fmt_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _build_karaoke_ass(all_cues: list[dict[str, Any]], badges: list[tuple[float, float, str]], ass_path: Path) -> None:
    """Create 1080x1920 Hormozi-style pop captions + top scene badge overlay."""
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Arial Black,70,&H00FFFFFF,&H0000D7FF,&H00080C18,&H96000000,-1,0,0,0,100,100,1,0,1,6,3,2,70,70,380,1
Style: Badge,Arial Black,38,&H0086EFAC,&H00FFFFFF,&H000B1324,&HB40B1324,-1,0,0,0,100,100,3,0,3,14,0,8,60,60,150,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for b_start, b_end, b_txt in badges:
        clean_b = re.sub(r"[{}\\]", "", b_txt.upper())[:28]
        if clean_b:
            lines.append(f"Dialogue: 1,{_fmt_ass_time(b_start)},{_fmt_ass_time(b_end)},Badge,,0,0,0,,{clean_b}")

    # Group word cues into punchy 3-4 word chunks with active-word gold highlight!
    chunk_size = 3
    for i in range(0, len(all_cues), chunk_size):
        chunk = all_cues[i : i + chunk_size]
        if not chunk:
            continue
        for j, active in enumerate(chunk):
            st = float(active["start"])
            en = float(chunk[j + 1]["start"]) if (j + 1) < len(chunk) else (st + max(0.28, float(active["duration"])))
            rendered_words = []
            for k, w in enumerate(chunk):
                wt = re.sub(r"[{}\\]", "", str(w["text"]).strip()).upper()
                if not wt:
                    continue
                if k == j:
                    rendered_words.append(r"{\c&H0038BDF8&\fscx108\fscy108}" + wt + r"{\c&H00FFFFFF&\fscx100\fscy100}")
                else:
                    rendered_words.append(wt)
            if rendered_words:
                lines.append(f"Dialogue: 2,{_fmt_ass_time(st)},{_fmt_ass_time(en)},Caption,,0,0,0,,{' '.join(rendered_words)}")

    ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _try_freevideo_clip(video_prompt: str, seconds: int, out_mp4: Path) -> bool:
    """Submit a 9:16 H3 video generation job to FreeVideo (:8188) if active."""
    fv = is_freevideo_running()
    if not (fv["server_running"] and fv["has_token"]):
        return False
    tok = _find_freevideo_token()
    try:
        req = urllib.request.Request(
            f"{FREEVIDEO_BASE}/freevideo/agent/v1/jobs",
            data=json.dumps({"prompt": video_prompt, "aspect": "9:16", "seconds": max(2, min(10, seconds))}).encode("utf-8"),
            headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            job_id = (json.loads(r.read().decode()).get("job") or {}).get("id", "")
        if not job_id:
            return False
        for _ in range(120):
            poll = urllib.request.Request(
                f"{FREEVIDEO_BASE}/freevideo/agent/v1/jobs/{job_id}?wait=15",
                headers={"Authorization": f"Bearer {tok}"},
            )
            with urllib.request.urlopen(poll, timeout=25) as r2:
                jd = json.loads(r2.read().decode())
            job = jd.get("job") or jd
            st = job.get("status", "")
            if st == "succeeded":
                vpath = Path(((job.get("result") or {}).get("video") or {}).get("path", ""))
                if vpath.is_file():
                    shutil.copy2(vpath, out_mp4)
                    return True
                return False
            if st in ("failed", "cancelled", "interrupted"):
                return False
    except Exception as exc:
        print(f"  [FreeVideo] Job fallback ({exc})...", flush=True)
    return False


def _render_ken_burns_clip(img_path: Path, duration: float, motion: str, out_mp4: Path) -> None:
    """Turn a 9:16 MLX scene image into a smooth 30fps 1080x1920 camera-motion clip."""
    ffmpeg = str(video_pipeline.FFMPEG) if video_pipeline.FFMPEG.is_file() else "ffmpeg"
    fps = 30
    frames = max(30, int(round(duration * fps)))
    if motion == "zoom_out":
        z_expr = f"if(eq(on,1),1.16,max(1.0,zoom-0.16/{frames}))"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan_up":
        z_expr = "1.14"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = f"(ih-ih/zoom)*(1-on/{frames})"
    elif motion == "pan_down":
        z_expr = "1.14"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = f"(ih-ih/zoom)*(on/{frames})"
    else:  # zoom_in
        z_expr = f"min(zoom+0.16/{frames},1.16)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"

    vf = (
        f"scale=1240:2204:force_original_aspect_ratio=increase,crop=1240:2204,"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s=1080x1920:fps={fps},"
        f"eq=contrast=1.04:saturation=1.08,format=yuv420p"
    )
    cmd = [
        ffmpeg, "-y",
        "-loop", "1",
        "-i", str(img_path),
        "-vf", vf,
        "-t", f"{duration:.2f}",
        "-r", str(fps),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        str(out_mp4),
    ]
    subprocess.run(cmd, env=video_pipeline._env(), check=True, capture_output=True)


def create_story_reel(
    story: str,
    *,
    num_scenes: int = 4,
    voice: str = "en-US-AndrewNeural",
    style: str = "cinematic dark moody neo-noir digital illustration, dramatic rim lighting, rich contrast",
    visual_engine: str = "mlx-cinema",
    steps: int = 4,
    auto_social_draft: bool = True,
) -> dict[str, Any]:
    t0 = time.time()
    num_scenes = max(2, min(8, int(num_scenes)))
    STORYBOARDS_DIR.mkdir(parents=True, exist_ok=True)
    slug = video_pipeline._slugify(story[:38])
    work_dir = STORYBOARDS_DIR / slug
    work_dir.mkdir(parents=True, exist_ok=True)

    print(f"=== [Story-to-Social-Reel Studio] scenes={num_scenes} | engine={visual_engine} | voice={voice} ===", flush=True)
    print("[Stage 1/4] Breaking story into multi-scene storyboard via Story Director LLM...", flush=True)
    board = _call_story_director_llm(story, num_scenes=num_scenes, style=style)
    board_path = work_dir / "storyboard.json"
    board_path.write_text(json.dumps(board, indent=2) + "\n", encoding="utf-8")
    print(f"  -> Storyboard ready ({len(board['scenes'])} scenes, model={board.get('_director_model')}): \"{board['title']}\"", flush=True)

    # Evict ALL LLMs from 24 GB RAM before running visual & audio engines!
    evicted = specialists.unload_ollama_models()
    if evicted:
        print(f"[Hot-Swap] Freed 24 GB Unified RAM for Visual Render (evicted: {', '.join(evicted)})", flush=True)

    ffmpeg = str(video_pipeline.FFMPEG) if video_pipeline.FFMPEG.is_file() else "ffmpeg"
    scene_clips: list[Path] = []
    scene_audios: list[Path] = []
    scene_images: list[str] = []
    all_cues: list[dict[str, Any]] = []
    badges: list[tuple[float, float, str]] = []
    cursor_sec = 0.0

    for idx, sc in enumerate(board["scenes"], start=1):
        narration = str(sc.get("narration") or "").strip()
        img_prompt = str(sc.get("image_prompt") or narration).strip()
        vid_prompt = str(sc.get("video_prompt") or img_prompt).strip()
        badge = str(sc.get("badge") or f"PART {idx}").strip()
        motion = str(sc.get("camera_motion") or "zoom_in").strip()

        print(f"[Stage 2-3/4 | Scene {idx}/{len(board['scenes'])}] Voiceover + Visual ({motion}): {narration[:68]}...", flush=True)
        mp3_path = work_dir / f"scene_{idx:02d}.mp3"
        dur, cues = _synth_scene_voice(narration, voice, mp3_path)
        pad_dur = round(dur + 0.25, 2)
        for c in cues:
            all_cues.append({
                "text": c["text"],
                "start": round(cursor_sec + float(c["start"]), 2),
                "duration": float(c["duration"]),
            })
        badges.append((cursor_sec, cursor_sec + pad_dur, badge))
        cursor_sec = round(cursor_sec + pad_dur, 2)

        # Pad audio by 0.25s silence at tail for natural breathing pacing
        padded_wav = work_dir / f"scene_{idx:02d}_pad.wav"
        subprocess.run(
            [ffmpeg, "-y", "-i", str(mp3_path), "-af", "apad=pad_dur=0.25", "-t", f"{pad_dur:.2f}", str(padded_wav)],
            env=video_pipeline._env(),
            check=True,
            capture_output=True,
        )
        scene_audios.append(padded_wav)

        clip_path = work_dir / f"scene_{idx:02d}.mp4"
        used_fv = False
        if visual_engine == "wan22-turbo":
            try:
                import wan_video as _wv
                if _wv.is_wan22_installed():
                    # Generate crisp 9:16 Z-Image-Turbo keyframe then animate real motion via Wan 2.2 TI2V-5B Turbo!
                    img_out = imaging_studio.generate_image(img_prompt, engine="z-image", width=384, height=704, steps=steps)
                    img_p = Path(img_out["output_path"])
                    scene_images.append(str(img_p))
                    raw_wan = work_dir / f"scene_{idx:02d}_wan_raw.mp4"
                    _wv.generate_wan_video(
                        vid_prompt,
                        init_image=str(img_p),
                        aspect="9:16",
                        frames=25,
                        fps=16,
                        steps=4,
                        record_db=False,
                        out_path=raw_wan,
                    )
                    # Fit/scale smoothly to 1080x1920 @ 30fps matching exact narration duration
                    subprocess.run(
                        [
                            ffmpeg, "-y", "-stream_loop", "-1", "-i", str(raw_wan),
                            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p",
                            "-t", f"{pad_dur:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-an",
                            str(clip_path),
                        ],
                        env=video_pipeline._env(),
                        check=True,
                        capture_output=True,
                    )
                    used_fv = True
            except Exception as exc_w:
                print(f"  [Wan 2.2] Fallback to MLX Cinema ({exc_w})...", flush=True)
        elif visual_engine == "freevideo-h3":
            used_fv = _try_freevideo_clip(vid_prompt, int(round(pad_dur)), clip_path)

        if not used_fv:
            img_out = imaging_studio.generate_image(
                img_prompt,
                engine="z-image",
                width=576,
                height=1024,
                steps=steps,
            )
            img_p = Path(img_out["output_path"])
            scene_images.append(str(img_p))
            _render_ken_burns_clip(img_p, pad_dur, motion, clip_path)
        scene_clips.append(clip_path)

    print("[Stage 4/4] Stitching 1080x1920 Reel + Burning Animated Karaoke Captions + Staging Social Drafts...", flush=True)
    vlist = work_dir / "vlist.txt"
    alist = work_dir / "alist.txt"
    vlist.write_text("\n".join(f"file '{p}'" for p in scene_clips) + "\n", encoding="utf-8")
    alist.write_text("\n".join(f"file '{p}'" for p in scene_audios) + "\n", encoding="utf-8")

    joined_v = work_dir / "joined_v.mp4"
    joined_a = work_dir / "joined_a.wav"
    subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(vlist), "-c", "copy", str(joined_v)], env=video_pipeline._env(), check=True, capture_output=True)
    subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(alist), "-c", "copy", str(joined_a)], env=video_pipeline._env(), check=True, capture_output=True)

    ass_path = work_dir / "captions.ass"
    _build_karaoke_ass(all_cues, badges, ass_path)

    final_mp4 = video_pipeline.RENDERS_DIR / f"story_{slug}.mp4"
    final_mp4.parent.mkdir(parents=True, exist_ok=True)
    ass_escaped = str(ass_path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    subprocess.run(
        [
            ffmpeg, "-y",
            "-i", str(joined_v),
            "-i", str(joined_a),
            "-vf", f"ass='{ass_escaped}'",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "19",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            str(final_mp4),
        ],
        env=video_pipeline._env(),
        check=True,
        capture_output=True,
    )

    final_dur = video_pipeline.probe_duration(final_mp4)
    vid_id = video_pipeline.record_item(
        kind="short",
        title=board["title"],
        engine=f"story-{visual_engine}",
        file_path=final_mp4,
        duration_sec=final_dur,
        aspect="9:16",
        voice=voice,
        notes=f"{len(board['scenes'])} scenes · {len(scene_images)} MLX images",
    )

    social_draft_ids: list[int] = []
    if auto_social_draft:
        for plat in ("instagram", "youtube"):
            post = social_publisher.create_post(
                platform=plat,
                title=board["title"],
                caption=board["caption"],
                hashtags=board["hashtags"],
                media_path=str(final_mp4),
            )
            social_draft_ids.append(int(post["id"]))

    elapsed = round(time.time() - t0, 1)
    result = {
        "ok": True,
        "title": board["title"],
        "caption": board["caption"],
        "hashtags": board["hashtags"],
        "director_model": board.get("_director_model", ""),
        "scenes_count": len(board["scenes"]),
        "scene_images": scene_images,
        "storyboard_path": str(board_path),
        "video_path": str(final_mp4),
        "video_item_id": vid_id,
        "duration_sec": final_dur,
        "render_time_sec": elapsed,
        "social_draft_ids": social_draft_ids,
    }
    print(f"✅ Story Reel Complete in {elapsed}s -> {final_mp4} ({final_dur}s, social drafts={social_draft_ids})", flush=True)
    return result


def main() -> int:
    p = argparse.ArgumentParser(description="Autonomous Story -> Multi-Scene Images & Video -> Social Draft Studio")
    p.add_argument("--story", required=True, help="Raw story, idea, script, or topic")
    p.add_argument("--scenes", type=int, default=4, help="Number of visual scenes (2-8)")
    p.add_argument("--voice", default="en-US-AndrewNeural")
    p.add_argument("--style", default="cinematic dark moody neo-noir digital illustration, dramatic rim lighting, rich contrast")
    p.add_argument("--engine", default="mlx-cinema", choices=["mlx-cinema", "wan22-turbo", "freevideo-h3"])
    p.add_argument("--steps", type=int, default=4)
    p.add_argument("--no-social", action="store_true")
    args = p.parse_args()

    res = create_story_reel(
        args.story,
        num_scenes=args.scenes,
        voice=args.voice,
        style=args.style,
        visual_engine=args.engine,
        steps=args.steps,
        auto_social_draft=not args.no_social,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
