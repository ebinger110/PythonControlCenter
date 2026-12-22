"""日志中心：按程序/日期分文件保存，支持分类、轮转、搜索、清理与导出。

日志文件结构：
    logs/
      system/2026-12-23.log
      <程序安全名>/2026-12-23.log
      <程序安全名>/2026-12-23.1.log   (超过大小限制后轮转)
"""

from __future__ import annotations

import re
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .database import Database, now_str
from .paths import logs_dir, safe_name

LOG_CATEGORIES = ("START", "STOP", "STDOUT", "STDERR", "EXCEPTION", "SYSTEM")
LINE_PATTERN = re.compile(
    r"^\[(?P<time>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]\s+"
    r"\[(?P<category>[A-Z]+)\]\s+\[(?P<level>[A-Z]+)\]\s+(?P<message>.*)$"
)


class LogCenter:
    def __init__(self, db: Database, root: Path | str | None = None,
                 max_bytes: int = 5 * 1024 * 1024):
        self.db = db
        # 默认与数据库所在应用目录同级（data/ 的上一级，或测试库所在目录）
        db_parent = self.db.db_path.parent
        if db_parent.name.lower() == "data":
            default_root = db_parent.parent / "logs"
        else:
            default_root = db_parent / "logs"
        self.root = Path(root) if root else default_root
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self._lock = threading.RLock()

    def _program_dir(self, program_name: str | None) -> Path:
        folder = safe_name(program_name) if program_name else "system"
        path = self.root / folder
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _active_file(self, program_name: str | None) -> Path:
        return self._program_dir(program_name) / f"{datetime.now():%Y-%m-%d}.log"

    def _rotate_if_needed(self, file_path: Path) -> None:
        if not file_path.exists() or file_path.stat().st_size < self.max_bytes:
            return
        for idx in range(9, 0, -1):
            src = file_path.with_name(f"{file_path.stem}.{idx}{file_path.suffix}")
            dst = file_path.with_name(f"{file_path.stem}.{idx + 1}{file_path.suffix}")
            if src.exists():
                if dst.exists():
                    dst.unlink()
                src.rename(dst)
        backup = file_path.with_name(f"{file_path.stem}.1{file_path.suffix}")
        if backup.exists():
            backup.unlink()
        file_path.rename(backup)

    def write(self, program_name: str | None, category: str, message: str,
              level: str = "INFO", program_id: int | None = None,
              to_db: bool | None = None) -> None:
        """写入日志文件；关键事件同时写入 operation_logs 表。"""
        category = category.upper() if category.upper() in LOG_CATEGORIES else "SYSTEM"
        level = level.upper() if level.upper() in ("INFO", "WARN", "ERROR", "DEBUG") else "INFO"
        ts = now_str()
        line = f"[{ts}] [{category}] [{level}] {message}\n"
        with self._lock:
            target = self._active_file(program_name)
            try:
                self._rotate_if_needed(target)
                with target.open("a", encoding="utf-8", errors="replace") as fh:
                    fh.write(line)
            except OSError:
                pass
        # stdout/stderr 量大，默认只写文件，避免数据库膨胀
        if to_db is None:
            to_db = category not in ("STDOUT", "STDERR")
        if to_db:
            try:
                self.db.add_operation_log(program_id, program_name or "系统",
                                          category, message, level, ts)
            except Exception:
                pass

    def start(self, program_name: str, program_id: int | None = None,
              pid: int | None = None, extra: str = "") -> None:
        self.write(program_name, "START",
                   f"启动程序 PID={pid} {extra}".strip(), program_id=program_id)

    def stop(self, program_name: str, program_id: int | None = None,
             pid: int | None = None, reason: str = "用户主动停止") -> None:
        self.write(program_name, "STOP",
                   f"停止程序 PID={pid} 原因={reason}", program_id=program_id)

    def stdout(self, program_name: str, text: str, program_id: int | None = None) -> None:
        for line in text.splitlines():
            if line.strip():
                self.write(program_name, "STDOUT", line.rstrip(), program_id=program_id,
                           to_db=False)

    def stderr(self, program_name: str, text: str, program_id: int | None = None) -> None:
        for line in text.splitlines():
            if line.strip():
                self.write(program_name, "STDERR", line.rstrip(), level="WARN",
                           program_id=program_id, to_db=False)

    def exception(self, program_name: str, message: str,
                  program_id: int | None = None) -> None:
        self.write(program_name, "EXCEPTION", message, level="ERROR", program_id=program_id)

    def system(self, message: str, level: str = "INFO") -> None:
        self.write(None, "SYSTEM", message, level=level)

    # ---------------- 查询 / 维护 ----------------

    def _iter_files(self, program_name: str | None = None,
                    start_date: str | None = None,
                    end_date: str | None = None) -> list[Path]:
        if program_name:
            folder = self._program_dir(program_name)
            dirs = [folder]
        else:
            dirs = sorted(p for p in self.root.iterdir() if p.is_dir())
        files: list[Path] = []
        for folder in dirs:
            for f in sorted(folder.glob("*.log"), reverse=True):
                day = f.stem.split(".")[0]
                if start_date and day < start_date:
                    continue
                if end_date and day > end_date:
                    continue
                files.append(f)
        # 按文件名倒序：同一天内 .log 优先于 .1.log、.2.log 等轮转文件
        files.sort(key=lambda p: (p.stem.split(".")[0], p.name), reverse=True)
        return files

    def search(self, program_name: str | None = None,
               category: str | None = None, keyword: str | None = None,
               start_date: str | None = None, end_date: str | None = None,
               limit: int = 500, max_lines_per_file: int = 20000) -> list[dict]:
        """从日志文件读取并按条件过滤，返回按时间倒序的日志记录。

        性能保护：只从最新文件开始读、单文件最多读末尾 max_lines_per_file 行、
        凑够 limit 条立即停止，避免服务器海量日志卡死界面。
        """
        results: list[dict] = []
        cat = category.upper() if category else None
        key = keyword.lower() if keyword else None
        for file_path in self._iter_files(program_name, start_date, end_date):
            owner = file_path.parent.name
            try:
                with file_path.open("r", encoding="utf-8", errors="replace") as fh:
                    lines = fh.readlines()[-max_lines_per_file:]
            except OSError:
                continue
            for line in reversed(lines):
                match = LINE_PATTERN.match(line.rstrip("\r\n"))
                if not match:
                    continue
                row = match.groupdict()
                if cat and row["category"] != cat:
                    continue
                if key and key not in row["message"].lower() and key not in owner.lower():
                    continue
                results.append({
                    "time": row["time"],
                    "program": "系统" if owner == "system" else owner,
                    "category": row["category"],
                    "level": row["level"],
                    "message": row["message"],
                    "file": str(file_path),
                })
                if len(results) >= limit:
                    return results
        results.sort(key=lambda r: (r["time"], r["file"]), reverse=True)
        return results

    def clean_old_logs(self, retention_days: int = 30) -> int:
        """删除超过保留天数的日志文件，返回删除文件数。"""
        boundary = (datetime.now() - timedelta(days=max(1, retention_days))).strftime("%Y-%m-%d")
        removed = 0
        with self._lock:
            for folder in self.root.iterdir():
                if not folder.is_dir():
                    continue
                for f in folder.glob("*.log"):
                    day = f.stem.split(".")[0]
                    if day < boundary:
                        try:
                            f.unlink()
                            removed += 1
                        except OSError:
                            pass
                try:
                    if not any(folder.iterdir()):
                        folder.rmdir()
                except OSError:
                    pass
        return removed

    def export_logs(self, dest: str | Path, records: list[dict] | None = None) -> Path:
        rows = records if records is not None else self.search(
            limit=100000, max_lines_per_file=10 ** 9)
        target = Path(dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(f"[{r['time']}] [{r['category']}] [{r['level']}] "
                         f"[{r['program']}] {r['message']}\n")
        return target

    def open_logs_folder(self) -> None:
        import os
        if hasattr(os, "startfile"):
            os.startfile(str(self.root))  # noqa: S606 - Windows 资源管理器打开
        else:
            import subprocess
            subprocess.Popen(["explorer", str(self.root)])

    def log_folder_size(self) -> int:
        return sum(f.stat().st_size for f in self.root.rglob("*") if f.is_file())
