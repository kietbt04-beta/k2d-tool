"""Toàn bộ thao tác chuyên sâu TikTok cho K2D TOOL v2.0:
- Đăng nhập tự động TikTok (Cookie / User+Pass / 2FA / Hotmail OTP)
- Đăng nhập Hotmail tự động (lưu session)
- Check tình trạng Bật Kiếm Tiền (Creator Rewards Beta), gửi đơn BKT, Rút khỏi quỹ (Opt-out)
- Check KYC & VAT, Quét Doanh Thu / Số Dư ($Earned / $Balance / RPM), Cài đặt Min Pay
- Check Quốc Gia tài khoản (QG: cookie + passport API + /setting + IP fallback)
- Thêm liên kết PayPal (link bypass OTP) & Check PayPal liên kết
- Auto Appeal (Kháng cáo Kênh / Video), Thùng Rác Video 30 ngày (Quét / Khôi phục / Xóa vĩnh viễn)
- Quét vi phạm chi tiết (Không nguyên tác, Chất lượng thấp, Mã xử phạt)
"""
from __future__ import annotations

import json
import random
import re
import string
import time
from pathlib import Path
from typing import Callable
from urllib.parse import quote

import requests

from . import config
from .auth_mail import extract_country_from_cookie, fetch_mailbox, format_cookies_header, generate_totp, parse_cookies
from .tiktok_uploader import NotLoggedIn, TikTokSession

UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
API_TIMEOUT = (3, 5)  # connect 3s, read 5s — thất bại nhanh để không treo luồng quét


def _proxy_dict(proxy: str, ptype: str = "http") -> dict | None:
    px = (proxy or "").strip()
    if not px:
        return None
    if "://" in px:
        low = px.lower()
        if low.startswith("socks5://"):
            url = "socks5h://" + px[len("socks5://"):]
        elif low.startswith("socks4://"):
            url = "socks4a://" + px[len("socks4://"):]
        else:
            url = px
    else:
        parts = px.split(":", 3)
        scheme = "socks5h" if (ptype or "").lower().startswith("socks") else "http"
        if len(parts) == 4 and parts[1].isdigit():
            url = f"{scheme}://{quote(parts[2], safe='')}:{quote(parts[3], safe='')}@{parts[0]}:{parts[1]}"
        elif len(parts) == 2 and parts[1].isdigit():
            url = f"{scheme}://{parts[0]}:{parts[1]}"
        else:
            url = f"{scheme}://{px}"
    return {"http": url, "https": url}


def _cookie_session(acc: dict) -> requests.Session | None:
    """Tạo requests.Session gắn cookie + proxy của tài khoản để gọi TikTok API siêu nhanh (không cần mở Chrome)."""
    raw_ck = (acc.get("cookie") or "").strip()
    if not raw_ck:
        return None
    cks = parse_cookies(raw_ck, default_domain=".tiktok.com")
    if not cks:
        return None
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA_DESKTOP,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
        "Referer": "https://www.tiktok.com/tiktokstudio",
        "Origin": "https://www.tiktok.com",
        "Cookie": format_cookies_header(cks),
    })
    px = _proxy_dict(acc.get("proxy", ""), acc.get("ptype", "http"))
    if px:
        s.proxies.update(px)
    return s


def _plain_session(acc: dict) -> requests.Session:
    """Tạo requests.Session sạch (gắn proxy nếu có, không gắn cookie hết hạn/WAF)."""
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA_DESKTOP,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
        "Referer": "https://www.tiktok.com/",
    })
    px = _proxy_dict(acc.get("proxy", ""), acc.get("ptype", "http"))
    if px:
        s.proxies.update(px)
    return s


def api_check_login(acc: dict, session: requests.Session | None = None) -> dict | None:
    """Check Login & Country cực nhanh qua HTTP Request (/passport/web/account/info/) bằng Cookie.
    Trả về dict {'logged': bool, 'username': str, 'country': str, 'sec_uid': str} hoặc None nếu lỗi mạng."""
    s = session or _cookie_session(acc)
    if not s:
        return {"logged": False, "username": (acc.get("username") or "").lstrip("@"), "country": "", "sec_uid": "", "reason": "no_cookie"}
    try:
        r = s.get("https://www.tiktok.com/passport/web/account/info/", timeout=API_TIMEOUT)
        if r.ok and r.text.strip().startswith("{"):
            body = r.json()
            d = body.get("data") or {}
            if body.get("message") == "success" and (d.get("user_id") or d.get("username")):
                uname = str(d.get("username") or acc.get("username") or "").lstrip("@")
                qg = ""
                for k in ("region", "country", "country_code", "store_region"):
                    v = str(d.get(k) or "").strip().upper()
                    if len(v) == 2:
                        qg = v
                        break
                if not qg:
                    qg = extract_country_from_cookie(acc.get("cookie") or "")
                return {
                    "logged": True,
                    "username": uname,
                    "country": qg,
                    "sec_uid": str(d.get("sec_user_id") or d.get("sec_uid") or ""),
                    "avatar_url": str(d.get("avatar_url") or ""),
                }
            err_code = d.get("error_code")
            err_txt = f"{d.get('name', '')} {d.get('description', '')}".lower()
            if (
                err_code in (8, 13, 1004, 1008, 1009, 2003)
                or body.get("message") == "error"
                or any(k in err_txt for k in ("expired", "sign in", "login", "not_login"))
            ):
                return {"logged": False, "username": (acc.get("username") or "").lstrip("@"), "country": "", "sec_uid": ""}
        # Fallback HTTP kiểm tra chuyển hướng trang TikTok Studio
        r2 = s.get("https://www.tiktok.com/tiktokstudio/content", timeout=API_TIMEOUT, allow_redirects=False)
        loc = (r2.headers.get("Location") or "").lower()
        if r2.status_code in (301, 302, 303, 307, 308) and "/login" in loc:
            return {"logged": False, "username": (acc.get("username") or "").lstrip("@"), "country": "", "sec_uid": ""}
    except Exception:
        return None
    return None


def api_check_country(acc: dict) -> str:
    """13. Check Quốc gia (QG) 100% bằng HTTP Request:
    1. Cookie store-country-code  2. /passport/web/account/info/
    3. /tiktokstudio/api/web/user 4. ipinfo.io theo proxy tài khoản."""
    ck = extract_country_from_cookie(acc.get("cookie") or "")
    if ck:
        return ck
    s = _cookie_session(acc)
    if s:
        res = api_check_login(acc, session=s)
        if res and res.get("country"):
            return res["country"]
        try:
            ru = s.get("https://www.tiktok.com/tiktokstudio/api/web/user", params={"needIsVerified": "false"}, timeout=API_TIMEOUT)
            if ru.ok and ru.text.strip().startswith("{"):
                ud = ru.json()
                reg = ((((ud.get("userBaseInfo") or {}).get("UserProfile") or {}).get("UserBase") or {}).get("Region") or {})
                for k in ("CountryCode", "RegionCode", "country_code", "region"):
                    v = str(reg.get(k) or "").strip().upper()
                    if len(v) == 2:
                        return v
        except Exception:
            pass
    # Fallback theo IP (qua proxy của tài khoản nếu có)
    try:
        sp = _plain_session(acc)
        ri = sp.get("https://ipinfo.io/json", timeout=API_TIMEOUT)
        if ri.ok and ri.text.strip().startswith("{"):
            cc = str(ri.json().get("country") or "").strip().upper()
            if len(cc) == 2:
                return cc
    except Exception:
        pass
    return ""


