"""Kho Proxy & kiểm tra Proxy Live đa luồng (Ping ms, IP thật, Quốc gia, Múi giờ)."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from urllib.parse import quote

import requests


@dataclass
class ProxyCheckResult:
    proxy_id: int
    proxy: str
    live: bool
    status: str
    latency_ms: int = 0
    exit_ip: str = ""
    country: str = ""
    timezone: str = ""
    checked_at: str = ""


def format_proxy_url(proxy: str, ptype: str = "http") -> str:
    p = (proxy or "").strip()
    if not p:
        return ""
    if "://" in p:
        low = p.lower()
        if low.startswith("socks5://"):
            return "socks5h://" + p[len("socks5://"):]
        if low.startswith("socks4://"):
            return "socks4a://" + p[len("socks4://"):]
        return p
    scheme = (ptype or "http").lower()
    if scheme == "socks5":
        scheme = "socks5h"
    elif scheme == "socks4":
        scheme = "socks4a"
    parts = p.split(":", 3)
    if len(parts) == 4 and parts[1].isdigit():
        u = quote(parts[2], safe="")
        pw = quote(parts[3], safe="")
        return f"{scheme}://{u}:{pw}@{parts[0]}:{parts[1]}"
    if len(parts) == 2 and parts[1].isdigit():
        return f"{scheme}://{parts[0]}:{parts[1]}"
    return f"{scheme}://{p}"


def check_single_proxy(proxy_id: int, proxy: str, ptype: str = "http", timeout: int = 8) -> ProxyCheckResult:
    """Kiểm tra 1 proxy: đo tốc độ phản hồi, lấy IP ra, quốc gia và múi giờ."""
    now = datetime.now().strftime("%H:%M %d/%m")
    url = format_proxy_url(proxy, ptype)
    if not url:
        return ProxyCheckResult(proxy_id=proxy_id, proxy=proxy or "", live=False, status="Die (Trống)", checked_at=now)
    proxies = {"http": url, "https": url}
    t0 = time.perf_counter()

    # Ưu tiên ip-api.com (trả IP + countryCode + timezone gọn nhanh), fallback ipinfo.io
    endpoints = (
        "http://ip-api.com/json/?fields=status,countryCode,timezone,query",
        "https://ipinfo.io/json",
    )
    last_err = ""
    for ep in endpoints:
        try:
            r = requests.get(ep, proxies=proxies, timeout=timeout, headers={"User-Agent": "K2DTool/2.0"})
            if r.status_code == 200:
                ms = int((time.perf_counter() - t0) * 1000)
                data = r.json()
                if not isinstance(data, dict) or data.get("status") == "fail":
                    last_err = "Invalid JSON"
                    continue
                ip = str(data.get("query") or data.get("ip") or "").strip()
                if not ip:
                    last_err = "No IP"
                    continue
                cc = str(data.get("countryCode") or data.get("country") or "").upper()
                tz = str(data.get("timezone") or "")
                return ProxyCheckResult(
                    proxy_id=proxy_id,
                    proxy=proxy,
                    live=True,
                    status=f"Live ({ms}ms)",
                    latency_ms=ms,
                    exit_ip=ip,
                    country=cc,
                    timezone=tz,
                    checked_at=now,
                )
            last_err = f"HTTP {r.status_code}"
        except Exception as e:
            last_err = type(e).__name__
            if "Missing dependencies for SOCKS" in str(e):
                last_err = "Thiếu PySocks"
                break
    return ProxyCheckResult(
        proxy_id=proxy_id,
        proxy=proxy,
        live=False,
        status=f"Die ({last_err[:24]})",
        latency_ms=0,
        checked_at=now,
    )


def check_proxies_batch(
    rows: list[dict],
    workers: int = 12,
    timeout: int = 8,
    stop_event: threading.Event | None = None,
    on_result: Callable[[ProxyCheckResult], None] | None = None,
) -> list[ProxyCheckResult]:
    """Kiểm tra hàng loạt proxy song song bằng ThreadPoolExecutor."""
    results: list[ProxyCheckResult] = []
    if not rows:
        return results
    n_workers = max(1, min(int(workers), len(rows), 24))
    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        futs = {}
        for r in rows:
            if stop_event and stop_event.is_set():
                break
            fut = pool.submit(check_single_proxy, int(r["id"]), r["proxy"], r.get("ptype") or "http", timeout)
            futs[fut] = r["id"]
        for fut in as_completed(futs):
            if stop_event and stop_event.is_set():
                for pending_f in futs:
                    pending_f.cancel()
                break
            try:
                res = fut.result()
                results.append(res)
                if on_result:
                    on_result(res)
            except Exception:
                pass
    return results
