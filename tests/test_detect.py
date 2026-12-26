"""目录自动识别泛用性测试。"""

from __future__ import annotations

import os
import tempfile
import unittest

from graceexit.detect import detect_game


class TestDetect(unittest.TestCase):
    def test_empty_dir_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = detect_game(tmp)
            self.assertFalse(res["ok"])
            self.assertIn("没找到", res["error"])

    def test_nonexistent_dir_rejected(self) -> None:
        res = detect_game(r"Z:\__no_such_dir_GRACEEXIT__")
        self.assertFalse(res["ok"])

    def test_prefers_main_exe_over_updater_and_mod_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = os.path.join(tmp, "StarVoyager")
            mod_dir = os.path.join(game_dir, "BepInEx", "plugins")
            os.makedirs(mod_dir, exist_ok=True)
            # 模拟主程序（3MB）与更新器、mod 目录干扰项
            with open(os.path.join(game_dir, "StarVoyager.exe"), "wb") as f:
                f.write(b"\x00" * (3 * 1024 * 1024))
            with open(os.path.join(game_dir, "StarVoyagerUpdater.exe"), "wb") as f:
                f.write(b"\x00" * (4 * 1024 * 1024))
            with open(os.path.join(mod_dir, "HugeModTool.exe"), "wb") as f:
                f.write(b"\x00" * (8 * 1024 * 1024))
            with open(os.path.join(game_dir, "UnityPlayer.dll"), "wb") as f:
                f.write(b"stub")

            res = detect_game(game_dir)
            self.assertTrue(res["ok"])
            self.assertEqual(res["process"], "StarVoyager.exe")
            self.assertEqual(res["engine"], "Unity")
            self.assertGreaterEqual(res["skipped_dirs"], 1)


if __name__ == "__main__":
    unittest.main()
