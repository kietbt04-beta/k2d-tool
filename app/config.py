"""Cấu hình chung của K2D TOOL v2.0, lưu trong data/settings.json."""
from __future__ import annotations

import json
import os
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
    "dongvan_api_key": "",
    "window_scale": 1.0,
    "browser_grid_cols": 0,          # 0 = Tự động chia cột không đè nhau (vd: 2, 3, 4)
    "browser_win_w": 0,              # 0 = Tự động vừa màn hình (px)
    "browser_win_h": 0,              # 0 = Tự động vừa màn hình (px)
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
    "browser_mode": "camoufox",      # camoufox (Firefox C++ Anti-Detect) | builtin (Chrome) | gpm
    "camoufox_geoip": True,          # Tự khớp Quốc gia / Múi giờ / Ngôn ngữ theo IP Proxy hoặc VPN
    "camoufox_humanize": True,       # Mô phỏng di chuyển chuột tự nhiên như người thật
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
            if isinstance(loaded, dict):
                for stale_k in ("yt_rights_ack", "gologin_token", "gologin_enabled", "gologin_mode", "orbita_base_url"):
                    loaded.pop(stale_k, None)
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
    for stale_k in ("gologin_token", "gologin_enabled", "gologin_mode", "orbita_base_url"):
        clean.pop(stale_k, None)
    with _lock:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_FILE)
