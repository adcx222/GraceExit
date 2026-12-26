"""配置、状态与日志管理（支持原子写入与测试目录隔离）。"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys

IS_WIN = os.name == "nt"

# 根目录（GraceExit/ 的上一级）
PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(PACKAGE_DIR)


def get_data_dir() -> str:
    """数据目录：默认项目根目录，可通过 GRACEEXIT_DATA_DIR 覆盖（用于测试隔离）。"""
    override = os.environ.get("GRACEEXIT_DATA_DIR", "").strip()
    if override:
        os.makedirs(override, exist_ok=True)
        return os.path.abspath(override)
    return PROJECT_DIR


def config_path() -> str:
    return os.path.join(get_data_dir(), "games.json")


def state_path() -> str:
    return os.path.join(get_data_dir(), "state.json")


def stats_path() -> str:
    return os.path.join(get_data_dir(), "stats.json")


def log_path() -> str:
    return os.path.join(get_data_dir(), "game_timer.log")


DEFAULT_CONFIG: dict = {
    "games": [],
    "warn_before_seconds": 300,
    "kill_mode": "graceful_then_force",
    "grace_seconds": 5,
    "alert_lock_seconds": 15,
    "postpone_per_day": 2,
    "postpone_minutes": 5,
    "daily_limit_minutes": 0,
    "watch_enabled": False,
    "start_minimized": False,
}


def configure_stdio() -> None:
    """避免 Windows 控制台 GBK 代码页把中文输出成乱码。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


def log(msg: str, sink=None) -> str:
    """写日志文件 + 控制台 + 可选回调。"""
    line = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    try:
        with open(log_path(), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    try:
        print(line, flush=True)
    except Exception:  # noqa: BLE001
        pass
    if sink is not None:
        try:
            sink(line)
        except Exception:  # noqa: BLE001
            pass
    return line


def atomic_write_json(path: str, data: dict) -> bool:
    """原子写入 JSON（先写临时文件再 os.replace，避免断电或并发写坏）。"""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except OSError as exc:
        log(f"写入 {os.path.basename(path)} 失败：{exc}")
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    path = config_path()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            if isinstance(user_cfg, dict):
                cfg.update(user_cfg)
        except (OSError, json.JSONDecodeError) as exc:
            log(f"配置文件读取失败，使用默认配置：{exc}")
    else:
        atomic_write_json(path, cfg)
    return cfg


def save_config(cfg: dict) -> bool:
    return atomic_write_json(config_path(), cfg)


def read_state() -> dict:
    try:
        with open(state_path(), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_state(data: dict) -> bool:
    return atomic_write_json(state_path(), data)


def enabled_games(cfg: dict) -> list[dict]:
    out = []
    for g in cfg.get("games", []):
        if isinstance(g, dict) and g.get("enabled", True):
            proc = str(g.get("process", "")).strip()
            if proc:
                out.append(g)
    return out


def enabled_targets(cfg: dict) -> list[str]:
    return [str(g.get("process", "")).strip() for g in enabled_games(cfg)]


def target_exe_path(entry: dict) -> str | None:
    """若配置条目含 root_dir + exe_rel_path，返回规范化的绝对路径用于同名进程精准匹配。"""
    if not isinstance(entry, dict):
        return None
    root = str(entry.get("root_dir") or "").strip()
    rel = str(entry.get("exe_rel_path") or "").strip()
    if root and rel:
        return os.path.normcase(os.path.abspath(os.path.join(root, rel)))
    return None


def find_game_entry(cfg: dict, process_name: str, label: str = "") -> dict | None:
    """按显示标签或进程名查找配置条目。"""
    proc_low = process_name.strip().lower()
    for g in cfg.get("games", []):
        if not isinstance(g, dict):
            continue
        if label and f"{g.get('name', '')} · {g.get('process', '')}" == label:
            return g
    for g in cfg.get("games", []):
        if not isinstance(g, dict):
            continue
        if str(g.get("process", "")).strip().lower() == proc_low:
            return g
    return None


def add_game_entry(cfg: dict, name: str, process: str,
                   root_dir: str = "", exe_rel_path: str = "",
                   auto_detected: bool = False, confidence: str = "high",
                   persist: bool = True) -> dict:
    """新增或合并游戏条目（保留用户自定义名称，支持同进程名不同路径并存）。"""
    proc = process.strip()
    if not proc:
        return {"ok": False, "reason": "进程名不能为空"}
    clean_name = name.strip() or os.path.splitext(proc)[0]
    entry: dict = {
        "name": clean_name,
        "process": proc,
        "enabled": True,
    }
    if root_dir:
        entry["root_dir"] = root_dir
    if exe_rel_path:
        entry["exe_rel_path"] = exe_rel_path
    if auto_detected:
        entry["auto_detected"] = True
        entry["confidence"] = confidence

    root_norm = os.path.normcase(os.path.abspath(root_dir)) if root_dir else ""
    games = cfg.setdefault("games", [])
    for i, g in enumerate(games):
        if not isinstance(g, dict):
            continue
        g_proc = str(g.get("process", "")).strip()
        g_rel = g.get("exe_rel_path") or ""
        g_root = g.get("root_dir") or ""
        same_root = bool(root_norm and g_root) and (
            os.path.normcase(os.path.abspath(str(g_root))) == root_norm)
        same_exe = (g_proc.lower() == proc.lower()
                    and (not g_rel or not exe_rel_path or g_rel.lower() == exe_rel_path.lower()))
        if same_root or same_exe:
            merged = {**g, **entry}
            if g.get("name"):
                merged["name"] = g["name"]
            games[i] = merged
            if persist:
                save_config(cfg)
            return {"ok": True, "entry": games[i], "updated": True}

    games.append(entry)
    if persist:
        save_config(cfg)
    return {"ok": True, "entry": entry, "updated": False}


def add_game_from_dir(cfg: dict, root: str, persist: bool = True) -> dict:
    """识别任意游戏根目录并把结果并入配置。"""
    from . import detect

    result = detect.detect_game(root)
    if not result.get("ok"):
        return {"ok": False, "reason": result.get("error", "识别失败"), "detect": result}

    res = add_game_entry(
        cfg,
        name=result["name"],
        process=result["process"],
        root_dir=root,
        exe_rel_path=result["exe_rel_path"],
        auto_detected=True,
        confidence=result["confidence"],
        persist=persist,
    )
    res["detect"] = result
    return res
