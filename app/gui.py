"""Giao diện chính K2D TOOL v2.0 — 100% bố cục, menu 28 mục,
bảng tài khoản 28 cột, bảng video 12 chức năng chuột phải, Tab Auto YouTube -> TikTok."""
from __future__ import annotations

import os
import queue
import shutil
import subprocess
import threading
import tkinter as tk
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import config
from .camoufox_browser import CAMOUFOX, load_or_create_camoufox_fp, randomize_camoufox_fp, summarize_fp
from .config import SCREENSHOT_DIR
from .db import DB
from .dialogs import (
    AccountTrashDlg, AssignChannelDlg, AutoAppealDlg, BatchTitleDlg, BulkAddDlg, BulkProxyDlg,
    ExportTxtDlg, MinPayDlg, MonitorWindow, MoveProjectDlg, ProfileDataWindow, ProfileDlg,
    SettingsDlg, VideoTrashDlg,
)
from .excel_io import export_accounts_csv, export_accounts_excel, import_accounts_spreadsheet
from .gpm_client import GPMClient, GPMError
from .grid_table import GridTable
from .local_browser import LOCAL, load_or_create_fingerprint, randomize_fingerprint
from .notifier import send_telegram
from .pro_dialogs import (
    BatchVideoEditDlg, BulkEditProfileDlg, BulkPrivacyDlg, MultiDownloadDlg, ProxyStoreDlg,
)
from .ui_theme import (
    APP_TITLE, BG, BLUE, BORDER, CARD, CORAL, CYAN, FG, FONT, FONT_B, FONT_S, GREEN,
    INPUT, MUTED, PANEL, RED, SIDEBAR, STATUS_COLORS, VERSION, VIOLET, YELLOW,
    Dlg, FormDlg, TextDlg, check, entry, entry_val, gbtn, label, make_tree, nbtn,
)
from .worker import Runner, clean_browser_cache, sync_profiles
from .youtube_sync import YTWatcher


