# GraceExit

[中文](README.md) | English

> Let your games exit gracefully—on time. A lightweight, **zero-dependency** Windows game timer and session guard built purely with the Python standard library and native Win32 APIs.
> **Ships with zero game presets.** The initial list is completely empty—add only the apps or games you want.

## Features

- **Dark Midnight UI**: Seamless Windows 11 dark title bar, custom rounded widgets, 12-tick countdown ring, and pulsing status indicator.
- **Two ways to add targets**:
  - **Auto-detect from folder**: Point to any game directory; a 5-step funnel (pruning, noise filtering, Steam/GOG manifest & engine detection, PE import scoring, name extraction) picks the main executable.
  - **Pick from running windows**: Double-click any visible window—no need to browse paths or guess process names.
  - **Path-accurate termination**: Stores `root_dir` + `exe_rel_path` and checks `QueryFullProcessImageNameW` so same-name processes are never killed by mistake.
- **Auto-pause when away**: Uses Toolhelp32 snapshots with `IsIconic`, `GetWindowPlacement`, `DWMWA_CLOAKED`, off-screen checks, and foreground detection. Supports *never / minimized / background*.
- **Locked time-up alert & configurable snooze**: Advance warning, always-on-top alert with lock countdown, daily snooze quota, and graceful-then-force or immediate termination.
- **Native system tray & single-instance guard**: Pure `ctypes` `Shell_NotifyIconW` tray icon and context menu; relaunching focuses the existing window.
- **Watch mode**: Monitors enabled targets in the background and shows a non-intrusive prompt to start a timer or ignore the session.
- **Playtime statistics & daily limit**: Tracks active playtime per day and per game (excluding minimized time), with an optional global daily cap.
- **Optional launch at login**: Pure `winreg` toggle for the current user, with `--minimized` silent tray startup.

## Quick Start

1. Install **Python 3.10+** (with `Add Python to PATH`).
2. Double-click `启动定时关游戏.cmd`, or run `python game_timer.py`.
3. Click **Directory** to auto-detect a game folder, or **Window** to pick a running window.
4. Set a countdown or target time. Try **Dry-run** first to verify safely.

> Optional: Copy `games.example.json` to `games.json` if you want a blank config file upfront (`games.json` is git-ignored).

## CLI Usage

```powershell
python game_timer.py                                        # Launch GUI
python game_timer.py --minimized                            # Start silently in tray
python game_timer.py --dir "D:\Games\My Game" --list        # Auto-detect & add
python game_timer.py --dir "D:\Games\My Game" --minutes 45 --yes
python game_timer.py --list                                 # Show configured targets
python game_timer.py --list-procs                           # List running process names
python game_timer.py --game MyGame.exe --seconds 10 --dry-run --yes
python game_timer.py --game MyGame.exe --at 23:00 --yes
```

## Project Layout

```text
GraceExit/
├── game_timer.py          # Thin CLI & GUI entry point
├── game_detect.py         # Standalone directory detector entry point
├── 启动定时关游戏.cmd       # Console-free Windows launcher
├── games.example.json     # Empty config template (no presets)
├── pyproject.toml         # Project metadata
├── LICENSE                # MIT License
├── graceexit/             # Core & UI package (zero third-party deps)
│   ├── config.py          # Atomic JSON config/state & isolated test dir
│   ├── process.py         # Toolhelp32 snapshot & path-accurate termination
│   ├── window.py          # 4-signal window activity & window enumeration
│   ├── detect.py          # 5-step game executable detector & PE parser
│   ├── stats.py           # Daily/per-game playtime stats & daily cap
│   ├── system.py          # Win32 single-instance mutex & winreg autostart
│   ├── tray.py            # Pure ctypes system tray icon
│   ├── cli.py             # CLI runner
│   └── ui/                # Dark UI layer
├── tests/                 # Isolated stdlib unittest suite
└── tools/                 # Diagnostic helpers (diag_window.py, etc.)
```

## Tests

All tests run in an isolated temp directory via `GRACEEXIT_DATA_DIR` and never touch local config files:

```powershell
python -m unittest discover -s tests -v
```

## License

MIT
