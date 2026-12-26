"""进程枚举、路径精准匹配与终止（纯标准库 + Win32 Toolhelp32 / QueryFullProcessImageNameW）。"""

from __future__ import annotations

import os
import subprocess
import time

from .config import IS_WIN, log, target_exe_path

_TH32: dict = {}
_SNAP: dict = {"at": 0.0, "table": None}


def run_cmd(cmd: list[str], timeout: int = 30) -> tuple[int, str]:
    kwargs: dict = {}
    if IS_WIN:
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           errors="replace", timeout=timeout, **kwargs)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return -1, f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return -2, f"timeout: {' '.join(cmd)}"
    except Exception as exc:  # noqa: BLE001
        return -1, f"{type(exc).__name__}: {exc}"


def invalidate_process_cache() -> None:
    """强制使进程表缓存失效，确保后续探测读取实时快照。"""
    _SNAP["at"] = 0.0
    _SNAP["table"] = None


def _ensure_k32() -> dict:
    if _TH32:
        return _TH32
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    k32.QueryFullProcessImageNameW.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    _TH32.update(k32=k32, ENTRY=PROCESSENTRY32W, ctypes=ctypes, wintypes=wintypes)
    return _TH32


def _toolhelp_table() -> dict[str, list[int]] | None:
    """{进程名小写: [pid, ...]}，一次 Toolhelp32 快照（~7ms）。"""
    if not IS_WIN:
        return None
    api = _ensure_k32()
    k32, entry_cls, ctypes = api["k32"], api["ENTRY"], api["ctypes"]
    table: dict[str, list[int]] = {}
    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        entry = entry_cls()
        entry.dwSize = ctypes.sizeof(entry_cls)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            table.setdefault(entry.szExeFile.lower(), []).append(int(entry.th32ProcessID))
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return table


def get_process_exe_path(pid: int) -> str | None:
    """查询指定 PID 的完整可执行文件路径（失败或受保护进程返回 None）。"""
    if not IS_WIN or pid <= 0:
        return None
    api = _ensure_k32()
    k32, ctypes, wintypes = api["k32"], api["ctypes"], api["wintypes"]
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return None
    finally:
        k32.CloseHandle(handle)


def process_table(max_age: float = 0.2) -> dict[str, list[int]]:
    """带短 TTL 的进程表缓存；max_age <= 0 时强制刷新。"""
    now = time.monotonic()
    if max_age > 0 and _SNAP["table"] is not None and (now - _SNAP["at"]) < max_age:
        return _SNAP["table"]
    table = _toolhelp_table()
    if table is None:
        table = {}
    _SNAP["at"] = now
    _SNAP["table"] = table
    return table


def list_processes() -> set[str]:
    """返回当前所有进程的镜像名（小写）。"""
    if IS_WIN:
        table = process_table(0.0)
        if table:
            return set(table)
        names: set[str] = set()
        rc, out = run_cmd(["tasklist", "/FO", "CSV", "/NH"])
        if rc != 0:
            return names
        for raw in out.splitlines():
            line = raw.strip()
            if not line.startswith('"'):
                continue
            name = line.split('","', 1)[0].strip('"').strip()
            if name:
                names.add(name.lower())
        return names

    names = set()
    rc, out = run_cmd(["ps", "-A", "-o", "comm="])
    if rc != 0:
        return names
    for raw in out.splitlines():
        name = os.path.basename(raw.strip())
        if name:
            names.add(name.lower())
    return names


def pids_by_name(targets, fresh: bool = False,
                 expected_exe: str | None = None) -> set[int]:
    """目标进程名 → PID 集合。若给出 expected_exe，仅保留可执行路径吻合的 PID。"""
    names = {t.strip().lower() for t in targets if t and t.strip()}
    if not names or not IS_WIN:
        return set()
    table = process_table(0.0 if fresh else 0.2)
    pids: set[int] = set()
    for name in names:
        pids.update(table.get(name, ()))
    if expected_exe and pids:
        exp_norm = os.path.normcase(os.path.abspath(expected_exe))
        matched: set[int] = set()
        unreadable: set[int] = set()
        for pid in pids:
            p = get_process_exe_path(pid)
            if p is None:
                unreadable.add(pid)
            elif os.path.normcase(os.path.abspath(p)) == exp_norm:
                matched.add(pid)
        # 若有路径完全吻合的，只返回精准匹配；全部无法读取（如高权限）时回退原集合
        if matched:
            return matched
        if len(unreadable) == len(pids):
            return pids
        return set()
    return pids


