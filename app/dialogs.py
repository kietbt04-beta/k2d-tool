"""Toàn bộ hộp thoại & cửa sổ chuyên sâu của K2D TOOL v2.0."""
from __future__ import annotations

import random
import shutil
import threading
import tkinter as tk
import uuid
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import config, tiktok_api, winembed
from .auth_mail import fetch_mailbox, generate_totp
from .gologin_provider import GOLOGIN, TOKEN_STORE, GoLoginError, GoLoginProfile, redact_secret
from .gpm_client import GPMClient, GPMError
from .local_browser import BROWSER_DIR
from .ui_theme import (
    BG, BLUE, BORDER, CARD, CORAL, CYAN, FG, FONT, FONT_B, FONT_S, GREEN, INPUT, MUTED, ORANGE, PANEL, PURPLE,
    RED, VIOLET, YELLOW,
    Dlg, check, entry, entry_val, gbtn, label, make_tree, nbtn, text_val, text_with_placeholder,
)


# --------------------------------------------------------------- ProfileDlg
class ProfileDlg(Dlg):
    """'THÊM HỒ SƠ TÀI KHOẢN MỚI' / 'SỬA LẠI HỒ SƠ CỦA BẠN' (bố cục 2 cột K2D TOOL)."""

    def __init__(self, parent, mode: str, acc=None):
        self.mode, self.acc = mode, acc
        super().__init__(parent, "Sửa lại hồ sơ của bạn" if acc else "Thêm hồ sơ tài khoản mới")

    def build(self):
        a = self.acc
        # Header
        hd = tk.Frame(self, bg=BG)
        hd.pack(fill="x", pady=(0, 10))
        badge = tk.Label(hd, text="◈", bg=CARD, fg=CORAL, font=("Segoe UI", 16, "bold"),
                         highlightthickness=1, highlightbackground=CORAL, padx=10, pady=4)
        badge.pack(side="left", padx=(0, 10))
        tf = tk.Frame(hd, bg=BG)
        tf.pack(side="left", fill="x")
        title = "CHỈNH SỬA HỒ SƠ TÀI KHOẢN" if a else "THÊM HỒ SƠ TÀI KHOẢN MỚI"
        sub = ("Cập nhật hồ sơ với các thông tin cần thiết và cấu hình trình duyệt, proxy, cookie."
               if a else "Điền thông tin tài khoản, 2FA, email, proxy và cookie cho hồ sơ mới.")
        label(tf, title, CORAL, ("Segoe UI", 13, "bold")).pack(anchor="w")
        label(tf, sub, MUTED, FONT_S).pack(anchor="w")

        def val(k, d=""):
            if a is None:
                return d
            try:
                return a[k] if a[k] is not None else d
            except Exception:
                return d

        self.v = {
            "profile_name": tk.StringVar(value=val("profile_name")),
            "username": tk.StringVar(value=val("username")),
            "email": tk.StringVar(value=val("email")),
            "password": tk.StringVar(value=val("password")),
            "totp_secret": tk.StringVar(value=val("totp_secret")),
            "passmail": tk.StringVar(value=val("passmail")),
            "proxy": tk.StringVar(value=val("proxy")),
            "ptype": tk.StringVar(value=val("ptype", "http")),
            "profile_id": tk.StringVar(value=val("profile_id")),
            "mail_kp": tk.StringVar(value=val("mail_kp")),
            "passmail_kp": tk.StringVar(value=val("passmail_kp")),
            "refresh_token": tk.StringVar(value=val("refresh_token")),
            "client_id": tk.StringVar(value=val("client_id")),
        }

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True)

        # ---- Cột trái
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 12))

        for lbl_txt, key in (("Tên hồ sơ:", "profile_name"), ("Username (ID TikTok):", "username"),
                             ("Email (Hotmail / Outlook):", "email")):
            label(left, lbl_txt, FG, FONT_S).pack(anchor="w", pady=(3, 1))
            entry(left, self.v[key], 36).pack(fill="x", ipady=3)

        # Password + eye toggle
        label(left, "Password hiện tại:", FG, FONT_S).pack(anchor="w", pady=(4, 1))
        pf = tk.Frame(left, bg=BG)
        pf.pack(fill="x")
        self.pw_e = entry(pf, self.v["password"], 32, show="●")
        self.pw_e.pack(side="left", fill="x", expand=True, ipady=3)
        tk.Button(pf, text="👁", command=lambda: self._toggle_show(self.pw_e), bg=INPUT, fg=CYAN,
                  relief="flat", bd=0, padx=6, cursor="hand2").pack(side="left", padx=(2, 0))

        # 2FA + Get code
        label(left, "2FA:", FG, FONT_S).pack(anchor="w", pady=(4, 1))
        f2 = tk.Frame(left, bg=BG)
        f2.pack(fill="x")
        self._ph_entries = {}
        e_2fa = entry(f2, self.v["totp_secret"], 24, "không có thì bỏ trống...")
        e_2fa.pack(side="left", fill="x", expand=True, ipady=3)
        self._ph_entries["totp_secret"] = e_2fa
        nbtn(f2, "Get code", self._get_2fa, GREEN, padx=8, pady=2).pack(side="left", padx=(4, 0))

        # Password mail + Kiểm tra hòm thư link
        pm_hdr = tk.Frame(left, bg=BG)
        pm_hdr.pack(fill="x", pady=(4, 1))
        label(pm_hdr, "Password mail:", FG, FONT_S).pack(side="left")
        lk_mail = tk.Label(pm_hdr, text="Kiểm tra hòm thư (hotmail/mailtm)", bg=BG, fg=GREEN,
                           font=("Segoe UI", 8, "bold underline"), cursor="hand2")
        lk_mail.pack(side="right")
        lk_mail.bind("<Button-1>", lambda _e: self._check_mail("read_mail_box"))

        pmf = tk.Frame(left, bg=BG)
        pmf.pack(fill="x")
        self.pm_e = entry(pmf, self.v["passmail"], 32, show="●")
        self.pm_e.pack(side="left", fill="x", expand=True, ipady=3)
        tk.Button(pmf, text="👁", command=lambda: self._toggle_show(self.pm_e), bg=INPUT, fg=CYAN,
                  relief="flat", bd=0, padx=6, cursor="hand2").pack(side="left", padx=(2, 0))

        # Ghi chú
        label(left, "Ghi chú cho tài khoản này:", FG, FONT_S).pack(anchor="w", pady=(4, 1))
        note_init = val("note") if a else ""
        self.note = text_with_placeholder(left, width=36, height=5,
                                          placeholder="" if note_init else "Nhập ghi chú...")
        self.note.pack(fill="both", expand=True, pady=(0, 6))
        if note_init:
            self.note.insert("1.0", note_init)

        self.create_var = tk.BooleanVar(value=True)
        if not a:
            txt = "Tự động tạo profile mới (GPM / Chromium)"
            check(left, txt, self.create_var, YELLOW).pack(anchor="w", pady=(0, 4))

        gbtn(left, "💾 Lưu thay đổi", self.ok, width=280, height=34, fg="#ffffff").pack(fill="x")

        # ---- Cột phải
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        banner = tk.Frame(right, bg=CARD, highlightthickness=1, highlightbackground=CORAL, height=58)
        banner.pack(fill="x", pady=(0, 8))
        banner.pack_propagate(False)
        bf = tk.Frame(banner, bg=CARD)
        bf.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(bf, text="◈ K2D", bg=CARD, fg=CORAL, font=("Segoe UI", 17, "bold")).pack(side="left")
        tk.Label(bf, text=" TOOL", bg=CARD, fg=CYAN, font=("Segoe UI", 17, "bold")).pack(side="left")
        tk.Label(bf, text="  PRO", bg=CARD, fg=MUTED, font=("Segoe UI", 9, "bold")).pack(side="left")

        # Proxy radios
        pr = tk.Frame(right, bg=BG)
        pr.pack(fill="x", pady=(0, 2))
        label(pr, "Proxy:", FG, FONT_S).pack(side="left", padx=(0, 4))
        for t in ("http", "socks5", "undetected"):
            lbl_t = "ID trình duyệt Undetected" if t == "undetected" else t
            tk.Radiobutton(pr, text=lbl_t, value=t, variable=self.v["ptype"], bg=BG, fg=FG, selectcolor=INPUT,
                           activebackground=BG, activeforeground=GREEN, font=FONT_S).pack(side="left", padx=3)

        p_inputs = tk.Frame(right, bg=BG)
        p_inputs.pack(fill="x", pady=(0, 4))
        e_px = entry(p_inputs, self.v["proxy"], 25, "Nhập proxy...")
        e_px.pack(side="left", fill="x", expand=True, padx=(0, 4), ipady=3)
        self._ph_entries["proxy"] = e_px
        entry(p_inputs, self.v["profile_id"], 25).pack(side="left", fill="x", expand=True, ipady=3)

        # Mail khôi phục & Mật khẩu mail khôi phục
        mk_row = tk.Frame(right, bg=BG)
        mk_row.pack(fill="x", pady=(2, 4))
        mk1 = tk.Frame(mk_row, bg=BG)
        mk1.pack(side="left", fill="x", expand=True, padx=(0, 4))
        label(mk1, "Mail khôi phục", FG, FONT_S).pack(anchor="w")
        e_mk = entry(mk1, self.v["mail_kp"], 24, "không có thì bỏ trống...")
        e_mk.pack(fill="x", ipady=3)
        self._ph_entries["mail_kp"] = e_mk
        mk2 = tk.Frame(mk_row, bg=BG)
        mk2.pack(side="left", fill="x", expand=True)
        label(mk2, "Mật khẩu mail khôi phục", FG, FONT_S).pack(anchor="w")
        e_pmk = entry(mk2, self.v["passmail_kp"], 24, "không có thì bỏ trống...")
        e_pmk.pack(fill="x", ipady=3)
        self._ph_entries["passmail_kp"] = e_pmk

        # Cookie
        label(right, "Cookie", FG, FONT_S).pack(anchor="w", pady=(2, 1))
        ck_init = val("cookie") if a else ""
        self.cookie = text_with_placeholder(right, width=54, height=9, font=("Consolas", 8),
                                            placeholder="" if ck_init else "Dán cookie tại đây...")
        self.cookie.pack(fill="both", expand=True, pady=(0, 6))
        if ck_init:
            self.cookie.insert("1.0", ck_init)

        # RefreshToken + link dongvan read_mail_box
        rt_hdr = tk.Frame(right, bg=BG)
        rt_hdr.pack(fill="x")
        label(rt_hdr, "RefreshToken Hotmail/Outlook:", FG, FONT_S).pack(side="left")
        lk1 = tk.Label(rt_hdr, text="Đọc qua dongvan read_mail_box", bg=BG, fg=GREEN,
                       font=("Segoe UI", 8, "bold underline"), cursor="hand2")
        lk1.pack(side="right")
        lk1.bind("<Button-1>", lambda _e: self._check_mail("read_mail_box"))
        entry(right, self.v["refresh_token"], 52).pack(fill="x", pady=(1, 4), ipady=3)

        # ClientID + link dongvan get_code_mail
        ci_hdr = tk.Frame(right, bg=BG)
        ci_hdr.pack(fill="x")
        label(ci_hdr, "ClientID Hotmail/Outlook:", FG, FONT_S).pack(side="left")
        lk2 = tk.Label(ci_hdr, text="Đọc qua dongvan get_code_mail", bg=BG, fg=GREEN,
                       font=("Segoe UI", 8, "bold underline"), cursor="hand2")
        lk2.pack(side="right")
        lk2.bind("<Button-1>", lambda _e: self._check_mail("get_code_mail"))
        entry(right, self.v["client_id"], 52).pack(fill="x", pady=(1, 2), ipady=3)

    @staticmethod
    def _toggle_show(w: tk.Entry):
        w.config(show="" if w.cget("show") else "●")

    def _get_2fa(self):
        try:
            sec = entry_val(self._ph_entries["totp_secret"], self.v["totp_secret"])
            code, rem = generate_totp(sec)
            self.clipboard_clear()
            self.clipboard_append(code)
            messagebox.showinfo("Mã 2FA TOTP", f"Mã 2FA: {code}  (còn {rem}s)\nĐã tự động copy vào Clipboard!", parent=self)
        except Exception as e:
            messagebox.showwarning("2FA", f"Không tạo được mã 2FA: {e}", parent=self)

    def _check_mail(self, mode: str):
        mail = self.v["email"].get().strip()
        pm = self.v["passmail"].get().strip()
        rt = self.v["refresh_token"].get().strip()
        cid = self.v["client_id"].get().strip()
        if not mail:
            messagebox.showwarning("Kiểm tra hòm thư", "Hãy nhập Email trước.", parent=self)
            return

        def run():
            res = fetch_mailbox(mail, pm, rt, cid, mode=mode)
            self.after(0, lambda: self._show_mail_result(mail, res))

        threading.Thread(target=run, daemon=True).start()

    def _show_mail_result(self, mail: str, res: dict):
        if not res.get("ok"):
            messagebox.showerror("Hòm thư", f"Không đọc được hộp thư {mail}:\n{res.get('error')}", parent=self)
            return
        code = res.get("code") or ""
        msgs = res.get("messages") or []
        lines = []
        if code:
            self.clipboard_clear()
            self.clipboard_append(code)
            lines.append(f"🔑 MÃ OTP TIKTOK MỚI NHẤT: {code} (đã copy Clipboard)\n" + "=" * 55)
        for i, m in enumerate(msgs[:8], 1):
            lines.append(f"{i}. [{m.get('date', '')}] {m.get('from', '')}\n   Tiêu đề: {m.get('subject', '')}\n   {m.get('message', '')[:200]}\n")
        if not lines:
            lines = ["Hòm thư trống hoặc không có email mới."]
        top = tk.Toplevel(self)
        top.title(f"Hòm thư: {mail}")
        top.configure(bg=BG, padx=12, pady=10)
        top.geometry("680x440")
        txt = tk.Text(top, bg=INPUT, fg=FG, font=("Consolas", 9), relief="flat", wrap="word")
        txt.pack(fill="both", expand=True)
        txt.insert("1.0", "\n".join(lines))
        txt.config(state="disabled")

    def ok(self):
        d = {}
        for k, v in self.v.items():
            if k in self._ph_entries:
                d[k] = entry_val(self._ph_entries[k], v)
            else:
                d[k] = v.get().strip()
        if not d["profile_name"] and not d["username"] and not d["email"]:
            messagebox.showwarning("Thiếu thông tin", "Vui lòng nhập Username hoặc Email cho tài khoản!", parent=self)
            return
        if not d["profile_name"]:
            d["profile_name"] = d["username"].lstrip("@") or d["email"].split("@")[0]
        d["username"] = d["username"].lstrip("@")
        d["cookie"] = text_val(self.cookie)
        d["note"] = text_val(self.note)
        d["create"] = self.create_var.get()
        if d["ptype"] == "undetected":
            d["ptype"] = "http"
        self.result = d
        self.destroy()


