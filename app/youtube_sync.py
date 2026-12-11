"""Tab 'Auto YouTube -> TikTok' (K2D TOOL v2.0):
- Hỗ trợ YouTube Data API v3 đa key (tự động xoay key & khóa 24h khi hết quota), fallback yt-dlp.
- Quét đa luồng theo chu kỳ (Giây quét lại, Quét video mới trong N phút, Giới hạn video).
- Render Shorts > 61s thông minh bằng GPU VGA (FFmpeg NVENC/AMF/QSV -> fallback CPU).
- Hỗ trợ Up siêu tốc (Giữ Profile), Chạy Ẩn Upload, Xóa video sau khi Up.
- Gửi báo cáo Telegram Bot Realtime chi tiết (Tải / Render / GPM Upload / Tổng cộng).
"""
from __future__ import annotations

import html
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import requests

from . import config
from .db import DB
from .notifier import send_telegram
from .tiktok_uploader import TikTokSession, UploadJob
from .video_render import ensure_shorts_over_61s

QUALITY_HEIGHT = {
    "480p": 480,
    "720p": 720,
    "720p (Vừa)": 720,
    "1080p": 1080,
    "1080p (Nét)": 1080,
    "Tốt nhất": 2160,
}

QUALITY_SHORT = {
    "480p": "480p",
    "720p": "720p",
    "720p (Vừa)": "720p",
    "1080p": "1080p",
    "1080p (Nét)": "1080p",
    "Tốt nhất": "Best",
}


