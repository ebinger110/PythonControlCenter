"""Python 环境管理：自动发现系统 Python 与虚拟环境、校验解释器、检查依赖。

严格原则：只做只读探测与版本/依赖查询，绝不自动升级、安装或卸载任何依赖。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .database import Database, now_str
from .paths import EXCLUDED_DIR_NAMES, fallback_python, safe_path_text

STARTUPINFO_FLAGS = 0x08000000  # CREATE_NO_WINDOW，避免闪烁控制台窗口


def _run_python(python_exe: str, code: str, timeout: float = 6.0) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [python_exe, "-c", code],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, creationflags=STARTUPINFO_FLAGS if os.name == "nt" else 0,
        )
        return proc.returncode == 0, proc.stdout.strip()
    except Exception:
        return False, ""


class EnvironmentManager:
    def __init__(self, db: Database):
        self.db = db

    def validate(self, path: str | Path) -> dict:
        exe = safe_path_text(path)
        p = Path(exe)
        if not p.is_file() or p.suffix.lower() != ".exe":
            return {"valid": False, "version": "", "path": exe, "reason": "文件不存在或不是 exe"}
        ok, out = _run_python(exe,
            "import sys; print(sys.version.split()[0]); print(sys.executable)")
        if not ok or not out:
            return {"valid": False, "version": "", "path": exe, "reason": "无法执行解释器"}
        lines = out.splitlines()
        version = lines[0].strip() if lines else ""
        real = lines[1].strip() if len(lines) > 1 else exe
        return {"valid": True, "version": version, "path": real, "reason": ""}

    def detect_env_type(self, path: str | Path) -> str:
        p = Path(path)
        if (p.parent.parent / "pyvenv.cfg").is_file() or (p.parent / "pyvenv.cfg").is_file():
            return "venv"
        if "conda" in str(p).lower():
            return "conda"
        return "system"

    def display_name(self, path: str, env_type: str) -> str:
        p = Path(path)
        if env_type == "venv":
            cfg = p.parent.parent / "pyvenv.cfg"
            if cfg.is_file():
                return f"虚拟环境 · {p.parent.parent.name}"
            return f"虚拟环境 · {p.parent.name}"
        if env_type == "conda":
            return f"Conda · {p.parent.name}"
        return f"系统 Python {p.name} ({p.parent.name})"

    def discover_system_pythons(self) -> list[str]:
        candidates: list[str] = []
        # 1. PATH
        for name in ("python.exe", "python3.exe", "py.exe"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
        # 2. py launcher 列出的所有版本
        py = shutil.which("py")
        if py:
            try:
                out = subprocess.check_output(
                    [py, "-0p"], text=True, encoding="utf-8", errors="replace",
                    timeout=8, creationflags=STARTUPINFO_FLAGS if os.name == "nt" else 0,
                )
                for line in out.splitlines():
                    m = re.search(r"([A-Za-z]:\\[^\r\n]*?python\.exe)", line, re.I)
                    if m:
                        candidates.append(m.group(1))
            except Exception:
                pass
        # 3. 注册表（只读）
        try:
            import winreg
            for hive, flags in ((winreg.HKEY_CURRENT_USER, 0),
                                (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY)):
                try:
                    with winreg.OpenKey(hive, r"Software\Python\PythonCore", 0,
                                        winreg.KEY_READ | flags) as root:
                        i = 0
                        while True:
                            try:
                                ver = winreg.EnumKey(root, i)
                                with winreg.OpenKey(root, ver + r"\InstallPath") as sub:
                                    raw, _ = winreg.QueryValueEx(sub, "ExecutablePath")
                                    if raw:
                                        candidates.append(str(raw))
                                i += 1
                            except OSError:
                                break
                except OSError:
                    pass
        except Exception:
            pass
        # 4. 常见安装目录（只读探测）
        for env in ("LOCALAPPDATA", "PROGRAMDATA", "ProgramFiles"):
            base = os.environ.get(env)
            if not base:
                continue
            for folder in ("Programs\\Python", "Python"):
                parent = Path(base) / folder
                if not parent.is_dir():
                    continue
                for child in parent.iterdir():
                    if child.is_dir() and (child / "python.exe").is_file():
                        candidates.append(str(child / "python.exe"))
        seen, result = set(), []
        for c in candidates:
            norm = safe_path_text(c).lower()
            if norm not in seen and Path(c).is_file():
                seen.add(norm)
                result.append(safe_path_text(c))
        return result

    def discover_venvs(self, roots: list[str | Path], max_depth: int = 4) -> list[str]:
        result = []
        for root in roots:
            base = Path(root)
            if not base.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
                rel = Path(dirpath).relative_to(base)
                depth = len(rel.parts)
                dirnames[:] = [
                    d for d in dirnames
                    if d not in EXCLUDED_DIR_NAMES and depth + 1 <= max_depth
                    and not (Path(dirpath) / d).is_symlink()
                ]
                if "pyvenv.cfg" not in filenames:
                    continue
                for exe in (Path(dirpath) / "Scripts" / "python.exe",
                            Path(dirpath) / "bin" / "python"):
                    if exe.is_file():
                        result.append(safe_path_text(exe))
        return result

    def add_environment(self, path: str, name: str = "", is_default: bool = False,
                        notes: str = "") -> dict:
        info = self.validate(path)
        env_type = self.detect_env_type(info["path"] or path)
        record = {
            "name": name or self.display_name(info["path"] or path, env_type),
            "python_path": info["path"] or safe_path_text(path),
            "version": info["version"],
            "env_type": env_type,
            "valid": 1 if info["valid"] else 0,
            "last_checked": now_str(),
            "notes": notes or info["reason"],
            "is_default": int(is_default),
        }
        self.db.upsert_environment(record)
        if is_default:
            self.db.set_setting("default_python", record["python_path"])
        return record

    def scan_all(self, extra_roots: list[str | Path] | None = None) -> dict[str, int]:
        paths = self.discover_system_pythons()
        if extra_roots:
            paths.extend(self.discover_venvs(extra_roots))
        # 同时探测用户主目录下的常见虚拟环境目录
        home = Path.home()
        for folder in ("Documents", "Desktop", "Projects", "PycharmProjects"):
            candidate = home / folder
            if candidate.is_dir():
                paths.extend(self.discover_venvs([candidate], max_depth=3))
        seen = set()
        added = 0
        for path in paths:
            key = safe_path_text(path).lower()
            if key in seen:
                continue
            seen.add(key)
            info = self.validate(path)
            env_type = self.detect_env_type(path)
            existed = self.db.fetch_one("python_environments", "python_path=?", (path,))
            self.db.upsert_environment({
                "name": existed["name"] if existed else self.display_name(path, env_type),
                "python_path": path,
                "version": info["version"],
                "env_type": env_type,
                "valid": 1 if info["valid"] else 0,
                "last_checked": now_str(),
                "notes": "" if info["valid"] else info["reason"],
            })
            added += 1
        envs = self.db.list_environments()
        if envs and not any(e["is_default"] for e in envs):
            valid = next((e for e in envs if e["valid"]), envs[0])
            self.db.set_default_environment(valid["id"])
            self.db.set_setting("default_python", valid["python_path"])
        return {"scanned": added, "total": len(self.db.list_environments())}

    def recheck(self, env_id: int) -> dict:
        env = self.db.get_environment(env_id)
        if not env:
            return {"valid": False, "version": "", "reason": "环境不存在"}
        info = self.validate(env["python_path"])
        self.db.upsert_environment({
            "name": env["name"],
            "python_path": env["python_path"],
            "version": info["version"],
            "env_type": env["env_type"],
            "valid": 1 if info["valid"] else 0,
            "last_checked": now_str(),
            "notes": "" if info["valid"] else info["reason"],
        })
        return info

    @staticmethod
    def parse_requirements(path: Path) -> list[str]:
        """读取 requirements.txt 中的包名（忽略注释与选项行）。"""
        if not path.is_file():
            return []
        names = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            m = re.match(r"^([A-Za-z0-9_.\-\[\]]+)", line)
            if m:
                names.append(m.group(1))
        return names

    def check_dependencies(self, interpreter: str, script_path: str | None = None) -> list[dict]:
        """检查脚本附近 requirements.txt 的依赖是否齐全（只读，不安装/卸载）。"""
        py = interpreter or self.db.get_setting("default_python", "") or fallback_python()
        req_files = []
        if script_path:
            directory = Path(script_path).parent
            req_files.extend([directory / "requirements.txt", directory.parent / "requirements.txt"])
        result = []
        for req in req_files:
            if req.is_file():
                names = self.parse_requirements(req)
                if not names:
                    continue
                code = (
                    "import importlib.metadata as m, json, sys\n"
                    f"names={names!r}\n"
                    "out=[]\n"
                    "for n in names:\n"
                    "    key=n.split('[')[0].replace('_','-').lower()\n"
                    "    try:\n"
                    "        out.append((n, True, m.version(key)))\n"
                    "    except Exception:\n"
                    "        out.append((n, False, ''))\n"
                    "print(json.dumps(out, ensure_ascii=False))\n"
                )
                ok, stdout = _run_python(py, code, timeout=10)
                if ok and stdout:
                    import json
                    try:
                        for name, installed, version in json.loads(stdout.splitlines()[-1]):
                            result.append({"name": name, "installed": installed,
                                           "version": version, "file": str(req)})
                    except Exception:
                        pass
                break
        return result
