"""Các hộp thoại tính năng nâng cao K2D TOOL v2.0:
- BatchVideoEditDlg: Edit / Render Video hàng loạt bằng FFmpeg + GPU
- MultiDownloadDlg: Tải Video Đa Nguồn (TikTok / YouTube / Douyin / FB / IG) bằng yt-dlp
- ProxyStoreDlg: Kho Proxy & Check Live đa luồng + Gán nhanh vào tài khoản/GPM
- BulkEditProfileDlg: Đổi Tên hiển thị / Bio / Avatar hàng loạt
- BulkPrivacyDlg: Đổi chế độ Riêng tư Tài khoản & Ẩn/Công khai Video hàng loạt
"""
from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import config
from .proxy_store import ProxyCheckResult, check_proxies_batch
from .ui_theme import (
    BG, BLUE, BORDER, CORAL, CYAN, FG, FONT, FONT_B, FONT_S, GREEN,
    INPUT, MUTED, ORANGE, PANEL, RED, VIOLET, YELLOW,
    Dlg, check, entry, gbtn, label, make_tree, nbtn,
)
from .video_downloader import download_urls
from .video_render import VideoEditOptions, batch_edit_video, detect_gpu_encoder

FONT_H = ("Segoe UI", 11, "bold")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


# =====================================================================
# 1. BỘ EDIT / RENDER VIDEO HÀNG LOẠT (FFMPEG + GPU)
# =====================================================================
class BatchVideoEditDlg(tk.Toplevel):
    def __init__(self, app, video_ids: list[int]):
        super().__init__(app)
        self.app = app
        self.video_ids = list(video_ids)
        self.stop_ev = threading.Event()
        self.running = False

        self.title(f"✨ Edit / Render Video Hàng Loạt — {len(video_ids)} video")
        self.geometry("760x700")
        self.minsize(700, 620)
        self.configure(bg=BG)
        self.transient(app)

        enc = detect_gpu_encoder()
        hdr = tk.Frame(self, bg=PANEL, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill="x")
        label(hdr, f"✨ BỘ CHỈNH SỬA VIDEO HÀNG LOẠT ({len(video_ids)} video)", CYAN, FONT_H, bg=PANEL).pack(side="left")
        enc_txt = f"⚡ GPU: {enc}" if enc != "libx264" else "🖥 CPU: libx264"
        label(hdr, enc_txt, GREEN if enc != "libx264" else YELLOW, FONT_B, bg=PANEL).pack(side="right")

        body = tk.Frame(self, bg=BG, padx=14, pady=10)
        body.pack(fill="both", expand=True)

        # Grid 2 cột cấu hình
        cols = tk.Frame(body, bg=BG)
        cols.pack(fill="x")
        left = tk.Frame(cols, bg=PANEL, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right = tk.Frame(cols, bg=PANEL, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER)
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))

        # --- Cột trái: Biến đổi hình ảnh & Khung hình
        label(left, "🎞 HÌNH ẢNH & KHUNG HÌNH", CORAL, FONT_B, bg=PANEL).pack(anchor="w", pady=(0, 6))
        self.hflip_v = tk.BooleanVar(value=False)
        check(left, "Lật ngang video (Mirror / Flip)", self.hflip_v, bg=PANEL).pack(anchor="w")

        self.strip_v = tk.BooleanVar(value=True)
        check(left, "Xóa siêu dữ liệu gốc (Strip Metadata)", self.strip_v, bg=PANEL).pack(anchor="w")

        self.s61_v = tk.BooleanVar(value=False)
        check(left, "Tự kéo dài > 61s (Chuẩn Creator Rewards)", self.s61_v, bg=PANEL).pack(anchor="w")

        self.gpu_v = tk.BooleanVar(value=True)
        check(left, "Ưu tiên tăng tốc phần cứng GPU VGA", self.gpu_v, bg=PANEL).pack(anchor="w", pady=(0, 6))

        def _spin_row(parent, lbl_txt, var, frm, to, inc):
            r = tk.Frame(parent, bg=PANEL)
            r.pack(fill="x", pady=2)
            label(r, lbl_txt, FG, FONT_S, bg=PANEL).pack(side="left")
            ttk.Spinbox(r, from_=frm, to=to, increment=inc, textvariable=var, width=8).pack(side="right")

        self.zoom_v = tk.DoubleVar(value=1.00)
        _spin_row(left, "Zoom phóng to (1.00 – 1.30x):", self.zoom_v, 1.00, 1.30, 0.02)

        self.rot_v = tk.DoubleVar(value=0.0)
        _spin_row(left, "Xoay góc nhẹ (-10° đến +10°):", self.rot_v, -10.0, 10.0, 0.5)

        self.speed_v = tk.DoubleVar(value=1.00)
        _spin_row(left, "Tốc độ video (0.80 – 1.40x):", self.speed_v, 0.80, 1.40, 0.05)

        r_vert = tk.Frame(left, bg=PANEL)
        r_vert.pack(fill="x", pady=(6, 2))
        label(r_vert, "Ép khung dọc 9:16:", FG, FONT_S, bg=PANEL).pack(side="left")
        self.vert_v = tk.StringVar(value="Giữ nguyên")
        ttk.Combobox(
            r_vert, textvariable=self.vert_v, state="readonly", width=18,
            values=("Giữ nguyên", "9:16 Nền mờ (Blur)", "9:16 Nền đen (Black)"),
        ).pack(side="right")

        # --- Cột phải: Màu sắc, Logo Watermark & Nhạc nền
        label(right, "🎨 BỘ LỌC MÀU, WATERMARK & NHẠC", CYAN, FONT_B, bg=PANEL).pack(anchor="w", pady=(0, 6))
        self.bright_v = tk.DoubleVar(value=0.00)
        _spin_row(right, "Độ sáng (-0.30 .. +0.30):", self.bright_v, -0.30, 0.30, 0.02)
        self.contrast_v = tk.DoubleVar(value=1.00)
        _spin_row(right, "Tương phản (0.70 .. 1.40):", self.contrast_v, 0.70, 1.40, 0.05)
        self.sat_v = tk.DoubleVar(value=1.00)
        _spin_row(right, "Độ bão hòa màu (0.50 .. 1.60):", self.sat_v, 0.50, 1.60, 0.05)

        # Watermark PNG
        label(right, "Logo / Watermark (PNG):", MUTED, FONT_S, bg=PANEL).pack(anchor="w", pady=(6, 1))
        r_wm = tk.Frame(right, bg=PANEL)
        r_wm.pack(fill="x")
        self.wm_e = entry(r_wm, None, width=22)
        self.wm_e.pack(side="left", fill="x", expand=True)
        nbtn(r_wm, "Chọn ảnh", self._pick_wm, CYAN, padx=6, pady=1, font=FONT_S).pack(side="left", padx=(4, 0))

        r_wmp = tk.Frame(right, bg=PANEL)
        r_wmp.pack(fill="x", pady=(3, 2))
        label(r_wmp, "Vị trí:", FG, FONT_S, bg=PANEL).pack(side="left")
        self.wm_pos_v = tk.StringVar(value="Góc trên phải")
        ttk.Combobox(
            r_wmp, textvariable=self.wm_pos_v, state="readonly", width=13,
            values=("Góc trên trái", "Góc trên phải", "Góc dưới trái", "Góc dưới phải", "Giữa màn hình"),
        ).pack(side="left", padx=4)
        label(r_wmp, "Mờ:", FG, FONT_S, bg=PANEL).pack(side="left")
        self.wm_op_v = tk.DoubleVar(value=0.85)
        ttk.Spinbox(r_wmp, from_=0.1, to=1.0, increment=0.05, textvariable=self.wm_op_v, width=5).pack(side="left", padx=2)

        # Nhạc nền
        label(right, "Nhạc nền (1 file MP3/WAV hoặc cả thư mục random):", MUTED, FONT_S, bg=PANEL).pack(anchor="w", pady=(6, 1))
        r_mus = tk.Frame(right, bg=PANEL)
        r_mus.pack(fill="x")
        self.mus_e = entry(r_mus, None, width=18)
        self.mus_e.pack(side="left", fill="x", expand=True)
        nbtn(r_mus, "File", self._pick_mus_file, VIOLET, padx=5, pady=1, font=FONT_S).pack(side="left", padx=(4, 0))
        nbtn(r_mus, "Thư mục", self._pick_mus_dir, BLUE, padx=5, pady=1, font=FONT_S).pack(side="left", padx=(4, 0))

        r_vol = tk.Frame(right, bg=PANEL)
        r_vol.pack(fill="x", pady=(3, 0))
        label(r_vol, "Âm gốc:", FG, FONT_S, bg=PANEL).pack(side="left")
        self.orig_vol_v = tk.DoubleVar(value=1.0)
        ttk.Spinbox(r_vol, from_=0.0, to=1.5, increment=0.1, textvariable=self.orig_vol_v, width=5).pack(side="left", padx=(3, 10))
        label(r_vol, "Âm nhạc nền:", FG, FONT_S, bg=PANEL).pack(side="left")
        self.mus_vol_v = tk.DoubleVar(value=0.15)
        ttk.Spinbox(r_vol, from_=0.0, to=1.5, increment=0.05, textvariable=self.mus_vol_v, width=5).pack(side="left", padx=3)

        # Thư mục xuất + tự cập nhật bảng video
        out_bar = tk.Frame(body, bg=PANEL, padx=12, pady=8, highlightthickness=1, highlightbackground=BORDER)
        out_bar.pack(fill="x", pady=(10, 6))
        r_out = tk.Frame(out_bar, bg=PANEL)
        r_out.pack(fill="x")
        label(r_out, "Thư mục lưu (để trống = lưu cạnh file gốc):", MUTED, FONT_S, bg=PANEL).pack(side="left")
        self.out_e = entry(r_out, None, width=36)
        self.out_e.pack(side="left", fill="x", expand=True, padx=6)
        nbtn(r_out, "📁 Chọn", self._pick_out, CYAN, padx=6, pady=1, font=FONT_S).pack(side="left")
        self.replace_v = tk.BooleanVar(value=True)
        check(out_bar, "Tự động cập nhật đường dẫn file mới vào Bảng Video sau khi render xong", self.replace_v, bg=PANEL).pack(anchor="w", pady=(4, 0))

        # Thanh tiến độ & Log
        prog_row = tk.Frame(body, bg=BG)
        prog_row.pack(fill="x", pady=(4, 4))
        self.prog = ttk.Progressbar(prog_row, mode="determinate", maximum=max(1, len(video_ids)))
        self.prog.pack(side="left", fill="x", expand=True)
        self.prog_lbl = label(prog_row, f"0 / {len(video_ids)}", CYAN, FONT_B)
        self.prog_lbl.pack(side="left", padx=(8, 0))

        self.log_txt = tk.Text(body, height=9, bg=INPUT, fg=FG, font=("Consolas", 9),
                               relief="flat", highlightthickness=1, highlightbackground=BORDER)
        self.log_txt.pack(fill="both", expand=True, pady=(2, 8))

        # Nút hành động
        bf = tk.Frame(body, bg=BG)
        bf.pack(fill="x")
        self.btn_run = gbtn(bf, f"✨ Bắt đầu Render ({len(video_ids)} video)", self._start, CORAL, VIOLET, width=220, height=32)
        self.btn_run.pack(side="left")
        self.btn_stop = nbtn(bf, "⏹ Dừng", self._stop, RED, padx=12, pady=6)
        self.btn_stop.pack(side="left", padx=8)
        nbtn(bf, "Đóng", self._close, MUTED, padx=12, pady=6).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._close)

    def _pick_wm(self):
        f = filedialog.askopenfilename(title="Chọn ảnh Logo / Watermark", filetypes=[("Images", "*.png *.jpg *.jpeg *.webp")])
        if f:
            self.wm_e.delete(0, "end")
            self.wm_e.insert(0, f)

    def _pick_mus_file(self):
        f = filedialog.askopenfilename(title="Chọn file nhạc nền", filetypes=[("Audio", "*.mp3 *.wav *.m4a *.aac *.ogg")])
        if f:
            self.mus_e.delete(0, "end")
            self.mus_e.insert(0, f)

    def _pick_mus_dir(self):
        d = filedialog.askdirectory(title="Chọn thư mục chứa nhạc nền (random)")
        if d:
            self.mus_e.delete(0, "end")
            self.mus_e.insert(0, d)

    def _pick_out(self):
        d = filedialog.askdirectory(title="Chọn thư mục lưu video sau khi edit")
        if d:
            self.out_e.delete(0, "end")
            self.out_e.insert(0, d)

    def _log(self, msg: str):
        def _w():
            if self.winfo_exists():
                self.log_txt.insert("end", msg + "\n")
                self.log_txt.see("end")
        self.after(0, _w)

    def _build_opts(self) -> VideoEditOptions:
        vmap = {"Giữ nguyên": "none", "9:16 Nền mờ (Blur)": "blur", "9:16 Nền đen (Black)": "black"}
        pmap = {
            "Góc trên trái": "top_left", "Góc trên phải": "top_right",
            "Góc dưới trái": "bottom_left", "Góc dưới phải": "bottom_right", "Giữa màn hình": "center",
        }
        return VideoEditOptions(
            hflip=self.hflip_v.get(),
            rotate_deg=float(self.rot_v.get()),
            zoom=float(self.zoom_v.get()),
            speed=float(self.speed_v.get()),
            force_vertical=vmap.get(self.vert_v.get(), "none"),
            brightness=float(self.bright_v.get()),
            contrast=float(self.contrast_v.get()),
            saturation=float(self.sat_v.get()),
            watermark_path=self.wm_e.get().strip(),
            watermark_pos=pmap.get(self.wm_pos_v.get(), "top_right"),
            watermark_opacity=float(self.wm_op_v.get()),
            music_path=self.mus_e.get().strip(),
            orig_volume=float(self.orig_vol_v.get()),
            music_volume=float(self.mus_vol_v.get()),
            strip_metadata=self.strip_v.get(),
            ensure_61s=self.s61_v.get(),
            use_gpu=self.gpu_v.get(),
        )

    def _ui_call(self, fn):
        try:
            if self.winfo_exists():
                self.after(0, lambda: self.winfo_exists() and fn())
        except tk.TclError:
            pass

    def _start(self):
        if self.running:
            return
        self.running = True
        self.stop_ev.clear()
        opts = self._build_opts()
        out_dir = self.out_e.get().strip() or None
        replace_in_db = self.replace_v.get()
        self.log_txt.delete("1.0", "end")
        self._log(f"▶ Bắt đầu edit {len(self.video_ids)} video...")

        def _worker():
            ok_n, fail_n = 0, 0
            for idx, vid in enumerate(self.video_ids, 1):
                if self.stop_ev.is_set():
                    self._log("■ Đã dừng render.")
                    break
                r = self.app.db.q("SELECT path FROM videos WHERE id=?", (vid,))
                if not r:
                    continue
                out_p, _, err = batch_edit_video(r[0]["path"], opts, output_dir=out_dir, log=self._log)
                if out_p:
                    ok_n += 1
                    if replace_in_db:
                        self.app.db.update_video(vid, path=str(out_p))
                        self.app._dur_cache.pop(str(out_p), None)
                else:
                    fail_n += 1
                    self._log(f"  ✗ Video #{vid} lỗi: {err}")
                self._ui_call(lambda i=idx: (
                    self.prog.configure(value=i),
                    self.prog_lbl.configure(text=f"{i} / {len(self.video_ids)}"),
                ))
            self.running = False
            self._log(f"🏁 Hoàn tất: Thành công {ok_n} · Lỗi {fail_n}")
            try:
                if self.app.winfo_exists():
                    self.app.after(0, self.app.refresh_videos)
                    self.app.after(0, lambda: self.app.log(f"✨ Đã Edit/Render xong {ok_n}/{len(self.video_ids)} video"))
            except tk.TclError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _stop(self):
        self.stop_ev.set()

    def _close(self):
        self.stop_ev.set()
        self.destroy()


