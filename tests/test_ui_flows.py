"""GUI 全流程自动化测试（全隔离数据目录、禁用托盘线程以快速稳定运行）。"""

from __future__ import annotations

import os
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest

from graceexit import config
from graceexit.ui.app import GraceExitApp
from graceexit.ui.dialogs import show_alert_dialog


class TestUIFlows(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old_env = os.environ.get("GRACEEXIT_DATA_DIR")
        os.environ["GRACEEXIT_DATA_DIR"] = self._tmp.name
        self.cfg = config.load_config()
        self.assertEqual(self.cfg["games"], [])
        config.add_game_entry(self.cfg, name="Test App", process="notepad.exe", persist=True)
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = GraceExitApp(self.root, self.cfg, tk, ttk, enable_tray=False)
        self.root.update_idletasks()

    def tearDown(self) -> None:
        try:
            self.app.quit_app()
        except Exception:  # noqa: BLE001
            pass
        if self._old_env is None:
            os.environ.pop("GRACEEXIT_DATA_DIR", None)
        else:
            os.environ["GRACEEXIT_DATA_DIR"] = self._old_env
        self._tmp.cleanup()

    def test_start_manual_pause_resume_and_stop(self) -> None:
        self.app.set_duration(25)
        self.app.dry_var.set(True)
        self.app.start()
        self.assertTrue(self.app.st.running)
        self.assertEqual(self.app.primary._text, "取消")
        self.assertTrue(bool(self.app.btn_pause.canvas.winfo_manager()))

        # 手动暂停
        self.app.toggle_manual_pause()
        self.assertTrue(self.app.st.paused)
        self.assertTrue(self.app.st.manual_paused)
        self.assertEqual(self.app.btn_pause._text, "继续")

        # 手动恢复
        self.app.toggle_manual_pause()
        self.assertFalse(self.app.st.paused)
        self.assertEqual(self.app.btn_pause._text, "暂停")

        # 取消
        self.app.stop()
        self.assertFalse(self.app.st.running)
        self.assertEqual(self.app.primary._text, "开始计时")
        self.assertFalse(bool(self.app.btn_pause.canvas.winfo_manager()))

    def test_postpone_restores_primary_button_to_cancel_regression(self) -> None:
        """回归原 Bug：到点弹窗点击顺延后，主按钮必须切回'取消'且继续运行。"""
        self.app.dry_var.set(True)
        self.app.set_duration(1)
        self.app.start()
        self.app.fire()
        self.root.update_idletasks()

        self.assertFalse(self.app.st.running)
        self.assertEqual(self.app.primary._text, "开始计时")

        # 找到刚弹出的 Toplevel 并触发顺延
        alert_wins = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        self.assertEqual(len(alert_wins), 1)
        btn_post = getattr(alert_wins[0], "_postpone_btn", None)
        self.assertIsNotNone(btn_post)
        btn_post.invoke()
        self.root.update_idletasks()

        self.assertTrue(self.app.st.running)
        self.assertEqual(self.app.primary._text, "取消")
        self.assertTrue(bool(self.app.btn_pause.canvas.winfo_manager()))

    def test_at_mode_empty_input_shows_error(self) -> None:
        self.app.mode.set("at")
        self.app.sync_mode()
        self.app.at_var.set("")
        self.app.start()
        self.assertFalse(self.app.st.running)
        self.assertIn("HH:MM", self.app.notice.cget("text"))

    def test_settings_singleton_tabs_and_save(self) -> None:
        s1 = self.app.open_settings("general")
        s2 = self.app.open_settings("stats")
        self.assertIs(s1, s2, "设置弹窗应保持单例不重复打开")
        self.assertEqual(s1.tab_var.get(), "stats")

        s1.v_post_min.set("8")
        s1.v_daily.set("120")
        s1.save()
        self.root.update_idletasks()

        reloaded = config.load_config()
        self.assertEqual(reloaded["postpone_minutes"], 8)
        self.assertEqual(reloaded["daily_limit_minutes"], 120)
        self.assertIsNone(self.app._settings_win)

    def test_watch_toggle_persists(self) -> None:
        self.assertFalse(self.app.cfg["watch_enabled"])
        self.app.toggle_watch()
        self.assertTrue(self.app.cfg["watch_enabled"])
        self.assertEqual(self.app.btn_watch._text, "守护中")
        self.assertTrue(config.load_config()["watch_enabled"])

    def test_log_toggle(self) -> None:
        self.assertFalse(bool(self.app.log_wrap.winfo_manager()))
        self.app.toggle_log()
        self.assertTrue(bool(self.app.log_wrap.winfo_manager()))
        self.app.toggle_log()
        self.assertFalse(bool(self.app.log_wrap.winfo_manager()))


if __name__ == "__main__":
    unittest.main()
