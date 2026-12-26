#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""游戏根目录主进程识别薄入口（向后兼容）。"""

from __future__ import annotations

from graceexit.detect import (
    detect_game,
    main,
    read_pe_info,
    read_platform_manifest,
    read_version_info,
    scan_exes,
    score_candidate,
)

__all__ = [
    "detect_game",
    "main",
    "read_pe_info",
    "read_platform_manifest",
    "read_version_info",
    "scan_exes",
    "score_candidate",
]

if __name__ == "__main__":
    raise SystemExit(main())
