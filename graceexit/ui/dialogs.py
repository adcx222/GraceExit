"""独立弹窗：到点锁定弹窗、守护模式轻提示、运行中窗口选择器。"""

from __future__ import annotations

from ..window import list_visible_app_windows
from .theme import TH, apply_dark_chrome
from .widgets import RoundedButton


def show_alert_dialog(app, targets: list[str], dry: bool) -> object:
    """到点锁定弹窗：锁定期间禁止关闭，支持按配置分钟数顺延。"""
    tk, P = app.tk, TH
    win = tk.Toplevel(app.root)
    win.title("时间到 · GraceExit")
    win.configure(bg=P.bg)
    win.resizable(False, False)
    win.attributes("-topmost", True)
    win.protocol("WM_DELETE_WINDOW", lambda: None)

    card = tk.Frame(win, bg=P.card, highlightbackground=P.line2, highlightthickness=1)
    card.pack(fill="both", expand=True, padx=12, pady=12)
    inner = tk.Frame(card, bg=P.card)
    inner.pack(fill="both", expand=True, padx=20, pady=18)

    top = tk.Frame(inner, bg=P.card)
    top.pack(fill="x")
    mark = tk.Canvas(top, width=28, height=28, bg=P.card, highlightthickness=0, bd=0)
    mark.pack(side="left")
    mark.create_oval(3, 3, 25, 25, outline=P.red, width=2)
    mark.create_line(14, 14, 14, 8, fill=P.red, width=2, capstyle="round")
    mark.create_oval(13, 13, 15, 15, fill=P.red, outline="")
    tk.Label(top, text="时间到", bg=P.card, fg=P.text,
             font=(P.fam, 15, "bold")).pack(side="left", padx=(10, 0))

    sub = tk.StringVar()
    tk.Label(inner, textvariable=sub, bg=P.card, fg=P.soft, font=(P.fam, 9),
             justify="left", wraplength=290).pack(anchor="w", pady=(12, 4))
    tk.Label(inner, text="到 0 秒自动执行" + ("（演练模式，不会真关）" if dry else ""),
             bg=P.card, fg=P.dim, font=(P.fam, 8)).pack(anchor="w", pady=(0, 14))

    post_mins = app.postpone_minutes()
    left = app.quota_left()
    row = tk.Frame(inner, bg=P.card)
    row.pack(fill="x")

    result = {"postponed": False}
    tick_id = [None]

    def close():
        if tick_id[0]:
            try:
                win.after_cancel(tick_id[0])
            except Exception:  # noqa: BLE001
                pass
            tick_id[0] = None
        try:
            win.destroy()
        except tk.TclError:
            pass

    def _on_destroy(event=None):
        if event is not None and event.widget is not win:
            return
        if tick_id[0]:
            try:
                win.after_cancel(tick_id[0])
            except Exception:  # noqa: BLE001
                pass
            tick_id[0] = None

    win.bind("<Destroy>", _on_destroy, add="+")

    def on_post():
        if result["postponed"]:
            return
        result["postponed"] = True
        close()
        app.apply_postpone(post_mins, dry)

    btn_post = None
    if left > 0:
        btn_post = RoundedButton(
            tk, row, f"＋{post_mins} 分钟（今日剩 {left} 次）",
            command=on_post, kind="primary", padx=16, pady=7,
        )
        btn_post.pack(side="left")

    total_lock = app.lock_seconds()
    bar = tk.Canvas(inner, height=4, width=1, bg=P.card, highlightthickness=0, bd=0)
    bar.pack(fill="x", pady=(14, 0))

    def countdown(n: int) -> None:
        if result["postponed"]:
            return
        hint = "想再玩一会儿可点下方顺延" if left > 0 else "今日顺延额度已用完"
        sub.set(f"{n} 秒后关闭 {', '.join(targets)}\n{hint}")
        try:
            w = max(bar.winfo_width(), 280)
            bar.delete("all")
            bar.create_rectangle(0, 0, w, 4, fill=P.line, outline="")
            if n > 0:
                bar.create_rectangle(0, 0, max(2, int(w * n / total_lock)), 4,
                                     fill=P.red, outline="")
        except tk.TclError:
            pass
        if n <= 0:
            close()
            app.ui_log(f"--- 锁定结束，执行关闭：{', '.join(targets)} ---")
            app.run_kill(targets, dry)
            return
        tick_id[0] = win.after(1000, lambda: countdown(n - 1))

    countdown(total_lock)
    try:
        win.update_idletasks()
        w = max(360, win.winfo_width())
        h = win.winfo_height()
        x = (win.winfo_screenwidth() - w) // 2
        y = int(win.winfo_screenheight() * 0.28)
        win.geometry(f"{w}x{h}+{x}+{y}")
    except tk.TclError:
        pass
    apply_dark_chrome(win)
    win.bell()
    win._postpone_btn = btn_post
    return win


