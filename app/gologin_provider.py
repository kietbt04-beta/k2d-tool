"""GoLogin browser/profile provider adapter for K2D TOOL.

Integrates GoLogin via official REST API (https://api.gologin.com/browser/v2)
and GoLogin Desktop Local API (http://127.0.0.1:36912) or GoLogin Cloud Browser,
attaching Playwright via connect_over_cdp() without modifying any existing
automation workflow or introducing GPL-3.0 dependencies.

Security:
- API token is encrypted at rest with Windows DPAPI (CryptProtectData) in
  data/.gologin_token.dpapi and never written in plaintext to settings.json.
- Tokens and WebSocket credentials are redacted from all logs and exceptions.
- Never creates, modifies, or deletes GoLogin profiles automatically.
"""
from __future__ import annotations

import base64
import ctypes
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import requests

from .config import DATA_DIR
from .gpm_client import GPMError, StartResult

GOLOGIN_API_BASE = "https://api.gologin.com"
GOLOGIN_LOCAL_DEFAULT = "http://127.0.0.1:36912"
GOLOGIN_CLOUD_BASE = "https://cloudbrowser.gologin.com/connect"
SECRET_FILE = DATA_DIR / ".gologin_token.dpapi"

_PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_TOKEN_QUERY_RE = re.compile(r"([?&](?:token|api_?key)=)[^&\s'\"<>]+", re.I)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.I)


# ------------------------------------------------------------------ Exceptions
class GoLoginError(GPMError):
    """Base error for GoLogin provider (inherits GPMError for worker compatibility)."""


class GoLoginAuthError(GoLoginError):
    """Invalid, missing, or expired GoLogin API token."""


class GoLoginProfileNotFoundError(GoLoginError):
    """Requested GoLogin profile ID does not exist."""


class GoLoginProfileInUseError(GoLoginError):
    """Profile is already locked/running in an active session."""


class GoLoginLaunchTimeoutError(GoLoginError):
    """Profile failed to launch or expose CDP within timeout."""


# -------------------------------------------------------------- Secret Redaction
def redact_secret(text: str, token: str = "") -> str:
    """Scrub API tokens, Bearer headers, and WebSocket token query parameters."""
    out = str(text or "")
    if token and len(token) >= 6:
        out = out.replace(token, "[REDACTED]")
    out = _TOKEN_QUERY_RE.sub(r"\1[REDACTED]", out)
    out = _BEARER_RE.sub(r"\1[REDACTED]", out)
    return out


def validate_profile_id(profile_id: str) -> str:
    pid = str(profile_id or "").strip()
    if not _PROFILE_ID_RE.fullmatch(pid):
        raise GoLoginError("Profile ID GoLogin không hợp lệ (chỉ cho phép chữ, số, '-' và '_', dài 8–64 ký tự).")
    return pid


# ----------------------------------------------------- OS-Protected Token Store
class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_protect(raw: bytes) -> bytes:
    if os.name != "nt":
        return b"B64:" + base64.b64encode(raw)
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DATA_BLOB(len(raw), buf)
    blob_out = _DATA_BLOB()
    if not crypt32.CryptProtectData(
        ctypes.byref(blob_in), "K2D_GOLOGIN_TOKEN", None, None, None, 0x01, ctypes.byref(blob_out)
    ):
        raise OSError("Windows DPAPI CryptProtectData failed")
    try:
        return b"DPAPI:" + ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    if data.startswith(b"B64:"):
        return base64.b64decode(data[4:])
    if not data.startswith(b"DPAPI:") or os.name != "nt":
        return b""
    enc = data[6:]
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(enc, len(enc))
    blob_in = _DATA_BLOB(len(enc), buf)
    blob_out = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out)
    ):
        return b""
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


class TokenStore:
    """Secure local storage for the GoLogin API token using Windows DPAPI."""

    def __init__(self, path: Path | None = None):
        self.path = path or SECRET_FILE
        self._lock = threading.Lock()

    def save(self, token: str) -> None:
        tok = (token or "").strip()
        with self._lock:
            if not tok:
                try:
                    self.path.unlink(missing_ok=True)
                except OSError:
                    pass
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            protected = _dpapi_protect(tok.encode("utf-8"))
            self.path.write_bytes(protected)

    def load(self) -> str:
        with self._lock:
            if not self.path.exists():
                return ""
            try:
                raw = _dpapi_unprotect(self.path.read_bytes())
                return raw.decode("utf-8").strip()
            except Exception:
                return ""

    def has_token(self) -> bool:
        return bool(self.load())


