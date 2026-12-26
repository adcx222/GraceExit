"""Windows 系统集成：单实例互斥锁、唤醒已有窗口、纯 winreg 开机自启。"""

from __future__ import annotations

import os
import sys

from .config import IS_WIN, PROJECT_DIR

MUTEX_NAME = "Local\\GRACEEXIT_SingleInstance_v4"
RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "GraceExit"
WINDOW_TITLE_PREFIX = "GraceExit"


class SingleInstanceLock:
    """进程级单实例互斥锁（Windows 用 CreateMutexW，其它平台退化为空实现）。"""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self._name = name
        self._handle = None
        self.already_running = False

    def acquire(self) -> bool:
        if not IS_WIN:
            return True
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateMutexW.restype = wintypes.HANDLE
            k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            handle = k32.CreateMutexW(None, False, self._name)
            err = ctypes.get_last_error()
            ERROR_ALREADY_EXISTS = 183
            if handle and err == ERROR_ALREADY_EXISTS:
                k32.CloseHandle(handle)
                self.already_running = True
                return False
            self._handle = handle
            return True
        except Exception:  # noqa: BLE001
            return True

    def release(self) -> None:
        if not IS_WIN or not self._handle:
            return
        try:
            import ctypes
            ctypes.WinDLL("kernel32").CloseHandle(self._handle)
        except Exception:  # noqa: BLE001
            pass
        self._handle = None


def focus_existing_window(title_prefix: str = WINDOW_TITLE_PREFIX) -> bool:
    """寻找并置顶已运行的 GraceExit 主窗口。"""
    if not IS_WIN:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        found = []
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd, _lparam):
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value.startswith(title_prefix):
                found.append(hwnd)
                return False
            return True

        user32.EnumWindows(enum_proc(_cb), 0)
        if not found:
            return False
        hwnd = found[0]
        SW_RESTORE = 9
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:  # noqa: BLE001
        return False


def _autostart_command() -> str:
    exe = sys.executable
    if IS_WIN and exe.lower().endswith("python.exe"):
        cand = exe[:-10] + "pythonw.exe"
        if os.path.exists(cand):
            exe = cand
    script = os.path.join(PROJECT_DIR, "game_timer.py")
    return f'"{exe}" "{script}" --minimized'


def is_autostart_enabled() -> bool:
    if not IS_WIN:
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return bool(str(val).strip())
    except OSError:
        return False


def set_autostart(enabled: bool) -> bool:
    if not IS_WIN:
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0,
                            winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, _autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
