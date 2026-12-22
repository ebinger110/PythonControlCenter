"""路径解析与文件系统安全工具。

原则：
1. 所有可写数据（配置、数据库、日志）放在 EXE 同级目录（源码运行时为项目根目录），
   绝不写入 PyInstaller 临时解包目录，也不写入 C 盘。
2. 全面兼容 Windows 中文目录与长路径。
3. 提供安全的文件名清洗，用于日志分目录。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

APP_NAME = "PythonControlCenter"
APP_TITLE = "Python Control Center"
APP_VERSION = "1.0.0"

EXCLUDED_DIR_NAMES = frozenset({
    ".venv", "venv", "env", "__pycache__", "site-packages", ".git",
    "node_modules", ".idea", ".vscode", ".pytest_cache", ".mypy_cache",
    "dist", "build", "$RECYCLE.BIN", "System Volume Information",
})


def is_frozen() -> bool:
    return getattr(sys, "frozen", False)


def base_dir() -> Path:
    """返回可写的应用根目录（源码模式=项目根，打包模式=EXE 所在目录）。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def load_stylesheet() -> str:
    """读取深色主题 QSS，并把资源占位符替换为实际图标目录（兼容源码与打包模式）。"""
    qss = resource_dir() / "resources" / "styles" / "dark_tech.qss"
    if not qss.is_file():
        return ""
    icons = (resource_dir() / "resources" / "icons").as_posix()
    return qss.read_text(encoding="utf-8").replace("{RES_ICONS}", icons)


def resource_dir() -> Path:
    """返回只读资源根目录。"""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", str(base_dir())))
    return base_dir()


def ensure_app_dirs() -> dict[str, Path]:
    root = base_dir()
    dirs = {
        "root": root,
        "config": root / "config",
        "data": root / "data",
        "logs": root / "logs",
        "icons": resource_dir() / "resources" / "icons",
        "styles": resource_dir() / "resources" / "styles",
    }
    for key in ("config", "data", "logs"):
        dirs[key].mkdir(parents=True, exist_ok=True)
    return dirs


def settings_path() -> Path:
    return ensure_app_dirs()["config"] / "settings.json"


def database_path() -> Path:
    return ensure_app_dirs()["data"] / "control_center.db"


def logs_dir() -> Path:
    return ensure_app_dirs()["logs"]


def safe_name(name: str, max_len: int = 60) -> str:
    """把任意显示名清洗成 Windows 安全文件名（保留中文）。"""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or "unknown")).strip()
    cleaned = cleaned.strip(". ")
    if not cleaned:
        cleaned = "unknown"
    return cleaned[:max_len]


def safe_path_text(path: str | os.PathLike | None) -> str:
    """统一成 Windows 可识别的绝对路径字符串，保留中文。"""
    if not path:
        return ""
    try:
        return str(Path(path).expanduser().resolve())
    except Exception:
        return str(path)


def is_under(child: str | Path, parent: str | Path) -> bool:
    """判断 child 是否位于 parent 目录内（用于安全边界检查）。"""
    try:
        c = Path(child).resolve()
        p = Path(parent).resolve()
        return c == p or p in c.parents
    except Exception:
        return False


def fallback_python() -> str:
    """返回可作为兜底解释器的真实 python.exe；打包后绝不返回 EXE 自身。"""
    if is_frozen():
        import shutil
        for name in ("python.exe", "python"):
            found = shutil.which(name)
            if found and Path(found).is_file() and Path(found).name.lower() != "pythoncontrolcenter.exe":
                return safe_path_text(found)
        return ""
    return sys.executable


def to_long_path(path: str | Path) -> str:
    """给超长 Windows 路径加 \\\\?\\ 前缀，避免 260 字符限制。"""
    text = str(path)
    if os.name == "nt" and not text.startswith("\\\\?\\") and len(text) > 240:
        return "\\\\?\\" + text
    return text
