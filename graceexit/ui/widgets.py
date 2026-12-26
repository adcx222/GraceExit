"""轻量自绘圆角控件库（纯 tkinter Canvas，零依赖，高 DPI 清晰）。"""

from __future__ import annotations

import math

from .theme import TH, blend


def draw_rounded_rect(canvas, x1: float, y1: float, x2: float, y2: float,
                      r: float, fill: str = "", outline: str = "",
                      width: int = 1, tags: str = "") -> None:
    """在 Canvas 上绘制平滑圆角矩形。"""
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1, x2, y1 + r,
        x2, y2 - r,
        x2, y2, x2 - r, y2,
        x1 + r, y2,
        x1, y2, x1, y2 - r,
        x1, y1 + r,
        x1, y1, x1 + r, y1,
    ]
    canvas.create_polygon(
        pts, smooth=True, splinesteps=18,
        fill=fill, outline=outline, width=width if outline else 0, tags=tags,
    )


class RoundedButton:
    """平滑圆角按钮：支持 primary / ghost / danger / subtle 样式、悬停动画和禁用态。"""

    PALETTES = {
        "primary": (TH.accent_btn, TH.accent_btn_hi, "#FFFFFF", TH.accent),
        "ghost": (TH.ghost, TH.ghost_hi, TH.soft, TH.line2),
        "danger": (TH.red_soft, TH.red_hover, TH.red_tx, "#5C2634"),
        "subtle": (TH.card, TH.card2, TH.muted, TH.line),
        "active": (TH.soft_blue, TH.accent_dim, TH.accent_hi, TH.accent),
    }

    def __init__(self, tk, parent, text: str, command=None, kind: str = "ghost",
                 radius: int = 9, padx: int = 14, pady: int = 7,
                 font_size: int = 9, bold: bool | None = None,
                 min_width: int = 0, height: int | None = None) -> None:
        self._tk = tk
        self._text = text
        self._cmd = command
        self._kind = kind
        self._radius = radius
        self._padx = padx
        self._pady = pady
        self._bold = (kind == "primary") if bold is None else bold
        self._font = (TH.fam, font_size, "bold" if self._bold else "normal")
        self._hover = False
        self._disabled = False
        self._min_w = min_width

        bg_parent = parent.cget("bg")
        pal = self.PALETTES.get(kind, self.PALETTES["ghost"])
        self._bg, self._bg_hi, self._fg, self._border = pal

        est_h = height or (font_size * 2 + pady * 2 + 2)
        est_w = max(min_width, self._estimate_width(text, font_size, padx))
        self.canvas = tk.Canvas(
            parent, width=est_w, height=est_h, bg=bg_parent,
            bd=0, highlightthickness=0, cursor="hand2",
        )
        # 兼容外部 pack / grid / configure / invoke
        self.canvas._btn_obj = self
        self.canvas._btn_text = text
        self.canvas._btn_invoke = self.invoke

        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<Enter>", self._on_enter)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind("<Button-1>", self._on_click)
        self._redraw()

    @staticmethod
    def _estimate_width(text: str, font_size: int, padx: int) -> int:
        units = 0.0
        for ch in text:
            units += 1.55 if ord(ch) > 127 else 0.92
        return int(units * font_size + padx * 2 + 6)

    def pack(self, **kw):
        self.canvas.pack(**kw)
        return self

    def grid(self, **kw):
        self.canvas.grid(**kw)
        return self

    def pack_forget(self):
        self.canvas.pack_forget()

    def set_kind(self, kind: str) -> None:
        self._kind = kind
        pal = self.PALETTES.get(kind, self.PALETTES["ghost"])
        self._bg, self._bg_hi, self._fg, self._border = pal
        self._redraw()

    def set_text(self, text: str) -> None:
        self._text = text
        self.canvas._btn_text = text
        self._redraw()

    def set_command(self, cmd) -> None:
        self._cmd = cmd

    def set_disabled(self, disabled: bool) -> None:
        self._disabled = disabled
        self.canvas.configure(cursor="" if disabled else "hand2")
        self._redraw()

    def invoke(self) -> None:
        if not self._disabled and self._cmd is not None:
            self._cmd()

    def _on_enter(self, _e=None) -> None:
        if not self._disabled:
            self._hover = True
            self._redraw()

    def _on_leave(self, _e=None) -> None:
        if self._hover:
            self._hover = False
            self._redraw()

    def _on_click(self, _e=None) -> None:
        self.invoke()

    def _redraw(self) -> None:
        c = self.canvas
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 2 or h <= 2:
            w = int(c["width"])
            h = int(c["height"])
        fill = TH.card if self._disabled else (self._bg_hi if self._hover else self._bg)
        fg = TH.dim if self._disabled else self._fg
        border = TH.line if self._disabled else (self._border if self._hover or self._kind != "primary" else "")
        draw_rounded_rect(c, 1, 1, w - 1, h - 1, self._radius, fill=fill, outline=border, width=1)
        c.create_text(w / 2.0, h / 2.0, text=self._text, fill=fg, font=self._font)


