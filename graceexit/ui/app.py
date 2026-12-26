"""GraceExit v4 主界面与计时状态机（Midnight v2 审美体系）。"""

from __future__ import annotations

import datetime as dt
import os
import threading
import time
from dataclasses import dataclass

from ..cli import deadline_from_args, human
from ..config import (
    IS_WIN,
    add_game_entry,
    add_game_from_dir,
    enabled_games,
    enabled_targets,
    find_game_entry,
    load_config,
    read_state,
    save_config,
    target_exe_path,
    write_state,
)
from ..process import kill_targets, process_table
from ..stats import PlayStats, format_minutes
from ..system import SingleInstanceLock, focus_existing_window
from ..tray import SystemTray
from ..window import window_activity
from .dialogs import (
    show_alert_dialog,
    show_watch_prompt_dialog,
    show_window_picker_dialog,
)
from .settings import SettingsWindow
from .theme import TH, apply_dark_chrome, blend, configure_ttk_styles
from .widgets import RingHero, RoundedButton, make_segmented, make_toggle

TICK_MS = 200
WIN_CHECK_S = 0.25
BG_POLL_MS = 1500


@dataclass
class TimerState:
    deadline: float = 0.0
    after_id: str | None = None
    fired: bool = False
    running: bool = False
    warned: bool = False
    total: float = 0.0
    paused: bool = False
    manual_paused: bool = False
    pause_remain: float = 0.0
    pause_reason: str = ""
    last_win: float = 0.0
    seen_target: bool = False
    min_hits: int = 0
    notice_id: str | None = None


