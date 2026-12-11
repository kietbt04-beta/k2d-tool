"""Bộ chạy đa luồng K2D TOOL v2.0: xử lý upload, check login, auto login, BKT, KYC,
doanh thu, quốc gia, PayPal, kháng cáo, thùng rác video & quét vi phạm."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import config, tiktok_api
from .camoufox_browser import CAMOUFOX
from .db import DB
from .gpm_client import GPMClient, GPMError
from .local_browser import BROWSER_DIR, LOCAL
from .notifier import send_telegram
from .tiktok_uploader import ContentModerationBlocked, NotLoggedIn, TikTokSession, UploadJob, parse_posted


def clean_browser_cache(profile_id: str | None = None) -> int:
    """Dọn thư mục cache của Chromium cục bộ (hoặc tất cả dự án nếu profile_id=None)."""
    removed = 0
    roots = [BROWSER_DIR / profile_id] if profile_id else (list(BROWSER_DIR.iterdir()) if BROWSER_DIR.exists() else [])
    for r in roots:
        if not r.is_dir():
            continue
        for sub in ("Default/Cache", "Default/Code Cache", "Default/GPUCache", "ShaderCache", "GrShaderCache"):
            target = r / sub
            if target.exists():
                try:
                    shutil.rmtree(target, ignore_errors=True)
                    removed += 1
                except OSError:
                    pass
    return removed


def split_tags(text: str) -> list[str]:
    return [t for t in text.replace(",", " ").split() if t.strip()]


def precheck_video(path: str) -> str:
    p = Path(path)
    if not p.exists():
        return "File không tồn tại"
    if p.stat().st_size < 10_000:
        return "File quá nhỏ / hỏng"
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return ""
    try:
        cf = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
        out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height:format=duration", "-of", "json", str(p)],
                             capture_output=True, timeout=30, creationflags=cf)
        info = json.loads(out.stdout or b"{}")
        stream = (info.get("streams") or [None])[0]
        if not stream:
            return "File không có luồng video"
        dur = float(info.get("format", {}).get("duration", 0))
        if dur < 1:
            return "Video ngắn hơn 1 giây"
        if dur > 60 * 60:
            return "Video dài quá 60 phút (TikTok Studio không nhận)"
    except Exception:
        return ""
    return ""


class Runner:
    FAST_SCAN_TASKS = frozenset({
        "check", "stats", "country", "full", "videos", "open", "sync_cookie_from_browser",
        "check_bkt", "check_kyc", "scan_revenue", "check_paypal", "update_id",
    })

    def __init__(self, db: DB, log: Callable[[str], None], on_change: Callable[[], None]):
        self.db = db
        self._log = log
        self.on_change = on_change
        self.stop_event = threading.Event()
        self.threads: list[threading.Thread] = []
        self.activity = "Sẵn sàng"
        self.live: dict[int, dict] = {}
        self.video_states: dict[int, str] = {}   # video_id -> pill 1 ('Đang chạy' / 'Done' / 'Lỗi')
        self.video_steps: dict[int, str] = {}    # video_id -> pill 2 ('Đang tải vid' / 'Đang bấm nút' ...)
        self.acc_stops: set[int] = set()         # dừng riêng từng kênh trong MonitorWindow
        self.on_upload_done: Callable[[int, int], None] | None = None
        self.on_videos_done: Callable[[int, int, int], None] | None = None  # (acc_id, total, vvp)
        self.on_notice: Callable[[str, str], None] | None = None  # (title, message)
        self._slots = queue.Queue()
        self._task_extra: dict = {}
        self._current_task: str = ""
        self._upload_ok = 0
        self._upload_fail = 0
        self._login_ok = 0
        self._login_fail = 0
        self._login_notes: list[str] = []
        self._apply_bkt_notes: list[str] = []
        self._same_ip_login_lock = threading.Lock()
        self._next_same_ip_slot = 0.0
        self._stats_lock = threading.Lock()

    def log(self, msg: str) -> None:
        line = time.strftime("[%H:%M:%S] ") + msg
        self._log(line)
        if msg[:1] in "▶✔■⏳✅✗⚠":
            self.activity = msg
        try:
            with open(config.LOG_FILE, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d ") + line + "\n")
        except OSError:
            pass

    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self.threads)

    def gpm(self, s: dict) -> GPMClient:
        return GPMClient(s["gpm_base_url"], s["gpm_flavor"])

    # ------------------------------------------------------------- public
    def start(self, task: str, account_ids: list[int], extra: dict | None = None) -> bool:
        if self.running:
            self.log("⚠ Đang có tác vụ chạy, hãy đợi hoặc bấm Dừng.")
            return False
        s = config.load()
        self.stop_event.clear()
        self.acc_stops.clear()
        self._task_extra = dict(extra or {})
        self._current_task = task
        self._batch_total = max(1, len(account_ids))
        self._upload_ok = 0
        self._upload_fail = 0
        self._login_ok = 0
        self._login_fail = 0
        self._login_notes = []
        self._apply_bkt_notes = []
        self._next_same_ip_slot = 0.0
        q: queue.Queue[int] = queue.Queue()
        for a in account_ids:
            q.put(a)
        th_key = "upload_threads" if task == "upload" else "threads"
        n = max(1, min(int(s.get(th_key) or s["threads"]), len(account_ids)))
        self._slots = queue.Queue()
        for i in range(n):
            self._slots.put(i)
        handlers = {
            "upload": self._do_upload,
            "check": self._do_check,
            "open": self._do_open,
            "stats": self._do_stats,
            "videos": self._do_videos,
            "country": self._do_country,
            "full": self._do_full,
            # K2D TOOL v2.0 tasks
            "auto_login": self._do_auto_login,
            "hotmail_login": self._do_hotmail_login,
            "apply_bkt": self._do_apply_bkt,
            "check_bkt": self._do_check_bkt,
            "check_kyc": self._do_check_kyc,
            "scan_revenue": self._do_scan_revenue,
            "opt_out_crp": self._do_opt_out_crp,
            "set_min_pay": self._do_set_min_pay,
            "link_paypal": self._do_link_paypal,
            "check_paypal": self._do_check_paypal,
            "update_id": self._do_update_id,
            "appeal": self._do_appeal,
            "trash_scan": self._do_trash_scan,
            "trash_restore": self._do_trash_restore,
            "trash_purge": self._do_trash_purge,
            "bulk_edit_profile": self._do_bulk_edit_profile,
            "bulk_account_privacy": self._do_bulk_account_privacy,
            "bulk_video_privacy": self._do_bulk_video_privacy,
            "sync_cookie_from_browser": self._do_sync_cookie_from_browser,
        }
        fn = handlers[task]
        self.threads = [threading.Thread(target=self._loop, args=(q, fn, s, task), daemon=True) for _ in range(n)]
        for t in self.threads:
            t.start()
        threading.Thread(target=self._join, args=(task, list(account_ids)), daemon=True).start()
        self.log(f"▶ Bắt đầu '{task}' cho {len(account_ids)} tài khoản, {n} luồng")
        return True

    def stop(self) -> None:
        self.stop_event.set()
        self.log("■ Đang dừng... (các bước đang chạy dở sẽ dừng ngay sau khi hoàn tất)")

    def stop_account(self, acc_id: int) -> None:
        self.acc_stops.add(acc_id)
        self.log(f"■ Yêu cầu dừng riêng kênh #{acc_id}...")

    # ----------------------------------------------------------- internal
    def _join(self, task: str, ids: list[int] | None = None) -> None:
        for t in self.threads:
            t.join()
        if task == "open":
            s_cur = config.load()
            LOCAL.arrange_windows(
                cols=int(s_cur.get("browser_grid_cols") or 0),
                win_w=int(s_cur.get("browser_win_w") or 0),
                win_h=int(s_cur.get("browser_win_h") or 0),
            )
        n = len(ids or [])
        labels = {
            "country": f"✅ Đã quét xong Quốc Gia (QG) ({n} tài khoản)",
            "check_bkt": f"✅ Đã quét xong Kiếm Tiền Beta ({n} tài khoản)",
            "apply_bkt": f"✅ Đã xử lý Gửi đơn BKT ({n} tài khoản)",
            "check_kyc": f"✅ Đã quét xong KYC ({n} tài khoản)",
            "check_paypal": f"✅ Đã quét xong Tài khoản PayPal ({n} tài khoản)",
            "scan_revenue": f"✅ Đã quét xong Doanh Thu / Số Dư ({n} tài khoản)",
            "full": f"✅ Đã quét xong Chỉ số kênh ({n} tài khoản)",
            "check": f"✅ Đã check Login ({n} tài khoản)",
            "auto_login": (
                f"✅ Đăng nhập tự động thành công ({self._login_ok}/{n} tài khoản)"
                if self._login_fail == 0 and self._login_ok > 0
                else (
                    f"✗ Đăng nhập tự động thất bại ({self._login_fail}/{n} tài khoản)"
                    if self._login_ok == 0
                    else f"⚠ Đăng nhập tự động: OK {self._login_ok} · Lỗi {self._login_fail}"
                )
            ),
            "bulk_edit_profile": f"✅ Hoàn tất Đổi thông tin hồ sơ ({n} tài khoản)",
            "bulk_account_privacy": f"✅ Hoàn tất Đổi chế độ Riêng tư tài khoản ({n} tài khoản)",
            "bulk_video_privacy": f"✅ Hoàn tất Đổi Quyền riêng tư video hàng loạt ({n} tài khoản)",
            "sync_cookie_from_browser": f"✅ Hoàn tất Lấy Cookie từ Trình duyệt ({n} tài khoản)",
            "upload": f"✅ Hoàn tất Upload (Thành công: {self._upload_ok} · Thất bại: {self._upload_fail})",
        }
        self.log(labels.get(task, f"✔ Hoàn tất tác vụ '{task}' ({n} tài khoản)"))
        self.on_change()
        if task == "auto_login" and self._login_fail > 0 and self.on_notice and self._login_notes:
            try:
                notes = list(self._login_notes)
                body = "\n".join(notes[:20])
                if len(notes) > 20:
                    body += f"\n... và {len(notes) - 20} tài khoản khác (xem thêm trong Log)."
                self.on_notice("Đăng nhập tự động", body)
            except Exception:
                pass
        if task == "apply_bkt" and self.on_notice and self._apply_bkt_notes:
            try:
                notes = list(self._apply_bkt_notes)
                body = "\n".join(notes[:20])
                if len(notes) > 20:
                    body += f"\n... và {len(notes) - 20} tài khoản khác (xem thêm trong Log)."
                self.on_notice("Đăng ký Bật Kiếm Tiền", body)
            except Exception:
                pass
        if task == "upload" and self.on_upload_done and (self._upload_ok or self._upload_fail):
            try:
                self.on_upload_done(self._upload_ok, self._upload_fail)
            except Exception:
                pass
        s = config.load()
        if task == "upload" and s["repeat_enabled"] and ids and not self.stop_event.is_set():
            mins = max(1, int(s["repeat_minutes"]))
            self.log(f"⏳ Chạy lặp: đợi {mins} phút rồi đăng tiếp (bấm Dừng để thoát)")
            if not self.stop_event.wait(mins * 60):
                self.start(task, ids)

    def _loop(self, q: queue.Queue, fn, s: dict, task: str = "") -> None:
        is_fast = task in self.FAST_SCAN_TASKS
        while not self.stop_event.is_set():
            try:
                acc_id = q.get_nowait()
            except queue.Empty:
                return
            acc = self.db.account(acc_id)
            if not acc:
                continue
            slot = self._slots.get()
            try:
                fn(acc, s, slot)
            except Exception as e:  # noqa: BLE001
                self.log(f"[{acc['profile_name']}] ✗ Lỗi: {e}")
                self.db.update_account(acc_id, status=f"Lỗi: {str(e)[:60]}")
            finally:
                self._slots.put(slot)
                if s["close_profile_after"] and fn not in (self._do_open, self._do_link_paypal):
                    with self._stats_lock:
                        self.live.pop(acc_id, None)
                self.on_change()
            if not q.empty():
                wait_sec = 0.05 if is_fast else float(s["delay_between_accounts"])
                if wait_sec > 0:
                    self.stop_event.wait(wait_sec)

    def _window(self, slot: int, s: dict | None = None, total: int = 0) -> tuple[str, str]:
        cfg = s if s is not None else config.load()
        if cfg.get("hidden_upload") and getattr(self, "_current_task", "") != "open":
            return f"{-3000 - slot * 50},0", "480,760"
        from . import winembed
        n = max(1, int(total or getattr(self, "_batch_total", 1)))
        cols = int(cfg.get("browser_grid_cols") or 0)
        win_w = int(cfg.get("browser_win_w") or 0)
        win_h = int(cfg.get("browser_win_h") or 0)
        slots = winembed.compute_grid_slots(n, cols=cols, win_w=win_w, win_h=win_h)
        x, y, w, h = slots[slot % len(slots)]
        return f"{x},{y}", f"{w},{h}"

    def set_live(self, acc_id: int, **kw) -> None:
        with self._stats_lock:
            self.live.setdefault(acc_id, {}).update(kw)

    def live_snapshot(self) -> dict[int, dict]:
        with self._stats_lock:
            return {k: dict(v) for k, v in self.live.items()}

    def _start_profile(self, acc, s: dict, slot: int, start_url: str = "", manual: bool = False):
        if slot > 0:
            time.sleep(min(0.9, slot * 0.15))  # giãn nhẹ tránh đụng cổng CDP khi mở nhiều profile cùng lúc
        running_local = sum(1 for pid_k in list(LOCAL.procs) if LOCAL.is_running(pid_k))
        batch_n = max(getattr(self, "_batch_total", 1), running_local + (0 if LOCAL.is_running(str(acc["profile_id"] or "")) else 1))
        pos, size = self._window(slot, s, total=batch_n)
        pid_str = str(acc["profile_id"] or "")
        mode = (s.get("browser_mode") or "camoufox").lower()

        if mode == "camoufox":
            px_lbl = "Proxy" if acc["proxy"] else "IP máy / VPN"
            self.log(f"[{acc['profile_name']}] 🦊 Mở Camoufox (Firefox C++ Anti-Detect · {px_lbl})...")
            res = CAMOUFOX.prepare(
                pid_str,
                proxy=acc["proxy"] or "",
                ptype=acc["ptype"] or "http",
                geoip=bool(s.get("camoufox_geoip", True)),
                humanize=bool(s.get("camoufox_humanize", True)),
                window_size=size,
                headless=bool(s.get("hidden_upload", False)),
            )
            self.set_live(acc["id"], name=acc["profile_name"], username=acc["username"], pid=res.pid,
                          hwnd=res.hwnd, status="Đã mở (Camoufox)", video="")
            return CAMOUFOX, res

        use_builtin = (
            mode == "builtin"
            or pid_str.startswith("local-")
            or (acc["browser_type"] or "").lower() == "local"
        )
        if use_builtin:
            self.log(f"[{acc['profile_name']}] 🌐 Mở K2D Chrome (Tích hợp)...")
            scale = float(s.get("window_scale") or 1.0)
            res = LOCAL.start(
                pid_str,
                proxy=acc["proxy"] or "",
                window_pos=pos,
                window_size=size,
                ptype=acc["ptype"] or "http",
                start_url=start_url,
                scale=scale,
            )
            self.set_live(acc["id"], name=acc["profile_name"], username=acc["username"], pid=res.pid,
                          hwnd=res.hwnd, status="Đã mở", video="")
            return LOCAL, res
        gpm = self.gpm(s)
        self.log(f"[{acc['profile_name']}] Mở profile GPM...")
        res = gpm.start(acc["profile_id"], float(s["window_scale"]), pos, size)
        self.set_live(acc["id"], name=acc["profile_name"], username=acc["username"], pid=res.pid,
                      hwnd=res.hwnd, status="Đã mở", video="")
        return gpm, res

    @staticmethod
    def _apply_cookie(ses, acc) -> None:
        if acc["cookie"]:
            ses.import_cookies(acc["cookie"])

    def _save_synced_cookie(self, acc, ck: str) -> None:
        name = acc["profile_name"] or acc["profile_id"]
        if not ck:
            return
        fields: dict = {"cookie": ck}
        tmp_acc = dict(acc)
        tmp_acc["cookie"] = ck
        chk = tiktok_api.api_check_login(tmp_acc)
        if chk and chk.get("logged"):
            fields["logged"] = "Yes"
            fields["status"] = "Sẵn sàng"
            if chk.get("username"):
                fields["username"] = chk["username"]
            if chk.get("country"):
                fields["country"] = chk["country"]
            self.log(f"[{name}] 🍪 Đã đồng bộ Cookie thành công -> Logged: Yes"
                     f"{(' @' + chk['username']) if chk.get('username') else ''}")
        else:
            fields["logged"] = "No"
            fields["status"] = "Chưa login"
            self.log(f"[{name}] 🍪 Đã lưu Cookie nhưng chưa phát hiện phiên đăng nhập TikTok (Logged: No)")
        self.db.update_account(acc["id"], **fields)
        self.on_change()

    # ------------------------------------------------------------ basic tasks
    def _do_open(self, acc, s: dict, slot: int) -> None:
        mode = (s.get("browser_mode") or "camoufox").lower()
        if mode == "camoufox":
            px_lbl = "Proxy" if acc["proxy"] else "IP máy / VPN"
            self.log(f"[{acc['profile_name']}] 🦊 Mở Camoufox (Firefox C++ · {px_lbl}) để đăng nhập/nuôi kênh...")
            CAMOUFOX.open_manual(
                str(acc["profile_id"]),
                proxy=acc["proxy"] or "",
                ptype=acc["ptype"] or "http",
                cookie=acc["cookie"] or "",
                geoip=bool(s.get("camoufox_geoip", True)),
                humanize=bool(s.get("camoufox_humanize", True)),
                on_cookie_sync=lambda ck, a=acc: self._save_synced_cookie(a, ck),
                on_close=lambda a_id=acc["id"]: (
                    self.db.update_account(a_id, status="Sẵn sàng"),
                    self.on_change(),
                ),
                log=self.log,
            )
            self.db.update_account(acc["id"], status="Đang mở (Camoufox)")
            self.log(f"[{acc['profile_name']}] 💡 Đăng nhập TikTok xong cứ đóng cửa sổ (hoặc chuột phải '🍪 Lấy Cookie') — tool sẽ tự lưu Cookie!")
            return

        url = "https://www.tiktok.com/" if acc["cookie"] else "https://www.tiktok.com/login"
        pid_str = str(acc["profile_id"] or "")
        is_local = (
            mode == "builtin"
            or pid_str.startswith("local-")
            or (acc["browser_type"] or "").lower() == "local"
        )
        # Kiểm tra profile Chrome đã có file Cookies lưu phiên thật trên ổ đĩa chưa:
        # nếu ĐÃ CÓ thì mở thẳng Chrome thuần (KHÔNG gắn Playwright/CDP, không can thiệp JS)
        from .local_browser import safe_profile_dir
        udir = safe_profile_dir(pid_str)
        has_saved_cookies = (
            (udir / "Default" / "Network" / "Cookies").exists()
            or (udir / "Default" / "Cookies").exists()
        )
        need_seed_cookie = is_local and bool(acc["cookie"]) and not has_saved_cookies
        cli, res = self._start_profile(
            acc, s, slot, start_url="about:blank" if need_seed_cookie else url, manual=True
        )
        if cli is LOCAL and need_seed_cookie:
            try:
                with TikTokSession(res.cdp_url, self.log, reuse_page=True) as ses:
                    self._apply_cookie(ses, acc)
                    ses.page.goto("https://www.tiktok.com/", wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass
        self.db.update_account(acc["id"], status="Đang mở")
        if cli is LOCAL:
            LOCAL.arrange_windows(
                cols=int(s.get("browser_grid_cols") or 0),
                win_w=int(s.get("browser_win_w") or 0),
                win_h=int(s.get("browser_win_h") or 0),
            )
            self.log(f"[{acc['profile_name']}] 💡 Đăng nhập TikTok xong hãy chuột phải -> '🍪 Lấy Cookie từ Trình duyệt' để lưu cookie quét nhanh!")

    def _do_sync_cookie_from_browser(self, acc, s: dict, slot: int) -> None:
        """Lấy Cookie đăng nhập mới nhất từ Camoufox / K2D Chrome đang mở (hoặc mở tạm) và lưu vào DB."""
        name = acc["profile_name"] or acc["profile_id"]
        pid_str = str(acc["profile_id"] or "")

        # 1. Nếu Camoufox đang mở thủ công -> hút thẳng Cookie trên thread Camoufox (0 mở cửa sổ mới)
        if CAMOUFOX.is_running(pid_str):
            ck = CAMOUFOX.grab_cookies_now(pid_str)
            if not ck:
                self.log(f"[{name}] ⚠ Chưa thấy Cookie TikTok nào trong Camoufox (hãy đăng nhập TikTok trước).")
                return
            self._save_synced_cookie(acc, ck)
            return

        # 2. Nếu K2D Chrome đang mở sẵn hoặc cần mở tạm để đọc cookie
        already_open = LOCAL.is_running(pid_str)
        cdp = LOCAL.get_cdp(pid_str)
        cli = LOCAL
        opened_here = False
        if not cdp:
            cli, res = self._start_profile(acc, s, slot)
            cdp = res.cdp_url
            opened_here = True
        try:
            with TikTokSession(cdp, self.log, reuse_page=True) as ses:
                ck = ses.export_cookies()
            if not ck:
                self.log(f"[{name}] ⚠ Chưa thấy Cookie TikTok nào trong trình duyệt (hãy đăng nhập TikTok trước).")
                return
            self._save_synced_cookie(acc, ck)
        finally:
            if opened_here and not already_open and s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def _do_check(self, acc, s: dict, slot: int) -> None:
        """3. Quét tình trạng Logged — 100% thuần HTTP Request (không mở trình duyệt)."""
        api_res = tiktok_api.api_check_login(dict(acc))
        if api_res is None:
            self.db.update_account(acc["id"], status="Lỗi mạng/Proxy")
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Không kết nối được TikTok (kiểm tra mạng/proxy)")
            return
        ok = bool(api_res["logged"])
        if api_res.get("reason") == "no_cookie":
            st_txt = "Chưa có cookie"
        else:
            st_txt = "Sẵn sàng" if ok else "Chưa login"
        fields: dict = {"logged": "Yes" if ok else "No", "status": st_txt}
        if api_res.get("username"):
            fields["username"] = api_res["username"]
        if api_res.get("country"):
            fields["country"] = api_res["country"]
        if api_res.get("avatar_url"):
            avt_p = tiktok_api.download_channel_avatar(dict(acc), api_res["avatar_url"], username=api_res.get("username") or acc["username"])
            if avt_p:
                fields["avt_path"] = avt_p
        self.db.update_account(acc["id"], **fields)
        self.log(f"[{acc['profile_name']}] [HTTP] 🔍 Login: {'Yes' if ok else 'No'} ({st_txt})"
                 f"{(' @' + api_res['username']) if api_res.get('username') else ''}")

    def _do_update_id(self, acc, s: dict, slot: int) -> None:
        """26. Cập nhật lại ID kênh — 100% thuần HTTP Request (không mở trình duyệt) + đồng bộ tên sang GPM."""
        if not acc["cookie"]:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Chưa có cookie để cập nhật ID kênh")
            return
        res = tiktok_api.api_check_login(dict(acc))
        if not res or not res.get("logged") or not res.get("username"):
            self.db.update_account(acc["id"], logged="No", status="Chưa login")
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Không đọc được ID kênh (chưa đăng nhập hoặc cookie hết hạn)")
            return
        username = res["username"]
        upd = {"username": username, "profile_name": username, "logged": "Yes", "status": "Sẵn sàng"}
        if res.get("country"):
            upd["country"] = res["country"]
        self.db.update_account(acc["id"], **upd)
        if s.get("browser_mode") == "gpm" and not str(acc["profile_id"]).startswith("local-"):
            try:
                self.gpm(s).update_profile(acc["profile_id"], name=username)
            except Exception:
                pass
        self.log(f"[{acc['profile_name']}] [HTTP] 🔄 Đã cập nhật ID kênh mới: @{username}")

    def _do_stats(self, acc, s: dict, slot: int) -> None:
        """Quét Follow / Like / Video thuần HTTP Request (không mở trình duyệt)."""
        if not acc["username"]:
            self.log(f"[{acc['profile_name']}] [HTTP] Chưa có ID TikTok, hãy nhập ID TikTok hoặc Check login trước")
            return
        api_st = tiktok_api.api_get_profile_stats(dict(acc), acc["username"])
        if api_st:
            self.db.update_account(acc["id"], stats_at=time.strftime("%Y-%m-%d %H:%M"), **api_st)
            self.log(f"[{acc['profile_name']}] [HTTP] 📊 {api_st['followers']:,} follow · {api_st['likes']:,} like · {api_st['posts']} video")
        else:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Không đọc được chỉ số @{acc['username']}")

    # ----------------------------------------------- video trên kênh
    @staticmethod
    def shadow_verdict(items: list[dict]) -> str:
        pub = [v for v in items if v["privacy"] in ("Mọi người", "Everyone", "Công khai", "") and v["posted"]][:5]
        if len(pub) < 3:
            return "Chưa đủ dữ liệu"
        zero = sum(1 for v in pub if v["views"] <= 10)
        if zero >= 3:
            return f"Nghi bóp ({zero}/{len(pub)} video ≤10 view)"
        return "Bình thường"

    def _save_video_scan(self, acc, items: list[dict], tag: str = "") -> list[dict]:
        self.db.save_channel_videos(acc["id"], items)
        vvp = sum(1 for v in items if v.get("stage"))
        cutoff = datetime.now() - timedelta(days=30)
        v30 = sum(v["views"] for v in items if (parse_posted(v.get("posted", "")) or datetime.min) >= cutoff)
        total_views = sum(v["views"] for v in items)
        self.db.update_account(acc["id"], views_total=total_views, posts=len(items),
                               views_30d=v30, vvp=vvp, shadow=self.shadow_verdict(items),
                               videos_at=time.strftime("%Y-%m-%d %H:%M"))
        prefix = f"[{tag}] " if tag else ""
        self.log(f"[{acc['profile_name']}] {prefix}🎞 {len(items)} video · {total_views:,} view · "
                 f"Views 30d: {v30:,} · {vvp} VVP")
        return items

    def _scan_videos(self, acc, ses) -> list[dict]:
        items = ses.list_channel_videos(stop=self.stop_event.is_set)
        return self._save_video_scan(acc, items)

    def _do_videos(self, acc, s: dict, slot: int) -> None:
        """1. Thống kê video kênh & 4. Quét video vi phạm (VVP) — 100% thuần HTTP Request (không mở trình duyệt)."""
        api_items = tiktok_api.api_list_channel_videos(dict(acc), stop=self.stop_event.is_set)
        if api_items is None:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Không lấy được danh sách video (kiểm tra ID TikTok / Cookie / Proxy)")
            items = []
        else:
            items = self._save_video_scan(acc, api_items, tag="HTTP")
        if self.on_videos_done:
            vvp = sum(1 for v in items if v.get("stage"))
            try:
                self.on_videos_done(acc["id"], len(items), vvp)
            except Exception:
                pass

    def _do_country(self, acc, s: dict, slot: int) -> None:
        """13. Check quốc gia tài khoản (QG) — 100% thuần HTTP Request (không mở trình duyệt)."""
        c_fast = tiktok_api.api_check_country(dict(acc))
        if c_fast:
            self.db.update_account(acc["id"], country=c_fast)
            self.log(f"[{acc['profile_name']}] [HTTP] 🌍 Quốc gia tài khoản (QG): {c_fast}")
        else:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Không xác định được Quốc gia (kiểm tra Cookie / Proxy)")

    def _do_full(self, acc, s: dict, slot: int) -> None:
        """2. Quét chỉ số kênh (Views 30d, Follow, Tổng View, Video, Tym) — 100% thuần HTTP Request (không mở trình duyệt)."""
        if not acc["cookie"] and not acc["username"]:
            self.db.update_account(acc["id"], status="Thiếu ID/Cookie")
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Chưa có ID TikTok và Cookie")
            return
        res = tiktok_api.api_scan_channel_full(dict(acc), stop=self.stop_event.is_set)
        upd: dict = {}
        if res.get("logged") is True:
            upd["logged"] = "Yes"
            upd["status"] = "Sẵn sàng"
        elif res.get("logged") is False:
            upd["logged"] = "No"
            upd["status"] = "Chưa login" if acc["cookie"] else "Chưa có cookie"
        if res.get("username"):
            upd["username"] = res["username"]
        if res.get("country"):
            upd["country"] = res["country"]
        if res.get("avt_path"):
            upd["avt_path"] = res["avt_path"]
        if "followers" in res:
            upd["followers"] = res["followers"]
            upd["likes"] = res["likes"]
            upd["posts"] = res["posts"]
            upd["stats_at"] = time.strftime("%Y-%m-%d %H:%M")
        if upd:
            self.db.update_account(acc["id"], **upd)

        if res.get("videos") is not None:
            self._save_video_scan(self.db.account(acc["id"]), res["videos"], tag="HTTP")
        elif "followers" in res:
            self.log(
                f"[{acc['profile_name']}] [HTTP] 📊 {res['followers']:,} follow · {res['likes']:,} like · "
                f"{res['posts']} video (không lấy được danh sách video)"
            )
        else:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Không đọc được chỉ số kênh (kiểm tra ID TikTok / Cookie / Proxy)")

    # ------------------------------------------------ K2D TOOL v2.0 tasks
    def _record_login_result(self, profile_name: str, ok: bool, msg: str) -> None:
        with self._stats_lock:
            if ok:
                self._login_ok += 1
            else:
                self._login_fail += 1
            self._login_notes.append(f"• {profile_name}: {msg}")

    def _do_auto_login(self, acc, s: dict, slot: int) -> None:
        # Bước 1: Kiểm tra nhanh cookie hiện có bằng HTTP (~0.5s) — nếu đã đăng nhập rồi thì không cần mở trình duyệt
        if acc["cookie"]:
            chk = tiktok_api.api_check_login(dict(acc))
            if chk and chk.get("logged"):
                fields = {"logged": "Yes", "status": "Sẵn sàng"}
                if chk.get("username"):
                    fields["username"] = chk["username"]
                if chk.get("country"):
                    fields["country"] = chk["country"]
                self.db.update_account(acc["id"], **fields)
                msg = f"Đã đăng nhập sẵn qua Cookie (@{fields.get('username', acc['username'])})"
                self.log(f"[{acc['profile_name']}] [HTTP] ✅ {msg}")
                self._record_login_result(acc["profile_name"], True, msg)
                return

        # Bước 2: Nếu cookie chết/trống và thiếu Email/Password -> báo lỗi ngay, không mở trình duyệt vô ích
        login_id = (acc["email"] or acc["username"] or "").strip()
        pwd = (acc["password"] or "").strip()
        if not login_id or not pwd:
            err = "Chưa có Cookie hợp lệ & thiếu Email/Mật khẩu (hãy bấm 'Mở Trình Duyệt' đăng nhập tay hoặc nhập Mật khẩu trong Sửa hồ sơ)"
            self.db.update_account(acc["id"], logged="No", status="Thiếu Email/Mật khẩu")
            self.log(f"[{acc['profile_name']}] ✗ {err}")
            self._record_login_result(acc["profile_name"], False, err)
            return

        def _run_browser_login():
            cli, res = self._start_profile(acc, s, slot)
            try:
                with TikTokSession(res.cdp_url, self.log, s["upload_url"]) as ses:
                    out = tiktok_api.auto_login_tiktok(
                        ses, dict(acc),
                        lambda m: self.log(f"[{acc['profile_name']}] {m}"),
                        stop=self.stop_event.is_set,
                    )
                if out.get("ok"):
                    fields = {"logged": "Yes", "status": "Sẵn sàng"}
                    if out.get("username"):
                        fields["username"] = out["username"]
                    if out.get("cookie"):
                        fields["cookie"] = out["cookie"]
                    if out.get("country"):
                        fields["country"] = out["country"]
                    self.db.update_account(acc["id"], **fields)
                    msg = f"Đăng nhập tự động thành công (@{fields.get('username', '')})"
                    self.log(f"[{acc['profile_name']}] ✅ {msg}")
                    self._record_login_result(acc["profile_name"], True, msg)
                else:
                    err = str(out.get("error") or "Đăng nhập thất bại")
                    self.db.update_account(acc["id"], logged="No", status=err[:90])
                    self.log(f"[{acc['profile_name']}] ✗ {err}")
                    self._record_login_result(acc["profile_name"], False, err)
            finally:
                if s["close_profile_after"]:
                    cli.stop(acc["profile_id"])

        # Nếu nhiều tài khoản không gắn Proxy riêng (cùng 1 IP máy / VPN) -> chỉ giãn thời điểm mở lệch nhau 5s
        # (KHÔNG giữ khóa suốt 120s đợi captcha để các cửa sổ sau không phải chờ kẹt hàng phút!)
        if not (acc["proxy"] or "").strip():
            with self._same_ip_login_lock:
                now = time.time()
                scheduled = max(now, self._next_same_ip_slot)
                self._next_same_ip_slot = scheduled + 5.0
            wait_s = scheduled - time.time()
            if wait_s > 0.2:
                self.log(f"[{acc['profile_name']}] ⏳ Giãn cách {wait_s:.0f}s cùng IP để tránh TikTok giới hạn đăng nhập...")
                if self.stop_event.wait(wait_s):
                    return
        _run_browser_login()

    def _do_hotmail_login(self, acc, s: dict, slot: int) -> None:
        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log, s["upload_url"]) as ses:
                tiktok_api.auto_login_hotmail(ses, dict(acc), lambda m: self.log(f"[{acc['profile_name']}] {m}"))
            self.log(f"[{acc['profile_name']}] 📧 Đã lưu session Hotmail trong profile")
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def _do_check_bkt(self, acc, s: dict, slot: int) -> None:
        """11. Check tình trạng Bật Kiếm Tiền (API) — 100% thuần HTTP Request (không mở trình duyệt)."""
        if not acc["cookie"]:
            self.db.update_account(acc["id"], status="Chưa có cookie")
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Chưa có cookie để check BKT")
            return
        fast = tiktok_api.api_check_monetization(dict(acc))
        if fast:
            self.db.update_account(acc["id"], status=fast["status"], cs=fast["cs"],
                                   reapply=fast["reapply"], earned=fast["earned"], rpm=fast["rpm"])
            self.log(f"[{acc['profile_name']}] [HTTP] 🎯 BKT: {fast['status']} | CS={fast['cs']} | Earned=${fast['earned']:.2f} | RPM={fast['rpm']}")
        else:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Không đọc được BKT (cookie hết hạn hoặc lỗi proxy)")

    def _record_bkt_note(self, profile_name: str, msg: str) -> None:
        with self._stats_lock:
            self._apply_bkt_notes.append(f"• {profile_name}: {msg}")

    def _do_apply_bkt(self, acc, s: dict, slot: int) -> None:
        """Gửi đơn đăng ký BKT: kiểm tra nhanh điều kiện bằng HTTP (~0.5s) trước,
        chỉ mở trình duyệt khi tài khoản thực sự đã đăng nhập và Đủ ĐK BKT (tránh mở thừa gây lag)."""
        if not acc["cookie"]:
            msg = "Chưa có cookie — hãy đăng nhập tài khoản trước khi gửi đơn BKT"
            self.db.update_account(acc["id"], logged="No", status="Chưa đăng nhập")
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ {msg}")
            self._record_bkt_note(acc["profile_name"], msg)
            return

        fast = tiktok_api.api_check_monetization(dict(acc))
        if fast is None:
            chk = tiktok_api.api_check_login(dict(acc))
            if chk and not chk.get("logged"):
                msg = "Chưa đăng nhập TikTok (cookie hết hạn)"
                self.db.update_account(acc["id"], logged="No", status="Chưa đăng nhập")
                self.log(f"[{acc['profile_name']}] [HTTP] ✗ {msg}")
                self._record_bkt_note(acc["profile_name"], msg)
                return
        else:
            st = fast["status"]
            if st == "Bật Kiếm Tiền":
                msg = "Tài khoản đã Bật Kiếm Tiền sẵn"
                self.db.update_account(acc["id"], status=st, cs="Yes", earned=fast["earned"], rpm=fast["rpm"])
                self.log(f"[{acc['profile_name']}] [HTTP] ⚡ Gửi đơn BKT: {msg}")
                self._record_bkt_note(acc["profile_name"], msg)
                return
            if st.startswith("Tắt KT") or st == "Chưa đủ ĐK BKT":
                self.db.update_account(acc["id"], status=st, cs="No")
                msg = (
                    "Tài khoản chưa đủ điều kiện BKT (cần >=10,000 Follow & >=100,000 Views 30 ngày)"
                    if st == "Chưa đủ ĐK BKT"
                    else f"Tài khoản đang ở trạng thái '{st}', không thể gửi đơn BKT"
                )
                self.log(f"[{acc['profile_name']}] [HTTP] ⚡ Gửi đơn BKT: {msg}")
                self._record_bkt_note(acc["profile_name"], msg)
                return

        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log, s["upload_url"]) as ses:
                self._apply_cookie(ses, acc)
                out = tiktok_api.apply_monetization(ses, acc["followers"], acc["views_30d"])
            self.db.update_account(acc["id"], status=out["status"], cs="Pending" if out["status"] == "Đợi duyệt" else acc["cs"])
            self.log(f"[{acc['profile_name']}] ⚡ Gửi đơn BKT: {out['message']}")
            self._record_bkt_note(acc["profile_name"], out["message"])
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def _do_check_kyc(self, acc, s: dict, slot: int) -> None:
        """12. Check tình trạng KYC & VAT — 100% thuần HTTP Request (không mở trình duyệt)."""
        if not acc["cookie"]:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Chưa có cookie để check KYC")
            return
        fast = tiktok_api.api_check_kyc(dict(acc))
        if fast:
            self.db.update_account(acc["id"], kyc=fast["kyc"], vat=fast["vat"])
            self.log(f"[{acc['profile_name']}] [HTTP] 🪪 KYC={fast['kyc']} | VAT={fast['vat']}")
        else:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Không đọc được KYC (cookie hết hạn hoặc lỗi proxy)")

    def _do_scan_revenue(self, acc, s: dict, slot: int) -> None:
        """16. Quét Doanh Thu Số Dư ($Earned / $Balance) — 100% thuần HTTP Request (không mở trình duyệt)."""
        if not acc["cookie"]:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Chưa có cookie để quét Doanh Thu")
            return
        fast = tiktok_api.api_scan_revenue(dict(acc))
        if fast:
            self.db.update_account(acc["id"], earned=fast["earned"], balance=fast["balance"],
                                   rpm=fast["rpm"], cs=fast["cs"])
            self.log(f"[{acc['profile_name']}] [HTTP] 💰 $Earned=${fast['earned']:.2f} | $Balance=${fast['balance']:.2f} | RPM={fast['rpm']}")
        else:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Không đọc được Doanh Thu (cookie hết hạn hoặc lỗi proxy)")

    def _do_opt_out_crp(self, acc, s: dict, slot: int) -> None:
        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log, s["upload_url"]) as ses:
                self._apply_cookie(ses, acc)
                ok, msg = tiktok_api.opt_out_creator_rewards(ses)
            if ok:
                self.db.update_account(acc["id"], cs="No", status="Đã rời Quỹ")
            self.log(f"[{acc['profile_name']}] ⚠ Opt-out: {msg}")
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def _do_set_min_pay(self, acc, s: dict, slot: int) -> None:
        amount = float(self._task_extra.get("amount", 50))
        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log, s["upload_url"]) as ses:
                self._apply_cookie(ses, acc)
                ok, msg = tiktok_api.set_payout_threshold(ses, amount)
            self.log(f"[{acc['profile_name']}] 💵 Min Pay: {msg}")
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def _do_link_paypal(self, acc, s: dict, slot: int) -> None:
        """Mở thẳng link Payout Setup (không đóng profile để người dùng nhập PayPal không cần OTP)."""
        mode = (s.get("browser_mode") or "camoufox").lower()
        if mode == "camoufox":
            CAMOUFOX.open_manual(
                str(acc["profile_id"]),
                proxy=acc["proxy"] or "",
                ptype=acc["ptype"] or "http",
                cookie=acc["cookie"] or "",
                geoip=bool(s.get("camoufox_geoip", True)),
                humanize=bool(s.get("camoufox_humanize", True)),
                start_url=tiktok_api.PAYPAL_ONBOARD_URL,
                on_cookie_sync=lambda ck, a=acc: self._save_synced_cookie(a, ck),
                on_close=lambda a_id=acc["id"]: (
                    self.db.update_account(a_id, status="Sẵn sàng"),
                    self.on_change(),
                ),
                log=self.log,
            )
            self.db.update_account(acc["id"], status="Đang liên kết PayPal")
            self.log(f"[{acc['profile_name']}] 💳 Đã mở Payout Setup trên Camoufox — hãy bấm Add để liên kết PayPal")
            return
        _cli, res = self._start_profile(acc, s, slot, start_url=tiktok_api.PAYPAL_ONBOARD_URL, manual=True)
        with TikTokSession(res.cdp_url, self.log, s["upload_url"], reuse_page=True) as ses:
            self._apply_cookie(ses, acc)
            tiktok_api.open_paypal_link(ses)
        self.db.update_account(acc["id"], status="Đang liên kết PayPal")
        self.log(f"[{acc['profile_name']}] 💳 Đã mở trang Payout Setup (bypass OTP) — hãy bấm Add để liên kết PayPal")

    def _do_check_paypal(self, acc, s: dict, slot: int) -> None:
        """21. Check tài khoản PayPal liên kết (API) — 100% thuần HTTP Request (không mở trình duyệt)."""
        if not acc["cookie"]:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Chưa có cookie để check PayPal")
            return
        fast_pp = tiktok_api.api_check_paypal(dict(acc))
        if fast_pp is not None:
            self.db.update_account(acc["id"], paypal=fast_pp)
            self.log(f"[{acc['profile_name']}] [HTTP] 🔍 PayPal liên kết: {fast_pp}")
        else:
            self.log(f"[{acc['profile_name']}] [HTTP] ✗ Không đọc được PayPal (cookie hết hạn hoặc lỗi proxy)")

    def _do_appeal(self, acc, s: dict, slot: int) -> None:
        target = self._task_extra.get("target") or acc["username"] or acc["profile_name"]
        reason = self._task_extra.get("reason") or "Creator Rewards Appeal"
        message = self._task_extra.get("message") or ""
        video_ids = self._task_extra.get("video_ids") or []
        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log, s["upload_url"]) as ses:
                self._apply_cookie(ses, acc)
                targets = video_ids if video_ids else [target]
                for tg in targets:
                    ok, msg = tiktok_api.submit_appeal(ses, str(tg), reason, message, acc=dict(acc))
                    self.log(f"[{acc['profile_name']}] 🛡 {msg}")
                    if ok and video_ids:
                        self.db.mark_channel_video_appealed(acc["id"], str(tg))
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def _do_trash_scan(self, acc, s: dict, slot: int) -> None:
        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log, s["upload_url"]) as ses:
                self._apply_cookie(ses, acc)
                items = tiktok_api.scan_video_trash(ses)
            self.db.save_video_trash(acc["id"], items)
            self.log(f"[{acc['profile_name']}] 🗑 Thùng rác video 30 ngày: tìm thấy {len(items)} video")
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def _do_trash_restore(self, acc, s: dict, slot: int) -> None:
        vids = self._task_extra.get("video_ids") or []
        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log, s["upload_url"]) as ses:
                self._apply_cookie(ses, acc)
                n = tiktok_api.trash_video_action(ses, vids, "restore")
            for vid in vids[:n]:
                self.db.remove_video_trash(acc["id"], vid)
            self.log(f"[{acc['profile_name']}] ♻ Đã khôi phục {n}/{len(vids)} video từ thùng rác")
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def _do_trash_purge(self, acc, s: dict, slot: int) -> None:
        vids = self._task_extra.get("video_ids") or []
        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log, s["upload_url"]) as ses:
                self._apply_cookie(ses, acc)
                n = tiktok_api.trash_video_action(ses, vids, "purge")
            for vid in vids[:n]:
                self.db.remove_video_trash(acc["id"], vid)
            self.log(f"[{acc['profile_name']}] 🗑 Đã xóa vĩnh viễn {n}/{len(vids)} video")
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def channel_action(self, acc_id: int, action: str, video_ids: list[str], privacy: str = "private",
                       delay_sec: float = 0.0) -> None:
        def go():
            s = config.load()
            acc = self.db.account(acc_id)
            cli, res = self._start_profile(acc, s, 0)
            try:
                with TikTokSession(res.cdp_url, self.log, s["upload_url"]) as ses:
                    self._apply_cookie(ses, acc)
                    ses.list_channel_videos(max_rounds=1)
                    for idx, vid in enumerate(video_ids):
                        if self.stop_event.is_set():
                            break
                        try:
                            if action == "delete":
                                ses.delete_video(vid)
                                self.db.remove_channel_video(acc_id, vid)
                                self.log(f"[{acc['profile_name']}] 🗑 Đã xóa video {vid}")
                            else:
                                ses.set_video_privacy(vid, privacy)
                                self.log(f"[{acc['profile_name']}] 🔒 Đổi riêng tư {vid} -> {privacy}")
                        except Exception as e:  # noqa: BLE001
                            self.log(f"[{acc['profile_name']}] ✗ {vid}: {e}")
                        if delay_sec > 0 and idx < len(video_ids) - 1:
                            self.stop_event.wait(delay_sec)
                    self._scan_videos(acc, ses)
            except Exception as e:  # noqa: BLE001
                self.log(f"[{acc['profile_name']}] ✗ {e}")
            finally:
                if s["close_profile_after"]:
                    cli.stop(acc["profile_id"])
                self.on_change()

        if self.running:
            self.log("⚠ Đang có tác vụ chạy, hãy đợi hoặc bấm Dừng.")
            return
        self.stop_event.clear()
        t = threading.Thread(target=go, daemon=True)
        self.threads = [t]
        t.start()

    # ------------------------------------------------------------ upload
    def _do_upload(self, acc, s: dict, slot: int) -> None:
        name = acc["profile_name"]
        videos = self.db.next_videos(acc["id"], int(s["max_videos_per_account"]))
        if not videos and acc["upload_dir"] and Path(acc["upload_dir"]).is_dir():
            n = self.db.load_folder(acc["id"], acc["upload_dir"])
            if n:
                self.log(f"[{name}] + {n} video mới từ thư mục upload")
                videos = self.db.next_videos(acc["id"], int(s["max_videos_per_account"]))
        if not videos:
            self.log(f"[{name}] Không có video chờ đăng, bỏ qua")
            return

        cli, res = self._start_profile(acc, s, slot)
        self.db.update_account(acc["id"], status="Đang đăng")
        self.on_change()
        done_here = 0
        try:
            with TikTokSession(res.cdp_url, lambda m: self.log(f"[{name}] {m.strip()}"), s["upload_url"]) as ses:
                self._apply_cookie(ses, acc)
                for i, v in enumerate(videos):
                    if self.stop_event.is_set() or acc["id"] in self.acc_stops:
                        break
                    bad = precheck_video(v["path"]) if s["precheck_video"] else (
                        "" if Path(v["path"]).exists() else "File không tồn tại")
                    if bad:
                        self.db.set_video(v["id"], "failed", bad)
                        self.video_states[v["id"]] = "Lỗi"
                        self.video_steps[v["id"]] = bad[:18]
                        with self._stats_lock:
                            self._upload_fail += 1
                        self.log(f"[{name}] ✗ Bỏ qua {Path(v['path']).name}: {bad}")
                        continue
                    job = UploadJob(
                        video_path=v["path"],
                        caption=v["caption"] or acc["caption"] or s["default_caption"],
                        hashtags=split_tags(v["hashtags"] or acc["hashtags"] or s["default_hashtags"]),
                        schedule_at=v["schedule_at"],
                        mode=s["upload_mode"],
                        privacy=v["privacy"] or "public",
                        cover=v["cover"] or "",
                        music_query=acc["music_query"] or "",
                    )
                    self.db.set_video(v["id"], "running")
                    self.video_states[v["id"]] = "Đang chạy"
                    self.video_steps[v["id"]] = "Mở trang"
                    self.on_change()
                    self.log(f"[{name}] ⬆ ({i + 1}/{len(videos)}) {v['caption'] or Path(v['path']).name}")
                    self.set_live(acc["id"], status="Uploading", video=v["caption"] or Path(v["path"]).name)
                    try:
                        def _step(st_name: str, vid_id: int = v["id"]):
                            self.video_steps[vid_id] = st_name

                        reason = ses.upload(job, on_step=_step)
                        self.db.set_video(v["id"], "done" if job.mode != "dry_run" else "pending", reason)
                        self.video_states[v["id"]] = "Done"
                        self.video_steps[v["id"]] = ""
                        done_here += 1
                        with self._stats_lock:
                            self._upload_ok += 1
                        if job.mode != "dry_run":
                            self.db.mark_uploaded(acc["id"])
                            self._notify(s, f"✅ <b>{name}</b> {('@' + acc['username']) if acc['username'] else ''}\n"
                                            f"Đăng xong: {v['caption'] or Path(v['path']).name}\nChế độ: {job.mode}")
                            if s["delete_video_after_upload"]:
                                try:
                                    os.remove(v["path"])
                                except OSError:
                                    pass
                                self.db.delete_videos([v["id"]])
                        self.log(f"[{name}] ✓ {reason}")
                    except NotLoggedIn as e:
                        self.db.set_video(v["id"], "pending", str(e))
                        self.video_states[v["id"]] = "Chưa login"
                        self.video_steps[v["id"]] = ""
                        self.db.update_account(acc["id"], logged="No", status="Chưa login")
                        with self._stats_lock:
                            self._upload_fail += 1
                        self.log(f"[{name}] ✗ {e}")
                        self._notify(s, f"⚠️ <b>{name}</b>: chưa đăng nhập TikTok")
                        return
                    except ContentModerationBlocked as e:
                        self.db.set_video(v["id"], "blocked", str(e))
                        self.video_states[v["id"]] = "Bị chặn"
                        self.video_steps[v["id"]] = ""
                        with self._stats_lock:
                            self._upload_fail += 1
                        self.log(f"[{name}] ⛔ {e}")
                    except Exception as e:  # noqa: BLE001
                        shot = ses.screenshot(f"err_{acc['id']}")
                        self.db.set_video(v["id"], "failed", f"{e} | {shot}")
                        self.video_states[v["id"]] = "Lỗi"
                        self.video_steps[v["id"]] = ""
                        with self._stats_lock:
                            self._upload_fail += 1
                        self.log(f"[{name}] ✗ {e} (ảnh: {shot})")
                        self._notify(s, f"❌ <b>{name}</b> lỗi đăng {Path(v['path']).name}: {str(e)[:200]}")
                    self.on_change()
                    if i < len(videos) - 1:
                        self.stop_event.wait(float(s["delay_between_posts"]))
            self.db.update_account(acc["id"], status="Sẵn sàng", logged="Yes")
            self.set_live(acc["id"], status=f"Done kênh {done_here}", video="")
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])
            if s.get("auto_clean_cache") and str(acc["profile_id"]).startswith("local-"):
                clean_browser_cache(str(acc["profile_id"]))

    def _notify(self, s: dict, text: str) -> None:
        if s.get("telegram_enabled"):
            ok, err = send_telegram(s["telegram_token"], s["telegram_chat_id"], text)
            if not ok:
                self.log(f"Telegram lỗi: {err}")

    # ------------------------------------------------- Bulk Edit Profile / Privacy
    def _do_bulk_edit_profile(self, acc, s: dict, slot: int) -> None:
        name = acc["profile_name"] or acc["profile_id"]
        extra = self._task_extra or {}
        per_map = extra.get("per_account") or {}
        cfg_a = per_map.get(acc["id"]) or {}
        nick = cfg_a.get("nickname", extra.get("nickname", ""))
        bio = cfg_a.get("bio", extra.get("bio", ""))
        avt = cfg_a.get("avatar", extra.get("avatar", ""))

        self.db.update_account(acc["id"], status="Đang sửa hồ sơ...")
        self.on_change()
        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log) as ses:
                self._apply_cookie(ses, acc)
                ok, msg = tiktok_api.bulk_edit_profile(ses, dict(acc), nick, bio, avt, self.log)
            self.db.update_account(acc["id"], status=msg if ok else f"Lỗi: {msg[:55]}")
            self.log(f"[{name}] {'✅' if ok else '✗'} {msg}")
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def _do_bulk_account_privacy(self, acc, s: dict, slot: int) -> None:
        name = acc["profile_name"] or acc["profile_id"]
        private = bool((self._task_extra or {}).get("private", True))
        self.db.update_account(acc["id"], status="Đang đổi Privacy...")
        self.on_change()
        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log) as ses:
                self._apply_cookie(ses, acc)
                ok, msg = tiktok_api.set_account_privacy(ses, private=private, log=self.log)
            fields = {"status": msg if ok else f"Lỗi: {msg[:55]}"}
            if ok:
                fields["privacy"] = "PRIVATE" if private else "PUBLIC"
            self.db.update_account(acc["id"], **fields)
            self.log(f"[{name}] {'✅' if ok else '✗'} {msg}")
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])

    def _do_bulk_video_privacy(self, acc, s: dict, slot: int) -> None:
        name = acc["profile_name"] or acc["profile_id"]
        extra = self._task_extra or {}
        target_priv = extra.get("target_privacy", "private")
        max_views = extra.get("max_views")
        only_flagged = bool(extra.get("only_flagged", False))
        self.db.update_account(acc["id"], status="Đổi Privacy Video...")
        self.on_change()
        cli, res = self._start_profile(acc, s, slot)
        try:
            with TikTokSession(res.cdp_url, self.log) as ses:
                self._apply_cookie(ses, acc)
                done, total = tiktok_api.bulk_update_videos_privacy(
                    ses, dict(acc), target_privacy=target_priv,
                    max_views=max_views, only_flagged=only_flagged,
                    stop=self.stop_event.is_set, log=self.log,
                )
            self.db.update_account(acc["id"], status=f"Đổi {done}/{total} video")
            self.log(f"[{name}] ✅ Đã đổi quyền riêng tư {done}/{total} video -> {target_priv}")
        finally:
            if s["close_profile_after"]:
                cli.stop(acc["profile_id"])


def sync_profiles(db: DB) -> int:
    s = config.load()
    profiles = GPMClient(s["gpm_base_url"], s["gpm_flavor"]).list_profiles()
    for p in profiles:
        db.upsert_profile(p.id, p.name, p.proxy, browser_type="gpm")
    return len(profiles)


__all__ = ["Runner", "sync_profiles", "GPMError"]
