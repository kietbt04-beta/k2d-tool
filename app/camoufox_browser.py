"""Camoufox Anti-Detect Browser (Nhân Firefox patch trực tiếp ở tầng C++):
- Fake Fingerprint tầng C++ thật (WebGL, Canvas, Fonts, Audio, Navigator, Screen, chặn WebRTC).
- Tự động khớp Quốc gia / Múi giờ / Ngôn ngữ / Tọa độ (GeoIP) theo đúng IP của Proxy hoặc VPN!
- Hỗ trợ Proxy HTTP / HTTPS / SOCKS5 có user:pass trực tiếp (không cần relay hay hỏi mật khẩu).
- Mỗi tài khoản 1 thư mục độc lập trong data/camoufox_profiles/<id>/ + file camoufox_fp.json cố định.
- Hỗ trợ mở thủ công (đăng nhập trực tiếp) + tự đồng bộ ngược Cookie sang DB thread-safe.
"""
from __future__ import annotations

import json
import queue
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from .config import DATA_DIR
from .gpm_client import GPMError, StartResult
from .local_browser import parse_proxy_parts

CAMOUFOX_DIR = DATA_DIR / "camoufox_profiles"

_HOST_GPU_LOCK = threading.Lock()
_HOST_GPU_MEM: dict[str, tuple[str, str] | None] = {}
_HOST_GPU_INSTALLED = False
_IP_CACHE_LOCK = threading.Lock()
_IP_CACHE: dict[str, tuple[float, str]] = {}  # proxy_key -> (expires_monotonic, ip)


def _fast_resolve_geoip(px: dict[str, str] | None) -> str | bool:
    """Tra cứu nhanh IP thoát cho Camoufox GeoIP (~0.25s + cache 60s) thay vì chờ api.ipify.org chậm/timeout."""
    import ipaddress
    import requests
    from urllib.parse import quote

    key = ""
    proxies = None
    if px and px.get("server"):
        srv = px["server"]
        scheme, rest = srv.split("://", 1) if "://" in srv else ("http", srv)
        if scheme == "socks5":
            scheme = "socks5h"
        elif scheme == "socks4":
            scheme = "socks4a"
        u, p = px.get("username") or "", px.get("password") or ""
        auth = f"{quote(u, safe='')}:{quote(p, safe='')}@" if u else ""
        purl = f"{scheme}://{auth}{rest}"
        key = purl
        proxies = {"http": purl, "https": purl}

    now = time.monotonic()
    with _IP_CACHE_LOCK:
        hit = _IP_CACHE.get(key)
        if hit and hit[0] > now:
            return hit[1]

    to = 5.0 if proxies else 2.5
    endpoints = (
        ("http://ip-api.com/json?fields=query", True),
        ("https://checkip.amazonaws.com", False),
        ("https://api.ipify.org", False),
    )
    for url, is_json in endpoints:
        try:
            r = requests.get(url, proxies=proxies, timeout=to)
            if not r.ok:
                continue
            raw = (r.json().get("query") if is_json else r.text) or ""
            ip = str(raw).strip()
            ipaddress.ip_address(ip)
            with _IP_CACHE_LOCK:
                _IP_CACHE[key] = (time.monotonic() + 60.0, ip)
            return ip
        except Exception:
            continue
    return True


