"""纯 Win32 ctypes 系统托盘图标（零第三方依赖，支持悬停提示、左键唤起、右键菜单）。"""

from __future__ import annotations

import struct
import threading

from .config import IS_WIN


def _build_clock_icon_bytes() -> bytes:
    """生成 32×32 BGRA DIB 图标（表盘造型），供 CreateIconFromResourceEx 使用。"""
    w, h = 32, 32
    # BITMAPINFOHEADER (40 bytes): height = 2*h (XOR + AND mask)
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, w * h * 4, 0, 0, 0, 0)
    pixels = bytearray()
    # BMP 为自底向上存储
    for y in range(h - 1, -1, -1):
        for x in range(w):
            dx, dy = x - 15.5, y - 15.5
            d = (dx * dx + dy * dy) ** 0.5
            cx = min(max(x, 8), 23)
            cy = min(max(y, 8), 23)
            in_box = ((x - cx) ** 2 + (y - cy) ** 2) <= 52
            if not in_box:
                b, g, r, a = 0, 0, 0, 0
            elif 10.6 <= d <= 13.4:
                b, g, r, a = 0xFF, 0x8C, 0x5B, 255   # #5B8CFF
            elif abs(dx) <= 1.2 and -8.2 <= dy <= 0.6:
                b, g, r, a = 255, 255, 255, 255
            elif abs(dy) <= 1.2 and 0.0 <= dx <= 6.2:
                b, g, r, a = 255, 255, 255, 255
            elif d <= 2.2:
                b, g, r, a = 0xFF, 0xB8, 0x9B, 255   # #9BB8FF
            else:
                b, g, r, a = 0x35, 0x22, 0x16, 255   # #162235
            pixels.extend((b, g, r, a))
    # AND mask: 32 rows * 4 bytes = 128 zero bytes
    and_mask = b"\x00" * (h * 4)
    return header + bytes(pixels) + and_mask


