"""命令行入口与时间工具函数。"""

from __future__ import annotations

import argparse
import datetime as dt
import time

from .config import (
    IS_WIN,
    add_game_from_dir,
    configure_stdio,
    enabled_targets,
    find_game_entry,
    load_config,
    log,
)
from .process import kill_targets, list_processes


def deadline_from_args(seconds: float | None, minutes: float | None,
                       at_time: str | None) -> float:
    now = time.time()
    if at_time:
        parts = at_time.strip().split(":")
        if len(parts) != 2:
            raise ValueError("到点时间需要是 HH:MM 格式")
        hh, mm = int(parts[0]), int(parts[1])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError("小时需 0-23，分钟需 0-59")
        target = dt.datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
        if target.timestamp() <= now:
            target += dt.timedelta(days=1)
        return target.timestamp()
    total = 0.0
    if seconds:
        total += float(seconds)
    if minutes:
        total += float(minutes) * 60
    if total <= 0:
        raise SystemExit("需要给出 --seconds / --minutes / --at 之一，或使用图形界面")
    return now + total


def human(sec: float) -> str:
    sec = max(0, int(round(sec)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def cmd_list_procs() -> None:
    names = sorted(list_processes())
    print(f"当前进程数：{len(names)}")
    for n in names:
        print(n)


def cmd_list_targets(cfg: dict) -> None:
    running = list_processes()
    print(f"{'状态':<8}{'进程名':<28}{'显示名'}")
    print("-" * 70)
    for g in cfg.get("games", []):
        if not isinstance(g, dict):
            continue
        proc = str(g.get("process", ""))
        flag = "运行中" if proc.lower() in running else "未运行"
        print(f"{flag:<8}{proc:<28}{g.get('name', '')}")


def cmd_run(targets: list[str], deadline: float, cfg: dict,
            assume_yes: bool, dry_run: bool) -> int:
    if not targets:
        print("没有可用目标进程，检查 games.json 或使用 --game 指定")
        return 2

    warn_before = int(cfg.get("warn_before_seconds", 60) or 0)
    entries = {}
    for t in targets:
        ent = find_game_entry(cfg, t)
        if ent:
            entries[t.strip().lower()] = ent

    log(f"目标进程：{', '.join(targets)}")
    log(f"触发时间：{dt.datetime.fromtimestamp(deadline):%Y-%m-%d %H:%M:%S}"
        f"（剩余 {human(deadline - time.time())}）")

    if not assume_yes:
        print("到点后会强制关闭上述进程。加 --yes 参数可跳过此确认，或按 Ctrl+C 取消。")
        try:
            input("按回车确认开始倒计时…")
        except (EOFError, KeyboardInterrupt):
            print("\n已取消")
            return 1

    warned = False
    try:
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            if warn_before and not warned and remaining <= warn_before:
                warned = True
                log(f"还有 {human(remaining)}，即将关闭游戏")
                if IS_WIN and not dry_run:
                    try:
                        import winsound
                        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                    except Exception:  # noqa: BLE001
                        pass
            if int(remaining) % 10 == 0:
                print(f"\r剩余 {human(remaining)}  ", end="", flush=True)
            time.sleep(0.5)
        print()
        log("时间到，开始执行关闭")
        kill_targets(targets, cfg, dry_run=dry_run, entries=entries)
        return 0
    except KeyboardInterrupt:
        print("\n已取消计时，未关闭任何进程")
        return 1


def main(argv=None) -> int:
    configure_stdio()
    ap = argparse.ArgumentParser(description="GraceExit：定时到点强制关闭指定游戏")
    ap.add_argument("--gui", action="store_true", help="强制打开图形界面")
    ap.add_argument("--minimized", action="store_true", help="启动后直接收进系统托盘")
    ap.add_argument("--list", action="store_true", help="列出配置目标及其运行状态")
    ap.add_argument("--list-procs", action="store_true", help="列出全部进程名")
    ap.add_argument("--game", action="append", default=[],
                    help="进程名，可重复；不填则用 games.json 中 enabled 的条目")
    ap.add_argument("--dir", action="append", default=[], dest="dirs",
                    help="游戏根目录，自动识别主进程并加入配置；可重复")
    ap.add_argument("--seconds", type=float, help="多少秒后触发")
    ap.add_argument("--minutes", type=float, help="多少分钟后触发")
    ap.add_argument("--at", help="到点时间，格式 HH:MM")
    ap.add_argument("--dry-run", action="store_true", help="演练模式，不真的关进程")
    ap.add_argument("--yes", action="store_true", help="跳过确认")
    args = ap.parse_args(argv)

    cfg = load_config()

    detected_procs: list[str] = []
    if args.dirs:
        for d in args.dirs:
            res = add_game_from_dir(cfg, d)
            if not res.get("ok"):
                print(f"[识别失败] {d}：{res.get('reason')}")
                continue
            det = res["detect"]
            detected_procs.append(det["process"])
            print(f"[已识别] {det['name']}  →  {det['process']}"
                  f"  （引擎 {det['engine'] or '未知'}，置信 {det['confidence']}"
                  f"/{det['score']} 分）")
            if det["confidence"] == "low":
                print("         ⚠ 置信度低，建议人工核对进程名")
        cfg = load_config()

    if args.list_procs:
        cmd_list_procs()
        return 0
    if args.list:
        cmd_list_targets(cfg)
        return 0

    use_gui = args.gui or args.minimized or (
        not args.game and not detected_procs
        and not (args.seconds or args.minutes or args.at)
    )
    if use_gui:
        try:
            from .ui.app import main_gui
            return main_gui(start_minimized=args.minimized or bool(cfg.get("start_minimized")))
        except Exception as exc:  # noqa: BLE001
            log(f"图形界面启动失败（{type(exc).__name__}: {exc}）")
            return 1

    targets = (
        [g.strip() for g in args.game if g.strip()]
        or detected_procs
        or enabled_targets(cfg)
    )
    deadline = deadline_from_args(args.seconds, args.minutes, args.at)
    return cmd_run(targets, deadline, cfg, args.yes, args.dry_run)
