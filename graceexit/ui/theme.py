"""Midnight v2 视觉设计令牌与 Win11 DWM 窗口外观工具。"""

from __future__ import annotations

from ..config import IS_WIN


class TH:
    """精炼暗色层次令牌（对比度符合 WCAG AA/AAA，全部基于 4px 视觉栅格）。"""

    # 表面层级：深曜石底 → 柔和卡片 → 悬浮高亮 → 凹陷输入槽
    bg = "#090D16"
    card = "#111827"
    card2 = "#162033"
    field = "#0C1220"
    line = "#1E2B44"
    line2 = "#2C3E60"

    # 文字层级
    text = "#F1F5FF"
    soft = "#CBD5EC"
    muted = "#8B9BBF"
    dim = "#607094"

    # 宝石蓝主强调
    accent = "#5B8CFF"
    accent_hi = "#9DBBFF"
    accent_btn = "#3B6CE8"
    accent_btn_hi = "#4E7DF2"
    accent_dim = "#243D70"
    soft_blue = "#162544"

    # 语义色
    amber = "#F5B74F"
    amber_tx = "#FFD992"
    amber_soft = "#2E2310"
    red = "#FF6B74"
    red_tx = "#FFB4BA"
    red_soft = "#351820"
    red_hover = "#471F2A"
    green = "#34D399"
    green_tx = "#8EF0C9"
    green_soft = "#102E26"

    # 次级按钮
    ghost = "#152035"
    ghost_hi = "#1E2D4A"

    # 字体
    fam = "Microsoft YaHei UI"
    mono = "Consolas"
    fs_aux = 9


def blend(c1: str, c2: str, t: float) -> str:
    """两色线性混合（t=0 → c1，t=1 → c2）。"""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#{:02x}{:02x}{:02x}".format(
        *(max(0, min(255, round(x + (y - x) * t))) for x, y in zip(a, b))
    )


def apply_dark_chrome(win) -> None:
    """Win11 沉浸式深色标题栏 + 标题栏无缝融色 + 窗口圆角（低版本静默跳过）。"""
    if not IS_WIN:
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        if not hwnd:
            hwnd = int(win.wm_frame(), 0)
        val = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
            ) == 0:
                break
        # DWMWA_CAPTION_COLOR (35) & DWMWA_TEXT_COLOR (36) — COLORREF 为 0x00BBGGRR
        cap_col = ctypes.c_int(0x00160D09)   # #090D16
        txt_col = ctypes.c_int(0x00FFF5F1)   # #F1F5FF
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 35, ctypes.byref(cap_col), ctypes.sizeof(cap_col)
        )
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 36, ctypes.byref(txt_col), ctypes.sizeof(txt_col)
        )
        pref = ctypes.c_int(2)  # DWMWA_WINDOW_CORNER_PREFERENCE = ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref)
        )
    except Exception:  # noqa: BLE001
        pass


def configure_ttk_styles(root, ttk) -> None:
    """统一配置 ttk 控件深色扁平主题。"""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:  # noqa: BLE001
        pass
    P = TH
    style.configure(
        "TCombobox",
        fieldbackground=P.field,
        background=P.card2,
        foreground=P.text,
        arrowcolor=P.muted,
        bordercolor=P.line,
        lightcolor=P.line,
        darkcolor=P.line,
        relief="flat",
        padding=(8, 6),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", P.field), ("focus", P.field)],
        selectbackground=[("readonly", P.field)],
        selectforeground=[("readonly", P.text)],
        foreground=[("readonly", P.text)],
        bordercolor=[("focus", P.accent), ("active", P.line2)],
    )
    style.configure(
        "TSpinbox",
        fieldbackground=P.field,
        foreground=P.text,
        background=P.card2,
        arrowcolor=P.muted,
        arrowsize=9,
        bordercolor=P.line,
        lightcolor=P.line,
        darkcolor=P.line,
        relief="flat",
        padding=4,
    )
    style.configure(
        "TEntry",
        fieldbackground=P.field,
        foreground=P.text,
        bordercolor=P.line,
        lightcolor=P.line,
        darkcolor=P.line,
        relief="flat",
        padding=(8, 6),
    )
    style.map("TEntry", bordercolor=[("focus", P.accent)])
    style.configure(
        "At.TEntry",
        fieldbackground=P.field,
        foreground=P.accent_hi,
        bordercolor=P.line,
        lightcolor=P.line,
        darkcolor=P.line,
        relief="flat",
        padding=6,
        font=(P.mono, 16, "bold"),
    )
    style.configure(
        "Vertical.TScrollbar",
        background=P.card2,
        troughcolor=P.field,
        bordercolor=P.field,
        arrowcolor=P.muted,
        relief="flat",
    )
    root.option_add("*TCombobox*Listbox.background", P.card)
    root.option_add("*TCombobox*Listbox.foreground", P.text)
    root.option_add("*TCombobox*Listbox.selectBackground", P.accent_dim)
    root.option_add("*TCombobox*Listbox.selectForeground", P.text)
    root.option_add("*TCombobox*Listbox.font", (P.fam, 9))