class GraceExitApp:
    """轻量、克制的 Midnight v2 主界面。"""

    CUSTOM = "自定义进程名…"

    def __init__(self, root, cfg: dict, tk, ttk,
                 enable_tray: bool = True) -> None:
        self.root, self.cfg, self.tk, self.ttk = root, cfg, tk, ttk
        self.st = TimerState()
        self.stats = PlayStats()
        self._bg_after: str | None = None
        self._settings_win: SettingsWindow | None = None
        self._watch_prompt_win = None
        self._last_stats_ts = time.monotonic()
        self._last_stats_flush = time.monotonic()
        self._pulse_step = 0
        self._tray_notified = False
        self._known_running: set[str] = set()
        self._ignored_procs: set[str] = set()

        self._refresh_game_maps()
        configure_ttk_styles(root, ttk)
        self._build_ui()

        self.set_primary(False)
        self.sync_mode()
        self.hero.draw(0.0)
        self.on_pick()
        recalled = self.restore_last()
        self._update_warn_hint()
        self._notice_reset()
        self.refresh_today_hint()
        self._sync_watch_button()

        # 初始化已知运行进程，避免刚启动就对已开着的游戏弹窗
        table = process_table(0.0)
        for g in enabled_games(self.cfg):
            p = str(g.get("process", "")).strip().lower()
            if p and p in table:
                self._known_running.add(p)

        self.tray: SystemTray | None = None
        if enable_tray:
            self._init_tray()

        self._bg_poll()
        self._log_ready(recalled)

    # ------------------------------------------------------------------ 配置辅助
    @staticmethod
    def _label_of(g: dict) -> str:
        return f"{g.get('name', '')} · {g.get('process', '')}"

    def _refresh_game_maps(self) -> None:
        self.games = [g for g in self.cfg.get("games", []) if isinstance(g, dict)]
        self.labels = [self._label_of(g) for g in self.games]
        self.proc_of = dict(zip(self.labels, [g.get("process", "") for g in self.games]))

    def _cfg_int(self, key: str, default: int, lo: int = 0) -> int:
        try:
            raw = self.cfg.get(key, default)
            val = int(default if raw is None else raw)
        except (TypeError, ValueError):
            val = default
        return max(lo, val)

    def lock_seconds(self) -> int:
        return self._cfg_int("alert_lock_seconds", 15, 3)

    def quota_total(self) -> int:
        return self._cfg_int("postpone_per_day", 2, 0)

    def postpone_minutes(self) -> int:
        return self._cfg_int("postpone_minutes", 5, 1)

    def quota_left(self) -> int:
        d = read_state()
        if d.get("date") != dt.date.today().isoformat():
            return self.quota_total()
        return max(0, self.quota_total() - int(d.get("used", 0)))

    def use_quota(self) -> int:
        today = dt.date.today().isoformat()
        d = read_state()
        used = int(d.get("used", 0)) + 1 if d.get("date") == today else 1
        d.update({"date": today, "used": used})
        write_state(d)
        return max(0, self.quota_total() - used)

    # ------------------------------------------------------------------ 托盘
    def _init_tray(self) -> None:
        def _dispatch(fn):
            try:
                self.root.after(0, fn)
            except Exception:  # noqa: BLE001
                pass

        self.tray = SystemTray(
            on_show=lambda: _dispatch(self.show_window),
            on_toggle_pause=lambda: _dispatch(self.toggle_manual_pause),
            on_cancel=lambda: _dispatch(self.stop),
            on_exit=lambda: _dispatch(self.quit_app),
            state_provider=lambda: {
                "running": self.st.running,
                "paused": self.st.paused,
            },
        )
        self.tray.start()

    def show_window(self) -> None:
        try:
            self.root.deiconify()
            self.root.state("normal")
            self.root.lift()
            self.root.focus_force()
        except Exception:  # noqa: BLE001
            pass

    def hide_to_tray(self) -> None:
        if self.tray and self.tray.available:
            self.root.withdraw()
            if not self._tray_notified:
                self._tray_notified = True
                self.ui_log("已收进系统托盘，点击托盘图标可随时恢复窗口。")

    def _update_tray_tip(self) -> None:
        if not self.tray or not self.tray.available:
            return
        if self.st.running:
            if self.st.paused:
                tip = f"GraceExit · 已暂停 ({human(self.st.pause_remain)})"
            else:
                rem = max(0.0, self.st.deadline - time.time())
                tip = f"GraceExit · 剩余 {human(rem)}"
        elif self.cfg.get("watch_enabled"):
            tip = "GraceExit · 守护待命中"
        else:
            tip = "GraceExit · 就绪"
        self.tray.update_tooltip(tip)

    # ------------------------------------------------------------------ 界面构建
    def _build_ui(self) -> None:
        tk, P = self.tk, TH
        root = self.root
        root.configure(bg=P.bg)

        outer = tk.Frame(root, bg=P.bg)
        outer.pack(fill="both", expand=True, padx=18, pady=14)
        self.outer = outer

        self._build_header(outer)
        self._build_hero(outer)
        self._build_target(outer)
        self._build_time(outer)
        self._build_behavior(outer)

        self.notice_slot = tk.Frame(outer, bg=P.bg, height=28)
        self.notice_slot.pack(fill="x", pady=(8, 0))
        self.notice_slot.pack_propagate(False)
        self.notice = tk.Label(self.notice_slot, text="", bg=P.bg, fg=P.dim,
                               anchor="w", font=(P.fam, 8), padx=0, pady=5)

        self._build_footer(outer)
        self._build_log(outer)
        self._set_icon()

        root.bind("<Escape>", lambda _e: self.stop() if self.st.running else None)
        root.bind("<Destroy>", self._cancel_timers, add="+")
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _cancel_timers(self, event=None) -> None:
        if event is not None and event.widget is not self.root:
            return
        for aid in (self.st.after_id, self.st.notice_id, self._bg_after):
            if aid:
                try:
                    self.root.after_cancel(aid)
                except Exception:  # noqa: BLE001
                    pass
        self.st.after_id = None
        self.st.notice_id = None
        self._bg_after = None

    def _build_header(self, outer) -> None:
        tk, P = self.tk, TH
        head = tk.Frame(outer, bg=P.bg)
        head.pack(fill="x")

        logo = tk.Canvas(head, width=36, height=36, bg=P.bg, highlightthickness=0, bd=0)
        logo.pack(side="left")
        self._draw_logo(logo)

        title_box = tk.Frame(head, bg=P.bg)
        title_box.pack(side="left", padx=(10, 0))
        tk.Label(title_box, text="GraceExit", bg=P.bg, fg=P.text,
                 font=(P.fam, 12, "bold")).pack(anchor="w")
        tk.Label(title_box, text="到点，让游戏体面退场", bg=P.bg, fg=P.muted,
                 font=(P.fam, 8)).pack(anchor="w")

        # 右侧轻量操作组：设置 / 统计 / 守护 / 状态胶囊
        self.btn_set = RoundedButton(
            tk, head, "⚙", command=lambda: self.open_settings("general"),
            kind="ghost", radius=8, padx=9, pady=4, font_size=10, bold=False,
        )
        self.btn_set.pack(side="right", padx=(6, 0))

        self.btn_stats = RoundedButton(
            tk, head, "统计", command=lambda: self.open_settings("stats"),
            kind="subtle", radius=8, padx=9, pady=5, font_size=8, bold=False,
        )
        self.btn_stats.pack(side="right", padx=(6, 0))

        self.btn_watch = RoundedButton(
            tk, head, "守护", command=self.toggle_watch,
            kind="subtle", radius=8, padx=9, pady=5, font_size=8, bold=False,
        )
        self.btn_watch.pack(side="right", padx=(6, 0))

        chip = tk.Frame(head, bg=P.card2, highlightbackground=P.line, highlightthickness=1)
        chip.pack(side="right")
        self.dot = tk.Canvas(chip, width=10, height=10, bg=P.card2, highlightthickness=0, bd=0)
        self.dot.pack(side="left", padx=(8, 4), pady=5)
        self.dot_item = self.dot.create_oval(1, 1, 9, 9, fill=P.dim, outline="")
        self.status_var = tk.StringVar(value="就绪")
        self.status_lbl = tk.Label(chip, textvariable=self.status_var, bg=P.card2,
                                   fg=P.soft, font=(P.fam, 8))
        self.status_lbl.pack(side="left", padx=(0, 8), pady=5)

    @staticmethod
    def _draw_logo(c) -> None:
        P = TH
        c.create_oval(2, 2, 34, 34, fill=P.soft_blue, outline=P.line2, width=1)
        c.create_arc(9, 9, 27, 27, start=90, extent=-300, style="arc",
                     outline=P.accent, width=2)
        c.create_line(18, 18, 18, 11, fill=P.text, width=2, capstyle="round")
        c.create_line(18, 18, 23, 20, fill=P.text, width=2, capstyle="round")
        c.create_oval(17, 17, 19, 19, fill=P.accent_hi, outline="")

    def _build_hero(self, outer) -> None:
        self.hero = RingHero(self.tk, outer, height=204)
        self.hero.pack(fill="x", pady=(8, 0))
        self.clock_var = self.hero.clock_var
        self.clock_lbl = self.hero.clock_lbl
        self.hero_sub_var = self.hero.sub_var

    def _build_target(self, outer) -> None:
        tk, ttk, P = self.tk, self.ttk, TH
        sec = tk.Frame(outer, bg=P.bg)
        sec.pack(fill="x", pady=(6, 0))

        row = tk.Frame(sec, bg=P.bg)
        row.pack(fill="x")
        tk.Label(row, text="目标游戏", bg=P.bg, fg=P.muted,
                 font=(P.fam, 8)).pack(side="left")
        tk.Label(row, text="支持目录识别或选取运行中窗口", bg=P.bg, fg=P.dim,
                 font=(P.fam, 8)).pack(side="right")

        trow = tk.Frame(sec, bg=P.bg)
        trow.pack(fill="x", pady=(5, 0))
        self.game_var = tk.StringVar()
        self.combo = ttk.Combobox(trow, textvariable=self.game_var, state="readonly",
                                  values=self.labels + [self.CUSTOM], width=22)
        self.combo.pack(side="left", fill="x", expand=True)
        self.btn_dir = RoundedButton(
            tk, trow, "目录", command=self.add_game_dir, kind="ghost",
            radius=8, padx=10, pady=5, font_size=8, bold=False,
        )
        self.btn_dir.pack(side="left", padx=(6, 0))
        self.btn_win = RoundedButton(
            tk, trow, "窗口", command=self.pick_running_window, kind="ghost",
            radius=8, padx=10, pady=5, font_size=8, bold=False,
        )
        self.btn_win.pack(side="left", padx=(6, 0))
        self.combo.bind("<<ComboboxSelected>>", self.on_pick)

        self.proc_hint = tk.Label(sec, text="", bg=P.bg, fg=P.dim, anchor="w",
                                  font=(P.mono, 8))
        self.proc_hint.pack(fill="x", pady=(4, 0))
        self.custom_var = tk.StringVar()
        self.custom_entry = ttk.Entry(sec, textvariable=self.custom_var, width=30)

    def _build_time(self, outer) -> None:
        tk, ttk, P = self.tk, self.ttk, TH
        sec = tk.Frame(outer, bg=P.bg)
        sec.pack(fill="x", pady=(8, 0))

        row = tk.Frame(sec, bg=P.bg)
        row.pack(fill="x")
        tk.Label(row, text="时间", bg=P.bg, fg=P.muted, font=(P.fam, 8)).pack(side="left")
        tk.Label(row, text="时 : 分 : 秒 · 滚轮微调", bg=P.bg, fg=P.dim,
                 font=(P.fam, 8)).pack(side="left", padx=(8, 0))
        self.mode = tk.StringVar(value="dur")
        seg_wrap, self.mode_btns = make_segmented(
            tk, row, (("倒计时", "dur"), ("到点", "at")), self.mode, on_change=self.sync_mode,
        )
        seg_wrap.pack(side="right")

        self.dur_row = tk.Frame(sec, bg=P.bg)
        self.at_row = tk.Frame(sec, bg=P.bg)

        left = tk.Frame(self.dur_row, bg=P.bg)
        left.pack(side="left")
        tube = tk.Frame(left, bg=P.field, highlightbackground=P.line, highlightthickness=1)
        tube.pack(anchor="w")
        self.h_var = tk.StringVar(value="0")
        self.m_var = tk.StringVar(value="30")
        self.s_var = tk.StringVar(value="0")
        for idx, (var, top) in enumerate(((self.h_var, 23), (self.m_var, 59), (self.s_var, 59))):
            if idx:
                tk.Label(tube, text=":", bg=P.field, fg=P.dim,
                         font=(P.mono, 16, "bold")).pack(side="left")
            ent = tk.Entry(
                tube, textvariable=var, width=2, justify="center", bd=0,
                bg=P.field, fg=P.text, font=(P.mono, 16, "bold"),
                highlightthickness=0, insertbackground=P.accent,
                disabledbackground=P.field,
            )
            ent.pack(side="left", padx=4, pady=3)
            ent.bind("<MouseWheel>", lambda ev, v=var, t=top: self._wheel(ev, v, t))
            ent.bind("<FocusIn>", lambda _e, w=ent: w.select_range(0, "end"))
            ent._duration_var = var
            ent.set = var.set
            ent.get = var.get

        quick = tk.Frame(self.dur_row, bg=P.bg)
        quick.pack(side="right", anchor="center")
        for text, mins in (("15分", 15), ("30分", 30), ("1时", 60), ("2时", 120)):
            RoundedButton(
                tk, quick, text, command=lambda m=mins: self.set_duration(m),
                kind="subtle", radius=7, padx=8, pady=5, font_size=8, bold=False,
            ).pack(side="left", padx=(4, 0))

        self.at_var = tk.StringVar(value="")
        abox = tk.Frame(self.at_row, bg=P.field, highlightbackground=P.line, highlightthickness=1)
        abox.pack(side="left")
        ttk.Entry(abox, textvariable=self.at_var, width=5, style="At.TEntry",
                  justify="center").pack(padx=4, pady=3)
        tk.Label(self.at_row, text="HH:MM（24 小时制，今天已过则明天）", bg=P.bg,
                 fg=P.dim, font=(P.fam, 8)).pack(side="left", padx=(10, 0))

    def _build_behavior(self, outer) -> None:
        tk, P = self.tk, TH
        sec = tk.Frame(outer, bg=P.bg)
        sec.pack(fill="x", pady=(10, 0))

        row = tk.Frame(sec, bg=P.bg)
        row.pack(fill="x")
        tk.Label(row, text="离开游戏时", bg=P.bg, fg=P.muted,
                 font=(P.fam, 8)).pack(side="left")
        self.pause_var = tk.StringVar(value="min")
        seg_wrap, self.pause_btns = make_segmented(
            tk, row, (("不暂停", "off"), ("最小化暂停", "min"), ("切后台也暂停", "away")),
            self.pause_var,
        )
        seg_wrap.pack(side="right")

        opt = tk.Frame(sec, bg=P.bg)
        opt.pack(fill="x", pady=(9, 0))
        self.dry_var = tk.BooleanVar(value=False)
        self.warn_var = tk.BooleanVar(value=True)
        make_toggle(tk, opt, "到点前提醒", self.warn_var).pack(side="left")
        self.warn_hint_var = tk.StringVar(value="")
        tk.Label(opt, textvariable=self.warn_hint_var, bg=P.bg, fg=P.dim,
                 font=(P.fam, 8)).pack(side="left", padx=(6, 0))
        make_toggle(tk, opt, "演练模式", self.dry_var).pack(side="right")

    def _build_footer(self, outer) -> None:
        tk, P = self.tk, TH
        foot = tk.Frame(outer, bg=P.bg)
        foot.pack(fill="x", pady=(2, 0))
        self.foot = foot

        self.primary = RoundedButton(
            tk, foot, "开始计时", command=self.on_primary, kind="primary",
            radius=10, padx=16, pady=8, font_size=10, bold=True, height=38,
        )
        self.primary.pack(side="left", fill="x", expand=True)

        self.btn_pause = RoundedButton(
            tk, foot, "暂停", command=self.toggle_manual_pause, kind="ghost",
            radius=10, padx=12, pady=8, font_size=9, bold=False, height=38,
        )
        # 仅计时中展示，空闲时隐藏保持清爽

        self.btn_log = RoundedButton(
            tk, foot, "日志 ▾", command=self.toggle_log, kind="subtle",
            radius=10, padx=12, pady=8, font_size=9, bold=False, height=38,
        )
        self.btn_log.pack(side="right", padx=(8, 0))

        line = tk.Frame(outer, bg=P.bg)
        line.pack(fill="x", pady=(8, 0))
        self.pdot = tk.Canvas(line, width=10, height=10, bg=P.bg, highlightthickness=0, bd=0)
        self.pdot.pack(side="left")
        self.pdot_item = self.pdot.create_oval(1, 1, 9, 9, fill=P.dim, outline="")
        self.proc_var = tk.StringVar(value="")
        tk.Label(line, textvariable=self.proc_var, bg=P.bg, fg=P.muted,
                 font=(P.fam, 8)).pack(side="left", padx=(6, 0))
        self.quota_var = tk.StringVar(value="")
        tk.Label(line, textvariable=self.quota_var, bg=P.bg, fg=P.dim,
                 font=(P.fam, 8)).pack(side="right")

    def _build_log(self, outer) -> None:
        tk, P = self.tk, TH
        self.log_wrap = tk.Frame(outer, bg=P.bg)
        self.logbox = tk.Text(
            self.log_wrap, height=7, width=1, wrap="none", bd=0,
            relief="flat", bg=P.field, fg="#A7B6D6",
            font=(P.mono, 8), padx=10, pady=8, insertwidth=0,
            highlightthickness=1, highlightbackground=P.line,
            highlightcolor=P.line,
        )
        self.logbox.pack(fill="both", expand=True)
        self.logbox.tag_configure("hl", foreground=P.accent_hi)
        self.logbox.tag_configure("warn", foreground=P.amber_tx)
        self.logbox.configure(state="disabled")

    def _set_icon(self) -> None:
        from ..config import PROJECT_DIR
        ico_path = os.path.join(PROJECT_DIR, "assets", "graceexit.ico")
        png_path = os.path.join(PROJECT_DIR, "assets", "graceexit.png")
        try:
            if IS_WIN and os.path.exists(ico_path):
                self.root.iconbitmap(default=ico_path)
            if os.path.exists(png_path):
                img = self.tk.PhotoImage(file=png_path)
                self.root.iconphoto(True, img)
                self._icon = img
                return
        except Exception:  # noqa: BLE001
            pass
        try:
            tk, P = self.tk, TH
            img = tk.PhotoImage(width=32, height=32)
            for y in range(32):
                row = []
                for x in range(32):
                    dx, dy = x - 15.5, y - 15.5
                    d = (dx * dx + dy * dy) ** 0.5
                    cx = min(max(x, 8), 23)
                    cy = min(max(y, 8), 23)
                    in_box = ((x - cx) ** 2 + (y - cy) ** 2) <= 49
                    if not in_box:
                        col = P.bg
                    elif 10.8 <= d <= 13.4:
                        col = P.accent
                    elif abs(dx) <= 1.1 and -8.5 <= dy <= 0.5:
                        col = "#FFFFFF"
                    elif abs(dy) <= 1.1 and 0 <= dx <= 6.0:
                        col = "#FFFFFF"
                    elif d <= 2.2:
                        col = P.accent_hi
                    else:
                        col = "#13203B"
                    row.append(col)
                img.put("{" + " ".join(row) + "}", to=(0, y))
            self.root.iconphoto(True, img)
            self._icon = img
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 提示与状态
    def set_status(self, text: str, color: str | None = None) -> None:
        self.status_var.set(text)
        c = color or TH.muted
        self.dot.itemconfigure(self.dot_item, fill=c)
        self.status_lbl.configure(fg=c if color else TH.soft)

    def _notice_reset(self) -> None:
        self.st.notice_id = None
        mins = self.postpone_minutes()
        self.notice.configure(
            text=f"Esc 取消计时 · 到点弹窗可顺延 {mins} 分钟",
            bg=TH.bg, fg=TH.dim, padx=0, pady=5,
        )
        self.notice.pack(fill="both", expand=True)

    def flash_notice(self, msg: str, kind: str = "warn") -> None:
        bg, fg = {
            "warn": (TH.amber_soft, TH.amber_tx),
            "error": (TH.red_soft, TH.red_tx),
            "ok": (TH.green_soft, TH.green_tx),
            "info": (TH.soft_blue, TH.accent_hi),
        }.get(kind, (TH.amber_soft, TH.amber_tx))
        self.notice.configure(text="  " + msg, bg=bg, fg=fg, padx=8, pady=5)
        self.notice.pack(fill="both", expand=True)
        if self.st.notice_id:
            try:
                self.root.after_cancel(self.st.notice_id)
            except Exception:  # noqa: BLE001
                pass
        self.st.notice_id = self.root.after(5000, self._notice_reset)

    def ui_log(self, line: str) -> None:
        box = self.logbox
        try:
            box.configure(state="normal")
            tag = "hl" if line.startswith("===") else (
                "warn" if ("失败" in line or "错误" in line or "仍未关闭" in line) else ""
            )
            box.insert("end", line + "\n", tag) if tag else box.insert("end", line + "\n")
            if int(box.index("end-1c").split(".")[0]) > 240:
                box.delete("1.0", "40.0")
            box.see("end")
            box.configure(state="disabled")
        except Exception:  # noqa: BLE001
            pass

    def _log_ready(self, recalled: str) -> None:
        if recalled:
            self.ui_log(f"已恢复上次设置：{recalled}（勾选项与目标一并恢复）")
        self.ui_log(f"就绪。到点弹出置顶提醒，{self.lock_seconds()} 秒内可顺延 {self.postpone_minutes()} 分钟。")
        if self.quota_total():
            self.ui_log(f"今日顺延额度：{self.quota_left()} / {self.quota_total()} 次")

    def refresh_today_hint(self) -> None:
        if self.st.running:
            return
        total = self.stats.today_total_seconds()
        limit_m = self._cfg_int("daily_limit_minutes", 0, 0)
        if total > 0 and limit_m > 0:
            self.hero_sub_var.set(f"今日已玩 {format_minutes(total)} / 上限 {limit_m} 分")
        elif total > 0:
            self.hero_sub_var.set(f"今日已玩 {format_minutes(total)}")
        elif limit_m > 0:
            self.hero_sub_var.set(f"每日上限 {limit_m} 分钟")
        else:
            self.hero_sub_var.set("选好游戏就能开始")

    def set_primary(self, running: bool) -> None:
        if running:
            self.primary.set_kind("danger")
            self.primary.set_text("取消")
            self.btn_pause.set_text("继续" if self.st.paused else "暂停")
            if not self.btn_pause.canvas.winfo_manager():
                self.btn_pause.pack(side="left", padx=(8, 0), before=self.btn_log.canvas)
        else:
            self.primary.set_kind("primary")
            self.primary.set_text("开始计时")
            self.btn_pause.pack_forget()

    # ------------------------------------------------------------------ 守护模式
    def _sync_watch_button(self) -> None:
        on = bool(self.cfg.get("watch_enabled", False))
        self.btn_watch.set_kind("active" if on else "subtle")
        self.btn_watch.set_text("守护中" if on else "守护")

    def toggle_watch(self) -> None:
        on = not bool(self.cfg.get("watch_enabled", False))
        self.cfg["watch_enabled"] = on
        save_config(self.cfg)
        self._sync_watch_button()
        if on:
            self.flash_notice("守护模式已开启：检测到已启用游戏启动时将提示计时", "info")
            self.ui_log("=== 已开启守护模式（监听已启用游戏启动）===")
        else:
            self.flash_notice("守护模式已关闭", "info")
            self.ui_log("=== 已关闭守护模式 ===")
        self._update_tray_tip()

    # ------------------------------------------------------------------ 目标选择
    def current_game_entry(self) -> dict | None:
        label = self.game_var.get()
        if label == self.CUSTOM:
            return None
        for g in self.cfg.get("games", []):
            if isinstance(g, dict) and self._label_of(g) == label:
                return g
        return None

    def current_rel_path(self) -> str:
        g = self.current_game_entry()
        if g:
            return str(g.get("exe_rel_path") or g.get("process") or "")
        return ""

    def on_pick(self, _event=None) -> None:
        if self.game_var.get() == self.CUSTOM:
            self.custom_entry.pack(fill="x", pady=(6, 0))
            self.custom_entry.focus_set()
            self.proc_hint.configure(text="输入进程名，如 Game.exe")
        else:
            self.custom_entry.pack_forget()
            rel = self.current_rel_path()
            self.proc_hint.configure(text=f"↳ {rel}" if rel else "")
        self.root.update_idletasks()

    def resolve_targets(self) -> list[str]:
        if self.game_var.get() == self.CUSTOM:
            v = self.custom_var.get().strip()
            return [v] if v else []
        proc = self.proc_of.get(self.game_var.get(), "").strip()
        return [proc] if proc else enabled_targets(self.cfg)

    def resolve_target_entries(self, targets: list[str]) -> dict[str, dict]:
        entries: dict[str, dict] = {}
        cur = self.current_game_entry()
        if cur:
            p = str(cur.get("process", "")).strip().lower()
            if p:
                entries[p] = cur
        for t in targets:
            low = t.strip().lower()
            if low not in entries:
                ent = find_game_entry(self.cfg, t)
                if ent:
                    entries[low] = ent
        return entries

    def _reload_combo_and_select(self, select_label: str | None = None) -> None:
        self._refresh_game_maps()
        self.combo.configure(values=self.labels + [self.CUSTOM])
        if select_label and select_label in self.labels:
            self.game_var.set(select_label)
        elif self.game_var.get() not in self.labels and self.game_var.get() != self.CUSTOM:
            self.game_var.set(self.labels[0] if self.labels else "")
        self.on_pick()

    def add_game_dir(self) -> None:
        from tkinter import filedialog
        path = filedialog.askdirectory(
            title="选择游戏根目录（包含游戏 .exe 的那个文件夹）"
        )
        if not path:
            return
        self.ui_log(f"正在识别目录：{path}")
        res = add_game_from_dir(self.cfg, path)
        if not res.get("ok"):
            self.flash_notice(f"识别失败：{res.get('reason')}", "error")
            self.ui_log(f"识别失败：{res.get('reason')}")
            return
        det = res["detect"]
        entry = res["entry"]
        self._reload_combo_and_select(self._label_of(entry))
        conf = det["confidence"]
        if conf == "low":
            self.flash_notice(f"已加入 {entry['name']}，但置信度低，请核对进程名", "warn")
        else:
            self.flash_notice(f"已识别：{entry['name']} → {entry['process']}", "ok")
        self.ui_log(
            f"=== 识别：{entry['name']} | 进程 {entry['process']} | "
            f"引擎 {det['engine'] or '未知'} | 平台 {det['manifest'] or '无'} | "
            f"置信 {conf}（{det['score']} 分）==="
        )

    def pick_running_window(self) -> None:
        def _on_pick(picked: dict):
            res = add_game_entry(
                self.cfg,
                name=picked["title"],
                process=picked["process"],
                root_dir=picked.get("root_dir", ""),
                exe_rel_path=picked.get("exe_rel_path", ""),
                persist=True,
            )
            if res.get("ok"):
                entry = res["entry"]
                self._reload_combo_and_select(self._label_of(entry))
                self.flash_notice(f"已添加：{entry['name']} → {entry['process']}", "ok")
                self.ui_log(f"=== 从运行中窗口添加：{entry['name']} ({entry['process']}) ===")

        show_window_picker_dialog(self, _on_pick)

    # ------------------------------------------------------------------ 时间输入
    def _wheel(self, event, var, top: int):
        try:
            cur = int(str(var.get()).strip() or 0)
        except ValueError:
            cur = 0
        step = 1 if getattr(event, "delta", 0) > 0 else -1
        var.set(str((cur + step) % (top + 1)))
        return "break"

    def set_duration(self, total_minutes: int) -> None:
        self.h_var.set(str(total_minutes // 60))
        self.m_var.set(str(total_minutes % 60))
        self.s_var.set("0")

    def sync_mode(self) -> None:
        current = self.mode.get()
        self.dur_row.pack_forget()
        self.at_row.pack_forget()
        (self.dur_row if current == "dur" else self.at_row).pack(fill="x", pady=(8, 0))
        self.root.update_idletasks()

    def _update_warn_hint(self) -> None:
        secs = self._cfg_int("warn_before_seconds", 300, 0)
        self.warn_hint_var.set(
            f"提前 {secs // 60} 分钟" if secs >= 60
            else (f"提前 {secs} 秒" if secs else "未设置提醒时间")
        )

    # ------------------------------------------------------------------ 后台轮询：状态行 + 统计 + 守护
    def _bg_poll(self) -> None:
        now_m = time.monotonic()
        dt_s = min(5.0, max(0.0, now_m - self._last_stats_ts))
        self._last_stats_ts = now_m

        table = process_table()
        targets = self.resolve_targets()
        if not targets:
            self.proc_var.set("未选择目标")
            self.pdot.itemconfigure(self.pdot_item, fill=TH.dim)
        else:
            alive = [t for t in targets if t.strip().lower() in table]
            name = ", ".join(targets[:2])
            if alive:
                self.proc_var.set(f"{name} · 运行中")
                self.pdot.itemconfigure(self.pdot_item, fill=TH.green)
            else:
                self.proc_var.set(f"{name} · 未运行")
                self.pdot.itemconfigure(self.pdot_item, fill=TH.dim)

        self.quota_var.set(f"今日顺延 {self.quota_left()} / {self.quota_total()}")

        # 统计已启用游戏的活跃游玩时长 + 守护模式检测新启动
        egames = enabled_games(self.cfg)
        currently_running: set[str] = set()
        newly_launched: dict | None = None
        for g in egames:
            proc = str(g.get("process", "")).strip()
            low = proc.lower()
            if not low:
                continue
            if low in table:
                currently_running.add(low)
                if dt_s > 0:
                    exp = target_exe_path(g)
                    act = window_activity([proc], fg_pause=False, expected_exe=exp)
                    if act == "active":
                        self.stats.add_seconds(g.get("name") or proc, dt_s)
                if low not in self._known_running and low not in self._ignored_procs:
                    if newly_launched is None:
                        newly_launched = g

        # 已退出的进程从忽略集合中清除，下次重新打开仍可提示
        exited = self._known_running - currently_running
        if exited:
            self._ignored_procs -= exited
        self._known_running = currently_running

        if now_m - self._last_stats_flush >= 30.0:
            self.stats.save()
            self._last_stats_flush = now_m
            self.refresh_today_hint()

        # 守护模式：检测到新启动且当前未在计时、也没有正在弹出的提示窗
        if (self.cfg.get("watch_enabled") and newly_launched is not None
                and not self.st.running and self._watch_prompt_win is None):
            self._prompt_watch_start(newly_launched)

        self._update_tray_tip()
        self._bg_after = self.root.after(BG_POLL_MS, self._bg_poll)

    def _prompt_watch_start(self, game_entry: dict) -> None:
        proc_low = str(game_entry.get("process", "")).strip().lower()
        secs = self._current_preset_seconds()
        preset_text = f"倒计时 {human(secs)}" if self.mode.get() == "dur" else f"到点 {self.at_var.get().strip() or '未设'}"
        limit_m = self._cfg_int("daily_limit_minutes", 0, 0)
        limit_note = ""
        if limit_m > 0:
            rem = self.stats.remaining_daily_seconds(limit_m) or 0.0
            if rem <= 0:
                limit_note = f"⚠ 今日已达每日上限（{limit_m} 分钟）"
            elif self.mode.get() == "dur" and rem < secs:
                limit_note = f"今日剩余上限 {format_minutes(rem)}，开始时将自动截断"

        def _on_start():
            self._watch_prompt_win = None
            self._ignored_procs.add(proc_low)
            lbl = self._label_of(game_entry)
            if lbl in self.labels:
                self.game_var.set(lbl)
                self.on_pick()
            self.show_window()
            self.start()

        def _on_ignore():
            self._watch_prompt_win = None
            self._ignored_procs.add(proc_low)
            self.ui_log(f"守护提示：已忽略本次 {game_entry.get('name', proc_low)}")

        self._watch_prompt_win = show_watch_prompt_dialog(
            self, game_entry, preset_text, limit_note, _on_start, _on_ignore,
        )

    def _current_preset_seconds(self) -> int:
        try:
            return (
                int(self.h_var.get() or 0) * 3600
                + int(self.m_var.get() or 0) * 60
                + int(self.s_var.get() or 0)
            )
        except ValueError:
            return 0

    # ------------------------------------------------------------------ 计时状态机
    def reset_to_idle(self, reason: str, notice: str = "") -> None:
        st = self.st
        if st.after_id:
            try:
                self.root.after_cancel(st.after_id)
            except Exception:  # noqa: BLE001
                pass
            st.after_id = None
        st.running = False
        st.fired = False
        st.paused = False
        st.manual_paused = False
        st.warned = False
        st.pause_remain = 0.0
        st.pause_reason = ""
        st.seen_target = False
        st.min_hits = 0
        self.clock_var.set("00:00")
        self.clock_lbl.configure(fg=TH.dim)
        self.hero.draw(0.0, TH.accent)
        self.set_primary(False)
        self.refresh_today_hint()
        self.set_status(reason, TH.muted)
        if notice:
            self.flash_notice(notice, "warn")
        self._update_tray_tip()

    def toggle_manual_pause(self) -> None:
        st = self.st
        if not st.running:
            return
        now = time.time()
        if st.paused:
            st.paused = False
            st.manual_paused = False
            st.min_hits = 0
            st.deadline = now + st.pause_remain
            self.btn_pause.set_text("暂停")
            self.set_status("计时中", TH.accent)
            self.clock_lbl.configure(fg=TH.accent)
            self.hero_sub_var.set(
                "结束于 " + dt.datetime.fromtimestamp(st.deadline).strftime("%H:%M:%S")
            )
            self.ui_log(f"=== 手动恢复：剩余 {human(st.pause_remain)} ===")
        else:
            st.paused = True
            st.manual_paused = True
            st.pause_remain = max(0.0, st.deadline - now)
            st.pause_reason = "manual"
            self.btn_pause.set_text("继续")
            self.set_status("已暂停（手动）", TH.amber)
            self.clock_lbl.configure(fg=TH.amber)
            self.clock_var.set(human(st.pause_remain))
            total = st.total or 1.0
            self.hero.draw(1 - st.pause_remain / total, TH.amber)
            self.hero_sub_var.set("已手动暂停 · 点继续恢复")
            self.ui_log(f"=== 手动暂停：剩余 {human(st.pause_remain)} ===")
        self._update_tray_tip()

    def tick(self) -> None:
        st = self.st
        if not st.running:
            return
        now = time.time()

        # 呼吸状态点动画
        self._pulse_step = (self._pulse_step + 1) % 16
        if not st.paused:
            base_col = TH.amber if st.warned else TH.accent
            t = abs(self._pulse_step - 8) / 8.0 * 0.45
            self.dot.itemconfigure(self.dot_item, fill=blend(base_col, TH.card2, t))

        if now - st.last_win >= WIN_CHECK_S:
            st.last_win = now
            pause_mode = self.pause_var.get()
            pause_on = pause_mode != "off"
            targets = self.resolve_targets()
            cur_entry = self.current_game_entry()
            exp_exe = target_exe_path(cur_entry) if cur_entry and len(targets) == 1 else None
            act = window_activity(targets, fg_pause=(pause_mode == "away"), expected_exe=exp_exe)
            if act != "missing":
                st.seen_target = True
            if act in ("minimized", "hidden", "away"):
                st.min_hits += 1
            else:
                st.min_hits = 0

            if act == "missing" and st.seen_target:
                left = max(0.0, st.pause_remain if st.paused else st.deadline - now)
                self.ui_log(f"=== 目标进程已退出，倒计时归零（原剩余 {human(left)}）===")
                self.reset_to_idle("目标已退出，已归零", "目标已退出，倒计时已归零")
                return

            if not st.manual_paused:
                pause_label = {
                    "minimized": "窗口最小化",
                    "hidden": "无可见窗口",
                    "away": "已切到后台",
                }

                def resume(why: str) -> None:
                    st.paused = False
                    st.min_hits = 0
                    st.deadline = now + st.pause_remain
                    self.btn_pause.set_text("暂停")
                    self.set_status("计时中", TH.accent)
                    self.clock_lbl.configure(fg=TH.accent)
                    self.hero_sub_var.set(
                        "结束于 " + dt.datetime.fromtimestamp(st.deadline).strftime("%H:%M:%S")
                    )
                    self.ui_log(f"=== 自动恢复（{why}）：剩余 {human(st.pause_remain)} ===")

                if st.paused and not pause_on:
                    resume("暂停已关闭")
                elif (pause_on and act in pause_label
                        and not st.paused and st.min_hits >= 2):
                    st.paused = True
                    st.pause_remain = max(0.0, st.deadline - now)
                    st.pause_reason = act
                    self.btn_pause.set_text("继续")
                    self.set_status(f"已暂停（{pause_label[act]}）", TH.amber)
                    self.clock_lbl.configure(fg=TH.amber)
                    self.clock_var.set(human(st.pause_remain))
                    total = st.total or 1.0
                    self.hero.draw(1 - st.pause_remain / total, TH.amber)
                    self.hero_sub_var.set(
                        "暂停中 · 窗口恢复后继续" if act != "away" else "暂停中 · 切回游戏后继续"
                    )
                    self.ui_log(f"=== 自动暂停（{act}）：剩余 {human(st.pause_remain)} ===")
                elif st.paused and act == "active":
                    resume("窗口回到前台")

        if st.paused:
            self.clock_var.set(human(st.pause_remain))
            st.after_id = self.root.after(TICK_MS, self.tick)
            return

        remaining = st.deadline - time.time()
        warn_at = self._cfg_int("warn_before_seconds", 300, 0) if self.warn_var.get() else 0
        if warn_at and not st.warned and remaining <= warn_at:
            st.warned = True
            self.set_status("预警", TH.amber)
            self.clock_lbl.configure(fg=TH.amber)
            self.hero.draw(1 - remaining / st.total if st.total else 0, TH.amber)
            self.hero_sub_var.set("就要到点了，准备收尾")
            self.flash_notice(f"还有 {human(remaining)}，准备收尾", "warn")
            try:
                if IS_WIN:
                    import winsound
                    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            except Exception:  # noqa: BLE001
                pass

        if remaining <= 0:
            self.fire()
            return
        self.clock_var.set(human(remaining))
        if st.total > 0:
            self.hero.draw(1 - remaining / st.total, TH.amber if st.warned else TH.accent)
        st.after_id = self.root.after(TICK_MS, self.tick)

    def fire(self) -> None:
        st = self.st
        st.fired = True
        st.running = False
        st.paused = False
        st.manual_paused = False
        if st.after_id:
            try:
                self.root.after_cancel(st.after_id)
            except Exception:  # noqa: BLE001
                pass
            st.after_id = None
        self.clock_var.set("00:00")
        self.hero.draw(1.0, TH.red)
        self.clock_lbl.configure(fg=TH.red)
        self.set_primary(False)
        self.set_status("时间到", TH.red)
        self.hero_sub_var.set("正在处理…")
        self._update_tray_tip()
        show_alert_dialog(self, self.resolve_targets(), self.dry_var.get())

    def apply_postpone(self, minutes: int, dry: bool) -> None:
        """顺延回调（修复旧版顺延后主按钮未切回'取消'的 Bug）。"""
        remain = self.quota_left() if dry else self.use_quota()
        extra = max(1, minutes) * 60
        self.st.deadline = time.time() + extra
        self.st.total = max(self.st.total, float(extra)) + extra
        self.st.warned = False
        self.st.fired = False
        self.st.paused = False
        self.st.manual_paused = False
        self.st.running = True
        self.set_primary(True)
        self.clock_lbl.configure(fg=TH.accent)
        self.set_status(f"已顺延 {minutes} 分钟（剩 {remain} 次）", TH.amber)
        self.hero_sub_var.set(
            "结束于 " + dt.datetime.fromtimestamp(self.st.deadline).strftime("%H:%M:%S")
        )
        self.flash_notice(f"已顺延 {minutes} 分钟，到点会再提醒一次", "warn")
        self.ui_log(f"--- 顺延 {minutes} 分钟，今日剩余 {remain} 次 ---")
        self.quota_var.set(f"今日顺延 {self.quota_left()} / {self.quota_total()}")
        self.tick()

    def start(self) -> None:
        st = self.st
        if st.running:
            return
        targets = self.resolve_targets()
        if not targets:
            self.flash_notice("请先选择游戏，或填写自定义进程名", "error")
            return
        try:
            if self.mode.get() == "at":
                at_txt = self.at_var.get().strip()
                if not at_txt:
                    self.flash_notice("请填写到点时间（HH:MM）", "error")
                    return
                deadline = deadline_from_args(None, None, at_txt)
            else:
                seconds = self._current_preset_seconds()
                if seconds <= 0:
                    self.flash_notice("倒计时需要大于 0", "error")
                    return
                # 检查每日上限：若剩余额度更短，自动截断并提示
                limit_m = self._cfg_int("daily_limit_minutes", 0, 0)
                if limit_m > 0:
                    rem = self.stats.remaining_daily_seconds(limit_m)
                    if rem is not None and rem <= 0:
                        self.flash_notice(
                            f"今日已达每日上限（{limit_m} 分钟），仍将按设定计时", "warn"
                        )
                    elif rem is not None and rem < seconds:
                        seconds = max(10, int(rem))
                        self.flash_notice(
                            f"按今日剩余上限自动调整为 {format_minutes(seconds)}", "warn"
                        )
                deadline = time.time() + seconds
        except (ValueError, SystemExit) as exc:
            self.flash_notice(f"时间格式不对：{exc}", "error")
            return

        st.deadline = deadline
        st.fired = False
        st.warned = False
        st.running = True
        st.total = max(1.0, deadline - time.time())
        st.paused = False
        st.manual_paused = False
        st.pause_remain = 0.0
        st.pause_reason = ""
        st.last_win = 0.0
        st.seen_target = False
        st.min_hits = 0
        self.save_last()
        self.set_primary(True)
        self.clock_lbl.configure(fg=TH.accent)
        self.set_status("计时中", TH.accent)
        self.hero.draw(0.0, TH.accent)
        self.hero_sub_var.set(
            "结束于 " + dt.datetime.fromtimestamp(deadline).strftime("%H:%M:%S")
        )
        self.ui_log(
            f"=== 开始：{', '.join(targets)} → "
            f"{dt.datetime.fromtimestamp(deadline):%H:%M:%S}"
            f"{'（演练）' if self.dry_var.get() else ''} ==="
        )
        self._update_tray_tip()
        self.tick()

    def stop(self) -> None:
        st = self.st
        if st.after_id:
            try:
                self.root.after_cancel(st.after_id)
            except Exception:  # noqa: BLE001
                pass
            st.after_id = None
        was_running = st.running
        st.running = False
        st.fired = False
        st.paused = False
        st.manual_paused = False
        st.pause_remain = 0.0
        self.set_primary(False)
        self.clock_var.set("00:00")
        self.clock_lbl.configure(fg=TH.dim)
        self.hero.draw(0.0, TH.accent)
        self.set_status("已取消" if was_running else "就绪")
        self.refresh_today_hint()
        if was_running:
            self.ui_log("=== 已取消，未关闭任何进程 ===")
        self._update_tray_tip()

    def on_primary(self) -> None:
        if self.st.running:
            self.stop()
        else:
            self.start()

    def _on_close(self) -> None:
        # 计时中或开启了守护模式 → 收进托盘不退出；否则直接退出
        should_hide = (
            (self.st.running or bool(self.cfg.get("watch_enabled")))
            and self.tray is not None
            and self.tray.available
        )
        if should_hide:
            self.hide_to_tray()
            return
        self.quit_app()

    def quit_app(self) -> None:
        self.stats.save(force=True)
        self.stop()
        if self.tray:
            self.tray.stop()
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def run_kill(self, targets: list[str], dry: bool) -> None:
        """在后台线程执行终止，日志与状态更新全部安全切回 Tk 主线程。"""
        entries = self.resolve_target_entries(targets)

        def safe_sink(line: str) -> None:
            try:
                self.root.after(0, lambda l=line: self.ui_log(l))
            except Exception:  # noqa: BLE001
                pass

        def worker() -> None:
            kill_targets(targets, self.cfg, dry_run=dry, sink=safe_sink, entries=entries)
            try:
                self.root.after(
                    0,
                    lambda: (
                        self.set_status(
                            "演练完成（未关闭）" if dry else "已执行",
                            TH.green if dry else TH.red,
                        ),
                        self.refresh_today_hint(),
                    ),
                )
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------ 持久化
    def save_last(self) -> None:
        d = read_state()
        pause = self.pause_var.get()
        d["last"] = {
            "mode": self.mode.get(),
            "h": str(self.h_var.get()).strip(),
            "m": str(self.m_var.get()).strip(),
            "s": str(self.s_var.get()).strip(),
            "at": self.at_var.get().strip(),
            "dry": bool(self.dry_var.get()),
            "warn": bool(self.warn_var.get()),
            "pause": pause,
            "win_pause": pause != "off",
            "fg_pause": pause == "away",
            "target": self.game_var.get() if self.game_var.get() != self.CUSTOM else "",
            "custom": self.custom_var.get().strip(),
        }
        write_state(d)

    def restore_last(self) -> str:
        last = read_state().get("last")
        if not isinstance(last, dict):
            if self.labels:
                self.game_var.set(self.labels[0])
                self.on_pick()
            return ""
        if last.get("mode") in ("dur", "at"):
            self.mode.set(last["mode"])
        for var, key in ((self.h_var, "h"), (self.m_var, "m"), (self.s_var, "s")):
            val = str(last.get(key, "")).strip()
            if val.isdigit():
                var.set(val)
        if isinstance(last.get("at"), str):
            self.at_var.set(last["at"])
        self.dry_var.set(bool(last.get("dry", False)))
        self.warn_var.set(bool(last.get("warn", True)))
        pause = last.get("pause")
        if pause not in ("off", "min", "away"):
            pause = (
                "away" if last.get("fg_pause")
                else ("min" if last.get("win_pause", True) else "off")
            )
        self.pause_var.set(pause)
        target = last.get("target")
        if isinstance(target, str) and target in self.labels:
            self.game_var.set(target)
        elif last.get("custom"):
            self.game_var.set(self.CUSTOM)
            self.custom_var.set(str(last["custom"]))
        elif self.labels:
            self.game_var.set(self.labels[0])
        self.on_pick()
        self.sync_mode()
        if self.mode.get() == "dur":
            secs = self._current_preset_seconds()
            return f"倒计时 {human(secs)}" if secs > 0 else ""
        return f"到点 {self.at_var.get().strip()}" if self.at_var.get().strip() else ""

    # ------------------------------------------------------------------ 折叠日志 & 设置
    def toggle_log(self) -> None:
        if self.log_wrap.winfo_manager():
            self.log_wrap.pack_forget()
            self.btn_log.set_text("日志 ▾")
        else:
            self.log_wrap.pack(fill="x", pady=(10, 0))
            self.btn_log.set_text("日志 ▴")
        self.root.update_idletasks()

    def open_settings(self, initial_tab: str = "general") -> SettingsWindow:
        if self._settings_win is not None:
            try:
                if self._settings_win.win.winfo_exists():
                    self._settings_win.tab_var.set(initial_tab)
                    self._settings_win._switch_tab()
                    self._settings_win.win.lift()
                    self._settings_win.win.focus_force()
                    return self._settings_win
            except Exception:  # noqa: BLE001
                self._settings_win = None
        self._settings_win = SettingsWindow(self, initial_tab=initial_tab)
        return self._settings_win

    def on_config_saved(self, ok: bool) -> None:
        self._reload_combo_and_select()
        self._update_warn_hint()
        self._notice_reset()
        self.quota_var.set(f"今日顺延 {self.quota_left()} / {self.quota_total()}")
        self.refresh_today_hint()
        self.flash_notice(
            "设置已保存，立即生效" if ok else "保存失败，检查文件权限",
            "ok" if ok else "error",
        )
        self.ui_log(
            f"=== 设置：提前 {self.cfg['warn_before_seconds'] // 60} 分 / "
            f"锁定 {self.cfg['alert_lock_seconds']} 秒 / "
            f"顺延 {self.cfg['postpone_per_day']} 次×{self.cfg.get('postpone_minutes', 5)} 分 / "
            f"每日上限 {self.cfg.get('daily_limit_minutes', 0)} 分 / {self.cfg['kill_mode']} ==="
        )


def _loop(root) -> int:
    root.mainloop()
    return 0


def main_gui(start_minimized: bool = False,
             single_instance: bool = True,
             enable_tray: bool = True) -> int:
    import tkinter as tk
    from tkinter import ttk

    lock = SingleInstanceLock() if single_instance else None
    if lock is not None and not lock.acquire():
        focus_existing_window()
        return 0

    cfg = load_config()
    if IS_WIN:
        try:
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:  # noqa: BLE001
                ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass

    root = tk.Tk()
    root.title("GraceExit · 定时关游戏")
    root.configure(bg=TH.bg)
    root.resizable(False, False)
    app = GraceExitApp(root, cfg, tk, ttk, enable_tray=enable_tray)
    root._app = app
    apply_dark_chrome(root)
    if start_minimized and app.tray and app.tray.available:
        root.withdraw()
    try:
        return _loop(root)
    finally:
        if lock is not None:
            lock.release()