def _fetch_profile_info(acc: dict, username: str, session: requests.Session | None = None) -> dict | None:
    """Đọc followers, likes, posts và sec_uid hoàn toàn bằng HTTP Request (hỗ trợ cả có cookie & không cookie)."""
    uname = (username or acc.get("username") or "").lstrip("@").strip()
    if not uname:
        return None

    # 1. Thử trang /@username bằng session có cookie (trả __UNIVERSAL_DATA_FOR_REHYDRATION__ đầy đủ nhất)
    s_ck = session or _cookie_session(acc)
    if s_ck:
        try:
            r = s_ck.get(f"https://www.tiktok.com/@{uname}", timeout=(4, 7))
            if r.ok:
                m = re.search(
                    r'<script[^>]+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>',
                    r.text, re.S,
                )
                if m:
                    data = json.loads(m.group(1))
                    ud = (data.get("__DEFAULT_SCOPE__") or {}).get("webapp.user-detail") or {}
                    uinfo = ud.get("userInfo") or {}
                    stats = uinfo.get("stats") or {}
                    user_obj = uinfo.get("user") or {}
                    if stats:
                        avt = str(
                            user_obj.get("avatarThumb")
                            or user_obj.get("avatarMedium")
                            or user_obj.get("avatarLarger")
                            or ""
                        )
                        return {
                            "followers": int(stats.get("followerCount") or 0),
                            "likes": int(stats.get("heartCount") or stats.get("heart") or 0),
                            "posts": int(stats.get("videoCount") or 0),
                            "sec_uid": str(user_obj.get("secUid") or ""),
                            "avatar_url": avt,
                        }
        except Exception:
            pass

    # 2. Fallback không cần cookie / vượt WAF: trang https://www.tiktok.com/embed/@username
    s_pub = _plain_session(acc)
    try:
        r = s_pub.get(f"https://www.tiktok.com/embed/@{uname}", timeout=(4, 7))
        if r.ok:
            m = re.search(
                r'<script[^>]+id="__FRONTITY_CONNECT_STATE__"[^>]*>(.*?)</script>',
                r.text, re.S,
            )
            if m:
                st = json.loads(m.group(1))
                sdata = (st.get("source") or {}).get("data") or {}
                d = sdata.get(f"/embed/@{uname}") or next(
                    (v for v in sdata.values() if isinstance(v, dict) and "userInfo" in v), {}
                )
                ui = d.get("userInfo") or {}
                vlist = d.get("videoList") or []
                sec_uid = ""
                if vlist and vlist[0].get("id"):
                    vid0 = vlist[0]["id"]
                    for v_url, v_hdr in (
                        (
                            f"https://m.tiktok.com/v/{vid0}.html",
                            {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/131.0.0.0 Mobile Safari/537.36"},
                        ),
                        (f"https://www.tiktok.com/@{uname}/video/{vid0}", {}),
                    ):
                        try:
                            rv = s_pub.get(v_url, headers=v_hdr, timeout=(4, 7))
                            if rv.ok:
                                ms = (
                                    re.search(r'"secUid"\s*:\s*"(MS4wLjABAAAA[A-Za-z0-9_-]{40,90})"', rv.text)
                                    or re.search(r"MS4wLjABAAAA[A-Za-z0-9_-]{40,90}", rv.text)
                                )
                                if ms:
                                    sec_uid = ms.group(1) if ms.lastindex else ms.group(0)
                                    break
                        except Exception:
                            pass
                if ui:
                    avt = str(
                        ui.get("avatarThumbUrl")
                        or ui.get("avatarThumb")
                        or ui.get("avatarMedium")
                        or ui.get("avatarLarger")
                        or ui.get("avatarUri")
                        or ""
                    )
                    return {
                        "followers": int(ui.get("followerCount") or 0),
                        "likes": int(ui.get("heartCount") or 0),
                        "posts": len(vlist),
                        "sec_uid": sec_uid,
                        "avatar_url": avt,
                    }
    except Exception:
        pass
    return None


def download_channel_avatar(
    acc: dict,
    avatar_url: str,
    username: str = "",
    session: requests.Session | None = None,
) -> str:
    """Tải ảnh đại diện kênh TikTok, cắt tròn 28x28 sắc nét (PNG) và lưu vào data/avtCache/."""
    url = (avatar_url or "").strip()
    if not url or not url.startswith("http"):
        return ""
    try:
        from io import BytesIO
        from PIL import Image, ImageDraw
    except ImportError:
        return ""
    s = session or _plain_session(acc)
    try:
        r = s.get(url, timeout=(4, 8), headers={"Referer": "https://www.tiktok.com/"})
        if not r.ok or len(r.content) < 200:
            return ""
        im = Image.open(BytesIO(r.content)).convert("RGBA")
        w, h = im.size
        side = min(w, h)
        left, top = (w - side) // 2, (h - side) // 2
        im = im.crop((left, top, left + side, top + side))
        hi = 112
        im = im.resize((hi, hi), Image.Resampling.LANCZOS)
        mask = Image.new("L", (hi, hi), 0)
        ImageDraw.Draw(mask).ellipse((2, 2, hi - 3, hi - 3), fill=255)
        out_hi = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
        out_hi.paste(im, (0, 0), mask)
        ImageDraw.Draw(out_hi).ellipse((2, 2, hi - 3, hi - 3), outline=(200, 206, 214, 210), width=3)
        avt_dir = config.DATA_DIR / "avtCache"
        avt_dir.mkdir(parents=True, exist_ok=True)
        key = re.sub(r"[^a-zA-Z0-9_.-]+", "_", (username or str(acc.get("id") or "acc")).lstrip("@"))
        out_path = avt_dir / f"{key}.png"
        out_hi.resize((28, 28), Image.Resampling.LANCZOS).save(out_path, "PNG", optimize=True)
        return str(out_path)
    except Exception:
        return ""


def api_get_profile_stats(acc: dict, username: str, session: requests.Session | None = None) -> dict | None:
    """Đọc followers, likes, posts & tải avatar nhanh từ TikTok bằng HTTP Request (~0.5–1.5s)."""
    info = _fetch_profile_info(acc, username, session=session)
    if not info:
        return None
    out = {"followers": info["followers"], "likes": info["likes"], "posts": info["posts"]}
    if info.get("avatar_url"):
        avt_p = download_channel_avatar(acc, info["avatar_url"], username=username, session=session)
        if avt_p:
            out["avt_path"] = avt_p
    return out


def _parse_api_video_item(it: dict, username: str = "") -> dict | None:
    vid = str(it.get("id") or it.get("item_id") or it.get("aweme_id") or "")
    if not vid:
        return None
    st = it.get("stats") or it.get("statistics") or {}
    ct = it.get("createTime") or it.get("create_time") or 0
    posted = ""
    if ct:
        try:
            posted = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(ct)))
        except Exception:
            posted = ""
    priv_map = {0: "Công khai", 1: "Chỉ mình tôi", 2: "Bạn bè"}
    if it.get("privateItem") is True:
        priv = "Chỉ mình tôi"
    else:
        priv = priv_map.get(it.get("private_status"), "Công khai")
    viol = str(it.get("violation_reason") or it.get("ineligible_reason") or it.get("review_msg") or "")
    pcode = str(it.get("penalty_code") or it.get("violation_code") or "")
    dur_sec = int((it.get("video") or {}).get("duration") or it.get("duration") or 0)
    dur = f"{dur_sec // 60:02d}:{dur_sec % 60:02d}" if dur_sec > 0 else ""
    url = f"https://www.tiktok.com/@{username}/video/{vid}" if username else f"https://www.tiktok.com/video/{vid}"
    return {
        "video_id": vid,
        "url": url,
        "title": str(it.get("desc") or it.get("title") or ""),
        "duration": dur,
        "privacy": priv,
        "views": int(st.get("playCount") or st.get("play_count") or 0),
        "likes": int(st.get("diggCount") or st.get("digg_count") or 0),
        "comments": int(st.get("commentCount") or st.get("comment_count") or 0),
        "shares": int(st.get("shareCount") or st.get("share_count") or 0),
        "posted": posted,
        "stage": viol,
        "violation_detail": viol,
        "penalty_code": pcode,
    }


def _parse_studio_manage_item(it: dict, username: str = "") -> dict | None:
    """Parse 1 item từ POST /tiktok/creator/manage/item_list/v1/ (TikTok Studio API chính chủ)."""
    vid = str(it.get("item_id") or it.get("id") or "")
    if not vid:
        return None
    ct = it.get("post_time") or it.get("create_time") or 0
    posted = ""
    if ct:
        try:
            posted = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(ct)))
        except Exception:
            posted = ""
    vis_map = {1: "Công khai", 2: "Bạn bè", 3: "Chỉ mình tôi"}
    priv = vis_map.get(int(it.get("visibility") or 1), "Công khai")
    dur_raw = int(it.get("duration") or 0)
    dur_sec = dur_raw // 1000 if dur_raw > 10000 else dur_raw
    dur = f"{dur_sec // 60:02d}:{dur_sec % 60:02d}" if dur_sec > 0 else ""

    # Phát hiện trạng thái duyệt / hạn chế / vi phạm (VVP) trực tiếp từ Studio JSON
    st_code = it.get("status")
    in_rev = bool(it.get("in_review"))
    viol = str(it.get("violation_reason") or it.get("ineligible_reason") or it.get("review_msg") or "")
    pcode = str(it.get("penalty_code") or it.get("violation_code") or "")
    if not viol:
        if in_rev:
            viol = "Đang xét duyệt (In review)"
        elif st_code not in (102, 0, None):
            st_labels = {
                101: "Đang xử lý",
                103: "Đã lên lịch",
                104: "Vi phạm / Bị gỡ",
                105: "Bị hạn chế (Không đủ điều kiện FYP)",
                106: "Bị tắt tiếng (Bản quyền âm thanh)",
                107: "Đang kháng cáo",
                108: "Bị ẩn / Xóa do vi phạm",
            }
            viol = st_labels.get(int(st_code), f"Hạn chế / Lỗi (Code {st_code})")
            if not pcode and int(st_code) not in (101, 103):
                pcode = f"ST-{st_code}"
    if not viol and isinstance(it.get("permissions"), dict):
        # Kiểm tra thông báo khóa quyền từ TikTok Studio (bản quyền / vi phạm / bị hạn chế)
        for perm in it["permissions"].values():
            if isinstance(perm, dict) and perm.get("reason"):
                rsn = str(perm["reason"])
                low_r = rsn.lower()
                if any(k in low_r for k in ("violat", "remov", "restrict", "copyright", "mute", "ban", "ineligible")):
                    viol = rsn[:120]
                    break

    url = f"https://www.tiktok.com/@{username}/video/{vid}" if username else f"https://www.tiktok.com/video/{vid}"
    return {
        "video_id": vid,
        "url": url,
        "title": str(it.get("desc") or it.get("title") or ""),
        "duration": dur,
        "privacy": priv,
        "views": int(it.get("play_count") or 0),
        "likes": int(it.get("like_count") or 0),
        "comments": int(it.get("comment_count") or 0),
        "shares": int(it.get("share_count") or 0),
        "posted": posted,
        "stage": viol,
        "violation_detail": viol,
        "penalty_code": pcode,
    }


def _studio_manage_videos(
    s: requests.Session,
    username: str = "",
    max_pages: int = 60,
    stop=None,
) -> list[dict] | None:
    """Quét toàn bộ video kênh qua POST /tiktok/creator/manage/item_list/v1/ (50 video/request, ~2–6s cả kênh,
    đọc được cả video riêng tư + trạng thái vi phạm/xét duyệt của TikTok Studio)."""
    params = {
        "aid": "1988",
        "app_name": "tiktok_creator_center",
        "device_platform": "web_pc",
        "channel": "tiktok_web",
        "locale": "en",
    }
    items_by_id: dict[str, dict] = {}
    cursor = 0
    ok_any = False
    for _ in range(max_pages):
        if stop and stop():
            break
        try:
            r = s.post(
                "https://www.tiktok.com/tiktok/creator/manage/item_list/v1/",
                params=params,
                json={"cursor": cursor, "size": 50, "query": {"conditions": [], "sort_orders": [{"field_name": "post_time", "order": 2}]}},
                timeout=(4, 8),
            )
            if not r.ok or not r.text.strip().startswith("{"):
                break
            d = r.json()
            if d.get("status_code") != 0:
                break
            ok_any = True
            lst = d.get("item_list") or []
            for it in lst:
                parsed = _parse_studio_manage_item(it, username)
                if parsed:
                    items_by_id[parsed["video_id"]] = parsed
            nxt = d.get("cursor")
            if not d.get("has_more") or not lst or nxt is None or nxt == cursor:
                break
            cursor = nxt
        except Exception:
            break
    return list(items_by_id.values()) if ok_any else None


