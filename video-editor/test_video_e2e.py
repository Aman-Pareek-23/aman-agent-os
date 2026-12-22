#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
End-to-End Video Editor & CapCut Pipeline Test (Synthetic Speech + Silence MP4).
Tests:
  1. Generate real 16:9 MP4 with macOS `say` TTS + 2.5s silence gaps
  2. inspect (ffprobe)
  3. cut-silence (verifies dead air removed)
  4. transcribe (Apple M6 MLX Whisper word-level JSON + SRT + Hormozi ASS)
  5. reel (16:9 -> 9:16 1080x1920 with loudnorm + burned-in animated captions)
  6. highlights (local Ollama viral hook extraction)
  7. capcut-draft (CapCut International macOS draft JSON with video + subtitle tracks)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE / "video_engine.py"
LOCAL_BIN = Path.home() / ".local" / "bin"
FFMPEG = str(LOCAL_BIN / "ffmpeg") if (LOCAL_BIN / "ffmpeg").is_file() else "ffmpeg"

RESULTS: list[tuple[str, bool, str]] = []


def rec(name: str, ok: bool, detail: str) -> None:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def run_engine(*args: str, timeout: int = 180) -> dict | list:
    res = subprocess.run([str(ENGINE), *args], capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({args}): {res.stderr or res.stdout}")
    return json.loads(res.stdout)


def make_synthetic_video(tmp: Path) -> Path:
    """Create a 16:9 MP4 containing two spoken sentences separated by 2.5s of pure silence."""
    s1 = tmp / "part1.aiff"
    s2 = tmp / "part2.aiff"
    subprocess.run(["/usr/bin/say", "-o", str(s1), "Building local AI agents on Apple Silicon is super fast."], check=True)
    subprocess.run(["/usr/bin/say", "-o", str(s2), "Playwright MCP and FFmpeg automate everything offline."], check=True)

    raw_mp4 = tmp / "sample_16x9.mp4"
    # Concat speech1 + 2.5s silence + speech2 over a synthetic color test video
    subprocess.run(
        [
            FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(s1),
            "-f", "lavfi", "-t", "2.5", "-i", "anullsrc=r=22050:cl=mono",
            "-i", str(s2),
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30",
            "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[aout]",
            "-map", "3:v", "-map", "[aout]",
            "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            str(raw_mp4),
        ],
        check=True,
    )
    return raw_mp4


def main() -> None:
    print("=== Running Video Editor & CapCut E2E Test ===\n")
    tmp = Path(tempfile.mkdtemp(prefix="video_e2e_"))
    try:
        raw = make_synthetic_video(tmp)

        # 1. inspect
        info = run_engine("inspect", str(raw))
        rec("1. ffprobe inspect", info["width"] == 1280 and info["height"] == 720 and info["duration_sec"] > 5.0, f"{info['width']}x{info['height']}, {info['duration_sec']}s")

        # 2. cut-silence
        cut_mp4 = tmp / "cut.mp4"
        cut = run_engine("cut-silence", str(raw), "-o", str(cut_mp4))
        rec("2. FFmpeg silence removal", cut["saved_sec"] >= 1.5 and cut_mp4.is_file(), f"orig={cut['input_duration']}s -> cut={cut['output_duration']}s (saved {cut['saved_sec']}s)")

        # 3. transcribe (mlx-whisper on Apple M6 GPU — use tiny-mlx for quick CI smoke test)
        tr = run_engine("transcribe", str(cut_mp4), "--model", "mlx-community/whisper-tiny-mlx", "--out-dir", str(tmp))
        ok_tr = tr["word_count"] >= 6 and Path(tr["srt"]).is_file() and Path(tr["ass"]).is_file()
        rec("3. MLX-Whisper GPU transcription + Hormozi ASS", ok_tr, f"{tr['word_count']} words in {tr['elapsed_sec']}s | text='{tr['text'][:70]}'")

        # 4. vertical 9:16 reel with loudnorm + burned-in captions
        reel_mp4 = tmp / "reel_9x16.mp4"
        reel = run_engine("reel", str(raw), "-o", str(reel_mp4), "--style", "fit-blur", "--trim-silence", "--model", "mlx-community/whisper-tiny-mlx")
        rec("4. 16:9 -> 9:16 Reel + loudnorm + animated captions", reel["resolution"] == "1080x1920" and reel_mp4.is_file(), f"{reel['resolution']}, {reel['duration_sec']}s, {reel['size_mb']} MB")

        # 5. Ollama viral highlights extraction
        hi = run_engine("highlights", tr["words_json"], "--model", "qwen3.5:9b-32k", "--max-clips", "2")
        rec("5. Local Ollama viral highlights JSON", isinstance(hi, list) and len(hi) >= 1, f"{len(hi)} clip(s): {str(hi)[:120]}")

        # 6. CapCut macOS draft generation (isolated test dir so we don't pollute ~/Movies/CapCut)
        cc_root = tmp / "capcut_drafts"
        cc = run_engine("capcut-draft", str(reel_mp4), "--name", "E2E_Test_Reel", "--srt", tr["srt"], "--drafts-root", str(cc_root))
        dc = json.loads((Path(cc["draft_dir"]) / "draft_content.json").read_text())
        ok_cc = dc["platform"]["os"] == "mac" and len(dc["tracks"]) == 2 and cc["subtitle_segments"] >= 1
        rec("6. CapCut International macOS draft JSON", ok_cc, f"tracks={cc['tracks']}, subtitles={cc['subtitle_segments']}, os={dc['platform']['os']}")

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n=== VIDEO E2E SUMMARY: {passed}/{len(RESULTS)} PASSED ===")
    if passed != len(RESULTS):
        sys.exit(1)


if __name__ == "__main__":
    main()
