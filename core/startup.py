"""Windows 开机启动管理（仅操作当前用户 HKCU Run 键，不写 C 盘文件）。

所有修改必须由调用方在获得用户明确确认后执行。
"""

from __future__ import annotations

import sys
from pathlib import Path

from .paths import base_dir, is_frozen

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_RUN_NAME = "PythonControlCenter"


def app_command() -> str:
    if is_frozen():
        exe = Path(sys.executable)
    else:
        exe = base_dir() / "main.py"
        return f'"{sys.executable}" "{exe}"'
    return f'"{exe}"'


def program_command(program_id: int) -> str:
    return f"{app_command()} --launch {program_id}"


def _open_run_key(write: bool = False):
    import winreg
    if write:
        return winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY)
    return winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY)


def get_startup_entry(name: str) -> str | None:
    try:
        import winreg
        with _open_run_key(False) as key:
            value, _ = winreg.QueryValueEx(key, name)
            return str(value)
    except Exception:
        return None


def set_startup_entry(name: str, command: str | None) -> bool:
    """command=None 表示删除该开机启动项。"""
    try:
        import winreg
        with _open_run_key(True) as key:
            if command is None:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
            else:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)
        return True
    except Exception:
        return False


def sync_program_startup(programs: list[dict]) -> bool:
    """同步所有已标记 auto_start 的程序开机启动项。"""
    try:
        import winreg
        wanted = {f"PCC_Program_{p['id']}": program_command(p["id"])
                  for p in programs if p.get("auto_start") and p.get("enabled", 1)}
        with _open_run_key(True) as key:
            existing = []
            idx = 0
            while True:
                try:
                    existing.append(winreg.EnumValue(key, idx)[0])
                    idx += 1
                except OSError:
                    break
            for name in existing:
                if name.startswith("PCC_Program_") and name not in wanted:
                    try:
                        winreg.DeleteValue(key, name)
                    except OSError:
                        pass
            for name, cmd in wanted.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, cmd)
        return True
    except Exception:
        return False