# =====================================================================
# 2. TẢI VIDEO ĐA NGUỒN (YT-DLP: TIKTOK / YOUTUBE / DOUYIN / FB / IG)
# =====================================================================
class MultiDownloadDlg(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.stop_ev = threading.Event()
        self.running = False

        self.title("📥 Tải Video Đa Nguồn (TikTok / YouTube / Douyin / FB / IG)")
        self.geometry("760x620")
        self.minsize(680, 540)
        self.configure(bg=BG)
        self.transient(app)

        hdr = tk.Frame(self, bg=PANEL, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill="x")
        label(hdr, "📥 TẢI VIDEO KHÔNG LOGO ĐA NGUỒN (YT-DLP)", CYAN, FONT_H, bg=PANEL).pack(side="left")
        label(hdr, "TikTok · YouTube · Douyin · Facebook · Instagram", MUTED, FONT_S, bg=PANEL).pack(side="right")

        body = tk.Frame(self, bg=BG, padx=14, pady=10)
        body.pack(fill="both", expand=True)

        label(body, "Dán danh sách link Video hoặc link Kênh/Playlist (mỗi dòng 1 link):", FG, FONT_B).pack(anchor="w")
        self.urls_txt = tk.Text(body, height=7, bg=INPUT, fg=FG, insertbackground=CYAN, font=("Consolas", 9),
                                relief="flat", highlightthickness=1, highlightbackground=BORDER)
        self.urls_txt.pack(fill="x", pady=(4, 8))

        cfg_box = tk.Frame(body, bg=PANEL, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER)
        cfg_box.pack(fill="x", pady=(0, 8))

        r1 = tk.Frame(cfg_box, bg=PANEL)
        r1.pack(fill="x", pady=2)
        label(r1, "Thư mục lưu:", FG, FONT_S, bg=PANEL).pack(side="left")
        default_dir = str(config.DATA_DIR / "downloads")
        self.dir_v = tk.StringVar(value=default_dir)
        self.dir_e = entry(r1, self.dir_v, width=44)
        self.dir_e.pack(side="left", fill="x", expand=True, padx=6)
        nbtn(r1, "📁 Chọn", self._pick_dir, CYAN, padx=8, pady=1, font=FONT_S).pack(side="left")

        r2 = tk.Frame(cfg_box, bg=PANEL)
        r2.pack(fill="x", pady=(6, 2))
        label(r2, "Tối đa video / link kênh:", FG, FONT_S, bg=PANEL).pack(side="left")
        self.max_v = tk.StringVar(value="15")
        ttk.Spinbox(r2, from_=1, to=200, textvariable=self.max_v, width=6).pack(side="left", padx=(4, 14))

        label(r2, "Gán luôn vào kênh:", FG, FONT_S, bg=PANEL).pack(side="left")
        accs = app.db.accounts("Tất cả")
        self._acc_map: dict[str, int | None] = {"(Chưa gán kênh)": None}
        for a in accs:
            lbl = f"#{a['id']} {a['profile_name'] or a['username']}"
            self._acc_map[lbl] = a["id"]
        self.acc_v = tk.StringVar(value="(Chưa gán kênh)")
        ttk.Combobox(r2, textvariable=self.acc_v, state="readonly", width=26,
                     values=list(self._acc_map.keys())).pack(side="left", padx=4)

        r3 = tk.Frame(cfg_box, bg=PANEL)
        r3.pack(fill="x", pady=(6, 0))
        label(r3, "Proxy (tùy chọn ip:port:user:pass):", FG, FONT_S, bg=PANEL).pack(side="left")
        self.px_e = entry(r3, None, width=30)
        self.px_e.pack(side="left", fill="x", expand=True, padx=6)
        self.ptype_v = tk.StringVar(value="http")
        ttk.Combobox(r3, textvariable=self.ptype_v, state="readonly", width=8, values=("http", "socks5")).pack(side="left")

        label(body, "Tiến trình tải:", MUTED, FONT_S).pack(anchor="w")
        self.log_txt = tk.Text(body, height=10, bg=INPUT, fg=FG, font=("Consolas", 9),
                               relief="flat", highlightthickness=1, highlightbackground=BORDER)
        self.log_txt.pack(fill="both", expand=True, pady=(2, 8))

        bf = tk.Frame(body, bg=BG)
        bf.pack(fill="x")
        gbtn(bf, "📥 Bắt đầu Tải & Nạp Bảng Video", self._start, CORAL, VIOLET, width=230, height=32).pack(side="left")
        nbtn(bf, "⏹ Dừng", self._stop, RED, padx=12, pady=6).pack(side="left", padx=8)
        nbtn(bf, "Đóng", self._close, MUTED, padx=12, pady=6).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._close)

    def _pick_dir(self):
        d = filedialog.askdirectory(title="Chọn thư mục lưu video tải về")
        if d:
            self.dir_e.delete(0, "end")
            self.dir_e.insert(0, d)

    def _log(self, msg: str):
        def _w():
            if self.winfo_exists():
                self.log_txt.insert("end", msg + "\n")
                self.log_txt.see("end")
        self.after(0, _w)

    def _start(self):
        if self.running:
            return
        urls = [ln.strip() for ln in self.urls_txt.get("1.0", "end").splitlines() if ln.strip()]
        if not urls:
            messagebox.showwarning("Thiếu link", "Hãy dán ít nhất 1 link video hoặc link kênh!", parent=self)
            return
        out_dir = self.dir_e.get().strip() or str(config.DATA_DIR / "downloads")
        try:
            max_per = max(1, int(str(self.max_v.get() or "15").strip()))
        except (ValueError, tk.TclError):
            messagebox.showwarning("Sai định dạng", "Số video tối đa/link phải là số nguyên dương!", parent=self)
            return
        acc_id = self._acc_map.get(self.acc_v.get())
        px = self.px_e.get().strip()
        pt = self.ptype_v.get()

        self.running = True
        self.stop_ev.clear()
        self.log_txt.delete("1.0", "end")
        self._log(f"▶ Bắt đầu tải {len(urls)} link vào: {out_dir}")

        def _on_item(it):
            self.app.db.add_video(
                it.path,
                account_id=acc_id,
                caption=it.title,
                source=it.source,
                original_link=it.original_link,
            )
            try:
                if self.app.winfo_exists():
                    self.app.after(0, self.app.refresh_videos)
            except tk.TclError:
                pass

        def _worker():
            items, errs = download_urls(
                urls, out_dir, max_per_url=max_per, proxy=px, ptype=pt,
                stop_event=self.stop_ev, log=self._log, on_item=_on_item,
            )
            self.running = False
            self._log(f"🏁 Hoàn tất: Đã tải & nạp {len(items)} video vào bảng · Lỗi: {len(errs)}")
            try:
                if self.app.winfo_exists():
                    self.app.after(0, self.app.refresh_videos)
                    self.app.after(0, lambda: self.app.log(f"📥 Đã tải đa nguồn {len(items)} video vào bảng"))
            except tk.TclError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _stop(self):
        self.stop_ev.set()

    def _close(self):
        self.stop_ev.set()
        self.destroy()


