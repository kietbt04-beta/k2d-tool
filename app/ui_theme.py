"""Bảng màu & widget K2D TOOL v2.0 — Obsidian Midnight + Coral-Violet + Electric Aqua."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

VERSION = "2.0.0"
APP_TITLE = "K2D TOOL — Quản lý & Auto Reup TikTok"

# Obsidian Midnight surfaces
BG = "#0c0d14"           # Nền chính sâu mượt
SIDEBAR = "#08090f"      # Thanh điều hướng bên trái
PANEL = "#131522"        # Thẻ / bảng nâng cao
CARD = "#181b2c"         # Card nổi bật / header
INPUT = "#0f111c"        # Ô nhập liệu
BORDER = "#272c47"       # Viền mảnh tinh tế
BORDER_HI = "#3b426b"    # Viền hover / nhấn

# Text
FG = "#f1f5f9"           # Trắng ngà sắc nét
MUTED = "#8b95b2"        # Xám xanh dịu mắt

# Signature Accents (Coral Rose + Electric Violet + Electric Aqua + Emerald)
CORAL = "#ff2e63"        # Điểm nhấn chính (Coral-Rose)
VIOLET = "#8b5cf6"       # Điểm nhấn phụ (Electric Violet)
GREEN = "#10b981"        # Emerald thành công / đang chạy
CYAN = "#00e5ff"         # Electric Aqua nổi bật
BLUE = "#38bdf8"         # Sky Blue hành động phụ
RED = "#f43f5e"          # Rose Crimson cảnh báo / dừng
PURPLE = "#a855f7"       # Tím lên lịch / tiện ích
YELLOW = "#f59e0b"       # Amber vàng ấm
ORANGE = "#fb923c"       # Cam nhấn mạnh

FONT = ("Segoe UI", 9)
FONT_B = ("Segoe UI", 9, "bold")
FONT_S = ("Segoe UI", 8)
FONT_TITLE = ("Segoe UI", 12, "bold")
STATUS_COLORS = {
    "done": "#10b981",
    "failed": "#f43f5e",
    "blocked": "#f59e0b",
    "running": "#00e5ff",
    "pending": "#a78bfa",
}


def nbtn(parent, text, cmd, color=CYAN, filled=False, **kw):
    """Nút phẳng hiện đại kiểu pill-outline hoặc filled tối giản."""
    fg_filled = "#ffffff" if color in (CORAL, VIOLET, RED, PURPLE, BLUE) else "#061510"
    hover_bg = color if not filled else _lerp_color(color, "#ffffff", 0.14)
    normal_bg = color if filled else CARD
    normal_fg = fg_filled if filled else color
    b = tk.Button(
        parent, text=text, command=cmd, font=kw.pop("font", FONT_B), cursor="hand2", relief="flat", bd=0,
        bg=normal_bg, fg=normal_fg,
        activebackground=color, activeforeground="#ffffff" if color != CYAN else "#061018",
        highlightthickness=1, highlightbackground=color, highlightcolor=color,
        padx=kw.pop("padx", 11), pady=kw.pop("pady", 4), **kw,
    )

    def _enter(_e):
        if str(b.cget("state")) != "disabled":
            b.config(bg=hover_bg, fg="#ffffff" if (not filled and color in (CORAL, VIOLET, RED, PURPLE)) else ("#061018" if not filled else fg_filled))

    def _leave(_e):
        if str(b.cget("state")) != "disabled":
            b.config(bg=normal_bg, fg=normal_fg)

    b.bind("<Enter>", _enter)
    b.bind("<Leave>", _leave)
    return b


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _lerp_color(c1: str, c2: str, t: float) -> str:
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    return f"#{int(r1 + (r2 - r1) * t):02x}{int(g1 + (g2 - g1) * t):02x}{int(b1 + (b2 - b1) * t):02x}"


class GradientButton(tk.Canvas):
    """Nút gradient Coral Rose -> Electric Violet đặc trưng K2D TOOL."""

    def __init__(self, parent, text: str, cmd, c1: str = "#ff2e63", c2: str = "#7c3aed",
                 fg: str = "#ffffff", width: int = 148, height: int = 30, font=FONT_B, **kw):
        super().__init__(parent, width=width, height=height, bg=parent.cget("bg"),
                         highlightthickness=0, bd=0, cursor="hand2", **kw)
        self._text = text
        self._cmd = cmd
        self._c1, self._c2 = c1, c2
        self._fg = fg
        self._font = font
        self._enabled = True
        self._hover = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", self._click)
        self._draw()

    def _set_hover(self, val: bool):
        self._hover = val
        self._draw()

    def _click(self, _e=None):
        if self._enabled and callable(self._cmd):
            self._cmd()

    def set_text(self, text: str, c1: str | None = None, c2: str | None = None):
        self._text = text
        if c1:
            self._c1 = c1
        if c2:
            self._c2 = c2
        self._draw()

    def set_enabled(self, enabled: bool):
        self._enabled = enabled
        self.config(cursor="hand2" if enabled else "arrow")
        self._draw()

    def _draw(self):
        self.delete("all")
        w = max(self.winfo_width(), int(self["width"]))
        h = max(self.winfo_height(), int(self["height"]))
        c1 = "#1e2136" if not self._enabled else (_lerp_color(self._c1, "#ffffff", 0.12) if self._hover else self._c1)
        c2 = "#272b45" if not self._enabled else (_lerp_color(self._c2, "#ffffff", 0.12) if self._hover else self._c2)
        steps = max(1, min(w, 84))
        dx = w / steps
        for i in range(steps):
            col = _lerp_color(c1, c2, i / max(1, steps - 1))
            self.create_rectangle(int(i * dx), 1, int((i + 1) * dx) + 1, h - 1, fill=col, outline="")
        self.create_rectangle(0, 0, w - 1, h - 1, outline=_lerp_color(c1, c2, 0.5) if self._enabled else BORDER, width=1)
        self.create_text(w // 2, h // 2, text=self._text, fill=self._fg if self._enabled else MUTED, font=self._font)


def gbtn(parent, text, cmd, c1="#ff2e63", c2="#7c3aed", width=148, height=30, fg="#ffffff", **kw):
    return GradientButton(parent, text, cmd, c1=c1, c2=c2, fg=fg, width=width, height=height, **kw)


def entry(parent, var=None, width=20, placeholder="", **kw):
    e = tk.Entry(
        parent, textvariable=var, width=width, bg=INPUT, fg=FG, insertbackground=CYAN, relief="flat",
        font=kw.pop("font", FONT), highlightthickness=1, highlightbackground=BORDER, highlightcolor=CORAL, **kw,
    )
    e._placeholder = placeholder
    e._has_ph = False
    if placeholder:
        cur = var.get() if var is not None else e.get()
        if not cur:
            e._has_ph = True
            e.insert(0, placeholder)
            e.config(fg=MUTED)

        def focus_in(_):
            if e._has_ph or e.get() == placeholder:
                e.delete(0, "end")
                e.config(fg=FG)
                e._has_ph = False

        def focus_out(_):
            if not e.get():
                e._has_ph = True
                e.insert(0, placeholder)
                e.config(fg=MUTED)

        e.bind("<FocusIn>", focus_in)
        e.bind("<FocusOut>", focus_out)
    return e


def entry_val(e: tk.Entry, var: tk.StringVar | None = None) -> str:
    """Đọc giá trị thật của Entry, trả về '' nếu đang hiện placeholder."""
    val = (var.get() if var is not None else e.get()).strip()
    ph = getattr(e, "_placeholder", "")
    if ph and (getattr(e, "_has_ph", False) or val == ph):
        return ""
    return val


def text_with_placeholder(parent, width=36, height=5, placeholder="", font=FONT_S, border=BORDER, **kw):
    t = tk.Text(
        parent, width=width, height=height, bg=INPUT, fg=FG, insertbackground=CYAN, relief="flat",
        font=font, highlightthickness=1, highlightbackground=border, highlightcolor=CORAL, **kw,
    )
    t._placeholder = placeholder
    t._has_ph = False
    if placeholder:
        t._has_ph = True
        t.insert("1.0", placeholder)
        t.config(fg=MUTED)

        def fi(_):
            if t._has_ph or t.get("1.0", "end").strip() == placeholder:
                t.delete("1.0", "end")
                t.config(fg=FG)
                t._has_ph = False

        def fo(_):
            if not t.get("1.0", "end").strip():
                t._has_ph = True
                t.insert("1.0", placeholder)
                t.config(fg=MUTED)

        t.bind("<FocusIn>", fi)
        t.bind("<FocusOut>", fo)
    return t


def text_val(t: tk.Text) -> str:
    val = t.get("1.0", "end").strip()
    ph = getattr(t, "_placeholder", "")
    if ph and (getattr(t, "_has_ph", False) or val == ph):
        return ""
    return val


def label(parent, text, color=FG, font=FONT, **kw):
    return tk.Label(parent, text=text, bg=kw.pop("bg", BG), fg=color, font=font, **kw)


def check(parent, text, var, color=FG, **kw):
    bg = kw.pop("bg", BG)
    return tk.Checkbutton(
        parent, text=text, variable=var, bg=bg, fg=color, activebackground=bg,
        activeforeground=color, selectcolor=INPUT, font=kw.pop("font", FONT_S), bd=0, highlightthickness=0, **kw,
    )


def enable_drag_select(tree: ttk.Treeview) -> None:
    """Cho phép giữ chuột trái kéo di qua nhiều dòng để chọn hàng loạt + Ctrl+A chọn tất cả.
    Vẫn giữ nguyên Ctrl+Click, Shift+Click, Double-Click và bấm tiêu đề cột để sắp xếp."""
    state = {"anchor": None, "dragging": False}

    def _on_press(event):
        if tree.identify_region(event.x, event.y) not in ("cell", "tree"):
            state["anchor"] = None
            state["dragging"] = False
            return
        # Giữ hành vi mặc định khi người dùng giữ Ctrl hoặc Shift
        if event.state & 0x0005:  # Shift (0x1) hoặc Control (0x4)
            state["anchor"] = None
            state["dragging"] = False
            return
        row = tree.identify_row(event.y)
        state["anchor"] = row or None
        state["dragging"] = False

    def _on_motion(event):
        anchor = state["anchor"]
        if not anchor:
            return
        row = tree.identify_row(event.y)
        if not row:
            # Tự cuộn lên/xuống khi kéo chuột ra mép trên/dưới bảng
            h = tree.winfo_height()
            if event.y < 24:
                tree.yview_scroll(-1, "units")
                row = tree.identify_row(26)
            elif event.y > h - 10:
                tree.yview_scroll(1, "units")
                row = tree.identify_row(h - 14)
        if not row:
            return
        items = list(tree.get_children())
        if anchor not in items or row not in items:
            return
        if row != anchor:
            state["dragging"] = True
        i1, i2 = items.index(anchor), items.index(row)
        lo, hi = (i1, i2) if i1 <= i2 else (i2, i1)
        new_sel = items[lo:hi + 1]
        if new_sel != list(tree.selection()):
            tree.selection_set(new_sel)
        tree.see(row)

    def _on_release(_event):
        state["anchor"] = None
        state["dragging"] = False

    def _select_all(_event):
        items = tree.get_children()
        if items:
            tree.selection_set(items)
        return "break"

    tree.bind("<ButtonPress-1>", _on_press, add="+")
    tree.bind("<B1-Motion>", _on_motion, add="+")
    tree.bind("<ButtonRelease-1>", _on_release, add="+")
    tree.bind("<Control-a>", _select_all, add="+")
    tree.bind("<Control-A>", _select_all, add="+")


def make_tree(parent, cols, height=8, drag_select=True):
    frame = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
    tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings", selectmode="extended", height=height)
    for key, title, w in cols:
        tree.heading(key, text=title)
        tree.column(key, width=w, minwidth=28, anchor="center" if w < 90 else "w", stretch=False)
    ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    xs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
    frame.grid_rowconfigure(0, weight=1)
    frame.grid_columnconfigure(0, weight=1)
    tree.grid(row=0, column=0, sticky="nsew")
    ys.grid(row=0, column=1, sticky="ns")
    xs.grid(row=1, column=0, sticky="ew")
    if drag_select:
        enable_drag_select(tree)
    return frame, tree


class Dlg(tk.Toplevel):
    """Hộp thoại Obsidian hiện đại, modal."""

    def __init__(self, parent, title, width=520, resizable=False):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=BG, padx=16, pady=14)
        self.transient(parent)
        self.result = None
        self.resizable(resizable, resizable)
        self.bind("<Escape>", lambda e: self.destroy())
        self.build()
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + max(20, (parent.winfo_height() - self.winfo_height()) // 3)
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.grab_set()
        self.wait_window()

    def build(self):
        pass


class FormDlg(Dlg):
    def __init__(self, parent, title, fields, ok_text="Lưu"):
        self.fields, self.ok_text = fields, ok_text
        super().__init__(parent, title)

    def build(self):
        self.vars = {}
        for r, (key, text, val) in enumerate(self.fields):
            label(self, text).grid(row=r, column=0, sticky="w", pady=5, padx=(0, 12))
            v = tk.StringVar(value=val or "")
            entry(self, v, 52).grid(row=r, column=1, pady=5, ipady=3)
            self.vars[key] = v
        gbtn(self, self.ok_text, self.ok, width=320, height=34).grid(
            row=len(self.fields), column=0, columnspan=2, pady=(12, 0), sticky="ew"
        )

    def ok(self):
        self.result = {k: v.get().strip() for k, v in self.vars.items()}
        self.destroy()


class TextDlg(Dlg):
    def __init__(self, parent, title, hint, ok_text="Thêm"):
        self.hint, self.ok_text = hint, ok_text
        super().__init__(parent, title)

    def build(self):
        label(self, self.hint, MUTED, FONT_S, justify="left").pack(anchor="w")
        self.t = tk.Text(self, width=80, height=14, bg=INPUT, fg=FG, insertbackground=CYAN, relief="flat",
                         font=("Consolas", 9), highlightthickness=1, highlightbackground=BORDER)
        self.t.pack(pady=8)
        gbtn(self, self.ok_text, self.ok, width=360, height=34).pack(fill="x")

    def ok(self):
        self.result = self.t.get("1.0", "end").strip()
        self.destroy()
