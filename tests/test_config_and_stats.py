"""配置原子读写、字段迁移、顺延额度与游玩时长统计测试（全隔离）。"""

from __future__ import annotations

import datetime as dt
import os
import tempfile
import unittest

from graceexit import config
from graceexit.stats import PlayStats, format_minutes


class TestConfigAndStats(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old_env = os.environ.get("GRACEEXIT_DATA_DIR")
        os.environ["GRACEEXIT_DATA_DIR"] = self._tmp.name

    def tearDown(self) -> None:
        if self._old_env is None:
            os.environ.pop("GRACEEXIT_DATA_DIR", None)
        else:
            os.environ["GRACEEXIT_DATA_DIR"] = self._old_env
        self._tmp.cleanup()

    def test_load_save_config_atomic_and_defaults(self) -> None:
        cfg = config.load_config()
        self.assertEqual(cfg["postpone_minutes"], 5)
        self.assertEqual(cfg["daily_limit_minutes"], 0)
        self.assertFalse(cfg["watch_enabled"])
        self.assertTrue(os.path.exists(config.config_path()))

        cfg["postpone_minutes"] = 10
        cfg["daily_limit_minutes"] = 90
        self.assertTrue(config.save_config(cfg))

        reloaded = config.load_config()
        self.assertEqual(reloaded["postpone_minutes"], 10)
        self.assertEqual(reloaded["daily_limit_minutes"], 90)

    def test_add_game_entry_dedup_and_preserve_name(self) -> None:
        cfg = {"games": [{"name": "我的游戏", "process": "MyGame.exe", "enabled": True}]}
        res = config.add_game_entry(
            cfg, name="My Game", process="MyGame.exe",
            root_dir=r"D:\Games\My Game", exe_rel_path="MyGame.exe",
            persist=False,
        )
        self.assertTrue(res["ok"])
        self.assertTrue(res["updated"])
        self.assertEqual(len(cfg["games"]), 1)
        # 保留用户自定义名称
        self.assertEqual(cfg["games"][0]["name"], "我的游戏")
        self.assertEqual(cfg["games"][0]["exe_rel_path"], "MyGame.exe")

        # 同进程名不同路径可并存
        res2 = config.add_game_entry(
            cfg, name="Game B", process="MyGame.exe",
            root_dir=r"D:\Games\Other", exe_rel_path=r"Bin\MyGame.exe",
            persist=False,
        )
        self.assertTrue(res2["ok"])
        self.assertFalse(res2["updated"])
        self.assertEqual(len(cfg["games"]), 2)

    def test_stats_accumulate_limit_and_reset(self) -> None:
        st = PlayStats()
        self.assertEqual(st.today_total_seconds(), 0.0)
        self.assertIsNone(st.remaining_daily_seconds(0))

        st.add_seconds("My Game", 1800)
        st.add_seconds("Another Game", 600)
        self.assertTrue(st.save())

        st2 = PlayStats()
        self.assertAlmostEqual(st2.today_total_seconds(), 2400.0)
        self.assertAlmostEqual(st2.remaining_daily_seconds(60), 1200.0)
        self.assertEqual(st2.remaining_daily_seconds(30), 0.0)
        self.assertEqual(len(st2.recent_days(7)), 7)

        st2.reset_today()
        self.assertEqual(st2.today_total_seconds(), 0.0)

    def test_format_minutes(self) -> None:
        self.assertEqual(format_minutes(45), "45秒")
        self.assertEqual(format_minutes(120), "2分")
        self.assertEqual(format_minutes(3600), "1小时")
        self.assertEqual(format_minutes(5100), "1小时25分")

    def test_state_atomic_roundtrip(self) -> None:
        today = dt.date.today().isoformat()
        self.assertTrue(config.write_state({"date": today, "used": 1}))
        self.assertEqual(config.read_state()["used"], 1)


if __name__ == "__main__":
    unittest.main()
