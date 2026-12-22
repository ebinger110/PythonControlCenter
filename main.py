"""Python Control Center 入口。

用法：
    python main.py                  启动管理中心
    python main.py --launch 3       启动管理中心并自动运行 ID=3 的程序
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from core.database import Database
from core.logger import LogCenter
from core.paths import APP_NAME, resource_dir, settings_path
from ui.main_window import MainWindow

SERVER_NAME = "PythonControlCenter_SingleInstance"


def load_style(app: QApplication) -> None:
    qss = resource_dir() / "resources" / "styles" / "dark_tech.qss"
    if qss.is_file():
        app.setStyleSheet(qss.read_text(encoding="utf-8"))


def ensure_settings_file(db: Database) -> None:
    """首次运行时在可写目录生成 config/settings.json，与数据库设置保持一致。"""
    import json
    path = settings_path()
    if path.is_file():
        return
    try:
        raw = db.all_settings()
        data = {
            "default_python": raw.get("default_python", ""),
            "scan_dirs": json.loads(raw.get("scan_dirs", "[]")),
            "batch_launch_interval": float(raw.get("batch_launch_interval", 0.8)),
            "log_retention_days": int(raw.get("log_retention_days", 30)),
            "auto_scan_on_start": raw.get("auto_scan_on_start", "false").lower() == "true",
            "refresh_interval_ms": int(raw.get("refresh_interval_ms", 1500)),
            "theme": raw.get("theme", "dark_tech"),
            "window_geometry": raw.get("window_geometry", ""),
            "window_position": raw.get("window_position", "remember"),
            "log_max_bytes": int(raw.get("log_max_bytes", 5242880)),
            "close_ask_on_exit": raw.get("close_ask_on_exit", "true").lower() == "true",
            "auto_start_app": raw.get("auto_start_app", "false").lower() == "true",
            "log_stdout_to_db": raw.get("log_stdout_to_db", "false").lower() == "true",
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Python Control Center")
    parser.add_argument("--launch", type=int, default=None, help="启动后自动运行指定程序 ID")
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    load_style(app)

    # 全局异常捕获，写入日志而非静默崩溃
    try:
        db = Database()
        ensure_settings_file(db)
        log = LogCenter(db)
    except Exception as exc:
        QMessageBox.critical(None, "初始化失败", f"无法初始化数据库或日志目录：\n{exc}")
        return 1

    def _excepthook(exc_type, exc_value, exc_tb):
        import traceback
        log.exception("主程序", "".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = _excepthook

    # 单实例检测：避免开机启动多个程序时重复打开多个管理中心
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if socket.waitForConnected(400):
        if args.launch is not None:
            socket.write(f"launch:{args.launch}".encode("utf-8"))
            socket.flush()
            socket.waitForBytesWritten(500)
        socket.disconnectFromServer()
        return 0
    socket.deleteLater()

    server = QLocalServer()
    QLocalServer.removeServer(SERVER_NAME)
    server.listen(SERVER_NAME)

    window = MainWindow(db, auto_launch_id=args.launch)

    def _on_new_connection():
        conn = server.nextPendingConnection()
        if not conn:
            return
        conn.readyRead.connect(lambda: _handle_message(conn))

    def _handle_message(conn: QLocalSocket):
        data = bytes(conn.readAll()).decode("utf-8", errors="replace").strip()
        if data.startswith("launch:"):
            try:
                pid = int(data.split(":", 1)[1])
                window.pm.start_program(pid, "auto_start")
            except ValueError:
                pass
        conn.disconnectFromServer()

    server.newConnection.connect(_on_new_connection)
    QTimer.singleShot(0, window.show)
    result = app.exec()
    server.close()
    return result


if __name__ == "__main__":
    sys.exit(main())
