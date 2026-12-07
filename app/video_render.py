"""Render video Shorts thông minh >61s đạt chuẩn kiếm tiền Creator Rewards bằng FFmpeg + GPU VGA."""
from __future__ import annotations

import math
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

_GPU_ENCODER_CACHE: str | None = None


def probe_duration(path: str | Path) -> float:
    """Trả về thời lượng video (giây) bằng ffprobe, 0.0 nếu lỗi."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not Path(path).exists():
        return 0.0
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=15,
        )
        return float((r.stdout or "0").strip() or 0.0)
    except Exception:
        return 0.0


def has_audio_stream(path: str | Path) -> bool:
    """Kiểm tra file video có luồng âm thanh hay không (tránh lỗi -af atempo trên video câm)."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not Path(path).exists():
        return True
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=10,
        )
        return "audio" in (r.stdout or "").lower()
    except Exception:
        return True


def detect_gpu_encoder() -> str:
    """Phát hiện bộ mã hóa GPU phần cứng thực sự khả dụng (NVENC / AMF / QSV), fallback libx264."""
    global _GPU_ENCODER_CACHE
    if _GPU_ENCODER_CACHE is not None:
        return _GPU_ENCODER_CACHE
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        _GPU_ENCODER_CACHE = "libx264"
        return _GPU_ENCODER_CACHE
    try:
        enc_out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        enc_out = ""
    for enc in ("h264_nvenc", "h264_amf", "h264_qsv"):
        if enc in enc_out:
            # Kiểm tra nhanh 1 frame để chắc chắn máy có driver/GPU hỗ trợ thật
            try:
                test = subprocess.run(
                    [ffmpeg, "-hide_banner", "-loglevel", "error",
                     "-f", "lavfi", "-i", "color=c=black:s=128x128:d=0.1",
                     "-c:v", enc, "-f", "null", "-"],
                    capture_output=True, timeout=8,
                )
                if test.returncode == 0:
                    _GPU_ENCODER_CACHE = enc
                    return enc
            except Exception:
                continue
    _GPU_ENCODER_CACHE = "libx264"
    return _GPU_ENCODER_CACHE


def _codec_args(encoder: str) -> list[str]:
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23", "-pix_fmt", "yuv420p"]
    if encoder == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "balanced", "-pix_fmt", "yuv420p"]
    if encoder == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p"]


def ensure_shorts_over_61s(
    input_path: str | Path,
    output_dir: str | Path | None = None,
    use_gpu: bool = True,
    target_sec: float = 61.5,
    log: Callable[[str], None] = lambda _m: None,
) -> tuple[Path, float, bool]:
    """Đảm bảo video đạt >= 61s để đủ điều kiện kiếm tiền Creator Rewards.
    Trả về (output_path, elapsed_seconds, was_rendered).
      - Nếu video đã >= 61.0s: trả về file gốc ngay lập tức (không render).
      - Nếu 48s <= dur < 61s: làm chậm mượt nhẹ (~0.8x-0.95x) để vượt 61.5s.
      - Nếu dur < 48s: tự động lặp liền mạch (stream_loop) đủ 61.5s bằng GPU VGA / FFmpeg.
    """
    t0 = time.perf_counter()
    inp = Path(input_path)
    dur = probe_duration(inp)
    vid_tag = inp.stem[:20]

    if dur >= 61.0:
        elapsed = time.perf_counter() - t0
        log(f"[{vid_tag}] ⚡ Video đã dài {dur:.1f}s (>=61s) -> Đạt chuẩn Shorts kiếm tiền, không cần render.")
        return inp, elapsed, False

    if dur <= 0.5:
        elapsed = time.perf_counter() - t0
        log(f"[{vid_tag}] ⚠ Không đọc được thời lượng video, giữ nguyên file gốc.")
        return inp, elapsed, False

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        elapsed = time.perf_counter() - t0
        log(f"[{vid_tag}] ⚠ Chưa cài FFmpeg trong PATH, bỏ qua render >61s.")
        return inp, elapsed, False

    out_folder = Path(output_dir) if output_dir else inp.parent
    out_folder.mkdir(parents=True, exist_ok=True)
    out_path = out_folder / f"{inp.stem}_61s.mp4"

    encoder = detect_gpu_encoder() if use_gpu else "libx264"
    enc_label = f"GPU ({encoder})" if encoder != "libx264" else "CPU (libx264)"
    with_audio = has_audio_stream(inp)

    def _run(enc: str) -> subprocess.CompletedProcess:
        if dur >= 48.0:
            # Làm chậm mượt vừa phải để đạt target_sec (không bị méo tiếng quá mức)
            factor = target_sec / dur
            atempo = max(0.5, min(1.0, 1.0 / factor))
            log(f"[{vid_tag}] 🎬 Video dài {dur:.1f}s -> Làm chậm nhẹ {factor:.2f}x lên {target_sec:.1f}s bằng {enc_label}...")
            audio_args = ["-af", f"atempo={atempo:.4f}", "-c:a", "aac", "-b:a", "128k"] if with_audio else ["-an"]
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(inp),
                "-vf", f"setpts={factor:.4f}*PTS",
                *_codec_args(enc),
                *audio_args,
                "-movflags", "+faststart",
                str(out_path),
            ]
        else:
            loops = max(1, int(math.ceil(target_sec / dur)) - 1)
            log(f"[{vid_tag}] 🎬 Video dài {dur:.1f}s -> Lặp {loops + 1} lần lên {target_sec:.1f}s bằng {enc_label}...")
            audio_args = ["-c:a", "aac", "-b:a", "128k"] if with_audio else ["-an"]
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-fflags", "+genpts",
                "-stream_loop", str(loops),
                "-i", str(inp),
                "-t", f"{target_sec:.2f}",
                *_codec_args(enc),
                *audio_args,
                "-movflags", "+faststart",
                str(out_path),
            ]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=600)

    res = _run(encoder)
    ok_dur = probe_duration(out_path) if (res.returncode == 0 and out_path.exists()) else 0.0
    if (res.returncode != 0 or ok_dur < 60.5) and encoder != "libx264":
        log(f"[{vid_tag}] ⚠ GPU encoder {encoder} lỗi hoặc thiếu thời lượng ({ok_dur:.1f}s), tự chuyển sang CPU libx264...")
        res = _run("libx264")

    elapsed = time.perf_counter() - t0
    if res.returncode != 0 or not out_path.exists() or out_path.stat().st_size < 10_000:
        log(f"[{vid_tag}] ✗ Render lỗi ({res.stderr[:120]}), dùng file gốc.")
        return inp, elapsed, False

    new_dur = probe_duration(out_path)
    log(f"[{vid_tag}] ✅ Render hoàn tất: {new_dur:.1f}s ({elapsed:.2f}s)")
    return out_path, elapsed, True