class App(tk.Tk):
    ACC_COLS = [
        ("stt", "STT", 44),
        ("name", "Tên hồ sơ", 138),
        ("logged", "Logged", 74),
        ("proxy", "Proxy", 128),
        ("type", "Type", 54),
        ("user", "ID Tiktok", 132),
        ("v30", "Views(30d)", 98),
        ("follow", "T.Follows", 90),
        ("views", "T.Views", 90),
        ("likes", "Tổng Like", 90),
        ("posts", "T.Video", 76),
        ("email", "Email", 138),
        ("dir", "Thư mục upload", 132),
        ("status", "Tình trạng", 230),
        ("cookie", "Cookie", 108),
        ("earned", "$Earned", 80),
        ("balance", "$Balance", 82),
        ("cs", "CS", 46),
        ("rpm", "RPM", 58),
        ("qg", "QG", 46),
        ("kyc", "KYC", 50),
        ("note", "Note", 112),
        ("reapply", "Re.Apply", 78),
        ("privacy", "Privacy", 72),
        ("vat", "VAT", 48),
        ("vvp", "VVP", 48),
        ("paypal", "Paypal", 118),
    ]

    SORT = {
        "name": lambda a: (a["profile_name"] or "").lower(),
        "logged": lambda a: 0 if a["logged"] == "Yes" else 1,
        "v30": lambda a: a["views_30d"] or 0,
        "follow": lambda a: a["followers"] or 0,
        "views": lambda a: a["views_total"] or 0,
        "likes": lambda a: a["likes"] or 0,
        "posts": lambda a: a["posts"] or 0,
        "earned": lambda a: float(a["earned"] or 0),
        "balance": lambda a: float(a["balance"] or 0),
        "qg": lambda a: (a["country"] or "").lower(),
        "kyc": lambda a: (a["kyc"] or "").lower(),
        "vvp": lambda a: a["vvp"] or 0,
        "user": lambda a: (a["username"] or "").lower(),
        "status": lambda a: (a["status"] or "").lower(),
    }

    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1580x920")
        self.minsize(1200, 720)
        self.configure(bg=BG)
        self._icon_img: tk.PhotoImage | None = None
        self._logo_img: tk.PhotoImage | None = None
        self._logo_sm: tk.PhotoImage | None = None
        self._default_avt: tk.PhotoImage | None = None
        self._avt_cache: dict[tuple[str, float], tk.PhotoImage] = {}
        self._cached_n_acc: int = 0
        self._last_pump_state: tuple = ()
        self._closing: bool = False
        self._load_icons()
        self.db = DB()
        self.logq: queue.Queue[str] = queue.Queue()
        self.yt_logq: queue.Queue[str] = queue.Queue()
        self.dirty = False
        self.sort_key, self.sort_rev = None, False
        self.current_page = 0
        self._dur_cache: dict[str, str] = {}
        self._vid_after_id: str | None = None
        self._pump_after_id: str | None = None
        self.settings = config.load()
        self.runner = Runner(self.db, self.logq.put, self._mark_dirty)
        self.runner.on_upload_done = lambda ok, fail: self.after(0, lambda: self._on_upload_done(ok, fail))
        self.runner.on_notice = lambda t, m: self.after(0, lambda: messagebox.showwarning(t, m, parent=self))
        self.yt = YTWatcher(
            self.db,
            lambda m: self._put_yt_log(datetime.now().strftime("[%H:%M:%S] ") + m),
            self._mark_dirty,
            self.runner,
        )
        self._style()
        self._build()
        self.refresh()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._pump_after_id = self.after(300, self._pump)

    # ------------------------------------------------------------- icons & style
    def _load_icons(self):
        assets = Path(__file__).resolve().parent / "assets"
        ico = assets / "k2d_logo.ico"
        if ico.exists():
            try:
                self.iconbitmap(default=str(ico))
            except tk.TclError:
                try:
                    self.iconbitmap(str(ico))
                except tk.TclError:
                    pass
        for name in ("k2d_logo_64.png", "k2d_logo.png"):
            png = assets / name
            if png.exists():
                try:
                    self._icon_img = tk.PhotoImage(file=str(png))
                    self.iconphoto(True, self._icon_img)
                    break
                except tk.TclError:
                    pass
        logo_png = assets / "k2d_logo_44.png"
        if logo_png.exists():
            try:
                self._logo_img = tk.PhotoImage(file=str(logo_png))
            except tk.TclError:
                self._logo_img = None
        logo_sm = assets / "k2d_logo_22.png"
        if logo_sm.exists():
            try:
                self._logo_sm = tk.PhotoImage(file=str(logo_sm))
            except tk.TclError:
                self._logo_sm = None
        avt_png = assets / "default_avt.png"
        if avt_png.exists():
            try:
                self._default_avt = tk.PhotoImage(file=str(avt_png))
            except tk.TclError:
                self._default_avt = None

    def _get_avatar_img(self, avt_path: str | None) -> tk.PhotoImage | None:
        if avt_path:
            p = Path(avt_path)
            if p.is_file():
                try:
                    key = (str(p), p.stat().st_mtime)
                    img = self._avt_cache.get(key)
                    if img is None:
                        img = tk.PhotoImage(file=str(p))
                        self._avt_cache[key] = img
                    return img
                except Exception:
                    pass
        return self._default_avt

    def _style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=FG, fieldbackground=INPUT, font=FONT)
        st.configure("Treeview", background="#f4f5f7", fieldbackground="#ffffff", foreground="#1a1a1a",
                     rowheight=26, bordercolor="#d4d7dc", borderwidth=1)
        st.configure("Acc.Treeview", background="#f4f5f7", fieldbackground="#ffffff", foreground="#1a1a1a",
                     rowheight=34, bordercolor="#d4d7dc", borderwidth=1)
        st.configure("Treeview.Heading", background="#ffffff", foreground="#1a1a1a", font=FONT_B,
                     relief="solid", borderwidth=1, bordercolor="#d4d7dc", padding=(5, 5))
        st.configure("Acc.Treeview.Heading", background="#ffffff", foreground="#1a1a1a", font=FONT_B,
                     relief="solid", borderwidth=1, bordercolor="#d4d7dc", padding=(5, 5))
        st.map("Treeview", background=[("selected", "#86c88a")], foreground=[("selected", "#111111")])
        st.map("Acc.Treeview", background=[("selected", "#86c88a")], foreground=[("selected", "#111111")])
        st.map("Treeview.Heading", background=[("active", "#eef2f5")], foreground=[("active", "#111111")])
        st.map("Acc.Treeview.Heading", background=[("active", "#eef2f5")], foreground=[("active", "#111111")])
        # Ẩn mũi tên mở rộng rỗng bên trái cột ảnh Avt (#0) bằng layout C gốc (0 lag)
        st.layout("Acc.Treeview.Item", [
            ("Treeitem.padding", {"sticky": "nswe", "children": [
                ("Treeitem.image", {"side": "left", "sticky": ""}),
                ("Treeitem.text", {"sticky": "nswe"}),
            ]})
        ])
        st.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(2, 4, 2, 0))
        st.configure("TNotebook.Tab", background="#ffffff", foreground=MUTED, padding=(14, 6), font=FONT_B,
                     bordercolor="#d4d7dc")
        st.map("TNotebook.Tab", background=[("selected", "#e8f5e9")], foreground=[("selected", "#15803d")])
        st.configure("TCombobox", fieldbackground="#e9e6e1", background="#ffffff", foreground="#1a1a1a",
                     arrowcolor="#333333", bordercolor="#c9cdd4")
        st.map("TCombobox", fieldbackground=[("readonly", "#e9e6e1")], foreground=[("readonly", "#1a1a1a")])
        st.configure("TSpinbox", fieldbackground="#ffffff", foreground="#1a1a1a", arrowcolor="#333333",
                     bordercolor="#c9cdd4")
        st.configure("Vertical.TScrollbar", background="#94a3b8", troughcolor="#eaedf1", bordercolor="#d4d7dc",
                     arrowcolor="#334155", width=14)
        st.configure("Horizontal.TScrollbar", background="#94a3b8", troughcolor="#eaedf1", bordercolor="#d4d7dc",
                     arrowcolor="#334155", width=14)
        st.map("Vertical.TScrollbar", background=[("pressed", "#2e9e5b"), ("active", "#64748b")])
        st.map("Horizontal.TScrollbar", background=[("pressed", "#2e9e5b"), ("active", "#64748b")])
        st.configure("TPanedwindow", background="#dfe4ea")
        st.configure("Sash", sashthickness=7, sashrelief="flat", gripcount=5, background="#dfe4ea")
        st.map("Sash", background=[("active", "#86c88a"), ("pressed", "#2e9e5b")])
        self.option_add("*TCombobox*Listbox.background", "#ffffff")
        self.option_add("*TCombobox*Listbox.foreground", "#1a1a1a")
        self.option_add("*TCombobox*Listbox.selectBackground", "#86c88a")
        self.option_add("*TCombobox*Listbox.selectForeground", "#111111")

    # ------------------------------------------------------------ layout (SSMATool Full-Width Top-Menu Light)
    def _build(self):
        # ---- Row 1: Top Horizontal Menu Bar (giống hệt bố cục SSMATool — trả lại 100% chiều rộng cho bảng!)
        topbar = tk.Frame(self, bg=SIDEBAR, height=32, highlightthickness=0)
        topbar.pack(fill="x")
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")

        if self._logo_sm is not None:
            tk.Label(topbar, image=self._logo_sm, bg=SIDEBAR, bd=0).pack(side="left", padx=(8, 4), pady=4)

        self._top_nav: dict[int, tk.Label] = {}

        def _top_btn(text: str, cmd, side: str = "left", bold: bool = False):
            lbl = tk.Label(
                topbar, text=text, bg=SIDEBAR, fg=FG,
                font=FONT_B if bold else FONT, padx=10, pady=6, cursor="hand2",
            )
            lbl.pack(side=side)
            lbl.bind("<Button-1>", lambda _e, c=cmd: c())
            lbl.bind("<Enter>", lambda _e, w=lbl: w.config(bg="#e8edf3"))
            lbl.bind("<Leave>", lambda _e, w=lbl: w.config(bg=SIDEBAR))
            return lbl

        # Nhóm menu ngang bên trái (gọn gàng chuẩn SSMATool, không trùng lặp)
        self._api_nav = _top_btn("API | Cookie", lambda: self.menu_api(self._api_nav))
        _top_btn("Thùng rác", self.open_trash)
        _top_btn("Hướng dẫn sử dụng", self.show_help)
        _top_btn("Dọn dẹp trình duyệt", self.cleanup_browsers)
        _top_btn("Cài đặt hệ thống", self.open_settings)
        _top_btn("Kho Proxy", self.open_proxy_store)
        self._excel_nav = _top_btn("Nhập / Xuất Excel", lambda: self.menu_excel(self._excel_nav))
        _top_btn("Màn hình theo dõi", self.open_monitor)

        # 2 tab chuyển trang gọn bên phải thanh menu
        for idx, txt in ((1, "⚡ Auto YouTube → TikTok"), (0, "📋 Quản lý Kênh & Video")):
            lbl = tk.Label(topbar, text=txt, bg=SIDEBAR, fg=MUTED, font=FONT_B, padx=12, pady=6, cursor="hand2")
            lbl.pack(side="right", padx=(2, 0))
            lbl.bind("<Button-1>", lambda _e, i=idx: self._show_page(i))
            self._top_nav[idx] = lbl

        # ---- Main Full-Width Page Container
        self.page_host = tk.Frame(self, bg=BG)
        self.page_host.pack(fill="both", expand=True, padx=6, pady=(6, 2))
        self.tab1 = tk.Frame(self.page_host, bg=BG)
        self.tab2 = tk.Frame(self.page_host, bg=BG)
        self._build_tab1()
        self._build_tab2()
        self._show_page(0)

        # ---- Bottom Status Bar (y hệt SSMATool: thông tin trái + Dọn cache & Xem Log góc dưới phải)
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x", side="bottom")
        sb = tk.Frame(self, bg=SIDEBAR)
        sb.pack(fill="x", side="bottom")
        self.status_lbl = label(sb, "", MUTED, FONT_S, bg=SIDEBAR)
        self.status_lbl.pack(side="left", padx=10, pady=4)

        self.clean_var = tk.BooleanVar(value=bool(self.settings.get("clean_on_exit", False)))
        tk.Checkbutton(
            sb, text="Dọn cache tất cả dự án trước khi thoát", variable=self.clean_var,
            bg=SIDEBAR, fg=FG, selectcolor="#ffffff", activebackground=SIDEBAR, font=FONT_S, bd=0,
        ).pack(side="right", padx=(6, 10), pady=2)

        self.log_btn = tk.Button(
            sb, text="📋 Xem Log", command=self._toggle_log, bg=CARD, fg=FG,
            activebackground="#dce3ec", activeforeground=FG, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER,
            font=FONT_S, padx=9, pady=1, cursor="hand2",
        )
        self.log_btn.pack(side="right", padx=4, pady=3)

    def _show_page(self, idx: int):
        self.current_page = idx
        self.tab1.pack_forget()
        self.tab2.pack_forget()
        (self.tab1 if idx == 0 else self.tab2).pack(fill="both", expand=True)
        for i, lbl in self._top_nav.items():
            active = i == idx
            lbl.config(bg="#e6f4ea" if active else SIDEBAR, fg="#15803d" if active else MUTED)

    # ------------------------------------------------------------ Tab 1 (SSMATool Full-Width Account + Video Tables)
    def _build_tab1(self):
        t = self.tab1

        # ---- Vertical ttk.Panedwindow: Account Table (top) + Video Table (bottom) — kéo mượt không vệt bóng!
        paned = ttk.Panedwindow(t, orient="vertical")
        paned.pack(fill="both", expand=True)

        # === Top: Account Area ===
        acc_card = tk.Frame(paned, bg="#ffffff", highlightthickness=1, highlightbackground=BORDER)

        bar = tk.Frame(acc_card, bg="#f8f9fa", padx=8, pady=5)
        bar.pack(fill="x")
        tk.Frame(acc_card, bg=BORDER, height=1).pack(fill="x")

        label(bar, "Dự án", FG, ("Segoe UI", 10, "bold"), bg="#f8f9fa").pack(side="left", padx=(0, 6))
        self.project_var = tk.StringVar(value="Dự án mặc định")
        self.project_cb = ttk.Combobox(bar, textvariable=self.project_var, width=16, state="readonly")
        self.project_cb.pack(side="left", padx=(0, 5))
        self.project_cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh())

        nbtn(bar, "+ Tạo", self.new_project, GREEN, padx=8, pady=2).pack(side="left", padx=2)
        nbtn(bar, "🗑 Xóa", self.delete_project, RED, padx=8, pady=2).pack(side="left", padx=2)

        # Compact Activity + Selected indicator
        act_pill = tk.Frame(bar, bg="#ffffff", highlightthickness=1, highlightbackground="#c4cbd4", padx=7, pady=2)
        act_pill.pack(side="left", padx=(8, 4))
        self.act_lbl = label(act_pill, "Trạng thái:", MUTED, FONT_S, bg="#ffffff")
        self.act_lbl.pack(side="left")
        self.activity_lbl = label(act_pill, "Sẵn sàng", GREEN, FONT_B, bg="#ffffff")
        self.activity_lbl.pack(side="left", padx=(3, 0))
        self.acc_sel_lbl = label(bar, "Chọn: 0/0", FG, FONT_S, bg="#f8f9fa")
        self.acc_sel_lbl.pack(side="left", padx=(6, 0))

        # Right side of Account Toolbar (khớp thứ tự SSMATool + chọn nhanh trình duyệt ở góc phải cùng)
        init_mode = self.settings.get("browser_mode", "camoufox")
        if init_mode not in ("camoufox", "builtin", "gpm"):
            init_mode = "camoufox"
        self.mode_var = tk.StringVar(value=init_mode)
        self._eng_labels = {
            "camoufox": "🦊 Camoufox",
            "builtin": "🌐 K2D Chrome",
            "gpm": "⚙ GPM API",
        }
        self._eng_rev = {v: k for k, v in self._eng_labels.items()}
        self.eng_cb_var = tk.StringVar(value=self._eng_labels[init_mode])

        self.geoip_var = tk.BooleanVar(value=bool(self.settings.get("camoufox_geoip", True)))
        tk.Checkbutton(
            bar, text="GeoIP", variable=self.geoip_var, command=self._save_ui_settings,
            bg="#f8f9fa", fg=FG, selectcolor="#ffffff", activebackground="#f8f9fa", font=FONT_S, bd=0,
        ).pack(side="right", padx=(2, 0))

        eng_cb = ttk.Combobox(
            bar, textvariable=self.eng_cb_var, state="readonly", width=13,
            values=list(self._eng_labels.values()),
        )
        eng_cb.pack(side="right", padx=(4, 2))
        eng_cb.bind("<<ComboboxSelected>>", lambda _e: (
            self.mode_var.set(self._eng_rev.get(self.eng_cb_var.get(), "camoufox")),
            self._on_mode_change(),
        ))

        nbtn(bar, "Show all", self.show_all, MUTED, padx=8, pady=2).pack(side="right", padx=2)
        nbtn(bar, "Add nhiều", self.add_many, MUTED, padx=8, pady=2).pack(side="right", padx=2)
        add1_btn = nbtn(bar, "+ Add 1 profile", self.add_profile, CORAL, padx=9, pady=2, font=FONT_B)
        add1_btn.configure(bg="#f0fdf4", fg="#15803d", border="#2e9e5b")
        add1_btn.pack(side="right", padx=2)

        self.search_var = tk.StringVar()
        self.search_e = entry(bar, self.search_var, 18, "Tìm id|profile|email|proxy...")
        self.search_e.pack(side="right", padx=5, ipady=2)
        self.search_e.bind("<KeyRelease>", lambda _e: self.refresh())

        self.threads_var = tk.StringVar(value=str(self.settings.get("threads", 5)))
        sp = tk.Spinbox(bar, from_=1, to=30, width=3, textvariable=self.threads_var, bg=INPUT, fg=FG,
                        buttonbackground="#f0f0f0", relief="flat", font=FONT_B, highlightthickness=1,
                        highlightbackground="#c4cbd4", command=self._save_ui_settings)
        sp.pack(side="right", padx=(3, 4))
        sp.bind("<FocusOut>", lambda _e: self._save_ui_settings())
        label(bar, "Luồng:", FG, FONT_S, bg="#f8f9fa").pack(side="right")

        def _acc_cell_style(col_key: str, text: str, is_sel: bool):
            if col_key == "logged":
                if text == "Yes":
                    return (None, "#15803d" if not is_sel else "#111111")
                if text in ("No", "Chưa"):
                    return (None, "#dc2626" if not is_sel else "#111111")
            return None

        self.acc_tree = GridTable(
            acc_card, self.ACC_COLS, height=11, rowheight=34,
            show_avatar=True, avatar_col_title="Avt", avatar_col_width=46,
            select_bg="#86c88a", select_fg="#111111",
            cell_bg="#eeeeee", cell_alt_bg="#efefef", grid_color="#cfd4dc",
            cell_color_fn=_acc_cell_style,
        )
        self.acc_tree.config(highlightthickness=0)
        self.acc_tree.pack(fill="both", expand=True)
        for key, title, _ in self.ACC_COLS:
            self.acc_tree.heading(key, text=title, command=lambda k=key: self.sort_by(k))
        self.acc_tree.tag_configure("no", foreground="#1a1a1a")
        self.acc_tree.tag_configure("yes", foreground="#1a1a1a")
        self.acc_tree.tag_configure("off", foreground="#8c959f")
        self.acc_tree.tag_configure("even", background="#eeeeee")
        self.acc_tree.tag_configure("odd", background="#efefef")
        self.acc_tree.tag_configure("row_green", background="#86c88a", foreground="#111111")
        self.acc_tree.tag_configure("row_yellow", background="#f8e5a0", foreground="#111111")
        self.acc_tree.tag_configure("row_red", background="#f2b8b5", foreground="#111111")
        self.acc_tree.tag_configure("row_purple", background="#dcd0f7", foreground="#111111")
        self.acc_tree.tag_configure("row_blue", background="#b1d8dd", foreground="#111111")
        self.acc_tree.bind("<<TreeviewSelect>>", self._on_acc_select)
        self.acc_tree.bind("<Button-3>", self._acc_menu)
        self.acc_tree.bind("<Double-1>", lambda _e: self.edit_account())
        paned.add(acc_card, weight=1)

        # === Bottom: Video Table Area ===
        bottom = tk.Frame(paned, bg="#ffffff", highlightthickness=1, highlightbackground=BORDER)
        vb = tk.Frame(bottom, bg="#f8f9fa", padx=8, pady=5)
        vb.pack(fill="x")
        tk.Frame(bottom, bg=BORDER, height=1).pack(fill="x")
        label(vb, "Bảng video", FG, ("Segoe UI", 10, "bold"), bg="#f8f9fa").pack(side="left")
        self.sel_lbl = label(vb, "  Đã chọn 0/0", MUTED, FONT_S, bg="#f8f9fa")
        self.sel_lbl.pack(side="left")

        nbtn(vb, "Xóa bảng", self.clear_table, RED, padx=8, pady=2).pack(side="right", padx=2)
        self.vsearch = tk.StringVar()
        self.vsearch_e = entry(vb, self.vsearch, 24, "Tìm video theo tiêu đề trong bảng...")
        self.vsearch_e.pack(side="right", padx=(6, 6), ipady=2)
        self.vsearch_e.bind("<KeyRelease>", lambda _e: self.refresh_videos())

        nbtn(vb, "Xóa lịch", self.clear_schedule, RED, padx=8, pady=2).pack(side="right", padx=2)
        nbtn(vb, "Lên lịch", self.auto_schedule, VIOLET, padx=8, pady=2).pack(side="right", padx=2)
        nbtn(vb, "Edit Video", self.open_batch_video_edit, BLUE, padx=8, pady=2).pack(side="right", padx=2)
        nbtn(vb, "Tải Video", self.open_multi_download, CYAN, padx=8, pady=2).pack(side="right", padx=2)
        nbtn(vb, "Thư mục", self.pick_folder, GREEN, padx=8, pady=2).pack(side="right", padx=2)
        nbtn(vb, "Dừng", self.stop_all, RED, padx=8, pady=2).pack(side="right", padx=2)
        up_btn = nbtn(vb, "▶  Bắt đầu Upload", self.start_upload, "#16a34a", filled=True,
                      font=("Segoe UI", 9, "bold"), padx=14, pady=2)
        up_btn.configure(border="#15803d")
        up_btn.pack(side="right", padx=(8, 4))

        vcols = [
            ("stt", "STT", 42),
            ("title", "Tiêu đề", 240),
            ("dur", "Duration", 74),
            ("vis", "Hiển thị", 76),
            ("sched", "Lên lịch", 110),
            ("acc", "Upload To", 125),
            ("status", "Tình trạng", 145),
            ("src", "Source", 78),
            ("path", "File Path", 215),
            ("thumb", "Thumbnail Path", 138),
            ("uid", "ID", 130),
        ]
        def _vid_cell_style(col_key: str, text: str, is_sel: bool):
            if col_key == "vis" and text:
                return ("#a8b0bb", "#111111")
            return None

        self.vid_tree = GridTable(
            bottom, vcols, height=10, rowheight=27,
            show_avatar=False,
            select_bg="#86c88a", select_fg="#111111",
            cell_bg="#eeeeee", cell_alt_bg="#efefef", grid_color="#cfd4dc",
            cell_color_fn=_vid_cell_style,
            stretch_to_fit=True,
        )
        self.vid_tree.config(highlightthickness=0)
        self.vid_tree.pack(fill="both", expand=True)
        self.vid_tree.tag_configure("even", background="#eeeeee")
        self.vid_tree.tag_configure("odd", background="#efefef")
        for k, c in STATUS_COLORS.items():
            self.vid_tree.tag_configure(k, foreground=c)
        self.vid_tree.bind("<<TreeviewSelect>>", lambda _e: self._update_sel())
        self.vid_tree.bind("<Button-3>", self._vid_menu)
        self.vid_tree.bind("<Double-1>", lambda _e: self.edit_video())
        self.vid_tree.bind("<Delete>", lambda _e: self.delete_videos())

        self.empty_lbl = tk.Label(
            self.vid_tree._body, text="Chưa có video nào trong bảng\nBấm 'Thư mục' hoặc 'Tải Video' để nạp video",
            bg="#ffffff", fg=MUTED, font=FONT, justify="center",
        )
        paned.add(bottom, weight=1)

        # Collapsible Log Drawer
        self.log_visible = False
        self.log_frame = tk.Frame(t, bg=BG)
        self.log_text = tk.Text(
            self.log_frame, height=5, bg="#ffffff", fg="#1f2328", insertbackground=CORAL, relief="flat",
            font=("Consolas", 8), highlightthickness=1, highlightbackground=BORDER,
        )
        self.log_text.pack(fill="x", pady=(4, 2))

    # ------------------------------------------------------------ Tab 2: Auto YouTube -> TikTok (Modern 2-Card)
    def _build_tab2(self):
        t, s = self.tab2, self.settings

        # Top Hero Banner
        hero = tk.Frame(t, bg=CARD, highlightthickness=1, highlightbackground=BORDER, padx=14, pady=10)
        hero.pack(fill="x", pady=(0, 8))
        tk.Label(hero, text="⚡ AUTO REUP YOUTUBE → TIKTOK", bg=CARD, fg=CORAL, font=("Segoe UI", 12, "bold")).pack(side="left")
        label(hero, "  Tự động phát hiện video mới · Tải chất lượng cao · Render GPU >61s · Báo Telegram Realtime",
              MUTED, FONT_S, bg=CARD).pack(side="left", padx=6)
        self.yt_badge = tk.Label(hero, text="● SẴN SÀNG", bg="#dcfce7", fg=GREEN, font=FONT_S,
                                 highlightthickness=1, highlightbackground=GREEN, padx=8, pady=2)
        self.yt_badge.pack(side="right")

        self.yv = {
            "yt_interval_sec": tk.StringVar(value=str(s.get("yt_interval_sec", 1200))),
            "yt_recent_min": tk.StringVar(value=str(s.get("yt_recent_min", 1200))),
            "yt_limit": tk.StringVar(value=str(s.get("yt_limit", 5))),
            "yt_threads": tk.StringVar(value=str(s.get("yt_threads", 3))),
            "yt_quality": tk.StringVar(value=str(s.get("yt_quality", "720p (Vừa)"))),
            "yt_cookie_file": tk.StringVar(value=str(s.get("yt_cookie_file", ""))),
            "yt_output_dir": tk.StringVar(value=str(s.get("yt_output_dir", ""))),
            "telegram_token": tk.StringVar(value=str(s.get("telegram_token", ""))),
            "telegram_chat_id": tk.StringVar(value=str(s.get("telegram_chat_id", ""))),
        }

        # Two-column Config Cards
        cfg_row = tk.Frame(t, bg=BG)
        cfg_row.pack(fill="x", pady=(0, 8))

        # Left Config Card: Scan Params + YouTube API v3 Keys
        c_left = tk.Frame(cfg_row, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, padx=12, pady=10)
        c_left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        label(c_left, "⏱ THAM SỐ QUÉT & YOUTUBE DATA API V3 KEYS", CYAN, FONT_B, bg=PANEL).pack(anchor="w", pady=(0, 6))

        r1 = tk.Frame(c_left, bg=PANEL)
        r1.pack(fill="x", pady=(0, 6))
        for txt, key, w in (
            ("Giây quét:", "yt_interval_sec", 5),
            ("Mới (phút):", "yt_recent_min", 5),
            ("Giới hạn:", "yt_limit", 3),
            ("Luồng:", "yt_threads", 3),
        ):
            label(r1, txt, MUTED, FONT_S, bg=PANEL).pack(side="left", padx=(0, 3))
            entry(r1, self.yv[key], w).pack(side="left", padx=(0, 8), ipady=2)
        label(r1, "Chất lượng:", MUTED, FONT_S, bg=PANEL).pack(side="left", padx=(0, 3))
        ttk.Combobox(
            r1, textvariable=self.yv["yt_quality"],
            values=["480p", "720p (Vừa)", "1080p (Nét)", "Tốt nhất"], width=11, state="readonly",
        ).pack(side="left")

        label(c_left, "🔑 YouTube Data API v3 Keys (Mỗi key 1 dòng — tự xoay & khóa 24h khi hết quota):",
              YELLOW, FONT_S, bg=PANEL).pack(anchor="w", pady=(2, 2))
        self.yt_keys_txt = tk.Text(
            c_left, width=52, height=4, bg=INPUT, fg=CYAN, insertbackground=CYAN, relief="flat",
            font=("Consolas", 9), highlightthickness=1, highlightbackground=BORDER,
        )
        self.yt_keys_txt.pack(fill="both", expand=True)
        self.yt_keys_txt.insert("1.0", s.get("yt_api_keys") or "")

        # Right Config Card: Paths, Telegram Bot, 5 Modes & Controls
        c_right = tk.Frame(cfg_row, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, padx=12, pady=10)
        c_right.pack(side="left", fill="both", expand=True, padx=(6, 0))
        label(c_right, "📂 ĐƯỜNG DẪN, TELEGRAM BOT & CHẾ ĐỘ XỬ LÝ", VIOLET, FONT_B, bg=PANEL).pack(anchor="w", pady=(0, 6))

        c_row = tk.Frame(c_right, bg=PANEL)
        c_row.pack(fill="x", pady=2)
        label(c_row, "File Cookie YT:", MUTED, FONT_S, width=13, anchor="w", bg=PANEL).pack(side="left")
        entry(c_row, self.yv["yt_cookie_file"], 40).pack(side="left", fill="x", expand=True, padx=4, ipady=2)
        nbtn(c_row, "Duyệt", lambda: self._pick_file(self.yv["yt_cookie_file"]), BLUE, padx=8, pady=1).pack(side="left")

        o_row = tk.Frame(c_right, bg=PANEL)
        o_row.pack(fill="x", pady=2)
        label(o_row, "Thư mục Output:", MUTED, FONT_S, width=13, anchor="w", bg=PANEL).pack(side="left")
        entry(o_row, self.yv["yt_output_dir"], 40).pack(side="left", fill="x", expand=True, padx=4, ipady=2)
        nbtn(o_row, "Duyệt", lambda: self._pick_dir(self.yv["yt_output_dir"]), BLUE, padx=8, pady=1).pack(side="left")

        tg_row = tk.Frame(c_right, bg=PANEL)
        tg_row.pack(fill="x", pady=2)
        self.tg_on = tk.BooleanVar(value=bool(s.get("telegram_enabled", False)))
        check(tg_row, "Telegram Bot:", self.tg_on, GREEN, bg=PANEL).pack(side="left")
        entry(tg_row, self.yv["telegram_token"], 28).pack(side="left", fill="x", expand=True, padx=4, ipady=2)
        label(tg_row, "Chat ID:", MUTED, FONT_S, bg=PANEL).pack(side="left")
        entry(tg_row, self.yv["telegram_chat_id"], 12).pack(side="left", padx=4, ipady=2)
        nbtn(tg_row, "⚡ Test", self.test_telegram, CYAN, padx=8, pady=1).pack(side="left")

        cb_row = tk.Frame(c_right, bg=PANEL)
        cb_row.pack(fill="x", pady=(6, 6))
        self.yt_fast = tk.BooleanVar(value=bool(s.get("yt_fast_mode", False)))
        self.yt_hidden = tk.BooleanVar(value=bool(s.get("yt_hidden_upload", False)))
        self.yt_gpu = tk.BooleanVar(value=bool(s.get("yt_render_gpu", True)))
        self.yt_61s = tk.BooleanVar(value=bool(s.get("yt_render_shorts_61s", True)))
        self.yt_del = tk.BooleanVar(value=bool(s.get("yt_delete_after_up", True)))

        check(cb_row, "⚡ Giữ Profile", self.yt_fast, FG, bg=PANEL).pack(side="left", padx=(0, 8))
        check(cb_row, "🕶 Chạy Ẩn", self.yt_hidden, FG, bg=PANEL).pack(side="left", padx=6)
        check(cb_row, "🎮 GPU VGA", self.yt_gpu, CYAN, bg=PANEL).pack(side="left", padx=6)
        check(cb_row, "🎬 Shorts >60s", self.yt_61s, CORAL, bg=PANEL).pack(side="left", padx=6)
        check(cb_row, "🗑 Xóa sau Up", self.yt_del, GREEN, bg=PANEL).pack(side="left", padx=6)

        br = tk.Frame(c_right, bg=PANEL)
        br.pack(fill="x", pady=(2, 0))
        nbtn(br, "💾 LƯU CẤU HÌNH", self.save_yt, BLUE, True, pady=4).pack(side="left", padx=(0, 4))
        self.yt_start_btn = nbtn(br, "▶ BẮT ĐẦU THEO DÕI", self.start_yt, GREEN, True, pady=4)
        self.yt_start_btn.pack(side="left", padx=4)
        self.yt_stop_btn = nbtn(br, "◯ DỪNG LẠI", self.stop_yt, RED, False, pady=4)
        self.yt_stop_btn.pack(side="left", padx=4)
        nbtn(br, "⟳ Quét ngay", self.scan_now, VIOLET, pady=4).pack(side="left", padx=4)

        # Channels Card
        ch_card = tk.Frame(t, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        ch_card.pack(fill="both", expand=True, pady=(0, 8))
        ch_bar = tk.Frame(ch_card, bg=CARD, padx=10, pady=6)
        ch_bar.pack(fill="x")
        label(ch_bar, "📺 DANH SÁCH KÊNH YOUTUBE ĐANG THEO DÕI", FG, FONT_B, bg=CARD).pack(side="left")
        nbtn(ch_bar, "🗑 Xóa kênh", self.delete_channel, RED, pady=2).pack(side="right", padx=2)
        nbtn(ch_bar, "✏ Sửa", self.edit_channel, BLUE, pady=2).pack(side="right", padx=2)
        gbtn(ch_bar, "+ THÊM KÊNH YOUTUBE MỚI", self.add_channel, width=190, height=28).pack(side="right", padx=4)

        ycols = [
            ("stt", "STT", 42),
            ("ch", "ID Kênh YouTube", 250),
            ("acc", "Tài khoản TikTok đích", 190),
            ("folder", "Thư mục lưu", 220),
            ("title", "Tiêu đề mặc định", 200),
            ("status", "Trạng thái", 400),
        ]
        fy, self.yt_tree = make_tree(ch_card, ycols, 6)
        fy.config(highlightthickness=0)
        fy.pack(fill="both", expand=True)
        self.yt_tree.bind("<Double-1>", lambda _e: self.edit_channel())
        self.yt_tree.bind("<Delete>", lambda _e: self.delete_channel())
        self.yt_tree.bind("<Button-3>", self._yt_menu)

        # Light Log Console
        self.yt_log_text = tk.Text(
            t, height=8, bg="#ffffff", fg="#1f2328", insertbackground=CORAL, relief="flat",
            font=("Consolas", 9), highlightthickness=1, highlightbackground=BORDER,
        )
        self.yt_log_text.pack(fill="x", pady=(0, 6))

    # --------------------------------------------------------- helpers
    def _pick_file(self, var):
        f = filedialog.askopenfilename()
        if f:
            var.set(f)

    def _pick_dir(self, var):
        d = filedialog.askdirectory()
        if d:
            var.set(d)

    def _mark_dirty(self):
        self.dirty = True

    def _put_yt_log(self, line: str):
        self.yt_logq.put(line)
        self.logq.put(line)

    def _save_ui_settings(self):
        s = config.load()
        try:
            s["threads"] = max(1, int(self.threads_var.get()))
        except ValueError:
            pass
        s["browser_mode"] = self.mode_var.get()
        if hasattr(self, "geoip_var"):
            s["camoufox_geoip"] = bool(self.geoip_var.get())
        config.save(s)
        self.settings = s

    def _on_mode_change(self):
        self._save_ui_settings()
        m = self.mode_var.get()
        labels = {
            "camoufox": "🦊 Camoufox (Firefox C++ Anti-Detect · Hỗ trợ Proxy & VPN GeoIP)",
            "builtin": "🌐 K2D Chrome (Tích hợp - Nhẹ, không cần GPM)",
            "gpm": "⚙ GPM API (Local)",
        }
        self.log(f"🌐 Đã chuyển chế độ trình duyệt sang: {labels.get(m, m)}")

    def _on_upload_done(self, ok: int, fail: int):
        messagebox.showinfo(
            "Thông báo hoàn tất",
            f"Đã hoàn thành tất cả hàng đợi!\n- Thành công: {ok}\n- Thất bại: {fail}",
            parent=self,
        )

    def _pump(self):
        had_log = False
        while not self.logq.empty():
            line = self.logq.get()
            self.log_text.insert("end", line + "\n")
            had_log = True
            mon = getattr(self, "monitor", None)
            if mon is not None and mon.winfo_exists():
                mon.add_log(line)
        if had_log:
            self.log_text.see("end")
        had_yt = False
        while not self.yt_logq.empty():
            line = self.yt_logq.get()
            self.yt_log_text.insert("end", line + "\n")
            had_yt = True
        if had_yt:
            self.yt_log_text.see("end")

        if self.dirty:
            self.dirty = False
            self.refresh()
            self.refresh_channels()

        act = self.runner.activity[:42]
        yt_on = self.yt.running
        m = self.mode_var.get()
        geo = bool(self.geoip_var.get())
        s = self.settings
        n_acc = self._cached_n_acc
        state_key = (act, yt_on, m, geo, n_acc, s.get("gpm_base_url", ""))
        if state_key != self._last_pump_state:
            self._last_pump_state = state_key
            act_fg = RED if act.startswith("✗") else (YELLOW if act.startswith("⚠") else GREEN)
            self.activity_lbl.config(text=act, fg=act_fg)
            self.act_lbl.config(text="Upload:" if "Upload" in act else "Trạng thái:")
            if hasattr(self, "yt_start_btn"):
                self.yt_start_btn.config(
                    state="disabled" if yt_on else "normal",
                    bg="#e2e8f0" if yt_on else GREEN,
                    fg=MUTED if yt_on else "#ffffff",
                )
                self.yt_stop_btn.config(
                    bg=RED if yt_on else "#ffffff",
                    fg="#ffffff" if yt_on else RED,
                )
                self.yt_badge.config(
                    text="● ĐANG CHẠY" if yt_on else "● SẴN SÀNG",
                    fg=CORAL if yt_on else GREEN,
                    highlightbackground=CORAL if yt_on else GREEN,
                    bg="#dbeafe" if yt_on else "#dcfce7",
                )
            if m == "camoufox":
                eng_txt = "🦊 Camoufox C++ (GeoIP)" if geo else "🦊 Camoufox C++"
            elif m == "builtin":
                eng_txt = "K2D Chrome (Tích hợp)"
            else:
                eng_txt = f"GPM ({s['gpm_base_url']})"
            self.status_lbl.config(
                text=f"◈ K2D TOOL  |  Tổng tài khoản: {n_acc}  |  Engine: {eng_txt}  |  v{VERSION}"
            )
        busy = self.runner.running or yt_on or had_log or had_yt
        if not self._closing and self.winfo_exists():
            self._pump_after_id = self.after(300 if busy else 700, self._pump)

    def _toggle_log(self):
        self.log_visible = not self.log_visible
        if self.log_visible:
            self.log_frame.pack(fill="x")
            self.log_btn.config(text="📋 Ẩn Log", fg=GREEN)
        else:
            self.log_frame.pack_forget()
            self.log_btn.config(text="📋 Log", fg=CYAN)

    def log(self, msg: str):
        self.logq.put(datetime.now().strftime("[%H:%M:%S] ") + msg)

    def selected_accounts(self) -> list[int]:
        return [int(i) for i in self.acc_tree.selection()]

    def selected_videos(self) -> list[int]:
        return [int(i) for i in self.vid_tree.selection()]

    # -------------------------------------------------------- refresh
    def sort_by(self, key, rev: bool | None = None):
        if key not in self.SORT:
            return
        if rev is not None:
            self.sort_rev = rev
        else:
            self.sort_rev = (not self.sort_rev) if self.sort_key == key else False
        self.sort_key = key
        self.refresh()

    def refresh(self):
        projs = self.db.projects()
        vals = projs + ["Tất cả"]
        self.project_cb["values"] = vals
        if self.project_var.get() not in vals:
            self.project_var.set(projs[0] if projs else "Tất cả")

        sel = set(self.acc_tree.selection())
        self.acc_tree.delete(*self.acc_tree.get_children())
        kw = entry_val(self.search_e, self.search_var).lower()
        rows = self.db.accounts(self.project_var.get())
        self._cached_n_acc = len(self.db.accounts())
        if self.sort_key and self.sort_key in self.SORT:
            rows = sorted(rows, key=self.SORT[self.sort_key], reverse=self.sort_rev)

        for k, title, _ in self.ACC_COLS:
            arrow = (" ▼" if self.sort_rev else " ▲") if k == self.sort_key else ""
            self.acc_tree.heading(k, text=title + arrow)

        tot_logged = 0
        tot_v30 = 0
        tot_earned = 0.0
        tot_bal = 0.0
        shown_acc = 0
        for n, a in enumerate(rows, 1):
            text = f"{a['profile_id']} {a['profile_name']} {a['username']} {a['email']} {a['proxy']} {a['note']}".lower()
            if kw and kw not in text:
                continue
            shown_acc += 1
            if a["logged"] == "Yes":
                tot_logged += 1
            tot_v30 += int(a["views_30d"] or 0)
            tot_earned += float(a["earned"] or 0)
            tot_bal += float(a["balance"] or 0)
            base_tag = "off" if not a["enabled"] else ("no" if a["logged"] != "Yes" else "yes")
            row_col = (a["color_row"] or "").strip() if "color_row" in a.keys() else ""
            if row_col in ("row_green", "row_yellow", "row_red", "row_purple", "row_blue"):
                tags = (base_tag, row_col)
            else:
                tags = (base_tag, "odd") if (shown_acc % 2 == 0) else (base_tag, "even")
            ck = a["cookie"] or ""
            ck_short = (ck[:14] + "...") if len(ck) > 14 else ck
            up_dir = a["upload_dir"] or "Sẵn sàng"
            avt_path = a["avt_path"] if "avt_path" in a.keys() else ""
            avt_img = self._get_avatar_img(avt_path)
            ins_kw = {"image": avt_img} if avt_img is not None else {}
            self.acc_tree.insert("", "end", iid=str(a["id"]), text="", tags=tags, values=(
                n,
                a["profile_name"] or "",
                "Yes" if a["logged"] == "Yes" else "No",
                a["proxy"] or "",
                a["ptype"] or "http",
                a["username"] or "",
                f"{a['views_30d'] or 0}",
                f"{a['followers'] or 0}",
                f"{a['views_total'] or 0}",
                f"{a['likes'] or 0}",
                f"{a['posts'] or 0}",
                a["email"] or "",
                up_dir,
                a["status"] if a["enabled"] else "Tắt",
                ck_short,
                f"${float(a['earned'] or 0):.2f}",
                f"${float(a['balance'] or 0):.2f}",
                a["cs"] or "No",
                a["rpm"] or "—",
                a["country"] or "",
                a["kyc"] or "No",
                a["note"] or "",
                a["reapply"] or "No",
                a["privacy"] or "PUBLIC",
                a["vat"] or "No",
                a["vvp"] or 0,
                a["paypal"] or "No",
            ), **ins_kw)

        # Cập nhật 4 thẻ KPI tổng quan
        if hasattr(self, "kpis"):
            self.kpis["accounts"][0].config(text=f"{shown_acc} kênh")
            self.kpis["accounts"][1].config(text=f"✓ {tot_logged} đã đăng nhập")
            self.kpis["views30"][0].config(text=f"{tot_v30:,}")
            self.kpis["views30"][1].config(text=f"Dự án: {self.project_var.get()}")
            self.kpis["revenue"][0].config(text=f"${tot_earned:,.2f}")
            self.kpis["revenue"][1].config(text=f"Số dư ví: ${tot_bal:,.2f}")
            pend = sum(1 for v in self.db.videos(include_unassigned=True) if v["status"] == "pending")
            self.kpis["queue"][0].config(text=f"{pend} video")
            self.kpis["queue"][1].config(text="Sẵn sàng đăng tải")

        keep = [i for i in sel if self.acc_tree.exists(i)]
        if keep:
            self.acc_tree.selection_set(keep)
        self._update_acc_sel()
        self.refresh_videos()
        self.refresh_channels()

    def _on_acc_select(self, _e=None):
        self._update_acc_sel()
        if self._vid_after_id:
            try:
                self.after_cancel(self._vid_after_id)
            except tk.TclError:
                pass
        self._vid_after_id = self.after(120, self._flush_refresh_videos)

    def _flush_refresh_videos(self):
        self._vid_after_id = None
        self.refresh_videos()

    def _update_acc_sel(self):
        if hasattr(self, "acc_sel_lbl"):
            total = len(self.acc_tree.get_children())
            sel = len(self.acc_tree.selection())
            self.acc_sel_lbl.config(text=f"Chọn: {sel}/{total}", fg=CORAL if sel > 1 else CYAN)

    def _probe_duration_sync(self, path: str) -> str:
        """Đọc thời lượng video bằng ffprobe ở chế độ ẨN (không bao giờ nháy cửa sổ CMD)."""
        ff = shutil.which("ffprobe")
        if not ff or not Path(path).exists():
            return ""
        try:
            cf = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
            r = subprocess.run(
                [ff, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                capture_output=True, timeout=8, creationflags=cf,
            )
            sec = int(float(r.stdout.decode(errors="ignore").strip() or 0))
            return f"{sec // 60:02d}:{sec % 60:02d}" if sec >= 0 else ""
        except Exception:
            return ""

    def _probe_durations_bg(self, pending: list[tuple[str, str]]) -> None:
        """Đọc ngầm thời lượng các video chưa có cache rồi điền dần ngay vào cột Duration trong bảng."""
        if not pending:
            return
        if not hasattr(self, "_dur_inflight"):
            self._dur_inflight: set[str] = set()
        todo = [(iid, p) for iid, p in pending if p not in self._dur_cache and p not in self._dur_inflight]
        if not todo:
            return
        for _, p in todo:
            self._dur_inflight.add(p)

        def _worker():
            from concurrent.futures import ThreadPoolExecutor

            def _one(item: tuple[str, str]) -> tuple[str, str, str]:
                iid, path = item
                dur = self._probe_duration_sync(path)
                self._dur_cache[path] = dur
                self._dur_inflight.discard(path)
                return iid, path, dur

            def _apply_batch(batch: list[tuple[str, str, str]]):
                if not self.winfo_exists():
                    return
                for iid, _path, dur in batch:
                    if self.vid_tree.exists(iid):
                        vals = list(self.vid_tree.item(iid, "values") or ())
                        if len(vals) > 2:
                            vals[2] = dur
                            self.vid_tree.item(iid, values=vals)

            batch: list[tuple[str, str, str]] = []
            with ThreadPoolExecutor(max_workers=4) as ex:
                for res in ex.map(_one, todo):
                    if self._closing:
                        return
                    batch.append(res)
                    if len(batch) >= 6:
                        chunk, batch = batch, []
                        try:
                            self.after(0, _apply_batch, chunk)
                        except (RuntimeError, tk.TclError):
                            return
            if batch and not self._closing:
                try:
                    self.after(0, _apply_batch, batch)
                except (RuntimeError, tk.TclError):
                    return

        threading.Thread(target=_worker, daemon=True).start()

    def refresh_videos(self):
        accs = self.selected_accounts()
        if accs:
            rows = []
            for a in accs:
                rows += self.db.videos(a)
            # Nếu các tài khoản đang chọn không có video riêng, hiển thị tất cả (kể cả video chưa gán kênh)
            if not rows:
                rows = self.db.videos(include_unassigned=True)
        else:
            rows = self.db.videos(include_unassigned=True)

        kw = entry_val(self.vsearch_e, self.vsearch).lower()
        rows = [v for v in rows if not kw or kw in (v["caption"] + v["path"]).lower()]
        sel = set(self.vid_tree.selection())
        self.vid_tree.delete(*self.vid_tree.get_children())
        st_map = {"pending": "Sẵn sàng", "running": "Đang đăng", "done": "Hoàn tất", "failed": "Lỗi", "blocked": "Bị chặn"}
        need_probe: list[tuple[str, str]] = []
        for n, v in enumerate(rows, 1):
            title = v["caption"] or Path(v["path"]).name
            up_to = v["username"] or v["profile_name"] or ""
            stripe = "odd" if (n % 2 == 0) else "even"
            iid = str(v["id"])
            if len(rows) <= 300:
                if v["path"] in self._dur_cache:
                    dur_txt = self._dur_cache[v["path"]]
                else:
                    dur_txt = "..."
                    need_probe.append((iid, v["path"]))
            else:
                dur_txt = self._dur_cache.get(v["path"], "")
            self.vid_tree.insert("", "end", iid=iid, tags=(v["status"], stripe), values=(
                n,
                title,
                dur_txt,
                {"public": "PUBLIC", "friends": "FRIENDS", "private": "PRIVATE"}.get(v["privacy"], "PUBLIC"),
                v["schedule_at"] or "",
                up_to,
                st_map.get(v["status"], v["status"]),
                v["source"] or "Máy tính",
                v["path"],
                v["cover"] or "",
                v["uid"] or str(v["id"]),
            ))
        keep = [i for i in sel if self.vid_tree.exists(i)]
        if keep:
            self.vid_tree.selection_set(keep)
        self.total_videos = len(rows)
        self._update_sel()
        if rows:
            self.empty_lbl.place_forget()
        else:
            self.empty_lbl.place(relx=0.5, rely=0.5, anchor="center")
        if need_probe:
            self._probe_durations_bg(need_probe)

    def _update_sel(self):
        self.sel_lbl.config(text=f"  Đã chọn {len(self.vid_tree.selection())}/{getattr(self, 'total_videos', 0)}")

    # ------------------------------------------------- menu bar actions
    def _popup(self, widget, items):
        m = tk.Menu(self, tearoff=0, bg="#ffffff", fg=FG, activebackground="#86c88a", activeforeground="#111111",
                    font=FONT, bd=0)
        for it in items:
            if it is None:
                m.add_separator()
            else:
                m.add_command(label=it[0], command=it[1])
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def menu_api(self, w):
        self._popup(w, [
            ("🍪 Import cookie cho tài khoản đã chọn...", self.import_cookie),
            ("🔄 Đồng bộ toàn bộ profile từ GPM", self.show_all),
        ])

    def open_trash(self, _w=None):
        AccountTrashDlg(self)

    def show_help(self, _w=None):
        messagebox.showinfo("Hướng dẫn sử dụng K2D TOOL v2.0", (
            "1. Chọn trình duyệt ở góc phải thanh Dự án: 🦊 Camoufox (Firefox C++ miễn phí, hỗ trợ Proxy & VPN GeoIP), "
            "🌐 K2D Chrome hoặc ⚙ GPM API.\n"
            "2. Bấm 'Add 1 profile', 'Add nhiều' hoặc 'Nhập / Xuất Excel' để thêm tài khoản; gán Proxy từ 'Kho Proxy'.\n"
            "3. Chuột phải tài khoản > 'Mở Trình Duyệt' đăng nhập trực tiếp -> đóng cửa sổ là tự lưu Cookie!\n"
            "4. Quét chỉ số kênh (tự lấy Avatar + Views 30d + Follow + View) và toàn bộ mục '💰 TikTok Beta & Kiếm tiền' "
            "(BKT, KYC, QG, Doanh thu, PayPal, Kháng cáo) chạy thuần HTTP siêu tốc.\n"
            "5. Ở Bảng video: nạp file ('Máy tính') hoặc tải đa nguồn ('Tải Video') -> 'Edit Video' (FFmpeg GPU / >61s) "
            "-> chuột phải 'Chọn kênh upload' -> '▶ Bắt đầu Upload'!"
        ))

    def cleanup_browsers(self, _w=None):
        n = LOCAL.stop_all() + CAMOUFOX.stop_all()
        caches = clean_browser_cache()
        removed = 0
        for f in SCREENSHOT_DIR.glob("*.png"):
            try:
                f.unlink()
                removed += 1
            except OSError:
                pass
        messagebox.showinfo(
            "Dọn dẹp trình duyệt",
            f"Đã đóng {n} tiến trình trình duyệt cục bộ, dọn {caches} thư mục cache và xóa {removed} ảnh lỗi cũ.",
        )

    def open_settings(self, _w=None):
        SettingsDlg(self)
        self.settings = config.load()
        self.refresh()

    # ----------------------------------------------------------- projects
    def new_project(self):
        d = FormDlg(self, "Tạo dự án mới", [("name", "Tên dự án mới:", "")], "Tạo").result
        if d and d["name"]:
            self.db.create_project(d["name"])
            for i in self.selected_accounts():
                self.db.update_account(i, project=d["name"])
            self.project_var.set(d["name"])
            self.refresh()
            self.log(f"+ Đã tạo dự án '{d['name']}'")

    def delete_project(self):
        name = self.project_var.get()
        if name in ("Tất cả", "Dự án mặc định"):
            messagebox.showinfo("Xóa dự án", "Không thể xóa 'Tất cả' hoặc 'Dự án mặc định'.")
            return
        rows = self.db.accounts(name)
        if messagebox.askyesno("Xóa dự án", f"Xóa dự án '{name}' và chuyển {len(rows)} tài khoản vào Thùng rác?"):
            for a in rows:
                self.db.update_account(a["id"], deleted=1)
            self.db.remove_project(name)
            self.project_var.set("Dự án mặc định")
            self.refresh()

    def show_all(self):
        self.project_var.set("Tất cả")
        for e, v in ((self.search_e, self.search_var), (self.vsearch_e, self.vsearch)):
            v.set("")
            ph = getattr(e, "_placeholder", "")
            if ph:
                e._has_ph = True
                e.delete(0, "end")
                e.insert(0, ph)
                e.config(fg=MUTED)
        self.acc_tree.selection_remove(*self.acc_tree.selection())
        try:
            n = sync_profiles(self.db)
            if n:
                self.log(f"🔄 Đồng bộ {n} profile từ GPM")
        except Exception as e:  # noqa: BLE001
            self.log(f"⚠ Không đồng bộ được GPM: {e}")
        self.refresh()

    # ---------------------------------------------------------- accounts
    def _gpm(self) -> GPMClient:
        s = config.load()
        return GPMClient(s["gpm_base_url"], s["gpm_flavor"])

    @staticmethod
    def _raw_proxy(proxy: str, ptype: str) -> str:
        if not proxy or "://" in proxy:
            return proxy
        return f"socks5://{proxy}" if ptype == "socks5" else proxy

    def add_profile(self):
        mode = self.mode_var.get()
        d = ProfileDlg(self, mode).result
        if not d:
            return
        try:
            pid = d.pop("profile_id", "").strip()
            create = d.pop("create", True)
            if not pid:
                if create and mode == "gpm":
                    pid = self._gpm().create_profile(d["profile_name"], self._raw_proxy(d["proxy"], d["ptype"])).id
                else:
                    pid = "local-" + uuid.uuid4().hex[:10]
                    load_or_create_fingerprint(pid)
                    if mode == "camoufox":
                        load_or_create_camoufox_fp(pid)
            project = self.project_var.get() if self.project_var.get() != "Tất cả" else "Dự án mặc định"
            name = d.pop("profile_name")
            btype = "local" if (mode in ("camoufox", "builtin") or pid.startswith("local-")) else "gpm"
            self.db.add_account(pid, name, project=project, browser_type=btype, **d)
            eng_lbl = "Camoufox C++" if mode == "camoufox" else ("K2D Chrome" if btype == "local" else "GPM")
            self.log(f"+ Đã thêm hồ sơ {name} ({eng_lbl})")
        except GPMError as e:
            messagebox.showerror("GPM", str(e))
        self.refresh()

    def add_many(self):
        BulkAddDlg(self)
        self.refresh()

    def edit_account(self):
        ids = self.selected_accounts()
        if not ids:
            return
        a = self.db.account(ids[0])
        d = ProfileDlg(self, self.mode_var.get(), a).result
        if d:
            d.pop("create", None)
            new_pid = d.pop("profile_id", "").strip()
            if new_pid and new_pid != a["profile_id"]:
                d["profile_id"] = new_pid
            self.db.update_account(ids[0], **d)
            # Đồng bộ proxy/tên sang GPM nếu có
            if not str(a["profile_id"]).startswith("local-"):
                try:
                    self._gpm().update_profile(a["profile_id"], name=d["profile_name"],
                                               raw_proxy=self._raw_proxy(d["proxy"], d["ptype"]))
                except Exception:
                    pass
            self.refresh()

    def import_cookie(self):
        ids = self.selected_accounts()
        if len(ids) != 1:
            messagebox.showinfo("Cookie", "Chọn đúng 1 tài khoản.")
            return
        txt = TextDlg(self, "Import cookie", "Dán cookie dạng  a=b; c=d  hoặc JSON / J2Team", "Lưu").result
        if txt is not None:
            self.db.update_account(ids[0], cookie=txt)
            self.refresh()

    # --------------------------------------------------- Streamlined TikTok Beta Account Context Menu
    def _acc_menu(self, event):
        row = self.acc_tree.identify_row(event.y)
        if row and row not in self.acc_tree.selection():
            self.acc_tree.selection_set(row)

        def _sub(parent):
            return tk.Menu(parent, tearoff=0, bg="#ffffff", fg=FG,
                           activebackground="#86c88a", activeforeground="#111111", font=FONT)

        m = _sub(self)
        m.config(bd=1)
        run = self.run_task

        # Submenu 1: TikTok Beta & Kiếm tiền (gom gọn toàn bộ chức năng Creator Rewards)
        beta_m = _sub(m)
        for item in (
            ("🎯 Check tình trạng Bật Kiếm Tiền (BKT)", lambda: run("check_bkt")),
            ("⚡ Gửi đơn đăng ký Bật Kiếm Tiền", lambda: run("apply_bkt")),
            ("🪪 Check tình trạng KYC (Xác minh danh tính)", lambda: run("check_kyc")),
            ("🌍 Check Quốc gia tài khoản (QG)", lambda: run("country")),
            ("💵 Quét Doanh thu & Số dư ($Earned / $Balance)", lambda: run("scan_revenue")),
            None,
            ("🔍 Check tài khoản PayPal liên kết", lambda: run("check_paypal")),
            ("💳 Thêm liên kết PayPal (Bypass OTP)", lambda: run("link_paypal")),
            ("💲 Cài đặt Min Pay rút tiền", self.set_min_pay),
            None,
            ("🛡 Kháng cáo Kênh / Video (Auto Appeal)", self.open_auto_appeal),
            ("⚠ Rút khỏi Quỹ Kiếm Tiền (Opt-out)", self.opt_out_crp),
        ):
            if item is None:
                beta_m.add_separator()
            else:
                beta_m.add_command(label=item[0], command=item[1])

        # Submenu 2: Hồ sơ & Trình duyệt
        prof_m = _sub(m)
        for item in (
            ("✏ Sửa thông tin tài khoản", self.edit_account),
            ("🔑 Đăng nhập TikTok tự động", lambda: run("auto_login")),
            ("📧 Đăng nhập Hotmail tự động", lambda: run("hotmail_login")),
            None,
            ("👤 Đổi Tên / Bio / Avatar hàng loạt", self.open_bulk_edit_profile),
            ("🔒 Đổi Riêng tư TK / Ẩn Video hàng loạt", self.open_bulk_privacy),
            ("🎲 Random Fingerprint (Camoufox / Chrome)", self.randomize_fingerprints),
            ("🗑 Thùng rác Video TikTok (30 ngày)", self.open_video_trash),
        ):
            if item is None:
                prof_m.add_separator()
            else:
                prof_m.add_command(label=item[0], command=item[1])

        # Submenu 3: Copy thông tin
        copy_m = _sub(m)
        for lbl_c, k in (
            ("Copy ID TikTok", "username"),
            ("Copy Link Kênh", "channel_url"),
            ("Copy Cookie", "cookie"),
            ("Copy Proxy", "proxy"),
            ("Copy Email", "email"),
            ("Copy Full (ID|Pass|Email|PassMail|Cookie)", "full"),
        ):
            copy_m.add_command(label=lbl_c, command=lambda k=k: self.copy_field(k))

        # Submenu 4: Đánh dấu màu dòng
        color_m = _sub(m)
        for lbl_col, tag_col in (
            ("🟢 Xanh lá (Kênh ngon / BKT)", "row_green"),
            ("🟡 Vàng (Đang nuôi / Chờ duyệt)", "row_yellow"),
            ("🔴 Đỏ (Cảnh báo / Dính gậy)", "row_red"),
            ("🟣 Tím (VIP / Ưu tiên)", "row_purple"),
            ("🔵 Xanh ngọc (Mới tạo)", "row_blue"),
            ("⬜ Xóa màu đánh dấu", ""),
        ):
            color_m.add_command(label=lbl_col, command=lambda tc=tag_col: self.set_row_color(tc))

        # Submenu 5: Xuất / Nhập dữ liệu (gom TXT + Excel + CSV về 1 mối)
        io_m = _sub(m)
        io_m.add_command(label="📄 Xuất thông tin tài khoản (TXT)...", command=self.export_txt)
        io_m.add_command(label="📊 Xuất danh sách ra Excel (.xlsx)...", command=self.export_excel)
        io_m.add_command(label="📑 Xuất danh sách ra CSV (.csv)...", command=self.export_csv)
        io_m.add_separator()
        io_m.add_command(label="📥 Nhập tài khoản từ Excel / CSV...", command=self.import_excel)

        items = [
            ("🌐 Mở Trình Duyệt (Đăng nhập trực tiếp)", lambda: run("open")),
            ("🍪 Lấy Cookie từ Trình duyệt đang mở", lambda: run("sync_cookie_from_browser")),
            None,
            ("📈 Quét chỉ số kênh (Avt, Views 30d, Follow, View)", lambda: run("full")),
            ("🔍 Check Login (Yes / No)", lambda: run("check")),
            ("📊 Thống kê video kênh (bảng chi tiết)", lambda: self.open_profile_data(tab=1)),
            None,
            ("💰 TikTok Beta & Kiếm tiền", beta_m),
            ("🔧 Hồ sơ & Trình duyệt", prof_m),
            None,
            ("🔗 Cài đặt Proxy hàng loạt", self.bulk_proxy),
            ("📂 Chuyển sang dự án khác", self.set_project),
            ("📁 Đặt Thư mục Upload riêng", self.set_upload_dir),
            ("📥 Nạp Video từ Folder riêng", self.load_folder_picker),
            None,
            ("🎨 Đánh dấu màu dòng", color_m),
            ("📋 Copy thông tin", copy_m),
            ("📤 Xuất / Nhập dữ liệu (TXT / Excel)", io_m),
            None,
            ("❌ Xóa tài khoản (vào Thùng rác)", self.delete_accounts),
        ]
        for it in items:
            if it is None:
                m.add_separator()
            elif isinstance(it[1], tk.Menu):
                m.add_cascade(label=it[0], menu=it[1])
            else:
                m.add_command(label=it[0], command=it[1])
        m.tk_popup(event.x_root, event.y_root)

    # --------------------------------------------------- Account Actions
    def copy_field(self, key):
        vals = []
        for i in self.selected_accounts():
            a = self.db.account(i)
            if not a:
                continue
            if key == "channel_url":
                vals.append(f"https://www.tiktok.com/@{a['username']}")
            elif key == "full":
                vals.append("|".join(str(a[k] or "") for k in ("username", "password", "email", "passmail", "cookie")))
            else:
                vals.append(str(a[key] or ""))
        self.clipboard_clear()
        self.clipboard_append("\n".join(vals))
        self.log(f"📋 Đã copy {len(vals)} dòng ({key})")

    def open_auto_appeal(self):
        ids = self.selected_accounts()
        if not ids:
            messagebox.showinfo("Kháng cáo", "Chọn ít nhất 1 tài khoản trước.")
            return
        a = self.db.account(ids[0])
        if len(ids) > 1:
            hdr = f"{len(ids)} tài khoản đang chọn"
            res = AutoAppealDlg(self, hdr, "(Tự động theo từng kênh)").result
            if res:
                if res["target"].startswith("(Tự động"):
                    res["target"] = ""
                self.run_task("appeal", extra=res)
        else:
            res = AutoAppealDlg(self, a["username"] or a["profile_name"]).result
            if res:
                self.run_task("appeal", extra=res)

    def opt_out_crp(self):
        ids = self.selected_accounts()
        if not ids:
            return
        if messagebox.askyesno("Rút khỏi Quỹ Kiếm Tiền",
                               f"Xác nhận rút {len(ids)} tài khoản khỏi Chương trình Creator Rewards (Opt-out)?"):
            self.run_task("opt_out_crp")

    def set_min_pay(self):
        ids = self.selected_accounts()
        if not ids:
            return
        amt = MinPayDlg(self).result
        if amt:
            self.run_task("set_min_pay", extra={"amount": amt})

    def bulk_proxy(self):
        ids = self.selected_accounts()
        if not ids:
            messagebox.showinfo("Proxy", "Chọn ít nhất 1 tài khoản trước.")
            return
        lines = BulkProxyDlg(self, len(ids)).result
        if not lines:
            return
        synced = 0
        for idx, acc_id in enumerate(ids):
            px = lines[idx] if idx < len(lines) else lines[-1]
            self.db.update_account(acc_id, proxy=px)
            a = self.db.account(acc_id)
            if self.mode_var.get() == "gpm" and a and (a["browser_type"] or "gpm").lower() == "gpm" and not str(a["profile_id"]).startswith("local-"):
                try:
                    self._gpm().update_profile(a["profile_id"], raw_proxy=self._raw_proxy(px, a["ptype"]))
                    synced += 1
                except Exception:
                    pass
        self.log(f"🔗 Đã cập nhật Proxy cho {len(ids)} tài khoản (đồng bộ GPM: {synced})")
        self.refresh()

    def set_project(self):
        ids = self.selected_accounts()
        if not ids:
            return
        proj = MoveProjectDlg(self, self.db.projects(), len(ids)).result
        if proj:
            self.db.create_project(proj)
            for i in ids:
                self.db.update_account(i, project=proj)
            self.log(f"📂 Đã chuyển {len(ids)} tài khoản sang dự án '{proj}'")
            self.refresh()

    def export_txt(self):
        ids = self.selected_accounts()
        accs = [self.db.account(i) for i in ids] if ids else self.db.accounts(self.project_var.get())
        accs = [a for a in accs if a]
        if not accs:
            messagebox.showinfo("Xuất TXT", "Không có tài khoản nào để xuất.")
            return
        ExportTxtDlg(self, accs)

    # ------------------------------------------------- Pro Features (Excel / Proxy / Edit Video / Download / Profile / Privacy / Row Color)
    def menu_excel(self, w):
        self._popup(w, [
            ("📥 Nhập tài khoản từ Excel (.xlsx / .csv)...", self.import_excel),
            ("📤 Xuất danh sách tài khoản ra Excel (.xlsx)...", self.export_excel),
            ("📄 Xuất danh sách tài khoản ra CSV (.csv)...", self.export_csv),
        ])

    def _target_accounts_for_export(self):
        ids = self.selected_accounts()
        accs = [self.db.account(i) for i in ids] if ids else self.db.accounts(self.project_var.get())
        return [a for a in accs if a]

    def export_excel(self):
        accs = self._target_accounts_for_export()
        if not accs:
            messagebox.showinfo("Xuất Excel", "Không có tài khoản nào để xuất.")
            return
        fp = filedialog.asksaveasfilename(
            title="Xuất danh sách tài khoản ra Excel (.xlsx)",
            defaultextension=".xlsx",
            initialfile=f"k2d_accounts_{datetime.now():%Y%m%d_%H%M}.xlsx",
            filetypes=[("Excel Workbook (*.xlsx)", "*.xlsx")],
        )
        if not fp:
            return
        try:
            export_accounts_excel(fp, accs)
            self.log(f"📊 Đã xuất {len(accs)} tài khoản ra Excel: {fp}")
            messagebox.showinfo("Xuất Excel thành công", f"Đã xuất {len(accs)} tài khoản ra file:\n{fp}")
        except Exception as e:
            messagebox.showerror("Lỗi xuất Excel", str(e))

    def export_csv(self):
        accs = self._target_accounts_for_export()
        if not accs:
            messagebox.showinfo("Xuất CSV", "Không có tài khoản nào để xuất.")
            return
        fp = filedialog.asksaveasfilename(
            title="Xuất danh sách tài khoản ra CSV",
            defaultextension=".csv",
            initialfile=f"k2d_accounts_{datetime.now():%Y%m%d_%H%M}.csv",
            filetypes=[("CSV UTF-8 (*.csv)", "*.csv")],
        )
        if not fp:
            return
        try:
            export_accounts_csv(fp, accs)
            self.log(f"📄 Đã xuất {len(accs)} tài khoản ra CSV: {fp}")
            messagebox.showinfo("Xuất CSV thành công", f"Đã xuất {len(accs)} tài khoản ra file:\n{fp}")
        except Exception as e:
            messagebox.showerror("Lỗi xuất CSV", str(e))

    def import_excel(self):
        fp = filedialog.askopenfilename(
            title="Chọn file Excel (.xlsx) hoặc CSV (.csv) chứa tài khoản",
            filetypes=[("Excel / CSV", "*.xlsx *.csv"), ("Excel (*.xlsx)", "*.xlsx"), ("CSV (*.csv)", "*.csv")],
        )
        if not fp:
            return
        try:
            items = import_accounts_spreadsheet(fp)
        except Exception as e:
            messagebox.showerror("Lỗi đọc file", f"Không đọc được file:\n{e}")
            return
        if not items:
            messagebox.showwarning("File trống", "Không tìm thấy dòng tài khoản hợp lệ nào trong file.")
            return
        create_gpm = False
        if self.mode_var.get() == "gpm":
            create_gpm = messagebox.askyesno(
                "Nhập Excel / CSV",
                f"Đọc được {len(items)} tài khoản từ file.\n\n"
                "Tự động tạo Profile mới trên GPM cho từng tài khoản?\n"
                "(Chọn 'No' để tạo profile K2D Browser tích hợp trên máy)",
            )
        cur_proj = self.project_var.get()
        default_proj = cur_proj if cur_proj != "Tất cả" else "Dự án mặc định"
        added = 0
        for row in items:
            uname = row.get("username", "").lstrip("@")
            email = row.get("email", "")
            name = row.get("profile_name") or uname or (email.split("@")[0] if email else f"Acc_{added + 1}")
            px = row.get("proxy", "")
            pt = row.get("ptype", "http") or "http"
            proj = row.get("project") or default_proj
            self.db.create_project(proj)
            pid = ""
            if create_gpm:
                try:
                    pid = self._gpm().create_profile(name, self._raw_proxy(px, pt)).id
                except Exception:
                    pid = ""
            if not pid:
                pid = "local-" + uuid.uuid4().hex[:10]
                load_or_create_fingerprint(pid)
            extra = {k: v for k, v in row.items() if k not in ("profile_name", "project", "profile_id")}
            extra["username"] = uname
            extra["ptype"] = pt
            btype = "local" if pid.startswith("local-") else "gpm"
            self.db.add_account(pid, name, project=proj, browser_type=btype, **extra)
            added += 1
        self.refresh()
        self.log(f"📥 Đã nhập thành công {added} tài khoản từ {Path(fp).name}")
        messagebox.showinfo("Nhập thành công", f"Đã nhập {added} tài khoản từ:\n{Path(fp).name}")

    def set_row_color(self, color_tag: str):
        ids = self.selected_accounts()
        if not ids:
            return
        for i in ids:
            self.db.update_account(i, color_row=color_tag)
        self.refresh()
        self.log(f"🎨 Đã {'gắn màu' if color_tag else 'xóa màu'} cho {len(ids)} dòng tài khoản")

    def randomize_fingerprints(self):
        ids = self.selected_accounts()
        if not ids:
            messagebox.showinfo("Random Fingerprint", "Chọn ít nhất 1 tài khoản trước.")
            return
        use_cf = self.mode_var.get() == "camoufox"
        lines = []
        for i in ids:
            a = self.db.account(i)
            if not a:
                continue
            pid = str(a["profile_id"])
            if use_cf:
                cfp = randomize_camoufox_fp(pid)
                randomize_fingerprint(pid)
                lines.append(f"• {a['profile_name']}: [Camoufox C++] {summarize_fp(cfp)}")
            else:
                fp = randomize_fingerprint(pid)
                lines.append(f"• {a['profile_name']}: {fp['webgl_renderer'][:46]} | {fp['hardware_concurrency']} CPU | {fp['device_memory']}GB")
        self.log(f"🎲 Đã Random Fingerprint mới cho {len(lines)} profile")
        messagebox.showinfo("Random Fingerprint thành công", "\n".join(lines[:10]) + ("\n..." if len(lines) > 10 else ""))

    def open_proxy_store(self, _w=None):
        ProxyStoreDlg(self)

    def open_multi_download(self, _w=None):
        MultiDownloadDlg(self)

    def open_batch_video_edit(self, _w=None):
        vids = self.selected_videos() or [int(i) for i in self.vid_tree.get_children()]
        if not vids:
            messagebox.showinfo("Edit Video", "Chưa có video nào trong bảng để chỉnh sửa.\nHãy nạp thư mục video hoặc tải video trước.")
            return
        BatchVideoEditDlg(self, vids)

    def open_bulk_edit_profile(self):
        ids = self.selected_accounts()
        if not ids:
            messagebox.showinfo("Đổi thông tin hồ sơ", "Hãy chọn ít nhất 1 tài khoản trước.")
            return
        res = BulkEditProfileDlg(self, ids).result
        if res:
            self.run_task("bulk_edit_profile", extra=res)

    def open_bulk_privacy(self):
        ids = self.selected_accounts()
        if not ids:
            messagebox.showinfo("Riêng tư hàng loạt", "Hãy chọn ít nhất 1 tài khoản trước.")
            return
        res = BulkPrivacyDlg(self, len(ids)).result
        if res:
            self.run_task(res["task"], extra=res["extra"])

    def set_upload_dir(self):
        ids = self.selected_accounts()
        if not ids:
            return
        d = filedialog.askdirectory(title="Chọn Thư mục Upload riêng cho tài khoản")
        if d:
            for i in ids:
                self.db.update_account(i, upload_dir=d)
            self.log(f"📁 Đã gắn thư mục upload riêng cho {len(ids)} tài khoản: {d}")
            self.refresh()

    def load_folder_picker(self):
        """25. Load Video Folder Riêng — chọn 1 TK sẽ mở hộp chọn file; chọn nhiều TK sẽ tự nạp toàn bộ video từ thư mục riêng của từng TK."""
        ids = self.selected_accounts()
        if not ids:
            return
        if len(ids) > 1:
            total = 0
            loaded_accs = 0
            for acc_id in ids:
                a = self.db.account(acc_id)
                if a and a["upload_dir"] and Path(a["upload_dir"]).is_dir():
                    n = self.db.load_folder(acc_id, a["upload_dir"], source="Folder")
                    total += n
                    loaded_accs += 1
            messagebox.showinfo(
                "Load Video hàng loạt",
                f"Đã nạp thành công {total} video từ thư mục riêng của {loaded_accs}/{len(ids)} tài khoản đang chọn!",
            )
            self.refresh_videos()
            return
        a = self.db.account(ids[0])
        init_dir = a["upload_dir"] if a and a["upload_dir"] and Path(a["upload_dir"]).is_dir() else str(Path.home())
        files = filedialog.askopenfilenames(
            title=f"Chọn Video để Load vào bảng (@{a['username'] or a['profile_name']})",
            initialdir=init_dir,
            filetypes=[("Video Files", "*.mp4 *.mov *.webm *.m4v *.mkv *.avi"), ("All Files", "*.*")],
        )
        if files:
            added = self.db.load_files(ids[0], list(files), source="Folder")
            messagebox.showinfo("Load Video thành công",
                                f"Đã nạp thành công {added} video từ folder riêng của tài khoản @{a['username'] or a['profile_name']}!")
            self.refresh_videos()

    def open_video_trash(self):
        ids = self.selected_accounts()
        if not ids:
            messagebox.showinfo("Thùng Rác Video", "Chọn 1 tài khoản trước.")
            return
        VideoTrashDlg(self, ids[0])

    def delete_accounts(self):
        ids = self.selected_accounts()
        if ids and messagebox.askyesno("Xóa tài khoản",
                                       f"Đưa {len(ids)} tài khoản vào Thùng rác?\n(Profile GPM vẫn được giữ nguyên cho đến khi xóa vĩnh viễn trong Thùng rác)"):
            for i in ids:
                self.db.update_account(i, deleted=1)
            self.refresh()

    # ----------------------------------------------------------- running
    def run_task(self, task: str, extra: dict | None = None):
        self._save_ui_settings()
        ids = self.selected_accounts()
        if not ids:
            if not messagebox.askyesno("Chưa chọn",
                                       "Chưa chọn tài khoản nào. Chạy cho TẤT CẢ tài khoản đang hiển thị?"):
                return
            ids = [int(i) for i in self.acc_tree.get_children()]
        ids = [i for i in ids if self.db.account(i) and self.db.account(i)["enabled"]]
        if ids:
            self.runner.start(task, ids, extra=extra)

    def start_upload(self):
        self._save_ui_settings()
        # Ưu tiên các tài khoản đang có video chờ upload trong bảng
        vids = self.selected_videos()
        if vids:
            acc_ids = []
            for vid in vids:
                r = self.db.q("SELECT account_id FROM videos WHERE id=?", (vid,))
                if r and r[0][0] and r[0][0] not in acc_ids:
                    acc_ids.append(r[0][0])
                    self.db.update_video(vid, queued=1)
        else:
            acc_ids = list({r["account_id"] for r in self.db.videos(include_unassigned=False) if r["status"] == "pending"})
        if not acc_ids:
            acc_ids = self.selected_accounts()
        if not acc_ids:
            messagebox.showinfo("Upload", "Chưa có video nào được gán kênh Upload! Hãy chọn video -> Chuột phải -> Chọn kênh upload.")
            return
        self.open_monitor()
        self.runner.start("upload", acc_ids)

    def open_monitor(self):
        if getattr(self, "monitor", None) and self.monitor.winfo_exists():
            self.monitor.lift()
            return
        self.monitor = MonitorWindow(self)

    def open_profile_data(self, tab: int = 1, rescan: bool = False):
        ids = self.selected_accounts()
        if not ids:
            messagebox.showinfo("Dữ liệu hồ sơ", "Chọn ít nhất 1 tài khoản.")
            return
        # Nếu đang chọn nhiều tài khoản & quét video/VVP -> chạy song song tất cả các kênh đã chọn cùng lúc!
        if len(ids) > 1 and (rescan or tab in (1, 2)):
            self.run_task("videos")
            return
        win = ProfileDataWindow(self, ids[0], tab, rescan=False)
        if rescan:
            win.scan("vvp" if tab == 2 else "compact")
        elif tab == 1 and not self.db.channel_videos(ids[0]):
            win.scan("compact")

    def stop_all(self):
        self.runner.stop()
        self.yt.stop()

    # ------------------------------------------------------------ Video Table + 11-item Context Menu!
    def pick_folder(self):
        """Nút 📁 Thư mục: chọn thư mục chứa video, nạp thẳng vào Bảng video (không bắt buộc chọn kênh trước)."""
        d = filedialog.askdirectory(title="Chọn Thư mục chứa Video")
        if not d:
            return
        accs = self.selected_accounts()
        target_acc = accs[0] if len(accs) == 1 else None
        added = self.db.load_folder(target_acc, d, source="Máy tính")
        self.log(f"📁 Đã nạp {added} video từ thư mục: {d}")
        self.refresh_videos()

    def _vid_menu(self, event):
        row = self.vid_tree.identify_row(event.y)
        if row and row not in self.vid_tree.selection():
            self.vid_tree.selection_set(row)
        m = tk.Menu(self, tearoff=0, bg="#ffffff", fg=FG, activebackground="#86c88a",
                    activeforeground="#111111", font=FONT, bd=1)
        items = [
            ("✏ Đổi tiêu đề video", self.edit_video),
            ("📝 Đổi tiêu đề hàng loạt", self.batch_edit_title),
            None,
            ("👤 Chọn kênh upload (Upload To)", self.assign_channel_upload),
            ("🚀 Đưa vào hàng chờ upload", self.load_videos_to_queue),
            ("✨ Edit / Render Video (FFmpeg GPU & >61s)...", self.open_batch_video_edit),
            ("📅 Đặt lịch upload", self.auto_schedule),
            ("🗑 Xóa lịch đã đặt", self.clear_schedule),
            None,
            ("👁 Đổi hiển thị (PUBLIC / PRIVATE / FRIENDS)", self.toggle_video_privacy),
            ("📂 Mở thư mục chứa file", self.open_video_folder),
            None,
            ("❌ Xóa video khỏi bảng", self.delete_videos),
        ]
        for it in items:
            if it is None:
                m.add_separator()
            else:
                m.add_command(label=it[0], command=it[1])
        m.tk_popup(event.x_root, event.y_root)

    def assign_channel_upload(self):
        vids = self.selected_videos() or [int(i) for i in self.vid_tree.get_children()]
        if not vids:
            messagebox.showinfo("Chọn kênh", "Chưa có video nào trong bảng.")
            return
        if AssignChannelDlg(self, vids).result:
            self.log(f"👤 Đã phân bổ {len(vids)} video cho tài khoản upload")
            self.refresh_videos()

    def load_videos_to_queue(self):
        vids = self.selected_videos() or [int(i) for i in self.vid_tree.get_children()]
        assigned = 0
        for vid in vids:
            r = self.db.q("SELECT account_id FROM videos WHERE id=?", (vid,))
            if r and r[0][0]:
                self.db.update_video(vid, queued=1, status="pending")
                assigned += 1
        if not assigned:
            messagebox.showwarning("Hàng chờ", "Các video đã chọn chưa được gán kênh Upload!\nHãy bấm chuột phải -> 'Chọn kênh upload (Upload to)' trước.")
            return
        self.log(f"🚀 Đã đưa {assigned} video vào hàng chờ upload")
        self.open_monitor()

    def batch_edit_title(self):
        vids = self.selected_videos()
        if not vids:
            messagebox.showinfo("Tiêu đề hàng loạt", "Chọn ít nhất 1 video trong bảng.")
            return
        res = BatchTitleDlg(self, len(vids)).result
        if not res:
            return
        for idx, vid in enumerate(vids):
            r = self.db.q("SELECT caption, path FROM videos WHERE id=?", (vid,))
            if not r:
                continue
            cur = r[0]["caption"] or Path(r[0]["path"]).stem
            if res["lines"] and idx < len(res["lines"]):
                new_title = res["lines"][idx]
            else:
                new_title = cur
                if res["find"]:
                    new_title = new_title.replace(res["find"], res["replace"])
                new_title = f"{res['prefix']}{new_title}{res['suffix']}"
            self.db.update_video(vid, caption=new_title)
        self.refresh_videos()

    def toggle_video_privacy(self):
        vids = self.selected_videos()
        if not vids:
            return
        order = {"public": "private", "private": "friends", "friends": "public"}
        for vid in vids:
            r = self.db.q("SELECT privacy FROM videos WHERE id=?", (vid,))
            if r:
                self.db.update_video(vid, privacy=order.get(r[0][0], "private"))
        self.refresh_videos()

    def open_video_folder(self):
        vids = self.selected_videos()
        if not vids:
            return
        r = self.db.q("SELECT path FROM videos WHERE id=?", (vids[0],))
        if r and Path(r[0][0]).exists():
            subprocess.Popen(["explorer", "/select,", str(Path(r[0][0]))])

    def render_selected_61s(self):
        """Render lặp hoặc làm chậm các video đã chọn trong Bảng video để đạt >61s (GPU VGA / FFmpeg)."""
        from .video_render import ensure_shorts_over_61s
        vids = self.selected_videos()
        if not vids:
            messagebox.showinfo("Render > 61s", "Chọn ít nhất 1 video trong bảng trước.")
            return
        use_gpu = bool(config.load().get("yt_render_gpu", True))

        def _go():
            ok = 0
            for vid in vids:
                r = self.db.q("SELECT path FROM videos WHERE id=?", (vid,))
                if not r:
                    continue
                p = Path(r[0][0])
                if not p.exists():
                    continue
                out_p, _sec, rendered = ensure_shorts_over_61s(p, p.parent, use_gpu=use_gpu, log=self.log)
                if rendered and out_p.exists():
                    self.db.update_video(vid, path=str(out_p))
                    ok += 1
            self._mark_dirty()
            self.after(0, lambda: messagebox.showinfo("Render Shorts > 61s", f"Đã render hoàn tất {ok}/{len(vids)} video vượt chuẩn 61s!"))

        threading.Thread(target=_go, daemon=True).start()

    def clear_table(self):
        ids = [int(i) for i in self.vid_tree.get_children()]
        if ids and messagebox.askyesno("Xóa bảng", f"Xóa sạch {len(ids)} video khỏi bảng? (File gốc giữ nguyên)"):
            self.db.delete_videos(ids)
            self.refresh_videos()

    def delete_videos(self):
        ids = self.selected_videos()
        if ids and messagebox.askyesno("Xóa video", f"Xóa {len(ids)} video khỏi bảng?"):
            self.db.delete_videos(ids)
            self.refresh_videos()

    def clear_schedule(self):
        ids = self.selected_videos() or [int(i) for i in self.vid_tree.get_children()]
        for i in ids:
            self.db.update_video(i, schedule_at="")
        self.refresh_videos()

    def edit_video(self):
        ids = self.selected_videos()
        if not ids:
            return
        v = self.db.q("SELECT * FROM videos WHERE id=?", (ids[0],))[0]
        d = FormDlg(self, "Thay đổi tiêu đề & thông tin video", [
            ("caption", "Tiêu đề / Caption:", v["caption"]),
            ("hashtags", "Hashtag:", v["hashtags"]),
            ("schedule_at", "Hẹn giờ (YYYY-MM-DD HH:MM):", v["schedule_at"]),
            ("privacy", "Hiển thị (public / friends / private):", v["privacy"]),
            ("cover", "Thumbnail Path (.jpg/.png):", v["cover"]),
        ]).result
        if d:
            if d["privacy"] not in ("public", "friends", "private"):
                messagebox.showerror("Sai giá trị", "Hiển thị phải là public, friends hoặc private")
                return
            if d["schedule_at"]:
                try:
                    datetime.strptime(d["schedule_at"], "%Y-%m-%d %H:%M")
                except ValueError:
                    messagebox.showerror("Sai định dạng", "Hẹn giờ phải dạng 2026-12-31 20:00")
                    return
            for i in ids:
                self.db.update_video(i, **d)
            self.refresh_videos()

    def auto_schedule(self):
        vids = self.selected_videos() or [int(i) for i in self.vid_tree.get_children()]
        if not vids:
            messagebox.showinfo("Lên lịch", "Chưa có video nào trong bảng.")
            return
        d = FormDlg(self, "Đặt lịch upload tự động", [
            ("start", "Ngày bắt đầu (YYYY-MM-DD)", (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")),
            ("times", "Khung giờ mỗi ngày (cách nhau dấu phẩy)", "08:00, 12:00, 19:00"),
        ], "Lên lịch").result
        if not d:
            return
        try:
            day = datetime.strptime(d["start"], "%Y-%m-%d")
            times = [datetime.strptime(t.strip(), "%H:%M").time() for t in d["times"].split(",") if t.strip()]
        except ValueError:
            messagebox.showerror("Sai định dạng", "Kiểm tra lại ngày/giờ")
            return
        for k, vid in enumerate(vids):
            dt_str = f"{day + timedelta(days=k // len(times)):%Y-%m-%d} {times[k % len(times)]:%H:%M}"
            self.db.update_video(vid, schedule_at=dt_str)
        self.log(f"📅 Đã lên lịch {len(vids)} video.")
        self.refresh_videos()

    # ----------------------------------------------------------- YouTube Tab
    def save_yt(self, quiet=False):
        s = config.load()
        try:
            for k in ("yt_interval_sec", "yt_recent_min", "yt_limit", "yt_threads"):
                s[k] = max(1, int(float(self.yv[k].get())))
        except ValueError:
            messagebox.showerror("Cấu hình", "Các ô số phải là số hợp lệ!")
            return False
        for k in ("yt_quality", "yt_cookie_file", "yt_output_dir", "telegram_token", "telegram_chat_id"):
            s[k] = self.yv[k].get().strip()
        s["yt_api_keys"] = self.yt_keys_txt.get("1.0", "end").strip()
        s["telegram_enabled"] = self.tg_on.get()
        s["yt_fast_mode"] = self.yt_fast.get()
        s["yt_hidden_upload"] = self.yt_hidden.get()
        s["yt_render_gpu"] = self.yt_gpu.get()
        s["yt_render_shorts_61s"] = self.yt_61s.get()
        s["yt_delete_after_up"] = self.yt_del.get()
        config.save(s)
        self.settings = s
        if not quiet:
            self._put_yt_log(datetime.now().strftime("[%H:%M:%S] ") + "💾 Đã lưu cấu hình Auto YouTube -> TikTok.")
        return True

    def start_yt(self):
        if self.save_yt(True):
            if not self.db.yt_channels():
                messagebox.showinfo("Auto YouTube", "Chưa có kênh YouTube nào. Bấm '+ THÊM KÊNH YOUTUBE MỚI'.")
                return
            self.yt.start()

    def stop_yt(self):
        self.yt.stop()

    def scan_now(self):
        if not self.save_yt(True):
            return
        threading.Thread(target=lambda: self.yt.scan_once(config.load()), daemon=True).start()

    def refresh_channels(self):
        sel = set(self.yt_tree.selection())
        self.yt_tree.delete(*self.yt_tree.get_children())
        for n, c in enumerate(self.db.yt_channels(), 1):
            acc_lbl = c["username"] or c["profile_name"] or "(chưa chọn)"
            self.yt_tree.insert("", "end", iid=str(c["id"]), values=(
                n, c["channel"], acc_lbl, c["folder"] or "", c["title_tpl"] or "", c["status"] or "Sẵn sàng"))
        keep = [i for i in sel if self.yt_tree.exists(i)]
        if keep:
            self.yt_tree.selection_set(keep)

    def _yt_menu(self, event):
        row = self.yt_tree.identify_row(event.y)
        if row and row not in self.yt_tree.selection():
            self.yt_tree.selection_set(row)
        m = tk.Menu(self, tearoff=0, bg="#ffffff", fg=FG, activebackground="#86c88a", activeforeground="#111111", font=FONT)
        m.add_command(label="✏ Sửa kênh", command=self.edit_channel)
        m.add_command(label="⟳ Quét ngay", command=self.scan_now)
        m.add_command(label="🗑 Xóa kênh", command=self.delete_channel)
        m.tk_popup(event.x_root, event.y_root)

    def _channel_dialog(self, ch=None):
        accs = {"--- Chưa chọn ---": None}
        for a in self.db.accounts():
            lbl = a["username"] or a["profile_name"]
            if a["profile_name"] and a["username"] and a["profile_name"] != a["username"]:
                lbl = f"{a['profile_name']} (@{a['username']})"
            accs[lbl] = a["id"]
        cur = next((k for k, v in accs.items() if ch and v == ch["account_id"]), "--- Chưa chọn ---")

        class YTChannelDlg(Dlg):
            def build(s2):
                label(s2, "📺 Cấu Hình Kênh YouTube & Tài Khoản TikTok Đích", CYAN, FONT_B).grid(
                    row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
                s2.v = {
                    "channel": tk.StringVar(value=ch["channel"] if ch else ""),
                    "acc": tk.StringVar(value=cur),
                    "folder": tk.StringVar(value=ch["folder"] if ch else ""),
                    "title": tk.StringVar(value=ch["title_tpl"] if ch else ""),
                }
                label(s2, "ID/Link Kênh YouTube:", FG, FONT_S).grid(row=1, column=0, sticky="w", pady=4, padx=(0, 8))
                s2.e_ch = entry(s2, s2.v["channel"], 44, "Nhập ID (@handle / UC... / URL kênh YouT...")
                s2.e_ch.grid(row=1, column=1, columnspan=2, sticky="ew", pady=4, ipady=3)

                label(s2, "Tài khoản TikTok đích:", FG, FONT_S).grid(row=2, column=0, sticky="w", pady=4, padx=(0, 8))
                ttk.Combobox(s2, textvariable=s2.v["acc"], values=list(accs), state="readonly", width=42).grid(
                    row=2, column=1, columnspan=2, sticky="ew", pady=4)

                label(s2, "Thư mục lưu riêng:", FG, FONT_S).grid(row=3, column=0, sticky="w", pady=4, padx=(0, 8))
                s2.e_fd = entry(s2, s2.v["folder"], 34, "Mặc định theo thư mục Output...")
                s2.e_fd.grid(row=3, column=1, sticky="ew", pady=4, ipady=3)

                def _pick_fd():
                    d = filedialog.askdirectory(parent=s2)
                    if d:
                        s2.e_fd._has_ph = False
                        s2.e_fd.config(fg=FG)
                        s2.v["folder"].set(d)

                nbtn(s2, "Duyệt...", _pick_fd, BLUE, padx=8, pady=2).grid(
                    row=3, column=2, padx=(4, 0))

                label(s2, "Tiêu đề mặc định:", FG, FONT_S).grid(row=4, column=0, sticky="w", pady=4, padx=(0, 8))
                s2.e_tt = entry(s2, s2.v["title"], 44, "Tiêu đề mặc định khi đăng TikTok (tùy chọn)")
                s2.e_tt.grid(row=4, column=1, columnspan=2, sticky="ew", pady=4, ipady=3)

                bf = tk.Frame(s2, bg=BG)
                bf.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(10, 0))
                nbtn(bf, "💾 Xác Nhận Lưu", s2.ok, GREEN, True, pady=5).pack(side="left", fill="x", expand=True, padx=(0, 6))
                nbtn(bf, "Hủy", s2.destroy, MUTED, pady=5).pack(side="right", ipadx=24)

            def ok(s2):
                s2.result = {
                    "channel": entry_val(s2.e_ch, s2.v["channel"]),
                    "acc": s2.v["acc"].get().strip(),
                    "folder": entry_val(s2.e_fd, s2.v["folder"]),
                    "title": entry_val(s2.e_tt, s2.v["title"]),
                }
                s2.destroy()

        d = YTChannelDlg(self, "Thêm & Gắn Kênh YouTube -> TikTok").result
        if d and d["channel"]:
            return d["channel"], accs.get(d["acc"]), d["folder"], d["title"]
        return None

    def add_channel(self):
        r = self._channel_dialog()
        if r:
            self.db.x("INSERT INTO yt_channels(channel, account_id, folder, title_tpl) VALUES(?,?,?,?)", r)
            self.refresh_channels()

    def edit_channel(self):
        sel = self.yt_tree.selection()
        if sel:
            ch = self.db.q("SELECT * FROM yt_channels WHERE id=?", (int(sel[0]),))[0]
            r = self._channel_dialog(ch)
            if r:
                self.db.x("UPDATE yt_channels SET channel=?, account_id=?, folder=?, title_tpl=? WHERE id=?",
                          (*r, ch["id"]))
                self.refresh_channels()

    def delete_channel(self):
        for i in self.yt_tree.selection():
            self.db.x("DELETE FROM yt_channels WHERE id=?", (int(i),))
        self.refresh_channels()

    def test_telegram(self):
        ok, err = send_telegram(
            self.yv["telegram_token"].get().strip(),
            self.yv["telegram_chat_id"].get().strip(),
            "✅ <b>K2D TOOL v2.0</b>\nKết nối Telegram Bot thành công!",
        )
        (messagebox.showinfo if ok else messagebox.showerror)("Telegram Bot", "Đã gửi tin nhắn test thành công!" if ok else err)

    def _close(self):
        if self.runner.running or self.yt.running:
            if not messagebox.askyesno("Thoát", "Tool đang chạy tác vụ. Dừng và thoát?"):
                return
            self.stop_all()
        self._closing = True
        for aid_attr in ("_pump_after_id", "_vid_after_id"):
            tid = getattr(self, aid_attr, None)
            if tid:
                try:
                    self.after_cancel(tid)
                except Exception:
                    pass
                setattr(self, aid_attr, None)
        s = config.load()
        s["clean_on_exit"] = self.clean_var.get()
        config.save(s)
        if self.clean_var.get():
            LOCAL.stop_all()
            CAMOUFOX.stop_all()
            clean_browser_cache()
            for f in SCREENSHOT_DIR.glob("*.png"):
                try:
                    f.unlink()
                except OSError:
                    pass
        self.destroy()


def main():
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("K2D.Tool.Pro.2.0")
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    App().mainloop()