# =====================================================================
# 3. KHO PROXY & CHECK LIVE ĐA LUỒNG
# =====================================================================
class ProxyStoreDlg(tk.Toplevel):
    COLS = [
        ("id", "ID", 44),
        ("proxy", "Proxy (ip:port:user:pass)", 230),
        ("ptype", "Loại", 62),
        ("status", "Trạng thái", 125),
        ("ping", "Ping", 64),
        ("ip", "IP Ra", 118),
        ("country", "QG", 48),
        ("tz", "Múi giờ (Timezone)", 145),
        ("checked", "Kiểm tra lúc", 96),
    ]

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.stop_ev = threading.Event()
        self.checking = False

        self.title("🗄 Kho Proxy & Check Live Đa Luồng — K2D TOOL")
        self.geometry("1000x640")
        self.minsize(860, 520)
        self.configure(bg=BG)
        self.transient(app)

        hdr = tk.Frame(self, bg=PANEL, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill="x")
        label(hdr, "🗄 KHO PROXY DÙNG CHUNG & CHECK LIVE", CYAN, FONT_H, bg=PANEL).pack(side="left")
        self.stat_lbl = label(hdr, "Tổng: 0 · Live: 0 · Die: 0", GREEN, FONT_B, bg=PANEL)
        self.stat_lbl.pack(side="right")

        # Khung thêm proxy nhanh
        add_box = tk.Frame(self, bg=PANEL, padx=12, pady=8, highlightthickness=1, highlightbackground=BORDER)
        add_box.pack(fill="x", padx=12, pady=(10, 6))
        top_a = tk.Frame(add_box, bg=PANEL)
        top_a.pack(fill="x", pady=(0, 4))
        label(top_a, "Thêm Proxy (mỗi dòng 1 proxy: ip:port hoặc ip:port:user:pass):", FG, FONT_S, bg=PANEL).pack(side="left")
        self.ptype_v = tk.StringVar(value="http")
        ttk.Combobox(top_a, textvariable=self.ptype_v, state="readonly", width=8,
                     values=("http", "socks5", "socks4")).pack(side="right", padx=(6, 0))
        label(top_a, "Loại mặc định:", MUTED, FONT_S, bg=PANEL).pack(side="right")

        inp_row = tk.Frame(add_box, bg=PANEL)
        inp_row.pack(fill="x")
        self.add_txt = tk.Text(inp_row, height=3, bg=INPUT, fg=FG, insertbackground=CYAN, font=("Consolas", 9),
                               relief="flat", highlightthickness=1, highlightbackground=BORDER)
        self.add_txt.pack(side="left", fill="x", expand=True, padx=(0, 8))
        nbtn(inp_row, "+ Thêm vào Kho", self._add_proxies, GREEN, padx=12, pady=12).pack(side="left")

        # Thanh công cụ hành động
        tb = tk.Frame(self, bg=BG, padx=12, pady=4)
        tb.pack(fill="x")
        gbtn(tb, "⚡ Check Live Tất Cả", lambda: self._check(all_rows=True), CORAL, VIOLET, width=160, height=28).pack(side="left")
        nbtn(tb, "🔍 Check Đang Chọn", lambda: self._check(all_rows=False), CYAN, padx=10, pady=4).pack(side="left", padx=6)
        nbtn(tb, "⏹ Dừng", self._stop, ORANGE, padx=8, pady=4).pack(side="left")
        nbtn(tb, "🔗 Gán Proxy Live -> TK đang chọn", self._assign_to_accounts, GREEN, padx=10, pady=4).pack(side="left", padx=(14, 6))
        nbtn(tb, "📋 Copy Live", self._copy_live, BLUE, padx=8, pady=4).pack(side="left")
        nbtn(tb, "🧹 Xóa Die", self._clear_dead, YELLOW, padx=8, pady=4).pack(side="right")
        nbtn(tb, "🗑 Xóa Chọn", self._delete_selected, RED, padx=8, pady=4).pack(side="right", padx=6)

        # Bảng Proxy
        tf = tk.Frame(self, bg=BG, padx=12, pady=4)
        tf.pack(fill="both", expand=True)
        t_frame, self.tree = make_tree(tf, self.COLS, height=16)
        t_frame.pack(fill="both", expand=True)
        self.tree.tag_configure("live", foreground=GREEN)
        self.tree.tag_configure("die", foreground=RED)
        self.tree.tag_configure("idle", foreground=MUTED)

        self.refresh()
        self.protocol("WM_DELETE_WINDOW", self._close)

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        rows = self.app.db.proxies()
        live_n, die_n = 0, 0
        for r in rows:
            st = r["status"] or "Chưa check"
            if st.startswith("Live"):
                tag = "live"
                live_n += 1
            elif st.startswith("Die") or st.startswith("Lỗi"):
                tag = "die"
                die_n += 1
            else:
                tag = "idle"
            ping = f"{r['latency_ms']}ms" if r["latency_ms"] else "—"
            self.tree.insert("", "end", iid=str(r["id"]), tags=(tag,), values=(
                r["id"], r["proxy"], r["ptype"], st, ping,
                r["exit_ip"] or "", r["country"] or "", r["timezone"] or "", r["checked_at"] or "",
            ))
        self.stat_lbl.configure(text=f"Tổng: {len(rows)} · Live: {live_n} · Die: {die_n}")

    def _add_proxies(self):
        lines = [ln.strip() for ln in self.add_txt.get("1.0", "end").splitlines() if ln.strip()]
        if not lines:
            return
        added = self.app.db.add_proxies(lines, ptype=self.ptype_v.get())
        self.add_txt.delete("1.0", "end")
        self.refresh()
        self.app.log(f"🗄 Đã thêm {added} proxy mới vào Kho Proxy")

    def _check(self, all_rows: bool = True):
        if self.checking:
            return
        rows = [dict(r) for r in self.app.db.proxies()]
        if not all_rows:
            sel = {int(i) for i in self.tree.selection()}
            rows = [r for r in rows if r["id"] in sel]
        if not rows:
            messagebox.showinfo("Kho Proxy", "Chưa có proxy nào để kiểm tra.", parent=self)
            return
        self.checking = True
        self.stop_ev.clear()
        self.stat_lbl.configure(text=f"⏳ Đang check {len(rows)} proxy...")

        def _safe_refresh():
            try:
                if self.winfo_exists():
                    self.after(0, lambda: self.winfo_exists() and self.refresh())
            except tk.TclError:
                pass

        def _on_res(res: ProxyCheckResult):
            self.app.db.update_proxy(
                res.proxy_id,
                status=res.status,
                latency_ms=res.latency_ms,
                exit_ip=res.exit_ip,
                country=res.country,
                timezone=res.timezone,
                checked_at=res.checked_at,
            )
            _safe_refresh()

        def _worker():
            check_proxies_batch(rows, workers=12, timeout=8, stop_event=self.stop_ev, on_result=_on_res)
            self.checking = False
            _safe_refresh()

        threading.Thread(target=_worker, daemon=True).start()

    def _assign_to_accounts(self):
        acc_ids = self.app.selected_accounts()
        if not acc_ids:
            messagebox.showwarning("Chưa chọn tài khoản", "Hãy chọn ít nhất 1 tài khoản ở bảng chính trước!", parent=self)
            return
        sel_p = [int(i) for i in self.tree.selection()]
        all_p = self.app.db.proxies()
        if sel_p:
            pool = [r for r in all_p if r["id"] in sel_p]
        else:
            pool = [r for r in all_p if (r["status"] or "").startswith("Live")]
            if not pool:
                pool = all_p
        if not pool:
            messagebox.showwarning("Kho Proxy trống", "Hãy thêm hoặc check live proxy trước!", parent=self)
            return
        synced = 0
        for idx, acc_id in enumerate(acc_ids):
            px_row = pool[idx % len(pool)]
            self.app.db.update_account(acc_id, proxy=px_row["proxy"], ptype=px_row["ptype"] or "http")
            a = self.app.db.account(acc_id)
            if a and not str(a["profile_id"]).startswith("local-"):
                try:
                    self.app._gpm().update_profile(
                        a["profile_id"],
                        raw_proxy=self.app._raw_proxy(px_row["proxy"], px_row["ptype"] or "http"),
                    )
                    synced += 1
                except Exception:
                    pass
        self.app.refresh()
        self.app.log(f"🔗 Đã gán proxy từ Kho cho {len(acc_ids)} tài khoản (đồng bộ GPM: {synced})")
        messagebox.showinfo("Gán Proxy thành công", f"Đã gán proxy cho {len(acc_ids)} tài khoản (đồng bộ GPM: {synced})!", parent=self)

    def _copy_live(self):
        live = [r["proxy"] for r in self.app.db.proxies() if (r["status"] or "").startswith("Live")]
        if not live:
            messagebox.showinfo("Copy Live", "Chưa có proxy nào ở trạng thái Live.", parent=self)
            return
        self.clipboard_clear()
        self.clipboard_append("\n".join(live))
        messagebox.showinfo("Đã Copy", f"Đã copy {len(live)} proxy Live vào clipboard!", parent=self)

    def _clear_dead(self):
        n = self.app.db.clear_dead_proxies()
        self.refresh()
        self.app.log(f"🧹 Đã xóa {n} proxy Die khỏi Kho")

    def _delete_selected(self):
        ids = [int(i) for i in self.tree.selection()]
        if ids:
            self.app.db.delete_proxies(ids)
            self.refresh()

    def _stop(self):
        self.stop_ev.set()

    def _close(self):
        self.stop_ev.set()
        self.destroy()


