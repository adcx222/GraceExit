# -*- coding: utf-8 -*-
"""窗口状态诊断器：把目标进程每个顶层窗口的四路信号打出来，直接看结论。

用法：
    python diag_window.py MyGame.exe
    python diag_window.py            # 不带参数时诊断 games.json 里启用的目标

什么时候用：插件该暂停却没暂停（或该恢复没恢复）时，把游戏最小化后跑一次，
把输出发我。它会告诉你到底是"哪个窗口"把结论拉成了 active。
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
from ctypes import wintypes

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

IS_WIN = os.name == "nt"


def main() -> int:
    if not IS_WIN:
        print("仅 Windows 可用")
        return 1
    targets = [a for a in sys.argv[1:] if not a.startswith("-")]
    if not targets:
        cfg_path = os.path.join(APP_DIR, "games.json")
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            targets = [g["process"] for g in cfg.get("games", [])
                       if g.get("enabled") and g.get("process")]
        except Exception as exc:  # noqa: BLE001
            print("读 games.json 失败：", exc)
    if not targets:
        print("没有目标进程名。用法：python diag_window.py <进程名>")
        return 2

    from graceexit.process import pids_by_name

    print("目标进程:", ", ".join(targets))
    pids = pids_by_name(targets)
    print("命中 PID:", sorted(pids) or "（无 → 判定 missing）")
    if not pids:
        return 0

    user32 = ctypes.windll.user32
    try:
        dwmapi = ctypes.windll.dwmapi
    except OSError:
        dwmapi = None

    class WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT),
                    ("showCmd", wintypes.UINT),
                    ("ptMinPosition", wintypes.POINT),
                    ("ptMaxPosition", wintypes.POINT),
                    ("rcNormalPosition", wintypes.RECT)]

    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    fg = user32.GetForegroundWindow()
    rows = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, _l):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in pids:
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        place = WINDOWPLACEMENT()
        place.length = ctypes.sizeof(WINDOWPLACEMENT)
        okp = user32.GetWindowPlacement(hwnd, ctypes.byref(place))
        normal = place.rcNormalPosition if okp else rect
        cloaked = 0
        if dwmapi is not None:
            flag = wintypes.DWORD(0)
            try:
                if dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(flag),
                                                ctypes.sizeof(flag)) == 0:
                    cloaked = flag.value
            except Exception:  # noqa: BLE001
                pass
        style = user32.GetWindowLongW(hwnd, -16)
        rows.append({
            "hwnd": hwnd, "pid": pid.value, "title": buf.value,
            "visible": bool(user32.IsWindowVisible(hwnd)),
            "iconic": bool(user32.IsIconic(hwnd)),
            "showCmd": place.showCmd if okp else -1,
            "WS_MINIMIZE": bool(style & 0x20000000),
            "cloaked": cloaked,
            "rect": (rect.left, rect.top, rect.right, rect.bottom),
            "area": max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top),
            "normal_area": (max(0, normal.right - normal.left)
                            * max(0, normal.bottom - normal.top)),
            "foreground": hwnd == fg,
        })
        return True

    user32.EnumWindows(enum_proc(_cb), 0)
    print(f"虚拟桌面: {vx},{vy} {vw}x{vh}")
    print(f"顶层窗口数: {len(rows)}\n")
    for i, r in enumerate(rows, 1):
        print(f"[{i}] hwnd={r['hwnd']} pid={r['pid']} title={r['title']!r}")
        print(f"    visible={r['visible']} iconic={r['iconic']} "
              f"showCmd={r['showCmd']} WS_MINIMIZE={r['WS_MINIMIZE']} "
              f"cloaked={r['cloaked']} foreground={r['foreground']}")
        print(f"    rect={r['rect']} area={r['area']} normal_area={r['normal_area']}")

    print("\n结论:")
    for fg_pause in (False, True):
        act = gt._window_activity(targets, fg_pause=fg_pause)
        tag = "（切后台也算离开）" if fg_pause else "（只看最小化/隐藏）"
        print(f"  fg_pause={fg_pause} -> {act} {tag}")

    # 给出"是谁在拖后腿"的提示
    visible = [r for r in rows if r["visible"]]
    titled = [r for r in visible if r["title"]]
    pool = titled or visible
    if pool:
        main = max(pool, key=lambda r: (r["normal_area"], r["area"]))
        print(f"  被判为主窗口: hwnd={main['hwnd']} title={main['title']!r} "
              f"normal_area={main['normal_area']}")
        others = [r for r in visible if r is not main]
        if others:
            print("  其它可见窗口（正常情况下不该影响结论，但旧版会被它们拉成 active）:")
            for r in others:
                print(f"    hwnd={r['hwnd']} title={r['title']!r} "
                      f"iconic={r['iconic']} area={r['area']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
