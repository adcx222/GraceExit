"""进程缓存失效、精准路径匹配终止与四路窗口活跃判定回归测试。"""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from graceexit import process, window
from graceexit.config import IS_WIN


class TestProcessAndWindow(unittest.TestCase):
    def test_terminate_invalidates_stale_cache_regression(self) -> None:
        """回归原 Bug：taskkill /F 成功后不应因 0.2s 快照缓存误报'仍未关闭'。"""
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("GRACEEXIT_DATA_DIR")
            os.environ["GRACEEXIT_DATA_DIR"] = tmp
            try:
                logs: list[str] = []
                # 模拟：第一次 fresh 检查在运行，taskkill /F 后立即退出
                alive_seq = [True, True, False, False]

                def fake_is_running(_proc, fresh=False, expected_exe=None):
                    self.assertTrue(fresh, "terminate() 必须使用 fresh=True 避免命中旧缓存")
                    return alive_seq.pop(0) if alive_seq else False

                with mock.patch.object(process, "is_running", side_effect=fake_is_running), \
                     mock.patch.object(process, "run_cmd", return_value=(0, "成功: 已终止")):
                    ok = process.terminate(
                        "FakeGame.exe",
                        {"kill_mode": "force", "grace_seconds": 0},
                        dry_run=False,
                        sink=logs.append,
                    )
                self.assertTrue(ok)
                self.assertTrue(any("已关闭" in line for line in logs))
                self.assertFalse(any("仍未关闭" in line for line in logs))
            finally:
                if old is None:
                    os.environ.pop("GRACEEXIT_DATA_DIR", None)
                else:
                    os.environ["GRACEEXIT_DATA_DIR"] = old

    def test_pids_by_name_path_disambiguation(self) -> None:
        """同名进程不同路径时，只匹配目标路径对应的 PID。"""
        if not IS_WIN:
            self.skipTest("仅 Windows")
        fake_table = {"game.exe": [101, 202]}
        exe_map = {
            101: r"D:\Games\Alpha\Game.exe",
            202: r"D:\Games\Beta\Game.exe",
        }
        with mock.patch.object(process, "process_table", return_value=fake_table), \
             mock.patch.object(process, "get_process_exe_path", side_effect=exe_map.get):
            matched = process.pids_by_name(["Game.exe"], expected_exe=r"D:\Games\Beta\Game.exe")
            self.assertEqual(matched, {202})

    def test_window_activity_missing_and_visible_list(self) -> None:
        self.assertEqual(window.window_activity(["__definitely_nonexistent_999__.exe"]), "missing")
        if IS_WIN:
            wins = window.list_visible_app_windows()
            self.assertIsInstance(wins, list)

    def test_real_window_minimize_restore_and_exit(self) -> None:
        """用 tests/fixtures/probe.hta 真实窗口验证 active / minimized / missing。"""
        if not IS_WIN:
            self.skipTest("仅 Windows")
        hta = os.path.join(os.path.dirname(__file__), "fixtures", "probe.hta")
        if not os.path.exists(hta):
            self.skipTest("缺少 probe.hta")

        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        proc = subprocess.Popen(["mshta.exe", hta])
        try:
            # 等待窗口创建
            hwnd = 0
            for _ in range(30):
                time.sleep(0.1)
                found = []
                cb_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

                def _cb(h, _l):
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                    if pid.value == proc.pid and user32.IsWindowVisible(h):
                        r = wintypes.RECT()
                        user32.GetWindowRect(h, ctypes.byref(r))
                        area = max(0, r.right - r.left) * max(0, r.bottom - r.top)
                        if area > 1000 and user32.GetWindowTextLengthW(h) > 0:
                            found.append(h)
                    return True

                user32.EnumWindows(cb_t(_cb), 0)
                if found:
                    hwnd = found[0]
                    break
            if not hwnd:
                self.skipTest("当前桌面会话未能创建 mshta 可见窗口")

            process.invalidate_process_cache()
            self.assertEqual(window.window_activity(["mshta.exe"]), "active")

            # 最小化
            user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            time.sleep(0.25)
            self.assertEqual(window.window_activity(["mshta.exe"]), "minimized")

            # 还原
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            time.sleep(0.25)
            self.assertEqual(window.window_activity(["mshta.exe"]), "active")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    unittest.main()