def api_list_channel_videos(
    acc: dict,
    username: str = "",
    sec_uid: str = "",
    max_pages: int = 100,
    stop=None,
    session: requests.Session | None = None,
) -> list[dict] | None:
    """Quét toàn bộ danh sách video kênh 100% bằng HTTP Request (không mở Chrome):
    1) Ưu tiên POST /tiktok/creator/manage/item_list/v1/ (50 video/trang, có VVP & video riêng tư).
    2) Fallback GET /api/creator/item_list/ (hoạt động cả khi chưa có cookie / hết hạn cookie)."""
    uname = (username or acc.get("username") or "").lstrip("@").strip()
    s_ck = session or _cookie_session(acc)

    # Nhánh 1: TikTok Studio manage/item_list/v1 (nhanh gấp 3x, có cả in_review/status VVP & video riêng tư)
    if s_ck:
        studio_items = _studio_manage_videos(s_ck, uname, stop=stop)
        if studio_items is not None:
            return studio_items

    # Nhánh 2: Public /api/creator/item_list/ (hoạt động cả không cookie)
    s = s_ck or _plain_session(acc)
    if not sec_uid:
        if acc.get("cookie") and s_ck:
            lg = api_check_login(acc, session=s_ck)
            if lg:
                sec_uid = lg.get("sec_uid") or ""
                if not uname and lg.get("username"):
                    uname = lg["username"]
        if not sec_uid and uname:
            info = _fetch_profile_info(acc, uname, session=s_ck)
            if info:
                sec_uid = info.get("sec_uid") or ""
    if not sec_uid:
        return None

    device_id = str(random.randint(7250000000000000000, 7351147085025500000))
    cursor = int(time.time() * 1000)
    items_by_id: dict[str, dict] = {}
    ok_any = False
    dup_retries = 0
    cur_sess = s
    switched_plain = False

    for _ in range(max_pages):
        if stop and stop():
            break
        q = {
            "aid": "1988",
            "app_language": "en",
            "app_name": "tiktok_web",
            "browser_language": "en-US",
            "browser_name": "Mozilla",
            "browser_online": "true",
            "browser_platform": "Win32",
            "browser_version": "5.0 (Windows)",
            "channel": "tiktok_web",
            "cookie_enabled": "true",
            "count": "15",
            "cursor": str(cursor),
            "device_id": device_id,
            "device_platform": "web_pc",
            "focus_state": "true",
            "from_page": "user",
            "history_len": "2",
            "is_fullscreen": "false",
            "is_page_visible": "true",
            "language": "en",
            "os": "windows",
            "priority_region": "",
            "referer": "",
            "region": "US",
            "screen_height": "1080",
            "screen_width": "1920",
            "secUid": sec_uid,
            "type": "1",
            "tz_name": "UTC",
            "verifyFp": f"verify_{''.join(random.choices(string.hexdigits, k=7))}",
            "webcast_language": "en",
        }
        try:
            r = cur_sess.get("https://www.tiktok.com/api/creator/item_list/", params=q, timeout=(4, 8))
            if r.status_code in (401, 403) and not switched_plain:
                cur_sess = _plain_session(acc)
                switched_plain = True
                r = cur_sess.get("https://www.tiktok.com/api/creator/item_list/", params=q, timeout=(4, 8))
            if not r.ok or not r.text.strip().startswith("{"):
                break
            data = r.json()
            if data.get("statusCode") not in (0, None) and data.get("status_code") not in (0, None):
                break
            lst = data.get("itemList") or []
            ok_any = True
            cur_ids = {str(it.get("id")) for it in lst if it.get("id")}
            if cur_ids and cur_ids.issubset(items_by_id.keys()):
                dup_retries += 1
                if dup_retries >= 3:
                    break
                device_id = str(random.randint(7250000000000000000, 7351147085025500000))
                continue
            dup_retries = 0
            for it in lst:
                parsed = _parse_api_video_item(it, uname)
                if parsed:
                    items_by_id[parsed["video_id"]] = parsed

            old_c = cursor
            if lst and lst[-1].get("createTime"):
                cursor = int(lst[-1]["createTime"]) * 1000
            if not cursor or cursor == old_c:
                cursor = old_c - 7 * 86_400_000
            if cursor < 1472706000000 or not data.get("hasMorePrevious"):
                break
        except Exception:
            break

    return list(items_by_id.values()) if ok_any else None


def api_scan_channel_full(acc: dict, stop=None) -> dict:
    """Quét toàn bộ chỉ số kênh 100% bằng HTTP Request (không mở trình duyệt):
    Login + Username + Quốc gia + Followers + Likes + Video + Tổng View + Views(30d)."""
    s_ck = _cookie_session(acc)
    out: dict = {
        "logged": None,
        "username": (acc.get("username") or "").lstrip("@").strip(),
        "country": extract_country_from_cookie(acc.get("cookie") or ""),
        "videos": None,
    }
    sec_uid = ""

    # 1. Check Login qua Cookie (nếu có)
    if s_ck:
        login = api_check_login(acc, session=s_ck)
        if login is not None:
            out["logged"] = login["logged"]
            if login.get("username"):
                out["username"] = login["username"]
            if login.get("country"):
                out["country"] = login["country"]
            if login.get("avatar_url"):
                out["avatar_url"] = login["avatar_url"]
            sec_uid = login.get("sec_uid") or ""
    else:
        out["logged"] = False

    if stop and stop():
        return out

    # 2. Lấy Followers / Likes / Posts / Avatar / secUid (hoạt động cả khi cookie hết hạn hoặc không có cookie)
    if out["username"]:
        info = _fetch_profile_info(acc, out["username"], session=s_ck if out["logged"] else None)
        if info:
            out["followers"] = info["followers"]
            out["likes"] = info["likes"]
            out["posts"] = info["posts"]
            if info.get("avatar_url"):
                out["avatar_url"] = info["avatar_url"]
            if not sec_uid:
                sec_uid = info.get("sec_uid") or ""
    if out.get("avatar_url"):
        avt_p = download_channel_avatar(
            acc, out["avatar_url"], username=out["username"], session=s_ck if out["logged"] else None
        )
        if avt_p:
            out["avt_path"] = avt_p

    if stop and stop():
        return out

    # 3. Lấy toàn bộ video (ưu tiên Studio 50/trang khi đã login, fallback public API khi không cookie)
    if out["logged"] is True and s_ck:
        vids = _studio_manage_videos(s_ck, out["username"], stop=stop)
        if vids is not None:
            out["videos"] = vids
    if out["videos"] is None and sec_uid:
        vids = api_list_channel_videos(
            acc,
            out["username"],
            sec_uid=sec_uid,
            stop=stop,
            session=s_ck if out["logged"] else None,
        )
        if vids is not None:
            out["videos"] = vids
    return out


def _studio_m10n_params(acc: dict) -> dict:
    qg = (acc.get("country") or extract_country_from_cookie(acc.get("cookie") or "") or "US").upper()
    if len(qg) != 2:
        qg = "US"
    return {
        "aid": "1988",
        "app_name": "tiktok_creator_center",
        "device_platform": "web_pc",
        "channel": "tiktok_web",
        "scene": "156",
        "tz_name": "UTC",
        "region": qg,
        "priority_region": qg,
        "locale": "en",
        "app_language": "en",
    }


def _parse_money_obj(obj) -> float:
    if not obj:
        return 0.0
    if isinstance(obj, (int, float)):
        return float(obj)
    if isinstance(obj, dict):
        if "money" in obj and isinstance(obj["money"], dict):
            obj = obj["money"]
        if obj.get("units") is not None or obj.get("nanos") is not None:
            try:
                return float(obj.get("units") or 0) + float(obj.get("nanos") or 0) / 1e9
            except Exception:
                pass
        raw = str(obj.get("formatted_no_symbol") or obj.get("formatted") or "").replace("$", "").replace(",", "").strip()
        try:
            return float(raw) if raw else 0.0
        except ValueError:
            return 0.0
    return 0.0


def _fetch_onboarding_detail(acc: dict, session: requests.Session | None = None) -> dict | None:
    """Gọi API chính chủ payout_onboarding/v2/onboarding_detail (~0.6s) trả KYC, VAT/Tax & PayPal liên kết."""
    s = session or _cookie_session(acc)
    if not s:
        return None
    try:
        r = s.get(
            "https://webcast.tiktok.com/webcast/api/money/payout_onboarding/v2/onboarding_detail",
            timeout=API_TIMEOUT,
        )
        if r.ok and r.text.strip().startswith("{"):
            body = r.json()
            if body.get("status_code") == 0 and isinstance(body.get("data"), dict):
                return body["data"]
    except Exception:
        pass
    return None


def api_check_monetization(acc: dict) -> dict | None:
    """11. Check tình trạng Bật Kiếm Tiền (API) — 100% thuần HTTP Request qua m10n_center/all_programs + reward_analytics."""
    s = _cookie_session(acc)
    if not s:
        return None
    params = _studio_m10n_params(acc)
    status = "Bình Thường"
    cs = "No"
    reapply = "No"
    earned = 0.0
    rpm = "—"
    got_any = False

    def _is_crp(p: dict) -> bool:
        if p.get("m10n_project") == 9:
            return True
        blob = f"{p.get('name', '')} {p.get('m10n_project', '')} {p.get('program_url', '')} {p.get('apply_url', '')}".lower()
        return any(k in blob for k in ("creator rewards", "creativity program", "creator fund", "creator_rewards", "creator-incentive", "crp"))

    crp_seen = False
    any_restricted = False
    try:
        r = s.get("https://www.tiktok.com/tiktok/v1/creator/m10n_center/all_programs", params=params, timeout=API_TIMEOUT)
        if r.ok and r.text.strip().startswith("{"):
            d = r.json()
            if d.get("status_code") == 0:
                got_any = True
                act = d.get("active_m10n_programs") or []
                elig = d.get("eligible_to_apply_m10n_programs") or []
                inelig = d.get("ineligible_to_apply_m10n_programs") or []
                for p in (*act, *elig, *inelig):
                    if (p.get("access_restriction_info") or {}).get("is_access_restricted"):
                        any_restricted = True
                for p in act:
                    if _is_crp(p):
                        crp_seen = True
                        restr = (p.get("access_restriction_info") or {}).get("is_access_restricted")
                        if restr:
                            status, cs = "Tắt KT (Hạn chế)", "No"
                        else:
                            status, cs = "Bật Kiếm Tiền", "Yes"
                        break
                if not crp_seen:
                    for p in elig:
                        if _is_crp(p):
                            crp_seen = True
                            restr = (p.get("access_restriction_info") or {}).get("is_access_restricted")
                            status, cs = ("Tắt KT (Hạn chế)", "No") if restr else ("Đủ ĐK BKT", "No")
                            break
                if not crp_seen:
                    for p in inelig:
                        if _is_crp(p):
                            crp_seen = True
                            restr = (p.get("access_restriction_info") or {}).get("is_access_restricted")
                            blob = json.dumps(p).lower()
                            if restr or any(k in blob for k in ("disqualified", "removed", "security", "violation", "suspend")):
                                status = "Tắt KT (Bảo mật)" if "security" in blob else "Tắt KT (Nguyên tắc)"
                            else:
                                status = "Chưa đủ ĐK BKT"
                            break
    except Exception:
        pass

    try:
        r2 = s.get("https://www.tiktok.com/tiktok/v1/creator/m10n_center/reward_analytics", params=params, timeout=API_TIMEOUT)
        if r2.ok and r2.text.strip().startswith("{"):
            d2 = r2.json()
            if d2.get("status_code") == 0:
                got_any = True
                earned = max(
                    _parse_money_obj(d2.get("sixty_d_income")),
                    _parse_money_obj(d2.get("thirty_d_income")),
                )
                for p in (d2.get("m10n_active_programs") or []):
                    if _is_crp(p):
                        crp_seen = True
                        restr = (p.get("access_restriction_info") or {}).get("is_access_restricted")
                        status, cs = ("Tắt KT (Hạn chế)", "No") if restr else ("Bật Kiếm Tiền", "Yes")
                        break
                if earned > 0 and cs == "No":
                    cs = "Yes"
                    status = "Bật Kiếm Tiền"
    except Exception:
        pass

    # Nếu kênh thuộc nước hỗ trợ Beta (US/GB/FR/DE/JP/KR/BR/MX), đã >=10k follow hoặc đã KYC
    # nhưng mục Creator Rewards (m10n_project=9) biến mất khỏi all_programs -> cảnh báo Tắt KT / Business!
    if got_any and not crp_seen and cs == "No":
        qg = params.get("region", "")
        crp_countries = {"US", "GB", "UK", "FR", "DE", "JP", "KR", "BR", "MX"}
        fol = int(acc.get("followers") or 0)
        if any_restricted:
            status = "Tắt KT (Hạn chế)"
        elif qg in crp_countries and (fol >= 10_000 or str(acc.get("kyc") or "") == "Yes"):
            status = "Tắt KT / Không có CRP"

    if not got_any:
        return None
    return {"status": status, "cs": cs, "reapply": reapply, "earned": round(earned, 2), "rpm": rpm}