# =====================================================================
# 4. ĐỔI THÔNG TIN HỒ SƠ HÀNG LOẠT (TÊN HIỂN THỊ / BIO / AVATAR)
# =====================================================================
class BulkEditProfileDlg(Dlg):
    def __init__(self, parent, acc_ids: list[int]):
        self.acc_ids = list(acc_ids)
        super().__init__(parent, f"👤 Đổi Thông Tin Hồ Sơ Hàng Loạt ({len(acc_ids)} kênh)")

    def build(self):
        b = tk.Frame(self, bg=BG, padx=16, pady=12)
        b.pack(fill="both", expand=True)
        label(b, f"Cập nhật Tên hiển thị, Bio và Avatar cho {len(self.acc_ids)} tài khoản đang chọn.", CYAN, FONT_B).pack(anchor="w")
        label(b, "Để trống mục nào sẽ giữ nguyên mục đó trên TikTok.", MUTED, FONT_S).pack(anchor="w", pady=(2, 8))

        label(b, "Tên hiển thị (1 dòng = áp dụng chung; nhiều dòng = chia lần lượt từng kênh):", FG, FONT_S).pack(anchor="w")
        self.nick_txt = tk.Text(b, width=60, height=3, bg=INPUT, fg=FG, insertbackground=CYAN, font=FONT,
                                relief="flat", highlightthickness=1, highlightbackground=BORDER)
        self.nick_txt.pack(fill="x", pady=(2, 8))

        label(b, "Tiểu sử / Bio (tối đa 80 ký tự; ngăn cách nhiều Bio bằng dòng '---'):", FG, FONT_S).pack(anchor="w")
        self.bio_txt = tk.Text(b, width=60, height=4, bg=INPUT, fg=FG, insertbackground=CYAN, font=FONT,
                               relief="flat", highlightthickness=1, highlightbackground=BORDER)
        self.bio_txt.pack(fill="x", pady=(2, 8))

        label(b, "Ảnh đại diện (chọn 1 file ảnh chung HOẶC 1 thư mục ảnh tự chia từng kênh):", FG, FONT_S).pack(anchor="w")
        ra = tk.Frame(b, bg=BG)
        ra.pack(fill="x", pady=(2, 12))
        self.avt_e = entry(ra, None, width=40)
        self.avt_e.pack(side="left", fill="x", expand=True)
        nbtn(ra, "1 Ảnh", self._pick_img, CYAN, padx=8, pady=2, font=FONT_S).pack(side="left", padx=(6, 0))
        nbtn(ra, "Thư mục ảnh", self._pick_dir, VIOLET, padx=8, pady=2, font=FONT_S).pack(side="left", padx=(6, 0))

        bf = tk.Frame(b, bg=BG)
        bf.pack(fill="x")
        gbtn(bf, "▶ Bắt đầu cập nhật", self._ok, CORAL, VIOLET, width=170, height=32).pack(side="left")
        nbtn(bf, "Hủy", self.destroy, MUTED, padx=12, pady=6).pack(side="right")

    def _pick_img(self):
        f = filedialog.askopenfilename(title="Chọn ảnh Avatar", filetypes=[("Images", "*.png *.jpg *.jpeg *.webp")])
        if f:
            self.avt_e.delete(0, "end")
            self.avt_e.insert(0, f)

    def _pick_dir(self):
        d = filedialog.askdirectory(title="Chọn thư mục chứa nhiều ảnh Avatar")
        if d:
            self.avt_e.delete(0, "end")
            self.avt_e.insert(0, d)

    def _ok(self):
        nicks = [ln.strip() for ln in self.nick_txt.get("1.0", "end").splitlines() if ln.strip()]
        raw_bio = self.bio_txt.get("1.0", "end").strip()
        bios = [blk.strip() for blk in raw_bio.split("\n---\n") if blk.strip()] if raw_bio else []
        avt_raw = self.avt_e.get().strip()
        avts: list[str] = []
        if avt_raw:
            p = Path(avt_raw)
            if p.is_file():
                avts = [str(p)]
            elif p.is_dir():
                avts = [str(f) for f in sorted(p.iterdir()) if f.is_file() and f.suffix.lower() in IMAGE_EXTS]

        if not nicks and not bios and not avts:
            messagebox.showwarning("Chưa nhập nội dung", "Hãy nhập ít nhất Tên, Bio hoặc chọn Avatar!", parent=self)
            return

        per_account: dict[int, dict[str, str]] = {}
        for idx, acc_id in enumerate(self.acc_ids):
            per_account[acc_id] = {
                "nickname": nicks[idx % len(nicks)] if nicks else "",
                "bio": bios[idx % len(bios)] if bios else "",
                "avatar": avts[idx % len(avts)] if avts else "",
            }
        self.result = {"per_account": per_account}
        self.destroy()


