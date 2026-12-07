"""Cấu hình chung của K2D TOOL v2.0, lưu trong data/settings.json."""
from __future__ import annotations

import json
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SCREENSHOT_DIR = DATA_DIR / "screenshots"
SETTINGS_FILE = DATA_DIR / "settings.json"
LOG_FILE = DATA_DIR / "tool.log"
DB_FILE = DATA_DIR / "tool.db"

DATA_DIR.mkdir(exist_ok=True)
SCREENSHOT_DIR.mkdir(exist_ok=True)

DEFAULTS = {
    # GPM: "global" = GPMLogin Global (API v1, mặc định cổng 9495)
    #      "gpm"    = GPM Login bản VN (API v3, mặc định cổng 19995)
    "gpm_flavor": "global",
    "gpm_base_url": "http://127.0.0.1:9495",
    "orbita_base_url": "http://127.0.0.1:36912",
    "gologin_enabled": False,
    "gologin_mode": "local",         # local (Desktop Orbita :36912) | cloud (GoLogin Cloud Browser)
    "gologin_token": "",             # chỉ giữ key tương thích ngược; token thật lưu mã hóa DPAPI trong data/.gologin_token.dpapi
    "dongvan_api_key": "",
    "window_scale": 0.6,
    "threads": 5,                    # số luồng check / chạy song song
    "upload_threads": 2,             # số luồng upload song song
    "delay_between_posts": 1,        # giây nghỉ giữa 2 video cùng 1 tài khoản
    "delay_between_accounts": 3,     # giây nghỉ trước khi mở profile kế tiếp
    "max_videos_per_account": 10,    # số video tối đa mỗi tài khoản trong 1 lượt chạy
    "upload_mode": "post",           # post | schedule | draft | dry_run
    "default_caption": "",
    "default_hashtags": "",
    "delete_video_after_upload": False,
    "close_profile_after": True,
    "upload_url": "https://www.tiktok.com/tiktokstudio/upload?from=creator_center&tab=video",
    "repeat_enabled": False,
    "repeat_minutes": 60,
    "precheck_video": True,
    "hidden_upload": False,          # "Chạy Ẩn Upload"
    "embed_monitor": True,           # "Đưa vào màn hình"
    "auto_clean_cache": False,       # "Auto dọn cache"
    "clean_on_exit": False,          # "Dọn cache tất cả dự án trước khi thoát"
    "browser_mode": "gpm",           # gpm | chromium | orbita
    # Tab Auto YouTube -> TikTok
    "yt_interval_sec": 1200,         # Giây quét lại
    "yt_recent_min": 1200,           # Quét video mới trong (phút)
    "yt_interval_min": 20,           # giữ tương thích ngược
    "yt_limit": 5,                   # Giới hạn video
    "yt_threads": 3,                 # Luồng quét kênh
    "yt_quality": "720p (Vừa)",      # 480p | 720p (Vừa) | 1080p (Nét) | Tốt nhất
    "yt_api_keys": "",               # Danh sách YouTube Data API v3 Keys (mỗi dòng 1 key)
    "yt_api_locks": {},              # {key: unlock_timestamp} khóa 24h khi hết quota
    "yt_cookie_file": "",
    "yt_output_dir": str(BASE_DIR / "downloads"),
    "yt_fast_mode": False,           # Up siêu tốc (Giữ Profile)
    "yt_hidden_upload": False,       # Chạy Ẩn Upload
    "yt_render_gpu": True,           # Render GPU VGA
    "yt_render_shorts_61s": True,    # Render Shorts > 60s
    "yt_delete_after_up": True,      # Xóa video sau khi Up
    # Telegram Bot
    "telegram_enabled": False,
    "telegram_token": "",
    "telegram_chat_id": "",
}

_lock = threading.Lock()


def load() -> dict:
    data = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
            loaded = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            loaded.pop("yt_rights_ack", None)
            # Di chuyển token GoLogin dạng văn bản thuần (nếu có từ bản cũ) sang lưu mã hóa DPAPI
            legacy_tok = str(loaded.get("gologin_token") or "").strip()
            if legacy_tok:
                try:
                    from .gologin_provider import TOKEN_STORE
                    if not TOKEN_STORE.has_token():
                        TOKEN_STORE.save(legacy_tok)
                    loaded["gologin_token"] = ""
                    loaded.setdefault("gologin_enabled", True)
                    SETTINGS_FILE.write_text(json.dumps(loaded, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass
            loaded["gologin_token"] = ""
            data.update(loaded)
        except Exception:
            pass
    # Chuẩn hóa giá trị chất lượng cũ -> khớp Combobox Tab 2
    qmap = {"720p": "720p (Vừa)", "1080p": "1080p (Nét)"}
    if data.get("yt_quality") in qmap:
        data["yt_quality"] = qmap[data["yt_quality"]]
    out_dir = str(data.get("yt_output_dir") or "").strip()
    if out_dir:
        try:
            if not Path(out_dir).anchor or not Path(Path(out_dir).anchor).exists():
                data["yt_output_dir"] = str(BASE_DIR / "downloads")
        except Exception:
            data["yt_output_dir"] = str(BASE_DIR / "downloads")
    return data


def save(data: dict) -> None:
    clean = dict(data)
    clean["gologin_token"] = ""  # không bao giờ lưu GoLogin API token dạng văn bản thuần trong settings.json
    with _lock:
        SETTINGS_FILE.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
