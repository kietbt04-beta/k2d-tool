"""Bảng màu & widget K2D TOOL v2.0 — 100% chuẩn bảng màu SSMATool (Nền trắng, ô bảng #eeeeee, chọn dòng xanh lá #86c88a)."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

VERSION = "2.0.0"
APP_TITLE = "K2D TOOL — Quản lý & Auto Reup TikTok"

# SSMATool Exact Pixel-Sampled Light Surfaces
BG = "#fbfbfb"           # Nền cửa sổ & thanh công cụ trắng sáng (#fdfdfd/#fbfbfb)
SIDEBAR = "#ffffff"      # Thanh menu trên & thanh trạng thái trắng tinh
PANEL = "#eeeeee"        # Nền các ô bảng dữ liệu xám sáng đồng nhất (#eeeeee như SSMATool)
CARD = "#ffffff"         # Tiêu đề bảng / thẻ hộp thoại trắng tinh
INPUT = "#ffffff"        # Ô nhập liệu trắng sạch
BORDER = "#d4d7dc"       # Đường kẻ ô & viền mảnh sắc nét
BORDER_HI = "#86c88a"    # Viền hover xanh lá SSMATool
SELECT_BG = "#86c88a"    # Màu nền xanh lá đặc trưng khi chọn dòng Profile / Video

# Text
FG = "#1a1a1a"           # Chữ đen sắc nét đồng nhất trên toàn bộ các ô
MUTED = "#59636e"        # Chữ phụ xám trung tính

# Semantic Accents (SSMATool Palette)
CORAL = "#2e9e5b"        # Xanh lá chủ đạo SSMATool
VIOLET = "#4fa5b6"       # Xanh ngọc Teal (như nút Chọn tất cả trong SSMATool)
GREEN = "#16a34a"        # Xanh lá đậm (Yes / Live / Thành công)
CYAN = "#0284c7"         # Xanh dương đậm
BLUE = "#36a5ff"         # Xanh dương thẻ Uploading (như Màn hình theo dõi SSMATool)
RED = "#dc2626"          # Đỏ cảnh báo / dừng
PURPLE = "#7c3aed"       # Tím phụ
YELLOW = "#f68e09"       # Cam vàng nút Gửi / Hành động nổi bật
ORANGE = "#ea580c"       # Cam đậm

FONT = ("Segoe UI", 9)
FONT_B = ("Segoe UI", 9, "bold")
FONT_S = ("Segoe UI", 8)
FONT_TITLE = ("Segoe UI", 11, "bold")
STATUS_COLORS = {
    "done": "#15803d",
    "failed": "#dc2626",
    "blocked": "#b45309",
    "running": "#0284c7",
    "pending": "#1a1a1a",
}


class BoxButton(tk.Frame):
    """Nút bấm có viền khung ô vuông 1px sắc nét trên Windows (giống QPushButton trong SSMATool)."""

    def __init__(self, parent, text, cmd, color=CYAN, filled=False, **kw):
        normal_bg = color if filled else "#ffffff"
        normal_fg = "#ffffff" if filled else FG
        normal_bd = color if filled else "#c4cbd4"
        hover_bg = _lerp_color(color, "#000000", 0.12) if filled else "#eef8f0"
        hover_fg = "#ffffff" if filled else "#111111"
        hover_bd = color if filled else "#2e9e5b"

        super().__init__(parent, bg=normal_bd, padx=1, pady=1, bd=0, highlightthickness=0)
        self._normal_bg, self._normal_fg, self._normal_bd = normal_bg, normal_fg, normal_bd
        self._hover_bg, self._hover_fg, self._hover_bd = hover_bg, hover_fg, hover_bd

        self._btn = tk.Button(
            self, text=text, command=cmd, font=kw.pop("font", FONT), cursor="hand2",
            relief="flat", bd=0, highlightthickness=0,
            bg=normal_bg, fg=normal_fg,
            activebackground="#d4edda" if not filled else hover_bg,
            activeforeground=hover_fg,
            padx=kw.pop("padx", 9), pady=kw.pop("pady", 3), **kw,
        )
        self._btn.pack(fill="both", expand=True)

        self._btn.bind("<Enter>", self._on_enter)
        self._btn.bind("<Leave>", self._on_leave)

    def _on_enter(self, _e=None):
        if str(self._btn.cget("state")) != "disabled":
            super().configure(bg=self._hover_bd)
            self._btn.configure(bg=self._hover_bg, fg=self._hover_fg)

    def _on_leave(self, _e=None):
        if str(self._btn.cget("state")) != "disabled":
            super().configure(bg=self._normal_bd)
            self._btn.configure(bg=self._normal_bg, fg=self._normal_fg)

    def config(self, **kw):
        return self.configure(**kw)

    def configure(self, **kw):
        if "bg" in kw:
            self._normal_bg = kw["bg"]
        if "fg" in kw:
            self._normal_fg = kw["fg"]
        if "border" in kw:
            bd = kw.pop("border")
            self._normal_bd = bd
            super().configure(bg=bd)
        if kw:
            self._btn.configure(**kw)

    def cget(self, key):
        return self._btn.cget(key)


def nbtn(parent, text, cmd, color=CYAN, filled=False, **kw):
    """Nút khung ô vuông 1px chuẩn SSMATool (nền trắng viền xám #c4cbd4, hover viền xanh lá #2e9e5b)."""
    return BoxButton(parent, text, cmd, color=color, filled=filled, **kw)


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _lerp_color(c1: str, c2: str, t: float) -> str:
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    return f"#{int(r1 + (r2 - r1) * t):02x}{int(g1 + (g2 - g1) * t):02x}{int(b1 + (b2 - b1) * t):02x}"


class GradientButton(tk.Canvas):
    """Nút hành động chính bo góc mềm chuẩn SSMATool (xanh lá #2e9e5b)."""

    def __init__(self, parent, text: str, cmd, c1: str = "#2e9e5b", c2: str = "#25894d",
                 fg: str = "#ffffff", width: int = 140, height: int = 27, font=FONT_B, **kw):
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

    def _round_rect(self, x1: int, y1: int, x2: int, y2: int, r: int, **kw):
        pts = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        return self.create_polygon(pts, smooth=True, **kw)

    def _draw(self):
        self.delete("all")
        w = max(self.winfo_width(), int(self["width"]))
        h = max(self.winfo_height(), int(self["height"]))
        base = _lerp_color(self._c1, self._c2, 0.4)
        fill_col = "#d8dee4" if not self._enabled else (_lerp_color(base, "#000000", 0.12) if self._hover else base)
        outline_col = "#c5cdd8" if not self._enabled else _lerp_color(base, "#000000", 0.18)
        self._round_rect(1, 1, w - 1, h - 1, r=4, fill=fill_col, outline=outline_col, width=1)
        self.create_text(w // 2, h // 2, text=self._text, fill=self._fg if self._enabled else MUTED, font=self._font)


def gbtn(parent, text, cmd, c1="#2e9e5b", c2="#25894d", width=140, height=27, fg="#ffffff", **kw):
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
            if event.y < 28:
                tree.yview_scroll(-1, "units")
                row = tree.identify_row(34)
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
            tree.focus(row)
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


def make_tree(parent, cols, height=8, drag_select=True, show="headings", style="Treeview"):
    frame = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
    tree = ttk.Treeview(
        frame, columns=[c[0] for c in cols], show=show, selectmode="extended", height=height, style=style
    )
    for key, title, w in cols:
        tree.heading(key, text=title)
        tree.column(key, width=w, minwidth=28, anchor="center" if w < 105 else "w", stretch=False)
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
