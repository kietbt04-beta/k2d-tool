"""Tiện ích xác thực: 2FA TOTP (RFC 6238), đọc OTP/hòm thư Hotmail/Outlook/DongVan/Mail.tm,
và parse Cookie chuẩn / JSON / J2Team."""
from __future__ import annotations

import base64
import email as py_email
import hashlib
import hmac
import imaplib
import json
import re
import struct
import time
from email.header import decode_header

import requests


# ------------------------------------------------------------------ 2FA TOTP
def generate_totp(secret: str, interval: int = 30, digits: int = 6) -> tuple[str, int]:
    """Tạo mã 2FA 6 chữ số từ secret Base32. Trả về (code, seconds_remaining)."""
    cleaned = re.sub(r"[^A-Za-z2-7]", "", (secret or "").upper())
    if not cleaned:
        raise ValueError("Chưa nhập mã bí mật 2FA")
    pad = "=" * ((8 - len(cleaned) % 8) % 8)
    key = base64.b32decode(cleaned + pad, casefold=True)
    now = int(time.time())
    counter = now // interval
    rem = interval - (now % interval)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code_int).zfill(digits), rem


# ------------------------------------------------------------------ Cookies
def parse_cookies(cookie_string: str, default_domain: str = ".tiktok.com") -> list[dict]:
    """Hỗ trợ 3 định dạng:
      1. Chuỗi 'k1=v1; k2=v2'
      2. JSON array [{name, value, domain?, path?}, ...]
      3. J2Team JSON object {url: '...', cookies: [{name, value, ...}]}
    """
    text = (cookie_string or "").strip()
    if not text:
        return []
    exp = int(time.time()) + 86400 * 180
    cookies: list[dict] = []
    if text.startswith("{") or text.startswith("["):
        try:
            data = json.loads(text)
            if isinstance(data, dict) and isinstance(data.get("cookies"), list):
                items = data["cookies"]
            elif isinstance(data, list):
                items = data
            else:
                items = []
            for c in items:
                if isinstance(c, dict) and c.get("name") and "value" in c:
                    raw_exp = c.get("expires") if c.get("expires") is not None else c.get("expirationDate")
                    try:
                        exp_val = float(raw_exp) if raw_exp not in (None, "") else float(exp)
                    except (ValueError, TypeError):
                        exp_val = float(exp)
                    cookies.append({
                        "name": str(c["name"]),
                        "value": str(c["value"]),
                        "domain": str(c.get("domain") or default_domain),
                        "path": str(c.get("path") or "/"),
                        "expires": exp_val,
                    })
            if cookies:
                return cookies
        except json.JSONDecodeError:
            pass
    for part in text.split(";"):
        if "=" in part:
            k, v = part.strip().split("=", 1)
            k = k.strip()
            if k:
                cookies.append({"name": k, "value": v.strip(), "domain": default_domain, "path": "/", "expires": exp})
    return cookies


def format_cookies_header(cookies: list[dict]) -> str:
    """Chuyển list Playwright cookies thành chuỗi 'k1=v1; k2=v2' gọn gàng."""
    seen: dict[str, str] = {}
    for c in cookies:
        dom = (c.get("domain") or "").lower()
        if "tiktok" in dom or not dom:
            name = c.get("name")
            if name:
                seen[name] = str(c.get("value", ""))
    return "; ".join(f"{k}={v}" for k, v in seen.items())


def extract_country_from_cookie(cookie_string: str) -> str:
    """Đọc mã quốc gia từ cookie TikTok (store-country-code=kr / us / ...)."""
    for c in parse_cookies(cookie_string):
        if c["name"] in ("store-country-code", "tt-target-idc"):
            val = c["value"].strip().upper()
            if c["name"] == "store-country-code" and len(val) == 2:
                return val
    return ""


# ---------------------------------------------------- Hotmail / DongVan / Mail.tm
OTP_PATTERNS = [
    re.compile(r"(?:verification code|mã xác minh|code is|mã của bạn)[^0-9]{0,25}(\d{6})", re.I),
    re.compile(r"\b(\d{6})\b"),
]


def extract_otp(text: str) -> str:
    for pat in OTP_PATTERNS:
        m = pat.search(text or "")
        if m:
            return m.group(1)
    return ""


