#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GraceExit 薄入口：保持命令行、启动器与外部导入 100% 向后兼容。"""

from __future__ import annotations

import sys

from graceexit.cli import (
    cmd_list_procs,
    cmd_list_targets,
    cmd_run,
    deadline_from_args,
    human,
    main,
)
from graceexit.config import (
    DEFAULT_CONFIG,
    IS_WIN,
    add_game_entry,
    add_game_from_dir,
    enabled_targets,
    load_config,
    log,
    save_config,
)
from graceexit.process import (
    invalidate_process_cache,
    is_running,
    kill_targets,
    list_processes,
    pids_by_name as _pids_by_name,
    process_table as _process_table,
    terminate,
)
from graceexit.ui.app import GraceExitApp, TimerState, _loop, main_gui
from graceexit.window import window_activity as _window_activity

__all__ = [
    "GraceExitApp",
    "DEFAULT_CONFIG",
    "IS_WIN",
    "TimerState",
    "_loop",
    "_pids_by_name",
    "_process_table",
    "_window_activity",
    "add_game_entry",
    "add_game_from_dir",
    "cmd_list_procs",
    "cmd_list_targets",
    "cmd_run",
    "deadline_from_args",
    "enabled_targets",
    "human",
    "invalidate_process_cache",
    "is_running",
    "kill_targets",
    "list_processes",
    "load_config",
    "log",
    "main",
    "main_gui",
    "save_config",
    "terminate",
]

if __name__ == "__main__":
    raise SystemExit(main())