class SystemTray:
    """运行在独立守护线程中的 Win32 原生系统托盘控制器。"""

    WM_USER_TRAY = 0x0400 + 20
    WM_DESTROY = 0x0002
    WM_COMMAND = 0x0111
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205

    CMD_SHOW = 1001
    CMD_PAUSE = 1002
    CMD_CANCEL = 1003
    CMD_EXIT = 1004

    def __init__(self, on_show, on_toggle_pause, on_cancel, on_exit,
                 state_provider) -> None:
        self._on_show = on_show
        self._on_toggle_pause = on_toggle_pause
        self._on_cancel = on_cancel
        self._on_exit = on_exit
        self._state_provider = state_provider
        self._hwnd = None
        self._hicon = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._available = False
        self._tip = "GraceExit"
        self._wndproc_ref = None

    @property
    def available(self) -> bool:
        return self._available

    def start(self) -> bool:
        if not IS_WIN:
            return False
        if self._thread and self._thread.is_alive():
            return self._available
        self._thread = threading.Thread(target=self._run, name="GraceExitTray", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)
        return self._available

    def update_tooltip(self, text: str) -> None:
        self._tip = (text or "GraceExit")[:120]
        if not self._available or not self._hwnd:
            return
        try:
            self._modify_icon(self._tip)
        except Exception:  # noqa: BLE001
            pass

    def stop(self) -> None:
        if not IS_WIN or not self._hwnd:
            return
        try:
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, 0x0010, 0, 0)  # WM_CLOSE
        except Exception:  # noqa: BLE001
            pass
        self._available = False

    def _modify_icon(self, tip: str) -> None:
        import ctypes
        from ctypes import wintypes

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128),
            ]

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = 0x00000004  # NIF_TIP
        nid.szTip = tip[:127]
        ctypes.windll.shell32.Shell_NotifyIconW(0x00000001, ctypes.byref(nid))  # NIM_MODIFY

    def _run(self) -> None:
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            kernel32 = ctypes.windll.kernel32

            LRESULT = ctypes.c_ssize_t
            WNDPROC = ctypes.WINFUNCTYPE(
                LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            )

            user32.DefWindowProcW.argtypes = [
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            ]
            user32.DefWindowProcW.restype = LRESULT
            user32.CreateIconFromResourceEx.argtypes = [
                ctypes.c_char_p, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.CreateIconFromResourceEx.restype = wintypes.HICON

            class WNDCLASSW(ctypes.Structure):
                _fields_ = [
                    ("style", wintypes.UINT),
                    ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HINSTANCE),
                    ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HANDLE),
                    ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR),
                ]

            class NOTIFYICONDATAW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("hWnd", wintypes.HWND),
                    ("uID", wintypes.UINT),
                    ("uFlags", wintypes.UINT),
                    ("uCallbackMessage", wintypes.UINT),
                    ("hIcon", wintypes.HICON),
                    ("szTip", wintypes.WCHAR * 128),
                ]

            def show_menu(hwnd):
                menu = user32.CreatePopupMenu()
                if not menu:
                    return
                MF_STRING = 0x0000
                MF_SEPARATOR = 0x0800
                info = {}
                try:
                    info = self._state_provider() or {}
                except Exception:  # noqa: BLE001
                    pass
                user32.AppendMenuW(menu, MF_STRING, self.CMD_SHOW, "显示主窗口")
                if info.get("running"):
                    label = "继续计时" if info.get("paused") else "暂停计时"
                    user32.AppendMenuW(menu, MF_STRING, self.CMD_PAUSE, label)
                    user32.AppendMenuW(menu, MF_STRING, self.CMD_CANCEL, "取消计时")
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                user32.AppendMenuW(menu, MF_STRING, self.CMD_EXIT, "彻底退出")

                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                user32.SetForegroundWindow(hwnd)
                TPM_RIGHTBUTTON = 0x0002
                TPM_NONOTIFY = 0x0080
                TPM_RETURNCMD = 0x0100
                cmd = user32.TrackPopupMenu(
                    menu, TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD,
                    pt.x, pt.y, 0, hwnd, None,
                )
                user32.DestroyMenu(menu)
                if cmd == self.CMD_SHOW:
                    self._on_show()
                elif cmd == self.CMD_PAUSE:
                    self._on_toggle_pause()
                elif cmd == self.CMD_CANCEL:
                    self._on_cancel()
                elif cmd == self.CMD_EXIT:
                    self._on_exit()

            def wndproc(hwnd, msg, wparam, lparam):
                if msg == self.WM_USER_TRAY:
                    ev = lparam & 0xFFFF
                    if ev in (self.WM_LBUTTONUP, self.WM_LBUTTONDBLCLK):
                        self._on_show()
                        return 0
                    if ev == self.WM_RBUTTONUP:
                        show_menu(hwnd)
                        return 0
                elif msg == self.WM_DESTROY:
                    user32.PostQuitMessage(0)
                    return 0
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            self._wndproc_ref = WNDPROC(wndproc)
            hinst = kernel32.GetModuleHandleW(None)
            cls_name = f"GraceExitTrayClass_{threading.get_ident()}"
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassW(ctypes.byref(wc))

            hwnd = user32.CreateWindowExW(
                0, cls_name, "GraceExitTray", 0, 0, 0, 0, 0, 0, 0, hinst, None
            )
            if not hwnd:
                self._ready.set()
                return
            self._hwnd = hwnd

            hicon = None
            try:
                import os
                from .config import PROJECT_DIR
                ico_path = os.path.join(PROJECT_DIR, "assets", "graceexit.ico")
                if os.path.exists(ico_path):
                    user32.LoadImageW.argtypes = [
                        wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                        ctypes.c_int, ctypes.c_int, wintypes.UINT,
                    ]
                    user32.LoadImageW.restype = wintypes.HANDLE
                    # IMAGE_ICON=1, LR_LOADFROMFILE=0x0010 | LR_DEFAULTSIZE=0x0040
                    hicon = user32.LoadImageW(None, ico_path, 1, 32, 32, 0x0010)
            except Exception:  # noqa: BLE001
                hicon = None
            if not hicon:
                icon_bytes = _build_clock_icon_bytes()
                hicon = user32.CreateIconFromResourceEx(
                    icon_bytes, len(icon_bytes), True, 0x00030000, 32, 32, 0
                )
            if not hicon:
                hicon = user32.LoadIconW(0, 32512)  # IDI_APPLICATION
            self._hicon = hicon

            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = 1
            nid.uFlags = 0x00000001 | 0x00000002 | 0x00000004  # MESSAGE | ICON | TIP
            nid.uCallbackMessage = self.WM_USER_TRAY
            nid.hIcon = hicon
            nid.szTip = self._tip[:127]
            ok = shell32.Shell_NotifyIconW(0x00000000, ctypes.byref(nid))  # NIM_ADD
            self._available = bool(ok)
            self._ready.set()

            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

            shell32.Shell_NotifyIconW(0x00000002, ctypes.byref(nid))  # NIM_DELETE
            if hicon:
                user32.DestroyIcon(hicon)
        except Exception:  # noqa: BLE001
            self._available = False
            self._ready.set()
        finally:
            self._hwnd = None
            self._available = False