# =====================================================================
# 5. ĐỔI RIÊNG TƯ TÀI KHOẢN / ẨN VIDEO HÀNG LOẠT NHIỀU KÊNH
# =====================================================================
class BulkPrivacyDlg(Dlg):
    def __init__(self, parent, n_accounts: int):
        self.n_accounts = n_accounts
        super().__init__(parent, f"🔒 Riêng Tư Tài Khoản & Video Hàng Loạt ({n_accounts} kênh)")

    def build(self):
        b = tk.Frame(self, bg=BG, padx=16, pady=12)
        b.pack(fill="both", expand=True)
        label(b, f"Áp dụng hàng loạt cho {self.n_accounts} tài khoản đang chọn:", CYAN, FONT_B).pack(anchor="w", pady=(0, 8))

        self.mode_v = tk.StringVar(value="videos")

        # Chế độ 1: Đổi quyền riêng tư hàng loạt video trên kênh
        box1 = tk.Frame(b, bg=PANEL, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER)
        box1.pack(fill="x", pady=(0, 8))
        tk.Radiobutton(
            box1, text="🎬 Đổi quyền riêng tư VIDEO trên tất cả các kênh đang chọn",
            variable=self.mode_v, value="videos",
            bg=PANEL, fg=FG, selectcolor=INPUT, activebackground=PANEL, activeforeground=CYAN, font=FONT_B,
        ).pack(anchor="w")

        r1 = tk.Frame(box1, bg=PANEL)
        r1.pack(fill="x", pady=(6, 4), padx=(18, 0))
        label(r1, "Chuyển sang:", FG, FONT_S, bg=PANEL).pack(side="left")
        self.vpriv_v = tk.StringVar(value="Chỉ mình tôi (Ẩn video)")
        ttk.Combobox(
            r1, textvariable=self.vpriv_v, state="readonly", width=26,
            values=("Chỉ mình tôi (Ẩn video)", "Mọi người (Công khai)", "Bạn bè (Friends)"),
        ).pack(side="left", padx=8)

        r2 = tk.Frame(box1, bg=PANEL)
        r2.pack(fill="x", pady=2, padx=(18, 0))
        self.only_low_v = tk.BooleanVar(value=False)
        check(r2, "Chỉ áp dụng cho video có lượt View ≤", self.only_low_v, bg=PANEL).pack(side="left")
        self.max_views_v = tk.StringVar(value="500")
        ttk.Spinbox(r2, from_=0, to=10000000, increment=100, textvariable=self.max_views_v, width=10).pack(side="left", padx=6)

        self.only_flag_v = tk.BooleanVar(value=False)
        check(box1, "Chỉ áp dụng cho video bị gắn cờ / vi phạm (VVP)", self.only_flag_v, bg=PANEL).pack(anchor="w", padx=(18, 0))

        # Chế độ 2: Đổi chế độ tài khoản Private / Public
        box2 = tk.Frame(b, bg=PANEL, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER)
        box2.pack(fill="x", pady=(0, 12))
        tk.Radiobutton(
            box2, text="🔐 Bật / Tắt chế độ TÀI KHOẢN RIÊNG TƯ (Private Account)",
            variable=self.mode_v, value="account",
            bg=PANEL, fg=FG, selectcolor=INPUT, activebackground=PANEL, activeforeground=CYAN, font=FONT_B,
        ).pack(anchor="w")

        r3 = tk.Frame(box2, bg=PANEL)
        r3.pack(fill="x", pady=(6, 0), padx=(18, 0))
        label(r3, "Đặt chế độ tài khoản:", FG, FONT_S, bg=PANEL).pack(side="left")
        self.apriv_v = tk.StringVar(value="PRIVATE (Riêng tư)")
        ttk.Combobox(
            r3, textvariable=self.apriv_v, state="readonly", width=24,
            values=("PRIVATE (Riêng tư)", "PUBLIC (Công khai)"),
        ).pack(side="left", padx=8)

        bf = tk.Frame(b, bg=BG)
        bf.pack(fill="x")
        gbtn(bf, "▶ Thực thi hàng loạt", self._ok, CORAL, VIOLET, width=170, height=32).pack(side="left")
        nbtn(bf, "Hủy", self.destroy, MUTED, padx=12, pady=6).pack(side="right")

    def _ok(self):
        if self.mode_v.get() == "account":
            self.result = {
                "task": "bulk_account_privacy",
                "extra": {"private": self.apriv_v.get().startswith("PRIVATE")},
            }
        else:
            max_views = None
            if self.only_low_v.get():
                try:
                    max_views = max(0, int(str(self.max_views_v.get() or "").strip()))
                except (ValueError, tk.TclError):
                    messagebox.showwarning("Sai định dạng", "Số view tối đa phải là số nguyên hợp lệ!", parent=self)
                    return
            pmap = {
                "Chỉ mình tôi (Ẩn video)": "private",
                "Mọi người (Công khai)": "public",
                "Bạn bè (Friends)": "friends",
            }
            self.result = {
                "task": "bulk_video_privacy",
                "extra": {
                    "target_privacy": pmap.get(self.vpriv_v.get(), "private"),
                    "max_views": max_views,
                    "only_flagged": self.only_flag_v.get(),
                },
            }
        self.destroy()