def _safe_decode(data: bytes, charset: str | None) -> str:
    enc = (charset or "utf-8").strip() or "utf-8"
    try:
        return data.decode(enc, errors="ignore")
    except LookupError:
        return data.decode("utf-8", errors="ignore")


def _redact_secrets(msg: str, *secrets: str) -> str:
    out = msg or ""
    for sec in secrets:
        if sec and len(sec) >= 4:
            out = out.replace(sec, "[REDACTED]")
    return out


def _decode_hdr(val: str) -> str:
    if not val:
        return ""
    parts = decode_header(val)
    out = []
    for data, enc in parts:
        if isinstance(data, bytes):
            out.append(_safe_decode(data, enc))
        else:
            out.append(str(data))
    return "".join(out)


def read_hotmail_dongvan(email_addr: str, refresh_token: str, client_id: str,
                         mode: str = "read_mail_box") -> dict:
    """Đọc hộp thư hoặc lấy mã OTP qua API DongVanFB (read_mail_box / get_code_mail).
    Trả về dict {'ok': bool, 'code': str, 'messages': list[dict], 'error': str}."""
    if not email_addr or not refresh_token or not client_id:
        return {"ok": False, "code": "", "messages": [], "error": "Thiếu Email / RefreshToken / ClientID"}
    endpoint = ("https://tools.dongvanfb.net/api/get_messages_oauth2"
                if mode == "read_mail_box" else "https://tools.dongvanfb.net/api/get_code_oauth2")
    payload = {
        "email": email_addr.strip(),
        "refresh_token": refresh_token.strip(),
        "client_id": client_id.strip(),
    }
    if mode != "read_mail_box":
        payload["type"] = "tiktok"
    try:
        r = requests.post(endpoint, json=payload, timeout=25)
        data = r.json()
        if not isinstance(data, dict):
            return {"ok": False, "code": "", "messages": [], "error": "Phản hồi DongVan không hợp lệ"}
        if data.get("status"):
            msgs = data.get("messages") or []
            code = str(data.get("code") or "")
            if not code and msgs:
                for m in msgs[:5]:
                    if not isinstance(m, dict):
                        continue
                    blob = f"{m.get('subject', '')} {m.get('message', '')} {m.get('code', '')}"
                    code = str(m.get("code") or extract_otp(blob))
                    if code:
                        break
            return {"ok": True, "code": code, "messages": msgs, "error": ""}
        return {"ok": False, "code": "", "messages": [],
                "error": _redact_secrets(str(data.get("message") or data), refresh_token)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "code": "", "messages": [],
                "error": _redact_secrets(str(e), refresh_token)}


def read_hotmail_oauth2_imap(email_addr: str, refresh_token: str, client_id: str, limit: int = 8) -> dict:
    """Đọc trực tiếp hộp thư Hotmail/Outlook bằng Microsoft OAuth2 + IMAP XOAUTH2 (không cần bên thứ 3)."""
    if not email_addr or not refresh_token or not client_id:
        return {"ok": False, "code": "", "messages": [], "error": "Thiếu Email / RefreshToken / ClientID"}
    imap = None
    try:
        tok_r = requests.post(
            "https://login.microsoftonline.com/common/oauth2/v2.0/token",
            data={
                "client_id": client_id.strip(),
                "refresh_token": refresh_token.strip(),
                "grant_type": "refresh_token",
                "scope": "https://outlook.office.com/IMAP.AccessAsUser.All offline_access",
            },
            timeout=20,
        )
        tok = tok_r.json()
        if not isinstance(tok, dict):
            return {"ok": False, "code": "", "messages": [], "error": "Phản hồi Microsoft OAuth2 không hợp lệ"}
        access_token = tok.get("access_token")
        if not access_token:
            err_desc = tok.get("error_description") or tok.get("error") or f"HTTP {tok_r.status_code}"
            return {"ok": False, "code": "", "messages": [],
                    "error": _redact_secrets(str(err_desc), refresh_token)}
        imap = imaplib.IMAP4_SSL("outlook.office365.com", 993, timeout=20)
        auth_str = f"user={email_addr.strip()}\x01auth=Bearer {access_token}\x01\x01"
        imap.authenticate("XOAUTH2", lambda _: auth_str.encode("utf-8"))
        imap.select("INBOX")
        _, data = imap.search(None, "ALL")
        ids = (data[0] or b"").split()[-limit:]
        msgs = []
        code = ""
        for mid in reversed(ids):
            _, raw = imap.fetch(mid, "(RFC822)")
            if not raw or not isinstance(raw[0], tuple) or len(raw[0]) < 2 or not isinstance(raw[0][1], (bytes, bytearray)):
                continue
            msg = py_email.message_from_bytes(raw[0][1])
            subj = _decode_hdr(msg.get("Subject", ""))
            frm = _decode_hdr(msg.get("From", ""))
            date = msg.get("Date", "")
            body = ""
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() in ("text/plain", "text/html"):
                        pl = part.get_payload(decode=True)
                        if pl:
                            body += _safe_decode(pl, part.get_content_charset()) + "\n"
            else:
                pl = msg.get_payload(decode=True)
                if pl:
                    body = _safe_decode(pl, msg.get_content_charset())
            plain = re.sub(r"<[^>]+>", " ", body)
            plain = re.sub(r"\s+", " ", plain).strip()
            found = extract_otp(subj + " " + plain)
            if not code and ("tiktok" in (frm + subj + plain).lower()) and found:
                code = found
            msgs.append({"from": frm, "subject": subj, "date": date, "message": plain[:400], "code": found})
        return {"ok": True, "code": code, "messages": msgs, "error": ""}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "code": "", "messages": [],
                "error": _redact_secrets(str(e), refresh_token)}
    finally:
        if imap is not None:
            try:
                imap.logout()
            except Exception:
                pass


