"""Win32 窗口活跃状态四路判定与可见应用窗口枚举。"""

from __future__ import annotations

import os

from .config import IS_WIN
from .process import get_process_exe_path, pids_by_name, process_table

_WIN_API: dict = {}

# 选取"运行中窗口"时排除的系统壳与工具进程
_IGNORED_WINDOW_PROCS = {
    "explorer.exe", "shellexperiencehost.exe", "searchhost.exe",
    "startmenuexperiencehost.exe", "textinputhost.exe", "applicationframehost.exe",
    "systemsettings.exe", "lockapp.exe", "dwm.exe", "taskmgr.exe",
    "python.exe", "pythonw.exe",
}


def _win_api() -> dict:
    if _WIN_API:
        return _WIN_API
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    try:
        dwmapi = ctypes.windll.dwmapi
    except OSError:
        dwmapi = None

    class WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.UINT),
            ("flags", wintypes.UINT),
            ("showCmd", wintypes.UINT),
            ("ptMinPosition", wintypes.POINT),
            ("ptMaxPosition", wintypes.POINT),
            ("rcNormalPosition", wintypes.RECT),
        ]

    _WIN_API.update(
        user32=user32,
        dwmapi=dwmapi,
        WINDOWPLACEMENT=WINDOWPLACEMENT,
        enum_proc=ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM),
        wintypes=wintypes,
        ctypes=ctypes,
    )
    return _WIN_API


def window_activity(targets, fg_pause: bool = False,
                    expected_exe: str | None = None) -> str:
    """判定目标进程的主窗口活跃状态：active / minimized / hidden / away / missing。"""
    if not IS_WIN:
        return "active"

    pids = pids_by_name(targets, expected_exe=expected_exe)
    if not pids:
        return "missing"

    api = _win_api()
    user32, dwmapi = api["user32"], api["dwmapi"]
    wintypes, ctypes = api["wintypes"], api["ctypes"]
    WINDOWPLACEMENT = api["WINDOWPLACEMENT"]

    SW_SHOWMINIMIZED, SW_SHOWMINNOACTIVE = 2, 7
    WS_MINIMIZE, GWL_STYLE, DWMWA_CLOAKED = 0x20000000, -16, 14
    foreground = user32.GetForegroundWindow()
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    wins = []
    enum_proc = api["enum_proc"]

    def _cb(hwnd, _lparam):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in pids or not user32.IsWindowVisible(hwnd):
            return True
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        place = WINDOWPLACEMENT()
        place.length = ctypes.sizeof(WINDOWPLACEMENT)
        if not user32.GetWindowPlacement(hwnd, ctypes.byref(place)):
            place = None
        normal = place.rcNormalPosition if place else rect
        cloaked = False
        if dwmapi is not None:
            flag = wintypes.DWORD(0)
            try:
                if dwmapi.DwmGetWindowAttribute(
                    hwnd, DWMWA_CLOAKED, ctypes.byref(flag), ctypes.sizeof(flag)
                ) == 0:
                    cloaked = flag.value != 0
            except Exception:  # noqa: BLE001
                cloaked = False
        offscreen = (
            rect.right <= vx or rect.left >= vx + vw
            or rect.bottom <= vy or rect.top >= vy + vh
        )
        wins.append({
            "titled": user32.GetWindowTextLengthW(hwnd) > 0,
            "iconic": bool(user32.IsIconic(hwnd)),
            "show": place.showCmd if place else 0,
            "style_min": bool(user32.GetWindowLongW(hwnd, GWL_STYLE) & WS_MINIMIZE),
            "cloaked": cloaked,
            "offscreen": offscreen,
            "area": max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top),
            "normal_area": (
                max(0, normal.right - normal.left)
                * max(0, normal.bottom - normal.top)
            ),
            "fg": hwnd == foreground,
        })
        return True

    user32.EnumWindows(enum_proc(_cb), 0)
    if not wins:
        return "hidden"

    pool = [w for w in wins if w["titled"]] or wins
    main = max(pool, key=lambda w: (w["normal_area"], w["area"]))
    if (main["iconic"]
            or main["show"] in (SW_SHOWMINIMIZED, SW_SHOWMINNOACTIVE)
            or main["style_min"]):
        return "minimized"
    if main["cloaked"] or main["area"] <= 0 or main["offscreen"]:
        return "hidden"
    if fg_pause and not main["fg"]:
        return "away"
    return "active"


def list_visible_app_windows() -> list[dict]:
    """枚举当前可见的顶层应用窗口，用于"从运行中窗口一键选取目标"。"""
    if not IS_WIN:
        return []

    api = _win_api()
    user32, dwmapi = api["user32"], api["dwmapi"]
    wintypes, ctypes = api["wintypes"], api["ctypes"]
    enum_proc = api["enum_proc"]

    # 建立 pid -> 进程名反查表
    pid_to_proc: dict[int, str] = {}
    for pname, pids in process_table(0.0).items():
        for pid in pids:
            pid_to_proc[pid] = pname

    my_pid = os.getpid()
    seen_procs: dict[str, dict] = {}

    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        pid_v = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_v))
        pid = int(pid_v.value)
        if pid == my_pid:
            return True
        if dwmapi is not None:
            flag = wintypes.DWORD(0)
            try:
                if dwmapi.DwmGetWindowAttribute(
                    hwnd, 14, ctypes.byref(flag), ctypes.sizeof(flag)
                ) == 0 and flag.value != 0:
                    return True
            except Exception:  # noqa: BLE001
                pass
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
        if area < 10000:  # 跳过极小的浮标/工具条窗口
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value.strip()
        if not title:
            return True

        exe_path = get_process_exe_path(pid)
        proc = os.path.basename(exe_path) if exe_path else pid_to_proc.get(pid, "")
        if not proc or proc.lower() in _IGNORED_WINDOW_PROCS:
            return True

        key = (exe_path or proc).lower()
        prev = seen_procs.get(key)
        if prev is None or area > prev["area"]:
            seen_procs[key] = {
                "title": title,
                "process": proc,
                "exe_path": exe_path or "",
                "root_dir": os.path.dirname(exe_path) if exe_path else "",
                "exe_rel_path": os.path.basename(exe_path) if exe_path else "",
                "pid": pid,
                "area": area,
            }
        return True

    user32.EnumWindows(enum_proc(_cb), 0)
    return sorted(seen_procs.values(), key=lambda x: (-x["area"], x["title"].lower()))
