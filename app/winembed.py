"""Nhúng cửa sổ trình duyệt (GPM/Chromium) vào khung 'Màn hình theo dõi' của K2D TOOL.
Dùng Win32 SetParent. Chỉ chạy trên Windows."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32
GWL_STYLE = -16
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetParent.restype = wintypes.HWND


def _pid_of(hwnd) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def find_window(pid: int) -> int:
    """Cửa sổ chính (hiển thị, có tiêu đề, lớn nhất) của tiến trình pid."""
    best = [0, 0]

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and _pid_of(hwnd) == pid and user32.GetWindowTextLengthW(hwnd) > 0:
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            area = (r.right - r.left) * (r.bottom - r.top)
            if area > best[1]:
                best[0], best[1] = hwnd, area
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return best[0]


def window_title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def is_window(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def embed(hwnd: int, parent_hwnd: int, w: int, h: int) -> bool:
    if not is_window(hwnd):
        return False
    style = user32.GetWindowLongW(hwnd, GWL_STYLE)
    style = (style & ~(WS_CAPTION | WS_THICKFRAME | WS_POPUP | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)) | WS_CHILD
    user32.SetWindowLongW(hwnd, GWL_STYLE, style)
    user32.SetParent(hwnd, parent_hwnd)
    user32.MoveWindow(hwnd, 0, 0, w, h, True)
    user32.ShowWindow(hwnd, 5)
    return True


def resize(hwnd: int, w: int, h: int) -> None:
    if is_window(hwnd):
        user32.MoveWindow(hwnd, 0, 0, w, h, True)


def release(hwnd: int) -> None:
    """Trả cửa sổ về desktop (khi đóng Màn hình theo dõi mà trình duyệt vẫn chạy)."""
    if not is_window(hwnd):
        return
    user32.SetParent(hwnd, 0)
    style = user32.GetWindowLongW(hwnd, GWL_STYLE)
    style = (style & ~WS_CHILD) | WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
    user32.SetWindowLongW(hwnd, GWL_STYLE, style)
    user32.MoveWindow(hwnd, 60, 60, 900, 800, True)
    user32.ShowWindow(hwnd, 5)