def install_fast_host_gpu_cache() -> None:
    """Tối ưu tốc độ khởi chạy Camoufox:
    1. Cache kết quả dò GPU máy chủ xuống đĩa + khóa luồng (tránh mở thêm Firefox ẩn tốn 15-30s).
    2. Tắt tự động tải lại file GeoIP 124MB khi máy đã có sẵn .mmdb (tránh đơ 45-90s lúc bấm Mở/Đăng nhập)."""
    global _HOST_GPU_INSTALLED
    with _HOST_GPU_LOCK:
        if _HOST_GPU_INSTALLED:
            return
        try:
            from camoufox import geolocation as _cf_geo
            orig_upd = getattr(_cf_geo, "needs_update", None)
            if callable(orig_upd) and not getattr(orig_upd, "_k2d_fast", False):
                def _no_blocking_mmdb_redownload(config=None):
                    try:
                        cfg = _cf_geo.load_geoip_config() if config is None else config
                        ipv4_path = _cf_geo.get_mmdb_path("ipv4", cfg)
                        if ipv4_path.exists() and ipv4_path.stat().st_size > 1_000_000:
                            return False
                    except Exception:
                        pass
                    return orig_upd(config)
                _no_blocking_mmdb_redownload._k2d_fast = True  # type: ignore[attr-defined]
                _cf_geo.needs_update = _no_blocking_mmdb_redownload
        except Exception:
            pass
        try:
            from camoufox import host_rendering
        except Exception:
            return
        orig_fn = getattr(host_rendering, "_host_gpu", None)
        if not callable(orig_fn) or getattr(orig_fn, "_k2d_cached", False):
            _HOST_GPU_INSTALLED = True
            return

        cache_file = CAMOUFOX_DIR / "host_gpu_cache.json"

        def _fast_host_gpu(executable_path, headless, env, prefs):
            key = f"{executable_path}|{int(bool(headless))}|{json.dumps(list(prefs), ensure_ascii=False)}"
            if key in _HOST_GPU_MEM:
                return _HOST_GPU_MEM[key]
            with _HOST_GPU_LOCK:
                if key in _HOST_GPU_MEM:
                    return _HOST_GPU_MEM[key]
                disk: dict = {}
                if cache_file.exists():
                    try:
                        raw = json.loads(cache_file.read_text(encoding="utf-8"))
                        if isinstance(raw, dict):
                            disk = raw
                    except Exception:
                        disk = {}
                if key in disk:
                    val = disk[key]
                    res = (str(val[0]), str(val[1])) if isinstance(val, list) and len(val) == 2 else None
                    _HOST_GPU_MEM[key] = res
                    return res
                res = orig_fn(executable_path, headless, env, prefs)
                _HOST_GPU_MEM[key] = res
                try:
                    cache_file.parent.mkdir(parents=True, exist_ok=True)
                    disk[key] = [res[0], res[1]] if res else None
                    cache_file.write_text(json.dumps(disk, ensure_ascii=False, indent=2), encoding="utf-8")
                except OSError:
                    pass
                return res

        _fast_host_gpu._k2d_cached = True  # type: ignore[attr-defined]
        host_rendering._host_gpu = _fast_host_gpu
        _HOST_GPU_INSTALLED = True


def is_camoufox_ready() -> tuple[bool, str]:
    """Kiểm tra gói camoufox và nhân Firefox C++ đã cài đặt sẵn sàng chưa."""
    try:
        import camoufox  # noqa: F401
        from camoufox.pkgman import camoufox_path
        p = camoufox_path(download_if_missing=False)
        if not p or not Path(p).exists():
            return False, "Chưa tải xong nhân Firefox Camoufox (chạy: python -m camoufox fetch)"
        return True, str(p)
    except ImportError:
        return False, "Chưa cài thư viện camoufox (chạy: pip install camoufox[geoip] && python -m camoufox fetch)"
    except Exception as e:
        return False, f"Camoufox chưa sẵn sàng: {e}"