def is_running(process_name: str, fresh: bool = False,
               expected_exe: str | None = None) -> bool:
    proc = process_name.strip().lower()
    if not proc:
        return False
    if IS_WIN:
        if expected_exe:
            return bool(pids_by_name([proc], fresh=fresh, expected_exe=expected_exe))
        return proc in process_table(0.0 if fresh else 0.2)
    return proc in list_processes()


def _wait_for_exit(proc: str, timeout_s: float,
                   expected_exe: str | None = None) -> bool:
    """轮询等待进程退出（每次强制新鲜快照），返回是否已退出。"""
    end = time.monotonic() + max(0.0, timeout_s)
    while True:
        invalidate_process_cache()
        if not is_running(proc, fresh=True, expected_exe=expected_exe):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.15)


def terminate(process_name: str, cfg: dict, dry_run: bool = False,
              sink=None, entry: dict | None = None) -> bool:
    """关闭指定进程。支持按 root_dir + exe_rel_path 精准按 PID 终止，避免同名误杀。"""
    proc = process_name.strip()
    if not proc:
        return False
    mode = str(cfg.get("kill_mode", "graceful_then_force"))
    grace = float(cfg.get("grace_seconds", 5) or 0)
    expected_exe = target_exe_path(entry) if entry else None

    invalidate_process_cache()
    if not is_running(proc, fresh=True, expected_exe=expected_exe):
        log(f"目标 {proc} 当前未运行，跳过", sink)
        return False

    if dry_run:
        log(f"[演练模式] 到点了，本应关闭 {proc}（未执行任何终止操作）", sink)
        return False

    killed = False
    if IS_WIN:
        def _win_kill(force: bool) -> tuple[int, str]:
            if expected_exe:
                matched_pids = sorted(pids_by_name([proc], fresh=True, expected_exe=expected_exe))
                if not matched_pids:
                    return 0, "进程已退出"
                cmd = ["taskkill"]
                if force:
                    cmd.append("/F")
                for pid in matched_pids:
                    cmd.extend(["/PID", str(pid)])
                cmd.append("/T")
                return run_cmd(cmd)
            cmd = ["taskkill", "/F", "/IM", proc, "/T"] if force else ["taskkill", "/IM", proc, "/T"]
            return run_cmd(cmd)

        if mode == "graceful_then_force":
            rc, out = _win_kill(force=False)
            log(f"优雅关闭 {proc} → rc={rc} {out.strip()[:200]}", sink)
            _wait_for_exit(proc, grace, expected_exe=expected_exe)

        if is_running(proc, fresh=True, expected_exe=expected_exe):
            rc, out = _win_kill(force=True)
            log(f"强制结束 {proc} → rc={rc} {out.strip()[:200]}", sink)
            # 强杀后给系统最多 1.5s 回收内核对象，且强制刷新快照，避免误报"仍未关闭"
            exited = _wait_for_exit(proc, 1.5, expected_exe=expected_exe)
            killed = exited or (rc == 0)
        else:
            log(f"{proc} 已退出，无需强杀", sink)
            killed = True
    else:
        if mode == "graceful_then_force":
            rc, out = run_cmd(["pkill", "-TERM", "-x", proc])
            log(f"优雅关闭 {proc} → rc={rc} {out.strip()[:200]}", sink)
            _wait_for_exit(proc, grace)
        if is_running(proc, fresh=True):
            rc, out = run_cmd(["pkill", "-KILL", "-x", proc])
            log(f"强制结束 {proc} → rc={rc} {out.strip()[:200]}", sink)
            exited = _wait_for_exit(proc, 1.5)
            killed = exited or (rc == 0)
        else:
            killed = True

    still_alive = is_running(proc, fresh=True, expected_exe=expected_exe)
    verdict = "已关闭" if not still_alive else "仍未关闭（可能受保护/权限不足）"
    log(f"结果：{proc} {verdict}", sink)
    return killed and not still_alive


def kill_targets(targets: list[str], cfg: dict, dry_run: bool = False,
                 sink=None, entries: dict[str, dict] | None = None) -> None:
    entries = entries or {}
    for proc in targets:
        try:
            entry = entries.get(proc.strip().lower())
            terminate(proc, cfg, dry_run=dry_run, sink=sink, entry=entry)
        except Exception as exc:  # noqa: BLE001
            log(f"处理 {proc} 时出错：{type(exc).__name__}: {exc}", sink)