def api_check_paypal(acc: dict) -> str | None:
    """21. Check tài khoản PayPal liên kết (API) — 100% thuần HTTP Request qua payout_onboarding/v2/onboarding_detail."""
    d = _fetch_onboarding_detail(acc)
    if d is None:
        return None
    ident = str(d.get("masked_instrument_identity") or "").strip()
    if ident:
        return ident
    if d.get("pi_bind_status") == 1 or d.get("default_pi_status") == 1:
        return "Đã liên kết"
    return "No"


def api_check_kyc(acc: dict) -> dict | None:
    """12. Check tình trạng KYC & VAT — 100% thuần HTTP Request qua payout_onboarding/v2/onboarding_detail."""
    d = _fetch_onboarding_detail(acc)
    if d is None:
        return None
    ks = d.get("kyc_status")
    fail = d.get("kyc_fail_reason")
    if ks == 1 or (d.get("confirmed") is True and not fail and ks not in (0, 2, 3)):
        kyc = "Yes"
    elif ks == 2:
        kyc = "Pending"
    else:
        kyc = "No"
    ts = d.get("user_tax_status")
    vat = "Yes" if ts == 1 else ("Pending" if ts == 2 else "No")
    return {"kyc": kyc, "vat": vat}


def api_scan_revenue(acc: dict) -> dict | None:
    """16. Quét Doanh Thu / Số Dư ($Earned / $Balance / RPM) — 100% thuần HTTP Request qua m10n_center/reward_analytics."""
    s = _cookie_session(acc)
    if not s:
        return None
    params = _studio_m10n_params(acc)
    try:
        r = s.get("https://www.tiktok.com/tiktok/v1/creator/m10n_center/reward_analytics", params=params, timeout=API_TIMEOUT)
        if not (r.ok and r.text.strip().startswith("{")):
            return None
        d = r.json()
        if d.get("status_code") != 0:
            return None
        inc_60 = _parse_money_obj(d.get("sixty_d_income"))
        inc_30 = _parse_money_obj(d.get("thirty_d_income"))
        inc_7 = _parse_money_obj(d.get("seven_d_income"))
        earned = max(inc_60, inc_30, inc_7)
        balance = inc_30
        # Cộng kiểm tra nếu có mục chi tiết theo chương trình
        for prog in (d.get("m10n_program_user_income") or []):
            for k in ("balance", "available_balance", "withdrawable_balance"):
                if prog.get(k) is not None:
                    balance = max(balance, _parse_money_obj(prog.get(k)))
            for k in ("total_income", "estimated_rewards", "total_rewards"):
                if prog.get(k) is not None:
                    earned = max(earned, _parse_money_obj(prog.get(k)))
        cs = "No"
        for p in (d.get("m10n_active_programs") or []):
            blob = f"{p.get('name', '')} {p.get('m10n_project', '')}".lower()
            if any(k in blob for k in ("creator rewards", "creativity program", "creator fund", "crp")):
                cs = "Yes"
                break
        if earned > 0:
            cs = "Yes"
        rpm = "—"
        for k, v in _walk_dict(d, {"rpm"}):
            try:
                if float(v) > 0:
                    rpm = f"${float(v):.2f}"
                    break
            except Exception:
                pass
        return {"earned": round(earned, 2), "balance": round(balance, 2), "rpm": rpm, "cs": cs}
    except Exception:
        return None

PAYPAL_ONBOARD_URL = "https://www.tiktok.com/reward-onboarding?wallet_type=MONTHLY_EARNING&click_entrance=monthly_earnings_page"
CREATOR_REWARDS_URL = "https://www.tiktok.com/tiktokstudio/monetization"
CREATOR_REWARDS_ALT = "https://www.tiktok.com/creator-center/creator-rewards"
WALLET_URL = "https://www.tiktok.com/coin"
FEEDBACK_URL = "https://www.tiktok.com/legal/report/feedback"
TRASH_URL = "https://www.tiktok.com/tiktokstudio/content?tab=trash"

APPEAL_TEMPLATES = {
    "Kháng cáo Nội dung Nguyên bản / Không vi phạm (Unoriginal content)": (
        "Dear TikTok Review Team, I believe this video complies with all Creator Rewards Program policies. "
        "All footage and audio were personally edited and transformed with original commentary and creative value. "
        "Please re-evaluate this video and restore its eligibility. Thank you!"
    ),
    "Kháng cáo Vi phạm Tiêu chuẩn Cộng đồng (Community Guidelines)": (
        "Dear TikTok Support Team, I believe my content was mistakenly flagged under Community Guidelines. "
        "The video is strictly for educational/entertainment purposes and does not violate any safety rules. "
        "Please review and reinstate the video. Thank you for your time!"
    ),
    "Kháng cáo Khôi phục Chương trình Kiếm tiền Beta (Creator Rewards Appeal)": (
        "Dear TikTok Team, I am submitting this appeal regarding my Creator Rewards Program status. "
        "My channel strictly follows all community guidelines and produces high-quality, original content. "
        "Please reconsider and reinstate my account into the Creator Rewards Program. Thank you!"
    ),
    "Kháng cáo Video bị bóp tương tác / 0 View bất thường": (
        "Dear TikTok Support Team, my recent original videos have been stuck at 0 views despite following "
        "all TikTok Community Guidelines and originality standards. Please inspect my account status and "
        "ensure normal distribution on the For You feed. Thank you!"
    ),
}

COUNTRY_NAME_MAP = {
    "united states": "US", "south korea": "KR", "korea": "KR", "united kingdom": "UK",
    "france": "FR", "germany": "DE", "japan": "JP", "vietnam": "VN", "brazil": "BR",
    "mexico": "MX", "canada": "CA", "australia": "AU", "spain": "ES", "italy": "IT",
    "indonesia": "ID", "thailand": "TH", "philippines": "PH", "malaysia": "MY", "singapore": "SG",
    "taiwan": "TW", "hong kong": "HK", "india": "IN", "russia": "RU", "turkey": "TR",
}


def _fetch_json(page, url: str) -> dict:
    """Thực thi fetch() ngay trong ngữ cảnh trình duyệt đã đăng nhập để có đủ cookie/header."""
    try:
        return page.evaluate(
            """async (u) => {
                try {
                    const r = await fetch(u, { credentials: 'include' });
                    return await r.json();
                } catch (e) { return { _err: String(e) }; }
            }""",
            url,
        ) or {}
    except Exception:
        return {}


def _extract_money(text: str) -> float:
    m = re.search(r"\$\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", text or "")
    if not m:
        return 0.0
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return 0.0


def _extract_labeled_money(text: str, labels: tuple[str, ...]) -> float | None:
    """Tìm số tiền $ nằm ngay sau nhãn cụ thể (tránh nhầm RPM / Min Pay thành Earned hoặc Balance)."""
    for lbl in labels:
        m = re.search(rf"(?:{lbl})[^\$\n]{{0,40}}\n?\s*\$\s*([0-9][0-9,]*(?:\.[0-9]{{1,2}})?)", text or "", re.I)
        if m:
            try:
                return float(m.group(1).replace(",", ""))
            except ValueError:
                pass
    return None


def _goto_collect_xhr(page, url: str, url_keywords: tuple[str, ...], wait_ms: int = 3500) -> tuple[str, list[dict]]:
    """Mở URL và đồng thời bắt toàn bộ response JSON XHR chứa từ khóa liên quan."""
    payloads: list[dict] = []

    def _on_resp(resp):
        try:
            if resp.status != 200:
                return
            u = resp.url.lower()
            if any(k in u for k in url_keywords):
                ct = (resp.headers or {}).get("content-type", "")
                if "json" in ct or "text/plain" in ct:
                    data = resp.json()
                    if isinstance(data, dict):
                        payloads.append(data)
        except Exception:
            pass

    page.on("response", _on_resp)
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        deadline = time.time() + wait_ms / 1000.0
        min_wait = time.time() + 0.65
        while time.time() < deadline:
            if payloads and time.time() >= min_wait:
                # Đã bắt được XHR JSON -> chờ thêm 250ms gom nốt response rồi thoát ngay
                page.wait_for_timeout(250)
                break
            page.wait_for_timeout(150)
    finally:
        try:
            page.remove_listener("response", _on_resp)
        except Exception:
            pass
    body = ""
    try:
        body = page.locator("body").inner_text(timeout=5000)
    except Exception:
        pass
    return body, payloads


