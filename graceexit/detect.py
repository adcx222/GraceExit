"""从任意游戏根目录自动识别游戏主进程（零第三方依赖）。

识别链路（确定性过滤 → 强特征锁定 → 启发式评分 → 名称提取）：
  1. 受控递归扫描 .exe（默认深度 4，跳过 mod/缓存/存档/运行库目录）
  2. 噪声剔除（卸载器、安装器、崩溃上报、更新器、命令行工具）
  3. 平台清单与引擎强特征锁定（Steam/GOG 清单、Unity/虚幻特征）
  4. 多维评分排序取最高分
  5. 可读名称提取（清单 → PE 版本资源 → 清洗后的目录名 → exe 名）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys

IS_WIN = os.name == "nt"

SKIP_DIR_NAMES = {
    "bepinex", "plugins", "patchers", "cache", "saves", "save", "logs", "log",
    "temp", "tmp", "shadercache", "directx", "redist", "redistributable",
    "vcredist", "dotnet", "_commonredist", "support", "tools", "tool",
    "editor", "sdk", "docs", "doc", "readme", "backup", "backups",
    "__pycache__", "node_modules", ".git", "unins000", "installer",
    "editor_data", "export_templates", "templates", "examples", "demos",
    "samples", "test", "tests", "uninstall", "crashreport",
}

HARD_NOISE = [
    r"^unins\d*", r"^uninstall", r"^setup", r"^install", r"^vcredist", r"^dxsetup",
    r"^dotnet", r"^oalinst", r"^ue4prereq", r"^ue5prereq", r"crash", r"bugreport",
    r"^steamerrorreporter", r"^dxwebsetup", r"^physx", r"^python\d*\.exe$",
    r"^node\.exe$", r"^java", r"^javaw", r"^pythonw",
]

UPDATER_HINT = [
    r"updat", r"patch", r"repair", r"launcher", r"bootstrap",
    r"^start", r"^play", r"companion", r"worker", r"bridge",
]

TOOL_HINT = [
    r"config", r"setting", r"benchmark", r"editor", r"mod", r"tool",
    r"spectate", r"overlay", r"hud", r"debug", r"console",
]

ENGINE_MAIN = [
    r"-win64-shipping\.exe$", r"-win32-shipping\.exe$",
    r"-shipping\.exe$", r"^unitycrashhandler",
]

ENGINE_MARKERS = {
    "UnityPlayer.dll": "Unity",
    "GameAssembly.dll": "Unity(IL2CPP)",
    "UnityCrashHandler64.exe": "Unity",
    "Engine": "Unreal",
    "UE4Game.exe": "Unreal",
    "monobleedingedge": "Unity(Mono)",
}

GRAPHICS_DLLS = {
    "d3d11.dll", "d3d12.dll", "d3d9.dll", "dxgi.dll",
    "vulkan-1.dll", "opengl32.dll", "libEGL.dll", "libGLESv2.dll",
}

ENGINE_IMPORTS = {
    "unityplayer.dll": "Unity",
    "mono.dll": "Unity(Mono)",
    "monobleedingedge.dll": "Unity(Mono)",
    "gameassembly.dll": "Unity(IL2CPP)",
    "ue4game.exe": "Unreal",
}

SYSTEM_EXES = {
    "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "regsvr32.exe",
    "rundll32.exe", "msiexec.exe", "notepad.exe", "explorer.exe",
    "7z.exe", "7za.exe", "winrar.exe", "unrar.exe",
}


def read_pe_info(path: str) -> dict:
    """纯 Python 解析 PE：Subsystem + 导入的 DLL 名集合。失败返回空 dict。"""
    info: dict = {"subsystem": None, "imports": set(), "machine": None, "ok": False}
    try:
        with open(path, "rb") as f:
            data = f.read(1024 * 1024)
            if len(data) < 0x40 or data[:2] != b"MZ":
                return info
            e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]
            if data[e_lfanew:e_lfanew + 4] != b"PE\0\0":
                return info
            coff = e_lfanew + 4
            machine, nsec = struct.unpack_from("<HH", data, coff)
            size_opt = struct.unpack_from("<H", data, coff + 16)[0]
            opt = coff + 20
            magic = struct.unpack_from("<H", data, opt)[0]
            is_64 = magic == 0x20B
            info["subsystem"] = struct.unpack_from("<H", data, opt + 68)[0]
            info["machine"] = machine
            dd_off = opt + (112 if is_64 else 96)
            imp_rva = struct.unpack_from("<I", data, dd_off + 8)[0]
            sec_off = opt + size_opt
            sections = []
            for i in range(nsec):
                base = sec_off + i * 40
                if base + 40 > len(data):
                    break
                vsize, vaddr, rsize, raddr = struct.unpack_from("<IIII", data, base + 8)
                sections.append((vaddr, vsize or rsize, raddr, rsize))
            info["ok"] = True
            if imp_rva:
                info["imports"] = _read_imports(data, imp_rva, sections)
    except (OSError, struct.error, IndexError):
        pass
    return info


def _rva_to_off(rva: int, sections) -> int | None:
    for vaddr, vsize, raddr, rsize in sections:
        if vaddr <= rva < vaddr + max(vsize, rsize):
            return raddr + (rva - vaddr)
    return None


def _read_imports(data: bytes, imp_rva: int, sections) -> set[str]:
    out: set[str] = set()
    off = _rva_to_off(imp_rva, sections)
    if off is None:
        return out
    for i in range(64):
        base = off + i * 20
        if base + 20 > len(data):
            break
        name_rva = struct.unpack_from("<I", data, base + 12)[0]
        if name_rva == 0:
            break
        n_off = _rva_to_off(name_rva, sections)
        if n_off is None or n_off >= len(data):
            continue
        end = data.find(b"\0", n_off, min(n_off + 128, len(data)))
        if end < 0:
            continue
        try:
            out.add(data[n_off:end].decode("ascii", "ignore").lower())
        except Exception:  # noqa: BLE001
            continue
    return out


def read_version_info(path: str) -> dict:
    """用 Windows 自带的 version.dll 读 VS_VERSION_INFO。非 Windows 返回空。"""
    out: dict = {}
    if not IS_WIN:
        return out
    try:
        import ctypes
        from ctypes import wintypes

        ver = ctypes.WinDLL("version.dll")
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return out
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path, 0, size, buf):
            return out
        ptr = ctypes.c_void_p()
        length = wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation",
                                  ctypes.byref(ptr), ctypes.byref(length)):
            return out
        lang, codepage = struct.unpack("<HH", ctypes.string_at(ptr, 4))
        for key in ("ProductName", "FileDescription", "OriginalFilename",
                    "CompanyName", "InternalName"):
            sub = f"\\StringFileInfo\\{lang:04x}{codepage:04x}\\{key}"
            ptr2 = ctypes.c_void_p()
            ln = wintypes.UINT()
            if ver.VerQueryValueW(buf, sub, ctypes.byref(ptr2), ctypes.byref(ln)) and ln.value:
                raw = ctypes.wstring_at(ptr2, ln.value)
                val = raw.split("\0")[0].strip()
                if val:
                    out[key] = val
    except Exception:  # noqa: BLE001
        pass
    return out


def scan_exes(root: str, max_depth: int = 4) -> tuple[list[dict], int]:
    """递归收集 .exe，跳过 mod/缓存/存档目录。返回 (候选, 跳过目录数)。"""
    found: list[dict] = []
    skipped = 0
    root = os.path.abspath(root)
    for cur, dirs, files in os.walk(root):
        rel = os.path.relpath(cur, root)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if depth >= max_depth:
            dirs[:] = []
        kept = []
        for d in dirs:
            if d.lower() in SKIP_DIR_NAMES:
                skipped += 1
            else:
                kept.append(d)
        dirs[:] = kept
        for name in files:
            if not name.lower().endswith(".exe"):
                continue
            full = os.path.join(cur, name)
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            found.append({
                "path": full,
                "rel": os.path.relpath(full, root),
                "name": name,
                "size": size,
                "depth": depth,
            })
    return found, skipped


def read_platform_manifest(root: str) -> dict:
    """读 Steam / GOG 清单，返回可能的游戏名与启动 exe 线索。"""
    out: dict = {"source": None, "name": None, "exe_hint": None}
    root = os.path.abspath(root)

    for name in os.listdir(root) if os.path.isdir(root) else []:
        if name.lower().startswith("goggame-") and name.lower().endswith(".info"):
            try:
                with open(os.path.join(root, name), "r", encoding="utf-8") as f:
                    data = json.load(f)
                out["source"] = "gog"
                out["name"] = data.get("gameTitle") or data.get("name")
                for task in data.get("playTasks", []) or []:
                    if task.get("isPrimary") and task.get("path"):
                        out["exe_hint"] = task["path"]
                        break
            except (OSError, json.JSONDecodeError):
                pass
            break

    if out["source"] is None:
        parent = os.path.dirname(root)
        for _ in range(2):
            if not parent or parent == os.path.dirname(parent):
                break
            try:
                acfs = [n for n in os.listdir(parent)
                        if n.lower().startswith("appmanifest_") and n.lower().endswith(".acf")]
            except OSError:
                acfs = []
            for acf in acfs:
                try:
                    with open(os.path.join(parent, acf), "r", encoding="utf-8",
                              errors="ignore") as f:
                        txt = f.read()
                except OSError:
                    continue
                m = re.search(r'"name"\s+"([^"]+)"', txt)
                folder = re.search(r'"installdir"\s+"([^"]+)"', txt)
                if folder and folder.group(1).lower() == os.path.basename(root).lower():
                    out["source"] = "steam"
                    out["name"] = m.group(1) if m else None
                    break
            if out["source"]:
                break
            parent = os.path.dirname(parent)

    return out


def detect_engine_marker(root: str, exe: dict) -> str | None:
    exe_dir = os.path.dirname(exe["path"])
    for marker, engine in ENGINE_MARKERS.items():
        for probe in (exe_dir, root):
            try:
                entries = os.listdir(probe)
            except OSError:
                continue
            if any(e.lower() == marker.lower() for e in entries):
                return engine
    return None


def _similarity(a: str, b: str) -> float:
    a, b = a.lower(), b.lower()
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 0.9
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n / max(len(a), len(b))


def score_candidate(cand: dict, root: str, manifest: dict, engine: str | None) -> tuple[int, list[str]]:
    score = 0
    why: list[str] = []
    name_l = cand["name"].lower()
    stem = os.path.splitext(cand["name"])[0]
    root_name = os.path.basename(os.path.abspath(root))
    root_clean = re.sub(r"\s*v?[\d.]+.*$", "", root_name).strip() or root_name

    if manifest.get("exe_hint"):
        hint = manifest["exe_hint"].replace("/", "\\").lower()
        if hint.endswith(name_l) or name_l in hint:
            score += 100
            why.append(f"+100 平台清单指名为启动项（{manifest['source']}）")

    for pat in ENGINE_MAIN:
        if re.search(pat, name_l):
            score += 50
            why.append("+50 符合引擎主程序命名")
            break

    pe = cand.get("pe") or {}
    if pe.get("imports"):
        hit = pe["imports"] & GRAPHICS_DLLS
        if hit:
            score += 40
            why.append(f"+40 链接图形库 {sorted(hit)[:2]}")
        eng_hit = {ENGINE_IMPORTS[d] for d in pe["imports"] if d in ENGINE_IMPORTS}
        if eng_hit:
            score += 45
            why.append(f"+45 链接引擎核心 DLL（{sorted(eng_hit)[0]}）")
    if pe.get("subsystem") == 3:
        score -= 80
        why.append("-80 是控制台程序（Subsystem=CUI）")

    sim = _similarity(stem, root_clean)
    if sim >= 0.6:
        score += 30
        why.append(f"+30 与目录名相似度 {sim:.2f}")

    if engine:
        score += 25
        why.append(f"+25 引擎特征：{engine}")

    vi = cand.get("version") or {}
    prod = (vi.get("ProductName") or "").strip()
    if prod and not re.search(r"^(unreal|unity|bootstrap|electron)", prod, re.I):
        score += 20
        why.append(f"+20 有产品名「{prod}」")

    if cand["depth"] == 0:
        score += 15
        why.append("+15 位于根目录")
    elif cand["depth"] == 1:
        score += 10
        why.append("+10 位于一层子目录")
    elif cand["depth"] <= 3:
        score += 5
        why.append("+5 位于 2-3 层子目录")

    if cand["size"] > 2 * 1024 * 1024:
        score += 10
        why.append("+10 体积 >2MB")
    elif cand["size"] < 64 * 1024:
        score -= 15
        why.append("-15 体积 <64KB（疑似跳转器）")

    for pat in UPDATER_HINT:
        if re.search(pat, name_l):
            score -= 35
            why.append(f"-35 命中更新器/启动器特征「{pat}」")
            break

    for pat in TOOL_HINT:
        if re.search(pat, name_l):
            score -= 60
            why.append(f"-60 命中工具类特征「{pat}」")
            break

    return score, why


def _clean_name(raw: str) -> str:
    s = raw
    s = re.sub(r"[\.\-_ ]?v?\d+(\.\d+)+.*$", "", s, flags=re.I)
    s = re.sub(r"\b(build|repack|chs|cht|multi\d*|fitgirl|codex|skidrow|"
               r"goldberg|gog|steam|epic|win64|x64|x86)\b", "", s, flags=re.I)
    s = re.sub(r"[\(\[].*?[\)\]]", "", s)
    return re.sub(r"\s{2,}", " ", s).strip(" -_.")


def detect_game(root: str, max_depth: int = 4, top: int = 5) -> dict:
    """核心入口：给游戏根目录，返回识别结果。"""
    if not os.path.isdir(root):
        return {"ok": False, "error": f"目录不存在：{root}", "root": root}

    root = os.path.abspath(root)
    exes, skipped_dirs = scan_exes(root, max_depth)
    if not exes:
        return {"ok": False, "error": "该目录下没找到任何 .exe（深度限制内）", "root": root,
                "skipped_dirs": skipped_dirs}

    manifest = read_platform_manifest(root)

    candidates = []
    removed = []
    for exe in exes:
        low = exe["name"].lower()
        if low in SYSTEM_EXES:
            removed.append((exe["rel"], "系统/压缩工具"))
            continue
        if any(re.search(p, low) for p in HARD_NOISE):
            removed.append((exe["rel"], "卸载/安装/崩溃上报"))
            continue
        candidates.append(exe)

    if not candidates:
        candidates = [e for e in exes if e["size"] > 1024 * 1024]
        removed.clear()
    if not candidates:
        return {"ok": False, "error": "候选可执行文件全部被过滤掉了", "root": root,
                "scanned": len(exes)}

    for exe in candidates:
        exe["pe"] = read_pe_info(exe["path"])
        exe["version"] = read_version_info(exe["path"])
        exe["engine"] = detect_engine_marker(root, exe)

    scored = []
    for exe in candidates:
        s, why = score_candidate(exe, root, manifest, exe.get("engine"))
        exe["score"] = s
        exe["why"] = why
        scored.append(exe)
    scored.sort(key=lambda e: (-e["score"], e["depth"], -e["size"]))

    best = scored[0]
    score = best["score"]
    if score >= 60:
        confidence = "high"
    elif score >= 30:
        confidence = "medium"
    else:
        confidence = "low"
    runner_up_gap = (score - scored[1]["score"]) if len(scored) > 1 else None

    name = None
    name_src = None
    if manifest.get("name"):
        name, name_src = manifest["name"], f"{manifest['source']} 清单"
    if not name:
        vi = best.get("version") or {}
        for key in ("ProductName", "FileDescription"):
            val = (vi.get(key) or "").strip()
            if val and not re.search(r"^(unreal|unity|bootstrap|electron)", val, re.I):
                name, name_src = val, f"PE {key}"
                break
    if not name:
        cleaned = _clean_name(os.path.basename(root))
        if cleaned:
            name, name_src = cleaned, "目录名"
    if not name:
        name, name_src = os.path.splitext(best["name"])[0], "exe 文件名"

    return {
        "ok": True,
        "root": root,
        "name": name,
        "name_source": name_src,
        "process": best["name"],
        "exe_path": best["path"],
        "exe_rel_path": best["rel"],
        "score": score,
        "confidence": confidence,
        "runner_up_gap": runner_up_gap,
        "why": best["why"],
        "engine": best.get("engine"),
        "manifest": manifest.get("source"),
        "scanned_exes": len(exes),
        "skipped_dirs": skipped_dirs,
        "removed": removed,
        "top": [
            {"rel": e["rel"], "score": e["score"], "size": e["size"], "why": e["why"]}
            for e in scored[:top]
        ],
    }


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    ap = argparse.ArgumentParser(description="从游戏根目录自动识别主进程")
    ap.add_argument("--dir", required=True, help="游戏根目录")
    ap.add_argument("--max-depth", type=int, default=4, help="递归深度，默认 4")
    ap.add_argument("--top", type=int, default=5, help="列出前 N 个候选")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    result = detect_game(args.dir, args.max_depth, args.top)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1

    if not result.get("ok"):
        print(f"识别失败：{result.get('error')}")
        return 1
    conf_label = {"high": "高", "medium": "中", "low": "低（需人工确认）"}[result["confidence"]]
    print(f"游戏名   : {result['name']}  （来源：{result['name_source']}）")
    print(f"主进程   : {result['process']}")
    print(f"可执行   : {result['exe_rel_path']}")
    print(f"引擎     : {result['engine'] or '未识别'}")
    print(f"平台     : {result['manifest'] or '未识别'}")
    print(f"扫描 exe : {result['scanned_exes']} 个，剔除 {len(result['removed'])} 个，"
          f"跳过 {result['skipped_dirs']} 个 mod/缓存目录")
    print(f"置信度   : {conf_label}（{result['score']} 分）")
    if result["confidence"] == "low":
        print("           ⚠ 分数偏低，可能认错了程序，请人工确认或改用 --game 直接指定")
    if result.get("runner_up_gap") is not None and result["runner_up_gap"] < 15:
        print(f"           ⚠ 与第二名只差 {result['runner_up_gap']} 分，建议人工确认")
    print("\n得分理由：")
    for w in result["why"]:
        print(f"  {w}")
    print("\n候选排名：")
    for i, c in enumerate(result["top"], 1):
        print(f"  {i}. [{c['score']:>4}] {c['rel']}  ({c['size']:,} B)")
    return 0
