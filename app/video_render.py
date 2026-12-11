"""Render video Shorts thông minh >61s đạt chuẩn kiếm tiền Creator Rewards bằng FFmpeg + GPU VGA."""
from __future__ import annotations

import math
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

_GPU_ENCODER_CACHE: str | None = None
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0


def probe_duration(path: str | Path) -> float:
    """Trả về thời lượng video (giây) bằng ffprobe, 0.0 nếu lỗi."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not Path(path).exists():
        return 0.0
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15, creationflags=_NO_WIN,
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
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=_NO_WIN,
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
        enc_out = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=_NO_WIN,
        ).stdout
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
                    capture_output=True, timeout=8, creationflags=_NO_WIN,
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
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, creationflags=_NO_WIN)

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


# =====================================================================
# Batch Video Editor (FFmpeg + GPU) — Flip, Rotate, Zoom, Speed,
# Force 9:16 Vertical (Blur/Black), Color Filter, Watermark PNG,
# Background Music Mix/Replace, Strip Metadata, Optional >61s
# =====================================================================
from dataclasses import dataclass
import random


AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}


@dataclass
class VideoEditOptions:
    hflip: bool = False
    rotate_deg: float = 0.0             # -10 .. +10 degrees
    zoom: float = 1.0                   # 1.00 .. 1.30
    speed: float = 1.0                  # 0.80 .. 1.40
    force_vertical: str = "none"        # "none" | "blur" | "black"
    brightness: float = 0.0             # -0.3 .. +0.3
    contrast: float = 1.0               # 0.7 .. 1.4
    saturation: float = 1.0             # 0.5 .. 1.6
    watermark_path: str = ""            # PNG/JPG file
    watermark_pos: str = "top_right"    # top_left | top_right | bottom_left | bottom_right | center
    watermark_scale: float = 0.18       # fraction of video width
    watermark_opacity: float = 0.85     # 0.1 .. 1.0
    music_path: str = ""                # audio file or folder of audio files
    orig_volume: float = 1.0            # 0.0 .. 1.5
    music_volume: float = 0.15          # 0.0 .. 1.5
    strip_metadata: bool = True
    ensure_61s: bool = False
    use_gpu: bool = True
    suffix: str = "_edited"


def _pick_music_file(music_path: str) -> Path | None:
    if not music_path:
        return None
    p = Path(music_path)
    if p.is_file():
        return p
    if p.is_dir():
        cands = [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in AUDIO_EXTS]
        if cands:
            return random.choice(cands)
    return None


def _atempo_chain(speed: float) -> str:
    """Chuyển hệ số tốc độ thành chuỗi bộ lọc atempo hợp lệ (mỗi mắt 0.5..2.0)."""
    parts = []
    cur = max(0.25, min(4.0, float(speed)))
    while cur > 2.0:
        parts.append("atempo=2.0")
        cur /= 2.0
    while cur < 0.5:
        parts.append("atempo=0.5")
        cur /= 0.5
    parts.append(f"atempo={cur:.4f}")
    return ",".join(parts)


def batch_edit_video(
    input_path: str | Path,
    opts: VideoEditOptions,
    output_dir: str | Path | None = None,
    log: Callable[[str], None] = lambda _m: None,
) -> tuple[Path | None, float, str]:
    """Chỉnh sửa & render 1 video theo cấu hình VideoEditOptions bằng FFmpeg + GPU.
    Trả về (output_path_or_None, elapsed_sec, error_message).
    """
    t0 = time.perf_counter()
    inp = Path(input_path)
    if not inp.exists():
        return None, 0.0, "File nguồn không tồn tại"

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None, 0.0, "Chưa cài FFmpeg trong PATH"

    out_folder = Path(output_dir) if output_dir else inp.parent
    out_folder.mkdir(parents=True, exist_ok=True)
    safe_suffix = "".join(ch for ch in (opts.suffix or "_edited") if ch.isalnum() or ch in ("_", "-", ".")) or "_edited"
    out_path = out_folder / f"{inp.stem}{safe_suffix}.mp4"
    if out_path.resolve() == inp.resolve():
        out_path = out_folder / f"{inp.stem}_k2d.mp4"

    vid_tag = inp.stem[:22]
    dur = probe_duration(inp)
    with_audio = has_audio_stream(inp)
    wm = Path(opts.watermark_path) if opts.watermark_path and Path(opts.watermark_path).is_file() else None
    bg_music = _pick_music_file(opts.music_path)

    # Xây dựng danh sách input
    inputs = ["-i", str(inp)]
    wm_idx: int | None = None
    mus_idx: int | None = None
    next_idx = 1
    if wm:
        inputs += ["-i", str(wm)]
        wm_idx = next_idx
        next_idx += 1
    if bg_music:
        inputs += ["-stream_loop", "-1", "-i", str(bg_music)]
        mus_idx = next_idx
        next_idx += 1

    # Xây dựng filter_complex cho video
    fc: list[str] = []
    v_cur = "[0:v]"
    v_filters: list[str] = []

    if opts.hflip:
        v_filters.append("hflip")

    if abs(opts.rotate_deg) >= 0.1:
        rad = opts.rotate_deg * math.pi / 180.0
        v_filters.append(f"rotate={rad:.5f}:fillcolor=black")

    if opts.zoom > 1.005:
        z = min(1.5, max(1.01, float(opts.zoom)))
        v_filters.append(f"scale=iw*{z:.4f}:ih*{z:.4f},crop=iw/{z:.4f}:ih/{z:.4f}")

    if abs(opts.brightness) > 0.005 or abs(opts.contrast - 1.0) > 0.005 or abs(opts.saturation - 1.0) > 0.005:
        v_filters.append(
            f"eq=brightness={opts.brightness:.3f}:contrast={opts.contrast:.3f}:saturation={opts.saturation:.3f}"
        )

    if abs(opts.speed - 1.0) > 0.005:
        spd = max(0.5, min(2.0, float(opts.speed)))
        v_filters.append(f"setpts={1.0 / spd:.5f}*PTS")

    # Đảm bảo kích thước chẵn cho H.264
    if opts.force_vertical == "none":
        v_filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")

    if v_filters:
        fc.append(f"{v_cur}{','.join(v_filters)}[vbase]")
        v_cur = "[vbase]"

    # Ép khung dọc 9:16 (1080x1920)
    if opts.force_vertical == "blur":
        fc.append(f"{v_cur}split=2[vbg_in][vfg_in]")
        fc.append(
            "[vbg_in]scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,boxblur=24:6[vbg]"
        )
        fc.append("[vfg_in]scale=1080:1920:force_original_aspect_ratio=decrease[vfg]")
        fc.append("[vbg][vfg]overlay=(W-w)/2:(H-h)/2[vvert]")
        v_cur = "[vvert]"
    elif opts.force_vertical == "black":
        fc.append(
            f"{v_cur}scale=1080:1920:force_original_aspect_ratio=decrease,"
            "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black[vvert]"
        )
        v_cur = "[vvert]"

    # Chèn Watermark / Logo PNG
    if wm_idx is not None:
        w_scale = max(0.05, min(0.5, float(opts.watermark_scale)))
        w_op = max(0.1, min(1.0, float(opts.watermark_opacity)))
        pos_map = {
            "top_left": "24:24",
            "top_right": "W-w-24:24",
            "bottom_left": "24:H-h-24",
            "bottom_right": "W-w-24:H-h-24",
            "center": "(W-w)/2:(H-h)/2",
        }
        xy = pos_map.get(opts.watermark_pos, "W-w-24:24")
        # Scale logo theo chiều rộng thực tế của video đích (dùng scale2ref)
        fc.append(f"[{wm_idx}:v]format=rgba,colorchannelmixer=aa={w_op:.2f}[wm_raw]")
        fc.append(f"[wm_raw]{v_cur}scale2ref=w=main_w*{w_scale:.3f}:h=-1[wm_s][v_ref]")
        fc.append(f"[v_ref][wm_s]overlay={xy}[vout]")
        v_cur = "[vout]"

    # Xây dựng audio filter
    a_map: list[str] = []
    if with_audio and mus_idx is not None:
        a0_parts = []
        if abs(opts.speed - 1.0) > 0.005:
            a0_parts.append(_atempo_chain(opts.speed))
        if abs(opts.orig_volume - 1.0) > 0.01:
            a0_parts.append(f"volume={max(0.0, opts.orig_volume):.3f}")
        a0_chain = ",".join(a0_parts) if a0_parts else "anull"
        fc.append(f"[0:a]{a0_chain}[a0]")
        fc.append(f"[{mus_idx}:a]volume={max(0.0, opts.music_volume):.3f}[am]")
        fc.append("[a0][am]amix=inputs=2:duration=first:dropout_transition=2[aout]")
        a_map = ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k"]
    elif not with_audio and mus_idx is not None:
        fc.append(f"[{mus_idx}:a]volume={max(0.0, opts.music_volume):.3f}[aout]")
        a_map = ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k", "-shortest"]
    elif with_audio:
        a0_parts = []
        if abs(opts.speed - 1.0) > 0.005:
            a0_parts.append(_atempo_chain(opts.speed))
        if abs(opts.orig_volume - 1.0) > 0.01:
            a0_parts.append(f"volume={max(0.0, opts.orig_volume):.3f}")
        if a0_parts:
            fc.append(f"[0:a]{','.join(a0_parts)}[aout]")
            a_map = ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k"]
        else:
            a_map = ["-map", "0:a", "-c:a", "aac", "-b:a", "128k"]
    else:
        a_map = ["-an"]

    encoder = detect_gpu_encoder() if opts.use_gpu else "libx264"
    enc_label = f"GPU ({encoder})" if encoder != "libx264" else "CPU (libx264)"
    log(f"[{vid_tag}] ✨ Đang edit video ({dur:.1f}s) bằng {enc_label}...")

    def _exec(enc: str) -> subprocess.CompletedProcess:
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *inputs]
        if fc:
            cmd += ["-filter_complex", ";".join(fc), "-map", v_cur]
        else:
            cmd += ["-map", "0:v"]
        cmd += _codec_args(enc) + a_map
        if opts.strip_metadata:
            cmd += ["-map_metadata", "-1"]
        cmd += ["-movflags", "+faststart", str(out_path)]
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, creationflags=_NO_WIN)

    res = _exec(encoder)
    if (res.returncode != 0 or not out_path.exists()) and encoder != "libx264":
        log(f"[{vid_tag}] ⚠ GPU {encoder} gặp lỗi, tự chuyển CPU libx264...")
        res = _exec("libx264")

    if res.returncode != 0 or not out_path.exists() or out_path.stat().st_size < 10_000:
        err = (res.stderr or "FFmpeg render failed").strip()[:220]
        return None, time.perf_counter() - t0, err

    final_path = out_path
    if opts.ensure_61s:
        p61, _, rendered61 = ensure_shorts_over_61s(
            out_path, output_dir=out_folder, use_gpu=opts.use_gpu, log=log
        )
        if rendered61 and p61.exists():
            try:
                out_path.unlink(missing_ok=True)
            except OSError:
                pass
            final_path = p61

    elapsed = time.perf_counter() - t0
    log(f"[{vid_tag}] ✅ Edit xong -> {final_path.name} ({elapsed:.1f}s)")
    return final_path, elapsed, ""
