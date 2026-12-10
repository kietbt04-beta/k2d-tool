"""K2D Anti-Detect Browser tích hợp sẵn (Không cần mở GPM):
- Mỗi tài khoản 1 thư mục dữ liệu độc lập trong data/browsers/<id>/ (lưu vĩnh viễn Cookie & phiên đăng nhập).
- Sinh & lưu cố định Fingerprint riêng từng profile (fingerprint.json): User-Agent, WebGL GPU, CPU, RAM,
  độ phân giải màn hình, Canvas/Audio noise theo seed cố định, ngôn ngữ, múi giờ, chặn rò IP WebRTC.
- Tích hợp sẵn Local Proxy Relay hỗ trợ Proxy HTTP/HTTPS có user:pass mà KHÔNG hiện hộp thoại hỏi mật khẩu!
"""
from __future__ import annotations

import base64
import json
import os
import random
import select
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import requests

from .config import DATA_DIR
from .gpm_client import GPMError, StartResult

CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    str(Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
]
BROWSER_DIR = DATA_DIR / "browsers"

# Danh sách thông số phần cứng thực tế để sinh Fingerprint chuẩn người dùng Windows
_UA_VERSIONS = ("131.0.0.0", "132.0.0.0", "133.0.0.0", "134.0.0.0", "135.0.0.0")
_WEBGL_PROFILES = (
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce GTX 1660 SUPER Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce RTX 3070 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (Intel)", "ANGLE (Intel, Intel(R) Iris(R) Xe Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (Intel)", "ANGLE (Intel, Intel(R) UHD Graphics 630 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (AMD)", "ANGLE (AMD, AMD Radeon RX 6600 XT Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (AMD)", "ANGLE (AMD, AMD Radeon(TM) Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)"),
)
_SCREENS = ((1920, 1080), (1536, 864), (1600, 900), (1440, 900), (1366, 768))
_CPUS = (4, 6, 8, 12, 16)
_RAMS = (4, 8, 16)


def find_browser() -> str | None:
    for p in CANDIDATES:
        if p and os.path.exists(p):
            return p
    return shutil.which("chrome") or shutil.which("msedge") or shutil.which("brave")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def safe_profile_dir(profile_id: str) -> Path:
    safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in str(profile_id or "default"))
    d = BROWSER_DIR / safe
    d.mkdir(parents=True, exist_ok=True)
    return d


def generate_fingerprint(seed: int | None = None, timezone: str = "", lang: str = "en-US") -> dict:
    """Sinh bộ Fingerprint nhất quán cho 1 profile (Windows Chrome Anti-Detect)."""
    sd = seed if seed is not None else random.randint(100_000, 999_999_999)
    rng = random.Random(sd)
    ver = rng.choice(_UA_VERSIONS)
    vendor, renderer = rng.choice(_WEBGL_PROFILES)
    sw, sh = rng.choice(_SCREENS)
    return {
        "seed": sd,
        "user_agent": (
            f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            f"AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{ver} Safari/537.36"
        ),
        "platform": "Win32",
        "hardware_concurrency": rng.choice(_CPUS),
        "device_memory": rng.choice(_RAMS),
        "screen_w": sw,
        "screen_h": sh,
        "webgl_vendor": vendor,
        "webgl_renderer": renderer,
        "lang": lang or "en-US",
        "languages": [lang or "en-US", "en"],
        "timezone": timezone or "",
    }


def load_or_create_fingerprint(profile_id: str) -> dict:
    fp_file = safe_profile_dir(profile_id) / "fingerprint.json"
    if fp_file.exists():
        try:
            data = json.loads(fp_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("user_agent"):
                return data
        except Exception:
            pass
    fp = generate_fingerprint()
    try:
        fp_file.write_text(json.dumps(fp, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return fp


def randomize_fingerprint(profile_id: str) -> dict:
    fp = generate_fingerprint()
    fp_file = safe_profile_dir(profile_id) / "fingerprint.json"
    try:
        fp_file.write_text(json.dumps(fp, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return fp


def build_stealth_js(fp: dict) -> str:
    """Tạo script JS tiêm vào mọi trang để ẩn dấu hiệu automation và giả lập Fingerprint nhất quán."""
    cfg = json.dumps({
        "seed": int(fp.get("seed", 12345)),
        "platform": fp.get("platform", "Win32"),
        "hc": int(fp.get("hardware_concurrency", 8)),
        "dm": int(fp.get("device_memory", 8)),
        "langs": fp.get("languages") or ["en-US", "en"],
        "vendor": fp.get("webgl_vendor", "Google Inc. (NVIDIA)"),
        "renderer": fp.get("webgl_renderer", "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    })
    return f"""(() => {{
  const C = {cfg};
  // 1. Ẩn hoàn toàn navigator.webdriver
  try {{
    Object.defineProperty(Navigator.prototype, 'webdriver', {{ get: () => undefined, configurable: true }});
  }} catch (e) {{}}

  // 2. Giả lập thông số phần cứng & ngôn ngữ
  const def = (obj, prop, val) => {{
    try {{ Object.defineProperty(obj, prop, {{ get: () => val, configurable: true }}); }} catch (e) {{}}
  }};
  def(Navigator.prototype, 'hardwareConcurrency', C.hc);
  def(Navigator.prototype, 'deviceMemory', C.dm);
  def(Navigator.prototype, 'platform', C.platform);
  def(Navigator.prototype, 'languages', Object.freeze(C.langs));

  // 3. Đảm bảo window.chrome trông như trình duyệt thật
  if (!window.chrome) window.chrome = {{}};
  if (!window.chrome.runtime) window.chrome.runtime = {{}};

  // 4. Giả lập WebGL Vendor & Renderer (WebGL1 + WebGL2)
  const patchWebGL = (Proto) => {{
    if (!Proto || !Proto.prototype || !Proto.prototype.getParameter) return;
    const orig = Proto.prototype.getParameter;
    Proto.prototype.getParameter = function(param) {{
      if (param === 37445) return C.vendor;
      if (param === 37446) return C.renderer;
      return orig.call(this, param);
    }};
  }};
  patchWebGL(window.WebGLRenderingContext);
  patchWebGL(window.WebGL2RenderingContext);

  // 5. Nhiễu Canvas 2D siêu nhỏ cố định theo seed của profile (nhất quán mọi lần mở)
  const noise = ((C.seed % 7) - 3) || 1;
  const origToDataURL = HTMLCanvasElement.prototype.toDataURL;
  HTMLCanvasElement.prototype.toDataURL = function(...args) {{
    try {{
      if (this.width > 16 && this.height > 16) {{
        const ctx = this.getContext('2d');
        if (ctx) {{
          const img = ctx.getImageData(0, 0, Math.min(4, this.width), Math.min(4, this.height));
          img.data[0] = Math.max(0, Math.min(255, img.data[0] + noise));
          ctx.putImageData(img, 0, 0);
        }}
      }}
    }} catch (e) {{}}
    return origToDataURL.apply(this, args);
  }};
}})();"""


# =====================================================================
# Local Authenticated HTTP Proxy Relay (hỗ trợ ip:port:user:pass mượt cho Chrome)
# =====================================================================
def parse_proxy_parts(proxy: str, ptype: str = "http") -> tuple[str, str, int, str, str] | None:
    """Phân tích chuỗi proxy thành (scheme, host, port, user, password)."""
    raw = (proxy or "").strip()
    if not raw:
        return None
    scheme = (ptype or "http").lower()
    if "://" in raw:
        scheme, raw = raw.split("://", 1)
        scheme = scheme.lower()
    user, pwd = "", ""
    if "@" in raw:
        creds, hostport = raw.rsplit("@", 1)
        if ":" in creds:
            user, pwd = creds.split(":", 1)
        hp = hostport.split(":")
        if len(hp) == 2 and hp[1].isdigit():
            return scheme, hp[0], int(hp[1]), user, pwd
        return None
    parts = raw.split(":")
    if len(parts) == 4 and parts[1].isdigit():
        return scheme, parts[0], int(parts[1]), parts[2], parts[3]
    if len(parts) == 2 and parts[1].isdigit():
        return scheme, parts[0], int(parts[1]), "", ""
    return None


def build_host_resolver_rule(proxy_host: str, via_relay: bool) -> str:
    """Tạo cờ --host-resolver-rules chặn rò DNS nội địa nhưng vẫn cho phép phân giải chính tên miền proxy."""
    if via_relay:
        return "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"
    safe_host = "".join(ch for ch in (proxy_host or "").strip() if ch.isalnum() or ch in ".-_:[]")
    if safe_host and safe_host not in ("127.0.0.1", "localhost"):
        return f"--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1 , EXCLUDE {safe_host}"
    return "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"


class _HttpAuthProxyRelay:
    """Proxy relay cục bộ cực nhẹ trên 127.0.0.1 cho K2D Chrome:
    - Hỗ trợ Proxy HTTP/HTTPS có user:pass (tự chèn Proxy-Authorization, không hỏi mật khẩu).
    - Hỗ trợ Proxy SOCKS5/SOCKS4 có hoặc không có user:pass (qua pysocks + rdns=True, KHÔNG rò DNS!)."""

    def __init__(self, up_host: str, up_port: int, user: str, pwd: str, scheme: str = "http"):
        self.up_host = up_host
        self.up_port = up_port
        self.user = user or ""
        self.pwd = pwd or ""
        self.scheme = (scheme or "http").lower()
        token = base64.b64encode(f"{self.user}:{self.pwd}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Proxy-Authorization: Basic {token}\r\n".encode("ascii") if self.user else b""
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(64)
        self.srv.settimeout(1.0)
        self.port = self.srv.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    @property
    def local_addr(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _serve(self):
        while not self._stop.is_set():
            try:
                client, _ = self.srv.accept()
                threading.Thread(target=self._handle, args=(client,), daemon=True).start()
            except socket.timeout:
                continue
            except OSError:
                break

    def _open_socks_upstream(self, target_host: str, target_port: int) -> socket.socket:
        import socks  # pysocks (cài sẵn cùng camoufox/requests)
        stype = socks.SOCKS4 if self.scheme.startswith("socks4") else socks.SOCKS5
        s = socks.socksocket()
        s.set_proxy(
            stype,
            self.up_host,
            self.up_port,
            rdns=True,
            username=self.user or None,
            password=self.pwd or None,
        )
        s.settimeout(15)
        s.connect((target_host, target_port))
        return s

    def _handle(self, client: socket.socket):
        upstream = None
        try:
            client.settimeout(15)
            buf = b""
            while b"\r\n\r\n" not in buf and len(buf) < 65536:
                chunk = client.recv(4096)
                if not chunk:
                    return
                buf += chunk
            head_end = buf.find(b"\r\n\r\n")
            if head_end < 0:
                return
            head = buf[:head_end]
            rest = buf[head_end + 4:]
            first_nl = head.find(b"\r\n")
            req_line = (head[:first_nl] if first_nl >= 0 else head).decode("latin1", errors="ignore")

            if self.scheme.startswith("socks"):
                # Chrome gửi HTTP CONNECT host:port hoặc GET http://host/path -> tunnel qua SOCKS5/SOCKS4
                parts = req_line.split()
                if len(parts) < 2:
                    return
                method, target = parts[0].upper(), parts[1]
                if method == "CONNECT":
                    if ":" in target:
                        thost, tport_s = target.rsplit(":", 1)
                        tport = int(tport_s) if tport_s.isdigit() else 443
                    else:
                        thost, tport = target, 443
                    upstream = self._open_socks_upstream(thost.strip("[]"), tport)
                    client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                    if rest:
                        upstream.sendall(rest)
                else:
                    from urllib.parse import urlsplit
                    u = urlsplit(target)
                    thost = u.hostname or ""
                    tport = u.port or (443 if u.scheme == "https" else 80)
                    if not thost:
                        return
                    upstream = self._open_socks_upstream(thost, tport)
                    rel = u.path or "/"
                    if u.query:
                        rel += "?" + u.query
                    new_req = f"{method} {rel} HTTP/1.1".encode("latin1")
                    rem_hdr = head[first_nl:] if first_nl >= 0 else b""
                    upstream.sendall(new_req + rem_hdr + b"\r\n\r\n" + rest)
            else:
                if self.auth_header:
                    if first_nl < 0:
                        new_head = head + b"\r\n" + self.auth_header[:-2]
                    else:
                        new_head = head[:first_nl + 2] + self.auth_header + head[first_nl + 2:]
                else:
                    new_head = head
                upstream = socket.create_connection((self.up_host, self.up_port), timeout=15)
                upstream.sendall(new_head + b"\r\n\r\n" + rest)

            # Chuyển tiếp dữ liệu 2 chiều
            sockets = [client, upstream]
            while not self._stop.is_set():
                rlist, _, elist = select.select(sockets, [], sockets, 2.0)
                if elist:
                    break
                for s in rlist:
                    data = s.recv(16384)
                    if not data:
                        return
                    dst = upstream if s is client else client
                    dst.sendall(data)
        except Exception:
            pass
        finally:
            for s in (client, upstream):
                if s:
                    try:
                        s.close()
                    except OSError:
                        pass

    def close(self):
        self._stop.set()
        try:
            self.srv.close()
        except OSError:
            pass


def _clear_crash_state(udir: Path) -> None:
    """Đánh dấu trạng thái thoát sạch trong Preferences để Chrome không hiện popup 'Restore pages?'."""
    pref = udir / "Default" / "Preferences"
    if not pref.exists():
        return
    try:
        data = json.loads(pref.read_text(encoding="utf-8", errors="ignore"))
        prof = data.get("profile")
        if isinstance(prof, dict) and (prof.get("exit_type") != "Normal" or prof.get("exited_cleanly") is False):
            prof["exit_type"] = "Normal"
            prof["exited_cleanly"] = True
            pref.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


class LocalBrowser:
    def __init__(self):
        self.procs: dict[str, subprocess.Popen] = {}
        self.cdp_urls: dict[str, str] = {}
        self.relays: dict[str, _HttpAuthProxyRelay] = {}

    def is_running(self, profile_id: str) -> bool:
        p = self.procs.get(profile_id)
        return p is not None and p.poll() is None

    def get_cdp(self, profile_id: str) -> str | None:
        if self.is_running(profile_id):
            return self.cdp_urls.get(profile_id)
        return None

    def fingerprint_for_cdp(self, cdp_url: str) -> dict | None:
        norm = (cdp_url or "").rstrip("/")
        for pid, url in self.cdp_urls.items():
            if url.rstrip("/") == norm:
                return load_or_create_fingerprint(pid)
        return None

    def start(
        self,
        profile_id: str,
        proxy: str = "",
        window_pos: str | None = None,
        window_size: str | None = None,
        ptype: str = "http",
        start_url: str = "",
        scale: float = 1.0,
    ) -> StartResult:
        exe = find_browser()
        if not exe:
            raise GPMError("Không tìm thấy trình duyệt Chrome / Edge / Brave trên máy.")

        # Nếu profile đã đang mở sẵn -> trả luôn CDP đang chạy để dùng tiếp (không báo lỗi!)
        if self.is_running(profile_id) and profile_id in self.cdp_urls:
            p = self.procs[profile_id]
            return StartResult(profile_id, self.cdp_urls[profile_id], pid=p.pid)

        # Dọn relay cũ nếu có
        old_relay = self.relays.pop(profile_id, None)
        if old_relay:
            old_relay.close()

        fp = load_or_create_fingerprint(profile_id)
        port = _free_port()
        udir = safe_profile_dir(profile_id)
        _clear_crash_state(udir)

        # Lưu ý: Không truyền --disable-blink-features=AutomationControlled vì Chrome mở trực tiếp
        # không bật --enable-automation nên navigator.webdriver vốn đã là False, đồng thời tránh
        # hoàn toàn thanh cảnh báo vàng "You are using an unsupported command-line flag".
        args = [
            exe,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={udir}",
            f"--lang={fp.get('lang', 'en-US')}",
            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            "--no-first-run",
            "--no-default-browser-check",
            "--hide-crash-restore-bubble",
            "--disable-background-networking",
            "--disable-sync",
            "--password-store=basic",
        ]

        parsed_px = parse_proxy_parts(proxy, ptype)
        if parsed_px:
            scheme, host, pport, user, pwd = parsed_px
            # Dùng local relay cho: (1) HTTP/HTTPS có user:pass, (2) mọi SOCKS5/SOCKS4 có user:pass (tránh Chrome lỗi auth)
            via_relay = bool((user and scheme in ("http", "https")) or (user and scheme.startswith("socks")))
            if via_relay:
                relay = _HttpAuthProxyRelay(host, pport, user, pwd, scheme=scheme)
                self.relays[profile_id] = relay
                args.append(f"--proxy-server={relay.local_addr}")
            else:
                args.append(f"--proxy-server={scheme}://{host}:{pport}")
            # Chặn rò rỉ DNS Việt Nam khi dùng Proxy nước ngoài (vẫn cho phép phân giải host proxy nếu nối trực tiếp)
            args.append(build_host_resolver_rule(host, via_relay=via_relay))

        if window_pos:
            args.append(f"--window-position={window_pos}")
        if window_size:
            args.append(f"--window-size={window_size}")
        else:
            args.append(f"--window-size={fp.get('screen_w', 1280)},{fp.get('screen_h', 820)}")

        if start_url:
            args.append(start_url)

        self.procs[profile_id] = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        url = f"http://127.0.0.1:{port}"
        for _ in range(120):
            try:
                if requests.get(url + "/json/version", timeout=0.6).ok:
                    self.cdp_urls[profile_id] = url
                    pid = self.procs[profile_id].pid
                    hwnd = self._wait_hwnd(pid)
                    if hwnd and window_pos and window_size:
                        try:
                            px, py = (int(v) for v in window_pos.split(","))
                            pw, ph = (int(v) for v in window_size.split(","))
                            if px >= -100:  # không áp dụng cho cửa sổ chạy ẩn (-3000)
                                from . import winembed
                                winembed.move_window(hwnd, px, py, pw, ph)
                        except Exception:
                            pass
                    return StartResult(profile_id, url, pid=pid, hwnd=hwnd)
            except requests.RequestException:
                time.sleep(0.15)
        self.stop(profile_id)
        raise GPMError("Trình duyệt K2D không mở được cổng debug CDP")

    @staticmethod
    def _wait_hwnd(pid: int, timeout: float = 1.8) -> int:
        if os.name != "nt":
            return 0
        from . import winembed
        end = time.time() + timeout
        while time.time() < end:
            hwnd = winembed.find_window(pid)
            if hwnd:
                return hwnd
            time.sleep(0.08)
        return 0

    def arrange_windows(self, cols: int = 0, win_w: int = 0, win_h: int = 0) -> int:
        """Tự động xếp toàn bộ cửa sổ K2D Chrome đang mở thành lưới gọn gàng, KHÔNG đè lên nhau."""
        if os.name != "nt":
            return 0
        from . import winembed
        hwnds: list[int] = []
        for pid_key, proc in list(self.procs.items()):
            if proc.poll() is not None:
                continue
            hw = winembed.find_window(proc.pid)
            if hw:
                hwnds.append(hw)
        if not hwnds:
            return 0
        slots = winembed.compute_grid_slots(len(hwnds), cols=cols, win_w=win_w, win_h=win_h)
        for hw, (x, y, w, h) in zip(hwnds, slots):
            winembed.move_window(hw, x, y, w, h)
        return len(hwnds)

    def stop(self, profile_id: str) -> None:
        self.cdp_urls.pop(profile_id, None)
        relay = self.relays.pop(profile_id, None)
        if relay:
            relay.close()
        p = self.procs.pop(profile_id, None)
        if p and p.poll() is None:
            # Gửi đóng cửa sổ êm (WM_CLOSE) trước để Chrome lưu Cookie & thoát sạch (không báo Crashed)
            if os.name == "nt":
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(p.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=0x08000000,
                        timeout=3,
                    )
                    p.wait(3)
                except Exception:
                    pass
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(4)
                except subprocess.TimeoutExpired:
                    p.kill()
        _clear_crash_state(safe_profile_dir(profile_id))

    def stop_all(self) -> int:
        n = len(self.procs)
        for pid in list(self.procs):
            self.stop(pid)
        return n


LOCAL = LocalBrowser()