# --------------------------------------------------------------- BulkAddDlg
class BulkAddDlg(Dlg):
    """'K2D TOOL — Trình thêm hàng loạt tài khoản'."""

    RULES = [
        ("name", "name: Tên profile", GREEN),
        ("email", "email: Email", CYAN),
        ("password", "password: Password", RED),
        ("idTiktok", "idTiktok: ID Tiktok", PURPLE),
        ("proxy", "proxy: Định dạng proxy ip:port:usernameproxy:password", ORANGE),
        ("cookie", "cookie: Hỗ trợ cookie thường và cookie từ J2team", BLUE),
        ("auth2fa", "auth2fa: Mã 2FA code", PURPLE),
        ("passmail", "passmail: Password của email", YELLOW),
        ("refreshToken", "refreshToken: Refresh token của email outlook|hotmail", CYAN),
        ("clientId", "clientId: Client ID của email outlook|hotmail", BLUE),
        ("mailBackup", "mailBackup: Email khôi phục của email outlook|hotmail", GREEN),
        ("passmailBackup", "passmailBackup: Mật khẩu email khôi phục", ORANGE),
    ]

    def __init__(self, app):
        self.app = app
        super().__init__(app, "K2D TOOL — Trình thêm hàng loạt tài khoản")

    def build(self):
        hdr = tk.Frame(self, bg=BG)
        hdr.pack(fill="x", pady=(0, 8))
        label(hdr, "◈ K2D", CORAL, ("Segoe UI", 13, "bold")).pack(side="left")
        label(hdr, " TOOL", CYAN, ("Segoe UI", 13, "bold")).pack(side="left")
        label(hdr, "  Trình nhập hàng loạt tài khoản", FG, FONT_B).pack(side="left")

        top = tk.Frame(self, bg=BG)
        top.pack(fill="x")

        # Left format config
        left = tk.Frame(top, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, padx=10, pady=8)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        tk.Label(left, text="⚙ Cài đặt định dạng import", bg=PANEL, fg=GREEN, font=FONT_B,
                 highlightthickness=1, highlightbackground=GREEN, padx=8, pady=2).pack(anchor="w", pady=(0, 6))

        self.fmt = tk.StringVar(value="idTiktok | password | email | passmail | refreshToken | clientId")
        fe = entry(left, self.fmt, 54)
        fe.config(highlightbackground=GREEN, highlightcolor=GREEN)
        fe.pack(fill="x", ipady=4, pady=(0, 6))

        pf = tk.Frame(left, bg=PANEL)
        pf.pack(anchor="w", pady=(0, 6))
        label(pf, "Kiểu proxy:", FG, FONT_B, bg=PANEL).pack(side="left", padx=(0, 6))
        self.ptype = tk.StringVar(value="http")
        for t in ("http", "socks5"):
            tk.Radiobutton(pf, text=t, value=t, variable=self.ptype, bg=PANEL, fg=FG, selectcolor=INPUT,
                           activebackground=PANEL, activeforeground=GREEN, font=FONT_S).pack(side="left", padx=4)

        for txt, c in (
            ("▲ Định dạng bắt buộc phải phân cách bằng dấu |", ORANGE),
            ("▲ Bạn bắt buộc phải viết đúng quy tắc nếu không sẽ gây lỗi!!!", RED),
            ("▲ Bạn có thể thay đổi vị trí của quy tắc thoải mái để phù hợp với định dạng bạn muốn!!", ORANGE),
            ("▲ Bạn có thể Double-click vào quy tắc để CHỌN cho nhanh", RED),
        ):
            label(left, txt, c, FONT_S, bg=PANEL).pack(anchor="w", pady=1)

        # Right scrollable rules list
        right = tk.Frame(top, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, padx=8, pady=8)
        right.pack(side="left", fill="both")
        tk.Label(right, text="📘 Quy tắc", bg=PANEL, fg=GREEN, font=FONT_B,
                 highlightthickness=1, highlightbackground=GREEN, padx=8, pady=2).pack(anchor="w", pady=(0, 6))

        rc = tk.Frame(right, bg=PANEL)
        rc.pack(fill="both", expand=True)
        self.rules_lb = tk.Listbox(rc, width=42, height=8, bg=PANEL, fg=FG, relief="flat", bd=0,
                                   selectbackground="#2d1f4d", selectforeground="#fff", font=FONT_S, cursor="hand2")
        rsb = ttk.Scrollbar(rc, orient="vertical", command=self.rules_lb.yview)
        self.rules_lb.config(yscrollcommand=rsb.set)
        self.rules_lb.pack(side="left", fill="both", expand=True)
        rsb.pack(side="right", fill="y")
        for idx, (_key, desc, col) in enumerate(self.RULES):
            self.rules_lb.insert("end", desc)
            self.rules_lb.itemconfig(idx, fg=col)
        self.rules_lb.bind("<Double-1>", self._append_rule)

        # Bar above input box
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", pady=6)
        self.count_lbl = label(bar, "Số dòng: 0", GREEN, FONT_B)
        self.count_lbl.pack(side="left")
        nbtn(bar, "🧹 Xóa trắng", lambda: (self.t.delete("1.0", "end"), self._count()), RED).pack(side="right", padx=2)
        nbtn(bar, "📂 Nạp file TXT", self.load_txt, BLUE).pack(side="right", padx=2)

        self.t = tk.Text(self, width=106, height=13, bg=INPUT, fg=FG, insertbackground=FG, relief="flat",
                         font=("Consolas", 9), highlightthickness=1, highlightbackground=BLUE)
        self.t.pack(fill="both", expand=True)
        self.t.bind("<KeyRelease>", lambda _e: self._count())
        gbtn(self, "+ Thêm hàng loạt", self.go, width=760, height=34, fg="#ffffff").pack(fill="x", pady=(8, 0))

    def _append_rule(self, _e=None):
        sel = self.rules_lb.curselection()
        if not sel:
            return
        key = self.RULES[sel[0]][0]
        cur = self.fmt.get().strip()
        if not cur:
            self.fmt.set(key)
        else:
            cur = cur.rstrip("|").strip()
            self.fmt.set(f"{cur} | {key}")

    def _lines(self):
        return [ln.strip() for ln in self.t.get("1.0", "end").splitlines() if ln.strip()]

    def _count(self):
        self.count_lbl.config(text=f"Số dòng: {len(self._lines())}")

    def load_txt(self):
        f = filedialog.askopenfilename(filetypes=[("Text Files", "*.txt"), ("All", "*.*")], parent=self)
        if f:
            self.t.insert("end", Path(f).read_text(encoding="utf-8", errors="ignore").strip() + "\n")
            self._count()

    def go(self):
        keys = [k.strip() for k in self.fmt.get().split("|") if k.strip()]
        if not keys:
            messagebox.showwarning("Định dạng", "Chưa nhập định dạng import!", parent=self)
            return
        mode = self.app.mode_var.get()
        project = self.app.project_var.get() if self.app.project_var.get() != "Tất cả" else "Dự án mặc định"
        ok = bad = 0
        for n, line in enumerate(self._lines(), 1):
            parts = [x.strip() for x in line.split("|")]
            if not parts:
                bad += 1
                continue
            d = dict(zip(keys, parts + [""] * len(keys)))
            user = (d.get("idTiktok") or "").lstrip("@")
            mail = d.get("email") or ""
            name = d.get("name") or user or (mail.split("@")[0] if mail else f"Profile_{n}")
            proxy = d.get("proxy") or ""
            try:
                if mode == "gpm":
                    pid = self.app._gpm().create_profile(name, self.app._raw_proxy(proxy, self.ptype.get())).id
                else:
                    pid = "local-" + uuid.uuid4().hex[:10]
                self.app.db.add_account(
                    pid, name,
                    username=user,
                    password=d.get("password", ""),
                    email=mail,
                    passmail=d.get("passmail", ""),
                    mail_kp=d.get("mailBackup") or d.get("mailkp", ""),
                    passmail_kp=d.get("passmailBackup") or d.get("passmailkp", ""),
                    totp_secret=d.get("auth2fa", ""),
                    refresh_token=d.get("refreshToken", ""),
                    client_id=d.get("clientId", ""),
                    proxy=proxy,
                    ptype=self.ptype.get(),
                    cookie=d.get("cookie", ""),
                    project=project,
                    browser_type=mode,
                )
                ok += 1
            except GPMError as e:
                messagebox.showerror("GPM", f"Dòng {n}: {e}", parent=self)
                break
        messagebox.showinfo("Thêm hàng loạt hoàn tất",
                            f"Đã thêm thành công {ok} tài khoản vào danh sách dự án!\n(Bỏ qua: {bad} dòng)", parent=self)
        self.app.log(f"+ Thêm hàng loạt: {ok} tài khoản vào '{project}'")
        self.destroy()


