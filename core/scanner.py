"""程序自动扫描与 Windows 快捷方式识别。

严格原则：只扫描、解析、登记，绝不执行任何扫描到的文件。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .paths import EXCLUDED_DIR_NAMES, safe_path_text

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400


def _is_reparse_point(path: Path) -> bool:
    """识别 Windows 目录联接点/符号链接，避免扫描时误入系统卷或循环目录。"""
    if os.name != "nt":
        return False
    try:
        attrs = os.stat(path, follow_symlinks=False).st_file_attributes
        return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)
    except (OSError, AttributeError):
        return False


SUPPORTED_EXTENSIONS = {".py", ".pyw", ".lnk", ".bat", ".cmd"}
SCRIPT_EXTENSIONS = {".py", ".pyw"}
PYTHON_EXE_NAMES = {"python.exe", "pythonw.exe", "python3.exe", "python3.11.exe",
                    "python3.12.exe", "python3.13.exe", "pypy3.exe"}


def desktop_dir() -> Path:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            raw, _ = winreg.QueryValueEx(key, "Desktop")
            expanded = os.path.expandvars(raw)
            if expanded and Path(expanded).is_dir():
                return Path(expanded)
    except Exception:
        pass
    return Path.home() / "Desktop"


def start_menu_dirs() -> list[Path]:
    result = []
    appdata = os.environ.get("APPDATA")
    programdata = os.environ.get("PROGRAMDATA")
    if appdata:
        result.append(Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    if programdata:
        result.append(Path(programdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return [p for p in result if p.is_dir()]


def default_scan_dirs() -> list[str]:
    dirs = [desktop_dir()]
    dirs.extend(start_menu_dirs())
    docs = Path.home() / "Documents"
    if docs.is_dir():
        dirs.append(docs)
    seen: set[str] = set()
    output = []
    for d in dirs:
        text = safe_path_text(d)
        if text.lower() not in seen:
            seen.add(text.lower())
            output.append(text)
    return output


def parse_shortcut(lnk_path: str | Path) -> dict:
    """用 Windows Script Host 解析 .lnk 的目标、参数、工作目录（兼容中文路径）。"""
    info = {"target": "", "arguments": "", "working_dir": "", "icon": "", "description": ""}
    try:
        import win32com.client
        shell = win32com.client.Dispatch("WScript.Shell")
        shortcut = shell.CreateShortCut(str(lnk_path))
        info["target"] = safe_path_text(shortcut.TargetPath)
        info["arguments"] = shortcut.Arguments or ""
        info["working_dir"] = safe_path_text(shortcut.WorkingDirectory)
        info["icon"] = shortcut.IconLocation or ""
        info["description"] = shortcut.Description or ""
    except Exception:
        # 回退：PowerShell WScript.Shell（仍然只读，不执行目标）
        try:
            import subprocess
            ps = (
                "$s=(New-Object -ComObject WScript.Shell).CreateShortcut("
                f"'{str(lnk_path)}');"
                "Write-Output ('{0}|{1}|{2}|{3}' -f $s.TargetPath,$s.Arguments,"
                "$s.WorkingDirectory,$s.IconLocation)"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                timeout=3, text=True, encoding="utf-8", errors="replace",
            ).strip()
            parts = out.split("|", 3)
            info["target"] = safe_path_text(parts[0]) if len(parts) > 0 else ""
            info["arguments"] = parts[1] if len(parts) > 1 else ""
            info["working_dir"] = safe_path_text(parts[2]) if len(parts) > 2 else ""
            info["icon"] = parts[3] if len(parts) > 3 else ""
        except Exception:
            pass
    return info


def _split_arguments(args: str) -> list[str]:
    """按 Windows 命令行规则拆分参数，保留带引号的路径。"""
    return [part for part in re.findall(r'"[^"]*"|\S+', args or "") if part]


def guess_category(name: str) -> str:
    text = (name or "").lower()
    rules = [
        ("游戏", ("pubg", "lol", "game", "游戏", "吃鸡", "英雄联盟", "steam")),
        ("机器人", ("bot", "robot", "机器人", "自动回复", "qq机器人", "nonebot", "go-cq")),
        ("音乐", ("music", "音乐", "netease", "qq音乐", "song", "播放")),
        ("数据分析", ("data", "分析", "报表", "chart", "excel", "csv", "统计")),
        ("管理系统", ("账", "bill", "财务", "manage", "管理", "库存", "记账")),
        ("自动化", ("auto", "自动", "cron", "script", "定时", "签到", "爬虫")),
        ("工具", ("tool", "工具", "helper", "utility", "gui", "客户端")),
    ]
    for category, keywords in rules:
        if any(k in text for k in keywords):
            return category
    return "其他"


def _display_name(path: Path) -> str:
    stem = path.stem
    stem = re.sub(r"^\[[^\]]+\]\s*", "", stem)
    return stem.strip() or path.name


def _normalize(path: str) -> str:
    return safe_path_text(path).rstrip("\\/").lower()


class Scanner:
    def __init__(self, db=None):
        self.db = db
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def _known_paths(self) -> set[str]:
        if not self.db:
            return set()
        return {_normalize(p["path"]) for p in self.db.list_programs()}

    def scan_paths(self, directories: list[str | Path], recursive: bool = True,
                   include_existing: bool = False, max_depth: int = 8) -> list[dict]:
        """扫描指定目录列表，返回去重后的程序记录（只登记不执行）。

        使用 os.walk 主动剪枝黑名单目录、跳过系统联接点与超深目录，避免在大盘上长时间卡住。
        """
        self._cancelled = False
        known = set() if include_existing else self._known_paths()
        found: dict[str, dict] = {}
        for directory in directories:
            root = Path(directory)
            if not root.exists():
                continue
            if root.is_file():
                entries = [root]
            elif recursive:
                entries = []
                for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                    if self._cancelled:
                        return list(found.values())
                    rel = Path(dirpath).relative_to(root)
                    depth = len(rel.parts)
                    dirnames[:] = [
                        d for d in dirnames
                        if d not in EXCLUDED_DIR_NAMES
                        and depth + 1 <= max_depth
                        and not (Path(dirpath) / d).is_symlink()
                        and not _is_reparse_point(Path(dirpath) / d)
                    ]
                    for name in filenames:
                        entries.append(Path(dirpath) / name)
            else:
                entries = [p for p in root.glob("*") if p.is_file()]

            for entry in entries:
                if self._cancelled:
                    return list(found.values())
                try:
                    if not entry.is_file():
                        continue
                    if entry.suffix.lower() not in SUPPORTED_EXTENSIONS:
                        continue
                    record = self._build_record(entry)
                    if not record:
                        continue
                    key = _normalize(record["path"])
                    if not key or key in known or key in found:
                        continue
                    found[key] = record
                except (OSError, PermissionError):
                    continue
        return list(found.values())

    def _build_record(self, entry: Path) -> dict | None:
        ext = entry.suffix.lower()
        source = safe_path_text(entry)
        base = {
            "display_name": _display_name(entry),
            "original_name": entry.name,
            "source_path": source,
            "file_type": ext.lstrip("."),
            "interpreter": "",
            "arguments": "",
            "working_dir": safe_path_text(entry.parent),
            "category": guess_category(entry.stem),
            "notes": "",
            "icon_path": "",
            "in_batch_launch": 1,
            "favorite": 0,
            "enabled": 1,
        }
        if ext in SCRIPT_EXTENSIONS or ext in (".bat", ".cmd"):
            base["path"] = source
            return base
        if ext == ".lnk":
            info = parse_shortcut(entry)
            target = info["target"]
            if not target:
                return None
            target_path = Path(target)
            target_ext = target_path.suffix.lower()
            args = info["arguments"] or ""
            interp = ""
            actual = target
            workdir = info["working_dir"] or safe_path_text(target_path.parent)
            # 快捷方式指向 python.exe 并带脚本参数：拆出解释器与脚本
            if target_path.name.lower() in PYTHON_EXE_NAMES:
                tokens = _split_arguments(args)
                script = None
                for idx, token in enumerate(tokens):
                    candidate = token.strip('"')
                    if Path(candidate).suffix.lower() in SCRIPT_EXTENSIONS:
                        script = candidate
                        remaining = tokens[:idx] + tokens[idx + 1:]
                        args = " ".join(remaining)
                        break
                if script:
                    interp = target
                    actual = safe_path_text(script)
                    workdir = info["working_dir"] or safe_path_text(Path(script).parent)
                else:
                    # 只有解释器没有脚本，不作为可启动程序登记
                    return None
            elif target_ext in SCRIPT_EXTENSIONS or target_ext in (".bat", ".cmd"):
                actual = target
                if "-m" in args:
                    interp = target
            elif target_ext == ".exe":
                # 普通 exe 快捷方式：保留为可执行程序，由用户决定是否编辑
                actual = target
                base["notes"] = "来自快捷方式（exe 目标），可在编辑中调整解释器/参数"
            else:
                return None
            base.update({
                "display_name": _display_name(entry) or _display_name(Path(actual)),
                "path": actual,
                "interpreter": interp,
                "arguments": args,
                "working_dir": workdir,
                "category": guess_category(entry.stem + " " + Path(actual).stem),
                "icon_path": info["icon"].split(",")[0].strip() if info["icon"] else "",
                "notes": info["description"] or base["notes"],
            })
            return base
        return None

    def import_records(self, records: list[dict]) -> int:
        """把扫描结果写入数据库（按路径去重），返回新增数量。"""
        if not self.db:
            return 0
        known = self._known_paths()
        added = 0
        for r in records:
            key = _normalize(r["path"])
            if key in known:
                continue
            fields = ("display_name", "original_name", "path", "interpreter", "arguments",
                      "working_dir", "category", "notes", "icon_path", "in_batch_launch",
                      "favorite", "enabled")
            self.db.add_program({k: r.get(k, "") for k in fields})
            known.add(key)
            added += 1
        return added