def read_mailtm(email_addr: str, password: str, limit: int = 8) -> dict:
    """Đọc hộp thư Mail.tm qua REST API."""
    if not email_addr or not password:
        return {"ok": False, "code": "", "messages": [], "error": "Thiếu email hoặc mật khẩu mail.tm"}
    try:
        r = requests.post("https://api.mail.tm/token",
                          json={"address": email_addr.strip(), "password": password.strip()}, timeout=15)
        if not r.ok:
            return {"ok": False, "code": "", "messages": [], "error": f"Mail.tm đăng nhập lỗi ({r.status_code})"}
        tok_body = r.json()
        token = tok_body.get("token", "") if isinstance(tok_body, dict) else ""
        if not token:
            return {"ok": False, "code": "", "messages": [], "error": "Mail.tm không trả về token"}
        hdr = {"Authorization": f"Bearer {token}"}
        mr_resp = requests.get("https://api.mail.tm/messages", headers=hdr, timeout=15)
        if not mr_resp.ok:
            return {"ok": False, "code": "", "messages": [], "error": f"Mail.tm đọc hộp thư lỗi ({mr_resp.status_code})"}
        mr = mr_resp.json()
        items = ((mr.get("hydra:member") if isinstance(mr, dict) else None) or [])[:limit]
        msgs = []
        code = ""
        for it in items:
            if not isinstance(it, dict):
                continue
            subj = it.get("subject", "")
            intro = it.get("intro", "")
            frm = (it.get("from") or {}).get("address", "")
            found = extract_otp(subj + " " + intro)
            if not code and found:
                code = found
            msgs.append({"from": frm, "subject": subj, "date": it.get("createdAt", ""), "message": intro, "code": found})
        return {"ok": True, "code": code, "messages": msgs, "error": ""}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "code": "", "messages": [],
                "error": _redact_secrets(str(e), password)}


def fetch_mailbox(email_addr: str, passmail: str = "", refresh_token: str = "", client_id: str = "",
                  mode: str = "read_mail_box") -> dict:
    """Tự động chọn phương thức đọc mail tốt nhất: OAuth2 (DongVan -> IMAP fallback) hoặc Mail.tm."""
    if refresh_token and client_id:
        res = read_hotmail_dongvan(email_addr, refresh_token, client_id, mode=mode)
        if res["ok"]:
            return res
        res2 = read_hotmail_oauth2_imap(email_addr, refresh_token, client_id)
        if res2["ok"]:
            return res2
        return {"ok": False, "code": "", "messages": [],
                "error": f"DongVan: {res['error']} | IMAP OAuth2: {res2['error']}"}
    if email_addr and passmail and not any(d in email_addr.lower() for d in ("hotmail.", "outlook.", "live.")):
        return read_mailtm(email_addr, passmail)
    return {"ok": False, "code": "", "messages": [],
            "error": "Cần nhập RefreshToken + ClientID (Hotmail/Outlook) hoặc dùng Mail.tm với Password mail."}
