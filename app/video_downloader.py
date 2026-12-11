"""Tải video đa nguồn không logo bằng yt-dlp (TikTok, YouTube/Shorts, Douyin, Facebook, Instagram)."""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import quote


@dataclass
class DownloadedItem:
    path: str
    title: str
    source: str
    original_link: str
    duration: float = 0.0


def detect_source(url: str) -> str:
    u = (url or "").lower()
    if "tiktok.com" in u:
        return "TikTok"
    if "douyin.com" in u or "iesdouyin.com" in u:
        return "Douyin"
    if "youtube.com" in u or "youtu.be" in u:
        return "YouTube"
    if "facebook.com" in u or "fb.watch" in u:
        return "Facebook"
    if "instagram.com" in u:
        return "Instagram"
    return "Web"


def _format_proxy(proxy: str, ptype: str = "http") -> str | None:
    p = (proxy or "").strip()
    if not p:
        return None
    if "://" in p:
        low = p.lower()
        if low.startswith("socks5://"):
            return "socks5h://" + p[len("socks5://"):]
        if low.startswith("socks4://"):
            return "socks4a://" + p[len("socks4://"):]
        return p
    parts = p.split(":", 3)
    scheme = (ptype or "http").lower()
    if scheme == "socks5":
        scheme = "socks5h"
    elif scheme == "socks4":
        scheme = "socks4a"
    if len(parts) == 4 and parts[1].isdigit():
        return f"{scheme}://{quote(parts[2], safe='')}:{quote(parts[3], safe='')}@{parts[0]}:{parts[1]}"
    if len(parts) == 2 and parts[1].isdigit():
        return f"{scheme}://{parts[0]}:{parts[1]}"
    return f"{scheme}://{p}"


def _redact_proxy_creds(text: str) -> str:
    return re.sub(r"((?:https?|socks[45][ah]?)://)[^@\s]+@", r"\1[REDACTED]@", text or "", flags=re.I)


def _clean_filename(text: str, max_len: int = 80) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", (text or "")).strip()
    s = re.sub(r"\s+", " ", s)
    return s[:max_len].strip() or "video"


def download_urls(
    urls: list[str],
    output_dir: str | Path,
    max_per_url: int = 20,
    proxy: str = "",
    ptype: str = "http",
    stop_event: threading.Event | None = None,
    log: Callable[[str], None] = lambda _m: None,
    on_item: Callable[[DownloadedItem], None] | None = None,
) -> tuple[list[DownloadedItem], list[str]]:
    """Tải hàng loạt video từ danh sách link (video lẻ hoặc link kênh/playlist).
    Trả về (danh_sach_tai_thanh_cong, danh_sach_loi).
    """
    try:
        import yt_dlp
    except ImportError:
        return [], ["Chưa cài thư viện yt-dlp (chạy: pip install yt-dlp)"]

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    proxy_url = _format_proxy(proxy, ptype)

    results: list[DownloadedItem] = []
    errors: list[str] = []

    class _YtdlpLogger:
        def debug(self, _msg):
            pass

        def warning(self, msg):
            if msg and "deprecated" not in msg.lower():
                log(f"  ⚠ {_redact_proxy_creds(msg)[:120]}")

        def error(self, msg):
            if msg:
                log(f"  ✗ {_redact_proxy_creds(msg)[:140]}")

    for idx, raw_url in enumerate(urls, 1):
        if stop_event and stop_event.is_set():
            log("■ Đã dừng tải video theo yêu cầu.")
            break
        url = raw_url.strip()
        if not url or url.startswith("#"):
            continue

        src = detect_source(url)
        log(f"[{idx}/{len(urls)}] 📥 Đang phân tích ({src}): {url[:75]}")

        downloaded_this: list[DownloadedItem] = []

        def _hook(d: dict):
            if stop_event and stop_event.is_set():
                raise yt_dlp.utils.DownloadCancelled("User stopped")
            if d.get("status") == "finished":
                fn = d.get("filename") or ""
                if fn:
                    log(f"  ✓ Đã tải xong file: {Path(fn).name}")

        ydl_opts: dict = {
            "outtmpl": str(out / "%(title).70s [%(id)s].%(ext)s"),
            "restrictfilenames": False,
            "windowsfilenames": True,
            "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
            "merge_output_format": "mp4",
            "noplaylist": False,
            "playlistend": max(1, int(max_per_url)),
            "ignoreerrors": True,
            "quiet": True,
            "no_warnings": True,
            "retries": 2,
            "socket_timeout": 25,
            "logger": _YtdlpLogger(),
            "progress_hooks": [_hook],
        }
        if proxy_url:
            ydl_opts["proxy"] = proxy_url

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if not info:
                    errors.append(f"{url}: Không lấy được thông tin video")
                    continue
                entries = (info.get("entries") or []) if "entries" in info else [info]
                for ent in entries:
                    if not ent:
                        continue
                    # Tìm file thực tế đã tải
                    fp = ""
                    req_dls = ent.get("requested_downloads") or []
                    if req_dls and req_dls[0].get("filepath"):
                        fp = req_dls[0]["filepath"]
                    if not fp:
                        cand = ydl.prepare_filename(ent)
                        if Path(cand).exists():
                            fp = cand
                        elif Path(cand).with_suffix(".mp4").exists():
                            fp = str(Path(cand).with_suffix(".mp4"))
                    if fp and Path(fp).is_file():
                        title = _clean_filename(ent.get("title") or Path(fp).stem, 150)
                        item = DownloadedItem(
                            path=str(Path(fp).resolve()),
                            title=title,
                            source=src,
                            original_link=ent.get("webpage_url") or url,
                            duration=float(ent.get("duration") or 0),
                        )
                        downloaded_this.append(item)
                        results.append(item)
                        if on_item:
                            on_item(item)
                log(f"[{idx}/{len(urls)}] ✅ Xong {len(downloaded_this)} video từ {src}")
        except Exception as e:
            if "DownloadCancelled" in type(e).__name__ or "User stopped" in str(e):
                log("■ Đã dừng tải video.")
                break
            err_msg = f"{url[:60]}: {_redact_proxy_creds(str(e))[:120]}"
            errors.append(err_msg)
            log(f"  ✗ Lỗi: {err_msg}")

    return results, errors