def make_toggle(tk, parent, text: str, var, on_change=None):
    """自绘胶囊开关（32×18 轨道 + 圆滑滑块）。"""
    P = TH
    bg = parent.cget("bg")
    wrap = tk.Frame(parent, bg=bg, cursor="hand2")
    sw = tk.Canvas(wrap, width=32, height=18, bg=bg, bd=0, highlightthickness=0, cursor="hand2")
    sw.pack(side="left")
    lbl = tk.Label(wrap, text=text, bg=bg, fg=P.soft, font=(P.fam, P.fs_aux),
                   cursor="hand2", anchor="w")
    lbl.pack(side="left", padx=(7, 0))

    def redraw(*_a):
        sw.delete("all")
        on = bool(var.get())
        track = P.accent_btn if on else P.ghost_hi
        border = P.accent if on else P.line2
        draw_rounded_rect(sw, 1, 1, 31, 17, 8, fill=track, outline=border, width=1)
        cx = 23 if on else 9
        sw.create_oval(cx - 5, 4, cx + 5, 14, fill="#FFFFFF" if on else P.soft, outline="")

    def toggle(_e=None):
        var.set(not var.get())
        if on_change is not None:
            on_change()
        return "break"

    for w in (wrap, sw, lbl):
        w.bind("<Button-1>", toggle)
    var.trace_add("write", redraw)
    redraw()
    wrap._check_text = text
    wrap._check_var = var
    wrap._check_toggle = toggle
    return wrap


def make_segmented(tk, parent, options, var, on_change=None, font_size: int = 9):
    """精致分段控制器（圆角槽 + 选中高亮药丸）。"""
    P = TH
    wrap = tk.Frame(parent, bg=P.field, highlightbackground=P.line, highlightthickness=1)
    btns = {}

    def pick(v):
        var.set(v)
        if on_change is not None:
            on_change()

    for text, value in options:
        b = tk.Button(
            wrap, text=text, bd=0, relief="flat", cursor="hand2",
            bg=P.field, fg=P.muted, activebackground=P.soft_blue,
            activeforeground=P.accent_hi, highlightthickness=0,
            font=(P.fam, font_size), padx=10, pady=4,
            command=lambda v=value: pick(v),
        )
        b.pack(side="left", padx=2, pady=2)
        b._seg_value = value
        b._seg_var = var
        b._seg_click = lambda v=value: pick(v)
        btns[value] = b

    def paint(*_a):
        cur = var.get()
        for v, b in btns.items():
            on = (v == cur)
            b.configure(
                bg=P.soft_blue if on else P.field,
                fg=P.accent_hi if on else P.muted,
                activebackground=P.accent_dim if on else P.ghost_hi,
                activeforeground=P.accent_hi if on else P.text,
                font=(P.fam, font_size, "bold" if on else "normal"),
            )

    var.trace_add("write", paint)
    paint()
    return wrap, btns