TOKEN_STORE = TokenStore()


# ------------------------------------------------------------------ Data Models
@dataclass
class GoLoginProfile:
    id: str
    name: str
    os: str = ""
    browser_type: str = "chrome"
    status: str = "Sẵn sàng"
    proxy_mode: str = "none"
    proxy_host: str = ""
    proxy_port: str = ""
    notes: str = ""
    updated_at: str = ""

    @property
    def proxy_summary(self) -> str:
        if not self.proxy_mode or self.proxy_mode == "none":
            return ""
        if self.proxy_host:
            return f"{self.proxy_mode}://{self.proxy_host}:{self.proxy_port}" if self.proxy_port else f"{self.proxy_mode}://{self.proxy_host}"
        return self.proxy_mode


@dataclass
class GoLoginSession:
    profile_id: str
    task_id: str
    cdp_url: str
    ws_url: str = ""
    pid: int = 0
    mode: str = "local"
    started_at: float = field(default_factory=time.time)
    stopped: bool = False


# --------------------------------------------------------------- Provider Class
class GoLoginProvider:
    """Thread-safe GoLogin provider implementing full profile & CDP lifecycle.

    Exposes both PEP-8 and camelCase lifecycle aliases requested by spec:
    - connect()
    - get_profiles() / getProfiles()
    - launch_profile() / launchProfile() / start()
    - connect_automation() / connectAutomation()
    - stop_profile() / stopProfile() / stop()
    - disconnect()
    """

    def __init__(
        self,
        token: str = "",
        local_url: str = GOLOGIN_LOCAL_DEFAULT,
        mode: str = "local",
        api_base: str = GOLOGIN_API_BASE,
        token_store: TokenStore | None = None,
        timeout: int = 60,
    ):
        self._token_override = (token or "").strip()
        self.local_url = (local_url or GOLOGIN_LOCAL_DEFAULT).rstrip("/")
        self.mode = mode if mode in ("local", "cloud") else "local"
        self.api_base = api_base.rstrip("/")
        self._store = token_store or TOKEN_STORE
        self.timeout = timeout
        self._lock = threading.RLock()
        self._sessions: dict[str, GoLoginSession] = {}
        self._launching: set[str] = set()
        self._connected = False

    def configure(self, token: str | None = None, local_url: str | None = None, mode: str | None = None) -> None:
        with self._lock:
            if token is not None:
                self._token_override = token.strip()
            if local_url is not None and local_url.strip():
                self.local_url = local_url.strip().rstrip("/")
            if mode in ("local", "cloud"):
                self.mode = mode

    def _get_token(self) -> str:
        return self._token_override or self._store.load()

    def _cloud_headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _local_headers(self, token: str) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        if token:
            h["Authorization"] = f"Bearer {token}"
        return h

    def _check_local_ready(self, token: str) -> bool:
        try:
            r = requests.get(f"{self.local_url}/", headers=self._local_headers(token), timeout=(2, 3))
            return r.status_code < 500
        except requests.RequestException:
            return False

    # ------------------------------------------------------------- 1. connect()
    def connect(self, token: str | None = None, local_url: str | None = None, mode: str | None = None) -> dict:
        """Validate GoLogin API token via GET /browser/v2?page=1 and check local API readiness."""
        if token is not None or local_url is not None or mode is not None:
            self.configure(token=token, local_url=local_url, mode=mode)
        tok = self._get_token()
        if not tok:
            self._connected = False
            raise GoLoginAuthError("Chưa cấu hình GoLogin API Token. Hãy nhập token trong mục Cấu hình GoLogin.")
        try:
            r = requests.get(
                f"{self.api_base}/browser/v2",
                params={"page": 1},
                headers=self._cloud_headers(tok),
                timeout=(5, 12),
            )
        except requests.Timeout as e:
            self._connected = False
            raise GoLoginError("Hết thời gian kết nối tới GoLogin API (timeout).") from e
        except requests.RequestException as e:
            self._connected = False
            raise GoLoginError(f"Không kết nối được GoLogin API: {redact_secret(str(e), tok)}") from e

        if r.status_code in (401, 403):
            self._connected = False
            raise GoLoginAuthError("GoLogin API Token không hợp lệ hoặc đã hết hạn (HTTP 401/403).")
        if not r.ok:
            self._connected = False
            raise GoLoginError(f"GoLogin API báo lỗi HTTP {r.status_code}: {redact_secret(r.text[:160], tok)}")

        try:
            body = r.json()
        except ValueError as e:
            self._connected = False
            raise GoLoginError("Phản hồi từ GoLogin API không đúng định dạng JSON.") from e

        total = int(body.get("allProfilesCount") or len(body.get("profiles") or []))
        local_ready = self._check_local_ready(tok) if self.mode == "local" else True
        self._connected = True
        return {
            "ok": True,
            "total_profiles": total,
            "mode": self.mode,
            "local_ready": local_ready,
            "local_url": self.local_url,
        }

    # -------------------------------------------------------- 2. get_profiles()
    def get_profiles(self, search: str = "", max_pages: int = 20) -> list[GoLoginProfile]:
        """Fetch existing GoLogin profiles across paginated /browser/v2 responses (30/page)."""
        tok = self._get_token()
        if not tok:
            raise GoLoginAuthError("Chưa cấu hình GoLogin API Token.")
        out: list[GoLoginProfile] = []
        seen: set[str] = set()
        s = requests.Session()
        s.headers.update(self._cloud_headers(tok))
        try:
            for page in range(1, max_pages + 1):
                params: dict = {"page": page}
                if search.strip():
                    params["search"] = search.strip()
                try:
                    r = s.get(f"{self.api_base}/browser/v2", params=params, timeout=(5, 15))
                except requests.Timeout as e:
                    raise GoLoginError("Quá thời gian tải danh sách profile GoLogin.") from e
                except requests.RequestException as e:
                    raise GoLoginError(f"Lỗi tải profile GoLogin: {redact_secret(str(e), tok)}") from e

                if r.status_code in (401, 403):
                    raise GoLoginAuthError("GoLogin API Token không hợp lệ hoặc đã hết hạn.")
                if not r.ok:
                    raise GoLoginError(f"GoLogin API lỗi HTTP {r.status_code}: {redact_secret(r.text[:160], tok)}")

                data = r.json()
                raw_list = data.get("profiles") or []
                total = int(data.get("allProfilesCount") or 0)
                with self._lock:
                    running_ids = set(self._sessions.keys())

                for p in raw_list:
                    pid = str(p.get("id") or "").strip()
                    if not pid or pid in seen:
                        continue
                    seen.add(pid)
                    px = p.get("proxy") if isinstance(p.get("proxy"), dict) else {}
                    api_st = "Đang chạy" if pid in running_ids else (
                        "Đang đồng bộ" if p.get("isRunning") else "Sẵn sàng"
                    )
                    out.append(GoLoginProfile(
                        id=pid,
                        name=str(p.get("name") or pid),
                        os=str(p.get("os") or ""),
                        browser_type=str(p.get("browserType") or "chrome"),
                        status=api_st,
                        proxy_mode=str(px.get("mode") or "none"),
                        proxy_host=str(px.get("host") or ""),
                        proxy_port=str(px.get("port") or ""),
                        notes=str(p.get("notes") or "")[:120],
                        updated_at=str(p.get("updatedAt") or p.get("createdAt") or "")[:19].replace("T", " "),
                    ))
                if not raw_list or (total and len(out) >= total) or len(raw_list) < 30:
                    break
        finally:
            s.close()
        return out

    getProfiles = get_profiles

    # ------------------------------------------------------ 3. launch_profile()
    @staticmethod
    def _normalize_cdp_url(raw_url: str, port: int | str | None = None) -> tuple[str, str]:
        """Return (cdp_http_or_ws_url, raw_ws_url) compatible with Playwright connect_over_cdp()."""
        ws = (raw_url or "").strip()
        if not ws and port:
            return f"http://127.0.0.1:{port}", ""
        if ws.startswith("ws://"):
            # Playwright connect_over_cdp works reliably with http://127.0.0.1:PORT on local Orbita
            host_port = ws[5:].split("/", 1)[0]
            return f"http://{host_port}", ws
        if ws.startswith("wss://"):
            return ws, ws
        if ws and not ws.startswith(("http://", "https://")):
            return f"http://{ws}", ""
        return ws, ""

    def _verify_cloud_profile(self, profile_id: str, token: str) -> None:
        try:
            r = requests.get(
                f"{self.api_base}/browser/{profile_id}",
                headers=self._cloud_headers(token),
                timeout=(5, 12),
            )
        except requests.Timeout as e:
            raise GoLoginLaunchTimeoutError("Quá thời gian kiểm tra profile GoLogin Cloud.") from e
        except requests.RequestException as e:
            raise GoLoginError(f"Không kiểm tra được profile GoLogin: {redact_secret(str(e), token)}") from e
        if r.status_code in (401, 403):
            raise GoLoginAuthError("GoLogin API Token không hợp lệ.")
        if r.status_code == 404:
            raise GoLoginProfileNotFoundError(f"Không tìm thấy GoLogin profile '{profile_id}'.")
        if not r.ok:
            raise GoLoginError(f"GoLogin Cloud lỗi HTTP {r.status_code}: {redact_secret(r.text[:160], token)}")

    def launch_profile(self, profile_id: str, task_id: str = "") -> StartResult:
        """Launch an existing GoLogin profile with per-profile concurrency lock."""
        pid = validate_profile_id(profile_id)
        tok = self._get_token()

        # Prevent conflicting concurrent starts of the same profile
        with self._lock:
            if pid in self._sessions or pid in self._launching:
                existing = self._sessions.get(pid)
                owner = f" (task: {existing.task_id})" if existing and existing.task_id else ""
                raise GoLoginProfileInUseError(
                    f"GoLogin profile '{pid}' đang chạy ở phiên khác{owner}. Hãy đợi phiên trước kết thúc hoặc bấm Stop."
                )
            self._launching.add(pid)

        try:
            if self.mode == "cloud":
                if not tok:
                    raise GoLoginAuthError("Chế độ GoLogin Cloud yêu cầu API Token.")
                self._verify_cloud_profile(pid, tok)
                cdp_url = f"{GOLOGIN_CLOUD_BASE}?token={tok}&profile={pid}"
                session = GoLoginSession(
                    profile_id=pid,
                    task_id=task_id,
                    cdp_url=cdp_url,
                    ws_url=cdp_url,
                    pid=0,
                    mode="cloud",
                )
                with self._lock:
                    self._sessions[pid] = session
                return StartResult(profile_id=pid, cdp_url=cdp_url, pid=0)

            # Local GoLogin Desktop (Orbita) API on port 36912
            payload = {"profileId": pid, "sync": True}
            headers = self._local_headers(tok)
            resp = None
            last_err: Exception | None = None
            for endpoint in ("/browser/start-profile", "/browser/start"):
                try:
                    r = requests.post(f"{self.local_url}{endpoint}", json=payload, headers=headers, timeout=self.timeout)
                    if r.status_code == 404 and endpoint == "/browser/start-profile":
                        continue
                    resp = r
                    break
                except requests.Timeout as e:
                    last_err = e
                    raise GoLoginLaunchTimeoutError(
                        f"Quá thời gian khởi chạy GoLogin profile '{pid}' (>{self.timeout}s)."
                    ) from e
                except requests.RequestException as e:
                    last_err = e
                    break

            if resp is None:
                msg = redact_secret(str(last_err or "Không có phản hồi"), tok)
                raise GoLoginError(
                    f"Không kết nối được GoLogin Desktop Local API ({self.local_url}). "
                    f"Hãy đảm bảo ứng dụng GoLogin Desktop đang mở. Chi tiết: {msg}"
                )

            if resp.status_code in (401, 403):
                raise GoLoginAuthError("GoLogin Local API từ chối xác thực (HTTP 401/403). Kiểm tra lại API Token.")
            if resp.status_code == 404:
                raise GoLoginProfileNotFoundError(f"Không tìm thấy GoLogin profile '{pid}'.")
            if resp.status_code == 409:
                raise GoLoginProfileInUseError(f"GoLogin profile '{pid}' đang được mở sẵn trong GoLogin Desktop.")
            if not resp.ok:
                err_txt = redact_secret(resp.text[:220], tok)
                low = err_txt.lower()
                if "already running" in low or "in use" in low:
                    raise GoLoginProfileInUseError(f"GoLogin profile '{pid}' đang chạy sẵn trong GoLogin Desktop.")
                if "not found" in low:
                    raise GoLoginProfileNotFoundError(f"Không tìm thấy GoLogin profile '{pid}'.")
                raise GoLoginError(f"GoLogin khởi chạy thất bại (HTTP {resp.status_code}): {err_txt}")

            try:
                data = resp.json()
            except ValueError as e:
                raise GoLoginError("GoLogin Local API trả về dữ liệu không phải JSON.") from e

            raw_ws = str(data.get("wsUrl") or data.get("remoteDebuggingAddress") or "").strip()
            port = data.get("port")
            cdp_url, ws_url = self._normalize_cdp_url(raw_ws, port)
            if not cdp_url:
                raise GoLoginError(f"GoLogin không trả về cổng CDP/wsUrl cho profile '{pid}'.")

            proc_pid = int(data.get("pid") or 0)
            session = GoLoginSession(
                profile_id=pid,
                task_id=task_id,
                cdp_url=cdp_url,
                ws_url=ws_url,
                pid=proc_pid,
                mode="local",
            )
            with self._lock:
                self._sessions[pid] = session
            return StartResult(profile_id=pid, cdp_url=cdp_url, pid=proc_pid)
        finally:
            with self._lock:
                self._launching.discard(pid)

    launchProfile = launch_profile

    def start(self, profile_id: str, task_id: str = "", **_kw) -> StartResult:
        """Drop-in adapter signature matching GPMClient.start / LocalBrowser.start."""
        return self.launch_profile(profile_id, task_id=task_id)

    # -------------------------------------------------- 4. connect_automation()
    def connect_automation(
        self,
        browser_endpoint: str,
        log: Callable[[str], None] = print,
        upload_url: str | None = None,
    ):
        """Attach the existing Playwright TikTokSession to the GoLogin CDP endpoint."""
        from .tiktok_uploader import UPLOAD_URL, TikTokSession
        return TikTokSession(browser_endpoint, log=log, upload_url=upload_url or UPLOAD_URL)

    connectAutomation = connect_automation

    # -------------------------------------------------------- 5. stop_profile()
    def stop_profile(self, profile_id: str, force: bool = False) -> bool:
        """Stop & sync a running GoLogin profile safely (idempotent — prevents double-stop)."""
        pid = str(profile_id or "").strip()
        if not pid:
            return False

        with self._lock:
            sess = self._sessions.get(pid)
            if sess is None:
                if not force:
                    return False
                mode = self.mode
            else:
                if sess.stopped:
                    return False
                sess.stopped = True
                mode = sess.mode

        tok = self._get_token()
        try:
            if mode == "local":
                headers = self._local_headers(tok)
                for endpoint in ("/browser/stop-profile", "/browser/stop"):
                    try:
                        r = requests.post(
                            f"{self.local_url}{endpoint}",
                            json={"profileId": pid},
                            headers=headers,
                            timeout=(4, 15),
                        )
                        if r.status_code == 404 and endpoint == "/browser/stop-profile":
                            continue
                        break
                    except requests.RequestException:
                        break
            return True
        finally:
            with self._lock:
                self._sessions.pop(pid, None)
                self._launching.discard(pid)

    stopProfile = stop_profile

    def stop(self, profile_id: str) -> None:
        """Drop-in adapter signature matching GPMClient.stop / LocalBrowser.stop."""
        self.stop_profile(profile_id)

    # ---------------------------------------------------------- 6. disconnect()
    def disconnect(self) -> int:
        """Stop all active GoLogin sessions managed by this provider and release locks."""
        with self._lock:
            pids = list(self._sessions.keys())
        stopped = 0
        for pid in pids:
            if self.stop_profile(pid):
                stopped += 1
        with self._lock:
            self._connected = False
        return stopped

    def is_running(self, profile_id: str) -> bool:
        with self._lock:
            sess = self._sessions.get(profile_id)
            return bool(sess and not sess.stopped)

    def active_sessions(self) -> dict[str, GoLoginSession]:
        with self._lock:
            return dict(self._sessions)


# Shared process-wide provider instance so concurrent workers & UI share session locks
GOLOGIN = GoLoginProvider()
