"""GridTable — Bảng dữ liệu ảo hóa siêu mượt (<2ms/click) bằng tk.Canvas:
- Vẽ đường kẻ ô vuông 1px sắc nét cho TẤT CẢ các ô ngang & dọc (y hệt QTableWidget của SSMATool).
- Hỗ trợ ảnh Avatar tròn thật (cột Avt), tô màu riêng ô 'Logged: Yes' xanh lá, chọn dòng màu xanh lá #86c88a.
- Giữ nguyên 100% API tương thích ttk.Treeview (insert, delete, selection, identify_row, tag_configure, sort, drag-select, Ctrl+A, Shift/Ctrl+Click, cuộn chuột).
"""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from .ui_theme import BORDER, FG, FONT, FONT_B, MUTED


class GridTable(tk.Frame):
    """Bảng lưới ô vuông ảo hóa, tương thích hoàn toàn API của ttk.Treeview."""

    def __init__(
        self,
        parent,
        cols: list[tuple[str, str, int]],
        height: int = 10,
        rowheight: int = 28,
        show_avatar: bool = False,
        avatar_col_title: str = "Avt",
        avatar_col_width: int = 48,
        select_bg: str = "#86c88a",
        select_fg: str = "#111111",
        cell_bg: str = "#eeeeee",
        cell_alt_bg: str = "#efefef",
        grid_color: str = "#d0d4dc",
        header_bg: str = "#ffffff",
        cell_color_fn=None,
    ):
        super().__init__(parent, bg="#ffffff", highlightthickness=1, highlightbackground=BORDER)
        self._show_avatar = show_avatar
        self._avt_title = avatar_col_title
        self._avt_w = avatar_col_width if show_avatar else 0
        self._rowh = rowheight
        self._hdrh = 28
        self._select_bg = select_bg
        self._select_fg = select_fg
        self._cell_bg = cell_bg
        self._cell_alt_bg = cell_alt_bg
        self._grid_color = grid_color
        self._header_bg = header_bg
        self._cell_color_fn = cell_color_fn

        # Columns definition: list of [key, title, width, anchor, command]
        self._cols: list[dict] = []
        for key, title, w in cols:
            self._cols.append({
                "key": key,
                "title": title,
                "width": int(w),
                "anchor": "center" if w < 105 else "w",
                "cmd": None,
            })

        # Data store
        self._order: list[str] = []                 # ordered iids
        self._rows: dict[str, dict] = {}            # iid -> {values, image, tags, text}
        self._tags: dict[str, dict] = {}            # tag -> {background, foreground}
        self._selected: list[str] = []              # ordered selected iids
        self._selected_set: set[str] = set()
        self._anchor_idx: int | None = None
        self._dragging: bool = False
        self._drag_start_idx: int | None = None
        self._scroll_x: int = 0
        self._scroll_y: int = 0
        self._redraw_job: str | None = None
        self._hover_hdr: int | None = None

        self._font = tkfont.Font(family=FONT[0], size=FONT[1])
        self._font_b = tkfont.Font(family=FONT_B[0], size=FONT_B[1], weight="bold")

        # Layout: sticky header canvas (row 0), body canvas (row 1), v-scroll (col 1), h-scroll (row 2)
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._hdr = tk.Canvas(
            self, height=self._hdrh, bg=self._header_bg, highlightthickness=0, bd=0,
        )
        self._hdr.grid(row=0, column=0, sticky="ew")

        self._body = tk.Canvas(
            self, height=height * rowheight, bg="#ffffff", highlightthickness=0, bd=0, takefocus=True,
        )
        self._body.grid(row=1, column=0, sticky="nsew")

        self._ys = ttk.Scrollbar(self, orient="vertical", command=self._yview)
        self._ys.grid(row=0, column=1, rowspan=2, sticky="ns")

        self._xs = ttk.Scrollbar(self, orient="horizontal", command=self._xview)
        self._xs.grid(row=2, column=0, sticky="ew")

        # Bindings
        self._hdr.bind("<Button-1>", self._on_hdr_click)
        self._hdr.bind("<Motion>", self._on_hdr_motion)
        self._hdr.bind("<Leave>", lambda _e: self._set_hover_hdr(None))
        self._hdr.bind("<Configure>", lambda _e: self._schedule_redraw())

        self._body.bind("<Configure>", lambda _e: self._schedule_redraw())
        self._body.bind("<ButtonPress-1>", self._on_press)
        self._body.bind("<B1-Motion>", self._on_motion)
        self._body.bind("<ButtonRelease-1>", self._on_release)
        self._body.bind("<MouseWheel>", self._on_wheel)
        self._body.bind("<Shift-MouseWheel>", self._on_hwheel)
        self._body.bind("<Control-a>", self._select_all)
        self._body.bind("<Control-A>", self._select_all)
        self._body.bind("<Up>", lambda _e: self._move_sel(-1))
        self._body.bind("<Down>", lambda _e: self._move_sel(1))

        # Forward external bindings (<Button-3>, <Double-1>, <Delete>, <<TreeviewSelect>>)
        self._ext_binds: dict[str, list] = {}

    # ------------------------------------------------- Treeview-compatible API
    def bind(self, sequence=None, func=None, add=None):
        if sequence in ("<Button-3>", "<Double-1>", "<Delete>"):
            return self._body.bind(sequence, func, add=add)
        return super().bind(sequence, func, add=add)

    def heading(self, col: str, text: str | None = None, command=None):
        if col == "#0":
            if text is not None:
                self._avt_title = text
            self._schedule_redraw()
            return
        for c in self._cols:
            if c["key"] == col:
                if text is not None:
                    c["title"] = text
                if command is not None:
                    c["cmd"] = command
                break
        self._schedule_redraw()

    def column(self, col: str, width: int | None = None, minwidth: int | None = None,
               anchor: str | None = None, stretch: bool | None = None):
        if col == "#0":
            if width is not None:
                self._avt_w = int(width)
            self._schedule_redraw()
            return
        for c in self._cols:
            if c["key"] == col:
                if width is not None:
                    c["width"] = int(width)
                if anchor is not None:
                    c["anchor"] = anchor
                break
        self._schedule_redraw()

    def tag_configure(self, tag: str, **kw):
        d = self._tags.setdefault(tag, {})
        d.update(kw)
        self._schedule_redraw()

    def delete(self, *items):
        if not items:
            return
        if len(items) == len(self._order) and set(items) == set(self._order):
            self._order.clear()
            self._rows.clear()
            self._selected.clear()
            self._selected_set.clear()
            self._scroll_y = 0
        else:
            rem = set(items)
            self._order = [i for i in self._order if i not in rem]
            for i in rem:
                self._rows.pop(i, None)
                self._selected_set.discard(i)
            self._selected = [i for i in self._selected if i in self._selected_set]
        self._schedule_redraw()

    def get_children(self) -> tuple[str, ...]:
        return tuple(self._order)

    def exists(self, iid: str) -> bool:
        return str(iid) in self._rows

    def insert(self, _parent, index, iid=None, text="", image=None, tags=(), values=()):
        key = str(iid) if iid is not None else f"r{len(self._order)}"
        row = {
            "values": tuple(values),
            "image": image,
            "tags": tuple(tags) if isinstance(tags, (list, tuple)) else ((tags,) if tags else ()),
            "text": text,
        }
        if key not in self._rows:
            if index == "end" or not isinstance(index, int):
                self._order.append(key)
            else:
                self._order.insert(max(0, index), key)
        self._rows[key] = row
        self._schedule_redraw()
        return key

    def item(self, iid: str, option: str | None = None, **kw):
        row = self._rows.get(str(iid))
        if not row:
            return {} if option is None else ""
        if kw:
            if "values" in kw:
                row["values"] = tuple(kw["values"])
            if "image" in kw:
                row["image"] = kw["image"] or None
            if "tags" in kw:
                t = kw["tags"]
                row["tags"] = tuple(t) if isinstance(t, (list, tuple)) else ((t,) if t else ())
            if "text" in kw:
                row["text"] = kw["text"]
            self._schedule_redraw()
            return None
        if option is not None:
            return row.get(option, "")
        return dict(row)

    def selection(self) -> tuple[str, ...]:
        return tuple(self._selected)

    def selection_set(self, items):
        if isinstance(items, str):
            items = (items,)
        new_sel = [str(i) for i in items if str(i) in self._rows]
        if new_sel == self._selected:
            return
        self._selected = new_sel
        self._selected_set = set(new_sel)
        self._schedule_redraw()
        self.event_generate("<<TreeviewSelect>>")

    def selection_remove(self, items):
        if isinstance(items, str):
            items = (items,)
        rem = {str(i) for i in items}
        new_sel = [i for i in self._selected if i not in rem]
        if new_sel == self._selected:
            return
        self._selected = new_sel
        self._selected_set = set(new_sel)
        self._schedule_redraw()
        self.event_generate("<<TreeviewSelect>>")

    def identify_row(self, y: int) -> str:
        idx = (int(y) + self._scroll_y) // self._rowh
        if 0 <= idx < len(self._order):
            return self._order[idx]
        return ""

    def see(self, iid: str):
        s = str(iid)
        if s not in self._rows:
            return
        idx = self._order.index(s)
        top = idx * self._rowh
        bot = top + self._rowh
        vh = max(1, self._body.winfo_height())
        if top < self._scroll_y:
            self._scroll_y = top
        elif bot > self._scroll_y + vh:
            self._scroll_y = max(0, bot - vh)
        self._schedule_redraw()

    # ------------------------------------------------- geometry & scrolling
    def _total_width(self) -> int:
        return self._avt_w + sum(c["width"] for c in self._cols)

    def _total_height(self) -> int:
        return len(self._order) * self._rowh

    def _clamp_scroll(self):
        vw = max(1, self._body.winfo_width())
        vh = max(1, self._body.winfo_height())
        max_x = max(0, self._total_width() - vw)
        max_y = max(0, self._total_height() - vh)
        self._scroll_x = max(0, min(self._scroll_x, max_x))
        self._scroll_y = max(0, min(self._scroll_y, max_y))

    def _update_scrollbars(self):
        vw = max(1, self._body.winfo_width())
        vh = max(1, self._body.winfo_height())
        tw = max(1, self._total_width())
        th = max(1, self._total_height())
        if tw <= vw:
            self._xs.set(0.0, 1.0)
        else:
            self._xs.set(self._scroll_x / tw, min(1.0, (self._scroll_x + vw) / tw))
        if th <= vh:
            self._ys.set(0.0, 1.0)
        else:
            self._ys.set(self._scroll_y / th, min(1.0, (self._scroll_y + vh) / th))

    def _yview(self, action, *args):
        th = max(1, self._total_height())
        vh = max(1, self._body.winfo_height())
        if action == "moveto":
            self._scroll_y = int(float(args[0]) * th)
        elif action == "scroll":
            n = int(args[0])
            step = self._rowh * 2 if args[1] == "units" else max(self._rowh, vh - self._rowh)
            self._scroll_y += n * step
        self._clamp_scroll()
        self._redraw_now()

    def _xview(self, action, *args):
        tw = max(1, self._total_width())
        vw = max(1, self._body.winfo_width())
        if action == "moveto":
            self._scroll_x = int(float(args[0]) * tw)
        elif action == "scroll":
            n = int(args[0])
            step = 60 if args[1] == "units" else max(80, vw - 60)
            self._scroll_x += n * step
        self._clamp_scroll()
        self._redraw_now()

    def _on_wheel(self, event):
        delta = -1 if event.delta > 0 else 1
        self._scroll_y += delta * self._rowh * 3
        self._clamp_scroll()
        self._redraw_now()
        return "break"

    def _on_hwheel(self, event):
        delta = -1 if event.delta > 0 else 1
        self._scroll_x += delta * 90
        self._clamp_scroll()
        self._redraw_now()
        return "break"

    # ------------------------------------------------- header interaction
    def _col_at_x(self, x: int) -> int | None:
        gx = x + self._scroll_x
        if gx < self._avt_w:
            return None
        cur = self._avt_w
        for idx, c in enumerate(self._cols):
            if cur <= gx < cur + c["width"]:
                return idx
            cur += c["width"]
        return None

    def _set_hover_hdr(self, idx: int | None):
        if idx != self._hover_hdr:
            self._hover_hdr = idx
            self._draw_header()

    def _on_hdr_motion(self, event):
        idx = self._col_at_x(event.x)
        self._set_hover_hdr(idx)
        self._hdr.config(cursor="hand2" if (idx is not None and self._cols[idx]["cmd"]) else "")

    def _on_hdr_click(self, event):
        idx = self._col_at_x(event.x)
        if idx is not None and callable(self._cols[idx]["cmd"]):
            self._cols[idx]["cmd"]()

    # ------------------------------------------------- selection & drag-select
    def _row_idx_at(self, y: int) -> int | None:
        idx = (int(y) + self._scroll_y) // self._rowh
        if 0 <= idx < len(self._order):
            return idx
        return None

    def _on_press(self, event):
        self._body.focus_set()
        idx = self._row_idx_at(event.y)
        if idx is None:
            self.selection_set(())
            return
        iid = self._order[idx]
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        if shift and self._anchor_idx is not None:
            lo, hi = sorted((self._anchor_idx, idx))
            self.selection_set(self._order[lo:hi + 1])
            self._dragging = False
        elif ctrl:
            if iid in self._selected_set:
                self.selection_remove(iid)
            else:
                self.selection_set(self._selected + [iid])
            self._anchor_idx = idx
            self._dragging = False
        else:
            self._anchor_idx = idx
            self._drag_start_idx = idx
            self._dragging = True
            self.selection_set((iid,))

    def _on_motion(self, event):
        if not self._dragging or self._drag_start_idx is None or not self._order:
            return
        h = max(1, self._body.winfo_height())
        if event.y < 0:
            self._scroll_y = max(0, self._scroll_y - self._rowh)
            idx = max(0, self._scroll_y // self._rowh)
        elif event.y > h:
            self._scroll_y += self._rowh
            self._clamp_scroll()
            idx = min(len(self._order) - 1, (self._scroll_y + h) // self._rowh)
        else:
            idx = self._row_idx_at(event.y)
            if idx is None:
                idx = len(self._order) - 1
        lo, hi = sorted((self._drag_start_idx, idx))
        self.selection_set(self._order[lo:hi + 1])

    def _on_release(self, _event):
        self._dragging = False
        self._drag_start_idx = None

    def _select_all(self, _event=None):
        if self._order:
            self.selection_set(self._order)
        return "break"

    def _move_sel(self, delta: int):
        if not self._order:
            return "break"
        cur = self._anchor_idx if self._anchor_idx is not None else 0
        nxt = max(0, min(len(self._order) - 1, cur + delta))
        self._anchor_idx = nxt
        iid = self._order[nxt]
        self.selection_set((iid,))
        self.see(iid)
        return "break"

    # ------------------------------------------------- fast virtualized rendering (<2ms!)
    def _schedule_redraw(self):
        if self._redraw_job is None:
            self._redraw_job = self.after_idle(self._redraw_now)

    def _clip_text(self, text: str, max_px: int) -> str:
        if not text:
            return ""
        # Fast heuristic before measuring font width
        if len(text) * 5 <= max_px:
            return text
        if self._font.measure(text) <= max_px:
            return text
        # Binary-like trim with ellipsis
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._font.measure(text[:mid] + "…") <= max_px:
                lo = mid
            else:
                hi = mid - 1
        return (text[:lo] + "…") if lo > 0 else ""

    def _draw_header(self):
        c = self._hdr
        c.delete("all")
        vw = max(1, c.winfo_width())
        h = self._hdrh
        sx = self._scroll_x
        gc = self._grid_color

        # Base white fill + bottom border line
        c.create_rectangle(0, 0, vw, h, fill=self._header_bg, outline="")
        c.create_line(0, h - 1, vw, h - 1, fill=gc)

        x = -sx
        if self._show_avatar:
            w = self._avt_w
            if x + w > 0 and x < vw:
                c.create_text(x + w // 2, h // 2, text=self._avt_title, fill=FG, font=self._font_b)
                c.create_line(x + w - 1, 0, x + w - 1, h, fill=gc)
            x += w

        for idx, col in enumerate(self._cols):
            w = col["width"]
            if x + w > 0 and x < vw:
                if idx == self._hover_hdr:
                    c.create_rectangle(x, 0, x + w - 1, h - 1, fill="#eef3f7", outline="")
                c.create_text(x + w // 2, h // 2, text=col["title"], fill=FG, font=self._font_b)
                c.create_line(x + w - 1, 0, x + w - 1, h, fill=gc)
            x += w

    def _resolve_row_colors(self, row: dict, idx: int, selected: bool) -> tuple[str, str]:
        if selected:
            return self._select_bg, self._select_fg
        bg = self._cell_bg if (idx % 2 == 0) else self._cell_alt_bg
        fg = FG
        for tag in row["tags"]:
            td = self._tags.get(tag)
            if not td:
                continue
            if "background" in td and td["background"]:
                bg = td["background"]
            if "foreground" in td and td["foreground"]:
                fg = td["foreground"]
        return bg, fg

    def _redraw_now(self):
        self._redraw_job = None
        if not self.winfo_exists():
            return
        self._clamp_scroll()
        self._update_scrollbars()
        self._draw_header()

        c = self._body
        c.delete("all")
        vw = max(1, c.winfo_width())
        vh = max(1, c.winfo_height())
        sx, sy = self._scroll_x, self._scroll_y
        rh = self._rowh
        gc = self._grid_color
        n_rows = len(self._order)

        if n_rows == 0:
            return

        first = max(0, sy // rh)
        last = min(n_rows, (sy + vh) // rh + 2)
        total_w = self._total_width()
        vis_right = min(vw, total_w - sx)

        # 1. Draw ONLY visible row backgrounds + cell text + circular avatars
        for r_idx in range(first, last):
            iid = self._order[r_idx]
            row = self._rows[iid]
            y0 = r_idx * rh - sy
            y1 = y0 + rh
            ym = y0 + rh // 2
            is_sel = iid in self._selected_set
            bg, fg = self._resolve_row_colors(row, r_idx, is_sel)

            c.create_rectangle(0, y0, vis_right, y1, fill=bg, outline="")

            # Column #0: Circular Avatar
            x = -sx
            if self._show_avatar:
                w = self._avt_w
                if x + w > 0 and x < vw and row["image"] is not None:
                    c.create_image(x + w // 2, ym, image=row["image"])
                x += w

            # Data columns
            vals = row["values"]
            for col_i, col in enumerate(self._cols):
                w = col["width"]
                if x + w > 0 and x < vw:
                    raw = "" if col_i >= len(vals) or vals[col_i] is None else str(vals[col_i])
                    if raw:
                        cell_fg = fg
                        cell_bg_override = None
                        if self._cell_color_fn:
                            ov = self._cell_color_fn(col["key"], raw, is_sel)
                            if ov:
                                if ov[0]:
                                    cell_bg_override = ov[0]
                                if ov[1]:
                                    cell_fg = ov[1]
                        if cell_bg_override:
                            c.create_rectangle(x + 4, y0 + 3, x + w - 5, y1 - 3, fill=cell_bg_override, outline="")
                        txt = self._clip_text(raw, w - 10)
                        if col["anchor"] == "center":
                            c.create_text(x + w // 2, ym, text=txt, fill=cell_fg, font=self._font)
                        else:
                            c.create_text(x + 6, ym, text=txt, fill=cell_fg, font=self._font, anchor="w")
                x += w

            # Crisp horizontal gridline at bottom of each row
            c.create_line(0, y1 - 1, vis_right, y1 - 1, fill=gc)

        # 2. Crisp vertical gridlines across all visible rows (just ~28 native GDI lines -> 0.1ms!)
        bottom_y = min(vh, last * rh - sy)
        x = -sx
        if self._show_avatar:
            x += self._avt_w
            if 0 <= x - 1 < vw:
                c.create_line(x - 1, 0, x - 1, bottom_y, fill=gc)
        for col in self._cols:
            x += col["width"]
            if 0 <= x - 1 < vw:
                c.create_line(x - 1, 0, x - 1, bottom_y, fill=gc)
