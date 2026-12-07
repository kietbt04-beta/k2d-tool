"""Chế độ "Chromium": chạy Edge/Chrome cục bộ, mỗi tài khoản 1 thư mục dữ liệu riêng
(giữ đăng nhập giữa các lần chạy) và mở cổng CDP để Playwright điều khiển.
Dùng khi không muốn dùng GPM."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time

import requests

from .config import DATA_DIR
from .gpm_client import GPMError, StartResult

CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
BROWSER_DIR = DATA_DIR / "browsers"


def find_browser() -> str | None:
    for p in CANDIDATES:
        if os.path.exists(p):
            return p
    return shutil.which("chrome") or shutil.which("msedge")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LocalBrowser:
    def __init__(self):
        self.procs: dict[str, subprocess.Popen] = {}

    def start(self, profile_id: str, proxy: str = "", window_pos: str | None = None,
              window_size: str | None = None) -> StartResult:
        exe = find_browser()
        if not exe:
            raise GPMError("Không tìm thấy Chrome/Edge để chạy chế độ Chromium")
        if profile_id in self.procs and self.procs[profile_id].poll() is None:
            raise GPMError("Profile đang được mở")
        port = _free_port()
        udir = BROWSER_DIR / profile_id
        udir.mkdir(parents=True, exist_ok=True)
        args = [exe, f"--remote-debugging-port={port}", f"--user-data-dir={udir}",
                "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                "--disable-background-networking", "--disable-sync", "--lang=vi-VN"]
        if proxy:
            args.append(f"--proxy-server={proxy}")
        if window_pos:
            args.append(f"--window-position={window_pos}")
        if window_size:
            args.append(f"--window-size={window_size}")
        self.procs[profile_id] = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        url = f"http://127.0.0.1:{port}"
        for _ in range(120):
            try:
                if requests.get(url + "/json/version", timeout=0.6).ok:
                    return StartResult(profile_id, url, pid=self.procs[profile_id].pid)
            except requests.RequestException:
                time.sleep(0.15)
        self.stop(profile_id)
        raise GPMError("Trình duyệt không mở được cổng debug")

    def stop(self, profile_id: str) -> None:
        p = self.procs.pop(profile_id, None)
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()

    def stop_all(self) -> int:
        n = len(self.procs)
        for pid in list(self.procs):
            self.stop(pid)
        return n


LOCAL = LocalBrowser()