def channel_url(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("http"):
        return raw if re.search(r"/(videos|shorts|streams)/?$", raw) or "watch?v=" in raw else raw.rstrip("/") + "/videos"
    if raw.startswith("@"):
        return f"https://www.youtube.com/{raw}/videos"
    if raw.startswith("UC"):
        return f"https://www.youtube.com/channel/{raw}/videos"
    return f"https://www.youtube.com/@{raw}/videos"


def _extract_channel_id(raw: str, api_key: str) -> str:
    raw = raw.strip()
    if re.fullmatch(r"UC[\w-]{20,}", raw):
        return raw
    m = re.search(r"youtube\.com/channel/(UC[\w-]+)", raw)
    if m:
        return m.group(1)
    handle = raw
    m2 = re.search(r"youtube\.com/(@[^/?#]+)", raw)
    if m2:
        handle = m2.group(1)
    if not handle.startswith("@"):
        handle = "@" + handle
    r = requests.get(
        "https://www.googleapis.com/youtube/v3/channels",
        params={"part": "id", "forHandle": handle, "key": api_key},
        timeout=20,
    )
    if r.status_code == 403 and "quota" in r.text.lower():
        raise _QuotaExceeded(api_key)
    r.raise_for_status()
    body = r.json()
    items = (body.get("items") if isinstance(body, dict) else None) or []
    return str(items[0].get("id") or "") if items and isinstance(items[0], dict) else ""


class _QuotaExceeded(RuntimeError):
    def __init__(self, key: str):
        super().__init__("YouTube API quota exceeded")
        self.key = key


def _get_active_api_key(s: dict) -> str:
    keys = [k.strip() for k in (s.get("yt_api_keys") or "").splitlines() if k.strip()]
    locks: dict = dict(s.get("yt_api_locks") or {})
    now = time.time()
    changed = False
    for k in list(locks):
        if float(locks[k]) <= now:
            locks.pop(k, None)
            changed = True
    if changed:
        s["yt_api_locks"] = locks
        config.save(s)
    for k in keys:
        if k not in locks:
            return k
    return ""


def _lock_api_key(key: str, hours: int = 24) -> None:
    s = config.load()
    locks = dict(s.get("yt_api_locks") or {})
    locks[key] = time.time() + hours * 3600
    s["yt_api_locks"] = locks
    config.save(s)


def _list_new_api_v3(raw_channel: str, limit: int, recent_min: int, s: dict,
                     log: Callable[[str], None]) -> tuple[list[dict], str]:
    """Quét video mới qua YouTube Data API v3 (dùng Uploads playlist = 1 unit/request)."""
    while True:
        key = _get_active_api_key(s)
        if not key:
            return [], ""
        try:
            cid = _extract_channel_id(raw_channel, key)
            if not cid or not cid.startswith("UC"):
                return [], ""
            uploads_pid = "UU" + cid[2:]
            r = requests.get(
                "https://www.googleapis.com/youtube/v3/playlistItems",
                params={"part": "snippet", "playlistId": uploads_pid, "maxResults": max(1, min(50, limit)), "key": key},
                timeout=20,
            )
            if r.status_code == 403 and "quota" in r.text.lower():
                raise _QuotaExceeded(key)
            r.raise_for_status()
            cutoff = datetime.now(timezone.utc) - timedelta(minutes=max(1, recent_min))
            out = []
            for it in r.json().get("items") or []:
                sn = it.get("snippet") or {}
                vid = (sn.get("resourceId") or {}).get("videoId")
                if not vid:
                    continue
                pub = sn.get("publishedAt") or ""
                if pub and recent_min > 0:
                    try:
                        dt = datetime.fromisoformat(pub.replace("Z", "+00:00"))
                        if dt < cutoff:
                            continue
                    except ValueError:
                        pass
                out.append({"id": vid, "title": sn.get("title") or vid, "published": pub})
            return out[:limit], "API v3"
        except _QuotaExceeded as e:
            _lock_api_key(e.key, 24)
            tail = e.key[-4:] if len(e.key) >= 4 else "****"
            log(f"⚠ YouTube API key ***{tail} hết quota -> tự khóa 24h & xoay sang key tiếp theo!")
            s = config.load()


def _yt_dlp_opts(s: dict, **extra) -> dict:
    o = {"quiet": True, "no_warnings": True, "noprogress": True}
    if s.get("yt_cookie_file") and Path(s["yt_cookie_file"]).exists():
        o["cookiefile"] = s["yt_cookie_file"]
    o.update(extra)
    return o


def list_new(raw_channel: str, limit: int, s: dict, log: Callable[[str], None] = lambda _m: None) -> tuple[list[dict], str]:
    recent_min = int(s.get("yt_recent_min") or 1200)
    if _get_active_api_key(s):
        try:
            items, mode = _list_new_api_v3(raw_channel, limit, recent_min, s, log)
            if mode:
                return items, mode
        except Exception as e:  # noqa: BLE001
            safe_err = re.sub(r"([?&]key=)[^&\s'\"\)]+", r"\1[REDACTED]", str(e), flags=re.I)
            log(f"⚠ API v3 lỗi ({safe_err}), chuyển sang yt-dlp...")

    import yt_dlp
    with yt_dlp.YoutubeDL(_yt_dlp_opts(s, extract_flat=True, playlistend=limit)) as ydl:
        info = ydl.extract_info(channel_url(raw_channel), download=False)
    if not isinstance(info, dict):
        return [], "yt-dlp"
    entries = info.get("entries") or []
    out = []
    for e in entries:
        if isinstance(e, dict) and e.get("id") and not str(e["id"]).startswith("UC"):
            out.append({"id": e["id"], "title": e.get("title") or e["id"]})
    return out[:limit], "yt-dlp"


def download(video_id: str, folder: Path, s: dict) -> tuple[Path, float]:
    import yt_dlp
    t0 = time.perf_counter()
    h = QUALITY_HEIGHT.get(s.get("yt_quality", "720p (Vừa)"), 720)
    folder.mkdir(parents=True, exist_ok=True)
    opts = _yt_dlp_opts(
        s,
        outtmpl=str(folder / "%(id)s.%(ext)s"),
        merge_output_format="mp4",
        format=f"bv*[height<={h}]+ba/b[height<={h}]/b",
    )
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
        if not isinstance(info, dict):
            raise RuntimeError("Không lấy được thông tin video từ YouTube")
        path = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
    if not path.exists():
        # tìm bất kỳ file nào bắt đầu bằng video_id
        cands = list(folder.glob(f"{video_id}.*"))
        if cands:
            path = cands[0]
        else:
            raise RuntimeError("Không thấy file sau khi tải")
    return path, time.perf_counter() - t0


class YTWatcher:
    def __init__(self, db: DB, log: Callable[[str], None], on_change: Callable[[], None], runner):
        self.db, self.log, self.on_change, self.runner = db, log, on_change, runner
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self._upload_lock = threading.Lock()
        self._fast_sessions: dict[int, tuple] = {}  # acc_id -> (client, profile_id, TikTokSession)

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def start(self) -> bool:
        if self.running:
            return False
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        return True

    def stop(self) -> None:
        self.stop_event.set()
        self._close_fast_sessions()

    def _close_fast_sessions(self) -> None:
        with self._upload_lock:
            for acc_id, (cli, pid, ses) in list(self._fast_sessions.items()):
                try:
                    ses.__exit__(None, None, None)
                except Exception:
                    pass
                try:
                    cli.stop(pid)
                except Exception:
                    pass
                self._fast_sessions.pop(acc_id, None)

    def _upload_direct(self, acc, video_path: Path, title: str, s: dict) -> tuple[bool, float, str]:
        """Upload trực tiếp 1 video lên tài khoản TikTok đích (hỗ trợ Up siêu tốc giữ profile)."""
        t0 = time.perf_counter()
        fast = bool(s.get("yt_fast_mode"))
        hidden = bool(s.get("yt_hidden_upload"))
        uname = acc["username"] or acc["profile_name"]
        s_run = dict(s)
        s_run["hidden_upload"] = hidden

        with self._upload_lock:
            cli = None
            ses = None
            opened_here = False
            stored_fast = False
            try:
                if fast and acc["id"] in self._fast_sessions:
                    cli, _, ses = self._fast_sessions[acc["id"]]
                else:
                    self.log(f"[{acc['profile_id']}] Đang khởi tạo trình duyệt...")
                    cli, res = self.runner._start_profile(acc, s_run, 0)
                    opened_here = True
                    ses = TikTokSession(res.cdp_url, lambda m: self.log(f"[@{uname}] {m.strip()}"), s["upload_url"])
                    ses.__enter__()
                    self.runner._apply_cookie(ses, acc)
                    # Không cache phiên Camoufox chéo thread ThreadPoolExecutor (Playwright sync gắn chặt 1 thread)
                    if fast and not str(res.cdp_url).startswith("camoufox://"):
                        self._fast_sessions[acc["id"]] = (cli, acc["profile_id"], ses)
                        stored_fast = True

                self.log(f"🚀 Bắt đầu Upload video lên TikTok cho tài khoản @{uname}...")
                job = UploadJob(
                    video_path=str(video_path),
                    caption=title,
                    hashtags=[],
                    mode=s.get("upload_mode", "post"),
                    privacy="public",
                )
                reason = ses.upload(job)
                self.db.mark_uploaded(acc["id"])
                self.log(f"[@{uname}] ✅ Đã POST thành công: {title[:70]}")
                return True, time.perf_counter() - t0, reason
            except Exception as e:  # noqa: BLE001
                self.log(f"[@{uname}] ✗ Lỗi upload: {e}")
                # Nếu lỗi trong fast session -> đóng session để lần sau mở mới
                if fast and acc["id"] in self._fast_sessions:
                    try:
                        ses.__exit__(None, None, None)
                    except Exception:
                        pass
                    try:
                        cli.stop(acc["profile_id"])
                    except Exception:
                        pass
                    self._fast_sessions.pop(acc["id"], None)
                    stored_fast = False
                return False, time.perf_counter() - t0, str(e)
            finally:
                if opened_here and not stored_fast:
                    try:
                        if ses:
                            ses.__exit__(None, None, None)
                    except Exception:
                        pass
                    try:
                        if cli:
                            cli.stop(acc["profile_id"])
                    except Exception:
                        pass
                    if not fast:
                        self.log(f"[@{uname}] ℹ [Siêu Tốc: TẮT] Đóng Profile sau khi upload xong. Khi có video mới sẽ tự mở lại.")

    def _send_yt_telegram(self, s: dict, acc, ch, v: dict, detected_str: str,
                          dl_s: float, render_s: float, up_ok: bool, up_s: float) -> None:
        if not s.get("telegram_enabled"):
            return
        uname = acc["username"] or acc["profile_name"]
        qual = QUALITY_SHORT.get(s.get("yt_quality", "720p (Vừa)"), "720p")
        total_s = dl_s + render_s + up_s
        up_badge = f"✅ OK ({up_s:.2f}s)" if up_ok else f"❌ LỖI ({up_s:.2f}s)"
        msg = (
            f"✅ <b>VIDEO SHORT HOÀN THÀNH</b>\n\n"
            f"👤 <b>Tài khoản TikTok đích:</b>\n@{html.escape(uname)}\n"
            f"📺 <b>Channel YouTube:</b>\n{html.escape(ch['channel'])}\n"
            f"🎵 <b>Tiêu đề:</b> {html.escape(v['title'])}\n"
            f"▶️ <b>Link YouTube:</b> https://www.youtube.com/watch?v={v['id']}\n"
            f"⏰ <b>Phát hiện lúc:</b> {detected_str}\n"
            f"🎬 <b>Chất lượng tải:</b> {qual}\n"
            f"⚙️ <b>Thời gian xử lý:</b>\n"
            f"• Tải video: {dl_s:.2f}s\n"
            f"• Render (FFmpeg): {render_s:.2f}s\n"
            f"• GPM Upload: {up_badge}\n"
            f"• Tổng cộng: {total_s:.2f}s"
        )
        ok, err = send_telegram(s.get("telegram_token", ""), s.get("telegram_chat_id", ""), msg)
        if not ok:
            self.log(f"⚠ Telegram lỗi: {err}")

    def _process_channel(self, ch, s: dict) -> None:
        if self.stop_event.is_set():
            return
        if not ch["account_id"]:
            self.db.x("UPDATE yt_channels SET status=? WHERE id=?", ("Chưa chọn TK TikTok", ch["id"]))
            return
        acc = self.db.account(ch["account_id"])
        if not acc:
            self.db.x("UPDATE yt_channels SET status=? WHERE id=?", ("TK không tồn tại", ch["id"]))
            return
        try:
            self.db.x("UPDATE yt_channels SET status='Đang quét...' WHERE id=?", (ch["id"],))
            self.on_change()
            has_api = bool(_get_active_api_key(s))
            self.log(f"🔍 Đang quét kênh: {ch['channel']} (Chế độ: {'API v3' if has_api else 'yt-dlp'})...")
            seen = self.db.yt_seen(ch["id"])
            items, mode = list_new(ch["channel"], int(s.get("yt_limit") or 5), s, self.log)
            new_vids = [v for v in items if v["id"] not in seen]
            if not new_vids:
                self.db.x("UPDATE yt_channels SET status=? WHERE id=?", (f"Sẵn sàng ({time.strftime('%H:%M')})", ch["id"]))
                self.on_change()
                return

            folder = Path(ch["folder"] or s.get("yt_output_dir") or (config.BASE_DIR / "downloads"))
            folder = folder / re.sub(r"[^\w@.-]", "_", ch["channel"])[:60]

            for v in reversed(new_vids):
                if self.stop_event.is_set():
                    break
                detected_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
                uname = acc["username"] or acc["profile_name"]
                self.log(f"⚡ Phát hiện video mới -> Chuẩn bị cho Profile @{uname}...")
                self.db.x("UPDATE yt_channels SET status=? WHERE id=?", (f"Tải {v['id']}", ch["id"]))
                self.on_change()

                self.log(f"📥 Bắt đầu tải video: {v['title'][:70]} ({mode})...")
                raw_path, dl_s = download(v["id"], folder, s)
                self.log(f"✅ Đã tải xong video: {raw_path.name} ({dl_s:.2f}s)")

                final_path = raw_path
                render_s = 0.0
                if s.get("yt_render_shorts_61s"):
                    self.db.x("UPDATE yt_channels SET status=? WHERE id=?", (f"Render {v['id']}", ch["id"]))
                    self.on_change()
                    final_path, render_s, _ = ensure_shorts_over_61s(
                        raw_path, folder, use_gpu=bool(s.get("yt_render_gpu", True)), log=self.log
                    )

                title = ch["title_tpl"] or v["title"]
                self.db.x("UPDATE yt_channels SET status=? WHERE id=?", (f"Upload {v['id']}", ch["id"]))
                self.on_change()
                up_ok, up_s, reason = self._upload_direct(acc, final_path, title, s)

                if up_ok:
                    self.db.yt_mark(ch["id"], v["id"])
                    self._send_yt_telegram(s, acc, ch, v, detected_str, dl_s, render_s, up_ok, up_s)
                    if s.get("yt_delete_after_up"):
                        for fp in {raw_path, final_path}:
                            try:
                                if fp.exists():
                                    os.remove(fp)
                            except OSError:
                                pass
                else:
                    self._send_yt_telegram(s, acc, ch, v, detected_str, dl_s, render_s, False, up_s)

            self.db.x("UPDATE yt_channels SET status=? WHERE id=?", ("Sẵn sàng", ch["id"]))
        except Exception as e:  # noqa: BLE001
            safe_err = re.sub(r"([?&]key=)[^&\s'\"\)]+", r"\1[REDACTED]", str(e), flags=re.I)
            self.db.x("UPDATE yt_channels SET status=? WHERE id=?", (f"Lỗi: {safe_err[:45]}", ch["id"]))
            self.log(f"✗ [{ch['channel']}] Lỗi: {safe_err}")
        self.on_change()

    def scan_once(self, s: dict) -> None:
        channels = self.db.yt_channels()
        if not channels:
            return
        workers = max(1, min(int(s.get("yt_threads") or 3), len(channels)))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(self._process_channel, ch, s) for ch in channels]
            for f in futs:
                if self.stop_event.is_set():
                    for pf in futs:
                        pf.cancel()
                    break
                try:
                    f.result()
                except Exception:
                    pass

    def _loop(self) -> None:
        self.log("▶ Cỗ máy theo dõi YouTube đã kích hoạt (API v3 & yt-dlp & GPM).")
        while not self.stop_event.is_set():
            s = config.load()
            self.scan_once(s)
            wait_sec = max(10, int(s.get("yt_interval_sec") or 1200))
            if self.stop_event.wait(wait_sec):
                break
        self._close_fast_sessions()
        self.log("■ Cỗ máy theo dõi YouTube đã dừng.")
        self.on_change()
