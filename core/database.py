"""SQLite 数据层：程序配置、分类、进程历史、操作日志、启动分组、Python 环境、系统设置。

设计要点：
- 每次操作使用短连接 + WAL 模式，避免 GUI 线程与监控线程互相阻塞。
- 内置 schema 版本（PRAGMA user_version）与自动迁移。
- 提供备份、恢复与配置导入导出所需的数据读写接口。
- 删除程序配置只影响数据库，绝不触碰原始文件。
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from .paths import database_path

SCHEMA_VERSION = 1

DEFAULT_CATEGORIES = [
    ("工具", "#38bdf8", 1),
    ("游戏", "#a78bfa", 2),
    ("机器人", "#34d399", 3),
    ("音乐", "#fb7185", 4),
    ("数据分析", "#fbbf24", 5),
    ("管理系统", "#60a5fa", 6),
    ("自动化", "#2dd4bf", 7),
    ("其他", "#94a3b8", 8),
]

DEFAULT_SETTINGS: dict[str, Any] = {
    "default_python": "",
    "scan_dirs": "[]",
    "batch_launch_interval": "0.8",
    "log_retention_days": "30",
    "auto_scan_on_start": "false",
    "refresh_interval_ms": "1500",
    "theme": "dark_tech",
    "window_geometry": "",
    "log_max_bytes": str(5 * 1024 * 1024),
    "close_ask_on_exit": "true",
    "auto_start_app": "false",
    "log_stdout_to_db": "false",
}

PROGRAM_FIELDS = [
    "display_name", "original_name", "path", "interpreter", "arguments",
    "working_dir", "category", "notes", "icon_path", "in_batch_launch",
    "auto_start", "launch_delay", "auto_restart", "max_restarts",
    "restart_interval", "failure_protection", "favorite", "enabled",
    "created_at", "updated_at", "last_launch_at", "last_exit_code",
]

PROGRAM_DEFAULTS: dict[str, Any] = {
    "display_name": "", "original_name": "", "path": "", "interpreter": "",
    "arguments": "", "working_dir": "", "category": "其他", "notes": "",
    "icon_path": "", "in_batch_launch": 1, "auto_start": 0,
    "launch_delay": 0.0, "auto_restart": 0, "max_restarts": 3,
    "restart_interval": 3.0, "failure_protection": 1, "favorite": 0,
    "enabled": 1, "last_exit_code": None,
}


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Database:
    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path) if db_path else database_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.initialize()

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 30000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        with self._lock, self.connect() as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                color TEXT NOT NULL DEFAULT '#38bdf8',
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS programs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                display_name TEXT NOT NULL,
                original_name TEXT NOT NULL DEFAULT '',
                path TEXT NOT NULL,
                interpreter TEXT NOT NULL DEFAULT '',
                arguments TEXT NOT NULL DEFAULT '',
                working_dir TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '其他',
                notes TEXT NOT NULL DEFAULT '',
                icon_path TEXT NOT NULL DEFAULT '',
                in_batch_launch INTEGER NOT NULL DEFAULT 1,
                auto_start INTEGER NOT NULL DEFAULT 0,
                launch_delay REAL NOT NULL DEFAULT 0.0,
                auto_restart INTEGER NOT NULL DEFAULT 0,
                max_restarts INTEGER NOT NULL DEFAULT 3,
                restart_interval REAL NOT NULL DEFAULT 3.0,
                failure_protection INTEGER NOT NULL DEFAULT 1,
                favorite INTEGER NOT NULL DEFAULT 0,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_launch_at TEXT,
                last_exit_code INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_programs_path ON programs(path);
            CREATE INDEX IF NOT EXISTS idx_programs_category ON programs(category);

            CREATE TABLE IF NOT EXISTS process_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                program_id INTEGER,
                program_name TEXT NOT NULL,
                pid INTEGER,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                exit_code INTEGER,
                status TEXT NOT NULL DEFAULT 'running',
                duration_seconds REAL DEFAULT 0,
                launch_source TEXT DEFAULT 'manual'
            );
            CREATE INDEX IF NOT EXISTS idx_history_started ON process_history(started_at);
            CREATE INDEX IF NOT EXISTS idx_history_program ON process_history(program_id);

            CREATE TABLE IF NOT EXISTS operation_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                program_id INTEGER,
                program_name TEXT NOT NULL DEFAULT '',
                level TEXT NOT NULL DEFAULT 'INFO',
                category TEXT NOT NULL DEFAULT 'SYSTEM',
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_oplogs_created ON operation_logs(created_at);
            CREATE INDEX IF NOT EXISTS idx_oplogs_program ON operation_logs(program_id);

            CREATE TABLE IF NOT EXISTS launch_groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                description TEXT NOT NULL DEFAULT '',
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS launch_group_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL,
                program_id INTEGER NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                launch_delay REAL NOT NULL DEFAULT 0.0,
                UNIQUE(group_id, program_id),
                FOREIGN KEY(group_id) REFERENCES launch_groups(id) ON DELETE CASCADE,
                FOREIGN KEY(program_id) REFERENCES programs(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS python_environments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                python_path TEXT NOT NULL UNIQUE,
                version TEXT NOT NULL DEFAULT '',
                env_type TEXT NOT NULL DEFAULT 'system',
                is_default INTEGER NOT NULL DEFAULT 0,
                valid INTEGER NOT NULL DEFAULT 1,
                last_checked TEXT,
                notes TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """)
            ts = now_str()
            for name, color, order in DEFAULT_CATEGORIES:
                conn.execute(
                    "INSERT OR IGNORE INTO categories(name, color, sort_order, created_at) VALUES (?,?,?,?)",
                    (name, color, order, ts),
                )
            for key, value in DEFAULT_SETTINGS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO app_settings(key, value, updated_at) VALUES (?,?,?)",
                    (key, value, ts),
                )
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version < SCHEMA_VERSION:
                self._migrate(conn, version)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @staticmethod
    def _migrate(conn: sqlite3.Connection, from_version: int) -> None:
        """未来版本在此按序追加迁移脚本；当前为 v1 基线。"""
        if from_version < 1:
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_oplogs_category ON operation_logs(category)"
            )

    # ---------------- 通用查询 ----------------

    def fetch_all(self, table: str, where: str = "", params: Iterable = (),
                  order_by: str = "id") -> list[dict]:
        allowed = {
            "categories", "programs", "process_history", "operation_logs",
            "launch_groups", "launch_group_items", "python_environments", "app_settings",
        }
        if table not in allowed:
            raise ValueError(f"不允许访问的数据表: {table}")
        if table == "app_settings" and order_by == "id":
            order_by = "key"
        sql = f"SELECT * FROM {table}"
        if where:
            sql += f" WHERE {where}"
        sql += f" ORDER BY {order_by}"
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]

    def fetch_one(self, table: str, where: str, params: Iterable = (),
                  order_by: str = "id") -> dict | None:
        rows = self.fetch_all(table, where, params, order_by)
        return rows[0] if rows else None

    def execute(self, sql: str, params: Iterable = ()) -> int:
        with self._lock, self.connect() as conn:
            cur = conn.execute(sql, tuple(params))
            return cur.lastrowid or cur.rowcount

    def executemany(self, sql: str, seq: Iterable[Iterable]) -> int:
        with self._lock, self.connect() as conn:
            cur = conn.executemany(sql, seq)
            return cur.rowcount

    # ---------------- 程序 ----------------

    def list_programs(self) -> list[dict]:
        return self.fetch_all("programs")

    def get_program(self, program_id: int) -> dict | None:
        return self.fetch_one("programs", "id=?", (program_id,))

    def get_program_by_path(self, path: str) -> dict | None:
        return self.fetch_one("programs", "path=?", (path,))

    def add_program(self, data: dict) -> int:
        payload = {**PROGRAM_DEFAULTS, **data}
        payload.pop("id", None)
        ts = now_str()
        payload.setdefault("created_at", ts)
        payload["updated_at"] = ts
        cols = [k for k in PROGRAM_FIELDS if k in payload]
        sql = "INSERT INTO programs ({}) VALUES ({})".format(
            ", ".join(cols), ", ".join("?" for _ in cols)
        )
        return self.execute(sql, [payload[c] for c in cols])

    def update_program(self, program_id: int, data: dict) -> bool:
        payload = {k: v for k, v in data.items() if k in PROGRAM_FIELDS and k != "id"}
        if not payload:
            return False
        payload["updated_at"] = now_str()
        cols = list(payload.keys())
        sql = "UPDATE programs SET {} WHERE id=?".format(
            ", ".join(f"{c}=?" for c in cols)
        )
        return self.execute(sql, [*[payload[c] for c in cols], program_id]) > 0

    def delete_program(self, program_id: int) -> bool:
        """仅删除程序配置记录，绝不删除磁盘上的原始文件。"""
        return self.execute("DELETE FROM programs WHERE id=?", (program_id,)) > 0

    def delete_programs(self, program_ids: list[int]) -> int:
        if not program_ids:
            return 0
        marks = ",".join("?" for _ in program_ids)
        return self.execute(f"DELETE FROM programs WHERE id IN ({marks})", program_ids)

    # ---------------- 分类 ----------------

    def list_categories(self) -> list[dict]:
        return self.fetch_all("categories", where="1=1", order_by="sort_order, id")

    def add_category(self, name: str, color: str = "#38bdf8", sort_order: int = 99) -> int:
        return self.execute(
            "INSERT INTO categories(name, color, sort_order, created_at) VALUES (?,?,?,?)",
            (name, color, sort_order, now_str()),
        )

    def delete_category(self, category_id: int) -> bool:
        return self.execute("DELETE FROM categories WHERE id=?", (category_id,)) > 0

    # ---------------- 运行历史 ----------------

    def start_history(self, program_id: int | None, program_name: str, pid: int | None,
                      launch_source: str = "manual") -> int:
        return self.execute(
            """INSERT INTO process_history
               (program_id, program_name, pid, started_at, status, launch_source)
               VALUES (?,?,?,?,?,?)""",
            (program_id, program_name, pid, now_str(), "running", launch_source),
        )

    def finish_history(self, history_id: int, exit_code: int | None, status: str,
                       duration_seconds: float = 0.0) -> None:
        self.execute(
            """UPDATE process_history
               SET ended_at=?, exit_code=?, status=?, duration_seconds=? WHERE id=?""",
            (now_str(), exit_code, status, max(0.0, duration_seconds), history_id),
        )

    def list_history(self, limit: int = 200, program_id: int | None = None) -> list[dict]:
        with self.connect() as conn:
            if program_id is not None:
                rows = conn.execute(
                    "SELECT * FROM process_history WHERE program_id=? ORDER BY id DESC LIMIT ?",
                    (program_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM process_history ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            return [dict(r) for r in rows]

    def runtime_ranking(self, days: int = 7, limit: int = 10) -> list[dict]:
        since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                """SELECT program_name,
                          ROUND(SUM(duration_seconds), 1) AS total_seconds,
                          COUNT(*) AS launch_count
                   FROM process_history
                   WHERE started_at >= ?
                   GROUP BY program_name
                   ORDER BY total_seconds DESC
                   LIMIT ?""",
                (since, limit),
            ).fetchall()]

    def daily_launch_counts(self, days: int = 7) -> list[dict]:
        result = []
        today = datetime.now().date()
        with self.connect() as conn:
            for offset in range(days - 1, -1, -1):
                day = today - timedelta(days=offset)
                prefix = day.strftime("%Y-%m-%d")
                row = conn.execute(
                    "SELECT COUNT(*) FROM process_history WHERE started_at LIKE ?",
                    (prefix + "%",),
                ).fetchone()
                result.append({"date": prefix, "count": row[0]})
        return result

    # ---------------- 操作日志 ----------------

    def add_operation_log(self, program_id: int | None, program_name: str,
                          category: str, message: str, level: str = "INFO",
                          created_at: str | None = None) -> int:
        return self.execute(
            """INSERT INTO operation_logs
               (program_id, program_name, level, category, message, created_at)
               VALUES (?,?,?,?,?,?)""",
            (program_id, program_name or "", level, category, message, created_at or now_str()),
        )

    def list_operation_logs(self, limit: int = 300, program_id: int | None = None,
                            category: str | None = None, keyword: str | None = None,
                            start_date: str | None = None, end_date: str | None = None) -> list[dict]:
        clauses, params = [], []
        if program_id is not None:
            clauses.append("program_id=?")
            params.append(program_id)
        if category:
            clauses.append("category=?")
            params.append(category)
        if keyword:
            clauses.append("message LIKE ?")
            params.append(f"%{keyword}%")
        if start_date:
            clauses.append("created_at >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("created_at <= ?")
            params.append(end_date + " 23:59:59")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                f"SELECT * FROM operation_logs{where} ORDER BY id DESC LIMIT ?",
                (*params, limit),
            ).fetchall()]

    def clear_operation_logs(self, before_days: int | None = None) -> int:
        if before_days is None:
            return self.execute("DELETE FROM operation_logs")
        boundary = (datetime.now() - timedelta(days=before_days)).strftime("%Y-%m-%d %H:%M:%S")
        return self.execute("DELETE FROM operation_logs WHERE created_at < ?", (boundary,))

    # ---------------- 启动分组 ----------------

    def list_groups(self) -> list[dict]:
        return self.fetch_all("launch_groups", where="1=1", order_by="sort_order, id")

    def get_group(self, group_id: int) -> dict | None:
        return self.fetch_one("launch_groups", "id=?", (group_id,))

    def add_group(self, name: str, description: str = "", sort_order: int = 0) -> int:
        return self.execute(
            "INSERT INTO launch_groups(name, description, sort_order, created_at) VALUES (?,?,?,?)",
            (name, description, sort_order, now_str()),
        )

    def update_group(self, group_id: int, name: str, description: str) -> bool:
        return self.execute(
            "UPDATE launch_groups SET name=?, description=? WHERE id=?",
            (name, description, group_id),
        ) > 0

    def delete_group(self, group_id: int) -> bool:
        return self.execute("DELETE FROM launch_groups WHERE id=?", (group_id,)) > 0

    def list_group_items(self, group_id: int) -> list[dict]:
        return self.fetch_all(
            "launch_group_items", "group_id=?", (group_id,), order_by="sort_order, id"
        )

    def set_group_items(self, group_id: int,
                        items: list[tuple[int, int, float]]) -> None:
        """items: [(program_id, sort_order, launch_delay), ...]"""
        with self._lock, self.connect() as conn:
            conn.execute("DELETE FROM launch_group_items WHERE group_id=?", (group_id,))
            conn.executemany(
                """INSERT INTO launch_group_items
                   (group_id, program_id, sort_order, launch_delay) VALUES (?,?,?,?)""",
                [(group_id, pid, order, delay) for pid, order, delay in items],
            )

    # ---------------- Python 环境 ----------------

    def list_environments(self) -> list[dict]:
        return self.fetch_all("python_environments", where="1=1", order_by="is_default DESC, id")

    def get_environment(self, env_id: int) -> dict | None:
        return self.fetch_one("python_environments", "id=?", (env_id,))

    def upsert_environment(self, data: dict) -> int:
        path = data["python_path"]
        existing = self.fetch_one("python_environments", "python_path=?", (path,))
        if existing:
            fields = [k for k in ("name", "version", "env_type", "valid", "last_checked", "notes")
                      if k in data]
            if fields:
                self.execute(
                    "UPDATE python_environments SET {} WHERE id=?".format(
                        ", ".join(f"{f}=?" for f in fields)
                    ),
                    [*[data[f] for f in fields], existing["id"]],
                )
            if data.get("is_default"):
                self.set_default_environment(existing["id"])
            return existing["id"]
        return self.execute(
            """INSERT INTO python_environments
               (name, python_path, version, env_type, is_default, valid, last_checked, notes)
               VALUES (?,?,?,?,?,?,?,?)""",
            (data.get("name", Path(path).parent.name), path,
             data.get("version", ""), data.get("env_type", "system"),
             1 if data.get("is_default") else 0, 1 if data.get("valid", True) else 0,
             data.get("last_checked", now_str()), data.get("notes", "")),
        )

    def set_default_environment(self, env_id: int) -> None:
        with self._lock, self.connect() as conn:
            conn.execute("UPDATE python_environments SET is_default=0")
            conn.execute("UPDATE python_environments SET is_default=1 WHERE id=?", (env_id,))

    def delete_environment(self, env_id: int) -> bool:
        return self.execute("DELETE FROM python_environments WHERE id=?", (env_id,)) > 0

    # ---------------- 设置 ----------------

    def get_setting(self, key: str, default: Any = "") -> str:
        row = self.fetch_one("app_settings", "key=?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: Any) -> None:
        text = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)
        with self._lock, self.connect() as conn:
            conn.execute(
                """INSERT INTO app_settings(key, value, updated_at) VALUES (?,?,?)
                   ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
                (key, text, now_str()),
            )

    def all_settings(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self.fetch_all("app_settings")}

    # ---------------- 仪表盘统计 ----------------

    def dashboard_stats(self, runtime_statuses: dict[int, str] | None = None) -> dict[str, int]:
        """runtime_statuses: {program_id: status} 由进程管理器提供实时覆盖。"""
        runtime_statuses = runtime_statuses or {}
        programs = self.list_programs()
        running = sum(1 for p in programs if runtime_statuses.get(p["id"]) in
                      ("starting", "running", "stopping"))
        failed = sum(1 for p in programs if runtime_statuses.get(p["id"]) in
                     ("launch_failed", "crashed"))
        today = datetime.now().strftime("%Y-%m-%d")
        with self.connect() as conn:
            launches = conn.execute(
                "SELECT COUNT(*) FROM process_history WHERE started_at LIKE ?", (today + "%",)
            ).fetchone()[0]
            seconds = conn.execute(
                "SELECT COALESCE(SUM(duration_seconds), 0) FROM process_history WHERE started_at LIKE ?",
                (today + "%",),
            ).fetchone()[0]
        return {
            "total": len(programs),
            "running": running,
            "stopped": len(programs) - running - failed,
            "failed": failed,
            "today_launches": launches,
            "today_runtime_seconds": float(seconds),
        }

    # ---------------- 备份 / 导入导出 ----------------

    def backup(self, dest: str | Path | None = None) -> Path:
        target = Path(dest) if dest else self.db_path.parent / (
            f"control_center_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            src = sqlite3.connect(str(self.db_path))
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
        return target

    def restore(self, backup_file: str | Path) -> None:
        source = Path(backup_file)
        if not source.is_file():
            raise FileNotFoundError(source)
        with sqlite3.connect(str(source)) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise ValueError("备份数据库版本高于当前程序，请升级后再恢复")
        with self._lock:
            shutil.copy2(source, self.db_path)
        self.initialize()

    def export_config(self, dest: str | Path) -> Path:
        """导出所有程序配置、分组、环境、设置（不包含运行历史与操作日志）。"""
        programs_by_id = {p["id"]: p for p in self.list_programs()}
        groups_by_id = {g["id"]: g for g in self.list_groups()}
        exported_items = []
        for item in self.fetch_all("launch_group_items"):
            prog = programs_by_id.get(item["program_id"])
            grp = groups_by_id.get(item["group_id"])
            if prog and grp:
                exported_items.append({
                    "group_name": grp["name"],
                    "program_path": prog["path"],
                    "sort_order": item["sort_order"],
                    "launch_delay": item["launch_delay"],
                })
        data = {
            "app": "PythonControlCenter",
            "version": SCHEMA_VERSION,
            "exported_at": now_str(),
            "programs": self.list_programs(),
            "categories": self.list_categories(),
            "groups": self.list_groups(),
            "group_items": exported_items,
            "environments": self.list_environments(),
            "settings": self.all_settings(),
        }
        target = Path(dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    def import_config(self, source: str | Path, merge: bool = True) -> dict[str, int]:
        """导入配置。merge=True 按路径去重合并，False 先清空程序/分组再导入。"""
        data = json.loads(Path(source).read_text(encoding="utf-8"))
        if data.get("app") != "PythonControlCenter":
            raise ValueError("不是有效的 Python Control Center 配置文件")
        counts = {"programs": 0, "groups": 0, "environments": 0}
        with self._lock, self.connect() as conn:
            if not merge:
                conn.execute("DELETE FROM launch_group_items")
                conn.execute("DELETE FROM launch_groups")
                conn.execute("DELETE FROM programs")
            path_to_id: dict[str, int] = {}
            for row in conn.execute("SELECT id, path FROM programs").fetchall():
                path_to_id[row["path"]] = row["id"]
            for item in data.get("categories", []):
                conn.execute(
                    "INSERT OR IGNORE INTO categories(name, color, sort_order, created_at) VALUES (?,?,?,?)",
                    (item["name"], item.get("color", "#38bdf8"),
                     item.get("sort_order", 99), item.get("created_at", now_str())),
                )
            for item in data.get("programs", []):
                payload = {**PROGRAM_DEFAULTS, **item}
                payload.pop("id", None)
                existing = path_to_id.get(payload["path"])
                if existing:
                    payload["updated_at"] = now_str()
                    cols = [k for k in PROGRAM_FIELDS if k in payload]
                    conn.execute(
                        "UPDATE programs SET {} WHERE id=?".format(", ".join(f"{c}=?" for c in cols)),
                        [*[payload[c] for c in cols], existing],
                    )
                else:
                    cols = [k for k in PROGRAM_FIELDS if k in payload]
                    cur = conn.execute(
                        "INSERT INTO programs ({}) VALUES ({})".format(
                            ", ".join(cols), ", ".join("?" for _ in cols)
                        ),
                        [payload[c] for c in cols],
                    )
                    path_to_id[payload["path"]] = cur.lastrowid
                counts["programs"] += 1
            for item in data.get("environments", []):
                conn.execute(
                    """INSERT OR IGNORE INTO python_environments
                       (name, python_path, version, env_type, is_default, valid, last_checked, notes)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (item.get("name", ""), item["python_path"], item.get("version", ""),
                     item.get("env_type", "system"), item.get("is_default", 0),
                     item.get("valid", 1), item.get("last_checked"), item.get("notes", "")),
                )
                counts["environments"] += 1
            for item in data.get("groups", []):
                conn.execute(
                    "INSERT OR IGNORE INTO launch_groups(name, description, sort_order, created_at) VALUES (?,?,?,?)",
                    (item["name"], item.get("description", ""), item.get("sort_order", 0),
                     item.get("created_at", now_str())),
                )
                counts["groups"] += 1
            group_ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM launch_groups")}
            for item in data.get("group_items", []):
                gid = group_ids.get(item.get("group_name", ""))
                pid = path_to_id.get(item.get("program_path", ""))
                if gid and pid:
                    conn.execute(
                        """INSERT OR IGNORE INTO launch_group_items
                           (group_id, program_id, sort_order, launch_delay) VALUES (?,?,?,?)""",
                        (gid, pid, item.get("sort_order", 0), item.get("launch_delay", 0.0)),
                    )
            for key, value in data.get("settings", {}).items():
                conn.execute(
                    """INSERT INTO app_settings(key, value, updated_at) VALUES (?,?,?)
                       ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                    (key, value, now_str()),
                )
        return counts