# --------------------------------------------------------------- ExportTxtDlg (100% như video)
class ExportTxtDlg(Dlg):
    """'XUẤT THÔNG TIN TÀI KHOẢN' với chèn nhanh & Live Preview."""

    CHIPS = [
        ("ID", "username"),
        ("Pass", "password"),
        ("Cookie", "cookie"),
        ("Proxy", "proxy"),
        ("Email", "email"),
        ("PassMail", "passmail"),
        ("Tên hồ sơ", "profile_name"),
        ("Trạng thái", "status"),
        ("Quốc gia", "country"),
        ("PayPal", "paypal"),
        ("Follow", "followers"),
        ("Views 30d", "views_30d"),
    ]

    def __init__(self, parent, accounts: list):
        self.accounts = accounts
        super().__init__(parent, f"Xuất thông tin tài khoản ({len(accounts)} tài khoản)")

    def build(self):
        label(self, f"📤 XUẤT THÔNG TIN TÀI KHOẢN ({len(self.accounts)} tài khoản đã chọn)",
              GREEN, ("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 8))

        cfg = tk.LabelFrame(self, text=" Cấu Hình Định Dạng Xuất ", bg=BG, fg=CYAN, font=FONT_B,
                            bd=1, relief="solid", highlightbackground=BORDER)
        cfg.pack(fill="x", pady=(0, 8))

        r1 = tk.Frame(cfg, bg=BG)
        r1.pack(fill="x", padx=8, pady=6)
        label(r1, "Định dạng:", FG, FONT_B).pack(side="left", padx=(0, 6))
        self.fmt = tk.StringVar(value="")
        self._fmt_e = entry(
            r1, self.fmt, 78,
            "Nhấp chọn các nút bên dưới để tạo định dạng (vd: ID, Pass, PassMail, Cookie, Proxy...)...",
        )
        self._fmt_e.pack(side="left", fill="x", expand=True, ipady=3)
        self.fmt.trace_add("write", lambda *_: self._refresh_preview())

        r2 = tk.Frame(cfg, bg=BG)
        r2.pack(fill="x", padx=8, pady=(0, 8))
        label(r2, "Chèn nhanh:", MUTED, FONT_S).pack(side="left", padx=(0, 6))
        for lbl_t, _col in self.CHIPS:
            nbtn(r2, lbl_t, lambda t=lbl_t: self._insert_chip(t), BLUE, padx=7, pady=1, font=FONT_S).pack(side="left", padx=2)

        prev_box = tk.LabelFrame(self, text=" Xem Trước Kết Quả (Live Preview) ", bg=BG, fg=CYAN, font=FONT_B,
                                 bd=1, relief="solid", highlightbackground=BORDER)
        prev_box.pack(fill="both", expand=True, pady=(0, 8))
        self.prev = tk.Text(prev_box, width=96, height=12, bg=INPUT, fg="#a7f3d0", relief="flat",
                            font=("Consolas", 9), wrap="none")
        self.prev.pack(fill="both", expand=True, padx=6, pady=6)

        bot = tk.Frame(self, bg=BG)
        bot.pack(fill="x")
        gbtn(bot, "💾 XUẤT RA FILE TXT", self._save_txt, width=185, height=32, fg="#ffffff").pack(side="left", padx=(0, 6))
        nbtn(bot, "📋 SAO CHÉP TẤT CẢ", self._copy_all, BLUE, pady=5).pack(side="left")
        nbtn(bot, "Đóng", self.destroy, MUTED, pady=5).pack(side="right")
        self._refresh_preview()

    def _insert_chip(self, tag: str):
        cur = entry_val(self._fmt_e, self.fmt)
        self._fmt_e._has_ph = False
        self._fmt_e.config(fg=FG)
        self.fmt.set(f"{cur}|{tag}" if cur else tag)

    def _render_lines(self) -> str:
        mapping = {lbl.lower(): col for lbl, col in self.CHIPS}
        mapping.update({
            "idtiktok": "username", "2fa": "totp_secret", "auth2fa": "totp_secret",
            "refreshtoken": "refresh_token", "clientid": "client_id",
            "mailkp": "mail_kp", "mailbackup": "mail_kp",
            "passmailkp": "passmail_kp", "passmailbackup": "passmail_kp",
            "earned": "earned", "balance": "balance", "kyc": "kyc", "rpm": "rpm",
        })
        raw = entry_val(self._fmt_e, self.fmt)
        tokens = [t.strip() for t in raw.split("|") if t.strip()]
        if not tokens:
            return "(Vui lòng nhấp chọn các trường hoặc nhập định dạng ở trên để xem trước kết quả)"
        out = []
        for a in self.accounts:
            row = []
            for t in tokens:
                col = mapping.get(t.lower())
                row.append(str(a[col] if (col and col in a.keys() and a[col] is not None) else ""))
            out.append("|".join(row))
        return "\n".join(out)

    def _refresh_preview(self):
        self.prev.config(state="normal")
        self.prev.delete("1.0", "end")
        self.prev.insert("1.0", self._render_lines())
        self.prev.config(state="disabled")

    def _save_txt(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text Files", "*.txt")], parent=self)
        if not path:
            return
        Path(path).write_text(self._render_lines(), encoding="utf-8")
        messagebox.showinfo("Xuất TXT", f"Đã xuất {len(self.accounts)} tài khoản ra:\n{path}", parent=self)

    def _copy_all(self):
        self.clipboard_clear()
        self.clipboard_append(self._render_lines())
        messagebox.showinfo("Sao chép", f"Đã sao chép {len(self.accounts)} dòng vào Clipboard!", parent=self)


# --------------------------------------------------------------- AutoAppealDlg (100% như video)
class AutoAppealDlg(Dlg):
    """'Gửi Đơn Kháng Cáo TikTok (Auto Appeal)'."""

    def __init__(self, parent, username: str, default_target: str = ""):
        self.username = username
        self.default_target = default_target or username
        super().__init__(parent, "Gửi Đơn Kháng Cáo TikTok (Auto Appeal)")

    def build(self):
        label(self, f"Tài khoản:  @{self.username}", GREEN, FONT_B).pack(anchor="w", pady=(0, 6))
        label(self, "ID Kênh / ID Video cần kháng cáo:", FG, FONT_S).pack(anchor="w")
        self.target = tk.StringVar(value=self.default_target)
        entry(self, self.target, 56).pack(fill="x", ipady=3, pady=(2, 6))

        label(self, "Chọn mẫu lý do kháng cáo:", FG, FONT_S).pack(anchor="w")
        tpl_names = list(tiktok_api.APPEAL_TEMPLATES.keys())
        self.reason = tk.StringVar(value=tpl_names[0])
        cb = ttk.Combobox(self, textvariable=self.reason, values=tpl_names, state="readonly", width=56)
        cb.pack(fill="x", pady=(2, 6))
        cb.bind("<<ComboboxSelected>>", lambda _e: self._load_template())

        label(self, "Nội dung đơn kháng cáo (tiếng Anh chuẩn TikTok):", FG, FONT_S).pack(anchor="w")
        self.msg = tk.Text(self, width=60, height=7, bg=INPUT, fg=FG, insertbackground=FG, relief="flat",
                           font=FONT, wrap="word", highlightthickness=1, highlightbackground=BORDER)
        self.msg.pack(fill="both", expand=True, pady=(2, 10))
        self._load_template()

        bf = tk.Frame(self, bg=BG)
        bf.pack(fill="x")
        nbtn(bf, "⚡ GỬI ĐƠN KHÁNG CÁO NGAY", self.ok, RED, True, pady=5).pack(side="left", fill="x", expand=True, padx=(0, 6))
        nbtn(bf, "Hủy", self.destroy, BLUE, pady=5).pack(side="right", ipadx=18)

    def _load_template(self):
        self.msg.delete("1.0", "end")
        self.msg.insert("1.0", tiktok_api.APPEAL_TEMPLATES.get(self.reason.get(), ""))

    def ok(self):
        self.result = {
            "target": self.target.get().strip(),
            "reason": self.reason.get(),
            "message": self.msg.get("1.0", "end").strip(),
        }
        self.destroy()


# --------------------------------------------------------------- VideoTrashDlg (30 ngày)
class VideoTrashDlg(tk.Toplevel):
    """'Thùng Rác Video TikTok - Kênh @... (30 Ngày)'."""

    def __init__(self, app, acc_id: int):
        super().__init__(app)
        self.app, self.acc_id = app, acc_id
        acc = app.db.account(acc_id)
        uname = acc["username"] or acc["profile_name"]
        self.title(f"Thùng Rác Video TikTok - Kênh @{uname} (30 Ngày)")
        self.geometry("760x460")
        self.configure(bg=BG, padx=12, pady=10)

        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", pady=(0, 8))
        label(top, f"@{uname}", CYAN, ("Segoe UI", 11, "bold")).pack(side="left")
        nbtn(top, "🔍 Quét Thùng Rác", self._scan, BLUE, True).pack(side="right")

        cols = [("stt", "STT", 45), ("vid", "ID Video", 150), ("title", "Tiêu đề video", 290),
                ("del", "Thời gian xóa", 130), ("left", "Hạn còn lại", 100)]
        f, self.tree = make_tree(self, cols, 12)
        f.pack(fill="both", expand=True, pady=(0, 8))

        bot = tk.Frame(self, bg=BG)
        bot.pack(fill="x")
        self.info_lbl = label(bot, "ℹ Thùng rác hiện đang trống.", MUTED, FONT_S)
        self.info_lbl.pack(side="left")
        nbtn(bot, "🗑 Xóa Vĩnh Viễn Đã Chọn", lambda: self._act("trash_purge"), RED, True).pack(side="right", padx=(6, 0))
        nbtn(bot, "♻ Khôi Phục Video Đã Chọn", lambda: self._act("trash_restore"), GREEN, True).pack(side="right")

        self.reload()
        self.after(2000, self._poll)

    def reload(self):
        if not self.winfo_exists():
            return
        self.tree.delete(*self.tree.get_children())
        rows = self.app.db.video_trash(self.acc_id)
        for n, r in enumerate(rows, 1):
            self.tree.insert("", "end", iid=r["video_id"],
                             values=(n, r["video_id"], r["title"], r["deleted_at"], r["days_left"]))
        self.info_lbl.config(text=f"ℹ Có {len(rows)} video trong thùng rác." if rows else "ℹ Thùng rác hiện đang trống.")

    def _poll(self):
        if self.winfo_exists():
            self.reload()
            self.after(2000, self._poll)

    def _scan(self):
        self.app.runner.start("trash_scan", [self.acc_id])

    def _act(self, task: str):
        vids = list(self.tree.selection())
        if not vids:
            messagebox.showinfo("Thùng rác video", "Chọn ít nhất 1 video trước.", parent=self)
            return
        if task == "trash_purge" and not messagebox.askyesno("Xác nhận", f"XÓA VĨNH VIỄN {len(vids)} video?", parent=self):
            return
        self.app.runner.start(task, [self.acc_id], extra={"video_ids": vids})


# --------------------------------------------------------------- AccountTrashDlg (Sạch Profile)
class AccountTrashDlg(Dlg):
    """'Thùng Rác Tài Khoản' — Khôi phục hoặc Xóa vĩnh viễn (đồng bộ xóa trên GPM/Chromium)."""

    def __init__(self, app):
        self.app = app
        super().__init__(app, "Thùng Rác Tài Khoản")

    def build(self):
        cols = [("stt", "STT", 45), ("id", "ID TikTok Đã Xóa", 260), ("st", "Trạng thái", 170)]
        f, self.tree = make_tree(self, cols, 12)
        f.pack(fill="both", expand=True, pady=(0, 10))
        self.tree.tag_configure("trash", foreground=GREEN)
        self._load()

        bf = tk.Frame(self, bg=BG)
        bf.pack(fill="x")
        nbtn(bf, "♻ Khôi phục lại", self._restore, GREEN, pady=5).pack(side="left", padx=(0, 8))
        nbtn(bf, "❌ Xóa Vĩnh Viễn (Sạch Profile)", self._purge, RED, pady=5).pack(side="left")

    def _load(self):
        self.tree.delete(*self.tree.get_children())
        for n, a in enumerate(self.app.db.trash(), 1):
            self.tree.insert("", "end", iid=str(a["id"]), tags=("trash",),
                             values=(n, a["username"] or a["profile_name"], "Trong thùng rác"))

    def _restore(self):
        ids = [int(i) for i in self.tree.selection()]
        if not ids:
            return
        for i in ids:
            self.app.db.update_account(i, deleted=0)
        self._load()
        self.app.refresh()

    def _purge(self):
        ids = [int(i) for i in self.tree.selection()]
        if not ids:
            return
        if not messagebox.askyesno("Xóa vĩnh viễn",
                                   f"XÓA VĨNH VIỄN {len(ids)} tài khoản và đồng bộ xóa luôn Profile GPM / Chromium?",
                                   parent=self):
            return
        for i in ids:
            a = self.app.db.account(i)
            if a:
                pid = str(a["profile_id"])
                btype = (a["browser_type"] or "gpm").lower()
                if pid.startswith("local-"):
                    shutil.rmtree(BROWSER_DIR / pid, ignore_errors=True)
                elif btype == "gpm":
                    try:
                        self.app._gpm().delete_profile(pid, hard=True)
                    except Exception:
                        pass
                self.app.db.delete_account(i)
        self._load()
        self.app.refresh()


# --------------------------------------------------------------- AssignChannelDlg (Rải video 4 kiểu)
class AssignChannelDlg(Dlg):
    """'Bảng chọn tài khoản để upload' — rải đơn lẻ / rải đan xen / rải ngẫu nhiên / Tất cả."""

    def __init__(self, app, video_ids: list[int]):
        self.app = app
        self.video_ids = video_ids
        self.checked: dict[int, bool] = {}
        super().__init__(app, "Bảng chọn tài khoản để upload")

    def build(self):
        cols = [("stt", "STT", 40), ("run", "Run", 42), ("avt", "Avt", 36), ("name", "Tên hồ sơ", 145),
                ("proxy", "Proxy", 100), ("user", "ID Tiktok", 140), ("views", "Tổng views", 82),
                ("v30", "Views 30", 78), ("status", "Tình trạng", 92), ("pid", "ID", 110)]
        f, self.tree = make_tree(self, cols, 11, drag_select=False)
        f.pack(fill="both", expand=True, pady=(0, 8))
        self.tree.tag_configure("chk", foreground=GREEN)
        self.tree.tag_configure("unchk", foreground=FG)
        self.accounts = self.app.db.accounts(self.app.project_var.get())
        for a in self.accounts:
            self.checked[a["id"]] = False
        self._render_rows()
        self.tree.bind("<Button-1>", self._on_click)

        # Action buttons row
        br = tk.Frame(self, bg=BG)
        br.pack(fill="x", pady=(0, 6))
        nbtn(br, "Thực hiện", self._apply, GREEN, pady=4).pack(side="left", padx=2)
        nbtn(br, "Tick all", lambda: self._set_all(True), BLUE, pady=4).pack(side="left", padx=2)
        nbtn(br, "Untick all", lambda: self._set_all(False), MUTED, pady=4).pack(side="left", padx=2)
        nbtn(br, "Xoá sạch trong bảng chính", self._clear_main_table, RED, pady=4).pack(side="left", padx=3)
        nbtn(br, "Xóa kênh gán", self._clear_assigned, RED, pady=4).pack(side="left", padx=2)

        # Radio distribution modes
        rr = tk.Frame(self, bg=BG)
        rr.pack(fill="x")
        self.mode = tk.StringVar(value="interleave")
        for txt, val in (("rải đơn lẻ", "single"), ("rải đan xen", "interleave"),
                         ("rải ngẫu nhiên", "random"), ("Tất cả", "all")):
            tk.Radiobutton(rr, text=txt, value=val, variable=self.mode, bg=BG, fg=FG, selectcolor=INPUT,
                           activebackground=BG, activeforeground=GREEN, font=FONT_B).pack(side="left", padx=8)
        self.info = label(rr, f"Bạn đang chuẩn bị rải {len(self.video_ids)} video", GREEN, FONT_S)
        self.info.pack(side="right", padx=4)

    def _render_rows(self):
        self.tree.delete(*self.tree.get_children())
        for n, a in enumerate(self.accounts, 1):
            c = self.checked.get(a["id"], False)
            self.tree.insert("", "end", iid=str(a["id"]), tags=("chk" if c else "unchk",), values=(
                n, "■" if c else "☐", "👤", a["profile_name"], a["proxy"], a["username"],
                f"{a['views_total']:,}", f"{a['views_30d']:,}", a["status"], str(a["profile_id"] or "")[:18]))

    def _on_click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid:
            aid = int(iid)
            self.checked[aid] = not self.checked.get(aid, False)
            self._render_rows()

    def _set_all(self, val: bool):
        for k in self.checked:
            self.checked[k] = val
        self._render_rows()

    def _clear_assigned(self):
        for vid in self.video_ids:
            self.app.db.update_video(vid, account_id=None)
        self.app.refresh_videos()
        messagebox.showinfo("Hoàn tất", "Đã xóa kênh gán (Upload to) của các video đã chọn.", parent=self)

    def _clear_main_table(self):
        if messagebox.askyesno("Xóa bảng chính", "Xóa sạch toàn bộ video đang có trong bảng chính?", parent=self):
            all_ids = [r["id"] for r in self.app.db.videos(include_unassigned=True)]
            if all_ids:
                self.app.db.delete_videos(all_ids)
            self.app.refresh_videos()
            self.destroy()

    def _apply(self):
        chosen = [aid for aid, v in self.checked.items() if v]
        if not chosen:
            messagebox.showwarning("Chưa chọn kênh", "Hãy tick chọn ít nhất 1 tài khoản ở bảng trên!", parent=self)
            return
        mode = self.mode.get()
        if mode == "single":
            for vid in self.video_ids:
                self.app.db.update_video(vid, account_id=chosen[0])
        elif mode == "interleave":
            for i, vid in enumerate(self.video_ids):
                self.app.db.update_video(vid, account_id=chosen[i % len(chosen)])
        elif mode == "random":
            for vid in self.video_ids:
                self.app.db.update_video(vid, account_id=random.choice(chosen))
        elif mode == "all":
            for vid in self.video_ids:
                row = self.app.db.q("SELECT * FROM videos WHERE id=?", (vid,))
                if not row:
                    continue
                v = row[0]
                self.app.db.update_video(vid, account_id=chosen[0])
                for extra_acc in chosen[1:]:
                    self.app.db.add_video(v["path"], account_id=extra_acc, caption=v["caption"],
                                          source=v["source"], privacy=v["privacy"], cover=v["cover"],
                                          schedule_at=v["schedule_at"])
        self.result = True
        self.destroy()


# --------------------------------------------------------------- BatchTitleDlg
class BatchTitleDlg(Dlg):
    """Thay đổi tiêu đề hàng loạt (Thêm tiền tố / hậu tố / thay thế / danh sách từng dòng)."""

    def __init__(self, parent, count: int):
        self.count = count
        super().__init__(parent, f"Thay đổi tiêu đề hàng loạt ({count} video)")

    def build(self):
        label(self, f"Đang áp dụng cho {self.count} video đã chọn:", CYAN, FONT_B).pack(anchor="w", pady=(0, 6))
        self.prefix = tk.StringVar()
        self.suffix = tk.StringVar()
        self.find = tk.StringVar()
        self.repl = tk.StringVar()
        g = tk.Frame(self, bg=BG)
        g.pack(fill="x", pady=(0, 6))
        for r, (t, v) in enumerate((("Thêm vào đầu (Prefix):", self.prefix),
                                    ("Thêm vào cuối / Hashtag (Suffix):", self.suffix),
                                    ("Tìm chuỗi:", self.find),
                                    ("Thay bằng:", self.repl))):
            label(g, t, FG, FONT_S).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 8))
            entry(g, v, 44).grid(row=r, column=1, pady=3)
        label(self, "Hoặc dán danh sách tiêu đề mới (mỗi dòng 1 video, bỏ trống nếu dùng quy tắc trên):",
              MUTED, FONT_S).pack(anchor="w")
        self.lines_t = tk.Text(self, width=64, height=8, bg=INPUT, fg=FG, relief="flat", font=FONT_S,
                               highlightthickness=1, highlightbackground=BORDER)
        self.lines_t.pack(fill="both", pady=6)
        nbtn(self, "💾 Áp dụng hàng loạt", self.ok, GREEN, True).pack(fill="x")

    def ok(self):
        self.result = {
            "prefix": self.prefix.get(),
            "suffix": self.suffix.get(),
            "find": self.find.get(),
            "replace": self.repl.get(),
            "lines": [ln.strip() for ln in self.lines_t.get("1.0", "end").splitlines() if ln.strip()],
        }
        self.destroy()


# --------------------------------------------------------------- BulkProxyDlg / MoveProjectDlg / MinPayDlg
class BulkProxyDlg(Dlg):
    """'Cài đặt Proxy' — nhập 1 proxy dùng chung hoặc nhiều dòng (mỗi dòng 1 tài khoản) + đồng bộ GPM."""

    def __init__(self, parent, count: int):
        self.count = count
        super().__init__(parent, "Cài đặt Proxy")

    def build(self):
        label(self, f"Nhập Proxy cho {self.count} tài khoản đang chọn (IP:Port hoặc IP:Port:User:Pass):",
              FG, FONT_S).pack(anchor="w", pady=(0, 6))
        self.t = tk.Text(self, width=54, height=4 if self.count > 1 else 2, bg=INPUT, fg=FG,
                         insertbackground=FG, relief="flat", font=("Consolas", 9),
                         highlightthickness=1, highlightbackground=CYAN)
        self.t.pack(fill="x", pady=(0, 8))
        bf = tk.Frame(self, bg=BG)
        bf.pack(fill="x")
        nbtn(bf, "OK", self.ok, BLUE, padx=24).pack(side="left", expand=True, padx=4)
        nbtn(bf, "Cancel", self.destroy, BLUE, padx=20).pack(side="left", expand=True, padx=4)

    def ok(self):
        self.result = [ln.strip() for ln in self.t.get("1.0", "end").splitlines() if ln.strip()]
        self.destroy()


class MoveProjectDlg(Dlg):
    """'Chuyển Dự Án'."""

    def __init__(self, parent, projects: list[str], count: int):
        self.projects, self.count = projects, count
        super().__init__(parent, "Chuyển Dự Án")

    def build(self):
        label(self, f"Chọn dự án đích để chuyển {self.count} tài khoản:", FG, FONT_S).pack(anchor="w", pady=(0, 6))
        self.proj = tk.StringVar(value=self.projects[0] if self.projects else "Dự án mặc định")
        ttk.Combobox(self, textvariable=self.proj, values=self.projects, width=38).pack(fill="x", pady=(0, 10))
        bf = tk.Frame(self, bg=BG)
        bf.pack(fill="x")
        nbtn(bf, "OK", self.ok, BLUE, padx=22).pack(side="left", expand=True, padx=4)
        nbtn(bf, "Cancel", self.destroy, BLUE, padx=18).pack(side="left", expand=True, padx=4)

    def ok(self):
        self.result = self.proj.get().strip()
        self.destroy()


class MinPayDlg(Dlg):
    """'Cài đặt Min Pay rút tiền (Payout Threshold)'."""

    def __init__(self, parent):
        super().__init__(parent, "Cài đặt Min Pay rút tiền (Payout Threshold)")

    def build(self):
        label(self, "Nhập hạn mức rút tiền tự động tối thiểu ($ USD, vd: 10, 50, 100):", FG, FONT_S).pack(anchor="w", pady=(0, 6))
        self.amount = tk.StringVar(value="50")
        entry(self, self.amount, 26).pack(fill="x", ipady=3, pady=(0, 10))
        bf = tk.Frame(self, bg=BG)
        bf.pack(fill="x")
        nbtn(bf, "Xác nhận", self.ok, GREEN, True).pack(side="left", expand=True, padx=4)
        nbtn(bf, "Hủy", self.destroy, MUTED).pack(side="left", expand=True, padx=4)

    def ok(self):
        try:
            self.result = max(1.0, float(self.amount.get().strip()))
        except ValueError:
            messagebox.showwarning("Sai định dạng", "Hãy nhập số tiền hợp lệ!", parent=self)
            return
        self.destroy()


# --------------------------------------------------------------- SettingsDlg
class SettingsDlg(Dlg):
    FIELDS = [
        ("gpm_flavor", "Loại GPM (global = Global v1, gpm = GPM VN v3)", ["global", "gpm"]),
        ("gpm_base_url", "GPM Local API URL", None),
        ("orbita_base_url", "GoLogin Desktop Local API URL", None),
        ("gologin_enabled", "Bật nhà cung cấp trình duyệt GoLogin", bool),
        ("gologin_mode", "Chế độ chạy GoLogin (local = Orbita, cloud = Cloud)", ["local", "cloud"]),
        ("window_scale", "Tỷ lệ cửa sổ trình duyệt", None),
        ("max_videos_per_account", "Số video tối đa / tài khoản / lượt", None),
        ("delay_between_posts", "Nghỉ giữa 2 video (giây)", None),
        ("delay_between_accounts", "Nghỉ giữa 2 tài khoản (giây)", None),
        ("upload_mode", "Chế độ đăng", ["post", "draft", "dry_run"]),
        ("default_caption", "Caption mặc định", None),
        ("default_hashtags", "Hashtag mặc định", None),
        ("precheck_video", "Kiểm tra file video (ffprobe) trước khi đăng", bool),
        ("repeat_enabled", "Chạy lặp tự động sau mỗi lượt đăng", bool),
        ("repeat_minutes", "Chạy lặp: đợi bao nhiêu phút giữa 2 lượt", None),
        ("delete_video_after_upload", "Xoá file video sau khi đăng thành công", bool),
        ("close_profile_after", "Đóng profile sau khi chạy xong", bool),
    ]
    INTS = ("max_videos_per_account", "delay_between_posts", "delay_between_accounts", "repeat_minutes")

    def __init__(self, parent):
        super().__init__(parent, "Cài đặt hệ thống — K2D TOOL v2.0")

    def build(self):
        self.s = config.load()
        self.vars = {}
        for r, (key, text, kind) in enumerate(self.FIELDS):
            label(self, text, FG, FONT_S).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 10))
            if kind is bool:
                v = tk.BooleanVar(value=bool(self.s.get(key)))
                check(self, "", v).grid(row=r, column=1, sticky="w")
            elif isinstance(kind, list):
                v = tk.StringVar(value=str(self.s.get(key, kind[0])))
                ttk.Combobox(self, textvariable=v, values=kind, state="readonly", width=18).grid(row=r, column=1, sticky="w")
            else:
                v = tk.StringVar(value=str(self.s.get(key, "")))
                entry(self, v, 44).grid(row=r, column=1, sticky="w")
            self.vars[key] = v
        bf = tk.Frame(self, bg=BG)
        bf.grid(row=len(self.FIELDS), column=0, columnspan=2, pady=(10, 0), sticky="ew")
        nbtn(bf, "Test kết nối GPM", self.test_gpm, BLUE).pack(side="left", padx=(0, 6))
        nbtn(bf, "🌐 Cấu hình GoLogin...", self._open_gologin, VIOLET).pack(side="left", padx=(0, 6))
        nbtn(bf, "💾 Lưu", self.ok, GREEN, True).pack(side="right")

    def _open_gologin(self):
        GoLoginDlg(self.master)

    def collect(self):
        s = dict(self.s)
        for key, _, _ in self.FIELDS:
            v = self.vars[key].get()
            if key in self.INTS:
                v = int(float(v))
            elif key == "window_scale":
                v = float(v)
            s[key] = v
        return s

    def test_gpm(self):
        try:
            s = self.collect()
            n = len(GPMClient(s["gpm_base_url"], s["gpm_flavor"]).list_profiles())
            messagebox.showinfo("GPM", f"Kết nối OK — {n} profile", parent=self)
        except (GPMError, ValueError) as e:
            messagebox.showerror("GPM", str(e), parent=self)

    def ok(self):
        try:
            config.save(self.collect())
        except ValueError:
            messagebox.showerror("Settings", "Các ô số phải là số", parent=self)
            return
        self.destroy()