def safe_camoufox_dir(profile_id: str) -> Path:
    safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in str(profile_id or "default"))
    d = CAMOUFOX_DIR / safe
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_or_create_camoufox_fp(profile_id: str) -> dict | None:
    """Đọc hoặc sinh bộ Fingerprint C++ (fpgen) cố định cho 1 profile."""
    fp_file = safe_camoufox_dir(profile_id) / "camoufox_fp.json"
    if fp_file.exists():
        try:
            data = json.loads(fp_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("navigator"):
                return data
        except Exception:
            pass
    try:
        from camoufox.fingerprints import generate_fingerprint
        fp = generate_fingerprint(os="windows")
        if isinstance(fp, dict):
            fp_file.write_text(json.dumps(fp, ensure_ascii=False), encoding="utf-8")
            return fp
    except Exception:
        pass
    return None


def randomize_camoufox_fp(profile_id: str) -> dict | None:
    """Sinh mới hoàn toàn bộ Fingerprint C++ (fpgen) cho profile Camoufox."""
    try:
        from camoufox.fingerprints import generate_fingerprint
        fp = generate_fingerprint(os="windows")
        if isinstance(fp, dict):
            fp_file = safe_camoufox_dir(profile_id) / "camoufox_fp.json"
            fp_file.write_text(json.dumps(fp, ensure_ascii=False), encoding="utf-8")
            return fp
    except Exception:
        pass
    return None


def summarize_fp(fp: dict | None) -> str:
    if not isinstance(fp, dict):
        return "Camoufox C++ Default"
    nav = fp.get("navigator") or {}
    scr = fp.get("screen") or {}
    ua = str(nav.get("userAgent") or "")[:42]
    hc = nav.get("hardwareConcurrency") or "?"
    w, h = scr.get("width") or "?", scr.get("height") or "?"
    return f"{w}x{h} | {hc} CPU | {ua}..."


def parse_camoufox_proxy(proxy: str, ptype: str = "http") -> dict[str, str] | None:
    """Chuyển chuỗi proxy thành dict chuẩn cho Playwright/Camoufox (hỗ trợ HTTP/HTTPS/SOCKS5 + user:pass)."""
    parts = parse_proxy_parts(proxy, ptype)
    if not parts:
        return None
    scheme, host, port, user, pwd = parts
    if scheme not in ("http", "https", "socks5", "socks4"):
        scheme = "http"
    out: dict[str, str] = {"server": f"{scheme}://{host}:{port}"}
    if user:
        out["username"] = user
    if pwd:
        out["password"] = pwd
    return out


def build_camoufox_kwargs(
    profile_id: str,
    proxy: str = "",
    ptype: str = "http",
    geoip: bool = True,
    humanize: bool = True,
    window_size: str | None = None,
    headless: bool = False,
) -> dict:
    """Tạo bộ tham số khởi chạy Camoufox(persistent_context=True, ...) cho 1 profile."""
    udir = safe_camoufox_dir(profile_id) / "profile_data"
    udir.mkdir(parents=True, exist_ok=True)
    fp = load_or_create_camoufox_fp(profile_id)
    px = parse_camoufox_proxy(proxy, ptype)

    win = (1280, 820)
    if window_size and "," in str(window_size):
        try:
            w_s, h_s = str(window_size).split(",", 1)
            # Giữ tối thiểu 1180x760 để giao diện TikTok Studio Upload luôn hiển thị đầy đủ nút đăng
            win = (max(1180, int(w_s)), max(760, int(h_s)))
        except ValueError:
            pass

    geo_val: str | bool = _fast_resolve_geoip(px) if geoip else False
    kwargs: dict = {
        "persistent_context": True,
        "user_data_dir": str(udir),
        "os": "windows",
        "block_webrtc": True,
        "enable_cache": True,
        "humanize": bool(humanize),
        "geoip": geo_val,
        "headless": bool(headless),
        "window": win,
    }
    if fp:
        kwargs["fingerprint"] = fp
        kwargs["i_know_what_im_doing"] = True
    if px:
        kwargs["proxy"] = px
    return kwargs


def _export_ctx_cookies(ctx) -> str:
    try:
        cks = ctx.cookies(["https://www.tiktok.com", "https://tiktok.com"])
        if not cks:
            cks = ctx.cookies()
        return "; ".join(f"{c['name']}={c['value']}" for c in cks if c.get("name"))
    except Exception:
        return ""


def _import_ctx_cookies(ctx, cookie_text: str) -> None:
    if not cookie_text or not cookie_text.strip():
        return
    raw = cookie_text.strip()
    items: list[dict] = []
    exp = int(time.time()) + 86400 * 180
    if raw.startswith("[") or raw.startswith("{"):
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                data = data.get("cookies") or []
            for c in data:
                if isinstance(c, dict) and c.get("name"):
                    items.append({
                        "name": str(c["name"]),
                        "value": str(c.get("value", "")),
                        "domain": str(c.get("domain") or ".tiktok.com"),
                        "path": str(c.get("path") or "/"),
                        "expires": float(c.get("expires") or c.get("expirationDate") or exp),
                    })
        except Exception:
            pass
    if not items:
        for pair in raw.split(";"):
            if "=" in pair:
                k, v = pair.split("=", 1)
                k = k.strip()
                if k:
                    items.append({"name": k, "value": v.strip(), "domain": ".tiktok.com", "path": "/", "expires": exp})
    if items:
        try:
            ctx.add_cookies(items)
        except Exception:
            pass


class _ManualSession:
    def __init__(self, profile_id: str):
        self.profile_id = profile_id
        self.stop_ev = threading.Event()
        self.ready_ev = threading.Event()
        self.done_ev = threading.Event()
        self.cmd_q: queue.Queue[tuple[str, queue.Queue]] = queue.Queue()
        self.error: str = ""
        self.thread: threading.Thread | None = None


class CamoufoxManager:
    """Quản lý các cửa sổ Camoufox mở thủ công (đăng nhập trực tiếp) và đồng bộ Cookie an toàn đa luồng."""

    def __init__(self):
        self._lock = threading.Lock()
        self.launch_lock = threading.Lock()
        self._sessions: dict[str, _ManualSession] = {}
        self._prepared: dict[str, dict] = {}

    def ensure_fast_startup(self) -> None:
        install_fast_host_gpu_cache()

    def prepare(
        self,
        profile_id: str,
        proxy: str = "",
        ptype: str = "http",
        geoip: bool = True,
        humanize: bool = True,
        window_size: str | None = None,
        headless: bool = False,
    ) -> StartResult:
        """Chuẩn bị cấu hình khởi chạy Camoufox cho tác vụ tự động (đóng cửa sổ mở tay nếu đang chiếm profile)."""
        ok, info = is_camoufox_ready()
        if not ok:
            raise GPMError(info)
        if self.is_running(profile_id):
            self.stop(profile_id)
        kwargs = build_camoufox_kwargs(
            profile_id, proxy=proxy, ptype=ptype, geoip=geoip,
            humanize=humanize, window_size=window_size, headless=headless,
        )
        token = uuid.uuid4().hex
        with self._lock:
            self._prepared[token] = kwargs
        return StartResult(profile_id, f"camoufox://{token}", pid=0)

    def pop_prepared(self, token: str) -> dict | None:
        with self._lock:
            return self._prepared.pop(token, None)

    def is_running(self, profile_id: str) -> bool:
        with self._lock:
            s = self._sessions.get(profile_id)
            return bool(s and s.thread and s.thread.is_alive() and not s.done_ev.is_set())

    def stop(self, profile_id: str) -> None:
        with self._lock:
            s = self._sessions.get(profile_id)
        if not s:
            return
        s.stop_ev.set()
        if s.thread and s.thread.is_alive():
            s.thread.join(timeout=8.0)
        with self._lock:
            self._sessions.pop(profile_id, None)

    def stop_all(self) -> int:
        with self._lock:
            pids = list(self._sessions.keys())
        for pid in pids:
            self.stop(pid)
        return len(pids)

    def grab_cookies_now(self, profile_id: str, timeout: float = 6.0) -> str | None:
        """Hút Cookie tức thời từ cửa sổ Camoufox đang mở thủ công (chạy đúng thread của Playwright)."""
        with self._lock:
            s = self._sessions.get(profile_id)
        if not s or not s.thread or not s.thread.is_alive():
            return None
        reply: queue.Queue = queue.Queue()
        s.cmd_q.put(("cookies", reply))
        try:
            return reply.get(timeout=timeout)
        except queue.Empty:
            return None

    def open_manual(
        self,
        profile_id: str,
        proxy: str = "",
        ptype: str = "http",
        cookie: str = "",
        geoip: bool = True,
        humanize: bool = True,
        window_size: str | None = None,
        start_url: str = "",
        on_cookie_sync: Callable[[str], None] | None = None,
        on_close: Callable[[], None] | None = None,
        log: Callable[[str], None] = lambda _m: None,
    ) -> StartResult:
        """Mở cửa sổ Camoufox để người dùng đăng nhập/nuôi kênh trực tiếp (tự lưu Cookie khi đóng)."""
        ok, info = is_camoufox_ready()
        if not ok:
            raise GPMError(info)
        if self.is_running(profile_id):
            return StartResult(profile_id, "", pid=0)

        ms = _ManualSession(profile_id)

        def _run():
            from camoufox.sync_api import Camoufox
            self.ensure_fast_startup()
            kwargs = build_camoufox_kwargs(
                profile_id, proxy=proxy, ptype=ptype, geoip=geoip,
                humanize=humanize, window_size=window_size, headless=False,
            )
            cm = None
            ctx = None
            try:
                try:
                    with self.launch_lock:
                        cm = Camoufox(**kwargs)
                        ctx = cm.__enter__()
                except Exception as first_err:
                    if kwargs.get("geoip"):
                        log(f"[{profile_id[:12]}] ⚠ GeoIP không dò được IP ({str(first_err)[:60]}), mở lại không dùng GeoIP...")
                        kwargs["geoip"] = False
                        with self.launch_lock:
                            cm = Camoufox(**kwargs)
                            ctx = cm.__enter__()
                    else:
                        raise
                if cookie:
                    _import_ctx_cookies(ctx, cookie)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                url = start_url or ("https://www.tiktok.com/" if cookie else "https://www.tiktok.com/login")
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=40000)
                except Exception:
                    pass
                ms.ready_ev.set()

                last_ck = ""
                last_poll = 0.0
                while not ms.stop_ev.is_set():
                    try:
                        # Xử lý yêu cầu hút cookie từ UI/Worker trên đúng thread này
                        while not ms.cmd_q.empty():
                            cmd, rep = ms.cmd_q.get_nowait()
                            if cmd == "cookies":
                                ck_now = _export_ctx_cookies(ctx)
                                if ck_now:
                                    last_ck = ck_now
                                rep.put(ck_now)
                        if not ctx.pages:
                            break
                        # Giữ event loop Playwright sống mượt; chỉ đồng bộ cookie nền mỗi 3.5s để giảm tải CPU/IPC
                        ctx.pages[0].wait_for_timeout(300)
                        now = time.monotonic()
                        if now - last_poll >= 3.5:
                            last_poll = now
                            ck_poll = _export_ctx_cookies(ctx)
                            if ck_poll:
                                last_ck = ck_poll
                    except Exception:
                        break
                if last_ck and on_cookie_sync:
                    try:
                        on_cookie_sync(last_ck)
                    except Exception:
                        pass
                elif on_close:
                    try:
                        on_close()
                    except Exception:
                        pass
            except Exception as e:
                ms.error = str(e)
                ms.ready_ev.set()
            finally:
                try:
                    if cm is not None:
                        cm.__exit__(None, None, None)
                except Exception:
                    pass
                ms.done_ev.set()
                with self._lock:
                    if self._sessions.get(profile_id) is ms:
                        self._sessions.pop(profile_id, None)

        ms.thread = threading.Thread(target=_run, daemon=True)
        with self._lock:
            self._sessions[profile_id] = ms
        ms.thread.start()
        ms.ready_ev.wait(timeout=45.0)
        if ms.error:
            raise GPMError(f"Lỗi mở Camoufox: {ms.error}")
        return StartResult(profile_id, "", pid=0)


CAMOUFOX = CamoufoxManager()