class RingHero:
    """高质感环形进度主视觉：柔光外晕 + 刻度微点 + 渐变主弧 + 高光端点。"""

    def __init__(self, tk, parent, height: int = 210) -> None:
        P = TH
        self.canvas = tk.Canvas(parent, height=height, bg=P.bg, highlightthickness=0, bd=0)
        self._ratio = 0.0
        self._color = P.accent
        self._r = 0.0
        self._cx = 0.0
        self._cy = 0.0

        center = tk.Frame(self.canvas, bg=P.bg)
        self.caption_var = tk.StringVar(value="剩余时间")
        self.caption_lbl = tk.Label(center, textvariable=self.caption_var,
                                    bg=P.bg, fg=P.muted, font=(P.fam, 8))
        self.caption_lbl.pack()
        self.clock_var = tk.StringVar(value="00:00")
        self.clock_lbl = tk.Label(center, textvariable=self.clock_var,
                                  bg=P.bg, fg=P.dim, font=(P.mono, 24, "bold"))
        self.clock_lbl.pack(pady=(1, 1))
        self.sub_var = tk.StringVar(value="选好游戏就能开始")
        self.sub_lbl = tk.Label(center, textvariable=self.sub_var,
                                bg=P.bg, fg=P.muted, font=(P.fam, 8))
        self.sub_lbl.pack()

        self._center_win = self.canvas.create_window(0, 0, window=center)
        self.canvas.bind("<Configure>", self._on_configure)

    def pack(self, **kw):
        self.canvas.pack(**kw)
        return self

    def _on_configure(self, _e=None) -> None:
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        if w <= 2 or h <= 2:
            return
        self._cx, self._cy = w / 2.0, h / 2.0
        self._r = min(w, h) / 2.0 - 16
        self.canvas.coords(self._center_win, self._cx, self._cy)
        self.draw(self._ratio, self._color)

    def draw(self, ratio: float, color: str | None = None) -> None:
        if color is not None:
            self._color = color
        self._ratio = max(0.0, min(1.0, ratio))
        c = self.canvas
        c.delete("ring")
        r = self._r
        if r <= 8:
            return
        P = TH
        cx, cy, ratio = self._cx, self._cy, self._ratio
        col = self._color

        # 12 个细腻表盘微刻度（外环装饰）
        tick_r = r + 10
        for i in range(12):
            ang = math.radians(90 - i * 30)
            tx = cx + tick_r * math.cos(ang)
            ty = cy - tick_r * math.sin(ang)
            dot_col = P.line2 if i % 3 == 0 else P.line
            sz = 1.6 if i % 3 == 0 else 1.1
            c.create_oval(tx - sz, ty - sz, tx + sz, ty + sz, fill=dot_col, outline="", tags="ring")

        # 细腻底轨与内晕环
        bbox = (cx - r, cy - r, cx + r, cy + r)
        c.create_oval(*bbox, outline=P.ghost, width=10, tags="ring")
        c.create_oval(cx - r + 6, cy - r + 6, cx + r - 6, cy + r - 6,
                      outline=P.line, width=1, tags="ring")

        if ratio > 0.002:
            # 双层柔和光晕
            c.create_arc(*bbox, start=90, extent=-359.9 * ratio, style="arc",
                         outline=blend(col, P.bg, 0.82), width=22, tags="ring")
            c.create_arc(*bbox, start=90, extent=-359.9 * ratio, style="arc",
                         outline=blend(col, P.bg, 0.60), width=15, tags="ring")
            # 主进度弧
            c.create_arc(*bbox, start=90, extent=-359.9 * ratio, style="arc",
                         outline=col, width=10, tags="ring")
            # 端点高光珠
            th = math.radians(90 - 360 * ratio)
            kx = cx + r * math.cos(th)
            ky = cy - r * math.sin(th)
            c.create_oval(kx - 6, ky - 6, kx + 6, ky + 6, fill=col, outline="", tags="ring")
            c.create_oval(kx - 2.5, ky - 2.5, kx + 2.5, ky + 2.5,
                          fill="#FFFFFF", outline="", tags="ring")
