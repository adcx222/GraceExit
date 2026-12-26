"""三段标签页设置弹窗：常规设置 | 游戏管理 | 今日统计（单例防重复打开）。"""

from __future__ import annotations

from ..config import IS_WIN, save_config
from ..stats import format_minutes
from ..system import is_autostart_enabled, set_autostart
from .theme import TH, apply_dark_chrome
from .widgets import RoundedButton, make_segmented, make_toggle


class SettingsWindow:
    """紧凑优雅的分段标签设置弹窗，把次级管理功能从主界面优雅收拢。"""

    def __init__(self, app, initial_tab: str = "general") -> None:
        self.app = app
        self.tk = app.tk
        self.ttk = app.ttk
        P = TH

        win = self.tk.Toplevel(app.root)
        self.win = win
        win.title("设置与统计 · GraceExit")
        win.configure(bg=P.bg)
        win.resizable(False, False)
        win.transient(app.root)

        card = self.tk.Frame(win, bg=P.card, highlightbackground=P.line2, highlightthickness=1)
        card.pack(fill="both", expand=True, padx=12, pady=12)
        inner = self.tk.Frame(card, bg=P.card)
        inner.pack(fill="both", expand=True, padx=18, pady=16)

        # 顶栏：标题 + 分段标签
        head = self.tk.Frame(inner, bg=P.card)
        head.pack(fill="x", pady=(0, 12))
        self.tab_var = self.tk.StringVar(value=initial_tab)
        seg, _ = make_segmented(
            self.tk, head,
            (("常规设置", "general"), ("游戏管理", "games"), ("今日统计", "stats")),
            self.tab_var, on_change=self._switch_tab, font_size=9,
        )
        seg.pack(side="left")

        # 内容容器
        self.body = self.tk.Frame(inner, bg=P.card)
        self.body.pack(fill="both", expand=True)

        self._init_vars()
        self.frames: dict = {}
        self.frames["general"] = self._build_general(self.body)
        self.frames["games"] = self._build_games(self.body)
        self.frames["stats"] = self._build_stats(self.body)

        # 底部操作栏
        sep = self.tk.Frame(inner, bg=P.line, height=1)
        sep.pack(fill="x", pady=(14, 12))
        bar = self.tk.Frame(inner, bg=P.card)
        bar.pack(fill="x")
        self.save_btn = RoundedButton(
            self.tk, bar, "保存", command=self.save, kind="primary", padx=18, pady=6
        )
        self.save_btn.pack(side="right")
        RoundedButton(
            self.tk, bar, "取消", command=self.close, kind="ghost", padx=14, pady=6
        ).pack(side="right", padx=(0, 8))

        self._switch_tab()
        win.bind("<Escape>", lambda _e: self.close())
        win.protocol("WM_DELETE_WINDOW", self.close)
        try:
            win.update_idletasks()
            w = max(448, win.winfo_width())
            h = win.winfo_height()
            x = app.root.winfo_rootx() + (app.root.winfo_width() - w) // 2
            y = app.root.winfo_rooty() + 45
            win.geometry(f"{w}x{h}+{max(30, x)}+{max(30, y)}")
        except self.tk.TclError:
            pass
        apply_dark_chrome(win)

    def _init_vars(self) -> None:
        tk = self.tk
        app = self.app
        cfg = app.cfg
        self.v_warn = tk.StringVar(value=str(app._cfg_int("warn_before_seconds", 300, 0) // 60))
        self.v_lock = tk.StringVar(value=str(app.lock_seconds()))
        self.v_post = tk.StringVar(value=str(app.quota_total()))
        self.v_post_min = tk.StringVar(value=str(app.postpone_minutes()))
        self.v_grace = tk.StringVar(value=str(app._cfg_int("grace_seconds", 5, 0)))
        self.v_daily = tk.StringVar(value=str(app._cfg_int("daily_limit_minutes", 0, 0)))
        self.v_mode = tk.StringVar(
            value="直接强杀" if cfg.get("kill_mode") == "force" else "先优雅后强制"
        )
        self.v_autostart = tk.BooleanVar(value=is_autostart_enabled())
        self.v_start_min = tk.BooleanVar(value=bool(cfg.get("start_minimized", False)))

        # 拷贝一份可编辑游戏列表，取消时不污染 app.cfg
        self.games_draft: list[dict] = [
            dict(g) for g in cfg.get("games", []) if isinstance(g, dict)
        ]
        self._game_row_vars: list[tuple[dict, object, object, object]] = []

    def _build_general(self, parent):
        tk, ttk, P = self.tk, self.ttk, TH
        f = tk.Frame(parent, bg=P.card)

        rows = [
            ("提前提醒", self.v_warn, 0, 60, "分钟，0 = 不预警"),
            ("弹窗锁定", self.v_lock, 3, 120, "秒，到 0 自动执行"),
            ("每日顺延", self.v_post, 0, 10, "次，0 = 不可顺延"),
            ("每次顺延", self.v_post_min, 1, 30, "分钟，顺延增加时长"),
            ("优雅等待", self.v_grace, 0, 60, "秒，先请游戏自己退"),
            ("每日上限", self.v_daily, 0, 720, "分钟，0 = 不限总时长"),
        ]
        for i, (label, var, lo, hi, hint) in enumerate(rows):
            tk.Label(f, text=label, bg=P.card, fg=P.soft,
                     font=(P.fam, 9)).grid(row=i, column=0, sticky="w", pady=5)
            ttk.Spinbox(f, from_=lo, to=hi, width=6, justify="center",
                        textvariable=var).grid(row=i, column=1, padx=(12, 10), sticky="w")
            tk.Label(f, text=hint, bg=P.card, fg=P.dim,
                     font=(P.fam, 8)).grid(row=i, column=2, sticky="w")

        r = len(rows)
        tk.Label(f, text="关闭方式", bg=P.card, fg=P.soft,
                 font=(P.fam, 9)).grid(row=r, column=0, sticky="w", pady=5)
        ttk.Combobox(f, textvariable=self.v_mode, state="readonly", width=18,
                     values=["先优雅后强制", "直接强杀"]).grid(
            row=r, column=1, columnspan=2, padx=(12, 0), sticky="w"
        )

        r += 1
        tk.Frame(f, bg=P.line, height=1).grid(row=r, column=0, columnspan=3,
                                              sticky="we", pady=(10, 10))
        r += 1
        if IS_WIN:
            make_toggle(tk, f, "Windows 开机自启（静默进托盘）", self.v_autostart).grid(
                row=r, column=0, columnspan=3, sticky="w", pady=3
            )
            r += 1
        make_toggle(tk, f, "启动时默认最小化到系统托盘", self.v_start_min).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=3
        )
        return f

    def _build_games(self, parent):
        tk, P = self.tk, TH
        f = tk.Frame(parent, bg=P.card)

        top = tk.Frame(f, bg=P.card)
        top.pack(fill="x", pady=(0, 8))
        tk.Label(top, text="勾选启用自动监听与默认目标，可直接修改名称/进程名或删除",
                 bg=P.card, fg=P.dim, font=(P.fam, 8)).pack(side="left")

        # 可滚动区域
        box = tk.Frame(f, bg=P.field, highlightbackground=P.line, highlightthickness=1)
        box.pack(fill="both", expand=True)
        canvas = tk.Canvas(box, bg=P.field, height=235, width=400,
                           highlightthickness=0, bd=0)
        sb = self.ttk.Scrollbar(box, orient="vertical", command=canvas.yview)
        self.games_inner = tk.Frame(canvas, bg=P.field)
        self.games_inner.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.create_window((0, 0), window=self.games_inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        sb.pack(side="right", fill="y")

        actions = tk.Frame(f, bg=P.card)
        actions.pack(fill="x", pady=(10, 0))
        RoundedButton(
            tk, actions, "＋ 目录识别", command=self._add_by_dir, kind="ghost",
            padx=10, pady=5, font_size=8,
        ).pack(side="left")
        RoundedButton(
            tk, actions, "＋ 选取运行中窗口", command=self._add_by_window, kind="ghost",
            padx=10, pady=5, font_size=8,
        ).pack(side="left", padx=(8, 0))

        self._render_games_list()
        return f

    def _render_games_list(self) -> None:
        tk, ttk, P = self.tk, self.ttk, TH
        for w in self.games_inner.winfo_children():
            w.destroy()
        self._game_row_vars.clear()

        if not self.games_draft:
            tk.Label(self.games_inner, text="暂无游戏条目，请点击下方按钮添加",
                     bg=P.field, fg=P.dim, font=(P.fam, 9)).pack(padx=12, pady=24)
            return

        for idx, g in enumerate(self.games_draft):
            row = tk.Frame(self.games_inner, bg=P.field)
            row.pack(fill="x", padx=4, pady=4)

            v_en = tk.BooleanVar(value=bool(g.get("enabled", True)))
            v_name = tk.StringVar(value=str(g.get("name", "")))
            v_proc = tk.StringVar(value=str(g.get("process", "")))
            self._game_row_vars.append((g, v_en, v_name, v_proc))

            make_toggle(tk, row, "", v_en).pack(side="left")
            ttk.Entry(row, textvariable=v_name, width=18).pack(side="left", padx=(4, 4))
            ttk.Entry(row, textvariable=v_proc, width=16).pack(side="left", padx=(0, 6))
            RoundedButton(
                tk, row, "删除", command=lambda i=idx: self._delete_game(i),
                kind="danger", padx=8, pady=4, font_size=8, radius=6,
            ).pack(side="left")

    def _sync_draft_from_rows(self) -> None:
        for g, v_en, v_name, v_proc in self._game_row_vars:
            g["enabled"] = bool(v_en.get())
            name = v_name.get().strip()
            proc = v_proc.get().strip()
            if name:
                g["name"] = name
            if proc:
                g["process"] = proc

    def _delete_game(self, idx: int) -> None:
        self._sync_draft_from_rows()
        if 0 <= idx < len(self.games_draft):
            self.games_draft.pop(idx)
            self._render_games_list()

    def _add_by_dir(self) -> None:
        self._sync_draft_from_rows()
        from tkinter import filedialog
        from ..config import add_game_from_dir
        path = filedialog.askdirectory(
            parent=self.win, title="选择游戏根目录（包含游戏 .exe 的文件夹）"
        )
        if not path:
            return
        tmp_cfg = {"games": self.games_draft}
        res = add_game_from_dir(tmp_cfg, path, persist=False)
        if res.get("ok"):
            self._render_games_list()
        else:
            self.app.flash_notice(f"识别失败：{res.get('reason')}", "error")

    def _add_by_window(self) -> None:
        self._sync_draft_from_rows()
        from ..config import add_game_entry
        from .dialogs import show_window_picker_dialog

        def _on_pick(picked: dict):
            tmp_cfg = {"games": self.games_draft}
            add_game_entry(
                tmp_cfg,
                name=picked["title"],
                process=picked["process"],
                root_dir=picked.get("root_dir", ""),
                exe_rel_path=picked.get("exe_rel_path", ""),
                persist=False,
            )
            self._render_games_list()

        show_window_picker_dialog(self.app, _on_pick)

    def _build_stats(self, parent):
        tk, P = self.tk, TH
        f = tk.Frame(parent, bg=P.card)
        self.stats_container = f
        self._render_stats()
        return f

    def _render_stats(self) -> None:
        tk, P = self.tk, TH
        f = self.stats_container
        for w in f.winfo_children():
            w.destroy()

        st = self.app.stats
        total_s = st.today_total_seconds()
        limit_m = self.app._cfg_int("daily_limit_minutes", 0, 0)

        # 今日总览卡
        top = tk.Frame(f, bg=P.field, highlightbackground=P.line, highlightthickness=1)
        top.pack(fill="x", pady=(0, 10))
        ti = tk.Frame(top, bg=P.field)
        ti.pack(fill="x", padx=14, pady=12)
        tk.Label(ti, text="今日活跃游玩总计", bg=P.field, fg=P.muted,
                 font=(P.fam, 8)).pack(anchor="w")
        row_v = tk.Frame(ti, bg=P.field)
        row_v.pack(fill="x", pady=(2, 0))
        tk.Label(row_v, text=format_minutes(total_s) if total_s > 0 else "0 分钟",
                 bg=P.field, fg=P.text, font=(P.fam, 16, "bold")).pack(side="left")
        if limit_m > 0:
            rem = st.remaining_daily_seconds(limit_m) or 0.0
            col = P.red_tx if rem <= 0 else P.accent_hi
            tk.Label(row_v, text=f"上限 {limit_m} 分 · 剩 {format_minutes(rem)}",
                     bg=P.field, fg=col, font=(P.fam, 8)).pack(side="right", pady=(6, 0))
            bar = tk.Canvas(ti, height=5, bg=P.field, highlightthickness=0, bd=0)
            bar.pack(fill="x", pady=(8, 0))
            ratio = min(1.0, total_s / max(1.0, limit_m * 60.0))
            fill_col = P.red if ratio >= 1.0 else P.accent

            def _draw_limit_bar(ev=None, c=bar, r=ratio, fc=fill_col):
                w = max(ev.width if ev else c.winfo_width(), 100)
                c.delete("all")
                c.create_rectangle(0, 0, w, 5, fill=P.line, outline="")
                if r > 0:
                    c.create_rectangle(0, 0, max(4, int(w * r)), 5, fill=fc, outline="")

            bar.bind("<Configure>", _draw_limit_bar)
            _draw_limit_bar()

        # 今日按游戏拆分
        tk.Label(f, text="今日各游戏耗时", bg=P.card, fg=P.muted,
                 font=(P.fam, 8)).pack(anchor="w", pady=(2, 4))
        breakdown = sorted(st.today_breakdown().items(), key=lambda kv: -kv[1])
        if not breakdown:
            tk.Label(f, text="今日暂无记录（开启已启用游戏后自动累计活跃时长）",
                     bg=P.card, fg=P.dim, font=(P.fam, 8)).pack(anchor="w", pady=(2, 10))
        else:
            peak = max(v for _, v in breakdown) or 1.0
            for name, sec in breakdown[:5]:
                r = tk.Frame(f, bg=P.card)
                r.pack(fill="x", pady=3)
                tk.Label(r, text=name[:26], bg=P.card, fg=P.soft,
                         font=(P.fam, 8), anchor="w").pack(side="left")
                tk.Label(r, text=format_minutes(sec), bg=P.card, fg=P.accent_hi,
                         font=(P.mono, 8)).pack(side="right")
                c = tk.Canvas(f, height=4, bg=P.card, highlightthickness=0, bd=0)
                c.pack(fill="x", pady=(0, 3))
                frac = sec / peak

                def _draw_game_bar(ev=None, cv=c, fr=frac):
                    w = max(ev.width if ev else cv.winfo_width(), 100)
                    cv.delete("all")
                    cv.create_rectangle(0, 0, w, 4, fill=P.field, outline="")
                    cv.create_rectangle(0, 0, max(6, int(w * fr)), 4, fill=P.accent, outline="")

                c.bind("<Configure>", _draw_game_bar)
                _draw_game_bar()

        # 近 7 日简表
        tk.Label(f, text="近 7 日总览", bg=P.card, fg=P.muted,
                 font=(P.fam, 8)).pack(anchor="w", pady=(8, 4))
        week = st.recent_days(7)
        wrow = tk.Frame(f, bg=P.card)
        wrow.pack(fill="x")
        max_w = max((s for _, s in week), default=0.0) or 1.0
        for day_s, sec in week:
            col_f = tk.Frame(wrow, bg=P.card)
            col_f.pack(side="left", expand=True, fill="x", padx=2)
            bar_c = tk.Canvas(col_f, width=32, height=42, bg=P.field,
                              highlightthickness=0, bd=0)
            bar_c.pack()
            h_px = int(36 * (sec / max_w)) if sec > 0 else 0
            if h_px > 0:
                bar_c.create_rectangle(6, 40 - h_px, 26, 40, fill=P.accent, outline="")
            tk.Label(col_f, text=day_s[5:], bg=P.card, fg=P.dim,
                     font=(P.mono, 7)).pack(pady=(2, 0))

        foot = tk.Frame(f, bg=P.card)
        foot.pack(fill="x", pady=(10, 0))
        RoundedButton(
            tk, foot, "清空今日记录", command=self._reset_today,
            kind="subtle", padx=10, pady=4, font_size=8,
        ).pack(side="left")

    def _reset_today(self) -> None:
        self.app.stats.reset_today()
        self._render_stats()
        self.app.refresh_today_hint()

    def _switch_tab(self) -> None:
        cur = self.tab_var.get()
        for k, frame in self.frames.items():
            frame.pack_forget()
        if cur == "stats":
            self._render_stats()
        self.frames[cur].pack(fill="both", expand=True)
        self.win.update_idletasks()

    def _to_int(self, var, default: int, lo: int, hi: int) -> int:
        try:
            n = int(str(var.get()).strip())
        except (TypeError, ValueError):
            n = default
        return max(lo, min(hi, n))

    def save(self) -> None:
        self._sync_draft_from_rows()
        cfg = self.app.cfg
        cfg["warn_before_seconds"] = self._to_int(self.v_warn, 5, 0, 60) * 60
        cfg["alert_lock_seconds"] = self._to_int(self.v_lock, 15, 3, 120)
        cfg["postpone_per_day"] = self._to_int(self.v_post, 2, 0, 10)
        cfg["postpone_minutes"] = self._to_int(self.v_post_min, 5, 1, 30)
        cfg["grace_seconds"] = self._to_int(self.v_grace, 5, 0, 60)
        cfg["daily_limit_minutes"] = self._to_int(self.v_daily, 0, 0, 720)
        cfg["kill_mode"] = (
            "force" if self.v_mode.get() == "直接强杀" else "graceful_then_force"
        )
        cfg["start_minimized"] = bool(self.v_start_min.get())
        cfg["games"] = [g for g in self.games_draft if str(g.get("process", "")).strip()]

        ok = save_config(cfg)
        if IS_WIN:
            set_autostart(bool(self.v_autostart.get()))

        self.close()
        self.app.on_config_saved(ok)

    def close(self) -> None:
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass
        if getattr(self.app, "_settings_win", None) is self:
            self.app._settings_win = None
