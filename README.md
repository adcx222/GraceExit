# GraceExit · 定时关游戏

中文 | [English](README.en.md)

> 到点，让游戏体面退场。轻量、**彻底零第三方依赖**（纯 Python 标准库 + Win32 原生 API）的本地游戏定时管理工具。
> **默认不内置任何游戏预设**，首次启动为空列表，按需通过「目录」或「窗口」自行添加。

## 核心特性

- **Midnight 暗色界面**：Win11 无缝融色深色标题栏、自绘圆角控件、12 刻度环形主视觉与呼吸状态点。
- **双渠道添加目标游戏**：
  - **目录自动识别**：选择任意游戏根目录，五步漏斗（目录剪枝 → 噪声剔除 → Steam/GOG 清单与引擎锁定 → PE 导入表与多维评分 → 名称提取）自动识别主进程。
  - **运行中窗口一键选取**：直接从当前可见窗口列表双击添加，无需查找目录或进程名。
  - **同名进程精准终止**：记录 `root_dir` + `exe_rel_path`，通过 `QueryFullProcessImageNameW` 精准匹配 PID 后终止，避免误杀。
- **窗口离开自动暂停 + 手动暂停**：基于 Toolhelp32 快照综合 `IsIconic`、`GetWindowPlacement`、`DWMWA_CLOAKED`、离屏矩形与前台状态，支持“不暂停 / 最小化暂停 / 切后台也暂停”。
- **到点锁定弹窗与可配置顺延**：提前预警 + 置顶锁定弹窗（防手滑关闭）+ 每日顺延配额 + 先优雅后强制 / 直接强杀。
- **系统托盘与单实例防多开**：纯 Win32 `Shell_NotifyIconW` 托盘图标与右键菜单；重复启动自动唤醒已有窗口。
- **守护模式（启动轻提示）**：后台监听已启用目标，检测到启动时弹出非侵入式轻提示，由你决定“开始计时”或“本次忽略”。
- **游玩时长统计与每日上限**：按天 + 按游戏自动累计活跃时长（扣除最小化时段），支持查看今日排行与近 7 日总览。
- **Windows 开机自启**：纯 `winreg` 开关当前用户自启，支持 `--minimized` 静默进托盘。

## 快速开始

1. 确保已安装 Python 3.10+（勾选 `Add Python to PATH`）。
2. 双击 `启动定时关游戏.cmd`，或运行 `python game_timer.py`。
3. 点击 **目录** 自动识别游戏目录，或点击 **窗口** 从当前运行中的窗口一键添加。
4. 设定倒计时或到点时间，建议首次勾选 **演练模式** 验证后再正式使用。

> 可选：如需预填配置文件，可将 `games.example.json` 复制为 `games.json`（默认空列表，`games.json` 已被 `.gitignore` 忽略）。

## 命令行用法

```powershell
python game_timer.py                                        # 启动图形界面
python game_timer.py --minimized                            # 静默启动到系统托盘
python game_timer.py --dir "D:\Games\My Game" --list        # 自动识别目录并入库
python game_timer.py --dir "D:\Games\My Game" --minutes 45 --yes
python game_timer.py --list                                 # 查看已添加目标运行状态
python game_timer.py --list-procs                           # 列出当前全部进程名
python game_timer.py --game MyGame.exe --seconds 10 --dry-run --yes
python game_timer.py --game MyGame.exe --at 23:00 --yes
```

## 项目结构

```text
GraceExit/
├── game_timer.py          # 命令行与 GUI 薄入口
├── game_detect.py         # 目录识别独立入口
├── 启动定时关游戏.cmd       # Windows 无控制台启动器
├── games.example.json     # 空配置模板（无任何游戏预设）
├── pyproject.toml         # 标准项目元数据
├── LICENSE                # MIT 协议
├── graceexit/             # 核心与界面模块包（零第三方依赖）
│   ├── config.py          # 配置/状态原子读写与测试目录隔离
│   ├── process.py         # Toolhelp32 进程快照 + 路径精准终止
│   ├── window.py          # 四路窗口活跃判定 + 运行中窗口枚举
│   ├── detect.py          # 五步漏斗游戏目录自动识别 + PE 解析
│   ├── stats.py           # 按天/按游戏活跃时长统计与每日上限
│   ├── system.py          # Win32 单实例互斥锁 + winreg 开机自启
│   ├── tray.py            # 纯 ctypes 原生系统托盘
│   ├── cli.py             # 命令行模式
│   └── ui/                # 暗色界面层
├── tests/                 # 全隔离标准库 unittest 测试套件
└── tools/                 # 排查辅助工具（diag_window.py 等）
```

## 自动化测试

测试完全隔离在临时目录中（通过 `GRACEEXIT_DATA_DIR`），不会改动本机配置：

```powershell
python -m unittest discover -s tests -v
```

## 许可证

MIT
