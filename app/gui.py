"""Giao diện chính K2D TOOL v2.0 — 100% bố cục, menu 28 mục,
bảng tài khoản 28 cột, bảng video 12 chức năng chuột phải, Tab Auto YouTube -> TikTok."""
from __future__ import annotations

import json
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
from .config import SCREENSHOT_DIR
from .db import DB
from .dialogs import (
    AccountTrashDlg, AssignChannelDlg, AutoAppealDlg, BatchTitleDlg, BulkAddDlg, BulkProxyDlg,
    ExportTxtDlg, MinPayDlg, MonitorWindow, MoveProjectDlg, ProfileDataWindow, ProfileDlg,
    SettingsDlg, VideoTrashDlg,
)
from .gpm_client import GPMClient, GPMError
from .local_browser import LOCAL
from .notifier import send_telegram
from .ui_theme import (
    APP_TITLE, BG, BLUE, BORDER, BORDER_HI, CARD, CORAL, CYAN, FG, FONT, FONT_B, FONT_S, GREEN,
    INPUT, MUTED, ORANGE, PANEL, RED, SIDEBAR, STATUS_COLORS, VERSION, VIOLET, YELLOW,
    Dlg, FormDlg, TextDlg, check, entry, entry_val, gbtn, label, make_tree, nbtn,
)
from .worker import Runner, clean_browser_cache, sync_profiles
from .youtube_sync import YTWatcher


