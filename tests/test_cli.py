"""命令行入口与时间解析测试。"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout

import game_timer
from graceexit.cli import deadline_from_args, human


class TestCLI(unittest.TestCase):
    def test_human_format(self) -> None:
        self.assertEqual(human(0), "00:00")
        self.assertEqual(human(65), "01:05")
        self.assertEqual(human(3661), "01:01:01")

    def test_deadline_from_args(self) -> None:
        d = deadline_from_args(30, None, None)
        self.assertGreater(d, 0)
        d2 = deadline_from_args(None, None, "23:59")
        self.assertGreater(d2, 0)
        with self.assertRaises(ValueError):
            deadline_from_args(None, None, "25:99")

    def test_cli_list_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("GRACEEXIT_DATA_DIR")
            os.environ["GRACEEXIT_DATA_DIR"] = tmp
            try:
                from graceexit import config
                cfg = config.load_config()
                self.assertEqual(cfg["games"], [])
                config.add_game_entry(cfg, name="Test App", process="notepad.exe", persist=True)

                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = game_timer.main(["--list"])
                self.assertEqual(rc, 0)
                self.assertIn("notepad.exe", buf.getvalue())

                buf2 = io.StringIO()
                with redirect_stdout(buf2):
                    rc2 = game_timer.main([
                        "--game", "__nonexistent_test__.exe",
                        "--seconds", "0.2", "--dry-run", "--yes",
                    ])
                self.assertEqual(rc2, 0)
            finally:
                if old is None:
                    os.environ.pop("GRACEEXIT_DATA_DIR", None)
                else:
                    os.environ["GRACEEXIT_DATA_DIR"] = old


if __name__ == "__main__":
    unittest.main()
