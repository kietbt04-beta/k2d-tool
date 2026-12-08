"""Client cho Local API của GPM (Global v1 & VN v3) và Orbita (GoLogin Local API)."""
from __future__ import annotations

from dataclasses import dataclass
import time

import requests


class GPMError(RuntimeError):
    pass


@dataclass
class GPMProfile:
    id: str
    name: str
    proxy: str = ""
    group_id: str = ""
    note: str = ""


@dataclass
class StartResult:
    profile_id: str
    cdp_url: str          # http://127.0.0.1:PORT - dùng cho Playwright connect_over_cdp
    driver_path: str = ""
    pid: int = 0          # PID tiến trình trình duyệt (để nhúng cửa sổ vào Màn hình theo dõi)
    hwnd: int = 0


class GPMClient:
    def __init__(self, base_url: str, flavor: str = "global", timeout: int = 60):
        self.base = base_url.rstrip("/")
        self.flavor = flavor
        self.timeout = timeout
        self.api = f"{self.base}/api/v1" if flavor == "global" else f"{self.base}/api/v3"
        self.s = requests.Session()

    # ------------------------------------------------------------------ http
    def _get(self, path: str, params: dict | None = None) -> dict:
        try:
            r = self.s.get(f"{self.api}/{path}", params=params, timeout=self.timeout)
            r.raise_for_status()
            body = r.json()
        except requests.RequestException as e:
            raise GPMError(f"Không kết nối được GPM ({self.api}): {e}") from e
        if not body.get("success", False):
            raise GPMError(f"GPM báo lỗi: {body.get('message') or body}")
        return body

    def _post(self, path: str, payload: dict) -> dict:
        try:
            r = self.s.post(f"{self.api}/{path}", json=payload, timeout=self.timeout)
            r.raise_for_status()
            body = r.json()
        except requests.RequestException as e:
            raise GPMError(f"Không kết nối được GPM ({self.api}): {e}") from e
        if not body.get("success", False):
            raise GPMError(f"GPM báo lỗi: {body.get('message') or body}")
        return body

    # -------------------------------------------------------------- profiles
    def ping(self) -> bool:
        try:
            self._get("profiles", {"page": 1, "per_page": 1})
            return True
        except GPMError:
            return False

    def list_profiles(self, search: str = "") -> list[GPMProfile]:
        out: list[GPMProfile] = []
        page = 1
        while True:
            body = self._get("profiles", {"page": page, "per_page": 100, "search": search})
            data = body.get("data")
            if isinstance(data, dict):
                items = data.get("data", [])
                last = data.get("last_page", page)
            else:
                items = data or []
                pag = body.get("pagination") or {}
                last = pag.get("total_page", page)
            for p in items:
                out.append(GPMProfile(
                    id=str(p.get("id")),
                    name=p.get("name", ""),
                    proxy=p.get("raw_proxy", "") or "",
                    group_id=str(p.get("group_id") or ""),
                    note=p.get("note", "") or "",
                ))
            if page >= int(last or 1) or not items:
                break
            page += 1
        return out

    def start(self, profile_id: str, window_scale: float = 0.6,
              window_pos: str | None = None, window_size: str | None = None) -> StartResult:
        params: dict = {"window_scale": window_scale}
        if self.flavor == "global":
            params["remote_debugging_port"] = 0
        if window_pos:
            params["window_pos"] = window_pos
        if window_size:
            params["window_size"] = window_size
        data = None
        for attempt in range(3):
            try:
                data = self._get(f"profiles/start/{profile_id}", params)["data"]
                break
            except GPMError as e:
                msg = str(e)
                if "ProfileInUse" in msg:
                    raise GPMError("Profile đang được mở trong GPM. Hãy bấm Đóng profile đó trong GPM rồi chạy lại.") from e
                if "IO_SharingViolation_File" in msg and attempt < 2:
                    # Chrome vừa đóng chưa nhả kịp file DevToolsActivePort -> đợi 1.5s rồi thử lại
                    time.sleep(1.5)
                    continue
                raise
        if data.get("remote_debugging_port"):
            addr = f"127.0.0.1:{data['remote_debugging_port']}"
        else:
            addr = data.get("remote_debugging_address", "")
        if not addr:
            raise GPMError(f"GPM không trả về cổng debug cho profile {profile_id}: {data}")
        if not addr.startswith("http"):
            addr = "http://" + addr
        info = data.get("addition_info") or {}
        return StartResult(profile_id=profile_id, cdp_url=addr, driver_path=data.get("driver_path", ""),
                           pid=int(info.get("process_id") or 0), hwnd=int(info.get("window_handle") or 0))

    def stop(self, profile_id: str) -> None:
        path = f"profiles/stop/{profile_id}" if self.flavor == "global" else f"profiles/close/{profile_id}"
        try:
            self._get(path)
        except GPMError:
            pass

    def default_browser_version(self) -> str:
        body = self._get("profiles", {"page": 1, "per_page": 1})
        data = body.get("data")
        items = data.get("data", []) if isinstance(data, dict) else (data or [])
        if items:
            return (items[0].get("browser") or {}).get("version", "")
        return ""

    def create_profile(self, name: str, raw_proxy: str = "", browser_version: str = "") -> GPMProfile:
        if self.flavor == "global":
            version = browser_version or self.default_browser_version()
            if not version:
                raise GPMError("Chưa có profile mẫu để lấy phiên bản trình duyệt; hãy tạo 1 profile trong GPM trước.")
            payload = {"name": name, "group_id": None, "raw_proxy": raw_proxy or None, "browser_type": 1,
                       "browser_version": version, "os_type": 1, "timezone_base_on_ip": True,
                       "is_language_base_on_ip": True}
            d = self._post("profiles/create", payload)["data"]
            return GPMProfile(id=str(d.get("id")), name=d.get("name", name), proxy=d.get("raw_proxy", "") or "")
        # GPM VN v3
        payload = {"profile_name": name, "group_name": "All", "raw_proxy": raw_proxy or ""}
        d = self._post("profiles/create", payload)["data"]
        return GPMProfile(id=str(d.get("id")), name=d.get("name", name), proxy=d.get("raw_proxy", "") or "")

    def update_profile(self, profile_id: str, name: str | None = None, raw_proxy: str | None = None,
                       note: str | None = None) -> None:
        """Đồng bộ cập nhật tên profile / proxy / note sang GPM."""
        payload: dict = {}
        if name is not None:
            payload["name" if self.flavor == "global" else "profile_name"] = name
        if raw_proxy is not None:
            payload["raw_proxy"] = raw_proxy
        if note is not None:
            payload["note"] = note
        if not payload:
            return
        self._post(f"profiles/update/{profile_id}", payload)

    def delete_profile(self, profile_id: str, hard: bool = False) -> None:
        if self.flavor == "global":
            self._get(f"profiles/delete/{profile_id}", {"mode": "hard" if hard else "soft"})
        else:
            self._get(f"profiles/delete/{profile_id}", {"mode": 2 if hard else 1})