class App(tk.Tk):
    ACC_COLS = [
        ("stt", "STT", 38),
        ("avt", "Avt", 34),
        ("name", "Tên hồ sơ", 130),
        ("logged", "Logged", 62),
        ("proxy", "Proxy", 120),
        ("type", "Type", 46),
        ("user", "ID Tiktok", 125),
        ("v30", "Views(30d)", 74),
        ("follow", "T.Follows", 68),
        ("views", "T.Views", 72),
        ("likes", "Tổng Like", 70),
        ("posts", "T.Video", 56),
        ("email", "Email", 130),
        ("dir", "Thư mục upload", 120),
        ("status", "Tình trạng", 110),
        ("cookie", "Cookie", 95),
        ("earned", "$Earned", 68),
        ("balance", "$Balance", 68),
        ("cs", "CS", 44),
        ("rpm", "RPM", 52),
        ("qg", "QG", 40),
        ("kyc", "KYC", 46),
        ("note", "Note", 100),
        ("reapply", "Re.Apply", 68),
        ("privacy", "Privacy", 62),
        ("vat", "VAT", 42),
        ("vvp", "VVP", 42),
        ("paypal", "Paypal", 110),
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
        self._load_icons()
        self.db = DB()
        self.logq: queue.Queue[str] = queue.Queue()
        self.yt_logq: queue.Queue[str] = queue.Queue()
        self.dirty = False
        self.sort_key, self.sort_rev = None, False
        self.current_page = 0
        self._dur_cache: dict[str, str] = {}
        self._vid_after_id: str | None = None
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
        self.after(300, self._pump)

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

    def _style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=FG, fieldbackground=INPUT, font=FONT)
        st.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=27,
                     bordercolor=BORDER, borderwidth=0)
        st.configure("Treeview.Heading", background=CARD, foreground=CYAN, font=FONT_B, relief="flat",
                     bordercolor=BORDER, padding=(4, 5))
        st.map("Treeview", background=[("selected", "#2d1f4d")], foreground=[("selected", "#ffffff")])
        st.map("Treeview.Heading", background=[("active", "#232842")], foreground=[("active", CORAL)])
        st.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(2, 4, 2, 0))
        st.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(18, 8), font=FONT_B,
                     bordercolor=BORDER)
        st.map("TNotebook.Tab", background=[("selected", CARD)], foreground=[("selected", CORAL)])
        st.configure("TCombobox", fieldbackground=INPUT, background=INPUT, foreground=FG, arrowcolor=CORAL,
                     bordercolor=BORDER)
        st.map("TCombobox", fieldbackground=[("readonly", INPUT)], foreground=[("readonly", FG)])
        st.configure("TSpinbox", fieldbackground=INPUT, foreground=FG, arrowcolor=CORAL, bordercolor=BORDER)
        st.configure("Vertical.TScrollbar", background=BORDER, troughcolor=BG, bordercolor=BG, arrowcolor=CYAN)
        st.configure("Horizontal.TScrollbar", background=BORDER, troughcolor=BG, bordercolor=BG, arrowcolor=CYAN)
        self.option_add("*TCombobox*Listbox.background", INPUT)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", "#2d1f4d")
        self.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    # ------------------------------------------------------------ layout (Left Sidebar + Card Workspace)
    def _build(self):
        root_row = tk.Frame(self, bg=BG)
        root_row.pack(fill="both", expand=True)

        # ---- Left Navigation Sidebar
        sb_left = tk.Frame(root_row, bg=SIDEBAR, width=212, highlightthickness=1, highlightbackground=BORDER)
        sb_left.pack(side="left", fill="y")
        sb_left.pack_propagate(False)

        # Brand block
        brand = tk.Frame(sb_left, bg=SIDEBAR, padx=12, pady=12)
        brand.pack(fill="x")
        if self._logo_img is not None:
            tk.Label(brand, image=self._logo_img, bg=SIDEBAR, bd=0, highlightthickness=0).pack(
                side="left", padx=(0, 10)
            )
            b_info = tk.Frame(brand, bg=SIDEBAR)
            b_info.pack(side="left", fill="both", expand=True)
            b_top = tk.Frame(b_info, bg=SIDEBAR)
            b_top.pack(anchor="w")
            tk.Label(b_top, text="K2D", bg=SIDEBAR, fg=FG, font=("Segoe UI", 14, "bold")).pack(side="left")
            tk.Label(b_top, text=" TOOL", bg=SIDEBAR, fg=CYAN, font=("Segoe UI", 14, "bold")).pack(side="left")
            b_sub = tk.Frame(b_info, bg=SIDEBAR)
            b_sub.pack(anchor="w", pady=(3, 0))
            tk.Label(b_sub, text="PRO EDITION", bg="#2a1636", fg=CORAL, font=("Segoe UI", 7, "bold"),
                     highlightthickness=1, highlightbackground=CORAL, padx=5, pady=1).pack(side="left")
            tk.Label(b_sub, text=f" v{VERSION}", bg=SIDEBAR, fg=MUTED, font=FONT_S).pack(side="left")
        else:
            b_top = tk.Frame(brand, bg=SIDEBAR)
            b_top.pack(anchor="w")
            tk.Label(b_top, text="◈ ", bg=SIDEBAR, fg=CORAL, font=("Segoe UI", 16, "bold")).pack(side="left")
            tk.Label(b_top, text="K2D", bg=SIDEBAR, fg=FG, font=("Segoe UI", 15, "bold")).pack(side="left")
            tk.Label(b_top, text=" TOOL", bg=SIDEBAR, fg=CYAN, font=("Segoe UI", 15, "bold")).pack(side="left")
            b_sub = tk.Frame(brand, bg=SIDEBAR)
            b_sub.pack(anchor="w", pady=(3, 0))
            tk.Label(b_sub, text="PRO EDITION", bg="#2a1636", fg=CORAL, font=("Segoe UI", 7, "bold"),
                     highlightthickness=1, highlightbackground=CORAL, padx=6, pady=1).pack(side="left")
            tk.Label(b_sub, text=f"  v{VERSION}", bg=SIDEBAR, fg=MUTED, font=FONT_S).pack(side="left")

        tk.Frame(sb_left, bg=BORDER, height=1).pack(fill="x", padx=12, pady=(2, 10))
        label(sb_left, "KHÔNG GIAN LÀM VIỆC", MUTED, ("Segoe UI", 7, "bold"), bg=SIDEBAR).pack(anchor="w", padx=16, pady=(0, 4))

        self._nav_btns: dict[int, tuple[tk.Frame, tk.Frame, tk.Label]] = {}
        self._add_nav_item(sb_left, 0, "🎬  Quản lý Kênh & Video", lambda: self._show_page(0))
        self._add_nav_item(sb_left, 1, "⚡  Auto YouTube → TikTok", lambda: self._show_page(1))
        self._add_nav_action(sb_left, "🖥  Màn hình theo dõi", self.open_monitor, CYAN)
        self._add_nav_action(sb_left, "🗑  Thùng rác tài khoản", self.open_trash, RED)

        tk.Frame(sb_left, bg=BORDER, height=1).pack(fill="x", padx=12, pady=10)
        label(sb_left, "TIỆN ÍCH & HỆ THỐNG", MUTED, ("Segoe UI", 7, "bold"), bg=SIDEBAR).pack(anchor="w", padx=16, pady=(0, 4))

        self._api_nav = self._add_nav_action(sb_left, "🔑  API & Cookie", lambda: self.menu_api(self._api_nav), YELLOW)
        self._add_nav_action(sb_left, "🧹  Dọn dẹp trình duyệt", self.cleanup_browsers, ORANGE)
        self._add_nav_action(sb_left, "📖  Hướng dẫn sử dụng", self.show_help, BLUE)
        self._add_nav_action(sb_left, "⚙  Cài đặt hệ thống", self.open_settings, VIOLET)

        # Bottom Engine Card inside Sidebar
        eng_card = tk.Frame(sb_left, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, padx=10, pady=8)
        eng_card.pack(side="bottom", fill="x", padx=10, pady=8)
        label(eng_card, "TRÌNH DUYỆT ĐIỀU KHIỂN", MUTED, ("Segoe UI", 7, "bold"), bg=PANEL).pack(anchor="w", pady=(0, 4))
        self.mode_var = tk.StringVar(value="gpm")
        label(eng_card, "●  GPM API (Local)", GREEN, FONT_B, bg=PANEL).pack(anchor="w", pady=(0, 6))
        nbtn(eng_card, "⚙ Cấu hình GPM", self.open_settings, CYAN, padx=6, pady=2, font=FONT_S).pack(fill="x", pady=(0, 5))
        self.clean_var = tk.BooleanVar(value=bool(self.settings.get("clean_on_exit", False)))
        tk.Checkbutton(
            eng_card, text="Dọn cache khi thoát", variable=self.clean_var,
            bg=PANEL, fg=MUTED, selectcolor=INPUT, activebackground=PANEL, font=FONT_S, bd=0, anchor="w",
        ).pack(fill="x")

        # ---- Right Main Area
        right_col = tk.Frame(root_row, bg=BG)
        right_col.pack(side="left", fill="both", expand=True)

        # Page container (Stack of 2 pages)
        self.page_host = tk.Frame(right_col, bg=BG)
        self.page_host.pack(fill="both", expand=True, padx=10, pady=(10, 0))
        self.tab1 = tk.Frame(self.page_host, bg=BG)
        self.tab2 = tk.Frame(self.page_host, bg=BG)
        self._build_tab1()
        self._build_tab2()
        self._show_page(0)

        # Bottom Status Bar
        sb = tk.Frame(right_col, bg=SIDEBAR, highlightthickness=1, highlightbackground=BORDER)
        sb.pack(fill="x", side="bottom")
        self.status_lbl = label(sb, "", MUTED, FONT_S, bg=SIDEBAR)
        self.status_lbl.pack(side="left", padx=12, pady=4)
        self.log_btn = tk.Button(
            sb, text="📋 Xem Log", command=self._toggle_log, bg=CARD, fg=CYAN,
            activebackground=BORDER_HI, activeforeground="#fff", relief="flat", bd=0,
            font=FONT_S, padx=10, pady=2, cursor="hand2",
        )
        self.log_btn.pack(side="right", padx=10, pady=2)

    def _add_nav_item(self, parent, idx: int, text: str, cmd):
        row = tk.Frame(parent, bg=SIDEBAR, cursor="hand2")
        row.pack(fill="x", padx=8, pady=2)
        bar = tk.Frame(row, bg=SIDEBAR, width=3)
        bar.pack(side="left", fill="y")
        lbl = tk.Label(row, text=text, bg=SIDEBAR, fg=MUTED, font=FONT_B, anchor="w", padx=10, pady=8, cursor="hand2")
        lbl.pack(side="left", fill="x", expand=True)
        for w in (row, bar, lbl):
            w.bind("<Button-1>", lambda _e, c=cmd: c())
            w.bind("<Enter>", lambda _e, i=idx: self._hover_nav(i, True))
            w.bind("<Leave>", lambda _e, i=idx: self._hover_nav(i, False))
        self._nav_btns[idx] = (row, bar, lbl)

    def _add_nav_action(self, parent, text: str, cmd, color: str):
        lbl = tk.Label(parent, text=text, bg=SIDEBAR, fg=FG, font=FONT, anchor="w", padx=14, pady=7, cursor="hand2")
        lbl.pack(fill="x", padx=8, pady=1)
        lbl.bind("<Button-1>", lambda _e, c=cmd: c())
        lbl.bind("<Enter>", lambda _e, w=lbl, c=color: w.config(bg=CARD, fg=c))
        lbl.bind("<Leave>", lambda _e, w=lbl: w.config(bg=SIDEBAR, fg=FG))
        return lbl

    def _hover_nav(self, idx: int, on: bool):
        if idx == self.current_page:
            return
        row, _bar, lbl = self._nav_btns[idx]
        row.config(bg=PANEL if on else SIDEBAR)
        lbl.config(bg=PANEL if on else SIDEBAR, fg=FG if on else MUTED)

    def _show_page(self, idx: int):
        self.current_page = idx
        self.tab1.pack_forget()
        self.tab2.pack_forget()
        (self.tab1 if idx == 0 else self.tab2).pack(fill="both", expand=True)
        for i, (row, bar, lbl) in self._nav_btns.items():
            active = i == idx
            row.config(bg=CARD if active else SIDEBAR)
            bar.config(bg=CORAL if active else SIDEBAR)
            lbl.config(bg=CARD if active else SIDEBAR, fg=FG if active else MUTED)

    def _kpi_card(self, parent, title: str, accent: str):
        card = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        tk.Frame(card, bg=accent, height=3).pack(fill="x")
        inner = tk.Frame(card, bg=PANEL, padx=12, pady=7)
        inner.pack(fill="both", expand=True)
        label(inner, title, MUTED, FONT_S, bg=PANEL).pack(anchor="w")
        val = label(inner, "0", FG, ("Segoe UI", 13, "bold"), bg=PANEL)
        val.pack(anchor="w", pady=(1, 0))
        sub = label(inner, "", accent, FONT_S, bg=PANEL)
        sub.pack(anchor="w")
        return card, val, sub

    # ------------------------------------------------------------ Tab 1 (KPI Ribbon + Card Panels)
    def _build_tab1(self):
        t = self.tab1

        # ---- Top KPI Ribbon (4 live summary cards)
        kpi_row = tk.Frame(t, bg=BG)
        kpi_row.pack(fill="x", pady=(0, 8))
        self.kpis = {}
        for key, title, acc in (
            ("accounts", "👥 TÀI KHOẢN TRONG DỰ ÁN", CORAL),
            ("views30", "👁 TỔNG VIEWS 30 NGÀY", CYAN),
            ("revenue", "💰 DOANH THU / SỐ DƯ", GREEN),
            ("queue", "🎬 VIDEO HÀNG CHỜ", VIOLET),
        ):
            c, v, s = self._kpi_card(kpi_row, title, acc)
            c.pack(side="left", fill="both", expand=True, padx=(0 if key == "accounts" else 6, 0))
            self.kpis[key] = (v, s)

        # ---- Vertical PanedWindow: Account Card (top) + Video Card (bottom)
        paned = tk.PanedWindow(t, orient="vertical", bg=BG, sashwidth=6, bd=0, sashrelief="flat")
        paned.pack(fill="both", expand=True)

        # === Account Card ===
        acc_card = tk.Frame(paned, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)

        bar = tk.Frame(acc_card, bg=CARD, padx=10, pady=7)
        bar.pack(fill="x")

        label(bar, "Dự án:", CYAN, FONT_B, bg=CARD).pack(side="left", padx=(0, 5))
        self.project_var = tk.StringVar(value="Dự án mặc định")
        self.project_cb = ttk.Combobox(bar, textvariable=self.project_var, width=16, state="readonly")
        self.project_cb.pack(side="left", padx=(0, 6))
        self.project_cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh())

        nbtn(bar, "+ Tạo", self.new_project, GREEN, padx=8, pady=2).pack(side="left", padx=2)
        nbtn(bar, "💾 Lưu", self.save_project, BLUE, padx=8, pady=2).pack(side="left", padx=2)
        nbtn(bar, "🗑 Xóa", self.delete_project, RED, padx=8, pady=2).pack(side="left", padx=2)

        # Activity pill + selected accounts counter
        act_pill = tk.Frame(bar, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, padx=8, pady=2)
        act_pill.pack(side="left", padx=(10, 4))
        self.act_ok = tk.BooleanVar(value=True)
        self.act_chk = tk.Checkbutton(act_pill, text="Activity API:", variable=self.act_ok, bg=PANEL, fg=MUTED,
                                      selectcolor=INPUT, activebackground=PANEL, font=FONT_S, bd=0)
        self.act_chk.pack(side="left")
        self.activity_lbl = label(act_pill, "Sẵn sàng", GREEN, FONT_B, bg=PANEL)
        self.activity_lbl.pack(side="left", padx=(3, 0))
        self.acc_sel_lbl = label(bar, "Chọn: 0/0", CYAN, FONT_S, bg=CARD)
        self.acc_sel_lbl.pack(side="left", padx=(6, 0))

        # Right side of account toolbar
        nbtn(bar, "🔄 Show all", self.show_all, CYAN, padx=8, pady=2).pack(side="right", padx=2)
        nbtn(bar, "📁 Add nhiều", self.add_many, YELLOW, padx=8, pady=2).pack(side="right", padx=2)
        gbtn(bar, "+ Add 1 profile", self.add_profile, width=116, height=27).pack(side="right", padx=3)

        self.search_var = tk.StringVar()
        self.search_e = entry(bar, self.search_var, 22, "Tìm theo id|profile|email|proxy...")
        self.search_e.pack(side="right", padx=6, ipady=2)
        self.search_e.bind("<KeyRelease>", lambda _e: self.refresh())

        self.threads_var = tk.StringVar(value=str(self.settings.get("threads", 5)))
        sp = tk.Spinbox(bar, from_=1, to=30, width=3, textvariable=self.threads_var, bg=INPUT, fg=CYAN,
                        buttonbackground=CARD, relief="flat", font=FONT_B, highlightthickness=1,
                        highlightbackground=BORDER, command=self._save_ui_settings)
        sp.pack(side="right", padx=(3, 4))
        sp.bind("<FocusOut>", lambda _e: self._save_ui_settings())
        label(bar, "Luồng:", MUTED, FONT_S, bg=CARD).pack(side="right")

        f1, self.acc_tree = make_tree(acc_card, self.ACC_COLS, height=9)
        f1.config(highlightthickness=0)
        f1.pack(fill="both", expand=True)
        for key, title, _ in self.ACC_COLS:
            self.acc_tree.heading(key, text=title, command=lambda k=key: self.sort_by(k))
        self.acc_tree.tag_configure("no", foreground="#fb7185")
        self.acc_tree.tag_configure("yes", foreground="#34d399")
        self.acc_tree.tag_configure("off", foreground="#64748b")
        self.acc_tree.tag_configure("odd", background="#161929")
        self.acc_tree.bind("<<TreeviewSelect>>", self._on_acc_select)
        self.acc_tree.bind("<Button-3>", self._acc_menu)
        self.acc_tree.bind("<Double-1>", lambda _e: self.edit_account())
        paned.add(acc_card, minsize=180, stretch="always")

        # === Bottom Video Card ===
        bottom = tk.Frame(paned, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        vb = tk.Frame(bottom, bg=CARD, padx=10, pady=7)
        vb.pack(fill="x")
        label(vb, "🎬 Bảng video", FG, FONT_B, bg=CARD).pack(side="left")
        self.sel_lbl = label(vb, "  Đã chọn 0/0", CYAN, FONT_S, bg=CARD)
        self.sel_lbl.pack(side="left")

        self.vsearch = tk.StringVar()
        self.vsearch_e = entry(vb, self.vsearch, 26, "Tìm video theo tiêu đề trong bảng...")
        self.vsearch_e.pack(side="left", padx=(18, 8), ipady=2)
        self.vsearch_e.bind("<KeyRelease>", lambda _e: self.refresh_videos())

        gbtn(vb, "⬆ Bắt đầu Upload", self.start_upload, width=142, height=28).pack(side="left", padx=3)
        nbtn(vb, "◯ Dừng", self.stop_all, RED, padx=9, pady=2).pack(side="left", padx=2)
        nbtn(vb, "🗑 Xóa bảng", self.clear_table, RED, padx=9, pady=2).pack(side="left", padx=2)

        nbtn(vb, "🗑 Xóa lịch", self.clear_schedule, RED, padx=9, pady=2).pack(side="right", padx=2)
        nbtn(vb, "📅 Lên lịch", self.auto_schedule, VIOLET, padx=9, pady=2).pack(side="right", padx=2)
        nbtn(vb, "📁 Thư mục", self.pick_folder, GREEN, padx=9, pady=2).pack(side="right", padx=2)

        vcols = [
            ("stt", "STT", 40),
            ("title", "Tiêu đề", 300),
            ("dur", "Duration", 66),
            ("vis", "Hiển thị", 72),
            ("sched", "Lên lịch", 115),
            ("acc", "Upload to", 140),
            ("status", "Tình trạng", 90),
            ("src", "Source", 76),
            ("path", "File Path", 240),
            ("thumb", "Thumbnail Path", 150),
            ("uid", "ID", 210),
        ]
        f2, self.vid_tree = make_tree(bottom, vcols, 8)
        f2.config(highlightthickness=0)
        f2.pack(fill="both", expand=True)
        for k, c in STATUS_COLORS.items():
            self.vid_tree.tag_configure(k, foreground=c)
        self.vid_tree.bind("<<TreeviewSelect>>", lambda _e: self._update_sel())
        self.vid_tree.bind("<Button-3>", self._vid_menu)
        self.vid_tree.bind("<Double-1>", lambda _e: self.edit_video())
        self.vid_tree.bind("<Delete>", lambda _e: self.delete_videos())

        self.empty_lbl = tk.Label(
            f2, text="🎞\nChưa có video nào trong bảng\nBấm '📁 Thư mục' hoặc chuột phải tài khoản để nạp video",
            bg=PANEL, fg=MUTED, font=FONT_B, justify="center",
        )
        paned.add(bottom, minsize=180, stretch="always")

        # Collapsible Log Drawer
        self.log_visible = False
        self.log_frame = tk.Frame(t, bg=BG)
        self.log_text = tk.Text(
            self.log_frame, height=5, bg="#07080d", fg="#a5f3fc", insertbackground=CYAN, relief="flat",
            font=("Consolas", 8), highlightthickness=1, highlightbackground=BORDER,
        )
        self.log_text.pack(fill="x", pady=(6, 4))

    # ------------------------------------------------------------ Tab 2: Auto YouTube -> TikTok (Modern 2-Card)
    def _build_tab2(self):
        t, s = self.tab2, self.settings

        # Top Hero Banner
        hero = tk.Frame(t, bg=CARD, highlightthickness=1, highlightbackground=BORDER, padx=14, pady=10)
        hero.pack(fill="x", pady=(0, 8))
        tk.Label(hero, text="⚡ AUTO REUP YOUTUBE → TIKTOK", bg=CARD, fg=CORAL, font=("Segoe UI", 12, "bold")).pack(side="left")
        label(hero, "  Tự động phát hiện video mới · Tải chất lượng cao · Render GPU >61s · Báo Telegram Realtime",
              MUTED, FONT_S, bg=CARD).pack(side="left", padx=6)
        self.yt_badge = tk.Label(hero, text="● SẴN SÀNG", bg="#132a22", fg=GREEN, font=FONT_S,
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

        # Obsidian Terminal Console
        self.yt_log_text = tk.Text(
            t, height=8, bg="#07080d", fg="#67e8f9", insertbackground=CYAN, relief="flat",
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
        s["browser_mode"] = "gpm"
        config.save(s)
        self.settings = s

    def _on_upload_done(self, ok: int, fail: int):
        messagebox.showinfo(
            "Thông báo hoàn tất",
            f"Đã hoàn thành tất cả hàng đợi!\n- Thành công: {ok}\n- Thất bại: {fail}",
            parent=self,
        )

    def _pump(self):
        while not self.logq.empty():
            line = self.logq.get()
            self.log_text.insert("end", line + "\n")
            self.log_text.see("end")
            mon = getattr(self, "monitor", None)
            if mon is not None and mon.winfo_exists():
                mon.add_log(line)
        while not self.yt_logq.empty():
            line = self.yt_logq.get()
            self.yt_log_text.insert("end", line + "\n")
            self.yt_log_text.see("end")

        self.activity_lbl.config(text=self.runner.activity[:85])
        act_prefix = "Activity Upload:" if "Upload" in self.runner.activity else "Activity API:"
        self.act_chk.config(text=act_prefix)
        yt_on = self.yt.running
        if hasattr(self, "yt_start_btn"):
            self.yt_start_btn.config(
                state="disabled" if yt_on else "normal",
                bg="#1e2136" if yt_on else GREEN,
                fg=MUTED if yt_on else "#061510",
            )
            self.yt_stop_btn.config(
                bg=RED if yt_on else CARD,
                fg="#ffffff" if yt_on else RED,
            )
            self.yt_badge.config(
                text="● ĐANG CHẠY" if yt_on else "● SẴN SÀNG",
                fg=CORAL if yt_on else GREEN,
                highlightbackground=CORAL if yt_on else GREEN,
                bg="#2b1220" if yt_on else "#132a22",
            )
        s = self.settings
        n_acc = len(self.db.accounts())
        self.status_lbl.config(
            text=f"◈ K2D TOOL  |  Tổng tài khoản: {n_acc}  |  GPM: {s['gpm_base_url']}  |  Engine: {self.mode_var.get().upper()}  |  v{VERSION}"
        )
        if self.dirty:
            self.dirty = False
            self.refresh()
            self.refresh_channels()
        self.after(400, self._pump)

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
            tags = (base_tag, "odd") if (shown_acc % 2 == 0) else (base_tag,)
            ck = a["cookie"] or ""
            ck_short = (ck[:14] + "...") if len(ck) > 14 else ck
            up_dir = a["upload_dir"] or "Sẵn sàng"
            self.acc_tree.insert("", "end", iid=str(a["id"]), tags=tags, values=(
                n,
                "👤",
                a["profile_name"] or "",
                "✓ Yes" if a["logged"] == "Yes" else "✗ Chưa",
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
            ))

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

    def _duration(self, path: str) -> str:
        if path in self._dur_cache:
            return self._dur_cache[path]
        out = ""
        ff = shutil.which("ffprobe")
        if ff and Path(path).exists():
            try:
                r = subprocess.run([ff, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                   capture_output=True, timeout=8)
                sec = int(float(r.stdout.decode().strip() or 0))
                out = f"{sec // 60:02d}:{sec % 60:02d}"
            except Exception:
                out = ""
        self._dur_cache[path] = out
        return out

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
        for n, v in enumerate(rows, 1):
            title = v["caption"] or Path(v["path"]).name
            up_to = v["username"] or v["profile_name"] or ""
            self.vid_tree.insert("", "end", iid=str(v["id"]), tags=(v["status"],), values=(
                n,
                title,
                self._duration(v["path"]) if len(rows) <= 180 else "",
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

    def _update_sel(self):
        self.sel_lbl.config(text=f"  Đã chọn {len(self.vid_tree.selection())}/{getattr(self, 'total_videos', 0)}")

    # ------------------------------------------------- menu bar actions
    def _popup(self, widget, items):
        m = tk.Menu(self, tearoff=0, bg=CARD, fg=FG, activebackground="#2d1f4d", activeforeground="#fff",
                    font=FONT, bd=0)
        for it in items:
            if it is None:
                m.add_separator()
            else:
                m.add_command(label=it[0], command=it[1])
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def menu_api(self, w):
        self._popup(w, [
            ("⚙ Cấu hình GPM / Hệ thống...", self.open_settings),
            ("🍪 Import cookie cho tài khoản đã chọn...", self.import_cookie),
            ("🔄 Đồng bộ toàn bộ profile từ GPM", self.show_all),
        ])

    def open_trash(self, _w=None):
        AccountTrashDlg(self)

    def show_help(self, _w=None):
        messagebox.showinfo("Hướng dẫn sử dụng K2D TOOL v2.0", (
            "1. Mở phần mềm GPM Login trên máy, sau đó vào Cài đặt hệ thống > Test kết nối GPM để kiểm tra.\n"
            "2. Bấm '+ Add 1 profile', 'Add nhiều' (định dạng | tùy chỉnh) hoặc 'Show all' đồng bộ từ GPM.\n"
            "3. Chuột phải tài khoản > 7. Đăng nhập tự động (Cookie / Email+Pass / 2FA / Hotmail OTP).\n"
            "4. Chuột phải để dùng đủ 28 chức năng: Quét chỉ số, Quét VVP, Check BKT, KYC, QG, Doanh thu, "
            "PayPal bypass OTP, Auto Appeal, Xuất TXT, Thùng rác Video 30 ngày...\n"
            "5. Bấm '📁 Thư mục' nạp video -> chuột phải bảng video > 'Chọn kênh upload' để rải video -> "
            "'Load các video vào hàng chờ' -> bấm '⬆ Bắt đầu Upload' theo dõi split-screen!\n"
            "6. Mục 'Auto YouTube → TikTok': thêm YouTube API v3 Keys (tự xoay & khóa 24h), bật GPU VGA + "
            "Shorts >60s + Telegram Bot, thêm kênh YouTube -> bấm 'BẮT ĐẦU THEO DÕI'."
        ))

    def cleanup_browsers(self, _w=None):
        n = LOCAL.stop_all()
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

    def save_project(self):
        name = self.project_var.get()
        rows = [dict(a) for a in self.db.accounts(name)]
        out = config.DATA_DIR / "projects"
        out.mkdir(exist_ok=True)
        safe = name.replace("/", "_").replace("\\", "_")
        f = out / f"{safe}.json"
        f.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        messagebox.showinfo("Lưu dự án", f"Đã lưu dự án '{name}' ({len(rows)} tài khoản) vào:\n{f}")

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
            project = self.project_var.get() if self.project_var.get() != "Tất cả" else "Dự án mặc định"
            name = d.pop("profile_name")
            self.db.add_account(pid, name, project=project, browser_type="gpm", **d)
            self.log(f"+ Đã thêm hồ sơ {name}")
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

    # --------------------------------------------------- 28-item Account Context Menu!
    def _acc_menu(self, event):
        row = self.acc_tree.identify_row(event.y)
        if row and row not in self.acc_tree.selection():
            self.acc_tree.selection_set(row)

        m = tk.Menu(self, tearoff=0, bg=CARD, fg=FG, activebackground="#2d1f4d",
                    activeforeground="#fff", font=FONT, bd=1)

        sort_m = tk.Menu(m, tearoff=0, bg=CARD, fg=FG, activebackground="#2d1f4d", activeforeground="#fff", font=FONT)
        for lbl_s, k, rev in (
            ("Theo tên hồ sơ (A-Z)", "name", False),
            ("Theo Logged (Yes trước)", "logged", False),
            ("Theo Views 30d (Cao → Thấp)", "v30", True),
            ("Theo Follow (Cao → Thấp)", "follow", True),
            ("Theo Tổng View (Cao → Thấp)", "views", True),
            ("Theo Tổng Like (Cao → Thấp)", "likes", True),
            ("Theo Quốc gia (QG)", "qg", False),
            ("Theo Doanh thu ($Earned)", "earned", True),
            ("Theo Số dư ($Balance)", "balance", True),
            ("Theo KYC", "kyc", False),
            ("Theo Tình trạng", "status", False),
        ):
            sort_m.add_command(label=lbl_s, command=lambda k=k, r=rev: self.sort_by(k, r))

        copy_m = tk.Menu(m, tearoff=0, bg=CARD, fg=FG, activebackground="#2d1f4d", activeforeground="#fff", font=FONT)
        for lbl_c, k in (
            ("Copy ID TikTok", "username"),
            ("Copy Link Kênh", "channel_url"),
            ("Copy Cookie", "cookie"),
            ("Copy Proxy", "proxy"),
            ("Copy Email", "email"),
            ("Copy Full (ID|Pass|Email|PassMail|Cookie)", "full"),
        ):
            copy_m.add_command(label=lbl_c, command=lambda k=k: self.copy_field(k))

        run = self.run_task
        n_sel = len(self.selected_accounts())
        multi_tag = f"  [{n_sel} kênh]" if n_sel > 1 else ""
        items = [
            (f"1. 📊 Thống kê video kênh (Bảng chi tiết){multi_tag}", lambda: self.open_profile_data(tab=1)),
            (f"2. 📈 Quét chỉ số kênh (Views 30d, Follow, Tổng View, Video, Tym){multi_tag}", lambda: run("full")),
            (f"3. 🔍 Quét tình trạng Logged (Check Login: Yes / No){multi_tag}", lambda: run("check")),
            (f"4. ⚠ Quét video vi phạm (VVP){multi_tag}", lambda: self.open_profile_data(tab=2, rescan=True)),
            ("5. 🗑 Xóa video trên kênh", lambda: self.open_profile_data(tab=0)),
            ("6. ✏ Sửa thông tin tài khoản", self.edit_account),
            (f"7. 🔑 Đăng nhập tự động{multi_tag}", lambda: run("auto_login")),
            (f"8. 📧 Đăng nhập Hotmail tự động (Lưu session){multi_tag}", lambda: run("hotmail_login")),
            (f"9. 🌐 Mở Chrome Profile{multi_tag}", lambda: run("open")),
            ("🗂 Sắp xếp danh sách tài khoản", sort_m),
            None,
            (f"10. ⚡ Gửi đơn đăng ký bật kiếm tiền{multi_tag}", lambda: run("apply_bkt")),
            (f"11. 🎯 Check tình trạng Bật Kiếm Tiền (API){multi_tag}", lambda: run("check_bkt")),
            (f"12. 🪪 Check tình trạng KYC (Xác minh danh tính){multi_tag}", lambda: run("check_kyc")),
            (f"13. 🌍 Check quốc gia tài khoản (Country / QG){multi_tag}", lambda: run("country")),
            (f"14. 🛡 Kháng cáo Kênh / Video (Auto Appeal){multi_tag}", self.open_auto_appeal),
            (f"15. ⚠ Rút khỏi Quỹ Kiếm Tiền (Opt-out Creator Rewards){multi_tag}", self.opt_out_crp),
            (f"16. 💰 Quét Doanh Thu Số Dư ($Earned / $Balance){multi_tag}", lambda: run("scan_revenue")),
            (f"17. 💵 Cài đặt Min Pay rút tiền (Payout Threshold){multi_tag}", self.set_min_pay),
            None,
            (f"18. 🔗 Cài đặt Proxy hàng loạt{multi_tag}", self.bulk_proxy),
            (f"19. 📂 Chuyển tài khoản sang dự án khác{multi_tag}", self.set_project),
            (f"20. 💳 Thêm liên kết vào paypal{multi_tag}", lambda: run("link_paypal")),
            (f"21. 🔍 Check tài khoản PayPal liên kết (API){multi_tag}", lambda: run("check_paypal")),
            None,
            (f"22. 📋 Copy thông tin{multi_tag}", copy_m),
            (f"23. 📤 Xuất thông tin tài khoản (TXT){multi_tag}", self.export_txt),
            (f"24. 📁 Đặt Thư mục Upload riêng{multi_tag}", self.set_upload_dir),
            (f"25. 📂 Load Video Folder Riêng{multi_tag}", self.load_folder_picker),
            None,
            (f"26. 🔄 Cập nhật lại ID kênh{multi_tag}", lambda: run("update_id")),
            ("27. 🗑 Mở Thùng Rác Video TikTok (30 ngày)", self.open_video_trash),
            (f"28. ❌ Xóa bỏ tài khoản (Bỏ vào Thùng rác){multi_tag}", self.delete_accounts),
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
        m = tk.Menu(self, tearoff=0, bg=CARD, fg=FG, activebackground="#2d1f4d",
                    activeforeground="#fff", font=FONT, bd=1)
        items = [
            ("✏ Thay đổi tiêu đề video", self.edit_video),
            ("📝 Thay đổi tiêu đề hàng loạt", self.batch_edit_title),
            None,
            ("🚀 Load các video vào hàng chờ", self.load_videos_to_queue),
            ("👤 Chọn kênh upload (Upload to)", self.assign_channel_upload),
            ("🎬 Render Shorts > 61s (GPU VGA)", self.render_selected_61s),
            ("📅 Đặt lịch upload (Lên lịch)", self.auto_schedule),
            ("🗑 Xóa lịch đã đặt (Xóa sạch lịch)", self.clear_schedule),
            None,
            ("👁 Đổi chế độ hiển thị (PUBLIC/PRIVATE)", self.toggle_video_privacy),
            ("🌐 Đổi Quyền Riêng Tư (TikTok Studio API)", lambda: self.open_profile_data(tab=0)),
            ("🗑 Xóa Video Kênh (TikTok Studio API)", lambda: self.open_profile_data(tab=0)),
            ("📂 Mở thư mục chứa file video", self.open_video_folder),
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
        m = tk.Menu(self, tearoff=0, bg=CARD, fg=FG, activebackground="#2d1f4d", activeforeground="#fff", font=FONT)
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
        s = config.load()
        s["clean_on_exit"] = self.clean_var.get()
        config.save(s)
        if self.clean_var.get():
            LOCAL.stop_all()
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