def show_watch_prompt_dialog(app, game_entry: dict, preset_text: str,
                             limit_note: str, on_start, on_ignore) -> object:
    """守护模式检测到已启用游戏启动时的非侵入式轻提示窗。"""
    tk, P = app.tk, TH
    win = tk.Toplevel(app.root)
    win.title("检测到游戏启动 · GraceExit")
    win.configure(bg=P.bg)
    win.resizable(False, False)
    win.attributes("-topmost", True)

    card = tk.Frame(win, bg=P.card, highlightbackground=P.accent_dim, highlightthickness=1)
    card.pack(fill="both", expand=True, padx=10, pady=10)
    inner = tk.Frame(card, bg=P.card)
    inner.pack(fill="both", expand=True, padx=18, pady=16)

    head = tk.Frame(inner, bg=P.card)
    head.pack(fill="x")
    dot = tk.Canvas(head, width=10, height=10, bg=P.card, highlightthickness=0, bd=0)
    dot.pack(side="left")
    dot.create_oval(1, 1, 9, 9, fill=P.green, outline="")
    tk.Label(head, text="检测到目标游戏已启动", bg=P.card, fg=P.muted,
             font=(P.fam, 8)).pack(side="left", padx=(6, 0))

    name = game_entry.get("name") or game_entry.get("process")
    proc = game_entry.get("process", "")
    tk.Label(inner, text=name, bg=P.card, fg=P.text,
             font=(P.fam, 12, "bold"), anchor="w").pack(fill="x", pady=(8, 2))
    tk.Label(inner, text=f"{proc}  ·  预设 {preset_text}", bg=P.card, fg=P.soft,
             font=(P.fam, 9), anchor="w").pack(fill="x")
    if limit_note:
        tk.Label(inner, text=limit_note, bg=P.card, fg=P.amber_tx,
                 font=(P.fam, 8), anchor="w").pack(fill="x", pady=(4, 0))

    def _do_start():
        try:
            win.destroy()
        except tk.TclError:
            pass
        on_start()

    def _do_ignore():
        try:
            win.destroy()
        except tk.TclError:
            pass
        on_ignore()

    bar = tk.Frame(inner, bg=P.card)
    bar.pack(fill="x", pady=(14, 0))
    RoundedButton(tk, bar, "开始计时", command=_do_start, kind="primary",
                  padx=16, pady=6).pack(side="left")
    RoundedButton(tk, bar, "本次忽略", command=_do_ignore, kind="ghost",
                  padx=12, pady=6).pack(side="left", padx=(8, 0))

    win.protocol("WM_DELETE_WINDOW", _do_ignore)
    win.bind("<Escape>", lambda _e: _do_ignore())
    try:
        win.update_idletasks()
        w = max(330, win.winfo_width())
        h = win.winfo_height()
        x = win.winfo_screenwidth() - w - 28
        y = win.winfo_screenheight() - h - 76
        win.geometry(f"{w}x{h}+{max(20, x)}+{max(20, y)}")
    except tk.TclError:
        pass
    apply_dark_chrome(win)
    return win


def show_window_picker_dialog(app, on_pick) -> object:
    """枚举当前运行中的可见应用窗口，双击或点击添加即可加入游戏列表。"""
    tk, P = app.tk, TH
    win = tk.Toplevel(app.root)
    win.title("从运行中窗口选取 · GraceExit")
    win.configure(bg=P.bg)
    win.resizable(False, False)
    win.transient(app.root)

    card = tk.Frame(win, bg=P.card, highlightbackground=P.line2, highlightthickness=1)
    card.pack(fill="both", expand=True, padx=12, pady=12)
    inner = tk.Frame(card, bg=P.card)
    inner.pack(fill="both", expand=True, padx=18, pady=16)

    head = tk.Frame(inner, bg=P.card)
    head.pack(fill="x")
    tk.Label(head, text="选取运行中的窗口", bg=P.card, fg=P.text,
             font=(P.fam, 12, "bold")).pack(side="left")

    items: list[dict] = []

    list_wrap = tk.Frame(inner, bg=P.field, highlightbackground=P.line, highlightthickness=1)
    list_wrap.pack(fill="both", expand=True, pady=(10, 10))
    lb = tk.Listbox(
        list_wrap, width=48, height=10, bd=0, relief="flat",
        bg=P.field, fg=P.text, selectbackground=P.soft_blue,
        selectforeground=P.accent_hi, highlightthickness=0,
        font=(P.fam, 9), activestyle="none",
    )
    lb.pack(side="left", fill="both", expand=True, padx=6, pady=6)

    empty_hint = tk.StringVar(value="")
    tk.Label(inner, textvariable=empty_hint, bg=P.card, fg=P.dim,
             font=(P.fam, 8), anchor="w").pack(fill="x")

    def refresh():
        items.clear()
        lb.delete(0, "end")
        wins = list_visible_app_windows()
        items.extend(wins)
        for item in items:
            title = item["title"]
            if len(title) > 30:
                title = title[:29] + "…"
            lb.insert("end", f" {title}   ·   {item['process']}")
        empty_hint.set(
            f"共发现 {len(items)} 个可见窗口（双击即可添加）"
            if items else "未检测到可见的应用窗口，请先打开目标游戏再点刷新"
        )

    def confirm(_e=None):
        sel = lb.curselection()
        if not sel:
            return
        picked = items[sel[0]]
        win.destroy()
        on_pick(picked)

    lb.bind("<Double-Button-1>", confirm)
    RoundedButton(tk, head, "刷新", command=refresh, kind="subtle",
                  padx=10, pady=4, font_size=8).pack(side="right")

    bar = tk.Frame(inner, bg=P.card)
    bar.pack(fill="x", pady=(10, 0))
    RoundedButton(tk, bar, "添加选中", command=confirm, kind="primary",
                  padx=16, pady=6).pack(side="right")
    RoundedButton(tk, bar, "取消", command=win.destroy, kind="ghost",
                  padx=12, pady=6).pack(side="right", padx=(0, 8))

    refresh()
    win.bind("<Escape>", lambda _e: win.destroy())
    try:
        win.update_idletasks()
        w = max(440, win.winfo_width())
        h = win.winfo_height()
        x = app.root.winfo_rootx() + (app.root.winfo_width() - w) // 2
        y = app.root.winfo_rooty() + 60
        win.geometry(f"{w}x{h}+{max(40, x)}+{max(40, y)}")
    except tk.TclError:
        pass
    apply_dark_chrome(win)
    return win
