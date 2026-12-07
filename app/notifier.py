"""Gửi thông báo qua Telegram Bot khi đăng xong / lỗi."""
from __future__ import annotations

import requests


def send_telegram(token: str, chat_id: str, text: str) -> tuple[bool, str]:
    if not token or not chat_id:
        return False, "Thiếu token hoặc chat id"
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          data={"chat_id": chat_id, "text": text, "parse_mode": "HTML"}, timeout=15)
        ok = r.ok and r.json().get("ok", False)
        return ok, "" if ok else r.text[:200]
    except requests.RequestException as e:
        return False, str(e)
