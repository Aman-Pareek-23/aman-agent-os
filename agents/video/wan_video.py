#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
AmanAgent OS — Local Uncensored Neural Video Generator (`wan_video.py`).

Uses Apache-2.0 open-weights `Wan 2.2 TI2V-5B Turbo` (`Q4_0` GGUF + `UMT5-XXL` + `Wan2.2_VAE`)
running natively on Apple M6 Metal via `stable-diffusion.cpp` (`sd-cli -M vid_gen`).
  - 100% Uncensored open weights (zero cloud content filters, $0 forever, works 100% offline!)
  - Supports BOTH:
      1. `t2v` (Text-to-Video): generates real 24fps 3D motion video directly from any text prompt.
      2. `i2v` (Image-to-Video): animates an existing image (or first generates a sharp 4-bit
         `Z-Image-Turbo` keyframe and brings it to life with real camera & subject motion!).
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

VIDEO_AGENT_DIR = Path(__file__).resolve().parent
LOCAL_AGENT_ROOT = VIDEO_AGENT_DIR.parent.parent
HUB_DIR = LOCAL_AGENT_ROOT / "hub"
IMAGING_DIR = LOCAL_AGENT_ROOT / "agents" / "imaging"

for p in (str(HUB_DIR), str(VIDEO_AGENT_DIR), str(IMAGING_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import pipeline as video_pipeline  # noqa: E402
import specialists  # noqa: E402
import studio as imaging_studio  # noqa: E402

SD_DIR = Path.home() / ".local" / "opt" / "sd.cpp"
SD_CLI = SD_DIR / "sd-cli"
WAN_DIR = Path.home() / ".local-agent" / "models" / "wan22-ti2v-5b-turbo"
WAN_DIT = WAN_DIR / "Wan2_2-TI2V-5B-Turbo-Q4_0.gguf"
WAN_T5 = WAN_DIR / "umt5-xxl-encoder-Q4_K_M.gguf"
WAN_VAE = WAN_DIR / "VAE" / "Wan2.2_VAE.safetensors"


def is_wan22_installed() -> bool:
    return (
        SD_CLI.is_file()
        and WAN_DIT.is_file()
        and WAN_T5.is_file()
        and WAN_VAE.is_file()
    )


def get_wan_status() -> dict[str, Any]:
    ok = is_wan22_installed()
    return {
        "ready": ok,
        "installed": ok,
        "sd_cli": SD_CLI.is_file(),
        "dit_ready": WAN_DIT.is_file(),
        "t5_ready": WAN_T5.is_file(),
        "vae_ready": WAN_VAE.is_file(),
        "model": "Wan2.2-TI2V-5B-Turbo (Q4_0 Metal · Uncensored)",
    }


def generate_wan_video(
    prompt: str,
    *,
    init_image: str = "",
    auto_keyframe: bool = False,
    aspect: str = "9:16",
    frames: int = 33,
    fps: int = 16,
    steps: int = 4,
    negative_prompt: str = "blurry, distorted, static, watermark, deformed, low quality",
    record_db: bool = True,
    out_path: Path | None = None,
) -> dict[str, Any]:
    if not is_wan22_installed():
        raise RuntimeError(f"Wan2.2-TI2V-5B-Turbo weights or sd-cli not finished installing in {WAN_DIR}")

    t0 = time.time()
    # Wan2.2 5B dimensions must be multiples of 32; 480x832 (9:16) or 832x480 (16:9) or 512x512 (1:1)
    if aspect == "16:9":
        w, h = 704, 384
    elif aspect == "1:1":
        w, h = 512, 512
    else:
        w, h = 384, 704

    # Wan temporal VAE requires frames = 4*k + 1 (e.g., 17, 25, 33, 49, 65, 81)
    frames = max(17, min(81, ((int(frames) - 1) // 4) * 4 + 1))
    steps = max(4, min(12, int(steps)))

    keyframe_path = ""
    if init_image and Path(init_image).expanduser().is_file():
        keyframe_path = str(Path(init_image).expanduser().resolve())
    elif auto_keyframe:
        print(f"[Wan 2.2 I2V] Generating sharp 4-bit Z-Image-Turbo keyframe ({w}x{h})...", flush=True)
        kf = imaging_studio.generate_image(prompt, engine="z-image", width=w, height=h, steps=4)
        keyframe_path = kf["output_path"]

    video_pipeline.RENDERS_DIR.mkdir(parents=True, exist_ok=True)
    slug = video_pipeline._slugify(prompt[:34])
    raw_mp4 = (out_path or (video_pipeline.RENDERS_DIR / f"wan22_{slug}.mp4"))
    tmp_avi = raw_mp4.with_suffix(".avi")

    cmd = [
        str(SD_CLI),
        "-M", "vid_gen",
        "--diffusion-model", str(WAN_DIT),
        "--t5xxl", str(WAN_T5),
        "--vae", str(WAN_VAE),
        "--vae-tiling",
        "--temporal-tiling",
        "-p", prompt,
        "-n", negative_prompt,
        "-W", str(w),
        "-H", str(h),
        "--video-frames", str(frames),
        "--fps", str(fps),
        "--steps", str(steps),
        "--cfg-scale", "1.0",
        "--sampling-method", "euler",
        "-o", str(tmp_avi),
    ]
    if keyframe_path:
        cmd.extend(["-i", keyframe_path])

    env = dict(os.environ)
    env["DYLD_LIBRARY_PATH"] = f"{SD_DIR}:{env.get('DYLD_LIBRARY_PATH', '')}".rstrip(":")
    env["PATH"] = f"{Path.home() / '.local/bin'}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"

    mode_lbl = "I2V" if keyframe_path else "T2V"
    print(f"[Wan 2.2 TI2V-5B Turbo Metal | {mode_lbl}] Rendering {frames} frames ({w}x{h}, {steps} steps)...", flush=True)
    with specialists.m6_gpu_lock():
        evicted = specialists.unload_ollama_models()
        if evicted:
            print(f"[Hot-Swap] Freed 24GB Unified RAM (evicted: {', '.join(evicted)})", flush=True)
        proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        assert proc.stdout is not None
        tail_lines: list[str] = []
        for line in proc.stdout:
            clean = line.rstrip("\r\n")
            if clean:
                tail_lines.append(clean)
                if any(k in clean.lower() for k in ("step", "generating", "decoding", "video", "error", "warn")):
                    print(f"  [sd-cli] {clean}", flush=True)
        rc = proc.wait()

    if rc != 0 or not tmp_avi.is_file():
        raise RuntimeError(f"Wan 2.2 Metal generation failed (exit {rc}):\n" + "\n".join(tail_lines[-25:]))

    # Transcode/polish via FFmpeg to browser-universal H.264 yuv420p + faststart
    ffmpeg = str(video_pipeline.FFMPEG) if video_pipeline.FFMPEG.is_file() else "ffmpeg"
    subprocess.run(
        [
            ffmpeg, "-y",
            "-i", str(tmp_avi),
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "19",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(raw_mp4),
        ],
        env=video_pipeline._env(),
        check=True,
        capture_output=True,
    )
    tmp_avi.unlink(missing_ok=True)

    dur = video_pipeline.probe_duration(raw_mp4)
    elapsed = round(time.time() - t0, 1)
    item_id = 0
    if record_db:
        item_id = video_pipeline.record_item(
            kind="video",
            title=prompt[:64],
            engine=f"wan2.2-turbo-{mode_lbl.lower()}",
            file_path=raw_mp4,
            duration_sec=dur,
            aspect=aspect,
            voice="",
            notes=f"{frames}f @ {fps}fps · {w}x{h} · Uncensored Metal",
        )
    print(f"✅ Wan 2.2 Video Ready in {elapsed}s -> {raw_mp4} ({dur}s)", flush=True)
    return {
        "ok": True,
        "mode": mode_lbl,
        "video_path": str(raw_mp4),
        "keyframe_path": keyframe_path,
        "duration_sec": dur,
        "render_time_sec": elapsed,
        "video_item_id": item_id,
    }


def main() -> int:
    p = argparse.ArgumentParser(description="Wan 2.2 TI2V-5B Turbo Uncensored Apple Metal Video Generator")
    p.add_argument("--prompt", required=True)
    p.add_argument("--image", default="", help="Optional input image path for Image-to-Video (I2V)")
    p.add_argument("--auto-keyframe", action="store_true", help="Generate crisp Z-Image-Turbo keyframe first, then animate via Wan 2.2 I2V")
    p.add_argument("--aspect", default="9:16", choices=["9:16", "16:9", "1:1"])
    p.add_argument("--frames", type=int, default=33, help="Frame count (17, 25, 33, 49, 65)")
    p.add_argument("--fps", type=int, default=16)
    p.add_argument("--steps", type=int, default=4)
    args = p.parse_args()
    out = generate_wan_video(
        args.prompt,
        init_image=args.image,
        auto_keyframe=args.auto_keyframe,
        aspect=args.aspect,
        frames=args.frames,
        fps=args.fps,
        steps=args.steps,
    )
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
