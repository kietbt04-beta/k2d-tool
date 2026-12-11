"""Gửi thông báo qua Telegram Bot khi đăng xong / lỗi."""
from __future__ import annotations

import re

import requests


def _redact_token(msg: str, token: str = "") -> str:
    out = re.sub(r"(bot)[0-9]{5,}:[A-Za-z0-9_-]+", r"\1[REDACTED]", msg or "")
    if token:
        out = out.replace(token, "[REDACTED]")
    return out


def send_telegram(token: str, chat_id: str, text: str) -> tuple[bool, str]:
    if not token or not chat_id:
        return False, "Thiếu token hoặc chat id"
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          data={"chat_id": chat_id, "text": text, "parse_mode": "HTML"}, timeout=15)
        body = r.json() if r.ok else {}
        ok = bool(r.ok and isinstance(body, dict) and body.get("ok", False))
        return ok, "" if ok else _redact_token(r.text[:200], token)
    except (requests.RequestException, ValueError) as e:
        return False, _redact_token(str(e), token)
