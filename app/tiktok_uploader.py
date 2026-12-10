"""Đăng video lên TikTok Studio qua trình duyệt GPM (Playwright connect_over_cdp).

Gộp từ 2 nguồn tham khảo:
  * luno-automation/backend/tiktok_uploader.py: selector data-e2e ổn định
    (caption_container, post_video_button, save_draft_button, schedule_container),
    cách gắn hashtag qua dropdown gợi ý, chọn lịch hẹn giờ, phát hiện popup
    "nội dung có thể bị hạn chế".
  * AutoSocial/src/tiktok-uploader.js: theo dõi response API publish để xác
    nhận đăng thành công, đóng overlay gây cản trở, chụp màn hình khi lỗi.
Khác 2 nguồn trên: không tự mở Chrome/persistent context mà gắn vào profile
GPM đang chạy (mỗi tài khoản = 1 profile GPM có cookie, proxy, fingerprint riêng).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import requests
from playwright.sync_api import Page, sync_playwright

from .config import SCREENSHOT_DIR

UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload?from=creator_center&tab=video"

MONTHS = {
    # Tiếng Việt & tiếng Anh - TikTok tự chọn ngôn ngữ UI theo profile
    **{f"Tháng {i}": i for i in range(1, 13)},
    **{f"tháng {i}": i for i in range(1, 13)},
    **{m: i for i, m in enumerate(
        ["January", "February", "March", "April", "May", "June", "July",
         "August", "September", "October", "November", "December"], 1)},
}

MODERATION_TEXT = re.compile(r"Nội dung có thể sẽ bị hạn chế|Content may be restricted", re.I)
FAILURE_TEXT = re.compile(r"Không thể đăng|Couldn.t post|Upload failed|Tải lên thất bại", re.I)
SUCCESS_TEXT = re.compile(r"Video của bạn đã được đăng|Your video (has been|was) (posted|published)|"
                          r"Đã lên lịch|scheduled", re.I)


class ContentModerationBlocked(RuntimeError):
    pass


class NotLoggedIn(RuntimeError):
    pass


@dataclass
class UploadJob:
    video_path: str
    caption: str = ""
    hashtags: list[str] | None = None
    schedule_at: str = ""      # 'YYYY-MM-DD HH:MM'
    mode: str = "post"         # post | schedule | draft | dry_run
    privacy: str = "public"    # public | friends | private
    cover: str = ""            # đường dẫn ảnh bìa (trống = TikTok tự chọn)
    music_query: str = ""      # từ khóa nhạc nền TikTok Studio (trống = giữ nhạc gốc)


PRIVACY_LABELS = {
    "public": ("Mọi người", "Everyone"),
    "friends": ("Bạn bè", "Friends"),
    "private": ("Chỉ mình tôi", "Chỉ mình bạn", "Only you", "Only me"),
}
ALL_PRIVACY = re.compile("^(" + "|".join(t for v in PRIVACY_LABELS.values() for t in v) + ")$")
SCRAPE_JS = (Path(__file__).with_name("studio_scrape.js")).read_text(encoding="utf-8")
CONTENT_URL = "https://www.tiktok.com/tiktokstudio/content"


def parse_posted(txt: str):
    """Phân tích mọi định dạng thời gian đăng của TikTok Studio (ISO, EN, VN, JP/CN, tương đối) -> datetime | None."""
    if not txt:
        return None
    s = txt.strip()
    now = datetime.now()

    # 1. ISO & gạch chéo (2026-08-25 17:39:44, 2026/08/25, 25/08/2026)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
                "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d",
                "%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            pass

    try:
        # 2. Tiếng Việt: '7 tháng 12, 10:15 SA' / '26 thg 8, 2026'
        m = re.search(r"(\d{1,2})\s*(?:tháng|thg)\s*(\d{1,2})(?:[,\s]+(\d{4}))?", s, re.I)
        if m:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3) or now.year)
            dt = datetime(y, mo, d)
            return dt if dt <= now or m.group(3) else datetime(y - 1, mo, d)

        # 3. Tiếng Nhật / Trung: '2026年8月26日' / '8月26日'
        m_jp = re.search(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日?", s)
        if m_jp:
            y = int(m_jp.group(1) or now.year)
            dt = datetime(y, int(m_jp.group(2)), int(m_jp.group(3)))
            return dt if dt <= now or m_jp.group(1) else datetime(y - 1, dt.month, dt.day)

        # 4. Tiếng Anh: 'Aug 26, 2026' / 'Aug 26, 7:18 AM' / 'Aug 26'
        m_en = re.search(r"\b([A-Za-z]{3,9})\s+(\d{1,2})(?:,\s*(\d{4}))?", s)
        if m_en:
            mon_name = m_en.group(1)[:3].title()
            mon_map = {"Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
                       "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12}
            if mon_name in mon_map:
                y = int(m_en.group(3) or now.year)
                dt = datetime(y, mon_map[mon_name], int(m_en.group(2)))
                return dt if dt <= now or m_en.group(3) else datetime(y - 1, dt.month, dt.day)
    except ValueError:
        return None

    # 5. Thời gian tương đối (vừa xong / phút / giờ / ngày / tuần / hôm qua)
    low = s.lower()
    if any(k in low for k in ("just now", "vừa xong", "seconds ago", "giây trước", "たった今", "秒前")):
        return now
    if any(k in low for k in ("yesterday", "hôm qua", "昨日")):
        return now - timedelta(days=1)
    m_rel = re.search(
        r"(\d+)\s*(minutes?|mins?|m\b|phút|分前?|hours?|hrs?|h\b|giờ|時間前?|days?|d\b|ngày|日前|weeks?|w\b|tuần|週間?前?)",
        low,
    )
    if m_rel:
        val, unit = int(m_rel.group(1)), m_rel.group(2)
        if val > 500_000:
            return None
        try:
            if unit.startswith(("m", "phút", "分")):
                return now - timedelta(minutes=val)
            if unit.startswith(("h", "giờ", "時間")):
                return now - timedelta(hours=val)
            if unit.startswith(("d", "ngày", "日")):
                return now - timedelta(days=val)
            if unit.startswith(("w", "tuần", "週")):
                return now - timedelta(weeks=val)
        except (OverflowError, ValueError):
            return None
    return None


def parse_count(txt: str) -> int:
    t = (txt or "").strip().upper().replace(" ", "")
    mult = 1
    for suf, m in (("K", 1_000), ("M", 1_000_000), ("B", 1_000_000_000), ("N", 1_000), ("TR", 1_000_000)):
        if t.endswith(suf):
            mult, t = m, t[: -len(suf)]
            break
    try:
        t = t.replace(",", ".") if mult > 1 else t.replace(",", "").replace(".", "")
        return int(float(t) * mult)
    except ValueError:
        return 0


Log = Callable[[str], None]


class TikTokSession:
    """Một phiên làm việc trên 1 profile GPM đã start. Dùng làm context manager."""

    def __init__(self, cdp_url: str, log: Log = print, upload_url: str = UPLOAD_URL, reuse_page: bool = False):
        self.cdp_url = cdp_url
        self.log = log
        self.upload_url = upload_url
        self.reuse_page = reuse_page
        self._owns_page = False
        self._pw = None
        self._cf_cm = None
        self.browser = None
        self.page: Page | None = None
        self._fast_scan_on = False

    def __enter__(self) -> "TikTokSession":
        # Chế độ Camoufox (nhân Firefox Anti-Detect C++ chạy Persistent Context ngay trên thread này)
        if self.cdp_url.startswith("camoufox://"):
            from camoufox.sync_api import Camoufox
            from .camoufox_browser import CAMOUFOX

            token = self.cdp_url[len("camoufox://"):]
            kwargs = CAMOUFOX.pop_prepared(token)
            if not kwargs:
                raise RuntimeError("Phiên Camoufox đã hết hạn hoặc không hợp lệ")
            CAMOUFOX.ensure_fast_startup()
            try:
                with CAMOUFOX.launch_lock:
                    self._cf_cm = Camoufox(**kwargs)
                    ctx = self._cf_cm.__enter__()
            except Exception as first_err:
                if kwargs.get("geoip"):
                    self.log(f"  ⚠ GeoIP không dò được IP ({str(first_err)[:60]}), mở lại không dùng GeoIP...")
                    kwargs["geoip"] = False
                    with CAMOUFOX.launch_lock:
                        self._cf_cm = Camoufox(**kwargs)
                        ctx = self._cf_cm.__enter__()
                else:
                    raise
            self.browser = ctx
            self.page = ctx.pages[0] if ctx.pages else ctx.new_page()
            self.page.set_default_timeout(25000)
            return self

        # Chờ cổng CDP cục bộ mở xong bằng HTTP nhẹ (/json/version) tối đa 25s để tránh ECONNREFUSED khi GPM khởi chạy chậm
        if self.cdp_url.startswith("http://"):
            ver_url = self.cdp_url.rstrip("/") + "/json/version"
            deadline = time.time() + 25.0
            while time.time() < deadline:
                try:
                    if requests.get(ver_url, timeout=0.6).ok:
                        break
                except requests.RequestException:
                    pass
                time.sleep(0.25)

        self._pw = sync_playwright().start()
        last_err = None
        for _ in range(8):
            try:
                self.browser = self._pw.chromium.connect_over_cdp(self.cdp_url, timeout=15000)
                break
            except Exception as e:  # noqa: BLE001
                last_err = e
                time.sleep(0.5)
        if not self.browser:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None
            safe_url = re.sub(r"([?&]token=)[^&\s]+", r"\1[REDACTED]", self.cdp_url, flags=re.I)
            safe_err = re.sub(r"([?&]token=)[^&\s]+", r"\1[REDACTED]", str(last_err), flags=re.I)
            raise RuntimeError(f"Không kết nối được CDP {safe_url}: {safe_err}")
        ctx = self.browser.contexts[0] if self.browser.contexts else self.browser.new_context()
        # Chỉ tiêm script cấu hình khi chạy tự động (không can thiệp khi mở thủ công reuse_page=True)
        fp = None
        if not self.reuse_page:
            try:
                from .local_browser import LOCAL, build_stealth_js
                fp = LOCAL.fingerprint_for_cdp(self.cdp_url)
                if fp:
                    ctx.add_init_script(build_stealth_js(fp))
            except Exception:
                fp = None
        if self.reuse_page and ctx.pages:
            self.page = ctx.pages[0]
            self._owns_page = False
        else:
            self.page = ctx.new_page()
            self._owns_page = True
        self.page.set_default_timeout(25000)
        if fp and fp.get("timezone"):
            try:
                cdp_ses = ctx.new_cdp_session(self.page)
                cdp_ses.send("Emulation.setTimezoneOverride", {"timezoneId": fp["timezone"]})
            except Exception:
                pass
        return self

    def enable_fast_scan(self) -> None:
        """Chặn tải ảnh/video/font và telemetry nặng khi chạy tác vụ quét chỉ đọc (nhanh hơn 2–3x)."""
        if self._fast_scan_on or not self.page:
            return
        self._fast_scan_on = True
        blocked_types = {"image", "media", "font"}
        blocked_hosts = ("mon.tiktokv.com", "mcs-va.tiktokv.com", "log-va.tiktokv.com", "analytics.tiktok.com")

        def _route(route):
            req = route.request
            if req.resource_type in blocked_types or any(h in req.url for h in blocked_hosts):
                try:
                    route.abort()
                    return
                except Exception:
                    pass
            try:
                route.continue_()
            except Exception:
                pass

        try:
            self.page.route("**/*", _route)
        except Exception:
            self._fast_scan_on = False

    def __exit__(self, *exc) -> None:
        if self._cf_cm is not None:
            try:
                self._cf_cm.__exit__(*exc)
            except Exception:
                pass
            self._cf_cm = None
            return
        try:
            if self.page and self._owns_page:
                self.page.close()
        except Exception:
            pass
        try:
            if self._pw:
                self._pw.stop()   # chỉ ngắt kết nối CDP, GPM vẫn quản lý trình duyệt
        except Exception:
            pass

    def import_cookies(self, cookie_string: str) -> int:
        """Nạp cookie dạng 'a=b; c=d', JSON array hoặc J2Team vào trình duyệt đang điều khiển."""
        from .auth_mail import parse_cookies
        cookies = parse_cookies(cookie_string, default_domain=".tiktok.com")
        if cookies:
            self.page.context.add_cookies(cookies)
        return len(cookies)

    def export_cookies(self) -> str:
        """Xuất toàn bộ cookie TikTok hiện tại của trình duyệt thành chuỗi 'k=v; ...'."""
        from .auth_mail import format_cookies_header
        try:
            cks = self.page.context.cookies(["https://www.tiktok.com"])
            return format_cookies_header(cks)
        except Exception:
            return ""

    # ------------------------------------------------------------ helpers
    def screenshot(self, tag: str) -> str:
        path = SCREENSHOT_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_{tag}.png"
        try:
            self.page.screenshot(path=str(path), full_page=True)
        except Exception:
            return ""
        return str(path)

    def dismiss_popups(self, attempts: int = 4) -> None:
        """Đóng tooltip & các hộp thoại TUXModal (vd: 'Kiểm tra nội dung nhanh') che nút click."""
        p = self.page
        sels = (
            '[class*="tooltip__footer"] button',
            'button:has-text("Got it")',
            'button:has-text("Đã hiểu")',
            '.TUXModal button:has-text("Hủy")',
            '.TUXModal button:has-text("Bỏ qua")',
            '.TUXModal button:has-text("Để sau")',
            '.TUXModal button:has-text("Đóng")',
            '.TUXModal button:has-text("Cancel")',
            '.TUXModal button:has-text("Not now")',
            '.TUXModal button:has-text("Skip")',
            '.TUXModal button[aria-label*="Close" i]',
            '[data-floating-ui-portal] button:has-text("Hủy")',
            '[data-floating-ui-portal] button:has-text("Cancel")',
            '[data-floating-ui-portal] button:has-text("Not now")',
            '[data-floating-ui-portal] button:has-text("Để sau")',
            '[role="dialog"] button[aria-label*="Close" i]',
        )
        for _ in range(attempts):
            clicked = False
            for sel in sels:
                try:
                    loc = p.locator(sel).first
                    if loc.count() and loc.is_visible(timeout=250):
                        loc.click(timeout=900)
                        p.wait_for_timeout(300)
                        clicked = True
                except Exception:
                    pass
            # Nếu vẫn còn TUXModal-overlay che màn hình -> thử bấm Escape
            try:
                ov = p.locator('.TUXModal-overlay, [data-floating-ui-portal] .TUXModal').first
                if ov.count() and ov.is_visible(timeout=200):
                    p.keyboard.press("Escape")
                    p.wait_for_timeout(300)
                    clicked = True
            except Exception:
                pass
            if not clicked:
                break

    # ------------------------------------------------------------- checks
    def open_upload_page(self) -> None:
        self.page.goto(self.upload_url, wait_until="domcontentloaded", timeout=45000)
        try:
            self.page.wait_for_selector('input[type="file"], [data-e2e="caption_container"]', timeout=3500)
        except Exception:
            pass
        if "/login" in self.page.url:
            raise NotLoggedIn("Profile chưa đăng nhập TikTok (bị chuyển về trang login)")

    def _read_profile_stats_dom(self) -> dict:
        """Đọc followers/likes/posts từ trang profile hiện tại (ưu tiên JSON nhúng, fallback DOM)."""
        try:
            data = self.page.evaluate(
                """() => {
                    const el = document.getElementById('__UNIVERSAL_DATA_FOR_REHYDRATION__');
                    if (el && el.textContent) {
                        try {
                            const j = JSON.parse(el.textContent);
                            const st = j?.__DEFAULT_SCOPE__?.['webapp.user-detail']?.userInfo?.stats;
                            if (st) return {
                                followers: Number(st.followerCount || 0),
                                likes: Number(st.heartCount || st.heart || 0),
                                posts: Number(st.videoCount || 0),
                            };
                        } catch {}
                    }
                    return null;
                }"""
            )
            if isinstance(data, dict) and (data.get("followers") or data.get("likes") or data.get("posts")):
                return data
        except Exception:
            pass

        def num(key: str) -> int:
            loc = self.page.locator(f'[data-e2e="{key}"]')
            if not loc.count():
                return 0
            return parse_count(loc.first.inner_text())

        return {
            "followers": num("followers-count"),
            "likes": num("likes-count"),
            "posts": self.page.locator('[data-e2e="user-post-item"]').count(),
        }

    def check_login_and_stats(self, known_username: str = "") -> tuple[bool, str, dict]:
        """Kiểm tra đăng nhập + lấy username + lấy Followers/Likes/Posts chỉ trong 1 lần tải trang."""
        p = self.page
        p.goto("https://www.tiktok.com/profile", wait_until="domcontentloaded", timeout=40000)
        deadline = time.time() + 5.0
        username = ""
        while time.time() < deadline:
            u = p.url
            if "/login" in u:
                return False, "", {}
            m = re.search(r"tiktok\.com/@([^/?#]+)", u)
            if m:
                username = m.group(1)
                break
            p.wait_for_timeout(180)
        if "/login" in p.url:
            return False, "", {}
        if not username and known_username:
            username = known_username.lstrip("@")
            p.goto(f"https://www.tiktok.com/@{username}", wait_until="domcontentloaded", timeout=40000)
            if "/login" in p.url:
                return False, "", {}
        try:
            p.wait_for_selector('[data-e2e="followers-count"], #__UNIVERSAL_DATA_FOR_REHYDRATION__', timeout=4500)
        except Exception:
            pass
        st = self._read_profile_stats_dom()
        # Xác nhận đã login nếu URL không có /login và đọc được username hoặc có cookie sessionid
        if not username:
            try:
                cks = {c["name"] for c in p.context.cookies(["https://www.tiktok.com"])}
                if not (cks & {"sessionid", "sessionid_ss", "sid_tt"}):
                    return False, "", {}
            except Exception:
                pass
        return True, username, st

    def check_login(self) -> tuple[bool, str]:
        """Trả về (đã login?, username nếu đọc được)."""
        ok, username, _ = self.check_login_and_stats()
        return ok, username

    def get_stats(self, username: str) -> dict:
        """Đọc chỉ số công khai của tài khoản (followers/likes/số video) từ trang profile."""
        uname = username.lstrip("@")
        if f"/@{uname}" not in (self.page.url or ""):
            self.page.goto(f"https://www.tiktok.com/@{uname}", wait_until="domcontentloaded", timeout=45000)
        try:
            self.page.wait_for_selector('[data-e2e="followers-count"], #__UNIVERSAL_DATA_FOR_REHYDRATION__', timeout=4500)
        except Exception:
            pass
        return self._read_profile_stats_dom()

    # -------------------------------------------------------------- steps
    def _upload_file(self, video_path: str) -> None:
        self.log(f"  → Tải file: {Path(video_path).name}")
        self.dismiss_popups()
        self.page.locator('input[type="file"]').first.set_input_files(video_path)
        self.page.wait_for_selector('[data-e2e="caption_container"]', timeout=180000)
        # TikTok có thể tự khôi phục caption cũ sau khi khung hiện ra -> đợi thêm
        time.sleep(4)
        self.dismiss_popups()

    def _caption_box(self):
        return self.page.locator('[data-e2e="caption_container"] div[contenteditable="true"]').first

    def _set_caption(self, caption: str, hashtags: list[str]) -> None:
        box = self._caption_box()
        box.click()
        self.page.keyboard.press("Control+A")
        self.page.keyboard.press("Delete")
        if caption:
            box.press_sequentially(caption, delay=15)
        for tag in hashtags:
            tag = tag.strip()
            if not tag:
                continue
            if not tag.startswith("#"):
                tag = "#" + tag
            self.page.keyboard.press("Space")
            box.press_sequentially(tag, delay=40)
            self.page.wait_for_timeout(1500)
            self.page.keyboard.press("Enter")   # chọn gợi ý đầu -> tạo hashtag thật
            self.page.wait_for_timeout(400)
        self.log("  → Đã điền caption/hashtag")

    def _set_schedule(self, when: str) -> None:
        target = datetime.strptime(when, "%Y-%m-%d %H:%M")
        p = self.page
        cont = p.locator('[data-e2e="schedule_container"]')
        cont.locator('label', has=p.locator('input[value="schedule"]')).first.click()
        p.wait_for_timeout(800)
        # Một số tài khoản lần đầu bật lịch sẽ hiện popup xác nhận
        for txt in ("Cho phép", "Allow", "Tiếp tục", "Continue"):
            try:
                p.get_by_role("button", name=txt, exact=True).click(timeout=800)
            except Exception:
                pass

        mm = round(target.minute / 5) * 5
        hh = target.hour + (1 if mm == 60 else 0)
        mm = 0 if mm == 60 else mm
        inputs = cont.locator('.scheduled-picker input[readonly]')
        inputs.nth(0).click()
        p.wait_for_timeout(500)
        cols = p.locator('.tiktok-timepicker-time-scroll-container')
        cols.nth(0).get_by_text(f"{hh:02d}", exact=True).click()
        cols.nth(1).get_by_text(f"{mm:02d}", exact=True).click()

        inputs.nth(1).click()
        p.wait_for_timeout(500)
        cal = p.locator('.calendar-wrapper')
        for _ in range(24):
            month_txt = cal.locator('.month-title').inner_text().strip()
            year_txt = cal.locator('.year-title').inner_text().strip()
            month = MONTHS.get(month_txt)
            if month is None:
                digits = re.findall(r"\d+", month_txt)
                month = int(digits[0]) if digits else target.month
            year = int(re.findall(r"\d+", year_txt)[0])
            if (year, month) == (target.year, target.month):
                break
            forward = (target.year, target.month) > (year, month)
            cal.locator('.arrow').nth(1 if forward else 0).click()
            p.wait_for_timeout(300)
        cal.locator('span.day.valid', has_text=re.compile(rf"^{target.day}$")).click()
        self.log(f"  → Hẹn giờ: {target:%Y-%m-%d} {hh:02d}:{mm:02d}")

    def _set_privacy(self, privacy: str) -> None:
        if privacy not in PRIVACY_LABELS or privacy == "public":
            return
        p = self.page
        btn = p.locator("button, [role=button], [role=combobox]").filter(has_text=ALL_PRIVACY).first
        btn.click()
        p.wait_for_timeout(600)
        for label in PRIVACY_LABELS[privacy]:
            opt = p.get_by_text(label, exact=True)
            if opt.count():
                opt.last.click()
                self.log(f"  → Quyền riêng tư: {label}")
                p.wait_for_timeout(400)
                return
        raise RuntimeError("Không chọn được quyền riêng tư")

    def _set_cover(self, image: str) -> None:
        if not image or not Path(image).exists():
            return
        p = self.page
        p.locator('[data-e2e="cover_container"] .edit-container').first.click()
        p.wait_for_timeout(1500)
        dlg = p.locator('[role="dialog"], .TUXModal, [class*="Modal"]').filter(
            has_text=re.compile(r"ảnh bìa|cover", re.I)).last
        try:
            # Editor mới: phải chuyển sang tab "Tải ảnh bìa lên" trước
            for txt in ("Tải ảnh bìa lên", "Upload cover"):
                tab = dlg.get_by_text(txt, exact=True)
                if tab.count():
                    tab.first.click()
                    p.wait_for_timeout(1000)
                    break
            inp = dlg.locator('input[type="file"][accept*="image"]')
            if not inp.count():
                inp = p.locator('input[type="file"][accept*="image"]')
            inp.last.set_input_files(image)
            p.wait_for_timeout(3500)
            for txt in ("Lưu", "Save", "Xác nhận", "Confirm"):
                b = dlg.get_by_role("button", name=txt, exact=True)
                if b.count() and b.first.is_enabled():
                    b.first.evaluate("e => e.click()")   # nút có thể nằm ngoài viewport
                    break
            else:
                raise RuntimeError("không thấy nút Lưu ảnh bìa")
            dlg.wait_for(state="hidden", timeout=15000)
        except Exception:
            # Đóng editor để không chặn các bước sau
            for txt in ("Hủy", "Cancel"):
                try:
                    dlg.get_by_role("button", name=txt, exact=True).first.evaluate("e => e.click()", timeout=2000)
                    break
                except Exception:
                    pass
            p.keyboard.press("Escape")
            raise
        p.wait_for_timeout(1000)
        self.log("  → Đã đặt ảnh bìa")

    def _attach_music(self, query: str) -> None:
        """Mở trình chỉnh sửa video TikTok Studio để tìm và gắn nhạc nền theo từ khóa."""
        q = (query or "").strip()
        if not q:
            return
        p = self.page
        edit_btn = p.locator("button, [role='button']").filter(
            has_text=re.compile(r"Chỉnh sửa video|Edit video", re.I)
        )
        if not edit_btn.count():
            self.log("  ⚠ Không thấy nút 'Chỉnh sửa video' để gắn nhạc, bỏ qua.")
            return
        edit_btn.first.click()
        p.wait_for_timeout(2500)
        dlg = p.locator('[role="dialog"], .TUXModal, [class*="Modal"], [class*="editor"]').last
        try:
            # Chuyển sang tab Âm thanh / Sounds
            for txt in ("Âm thanh", "Sounds", "Nhạc", "Music"):
                tab = dlg.get_by_text(txt, exact=True)
                if tab.count():
                    tab.first.click()
                    p.wait_for_timeout(1000)
                    break
            search_inp = dlg.locator('input[type="search"], input[placeholder*="Tìm"], input[placeholder*="Search"]')
            if search_inp.count():
                search_inp.first.click()
                search_inp.first.fill(q)
                p.keyboard.press("Enter")
                p.wait_for_timeout(2500)
            # Bấm nút Dùng / Use / + ở bài hát đầu tiên
            use_btn = dlg.locator("button, [role='button']").filter(
                has_text=re.compile(r"^(Dùng|Sử dụng|Use|Thêm|Add|\+)$", re.I)
            )
            if not use_btn.count():
                raise RuntimeError(f"Không tìm thấy bài hát nào cho '{q}'")
            use_btn.first.click()
            p.wait_for_timeout(1800)
            # Lưu chỉnh sửa
            for txt in ("Lưu chỉnh sửa", "Save edits", "Lưu", "Save"):
                b = dlg.get_by_role("button", name=re.compile(f"^{txt}$", re.I))
                if b.count() and b.last.is_enabled():
                    b.last.click()
                    p.wait_for_timeout(2000)
                    self.log(f"  → Đã gắn nhạc nền TikTok: '{q}'")
                    return
            raise RuntimeError("Không thấy nút Lưu chỉnh sửa nhạc")
        except Exception:
            for txt in ("Hủy", "Cancel", "Đóng", "Close"):
                try:
                    dlg.get_by_role("button", name=re.compile(f"^{txt}$", re.I)).first.click(timeout=1500)
                    break
                except Exception:
                    pass
            p.keyboard.press("Escape")
            raise

    def _check_moderation(self) -> None:
        modal = self.page.locator('.TUXModal', has_text=MODERATION_TEXT)
        try:
            modal.first.wait_for(state="visible", timeout=5000)
        except Exception:
            return
        try:
            modal.first.locator('.common-modal-close').click()
            self.page.locator('[data-e2e="discard_post_button"]').click()
            self.page.locator('.common-modal-confirm-modal button').last.click()
        except Exception:
            pass
        raise ContentModerationBlocked("TikTok chặn: nội dung có thể bị hạn chế")

    def _wait_confirm(self, api_state: dict, start_url: str, timeout_s: int = 90) -> str:
        end = time.time() + timeout_s
        while time.time() < end:
            if api_state.get("fail"):
                raise RuntimeError(api_state["fail"])
            try:
                body = self.page.locator("body").inner_text(timeout=2000)
            except Exception:
                body = ""
            if FAILURE_TEXT.search(body):
                raise RuntimeError("TikTok báo lỗi sau khi bấm đăng")
            if api_state.get("ok"):
                return "API publish trả về thành công"
            if SUCCESS_TEXT.search(body):
                return "Thấy thông báo thành công"
            if "/upload" in start_url and "/upload" not in self.page.url:
                return f"Chuyển trang: {self.page.url}"
            self.page.wait_for_timeout(2000)
        raise RuntimeError("Không xác nhận được kết quả đăng sau %ss" % timeout_s)

    # --------------------------------------------------------------- main
    def upload(self, job: UploadJob, on_step: Callable[[str], None] | None = None) -> str:
        step = on_step or (lambda _s: None)
        step("Mở trang")
        self.open_upload_page()
        step("Đang tải vid")
        self._upload_file(job.video_path)
        step("Điền caption")
        self._set_caption(job.caption, job.hashtags or [])
        if job.cover:
            step("Đặt ảnh bìa")
            try:
                self._set_cover(job.cover)
            except Exception as e:  # noqa: BLE001
                self.log(f"  ⚠ Không đặt được ảnh bìa: {e}")
        if job.music_query:
            step("Gắn nhạc nền")
            try:
                self._attach_music(job.music_query)
            except Exception as e:  # noqa: BLE001
                self.log(f"  ⚠ Không gắn được nhạc '{job.music_query}': {e}")
        if job.privacy != "public":
            step("Quyền riêng tư")
        self._set_privacy(job.privacy)

        if job.schedule_at and job.mode in ("post", "schedule"):
            step("Hẹn giờ")
            self._set_schedule(job.schedule_at)

        self.page.mouse.wheel(0, 3000)
        self.page.wait_for_timeout(800)

        if job.mode == "dry_run":
            self.log("  → DRY RUN: dừng trước khi bấm Đăng")
            step("Dry run")
            return "dry_run"

        api_state: dict = {}
        btn = '[data-e2e="save_draft_button"]' if job.mode == "draft" else '[data-e2e="post_video_button"]'
        start_url = self.page.url
        step("Đang bấm nút")
        self.page.locator(btn).click()
        self._check_moderation()
        # Popup "Đăng ngay?" (khi bật kiểm tra nội dung) -> bấm xác nhận
        for txt in ("Đăng ngay", "Post now"):
            try:
                self.page.get_by_role("button", name=txt).click(timeout=1500)
            except Exception:
                pass
        step("Chờ xác nhận")
        reason = self._wait_confirm(api_state, start_url)
        step("Hoàn tất")
        time.sleep(4)   # để TikTok xử lý xong phía server trước video kế tiếp
        return reason

    # ------------------------------------------------- quản lý video kênh
    def list_channel_videos(self, max_rounds: int = 120, stop=None) -> list[dict]:
        """Đọc toàn bộ video trên trang Quản lý nội dung của TikTok Studio (bắt XHR API + cuộn nhanh thông minh)."""
        p = self.page
        xhr_items: dict[str, dict] = {}
        xhr_state = {"has_more": None, "last_at": 0.0, "seen_resp": False}

        def _on_resp(resp):
            try:
                u = resp.url
                if not any(k in u for k in ("item_list", "content/list", "creator/item", "post/item")):
                    return
                if resp.status != 200:
                    return
                data = resp.json()
                inner = data.get("data") if isinstance(data.get("data"), dict) else {}
                lst = (data.get("itemList") or data.get("item_list")
                       or inner.get("item_list") or inner.get("items"))
                if not isinstance(lst, list):
                    return
                xhr_state["seen_resp"] = True
                xhr_state["last_at"] = time.time()
                hm = data.get("hasMore") if "hasMore" in data else (
                    data.get("has_more") if "has_more" in data else (
                        inner.get("has_more") if "has_more" in inner else inner.get("hasMore")
                    )
                )
                if hm is not None:
                    xhr_state["has_more"] = bool(hm)
                for it in lst:
                    vid = str(it.get("id") or it.get("item_id") or it.get("aweme_id") or "")
                    if not vid:
                        continue
                    st = it.get("stats") or it.get("statistics") or {}
                    ct = it.get("createTime") or it.get("create_time") or 0
                    posted = datetime.fromtimestamp(int(ct)).strftime("%Y-%m-%d %H:%M:%S") if ct else ""
                    priv_map = {0: "Công khai", 1: "Chỉ mình tôi", 2: "Bạn bè"}
                    priv = priv_map.get(it.get("private_status"), "")
                    viol = str(it.get("violation_reason") or it.get("ineligible_reason") or it.get("review_msg") or "")
                    pcode = str(it.get("penalty_code") or it.get("violation_code") or "")
                    dur_sec = int((it.get("video") or {}).get("duration") or it.get("duration") or 0)
                    xhr_items[vid] = {
                        "views": int(st.get("playCount") or st.get("play_count") or 0),
                        "likes": int(st.get("diggCount") or st.get("digg_count") or 0),
                        "comments": int(st.get("commentCount") or st.get("comment_count") or 0),
                        "shares": int(st.get("shareCount") or st.get("share_count") or 0),
                        "posted": posted,
                        "privacy": priv,
                        "title": str(it.get("desc") or it.get("title") or ""),
                        "duration": f"{dur_sec // 60:02d}:{dur_sec % 60:02d}" if dur_sec > 0 else "",
                        "violation_detail": viol,
                        "penalty_code": pcode,
                    }
            except Exception:
                pass

        scroll_js = """() => {
            const rows = document.querySelectorAll('[data-tt="components_RowLayout_FlexRow"]');
            let scrolled = false;
            if (rows.length) {
                let el = rows[rows.length - 1].parentElement;
                while (el && el !== document.body) {
                    if (el.scrollHeight > el.clientHeight + 20) {
                        el.scrollTop += Math.max(el.clientHeight * 2.2, 1800);
                        scrolled = true;
                        break;
                    }
                    el = el.parentElement;
                }
            }
            window.scrollBy(0, 2200);
            return scrolled;
        }"""

        p.on("response", _on_resp)
        found: dict[str, dict] = {}
        try:
            try:
                p.set_viewport_size({"width": 1280, "height": 900})
            except Exception:
                pass
            p.goto(CONTENT_URL, wait_until="domcontentloaded", timeout=45000)
            if "/login" in p.url:
                raise NotLoggedIn("Profile chưa đăng nhập TikTok")

            # Đợi danh sách video hiện ra (tối đa 10s, thoát ngay nếu XHR báo kênh 0 video)
            deadline = time.time() + 10.0
            has_row = False
            while time.time() < deadline:
                if stop and stop():
                    break
                if "/login" in p.url:
                    raise NotLoggedIn("Profile chưa đăng nhập TikTok")
                if p.locator('[data-tt="components_RowLayout_FlexRow"] a[href*="/video/"]').count() > 0:
                    has_row = True
                    break
                if xhr_state["seen_resp"] and xhr_state["has_more"] is False and not xhr_items:
                    return []
                p.wait_for_timeout(180)
            if not has_row and not xhr_items:
                return []

            stale = 0
            for _ in range(max_rounds):
                if stop and stop():
                    break
                before_dom = len(found)
                before_xhr = len(xhr_items)
                for v in p.evaluate(SCRAPE_JS):
                    found[v["id"]] = v

                # Nếu XHR đã xác nhận hết video và vòng này không tăng thêm -> dừng ngay (không chờ 16s!)
                if xhr_state["has_more"] is False and len(found) == before_dom and stale >= 1:
                    break

                # Cuộn nhanh bằng JS trực tiếp trên container danh sách
                try:
                    p.evaluate(scroll_js)
                except Exception:
                    p.mouse.wheel(0, 1800)

                # Chờ động tối đa 480ms (hoặc 750ms khi stale) và thoát sớm ngay khi có item mới
                max_wait = 0.48 if stale == 0 else 0.75
                t0 = time.time()
                grew = False
                while time.time() - t0 < max_wait:
                    p.wait_for_timeout(110)
                    if len(xhr_items) > before_xhr:
                        grew = True
                        break
                    cur_batch = p.evaluate(SCRAPE_JS)
                    for v in cur_batch:
                        found[v["id"]] = v
                    if len(found) > before_dom:
                        grew = True
                        break
                    if xhr_state["has_more"] is False and (time.time() - xhr_state["last_at"]) > 0.35:
                        break

                if not grew:
                    for v in p.evaluate(SCRAPE_JS):
                        found[v["id"]] = v
                grew = (len(found) > before_dom) or (len(xhr_items) > before_xhr)
                stale = 0 if grew else (stale + 1)
                if xhr_state["has_more"] is False and stale >= 1:
                    break
                if stale >= 3:
                    break
        finally:
            try:
                p.remove_listener("response", _on_resp)
            except Exception:
                pass

        # Gộp cả DOM lẫn XHR để cuộn nhanh không bao giờ bỏ sót video nào bị virtual-scroll ẩn
        all_ids = list(dict.fromkeys([*found.keys(), *xhr_items.keys()]))
        out = []
        for vid in all_ids:
            v = found.get(vid) or {}
            x = xhr_items.get(vid) or {}
            nums = [parse_count(n) for n in v.get("nums", [])] + [0, 0, 0, 0]
            stage = v.get("stage", "")
            is_date = bool(re.search(
                r"\d{1,2}:\d{2}|tháng|thg|\b20\d\d\b|AM|PM|SA|CH|ago|trước|yesterday|hôm qua|月|日|時間|分前",
                stage, re.I,
            ))
            viol = x.get("violation_detail") or v.get("violation") or ("" if is_date else stage)
            out.append({
                "video_id": vid,
                "url": v.get("url") or f"https://www.tiktok.com/video/{vid}",
                "title": v.get("title") or x.get("title") or "",
                "duration": v.get("duration") or x.get("duration") or "",
                "privacy": v.get("privacy") or x.get("privacy") or "Công khai",
                "views": x.get("views") if x.get("views") else nums[0],
                "likes": x.get("likes") if x.get("likes") else nums[1],
                "comments": x.get("comments") if x.get("comments") else nums[2],
                "shares": x.get("shares") if x.get("shares") else nums[3],
                "posted": x.get("posted") or (stage if is_date else ""),
                "stage": viol if viol else ("" if is_date else stage),
                "violation_detail": viol,
                "penalty_code": x.get("penalty_code") or v.get("penalty_code") or "",
            })
        return out

    def _row_for(self, video_id: str):
        p = self.page
        if "/tiktokstudio/content" not in p.url:
            self.list_channel_videos(max_rounds=1)
        for _ in range(80):
            row = p.locator('[data-tt="components_RowLayout_FlexRow"]', has=p.locator(f'a[href*="/video/{video_id}"]'))
            if row.count():
                row.first.scroll_into_view_if_needed()
                return row.first
            p.mouse.wheel(0, 900)
            p.wait_for_timeout(900)
        raise RuntimeError(f"Không tìm thấy video {video_id} trên trang quản lý")

    def set_video_privacy(self, video_id: str, privacy: str) -> None:
        row = self._row_for(video_id)
        row.locator('[data-tt="components_PrivacyCell_TUXButton"]').click()
        self.page.wait_for_timeout(700)
        for label in PRIVACY_LABELS[privacy]:
            opt = self.page.get_by_text(label, exact=True)
            if opt.count():
                opt.last.click()
                self.page.wait_for_timeout(1500)
                # một số trường hợp TikTok hỏi xác nhận
                for t in ("Xác nhận", "Confirm", "OK"):
                    try:
                        self.page.get_by_role("button", name=t, exact=True).click(timeout=1200)
                    except Exception:
                        pass
                return
        raise RuntimeError("Không thấy lựa chọn quyền riêng tư")

    def delete_video(self, video_id: str) -> None:
        row = self._row_for(video_id)
        row.locator('[data-tt="components_ActionCell_Clickable"]').last.click()
        self.page.wait_for_timeout(700)
        self.page.get_by_text(re.compile("^(Xóa|Delete)$")).last.click()
        self.page.wait_for_timeout(800)
        dialog = self.page.locator('[role="dialog"], .TUXModal, [class*="modal" i]').last
        dialog.get_by_role("button", name=re.compile("^(Xóa|Delete)$")).last.click()
        self.page.wait_for_timeout(2500)

    def get_country(self) -> str:
        """Quốc gia theo IP mà profile đang dùng (proxy)."""
        import json
        self.page.goto("https://ipinfo.io/json", wait_until="domcontentloaded", timeout=30000)
        try:
            data = json.loads(self.page.locator("body").inner_text())
            return data.get("country", "") or ""
        except Exception:
            return ""
