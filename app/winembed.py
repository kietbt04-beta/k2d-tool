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


def work_area() -> tuple[int, int, int, int]:
    """Vùng làm việc màn hình chính (không tính thanh Taskbar): (left, top, width, height)."""
    try:
        r = wintypes.RECT()
        if user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):  # SPI_GETWORKAREA
            w = max(640, r.right - r.left)
            h = max(480, r.bottom - r.top)
            return r.left, r.top, w, h
    except Exception:
        pass
    return 0, 0, 1536, 824


def move_window(hwnd: int, x: int, y: int, w: int, h: int) -> bool:
    """Đưa cửa sổ về đúng vị trí & kích thước (x, y, w, h), tự khôi phục nếu đang phóng to/thu nhỏ."""
    if not is_window(hwnd):
        return False
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    return bool(user32.MoveWindow(hwnd, int(x), int(y), int(w), int(h), True))


def compute_grid_slots(
    count: int,
    cols: int = 0,
    win_w: int = 0,
    win_h: int = 0,
) -> list[tuple[int, int, int, int]]:
    """Tính tọa độ lưới (x, y, w, h) cho `count` cửa sổ trình duyệt sao cho gọn và KHÔNG đè lên nhau."""
    n = max(1, int(count))
    wx, wy, ww, wh = work_area()

    # Nếu người dùng tự nhập kích thước cố định (win_w / win_h)
    if win_w > 0 or win_h > 0:
        w = max(320, min(ww, int(win_w))) if win_w > 0 else max(380, ww // max(1, cols or min(n, 3)))
        c = max(1, int(cols)) if cols > 0 else max(1, ww // w)
        if cols > 0 and win_w <= 0:
            w = ww // c
        r_need = max(1, (n + c - 1) // c)
        h = max(300, min(wh, int(win_h))) if win_h > 0 else max(320, wh // min(r_need, 3))
        max_rows = max(1, wh // h)
        slots = []
        for i in range(n):
            col = i % c
            row = (i // c) % max_rows
            slots.append((wx + col * w, wy + row * h, w, h))
        return slots

    # Chế độ tự động nhỏ gọn: chiều cao = 1/2 màn hình, xếp lần lượt từ trái qua phải (0% đè nhau)
    if cols > 0:
        c = max(1, int(cols))
    else:
        max_fit = max(1, ww // 500)  # Chrome Windows rộng tối thiểu ~500px để không bị đè nhau
        c = min(3, max_fit) if n <= 6 else min(4, max_fit)
    r = 2 if n <= c * 2 else 3

    cell_w = ww // c
    cell_h = wh // r
    slots = []
    for i in range(n):
        col = i % c
        row = (i // c) % r
        slots.append((wx + col * cell_w, wy + row * cell_h, cell_w, cell_h))
    return slots