# --------------------------------------------------------------- GoLoginDlg
class GoLoginDlg(tk.Toplevel):
    """Cấu hình tài khoản GoLogin (lưu token bảo mật DPAPI) & quản lý / chọn / Launch / Stop GoLogin Profiles."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("GoLogin Integration — Cấu hình & Chọn Profile")
        self.geometry("980x620")
        self.minsize(820, 520)
        self.configure(bg=BG, padx=14, pady=12)
        self.transient(app)
        self._profiles: list[GoLoginProfile] = []
        self._busy = False
        self._build()

    def _build(self):
        s = config.load()

        # Header
        hd = tk.Frame(self, bg=BG)
        hd.pack(fill="x", pady=(0, 10))
        label(hd, "🌐  GOLOGIN BROWSER PROVIDER", CORAL, ("Segoe UI", 12, "bold")).pack(side="left")
        self.conn_badge = tk.Label(
            hd, text="● Chưa kiểm tra", bg=CARD, fg=MUTED, font=FONT_B,
            highlightthickness=1, highlightbackground=BORDER, padx=10, pady=2,
        )
        self.conn_badge.pack(side="right")

        # Card 1: Configuration
        cfg_card = tk.Frame(self, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, padx=12, pady=10)
        cfg_card.pack(fill="x", pady=(0, 10))

        r0 = tk.Frame(cfg_card, bg=PANEL)
        r0.pack(fill="x", pady=(0, 6))
        self.enabled_var = tk.BooleanVar(value=bool(s.get("gologin_enabled", False)))
        check(r0, "Bật tích hợp GoLogin (Enable GoLogin)", self.enabled_var, GREEN, bg=PANEL, font=FONT_B).pack(side="left")
        label(r0, "   Chế độ:", MUTED, FONT_S, bg=PANEL).pack(side="left", padx=(14, 4))
        self.mode_var = tk.StringVar(value=s.get("gologin_mode", "local"))
        ttk.Combobox(r0, textvariable=self.mode_var, values=["local", "cloud"], state="readonly", width=10).pack(side="left")
        label(r0, "   Local API:", MUTED, FONT_S, bg=PANEL).pack(side="left", padx=(12, 4))
        self.local_url_var = tk.StringVar(value=s.get("orbita_base_url", "http://127.0.0.1:36912"))
        entry(r0, self.local_url_var, 26).pack(side="left")

        r1 = tk.Frame(cfg_card, bg=PANEL)
        r1.pack(fill="x")
        label(r1, "API Token (DPAPI):", FG, FONT_B, bg=PANEL).pack(side="left", padx=(0, 8))
        self.token_var = tk.StringVar(value="")
        self.token_entry = tk.Entry(
            r1, textvariable=self.token_var, width=44, bg=INPUT, fg=FG, insertbackground=CYAN,
            relief="flat", font=FONT, show="•", highlightthickness=1, highlightbackground=BORDER, highlightcolor=CORAL,
        )
        self.token_entry.pack(side="left", ipady=4, padx=(0, 8))
        has_tok = TOKEN_STORE.has_token()
        self.tok_hint = label(
            r1,
            "🔒 Đã lưu token bảo mật (nhập mới để đổi)" if has_tok else "Chưa có token — lấy tại app.gologin.com",
            GREEN if has_tok else MUTED, FONT_S, bg=PANEL,
        )
        self.tok_hint.pack(side="left", padx=(0, 8))

        r2 = tk.Frame(cfg_card, bg=PANEL)
        r2.pack(fill="x", pady=(8, 0))
        nbtn(r2, "💾 Lưu cấu hình", self._save_config, GREEN, True, padx=10, pady=3).pack(side="left", padx=(0, 6))
        nbtn(r2, "🔌 Test Connection", self._test_connection, BLUE, True, padx=10, pady=3).pack(side="left", padx=(0, 6))
        nbtn(r2, "🗑 Xóa Token đã lưu", self._clear_token, RED, padx=8, pady=3).pack(side="left")
        label(r2, "Token được mã hóa bằng Windows DPAPI — không lưu plaintext.", MUTED, FONT_S, bg=PANEL).pack(side="right")

        # Card 2: Profile list & controls
        prof_card = tk.Frame(self, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, padx=10, pady=10)
        prof_card.pack(fill="both", expand=True)

        tb = tk.Frame(prof_card, bg=PANEL)
        tb.pack(fill="x", pady=(0, 8))
        label(tb, "Tìm profile:", FG, FONT_S, bg=PANEL).pack(side="left", padx=(0, 6))
        self.search_var = tk.StringVar()
        self.search_e = entry(tb, self.search_var, 30, "Nhập tên hoặc Profile ID...")
        self.search_e.pack(side="left", ipady=3, padx=(0, 8))
        self.search_var.trace_add("write", lambda *_: self._render_profiles())
        nbtn(tb, "🔄 Refresh Profiles", self._refresh_profiles, CYAN, True, padx=10, pady=3).pack(side="left", padx=(0, 6))
        self.count_lbl = label(tb, "0 profiles", MUTED, FONT_S, bg=PANEL)
        self.count_lbl.pack(side="right")

        cols = [
            ("stt", "STT", 42),
            ("name", "Tên Profile", 210),
            ("id", "Profile ID", 205),
            ("os", "OS", 56),
            ("status", "Trạng thái", 100),
            ("proxy", "Proxy", 160),
            ("upd", "Cập nhật", 135),
        ]
        tf, self.tree = make_tree(prof_card, cols, 12)
        tf.pack(fill="both", expand=True, pady=(0, 8))
        self.tree.tag_configure("running", foreground=GREEN)
        self.tree.tag_configure("ready", foreground=FG)

        act = tk.Frame(prof_card, bg=PANEL)
        act.pack(fill="x")
        nbtn(act, "✅ Chọn Profile cho Automation", self._select_for_automation, CORAL, True, padx=12, pady=4).pack(side="left", padx=(0, 6))
        nbtn(act, "▶ Launch", self._launch_selected, GREEN, True, padx=10, pady=4).pack(side="left", padx=(0, 6))
        nbtn(act, "■ Stop", self._stop_selected, RED, True, padx=10, pady=4).pack(side="left", padx=(0, 6))
        self.msg_lbl = label(act, "Bấm 'Test Connection' hoặc 'Refresh Profiles' để tải danh sách GoLogin.", MUTED, FONT_S, bg=PANEL)
        self.msg_lbl.pack(side="right")

        if has_tok:
            self.after(150, self._refresh_profiles)

    def _apply_provider_cfg(self) -> tuple[str, str, str]:
        tok_in = self.token_var.get().strip()
        local_url = self.local_url_var.get().strip() or "http://127.0.0.1:36912"
        mode = self.mode_var.get().strip() or "local"
        if tok_in:
            TOKEN_STORE.save(tok_in)
            self.token_var.set("")
            self.tok_hint.config(text="🔒 Đã lưu token bảo mật (nhập mới để đổi)", fg=GREEN)
        s = config.load()
        s["gologin_enabled"] = self.enabled_var.get()
        s["gologin_mode"] = mode
        s["orbita_base_url"] = local_url
        config.save(s)
        if hasattr(self.app, "settings"):
            self.app.settings = s
        GOLOGIN.configure(token="", local_url=local_url, mode=mode)
        return TOKEN_STORE.load(), local_url, mode

    def _save_config(self):
        tok, local_url, mode = self._apply_provider_cfg()
        if self.enabled_var.get() and hasattr(self.app, "mode_var"):
            self.app.mode_var.set("orbita")
            if hasattr(self.app, "_save_ui_settings"):
                self.app._save_ui_settings()
        self.msg_lbl.config(
            text=f"Đã lưu cấu hình GoLogin ({mode.upper()} · {local_url})" + ("" if tok else " — chưa nhập token"),
            fg=GREEN if tok else ORANGE,
        )

    def _clear_token(self):
        if messagebox.askyesno("Xóa GoLogin Token", "Xóa GoLogin API Token đã lưu trên máy này?", parent=self):
            TOKEN_STORE.save("")
            GOLOGIN.configure(token="")
            self.tok_hint.config(text="Chưa có token — lấy tại app.gologin.com", fg=MUTED)
            self.conn_badge.config(text="● Chưa kết nối", fg=MUTED, highlightbackground=BORDER)
            self.msg_lbl.config(text="Đã xóa GoLogin API Token khỏi kho bảo mật DPAPI.", fg=ORANGE)

    def _set_status(self, text: str, color: str):
        if self.winfo_exists():
            self.conn_badge.config(text=text, fg=color, highlightbackground=color)

    def _test_connection(self):
        if self._busy:
            return
        self._apply_provider_cfg()
        self._busy = True
        self._set_status("● Đang kết nối...", YELLOW)
        self.msg_lbl.config(text="Đang kiểm tra GoLogin API Token...", fg=CYAN)

        def _work():
            try:
                info = GOLOGIN.connect()
                loc_txt = "Local API OK" if info["local_ready"] else "Chưa bật GoLogin Desktop (:36912)"
                badge = f"● Đã kết nối ({info['total_profiles']} profiles)"
                msg = f"Kết nối GoLogin thành công — {info['total_profiles']} profiles · {loc_txt}"
                col = GREEN if info["local_ready"] or info["mode"] == "cloud" else ORANGE
                self.after(0, lambda: self._on_conn_done(badge, msg, col, True))
            except Exception as e:  # noqa: BLE001
                err = redact_secret(str(e))
                self.after(0, lambda: self._on_conn_done("● Lỗi kết nối", err, RED, False))

        threading.Thread(target=_work, daemon=True).start()

    def _on_conn_done(self, badge: str, msg: str, color: str, ok: bool):
        self._busy = False
        if not self.winfo_exists():
            return
        self._set_status(badge, color)
        self.msg_lbl.config(text=msg[:110], fg=color)
        if ok and not self._profiles:
            self._refresh_profiles()

    def _refresh_profiles(self):
        if self._busy:
            return
        self._apply_provider_cfg()
        self._busy = True
        self.msg_lbl.config(text="Đang tải danh sách GoLogin profiles...", fg=CYAN)

        def _work():
            try:
                items = GOLOGIN.get_profiles()
                self.after(0, lambda: self._on_profiles_loaded(items, ""))
            except Exception as e:  # noqa: BLE001
                err = redact_secret(str(e))
                self.after(0, lambda: self._on_profiles_loaded([], err))

        threading.Thread(target=_work, daemon=True).start()

    def _on_profiles_loaded(self, items: list[GoLoginProfile], err: str):
        self._busy = False
        if not self.winfo_exists():
            return
        if err:
            self._set_status("● Lỗi tải profile", RED)
            self.msg_lbl.config(text=err[:110], fg=RED)
            return
        self._profiles = items
        self._set_status(f"● Đã kết nối ({len(items)} profiles)", GREEN)
        self.msg_lbl.config(text=f"Đã tải xong {len(items)} GoLogin profiles.", fg=GREEN)
        self._render_profiles()

    def _render_profiles(self):
        kw = entry_val(self.search_e, self.search_var).lower()
        sel = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        shown = 0
        for p in self._profiles:
            if kw and kw not in f"{p.name} {p.id} {p.proxy_summary} {p.os}".lower():
                continue
            shown += 1
            running = GOLOGIN.is_running(p.id)
            st_txt = "Đang chạy" if running else p.status
            self.tree.insert(
                "", "end", iid=p.id, tags=("running" if running else "ready",),
                values=(shown, p.name, p.id, p.os or "-", st_txt, p.proxy_summary or "-", p.updated_at or "-"),
            )
        keep = [i for i in sel if self.tree.exists(i)]
        if keep:
            self.tree.selection_set(keep)
        self.count_lbl.config(text=f"Hiển thị {shown}/{len(self._profiles)} profiles")

    def _selected_profiles(self) -> list[GoLoginProfile]:
        ids = set(self.tree.selection())
        return [p for p in self._profiles if p.id in ids]

    def _select_for_automation(self):
        chosen = self._selected_profiles()
        if not chosen:
            messagebox.showinfo("GoLogin", "Hãy chọn ít nhất 1 GoLogin profile trong bảng trên.", parent=self)
            return
        self.enabled_var.set(True)
        self._apply_provider_cfg()
        proj = self.app.project_var.get() if hasattr(self.app, "project_var") else "Dự án mặc định"
        if proj == "Tất cả":
            proj = "Dự án mặc định"
        added_ids: list[str] = []
        for p in chosen:
            aid = self.app.db.add_account(p.id, p.name, proxy=p.proxy_summary, project=proj, browser_type="gologin")
            added_ids.append(str(aid))
        if hasattr(self.app, "mode_var"):
            self.app.mode_var.set("orbita")
            self.app._save_ui_settings()
        if hasattr(self.app, "refresh"):
            self.app.refresh()
            keep = [i for i in added_ids if self.app.acc_tree.exists(i)]
            if keep:
                self.app.acc_tree.selection_set(keep)
                self.app._on_acc_select()
        if hasattr(self.app, "log"):
            self.app.log(f"🌐 Đã chọn {len(chosen)} GoLogin profile vào bảng chính (chế độ GoLogin).")
        self.msg_lbl.config(text=f"Đã gắn {len(chosen)} profile vào bảng chính & bật chế độ GoLogin!", fg=GREEN)

    def _launch_selected(self):
        chosen = self._selected_profiles()
        if not chosen:
            messagebox.showinfo("GoLogin", "Chọn 1 GoLogin profile để khởi chạy.", parent=self)
            return
        self._apply_provider_cfg()
        p = chosen[0]
        self.msg_lbl.config(text=f"Đang khởi chạy GoLogin profile '{p.name}'...", fg=CYAN)

        def _work():
            try:
                GOLOGIN.launch_profile(p.id, task_id="ui_launch")
                self.after(0, lambda: self._after_action(f"Đã mở GoLogin profile '{p.name}'", GREEN))
            except GoLoginError as e:
                err = redact_secret(str(e))
                self.after(0, lambda: self._after_action(err, RED))

        threading.Thread(target=_work, daemon=True).start()

    def _stop_selected(self):
        chosen = self._selected_profiles()
        if not chosen:
            messagebox.showinfo("GoLogin", "Chọn GoLogin profile cần dừng.", parent=self)
            return
        self._apply_provider_cfg()

        def _work():
            stopped = 0
            for p in chosen:
                if GOLOGIN.stop_profile(p.id, force=True):
                    stopped += 1
            self.after(0, lambda: self._after_action(f"Đã dừng & đồng bộ {stopped} GoLogin profile.", ORANGE))

        threading.Thread(target=_work, daemon=True).start()

    def _after_action(self, msg: str, color: str):
        if not self.winfo_exists():
            return
        self.msg_lbl.config(text=msg[:110], fg=color)
        self._render_profiles()


# --------------------------------------------------------------- ProfileDataWindow (3 tabs y hệt video)
class ProfileDataWindow(tk.Toplevel):
    """'Dữ liệu hồ sơ' với 3 tab: Công cụ | Dạng bảng compact | Kiểm tra vi phạm (Chỉ video lỗi)."""

    def __init__(self, app, acc_id: int, tab: int = 1, rescan: bool = False):
        super().__init__(app)
        self.app, self.acc_id = app, acc_id
        a = app.db.account(acc_id)
        self.title(f"Dữ liệu hồ sơ: {a['profile_name']} - {a['username']}")
        self.geometry("1360x760")
        self.configure(bg=BG)
        self.sort_col, self.sort_rev = None, False
        self.c_checked: set[str] = set()
        self.v_checked: set[str] = set()
        self._scanning_mode = ""  # "compact" | "vvp" | ""
        self._prev_on_videos_done = app.runner.on_videos_done
        app.runner.on_videos_done = self._on_videos_done
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        hd = tk.Frame(self, bg=BG)
        hd.pack(fill="x", padx=10, pady=8)
        label(hd, "Dữ liệu hồ sơ:", FG, FONT_B).pack(side="left")
        self.head = label(hd, f" {a['profile_name']} - {a['username']}", GREEN, FONT_B)
        self.head.pack(side="left")
        nbtn(hd, "Copy", self.copy, BLUE).pack(side="left", padx=(14, 4))
        nbtn(hd, "Check shadowban", self.check_shadow, BLUE).pack(side="left", padx=4)
        nbtn(hd, "🗑 Thùng Rác Video (30d)", lambda: VideoTrashDlg(self.app, self.acc_id), RED).pack(side="left", padx=4)
        nbtn(hd, "🔗 Mở video trên web", self.open_web, PURPLE).pack(side="right", padx=4)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.t_tool = tk.Frame(self.nb, bg=BG)
        self.t_compact = tk.Frame(self.nb, bg=BG)
        self.t_vvp = tk.Frame(self.nb, bg=BG)
        self.nb.add(self.t_tool, text="Công cụ")
        self.nb.add(self.t_compact, text="Dạng bảng compact")
        self.nb.add(self.t_vvp, text="Kiểm tra vi phạm (Chỉ video lỗi)")
        self._build_tool()
        self._build_compact()
        self._build_vvp()
        self.nb.select(tab)
        self.reload()
        self.after(2000, self._poll)
        if rescan:
            self.scan()

    def _card(self, parent, title, color, val_color=GREEN, sub="Last update: -"):
        f = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=color, padx=12, pady=8)
        label(f, title, color, FONT_B, bg=PANEL).pack(anchor="w")
        v = label(f, "0", val_color, ("Segoe UI", 18, "bold"), bg=PANEL)
        v.pack(anchor="w", pady=2)
        u = label(f, sub, MUTED, FONT_S, bg=PANEL)
        u.pack(anchor="w")
        return f, v, u

    def _build_tool(self):
        t = self.t_tool
        bar = tk.Frame(t, bg=BG)
        bar.pack(fill="x", pady=6)
        nbtn(bar, "⬇ Load All Video", self.scan, GREEN, True).pack(side="left", padx=2)
        nbtn(bar, "📈 Quét chỉ số đầy đủ", lambda: self.app.runner.start("full", [self.acc_id]), BLUE).pack(side="left", padx=2)
        nbtn(bar, "◯ Dừng load", self.app.runner.stop, RED).pack(side="left", padx=2)
        nbtn(bar, "Reset sắp xếp", self.reset_sort, BLUE).pack(side="left", padx=2)
        self.sel_lbl = label(bar, "Đã chọn: 0", MUTED, FONT_S)
        self.sel_lbl.pack(side="right")

        cols = [("stt", "STT", 40), ("title", "Tiêu đề video", 360), ("views", "Tổng view", 85),
                ("likes", "Tổng like", 75), ("cmt", "Tổng cmt", 70), ("priv", "Quyền riêng tư", 100),
                ("stage", "Trạng thái", 160), ("posted", "Thời gian đăng", 150), ("dur", "Thời lượng", 70),
                ("id", "ID video", 160)]
        f, self.tree = make_tree(t, cols, 16)
        f.pack(fill="both", expand=True)
        for k, title, _ in cols:
            self.tree.heading(k, text=title, command=lambda k=k: self.sort_by(k))
        self.tree.tag_configure("warn", foreground="#fbbf24")
        self.tree.tag_configure("zero", foreground="#f87171")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.sel_lbl.config(text=f"Đã chọn: {len(self.tree.selection())}"))

        act = tk.Frame(t, bg=BG)
        act.pack(fill="x", pady=6)
        nbtn(act, "🔒 Đổi riêng tư (Chỉ mình tôi)", lambda: self.action(self.tree, "private"), YELLOW).pack(side="left", padx=2)
        nbtn(act, "👥 Đổi Bạn bè", lambda: self.action(self.tree, "friends"), BLUE).pack(side="left", padx=2)
        nbtn(act, "🌍 Đổi công khai", lambda: self.action(self.tree, "public"), GREEN).pack(side="left", padx=2)
        nbtn(act, "🗑 Xóa video đã chọn", lambda: self.action(self.tree, "delete"), RED).pack(side="left", padx=2)

    def _build_compact(self):
        t = self.t_compact
        bar = tk.Frame(t, bg=BG)
        bar.pack(fill="x", pady=6)
        self.c_load_btn = gbtn(bar, "Load All Video", lambda: self.scan("compact"), width=130, height=28, fg="#ffffff")
        self.c_load_btn.pack(side="left", padx=2)
        nbtn(bar, "Lấy views 30 ngày", lambda: self.app.runner.start("full", [self.acc_id]), BLUE).pack(side="left", padx=2)
        nbtn(bar, "Dừng load", self.app.runner.stop, RED).pack(side="left", padx=2)
        nbtn(bar, "Reset sắp xếp", self.reset_sort, BLUE).pack(side="left", padx=2)
        self.csel_lbl = label(bar, "Đã chọn: 0", MUTED, FONT_S)
        self.csel_lbl.pack(side="right", padx=6)
        self.cdelay = tk.StringVar(value="0")
        tk.Spinbox(bar, from_=0, to=60, width=3, textvariable=self.cdelay, bg=INPUT, fg=FG, relief="flat").pack(side="right", padx=4)
        label(bar, "Delay (s):", FG, FONT_S).pack(side="right")
        self.cthreads = tk.StringVar(value="5")
        tk.Spinbox(bar, from_=1, to=20, width=3, textvariable=self.cthreads, bg=INPUT, fg=FG, relief="flat").pack(side="right", padx=4)
        label(bar, "Luồng:", FG, FONT_S).pack(side="right")

        body = tk.Frame(t, bg=BG)
        body.pack(fill="both", expand=True)
        cards = tk.Frame(body, bg=BG, width=210)
        cards.pack(side="left", fill="y", padx=(0, 10))
        cards.pack_propagate(False)
        self.cards = {}
        for key, title, col, vc in (
            ("v30", "📊 Views 30 Days", GREEN, GREEN),
            ("views", "👁 Tổng Views", BLUE, CYAN),
            ("follow", "👥 Tổng Followers", "#ec4899", "#f472b6"),
            ("likes", "❤ Tổng Likes", YELLOW, YELLOW),
        ):
            f, v, u = self._card(cards, title, col, vc)
            f.pack(fill="x", pady=5)
            self.cards[key] = (v, u)

        cols = [("stt", "STT", 40), ("run", "Run", 42), ("title", "Tiêu đề video", 340), ("views", "Tổng view", 82),
                ("likes", "Tổng like", 72), ("cmt", "Tổng cmt", 72), ("share", "Tổng share", 72),
                ("priv", "Trạng thái", 95), ("red", "Lỗi dòng đỏ", 115), ("posted", "Thời gian đăng", 145),
                ("id", "Vi...", 70)]
        f, self.ctree = make_tree(body, cols, 18)
        f.pack(side="left", fill="both", expand=True)
        for k, title, _ in cols:
            if k == "run":
                self.ctree.heading(k, text=title, command=lambda: self._toggle_all_checked(self.ctree, self.c_checked))
            else:
                self.ctree.heading(k, text=title, command=lambda k=k: self.sort_by(k))
        self.ctree.tag_configure("ok", foreground="#86efac")
        self.ctree.tag_configure("warn", foreground=ORANGE)
        self.ctree.bind("<Button-1>", lambda e: self._on_check_click(e, self.ctree, self.c_checked))
        self.ctree.bind("<Double-1>", lambda _e: self.open_web())
        self.ctree.bind("<Button-3>", lambda e: self._tree_menu(e, self.ctree, self.c_checked, False))
        self.ctree.bind("<<TreeviewSelect>>", lambda _e: self._update_counts())

    def _build_vvp(self):
        t = self.t_vvp
        bar = tk.Frame(t, bg=BG)
        bar.pack(fill="x", pady=6)
        self.v_scan_btn = nbtn(bar, "🔴 Quét Lại Toàn Bộ Vi Phạm (API)", lambda: self.scan("vvp"), RED, True)
        self.v_scan_btn.pack(side="left", padx=2)
        nbtn(bar, "⚡ Tự Động Kháng Cáo", self._auto_appeal_selected, BLUE, True).pack(side="left", padx=4)
        nbtn(bar, "🔒 Đổi Riêng Tư", lambda: self.action(self.vtree, "private", self.v_checked), BLUE).pack(side="left", padx=2)
        nbtn(bar, "🗑 Xóa Video Lỗi", lambda: self.action(self.vtree, "delete", self.v_checked), RED).pack(side="left", padx=2)
        self.gom = tk.BooleanVar(value=True)
        check(bar, "Gom 0 view / bóp tương tác", self.gom, GREEN).pack(side="left", padx=8)
        self.gom.trace_add("write", lambda *_: self.reload())
        self.vvp_summary = label(bar, "Quét xong 0 video! Phát hiện 0 video dính lỗi.", MUTED, FONT_S)
        self.vvp_summary.pack(side="left", padx=6)
        self.vsel_lbl = label(bar, "Đã chọn: 0", RED, FONT_B)
        self.vsel_lbl.pack(side="right", padx=6)

        body = tk.Frame(t, bg=BG)
        body.pack(fill="both", expand=True)
        cards = tk.Frame(body, bg=BG, width=210)
        cards.pack(side="left", fill="y", padx=(0, 10))
        cards.pack_propagate(False)
        self.vcards = {}
        for key, title, col, sub in (
            ("all", "⚠ Tổng Video Lỗi", RED, "Cần xử lý ngay"),
            ("unorig", "🚫 Không Nguyên Tác", ORANGE, "Mất đề xuất"),
            ("lowq", "📉 Chất Lượng Thấp", YELLOW, "0 view / bóp"),
            ("appealed", "🛡 Đã Kháng Cáo", BLUE, "Chờ TikTok duyệt"),
        ):
            f, v, _u = self._card(cards, title, col, col, sub=sub)
            f.pack(fill="x", pady=5)
            self.vcards[key] = v

        cols = [("stt", "STT", 40), ("run", "Run", 42), ("title", "Tiêu đề video vi phạm", 300),
                ("views", "Tổng view", 78), ("likes", "Tổng like", 70), ("priv", "Trạng thái", 90),
                ("detail", "Lỗi chi tiết (Vi phạm)", 190), ("code", "Mã xử phạt", 95),
                ("posted", "Thời gian đăng", 145), ("id", "Vi...", 70)]
        f, self.vtree = make_tree(body, cols, 16)
        f.pack(side="left", fill="both", expand=True)
        self.vtree.heading("run", text="Run", command=lambda: self._toggle_all_checked(self.vtree, self.v_checked))
        self.vtree.bind("<Button-1>", lambda e: self._on_check_click(e, self.vtree, self.v_checked))
        self.vtree.bind("<Double-1>", lambda _e: self.open_web())
        self.vtree.bind("<Button-3>", lambda e: self._tree_menu(e, self.vtree, self.v_checked, True))
        self.vtree.bind("<<TreeviewSelect>>", lambda _e: self._update_counts())

    def _rows(self):
        rows = [dict(r) for r in self.app.db.channel_videos(self.acc_id)]
        if self.sort_col:
            rows.sort(
                key=lambda r: r.get(self.sort_col) or 0 if self.sort_col in ("views", "likes", "comments")
                else str(r.get(self.sort_col) or ""),
                reverse=self.sort_rev,
            )
        return rows

    def sort_by(self, key):
        mapping = {"views": "views", "likes": "likes", "cmt": "comments", "title": "title",
                   "priv": "privacy", "stage": "stage", "dur": "duration"}
        col = mapping.get(key)
        if not col:
            return
        self.sort_rev = (not self.sort_rev) if self.sort_col == col else True
        self.sort_col = col
        self.reload()

    def reset_sort(self):
        self.sort_col, self.sort_rev = None, False
        self.reload()

    def reload(self):
        if not self.winfo_exists():
            return
        a = self.app.db.account(self.acc_id)
        if not a:
            return
        self.head.config(text=f" {a['profile_name']} - {a['username']}")
        upd = a["videos_at"] or a["stats_at"] or "-"
        for key, val in (("v30", a["views_30d"]), ("views", a["views_total"]),
                         ("follow", a["followers"]), ("likes", a["likes"])):
            self.cards[key][0].config(text=f"{val:,}")
            self.cards[key][1].config(text=f"Last update: {upd}")

        rows = self._rows()
        for tr in (self.tree, self.ctree, self.vtree):
            tr.delete(*tr.get_children())
        for n, v in enumerate(rows, 1):
            tag = ("warn",) if v["stage"] else (("zero",) if v["views"] == 0 else ())
            self.tree.insert("", "end", iid=v["video_id"], tags=tag, values=(
                n, v["title"], f"{v['views']:,}", f"{v['likes']:,}", v["comments"], v["privacy"],
                v["stage"] or "Không vi phạm", v["posted"], v["duration"], v["video_id"]))
            chk_c = "[✓]" if v["video_id"] in self.c_checked else "[ ]"
            self.ctree.insert("", "end", iid=v["video_id"], tags=("warn" if v["stage"] else "ok",), values=(
                n, chk_c, v["title"], f"{v['views']:,}", f"{v['likes']:,}", v["comments"], v.get("shares", 0),
                v["privacy"] or "Công khai", v["stage"] or "Không vi phạm", v["posted"], "Xem"))

        public = ("Mọi người", "Everyone", "Công khai", "")
        bad = [v for v in rows if v["stage"]]
        zero = [v for v in rows if not v["stage"] and v["views"] == 0 and v["privacy"] in public and v["posted"]]
        shown = bad + (zero if self.gom.get() else [])
        for n, v in enumerate(shown, 1):
            detail = v.get("violation_detail") or v["stage"] or "0 view / bóp tương tác"
            chk_v = "[✓]" if v["video_id"] in self.v_checked else "[ ]"
            self.vtree.insert("", "end", iid=v["video_id"], values=(
                n, chk_v, v["title"], f"{v['views']:,}", f"{v['likes']:,}", v["privacy"] or "Công khai",
                detail, v.get("penalty_code") or ("APPEALED" if v.get("appealed") else "—"),
                v["posted"], "Xem"))

        low = lambda v: (v["stage"] or "").lower()
        unorig = sum(1 for v in bad if any(k in low(v) for k in ("unoriginal", "nguyên tác", "reused", "ineligible")))
        appealed = sum(1 for v in rows if v.get("appealed"))
        self.vcards["all"].config(text=str(len(bad)))
        self.vcards["unorig"].config(text=str(unorig))
        self.vcards["lowq"].config(text=str(len(zero)))
        self.vcards["appealed"].config(text=str(appealed))
        if not self._scanning_mode:
            self.vvp_summary.config(text=f"Quét xong {len(rows)} video! Phát hiện {len(bad)} video dính lỗi.")
        self._update_counts()

    def _on_check_click(self, event, tree, checked: set[str]):
        col = tree.identify_column(event.x)
        iid = tree.identify_row(event.y)
        if not iid:
            return
        if col == "#2":  # Run checkbox column
            if iid in checked:
                checked.remove(iid)
            else:
                checked.add(iid)
            vals = list(tree.item(iid, "values"))
            if len(vals) > 1:
                vals[1] = "[✓]" if iid in checked else "[ ]"
                tree.item(iid, values=vals)
            self._update_counts()
            return "break"
        if col == f"#{len(tree['columns'])}":  # Vi... (Xem) column
            a = self.app.db.account(self.acc_id)
            if a:
                webbrowser.open(f"https://www.tiktok.com/@{a['username']}/video/{iid}")
            return "break"

    def _toggle_all_checked(self, tree, checked: set[str]):
        all_ids = list(tree.get_children())
        if all_ids and len(checked) >= len(all_ids):
            checked.clear()
        else:
            checked.update(all_ids)
        for iid in all_ids:
            vals = list(tree.item(iid, "values"))
            if len(vals) > 1:
                vals[1] = "[✓]" if iid in checked else "[ ]"
                tree.item(iid, values=vals)
        self._update_counts()

    def _update_counts(self):
        c_cnt = len(self.c_checked) or len(self.ctree.selection())
        v_cnt = len(self.v_checked) or len(self.vtree.selection())
        self.csel_lbl.config(text=f"Đã chọn: {c_cnt}")
        self.vsel_lbl.config(text=f"Đã chọn: {v_cnt}")

    def _tree_menu(self, event, tree, checked: set[str], is_vvp: bool):
        iid = tree.identify_row(event.y)
        if iid and iid not in tree.selection():
            tree.selection_set(iid)
        m = tk.Menu(self, tearoff=0, bg=CARD, fg=FG, activebackground="#2d1f4d", activeforeground="#fff", font=FONT)
        m.add_command(label="☑ Chọn tất cả", command=lambda: self._toggle_all_checked(tree, checked))
        m.add_command(label="🌐 Mở video trên web", command=self.open_web)
        m.add_separator()
        m.add_command(label="🔒 Đổi riêng tư (Chỉ mình tôi)", command=lambda: self.action(tree, "private", checked))
        m.add_command(label="🌍 Đổi công khai", command=lambda: self.action(tree, "public", checked))
        if is_vvp:
            m.add_command(label="⚡ Tự Động Kháng Cáo", command=self._auto_appeal_selected)
        m.add_separator()
        m.add_command(label="🗑 Xóa video đã chọn", command=lambda: self.action(tree, "delete", checked))
        m.tk_popup(event.x_root, event.y_root)

    def _on_videos_done(self, acc_id: int, total: int, vvp: int):
        if acc_id != self.acc_id or not self.winfo_exists():
            return
        mode = self._scanning_mode
        self._scanning_mode = ""

        def _ui():
            if not self.winfo_exists():
                return
            self.c_load_btn.set_text("Load All Video", CORAL, VIOLET)
            self.v_scan_btn.config(text="🔴 Quét Lại Toàn Bộ Vi Phạm (API)", bg=RED)
            self.reload()
            if mode == "vvp":
                messagebox.showinfo(
                    "Hoàn tất quét vi phạm",
                    f"Đã quét xong toàn bộ {total} video qua TikTok violation API!\n"
                    f"Phát hiện {vvp} video có dấu hiệu vi phạm hoặc bóp tương tác.",
                    parent=self,
                )
            elif mode == "compact":
                messagebox.showinfo("Tải video hoàn tất", f"Đã tải thành công {total} video của kênh!", parent=self)

        self.after(0, _ui)

    def _on_close(self):
        self.app.runner.on_videos_done = self._prev_on_videos_done
        self.destroy()

    def _poll(self):
        if self.winfo_exists():
            if self.app.dirty or self.app.runner.running:
                self.reload()
            self.after(2000, self._poll)

    def scan(self, mode: str = "compact"):
        self._scanning_mode = mode
        if mode == "vvp":
            self.v_scan_btn.config(text="⚡ Đang quét vi phạm...", bg=ORANGE)
            self.vvp_summary.config(text="⏳ Đang kết nối TikTok HTTP API quét vi phạm cho các video...")
        else:
            self.c_load_btn.set_text("Đang tải video...", "#22c55e", "#0284c7")
        self.app.runner.start("videos", [self.acc_id])

    def copy(self):
        a = self.app.db.account(self.acc_id)
        self.clipboard_clear()
        self.clipboard_append(f"{a['profile_name']}|{a['username']}|{a['profile_id']}")

    def check_shadow(self):
        from .worker import Runner as _R
        rows = [dict(r) for r in self.app.db.channel_videos(self.acc_id)]
        if not rows:
            messagebox.showinfo("Shadowban", "Chưa có dữ liệu video. Bấm 'Load All Video' trước.", parent=self)
            return
        verdict = _R.shadow_verdict(rows)
        self.app.db.update_account(self.acc_id, shadow=verdict)
        self.reload()
        messagebox.showinfo("Check shadowban", f"Kết quả: {verdict}", parent=self)

    def open_web(self):
        a = self.app.db.account(self.acc_id)
        picked = list(self.tree.selection() or self.ctree.selection() or self.vtree.selection())
        for iid in picked[:5]:
            webbrowser.open(f"https://www.tiktok.com/@{a['username']}/video/{iid}")

    def _auto_appeal_selected(self):
        vids = list(self.v_checked) or list(self.vtree.selection())
        if not vids:
            messagebox.showinfo("Kháng cáo", "Chọn ít nhất 1 video vi phạm trong bảng trước.", parent=self)
            return
        a = self.app.db.account(self.acc_id)
        res = AutoAppealDlg(self, a["username"] or a["profile_name"], vids[0]).result
        if res:
            self.app.runner.start("appeal", [self.acc_id], extra={**res, "video_ids": vids})

    def action(self, tree, what, checked: set[str] | None = None):
        ids = list(checked) if checked else list(tree.selection())
        if not ids:
            messagebox.showinfo("Chọn video", "Tick Run hoặc chọn video trong bảng trước.", parent=self)
            return
        try:
            dsec = max(0.0, float(self.cdelay.get()))
        except ValueError:
            dsec = 0.0
        if what == "delete":
            if not messagebox.askyesno("Xóa video", f"XÓA {len(ids)} video khỏi kênh TikTok?", parent=self):
                return
            self.app.runner.channel_action(self.acc_id, "delete", ids, delay_sec=dsec)
        else:
            self.app.runner.channel_action(self.acc_id, "privacy", ids, what, delay_sec=dsec)


# --------------------------------------------------------------- MonitorWindow (Hàng chờ + Split-screen như video!)
class MonitorWindow(tk.Toplevel):
    """'Màn hình theo dõi upload': cột trái nhóm theo từng kênh + cột phải nhúng trình duyệt chia lưới."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("K2D TOOL — Màn hình theo dõi upload")
        self.geometry("1520x860")
        self.configure(bg=BG)
        self.tiles: dict[int, dict] = {}
        s = config.load()

        # Top header
        top = tk.Frame(self, bg=CARD, highlightthickness=1, highlightbackground=BORDER, padx=10, pady=7)
        top.pack(fill="x", padx=8, pady=6)
        tk.Label(top, text="Hàng chờ", bg="#2b1220", fg=CORAL, font=FONT_B,
                 highlightthickness=1, highlightbackground=CORAL, padx=8, pady=2).pack(side="left", padx=(0, 8))
        label(top, "◈ Màn hình theo dõi trực tiếp", CYAN, FONT_B, bg=CARD).pack(side="left")
        self.flt = tk.StringVar()
        fe = entry(top, self.flt, 28, "Nhập tiêu đề video để lọc...")
        fe.pack(side="left", padx=12, ipady=2)
        fe.bind("<KeyRelease>", lambda _e: self._refresh_queue_cards())

        nbtn(top, "Đóng", self.close, RED, padx=10, pady=2).pack(side="right", padx=2)
        tk.Label(top, text="QUEUE", bg=CARD, fg=VIOLET, font=FONT_S).pack(side="right", padx=4)
        self.auto_clean = tk.BooleanVar(value=s.get("auto_clean_cache", False))
        check(top, "Auto dọn cache", self.auto_clean, FG, bg=CARD).pack(side="right", padx=4)
        self.embed_var = tk.BooleanVar(value=s.get("embed_monitor", True))
        check(top, "Đưa vào màn hình", self.embed_var, GREEN, bg=CARD).pack(side="right", padx=4)
        self.count_lbl = label(top, "Đang có 0", FG, FONT_B, bg=CARD)
        self.count_lbl.pack(side="right", padx=8)

        # Body split
        body = tk.PanedWindow(self, orient="horizontal", bg=BG, sashwidth=5, bd=0)
        body.pack(fill="both", expand=True, padx=8)

        # Left scrollable queue panel grouped by account
        left_wrap = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        self.q_canvas = tk.Canvas(left_wrap, bg=PANEL, highlightthickness=0)
        q_sb = ttk.Scrollbar(left_wrap, orient="vertical", command=self.q_canvas.yview)
        self.q_inner = tk.Frame(self.q_canvas, bg=PANEL)
        self.q_inner.bind("<Configure>", lambda _e: self.q_canvas.configure(scrollregion=self.q_canvas.bbox("all")))
        self.q_win = self.q_canvas.create_window((0, 0), window=self.q_inner, anchor="nw")
        self.q_canvas.bind("<Configure>", lambda e: self.q_canvas.itemconfig(self.q_win, width=e.width))
        self.q_canvas.configure(yscrollcommand=q_sb.set)
        self.q_canvas.pack(side="left", fill="both", expand=True)
        q_sb.pack(side="right", fill="y")
        body.add(left_wrap, minsize=310, width=360)

        # Right embedded browser grid
        self.grid_area = tk.Frame(body, bg="#07080d", highlightthickness=1, highlightbackground=VIOLET)
        body.add(self.grid_area, minsize=600)
        self.empty = label(
            self.grid_area,
            "◈ Chưa có tab nào đang upload.\nBấm ▶ Bắt đầu hoặc ▶ Chạy trên từng kênh để theo dõi trực tiếp tại đây!",
            MUTED, FONT_B, bg="#07080d", justify="center",
        )
        self.empty.place(relx=0.5, rely=0.5, anchor="center")

        # Bottom control bar + mini log
        bot = tk.Frame(self, bg=BG)
        bot.pack(fill="x", padx=8, pady=6)
        b_left = tk.Frame(bot, bg=BG)
        b_left.pack(side="left", fill="x", expand=True)

        self.del_after = tk.BooleanVar(value=s.get("delete_video_after_upload", False))
        check(b_left, "ĐĂNG THÀNH CÔNG THÌ XÓA VIDEO KHỎI DỰ ÁN NÀY SẼ XÓA Ở BẢNG VÀ FILE GỐC",
              self.del_after, CYAN).pack(anchor="w")
        row = tk.Frame(b_left, bg=BG)
        row.pack(fill="x", pady=4)
        nbtn(row, "▶ Bắt đầu", self.start_all, GREEN).pack(side="left", padx=2)
        nbtn(row, "■ Dừng", self.app.runner.stop, RED).pack(side="left", padx=2)
        nbtn(row, "🔍 Tìm kiếm", self._refresh_queue_cards, BLUE).pack(side="left", padx=2)
        label(row, "  Luồng:", FG, FONT_S).pack(side="left")
        self.threads = tk.StringVar(value=str(s.get("upload_threads", 2)))
        tk.Spinbox(row, from_=1, to=20, width=4, textvariable=self.threads, bg=INPUT, fg=FG,
                   buttonbackground=INPUT, relief="flat").pack(side="left", padx=4)
        label(row, "delay:", FG, FONT_S).pack(side="left")
        self.delay = tk.StringVar(value=str(s.get("delay_between_posts", 1)))
        tk.Spinbox(row, from_=0, to=600, width=4, textvariable=self.delay, bg=INPUT, fg=FG,
                   buttonbackground=INPUT, relief="flat").pack(side="left", padx=4)

        self.log = tk.Text(bot, width=54, height=4, bg="#03070f", fg="#fca5a5", relief="flat",
                           font=("Consolas", 8), highlightthickness=1, highlightbackground=BORDER)
        self.log.pack(side="right", padx=(8, 0))

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.grid_area.bind("<Configure>", lambda _e: self._layout())
        self._last_sig = None
        self._refresh_queue_cards()
        self.after(900, self._poll)

    def add_log(self, line: str):
        if self.winfo_exists():
            self.log.insert("end", line + "\n")
            self.log.see("end")

    def _save(self):
        s = config.load()
        try:
            s["upload_threads"] = max(1, int(self.threads.get()))
            s["delay_between_posts"] = max(0, int(self.delay.get()))
        except ValueError:
            pass
        s["delete_video_after_upload"] = self.del_after.get()
        s["auto_clean_cache"] = self.auto_clean.get()
        s["embed_monitor"] = self.embed_var.get()
        config.save(s)

    def _queued_account_ids(self) -> list[int]:
        rows = self.app.db.queued_videos()
        seen: list[int] = []
        for r in rows:
            if r["account_id"] and r["account_id"] not in seen and r["status"] == "pending":
                seen.append(r["account_id"])
        return seen

    def start_all(self):
        self._save()
        ids = self._queued_account_ids()
        if not ids:
            messagebox.showinfo("Hàng chờ", "Không có video nào đang chờ upload trong hàng chờ.", parent=self)
            return
        self.app.runner.start("upload", ids)

    def start_one(self, acc_id: int):
        self._save()
        self.app.runner.start("upload", [acc_id])

    def _remove_video(self, vid: int):
        self.app.db.update_video(vid, queued=0)
        self.app.db.delete_videos([vid])
        self._last_sig = None
        self._refresh_queue_cards()
        self.app.refresh_videos()

    def _remove_account_queue(self, acc_id: int):
        vids = [r["id"] for r in self.app.db.queued_videos(acc_id)]
        if vids:
            self.app.db.delete_videos(vids)
        self._last_sig = None
        self._refresh_queue_cards()
        self.app.refresh_videos()

    def _refresh_queue_cards(self):
        if not self.winfo_exists():
            return
        rows = self.app.db.queued_videos()
        kw = "" if self.flt.get().startswith("Nhập tiêu đề") else self.flt.get().lower().strip()
        grouped: dict[int, list] = {}
        for r in rows:
            title = r["caption"] or Path(r["path"]).name
            if kw and kw not in (title + r["profile_name"] + r["username"]).lower():
                continue
            grouped.setdefault(r["account_id"], []).append(r)

        live_snap = self.app.runner.live_snapshot()
        sig = [(aid, [(r["id"], r["status"],
                       self.app.runner.video_states.get(r["id"], ""),
                       self.app.runner.video_steps.get(r["id"], "")) for r in vs],
                live_snap.get(aid, {}).get("status", ""))
               for aid, vs in grouped.items()]
        if sig == self._last_sig:
            return
        self._last_sig = sig

        for w in self.q_inner.winfo_children():
            w.destroy()

        self.count_lbl.config(text=f"Đang có {len(grouped)}")
        for aid, vs in grouped.items():
            name = vs[0]["username"] or vs[0]["profile_name"]
            live_st = live_snap.get(aid, {}).get("status") or "Chờ tải"
            card_border = GREEN if live_st.startswith("Done") else BORDER
            card = tk.Frame(self.q_inner, bg=CARD, highlightthickness=1, highlightbackground=card_border, padx=6, pady=6)
            card.pack(fill="x", padx=4, pady=4)

            ch = tk.Frame(card, bg=CARD)
            ch.pack(fill="x", pady=(0, 4))
            label(ch, f"@{name}", CORAL, FONT_B, bg=CARD).pack(side="left")

            cb = tk.Frame(card, bg=CARD)
            cb.pack(fill="x", pady=(0, 4))
            nbtn(cb, "▶ Chạy", lambda a=aid: self.start_one(a), GREEN, padx=6, pady=1, font=FONT_S).pack(side="left", padx=2)
            nbtn(cb, "■ Stop", lambda a=aid: self.app.runner.stop_account(a), RED, padx=6, pady=1, font=FONT_S).pack(side="left", padx=2)
            nbtn(cb, "👁", lambda a=aid: self._focus_account(a), CYAN, padx=7, pady=1, font=FONT_S).pack(side="left", padx=2)
            nbtn(cb, "🗑 Xóa", lambda a=aid: self._remove_account_queue(a), RED, padx=6, pady=1, font=FONT_S).pack(side="right", padx=2)

            for v in vs[:12]:
                vr = tk.Frame(card, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, padx=4, pady=2)
                vr.pack(fill="x", pady=1)
                t_short = (v["caption"] or Path(v["path"]).name)[:20]
                label(vr, t_short, FG, FONT_S, bg=PANEL).pack(side="left")
                st_txt = self.app.runner.video_states.get(v["id"]) or {
                    "pending": "Sẵn sàng", "running": "Đang chạy", "done": "Done", "failed": "Lỗi", "blocked": "Bị chặn"
                }.get(v["status"], v["status"])
                step_txt = self.app.runner.video_steps.get(v["id"], "")
                st_col = GREEN if st_txt in ("Done", "Đang chạy") else (RED if st_txt in ("Lỗi", "Bị chặn") else CYAN)
                tk.Button(vr, text="x", command=lambda vid=v["id"]: self._remove_video(vid),
                          bg=PANEL, fg=RED, relief="flat", bd=0, font=FONT_S, cursor="hand2").pack(side="right", padx=(4, 0))
                if step_txt:
                    tk.Label(vr, text=step_txt, bg="#251842", fg=CYAN, font=("Segoe UI", 7, "bold"),
                             highlightthickness=1, highlightbackground=VIOLET, padx=4, pady=0).pack(side="right", padx=(3, 0))
                tk.Label(vr, text=st_txt, bg="#102b22" if st_col == GREEN else PANEL, fg=st_col,
                         font=("Segoe UI", 7, "bold"),
                         highlightthickness=1 if st_col == GREEN else 0, highlightbackground=GREEN,
                         padx=4, pady=0).pack(side="right")

            st_color = GREEN if live_st.startswith("Done") else MUTED
            label(card, f"Trạng thái: {live_st}", st_color, FONT_S, bg=CARD).pack(anchor="e", pady=(3, 0))

    def _focus_account(self, acc_id: int):
        t = self.tiles.get(acc_id)
        if t and t.get("hwnd") and winembed.is_window(t["hwnd"]):
            winembed.release(t["hwnd"])
            t["hwnd"] = 0
            return
        self.app.runner.start("open", [acc_id])

    def _poll(self):
        if not self.winfo_exists():
            return
        self._refresh_queue_cards()
        live = self.app.runner.live_snapshot()
        for n, (aid, info) in enumerate(live.items(), 1):
            if aid not in self.tiles:
                box = tk.Frame(self.grid_area, bg="#07080d", highlightthickness=1, highlightbackground=CORAL)
                hdr = tk.Frame(box, bg=CARD, height=28)
                hdr.pack(fill="x")
                hdr.pack_propagate(False)
                lbl_l = label(hdr, "", CORAL, FONT_S, bg=CARD)
                lbl_l.pack(side="left", padx=8)
                lbl_m = label(hdr, "", FG, FONT_S, bg=CARD)
                lbl_m.pack(side="left", padx=4)
                lbl_r = label(hdr, "", CYAN, FONT_S, bg=CARD)
                lbl_r.pack(side="right", padx=8)
                inner = tk.Frame(box, bg="#07080d")
                inner.pack(fill="both", expand=True)
                inner.bind("<Configure>", lambda _e, a=aid: self._fit(a))
                self.tiles[aid] = {"frame": box, "lbl_l": lbl_l, "lbl_m": lbl_m, "lbl_r": lbl_r,
                                   "inner": inner, "hwnd": 0}
                self._layout()
            t = self.tiles[aid]
            uname = info.get("username") or info.get("name", "")
            st = info.get("status", "Uploading")
            t["lbl_l"].config(text=f"🎵 [Tab {n}] - @{uname}")
            t["lbl_m"].config(text=f"🎬 {info.get('video', '')[:34]}" if info.get("video") else "")
            t["lbl_r"].config(text=f"{'✅ ' if st.startswith('Done') else '🔄 '}{st}",
                              fg=GREEN if st.startswith("Done") else BLUE)
            if self.embed_var.get() and not t["hwnd"]:
                hwnd = info.get("hwnd") or 0
                if not (hwnd and winembed.is_window(hwnd)) and info.get("pid"):
                    hwnd = winembed.find_window(info["pid"])
                if hwnd:
                    self.update_idletasks()
                    if winembed.embed(hwnd, t["inner"].winfo_id(), t["inner"].winfo_width(), t["inner"].winfo_height()):
                        t["hwnd"] = hwnd

        for aid in [a for a in self.tiles if a not in live]:
            t = self.tiles.pop(aid)
            if t["hwnd"] and winembed.is_window(t["hwnd"]):
                winembed.release(t["hwnd"])
            t["frame"].destroy()
            self._layout()

        if self.tiles:
            self.empty.place_forget()
        else:
            self.empty.place(relx=0.5, rely=0.5, anchor="center")
        self.after(900, self._poll)

    def _layout(self):
        n = len(self.tiles)
        if not n:
            return
        cols = 1 if n == 1 else (2 if n <= 4 else 3)
        rows = (n + cols - 1) // cols
        for i, t in enumerate(self.tiles.values()):
            t["frame"].place(relx=(i % cols) / cols, rely=(i // cols) / rows, relwidth=1 / cols, relheight=1 / rows)

    def _fit(self, aid):
        t = self.tiles.get(aid)
        if t and t["hwnd"]:
            winembed.resize(t["hwnd"], t["inner"].winfo_width(), t["inner"].winfo_height())

    def close(self):
        self._save()
        for t in self.tiles.values():
            if t["hwnd"] and winembed.is_window(t["hwnd"]):
                winembed.release(t["hwnd"])
        self.destroy()