def _walk_dict(obj, key_names: set[str]):
    """Tìm tất cả giá trị khớp tên khóa trong cây JSON lồng nhau."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in key_names and v not in (None, ""):
                yield k.lower(), v
            yield from _walk_dict(v, key_names)
    elif isinstance(obj, list):
        for it in obj:
            yield from _walk_dict(it, key_names)


# --------------------------------------------------------------- Auto Login
def auto_login_tiktok(
    ses: TikTokSession,
    acc: dict,
    log: Callable[[str], None],
    stop: Callable[[], bool] | None = None,
) -> dict:
    """Đăng nhập tự động TikTok:
      1. Nạp cookie nếu có -> kiểm tra đã login chưa (~5s)
      2. Nếu chưa login -> điền email/username + password trên trang đăng nhập
      3. Nếu hỏi 2FA -> tự tính TOTP và điền
      4. Nếu hỏi OTP Hotmail -> tự đọc OTP qua DongVan/IMAP (nếu có token) hoặc mở sẵn tab Outlook để người dùng nhập
      5. Sau khi đăng nhập xong -> trích xuất cookie mới + quốc gia + username trả về.
    """
    p = ses.page
    if acc.get("cookie"):
        n = ses.import_cookies(acc["cookie"])
        log(f"  → Đã nạp {n} cookie, mở trang cài đặt kiểm tra phiên (~5s)...")
        try:
            p.goto("https://www.tiktok.com/setting", wait_until="domcontentloaded", timeout=45000)
            p.wait_for_timeout(2500)
        except Exception:
            pass
        if "/login" not in p.url:
            info = _fetch_json(p, "https://www.tiktok.com/passport/web/account/info/")
            d = info.get("data") or {}
            uname = str(d.get("username") or "").lstrip("@")
            if uname or "/setting" in p.url:
                if not uname:
                    ok, uname = ses.check_login()
                else:
                    ok = True
                if ok:
                    fresh_ck = ses.export_cookies() or acc["cookie"]
                    qg = check_account_country(ses, {**acc, "cookie": fresh_ck})
                    return {"ok": True, "username": uname or acc.get("username", ""), "cookie": fresh_ck, "country": qg}

    login_id = (acc.get("email") or acc.get("username") or "").strip()
    pwd = (acc.get("password") or "").strip()
    if not login_id or not pwd:
        return {"ok": False, "error": "Chưa có Cookie hợp lệ và thiếu Email/Password để đăng nhập tự động"}

    log(f"  → Khởi tạo phiên tự nhiên trên TikTok trước khi đăng nhập ({login_id})...")
    # Giữ lại cookie thiết bị/tin cậy (ttwid, msToken, s_v_web_id), chỉ dọn cookie phiên đăng nhập chết
    try:
        cur_cks = p.context.cookies(["https://www.tiktok.com"])
        dead_auth = {"sessionid", "sessionid_ss", "sid_tt", "sid_guard", "uid_tt", "uid_tt_ss", "store-idc", "store-country-code"}
        kept = [c for c in cur_cks if (c.get("name") or "").lower() not in dead_auth]
        if len(kept) != len(cur_cks):
            p.context.clear_cookies()
            if kept:
                p.context.add_cookies(kept)
    except Exception:
        pass

    # Bước warm-up trang chủ để TikTok cấp ttwid & msToken hợp lệ (tránh nhảy thẳng /login bị báo "truy cập quá thường xuyên")
    try:
        p.goto("https://www.tiktok.com/", wait_until="domcontentloaded", timeout=35000)
        p.wait_for_timeout(random.randint(1200, 1800))
    except Exception:
        pass

    log(f"  → Mở trang đăng nhập TikTok ({login_id})...")
    p.goto("https://www.tiktok.com/login/phone-or-email/email", wait_until="domcontentloaded", timeout=45000)
    p.wait_for_timeout(random.randint(1200, 1600))

    # Nếu chuyển thẳng vào trang chủ tức là profile đã đăng nhập sẵn
    if "/login" not in p.url:
        ok, uname = ses.check_login()
        if ok:
            fresh_ck = ses.export_cookies()
            return {"ok": True, "username": uname or acc.get("username", ""), "cookie": fresh_ck,
                    "country": extract_country_from_cookie(fresh_ck)}

    # Nếu đang ở trang chọn phương thức đăng nhập -> bấm sang tab Email/Username
    for txt in ("Use phone / email / username", "Sử dụng số điện thoại / email / tên người dùng",
                "Log in with email or username", "Đăng nhập bằng email hoặc TikTok ID"):
        try:
            el = p.get_by_text(txt, exact=False).first
            if el.count() and el.is_visible(timeout=1000):
                el.click()
                p.wait_for_timeout(random.randint(1000, 1600))
        except Exception:
            pass

    def _human_type(inp, value: str) -> None:
        inp.click(timeout=8000)
        p.wait_for_timeout(random.randint(180, 360))
        try:
            inp.fill("")
        except Exception:
            pass
        for ch in value:
            inp.type(ch, delay=random.randint(55, 135))
        p.wait_for_timeout(random.randint(350, 700))

    try:
        u_inp = p.locator('input[name="username"], input[placeholder*="Email" i], input[type="text"]').first
        _human_type(u_inp, login_id)
        p.wait_for_timeout(random.randint(450, 900))
        p_inp = p.locator('input[type="password"]').first
        _human_type(p_inp, pwd)
        p.wait_for_timeout(random.randint(750, 1400))
        btn = p.locator('button[type="submit"], button[data-e2e="login-button"]').first
        btn.click(timeout=5000)
        log("  → Đã gõ Email/Password theo nhịp người thật và bấm Đăng nhập...")
    except Exception as e:
        log(f"  ⚠ Không tự điền được form login: {e}")

    # Nếu có mail Hotmail/Outlook -> mở sẵn tab Hotmail bên cạnh (và tự điền mail nếu có passmail)
    hotmail_tab = None
    if acc.get("email") and any(d in acc["email"].lower() for d in ("hotmail", "outlook", "live.")):
        try:
            hotmail_tab = p.context.new_page()
            hotmail_tab.goto("https://outlook.live.com/mail/0/", wait_until="domcontentloaded", timeout=30000)
            p.bring_to_front()
            log("  → Đã mở sẵn tab Hotmail bên cạnh phòng trường hợp cần OTP")
        except Exception:
            pass

    # Đợi đăng nhập (tự động xử lý 2FA TOTP / OTP Hotmail OAuth2 / Mail.tm, phát hiện lỗi "quá thường xuyên")
    otp_attempts = 0
    totp_tried = False
    rate_limit_retries = 0
    rate_limit_logged = False
    deadline = time.time() + 120
    while time.time() < deadline:
        if stop and stop():
            return {"ok": False, "error": "Đã dừng theo yêu cầu"}
        p.wait_for_timeout(1500)
        if stop and stop():
            return {"ok": False, "error": "Đã dừng theo yêu cầu"}
        url = p.url
        if "/login" not in url and "tiktok.com" in url:
            break
        # Phát hiện cảnh báo rate-limit "Bạn truy cập dịch vụ của chúng tôi quá thường xuyên"
        try:
            err_txt = (p.locator("body").inner_text(timeout=1500) or "").lower()
            if any(k in err_txt for k in ("quá thường xuyên", "too frequently", "maximum number of attempts")):
                if rate_limit_retries == 0:
                    rate_limit_retries = 1
                    log("  ⚠ TikTok báo 'truy cập quá thường xuyên' — tự chờ 15s rồi thử lại 1 lần (nên gắn Proxy riêng cho từng kênh)...")
                    p.wait_for_timeout(15000)
                    if "/login" in p.url:
                        try:
                            p.locator('button[type="submit"], button[data-e2e="login-button"]').first.click(timeout=3000)
                        except Exception:
                            pass
                    continue
                if not rate_limit_logged:
                    rate_limit_logged = True
                    log("  ⚠ IP hiện tại đang bị TikTok giới hạn đăng nhập tạm thời — hãy đổi Proxy/IP khác, đăng nhập bằng mã QR trên trình duyệt hoặc đợi 15-30 phút.")
        except Exception:
            pass
        code_inp = p.locator('input[placeholder*="digit" i], input[placeholder*="code" i], input[placeholder*="mã" i], input[maxlength="6"]')
        if code_inp.count() and code_inp.first.is_visible():
            if acc.get("totp_secret") and not totp_tried:
                try:
                    code, _ = generate_totp(acc["totp_secret"])
                    code_inp.first.fill(code)
                    totp_tried = True
                    log(f"  → Đã tự điền mã 2FA: {code}")
                    try:
                        p.locator('button[type="submit"]').first.click(timeout=2000)
                    except Exception:
                        pass
                except Exception:
                    pass
            elif ((acc.get("refresh_token") and acc.get("client_id")) or (acc.get("email") and acc.get("passmail"))) and otp_attempts < 3:
                otp_attempts += 1
                res = fetch_mailbox(
                    acc.get("email", ""), acc.get("passmail", ""),
                    acc.get("refresh_token", ""), acc.get("client_id", ""), "get_code_mail",
                )
                if res.get("ok") and res.get("code"):
                    try:
                        code_inp.first.fill(res["code"])
                        log(f"  → Đã tự lấy & điền mã OTP Email: {res['code']}")
                        p.locator('button[type="submit"]').first.click(timeout=2000)
                        otp_attempts = 99
                    except Exception:
                        pass

    if hotmail_tab:
        try:
            hotmail_tab.close()
        except Exception:
            pass

    ok, uname = ses.check_login()
    if not ok:
        return {"ok": False, "error": "Chưa hoàn tất đăng nhập (cần xác minh Captcha/OTP thủ công)"}

    fresh_ck = ses.export_cookies()
    qg = check_account_country(ses, {**acc, "cookie": fresh_ck})
    return {"ok": True, "username": uname or acc.get("username", ""), "cookie": fresh_ck, "country": qg}


# --------------------------------------------------------------- Hotmail Login
def auto_login_hotmail(ses: TikTokSession, acc: dict, log: Callable[[str], None]) -> bool:
    """Đăng nhập Hotmail/Outlook và lưu session ngay trong profile trình duyệt."""
    mail = (acc.get("email") or "").strip()
    pwd = (acc.get("passmail") or "").strip()
    if not mail:
        raise RuntimeError("Tài khoản chưa có Email Hotmail/Outlook")
    p = ses.page
    log(f"  → Mở trang đăng nhập Hotmail ({mail})...")
    p.goto("https://login.live.com/", wait_until="domcontentloaded", timeout=60000)
    p.wait_for_timeout(2000)
    try:
        inp = p.locator('input[type="email"], input[name="loginfmt"]').first
        if inp.is_visible(timeout=6000):
            inp.fill(mail)
            p.locator('input[type="submit"], button[type="submit"], #idSIButton9').first.click()
            p.wait_for_timeout(2500)
    except Exception:
        pass
    if pwd:
        try:
            pinp = p.locator('input[type="password"], input[name="passwd"]').first
            if pinp.is_visible(timeout=8000):
                pinp.fill(pwd)
                p.locator('input[type="submit"], button[type="submit"], #idSIButton9').first.click()
                p.wait_for_timeout(3000)
        except Exception:
            pass
    # Bấm "Yes" ở màn hình Stay signed in để lưu session
    for sel in ('#acceptButton', '#idSIButton9', 'button:has-text("Yes")', 'button:has-text("Có")'):
        try:
            btn = p.locator(sel).first
            if btn.is_visible(timeout=2000):
                btn.click()
                p.wait_for_timeout(2000)
                break
        except Exception:
            pass
    log("  → Đã hoàn tất bước đăng nhập Hotmail (session đã lưu trong profile)")
    return True


# --------------------------------------------------------------- Country / QG
def check_account_country(ses: TikTokSession, acc: dict) -> str:
    """Check quốc gia tài khoản TikTok theo thứ tự chính xác nhất:
      1. Cookie store-country-code
      2. TikTok /passport/web/account/info/ API
      3. Trang tiktok.com/setting (mục Account region)
      4. Fallback: ipinfo.io theo IP proxy
    """
    p = ses.page
    ck_code = extract_country_from_cookie(acc.get("cookie") or "")
    if ck_code:
        return ck_code

    # Kiểm tra trực tiếp từ cookie trong trình duyệt & passport API
    try:
        if "tiktok.com" not in p.url:
            p.goto("https://www.tiktok.com/setting", wait_until="domcontentloaded", timeout=45000)
            p.wait_for_timeout(2500)
        live_ck = ses.export_cookies()
        ck_code = extract_country_from_cookie(live_ck)
        if ck_code:
            return ck_code
        info = _fetch_json(p, "https://www.tiktok.com/passport/web/account/info/")
        d = info.get("data") or {}
        for k in ("region", "country", "country_code", "store_region"):
            v = str(d.get(k) or "").strip().upper()
            if len(v) == 2:
                return v
        # Đọc dòng Account region trên trang /setting
        if "/setting" not in p.url:
            p.goto("https://www.tiktok.com/setting", wait_until="domcontentloaded", timeout=45000)
            p.wait_for_timeout(2500)
        body = p.locator("body").inner_text(timeout=5000)
        m = re.search(r"(?:Account region|Khu vực tài khoản)[^\n]*\n+([^\n]{2,40})", body, re.I)
        if m:
            raw = m.group(1).strip().lower()
            for name, code in COUNTRY_NAME_MAP.items():
                if name in raw:
                    return code
            if len(raw) == 2:
                return raw.upper()
    except Exception:
        pass
    return ses.get_country()


# ------------------------------------------------ Monetization / BKT / KYC / Revenue
def check_monetization_status(ses: TikTokSession) -> dict:
    """Kiểm tra tình trạng Bật Kiếm Tiền (Creator Rewards Program / Quỹ Beta) kết hợp bắt XHR JSON."""
    p = ses.page
    body, xhrs = _goto_collect_xhr(p, CREATOR_REWARDS_URL, ("monetization", "creator_fund", "reward", "crp"), 3500)
    if "/login" in p.url:
        raise NotLoggedIn("Chưa đăng nhập TikTok")
    low = body.lower()

    status = "Bình Thường"
    cs = "No"
    reapply = "No"
    earned = 0.0
    rpm = "—"

    # Ưu tiên dữ liệu JSON từ XHR nếu bắt được
    for payload in xhrs:
        for k, v in _walk_dict(payload, {"estimated_rewards", "total_rewards", "rpm", "reapply_date"}):
            try:
                if k in ("estimated_rewards", "total_rewards"):
                    earned = max(earned, float(v))
                elif k == "rpm" and float(v) > 0:
                    rpm = f"${float(v):.2f}"
                elif k == "reapply_date" and v:
                    reapply = str(v)
            except Exception:
                pass

    if any(k in low for k in ("disqualified", "removed from", "bị loại", "tắt kiếm tiền")):
        if any(k in low for k in ("security", "bảo mật")):
            status = "Tắt KT (Bảo mật)"
        else:
            status = "Tắt KT (Nguyên tắc)"
        cs = "No"
        m = re.search(r"reapply[^\d]{0,20}(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\w+\s+\d{1,2},?\s+\d{4})", body, re.I)
        if m and reapply == "No":
            reapply = m.group(1)
    elif any(k in low for k in ("application under review", "under review", "đang xem xét", "đợi duyệt")):
        status = "Đợi duyệt"
        cs = "Pending"
    elif any(k in low for k in ("estimated rewards", "qualified views", "rpm", "phần thưởng ước tính", "lượt xem đủ điều kiện")):
        status = "Bật Kiếm Tiền"
        cs = "Yes"
    elif any(k in low for k in ("apply", "đăng ký tham gia", "join now")):
        status = "Bình Thường"
        cs = "No"

    if cs == "Yes" and earned == 0.0:
        lbl_val = _extract_labeled_money(body, ("Estimated rewards", "Phần thưởng ước tính", "Total rewards", "Tổng phần thưởng"))
        earned = lbl_val if lbl_val is not None else _extract_money(body)
    if rpm == "—":
        m_rpm = re.search(r"RPM[^\$\d]{0,18}(\$\s*[0-9]+(?:\.[0-9]{1,2})?)", body, re.I)
        if m_rpm:
            rpm = m_rpm.group(1).replace(" ", "")

    return {"status": status, "cs": cs, "reapply": reapply, "earned": earned, "rpm": rpm}


def apply_monetization(ses: TikTokSession, followers: int = 0, views_30d: int = 0) -> dict:
    """Gửi đơn đăng ký bật kiếm tiền Creator Rewards Program."""
    p = ses.page
    p.goto(CREATOR_REWARDS_URL, wait_until="domcontentloaded", timeout=60000)
    p.wait_for_timeout(3500)
    if "/login" in p.url:
        raise NotLoggedIn("Chưa đăng nhập TikTok")

    body = p.locator("body").inner_text(timeout=5000)
    low = body.lower()
    if any(k in low for k in ("estimated rewards", "qualified views", "phần thưởng ước tính")):
        return {"ok": True, "eligible": True, "status": "Bật Kiếm Tiền", "message": "Tài khoản đã Bật Kiếm Tiền sẵn"}

    # Tìm nút Apply / Đăng ký đang enabled
    for txt in ("Apply", "Join now", "Đăng ký", "Tham gia ngay"):
        try:
            btn = p.get_by_role("button", name=re.compile(txt, re.I)).first
            if btn.count() and btn.is_visible(timeout=1500) and btn.is_enabled():
                btn.click()
                p.wait_for_timeout(2500)
                # Tick đồng ý điều khoản nếu có
                for cb in p.locator('input[type="checkbox"]').all()[:3]:
                    try:
                        if not cb.is_checked():
                            cb.check(timeout=1000)
                    except Exception:
                        pass
                for ctxt in ("Confirm", "Submit", "Agree", "Xác nhận", "Gửi"):
                    try:
                        b2 = p.get_by_role("button", name=re.compile(ctxt, re.I)).first
                        if b2.count() and b2.is_visible(timeout=1200) and b2.is_enabled():
                            b2.click()
                            p.wait_for_timeout(2500)
                    except Exception:
                        pass
                return {"ok": True, "eligible": True, "status": "Đợi duyệt",
                        "message": "Đã gửi đơn đăng ký Bật Kiếm Tiền thành công (Đợi duyệt)"}
        except Exception:
            pass

    return {"ok": False, "eligible": False, "status": "Bình Thường",
            "message": "Tài khoản của bạn chưa đủ điều kiện BKT (cần >=10,000 Follow & >=100,000 Views 30 ngày)"}


def check_kyc_status(ses: TikTokSession) -> dict:
    """Kiểm tra tình trạng KYC (Xác minh danh tính) & VAT trên Wallet Onboarding + Creator Rewards (bắt XHR + DOM)."""
    p = ses.page
    body, xhrs = _goto_collect_xhr(p, PAYPAL_ONBOARD_URL, ("kyc", "verify", "wallet", "onboard", "tax", "payout"), 3500)
    if "/login" in p.url:
        raise NotLoggedIn("Chưa đăng nhập TikTok")

    kyc = "No"
    vat = "No"

    # 1. Đọc trực tiếp từ XHR JSON
    for payload in xhrs:
        for k, v in _walk_dict(payload, {"kyc_status", "identity_status", "verify_status", "tax_status", "vat_status", "is_verified"}):
            sv = str(v).lower()
            if k in ("kyc_status", "identity_status", "verify_status", "is_verified"):
                if sv in ("true", "verified", "approved", "passed", "completed", "2"):
                    kyc = "Yes"
                elif sv in ("pending", "under_review", "reviewing", "1") and kyc == "No":
                    kyc = "Pending"
            elif k in ("tax_status", "vat_status"):
                if sv in ("true", "verified", "submitted", "approved", "completed"):
                    vat = "Yes"

    # 2. Kiểm tra text chính xác (không bắt nhầm từ 'verified' không liên quan)
    low = body.lower()
    if kyc == "No":
        if any(k in low for k in ("identity verified", "id verified", "verification complete",
                                  "đã xác minh danh tính", "xác minh thành công")):
            if not any(neg in low for neg in ("not verified", "unverified", "chưa xác minh", "verify your identity")):
                kyc = "Yes"
        elif any(k in low for k in ("identity under review", "verification under review", "pending verification", "đang xác minh danh tính")):
            kyc = "Pending"

    if vat == "No" and any(k in low for k in ("tax info submitted", "tax information verified", "w-9 submitted", "w-8ben", "tax verified", "đã gửi thông tin thuế")):
        vat = "Yes"

    # 3. Nếu chưa rõ trên trang Onboarding -> kiểm tra thêm trên trang Monetization
    if kyc == "No":
        try:
            body2, xhrs2 = _goto_collect_xhr(p, CREATOR_REWARDS_URL, ("kyc", "verify", "monetization", "tax"), 2500)
            low2 = body2.lower()
            for payload in xhrs2:
                for _k, v in _walk_dict(payload, {"kyc_status", "identity_status", "verify_status"}):
                    if str(v).lower() in ("verified", "approved", "passed", "completed", "2"):
                        kyc = "Yes"
            if kyc == "No" and any(k in low2 for k in ("identity verified", "đã xác minh danh tính")):
                kyc = "Yes"
            if vat == "No" and any(k in low2 for k in ("tax info submitted", "w-9", "w-8ben", "tax verified")):
                vat = "Yes"
        except Exception:
            pass

    return {"kyc": kyc, "vat": vat}


def scan_revenue_balance(ses: TikTokSession) -> dict:
    """Quét Doanh Thu ($Earned), Số Dư Ví ($Balance), và RPM (ưu tiên bắt XHR JSON + regex theo nhãn)."""
    p = ses.page
    body, xhrs = _goto_collect_xhr(p, CREATOR_REWARDS_URL, ("monetization", "creator_fund", "reward", "overview", "crp"), 3500)
    if "/login" in p.url:
        raise NotLoggedIn("Chưa đăng nhập TikTok")

    earned = 0.0
    rpm = "—"
    for payload in xhrs:
        for k, v in _walk_dict(payload, {"estimated_rewards", "total_rewards", "rpm"}):
            try:
                if k in ("estimated_rewards", "total_rewards"):
                    earned = max(earned, float(v))
                elif k == "rpm" and float(v) > 0:
                    rpm = f"${float(v):.2f}"
            except Exception:
                pass

    if earned == 0.0:
        lbl_e = _extract_labeled_money(body, ("Estimated rewards", "Phần thưởng ước tính", "Total rewards", "Tổng phần thưởng", "Earned"))
        earned = lbl_e if lbl_e is not None else 0.0
    if rpm == "—":
        m_rpm = re.search(r"RPM[^\$\d]{0,18}(\$\s*[0-9]+(?:\.[0-9]{1,2})?)", body, re.I)
        if m_rpm:
            rpm = m_rpm.group(1).replace(" ", "")
    cs = "Yes" if (earned > 0 or any(k in body.lower() for k in ("estimated rewards", "qualified views", "phần thưởng ước tính"))) else "No"

    # Kiểm tra Balance trong trang Balance / Wallet
    balance = 0.0
    for bal_url in ("https://www.tiktok.com/tiktokstudio/monetization/balance", PAYPAL_ONBOARD_URL):
        try:
            btxt, bxhrs = _goto_collect_xhr(p, bal_url, ("balance", "wallet", "payout", "earning"), 2500)
            for payload in bxhrs:
                for _k, v in _walk_dict(payload, {"available_balance", "withdrawable_balance", "balance"}):
                    try:
                        balance = max(balance, float(v))
                    except Exception:
                        pass
            if balance == 0.0:
                lbl_b = _extract_labeled_money(btxt, ("Available balance", "Total balance", "Balance", "Số dư khả dụng", "Số dư"))
                if lbl_b is not None:
                    balance = lbl_b
            if balance > 0:
                break
        except Exception:
            pass
    return {"earned": earned, "balance": balance, "rpm": rpm, "cs": cs}


def opt_out_creator_rewards(ses: TikTokSession) -> tuple[bool, str]:
    """Rút khỏi Quỹ Kiếm Tiền (Opt-out Creator Rewards Program)."""
    p = ses.page
    p.goto(CREATOR_REWARDS_URL, wait_until="domcontentloaded", timeout=60000)
    p.wait_for_timeout(3000)
    if "/login" in p.url:
        raise NotLoggedIn("Chưa đăng nhập TikTok")
    for txt in ("Opt out", "Leave program", "Rời khỏi chương trình", "Rút khỏi"):
        try:
            el = p.get_by_text(re.compile(txt, re.I)).first
            if el.count() and el.is_visible(timeout=2000):
                el.click()
                p.wait_for_timeout(1500)
                for c in ("Confirm", "Opt out", "Xác nhận"):
                    try:
                        b = p.get_by_role("button", name=re.compile(c, re.I)).last
                        if b.is_visible(timeout=1500):
                            b.click()
                            p.wait_for_timeout(2000)
                            return True, "Đã gửi yêu cầu rút khỏi Quỹ Kiếm Tiền (Opt-out)"
                    except Exception:
                        pass
        except Exception:
            pass
    return False, "Không tìm thấy nút Opt-out (tài khoản có thể chưa tham gia Creator Rewards)"


def set_payout_threshold(ses: TikTokSession, amount: float) -> tuple[bool, str]:
    """Cài đặt Min Pay rút tiền (Payout Threshold) — hỗ trợ cả chọn mức có sẵn ($10/$50/$100) lẫn nhập số."""
    p = ses.page
    p.goto(PAYPAL_ONBOARD_URL, wait_until="domcontentloaded", timeout=60000)
    p.wait_for_timeout(3000)
    if "/login" in p.url:
        raise NotLoggedIn("Chưa đăng nhập TikTok")
    amt_str = str(int(amount))
    for sel in ('button:has-text("Threshold")', 'button:has-text("Payout")', 'button:has-text("Edit")',
                'button:has-text("Min")', 'button:has-text("Chỉnh sửa")', 'button:has-text("Hạn mức")'):
        try:
            b = p.locator(sel).first
            if b.count() and b.is_visible(timeout=1500):
                b.click()
                p.wait_for_timeout(1200)
                # Thử chọn nút mức tiền có sẵn ($10, $50, $100...)
                preset = p.get_by_text(re.compile(rf"^\$\s*{amt_str}(?:\.00)?$")).first
                if preset.count() and preset.is_visible(timeout=1000):
                    preset.click()
                    p.wait_for_timeout(500)
                    p.get_by_role("button", name=re.compile("Save|Confirm|Lưu|Xác nhận", re.I)).last.click(timeout=2000)
                    p.wait_for_timeout(1500)
                    return True, f"Đã chọn mức Min Pay = ${amt_str}"
                # Hoặc nhập trực tiếp vào ô input
                inp = p.locator('input[type="number"], input[type="text"]').first
                if inp.count() and inp.is_visible(timeout=1500):
                    inp.fill(amt_str)
                    p.get_by_role("button", name=re.compile("Save|Confirm|Lưu|Xác nhận", re.I)).last.click(timeout=2000)
                    p.wait_for_timeout(1500)
                    return True, f"Đã đặt Min Pay = ${amt_str}"
        except Exception:
            pass
    return False, f"Đã mở trang Payout setup — chưa thấy nút Min Pay tự động (hãy chọn mức ${amt_str} trên trình duyệt)"


# --------------------------------------------------------------- PayPal
def open_paypal_link(ses: TikTokSession) -> None:
    """Mở thẳng trang Payout Setup bypass OTP email điện thoại."""
    ses.page.goto(PAYPAL_ONBOARD_URL, wait_until="domcontentloaded", timeout=60000)
    ses.page.wait_for_timeout(2500)
    if "/login" in ses.page.url:
        raise NotLoggedIn("Chưa đăng nhập TikTok — hãy Đăng nhập tự động trước khi liên kết PayPal")


def check_paypal_linked(ses: TikTokSession, own_email: str = "") -> str:
    """Kiểm tra tài khoản đã liên kết PayPal nào chưa (ưu tiên bắt XHR Wallet JSON + DOM)."""
    p = ses.page
    body, xhrs = _goto_collect_xhr(p, PAYPAL_ONBOARD_URL, ("payout", "wallet", "payment", "paypal", "onboard"), 3500)
    if "/login" in p.url:
        raise NotLoggedIn("Chưa đăng nhập TikTok")
    own = (own_email or "").strip().lower()

    # 1. Đọc từ XHR payout_methods JSON
    for payload in xhrs:
        blob = json.dumps(payload)
        for m in re.finditer(r"([A-Za-z0-9._*+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", blob):
            email_found = m.group(1)
            if email_found.lower() != own or "paypal" in blob.lower():
                return email_found
        for _k, v in _walk_dict(payload, {"paypal_email", "payout_account", "account_display"}):
            sv = str(v).strip()
            if sv and "@" in sv:
                return sv

    # 2. Đọc từ DOM (ưu tiên email xuất hiện gần chữ PayPal hoặc dạng che dấu ***)
    m_near = re.search(r"PayPal[^\n@]{0,60}([A-Za-z0-9._*+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", body, re.I)
    if m_near:
        return m_near.group(1)
    for m in re.finditer(r"([A-Za-z0-9._*+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", body):
        cand = m.group(1)
        if "*" in cand or cand.lower() != own:
            return cand
    if "paypal" in body.lower() and not re.search(r"\badd\b|\bthêm\b", body.lower()):
        return "PayPal Linked"
    return "No"


# --------------------------------------------------------------- Auto Appeal
def submit_appeal(ses: TikTokSession, target_id: str, reason: str, message: str, acc: dict | None = None) -> tuple[bool, str]:
    """Gửi đơn kháng cáo Kênh / Video:
      1. Nếu target_id là Video ID số -> thử bấm nút Kháng cáo (Appeal) trực tiếp trong TikTok Studio trước.
      2. Nếu không có nút Studio hoặc kháng cáo Kênh -> gửi qua form TikTok Report Feedback (điền đủ Topic, Email, Username, Nội dung).
    """
    p = ses.page
    acc = acc or {}

    # Bước 1: Thử kháng cáo trực tiếp trên TikTok Studio nếu là Video ID số
    if target_id.isdigit():
        try:
            row = ses._row_for(target_id)
            appeal_btn = row.get_by_role("button", name=re.compile(r"Appeal|Kháng cáo|Submit appeal", re.I)).first
            if appeal_btn.count() and appeal_btn.is_visible(timeout=1500):
                appeal_btn.click()
                p.wait_for_timeout(1500)
                dlg = p.locator('[role="dialog"], .TUXModal').last
                ta = dlg.locator("textarea").first
                if ta.count() and ta.is_visible(timeout=2000):
                    ta.fill(message)
                sub = dlg.get_by_role("button", name=re.compile(r"Submit|Send|Gửi|Xác nhận", re.I)).last
                if sub.count() and sub.is_enabled():
                    sub.click()
                    p.wait_for_timeout(2500)
                    return True, f"Đã gửi kháng cáo trực tiếp trong TikTok Studio cho video {target_id}"
        except Exception:
            pass

    # Bước 2: Gửi qua trang TikTok Legal Report Feedback
    p.goto(FEEDBACK_URL, wait_until="domcontentloaded", timeout=60000)
    p.wait_for_timeout(3000)
    try:
        # Chọn Topic dropdown nếu trang yêu cầu
        for dd_sel in ('[role="combobox"]', 'select', 'button:has-text("Select")', 'div:has-text("Select an option")'):
            try:
                dd = p.locator(dd_sel).first
                if dd.count() and dd.is_visible(timeout=1000):
                    if dd.evaluate("e => e.tagName === 'SELECT'"):
                        opts = dd.locator("option").all()
                        if len(opts) > 1:
                            dd.select_option(index=1)
                    else:
                        dd.click()
                        p.wait_for_timeout(500)
                        opt = p.locator('[role="option"], li').filter(
                            has_text=re.compile(r"Creator|Account|Ban|Suspend|General|Report", re.I)
                        ).first
                        if opt.count() and opt.is_visible(timeout=1000):
                            opt.click()
                        else:
                            first_opt = p.locator('[role="option"]').first
                            if first_opt.count() and first_opt.is_visible(timeout=800):
                                first_opt.click()
                    p.wait_for_timeout(600)
                    break
            except Exception:
                pass

        # Điền Email liên hệ (bắt buộc trên form Feedback)
        email_addr = (acc.get("email") or "").strip()
        if email_addr:
            em_inp = p.locator('input[type="email"], input[name*="email" i], input[placeholder*="email" i]').first
            if em_inp.count() and em_inp.is_visible(timeout=1500):
                em_inp.fill(email_addr)

        # Điền Username / Target ID
        uname = (acc.get("username") or target_id).lstrip("@").strip()
        u_inp = p.locator('input[name*="username" i], input[placeholder*="username" i]').first
        if not u_inp.count():
            u_inp = p.locator('input[type="text"]').first
        if u_inp.count() and u_inp.is_visible(timeout=1500):
            u_inp.fill(uname)

        # Điền nội dung kháng cáo
        ta = p.locator("textarea").first
        if ta.count() and ta.is_visible(timeout=3000):
            ta.fill(f"[{reason}]\nTarget: {target_id}\n\n{message}")
            p.wait_for_timeout(600)
            for cb in p.locator('input[type="checkbox"]').all()[:6]:
                try:
                    if not cb.is_checked():
                        cb.check(timeout=800)
                except Exception:
                    pass
            sub = p.locator('button[type="submit"], button:has-text("Submit"), button:has-text("Gửi")').first
            if sub.count() and sub.is_enabled():
                sub.click()
                p.wait_for_timeout(3000)
                return True, f"Đã gửi đơn kháng cáo cho {target_id}"
            return False, "Nút Submit chưa mở (có thể cần điền thêm Email hoặc giải Captcha trên trang Feedback)"
    except Exception as e:
        return False, f"Lỗi khi gửi kháng cáo: {e}"
    return False, "Không tìm thấy form kháng cáo trên trang TikTok Feedback"


# --------------------------------------------------------------- Video Trash (30d)
def scan_video_trash(ses: TikTokSession) -> list[dict]:
    """Quét danh sách video trong Thùng Rác TikTok (30 ngày)."""
    p = ses.page
    p.goto(TRASH_URL, wait_until="domcontentloaded", timeout=60000)
    p.wait_for_timeout(3500)
    if "/login" in p.url:
        raise NotLoggedIn("Chưa đăng nhập TikTok")
    # Nếu tab Trash ở trang content cần click
    for txt in ("Recently deleted", "Đã xóa gần đây", "Trash", "Thùng rác"):
        try:
            tab = p.get_by_text(txt, exact=False).first
            if tab.count() and tab.is_visible(timeout=1500):
                tab.click()
                p.wait_for_timeout(2000)
                break
        except Exception:
            pass
    try:
        rows = p.evaluate("""() => {
            const out = [];
            document.querySelectorAll('[data-tt="components_RowLayout_FlexRow"], tr').forEach(r => {
                const a = r.querySelector('a[href*="/video/"]');
                const txt = (r.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
                if (a || (txt.length >= 2 && /day|ngày/i.test(r.innerText))) {
                    const m = a ? a.href.match(/\\/video\\/(\\d+)/) : null;
                    out.push({
                        video_id: m ? m[1] : (r.getAttribute('data-id') || String(out.length + 1)),
                        title: txt[0] || '',
                        deleted_at: txt[1] || '',
                        days_left: txt.find(x => /day|ngày/i.test(x)) || '30 ngày',
                    });
                }
            });
            return out;
        }""")
        return rows or []
    except Exception:
        return []


def trash_video_action(ses: TikTokSession, video_ids: list[str], action: str = "restore") -> int:
    """Khôi phục ('restore') hoặc xóa vĩnh viễn ('purge') video trong Thùng Rác 30 ngày."""
    p = ses.page
    p.goto(TRASH_URL, wait_until="domcontentloaded", timeout=60000)
    p.wait_for_timeout(3000)
    done = 0
    pattern = re.compile(r"Restore|Khôi phục", re.I) if action == "restore" else re.compile(r"Delete permanently|Xóa vĩnh viễn|Delete", re.I)
    for vid in video_ids:
        try:
            row = p.locator('[data-tt="components_RowLayout_FlexRow"], tr', has=p.locator(f'a[href*="{vid}"]')).first
            if row.count():
                row.get_by_role("button", name=pattern).first.click(timeout=3000)
                p.wait_for_timeout(1000)
                for c in ("Confirm", "Restore", "Delete", "Xác nhận", "Khôi phục", "Xóa"):
                    try:
                        p.locator('[role="dialog"], .TUXModal').last.get_by_role("button", name=re.compile(c, re.I)).last.click(timeout=1200)
                        break
                    except Exception:
                        pass
                p.wait_for_timeout(1500)
                done += 1
        except Exception:
            pass
    return done


# =====================================================================
# 29. ĐỔI THÔNG TIN HỒ SƠ HÀNG LOẠT (TÊN HIỂN THỊ / BIO / AVATAR)
# =====================================================================
def bulk_edit_profile(
    ses: TikTokSession,
    acc: dict,
    nickname: str = "",
    bio: str = "",
    avatar_path: str = "",
    log: Callable[[str], None] = lambda _m: None,
) -> tuple[bool, str]:
    """Mở trang hồ sơ TikTok -> Sửa hồ sơ -> cập nhật Tên hiển thị, Bio và/hoặc Avatar."""
    p = ses.page
    uname = (acc.get("username") or "").lstrip("@").strip()
    url = f"https://www.tiktok.com/@{uname}" if uname else "https://www.tiktok.com/profile"
    p.goto(url, wait_until="domcontentloaded", timeout=45000)
    p.wait_for_timeout(3500)
    ses.dismiss_popups()

    # Bấm nút Sửa hồ sơ / Edit profile
    edit_btn = None
    for pat in (r"Sửa hồ sơ|Edit profile",):
        loc = p.locator("button, a, [role='button']").filter(has_text=re.compile(pat, re.I))
        if loc.count():
            edit_btn = loc.first
            break
    if edit_btn is None:
        return False, "Không thấy nút 'Sửa hồ sơ' (có thể chưa đăng nhập đúng kênh)"
    edit_btn.click()
    p.wait_for_timeout(2000)

    dlg = p.locator('[role="dialog"], .TUXModal, [class*="Modal"]').last
    changed: list[str] = []

    # 1. Avatar
    if avatar_path and Path(avatar_path).is_file():
        try:
            inp = dlg.locator('input[type="file"][accept*="image"]')
            if not inp.count():
                inp = p.locator('input[type="file"][accept*="image"]')
            if inp.count():
                inp.first.set_input_files(str(Path(avatar_path).resolve()))
                p.wait_for_timeout(2500)
                for txt in ("Áp dụng", "Apply", "Xác nhận", "Confirm"):
                    b = p.get_by_role("button", name=re.compile(f"^{txt}$", re.I))
                    if b.count() and b.last.is_enabled():
                        b.last.click()
                        p.wait_for_timeout(1500)
                        break
                changed.append("Avatar")
        except Exception as e:
            log(f"  ⚠ Lỗi tải Avatar: {e}")

    # 2. Tên hiển thị (Name / Nickname)
    if nickname:
        try:
            name_inp = dlg.locator(
                'input[placeholder*="Tên"], input[placeholder*="Name"], input[name*="name"]'
            )
            if not name_inp.count():
                # Input text thứ 2 (thứ 1 thường là TikTok ID, thứ 2 là Tên)
                all_inps = dlg.locator('input[type="text"], input:not([type])')
                if all_inps.count() >= 2:
                    name_inp = all_inps.nth(1)
                elif all_inps.count() == 1:
                    name_inp = all_inps.first
            else:
                name_inp = name_inp.first
            if name_inp.count():
                name_inp.click()
                p.keyboard.press("Control+A")
                p.keyboard.press("Backspace")
                name_inp.fill(nickname[:30])
                changed.append("Tên")
        except Exception as e:
            log(f"  ⚠ Lỗi đổi Tên: {e}")

    # 3. Tiểu sử (Bio)
    if bio:
        try:
            bio_ta = dlg.locator("textarea").first
            if bio_ta.count():
                bio_ta.click()
                p.keyboard.press("Control+A")
                p.keyboard.press("Backspace")
                bio_ta.fill(bio[:80])
                changed.append("Bio")
        except Exception as e:
            log(f"  ⚠ Lỗi đổi Bio: {e}")

    if not changed:
        return False, "Không có trường nào được cập nhật"

    p.wait_for_timeout(800)
    # Bấm nút Lưu / Save
    saved = False
    for txt in ("Lưu", "Save"):
        b = dlg.get_by_role("button", name=re.compile(f"^{txt}$", re.I))
        if b.count() and b.last.is_enabled():
            b.last.click()
            saved = True
            break
    if not saved:
        b = dlg.locator("button").filter(has_text=re.compile(r"^(Lưu|Save)$", re.I))
        if b.count():
            b.last.click()
            saved = True
    if not saved:
        return False, "Nút Lưu bị vô hiệu hóa hoặc không tìm thấy"

    p.wait_for_timeout(3000)
    return True, f"Đã cập nhật {', '.join(changed)}"


# =====================================================================
# 30. ĐỔI CHẾ ĐỘ TÀI KHOẢN RIÊNG TƯ / CÔNG KHAI HÀNG LOẠT
# =====================================================================
def set_account_privacy(
    ses: TikTokSession,
    private: bool = True,
    log: Callable[[str], None] = lambda _m: None,
) -> tuple[bool, str]:
    """Bật/tắt chế độ Tài khoản Riêng tư (Private account) tại tiktok.com/setting."""
    p = ses.page
    p.goto("https://www.tiktok.com/setting", wait_until="domcontentloaded", timeout=45000)
    p.wait_for_timeout(3500)
    ses.dismiss_popups()

    # Tìm nút switch cạnh mục "Tài khoản riêng tư" / "Private account"
    row = p.locator("div, section").filter(
        has_text=re.compile(r"Tài khoản riêng tư|Private account", re.I)
    )
    sw = None
    for idx in range(min(row.count(), 12)):
        cand = row.nth(idx).locator('[role="switch"], input[type="checkbox"], button[aria-checked]')
        if cand.count() == 1:
            sw = cand.first
            break
    if sw is None:
        all_sw = p.locator('[role="switch"], button[aria-checked]')
        if all_sw.count():
            sw = all_sw.first
    if sw is None:
        return False, "Không tìm thấy công tắc Tài khoản riêng tư"

    # Kiểm tra trạng thái hiện tại
    cur_checked = (
        sw.get_attribute("aria-checked") == "true"
        or (sw.evaluate("e => Boolean(e.checked)") if sw.evaluate("e => e.tagName === 'INPUT'") else False)
    )
    if cur_checked == private:
        st = "PRIVATE" if private else "PUBLIC"
        return True, f"Tài khoản đã ở chế độ {st}"

    sw.click()
    p.wait_for_timeout(1500)
    # Nếu có popup xác nhận chuyển sang tài khoản công khai/riêng tư
    for txt in ("Xác nhận", "Confirm", "Chuyển đổi", "Switch", "OK"):
        b = p.get_by_role("button", name=re.compile(f"^{txt}$", re.I))
        if b.count() and b.last.is_visible():
            try:
                b.last.click(timeout=2000)
                p.wait_for_timeout(1200)
                break
            except Exception:
                pass
    st = "PRIVATE" if private else "PUBLIC"
    log(f"  → Đã chuyển tài khoản sang chế độ {st}")
    return True, f"Đã chuyển sang {st}"


# =====================================================================
# 31. ĐỔI QUYỀN RIÊNG TƯ VIDEO HÀNG LOẠT TRÊN KÊNH (THEO ĐIỀU KIỆN)
# =====================================================================
def bulk_update_videos_privacy(
    ses: TikTokSession,
    acc: dict,
    target_privacy: str = "private",
    max_views: int | None = None,
    only_flagged: bool = False,
    stop=None,
    log: Callable[[str], None] = lambda _m: None,
) -> tuple[int, int]:
    """Lọc video trên kênh (tất cả / view <= max_views / video vi phạm) rồi đổi quyền riêng tư hàng loạt."""
    vids = api_list_channel_videos(acc, stop=stop)
    if not vids:
        vids = ses.list_channel_videos(max_rounds=40, stop=stop)
    if not vids:
        return 0, 0

    want_labels = {
        "private": ("chỉ mình tôi", "only me", "only you", "private"),
        "public": ("mọi người", "công khai", "everyone", "public"),
        "friends": ("bạn bè", "friends"),
    }.get(target_privacy, ())

    targets: list[str] = []
    for v in vids:
        cur_p = (v.get("privacy") or "").lower()
        if want_labels and any(w in cur_p for w in want_labels):
            continue
        if only_flagged:
            st = (v.get("stage") or "").lower()
            viol = (v.get("violation_detail") or "").strip()
            if not viol and not any(k in st for k in ("vi phạm", "hạn chế", "muted", "removed", "ineligible")):
                continue
        if max_views is not None and int(v.get("views") or 0) > max_views:
            continue
        if v.get("video_id"):
            targets.append(str(v["video_id"]))

    if not targets:
        return 0, len(vids)

    log(f"  → Tìm thấy {len(targets)}/{len(vids)} video khớp điều kiện, đang đổi sang '{target_privacy}'...")
    # Mở trang TikTok Studio Content 1 lần rồi đổi từng video an toàn
    try:
        ses.list_channel_videos(max_rounds=1)
    except Exception:
        pass
    done = 0
    for vid in targets:
        if stop and stop():
            break
        try:
            ses.set_video_privacy(vid, target_privacy)
            done += 1
        except Exception as e:
            log(f"  ✗ Lỗi đổi video {vid}: {e}")
    return done, len(targets)