class OrbitaClient:
    """Client cho GoLogin / Orbita Local API (mặc định http://127.0.0.1:36912)."""

    def __init__(self, base_url: str = "http://127.0.0.1:36912", token: str = "", timeout: int = 60):
        self.base = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.s = requests.Session()
        if token:
            self.s.headers["Authorization"] = f"Bearer {token}"

    def start(self, profile_id: str, **_kw) -> StartResult:
        try:
            r = self.s.post(f"{self.base}/browser/start-profile",
                            json={"profileId": profile_id, "sync": True}, timeout=self.timeout)
            r.raise_for_status()
            data = r.json()
        except requests.RequestException as e:
            raise GPMError(f"Không kết nối được Orbita/GoLogin ({self.base}): {e}") from e
        ws = data.get("wsUrl") or data.get("remoteDebuggingAddress") or ""
        port = data.get("port")
        if port and not ws:
            ws = f"http://127.0.0.1:{port}"
        if not ws:
            raise GPMError(f"Orbita không trả về cổng debug: {data}")
        if ws.startswith("ws://"):
            # convert ws://127.0.0.1:PORT/devtools/... -> http://127.0.0.1:PORT
            ws = "http://" + ws[5:].split("/", 1)[0]
        return StartResult(profile_id=profile_id, cdp_url=ws, pid=int(data.get("pid") or 0))

    def stop(self, profile_id: str) -> None:
        try:
            self.s.post(f"{self.base}/browser/stop-profile", json={"profileId": profile_id}, timeout=15)
        except Exception:
            pass
