"""单个程序的独立实时日志窗口：修 bug 时可只看这一个程序的输出。"""

from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QTextEdit, QVBoxLayout, QWidget,
)

from .common import IconButton


class LiveLogWindow(QWidget):
    """非模态独立窗口，实时显示指定程序的 stdout / stderr 与启停事件。"""

    def __init__(self, db, pm, log_center, program_id: int, parent=None):
        super().__init__(parent)
        self.db = db
        self.pm = pm
        self.log_center = log_center
        self.program_id = program_id
        self.program = db.get_program(program_id) or {}
        self.name = self.program.get("display_name", f"程序 {program_id}")
        self.setWindowTitle(f"实时日志 · {self.name}")
        # 必须是独立顶层窗口，带标题栏与右上角关闭按钮，不能嵌在主窗口里
        self.setWindowFlags(Qt.Window | Qt.WindowCloseButtonHint | Qt.WindowMinimizeButtonHint)
        self.resize(920, 580)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self._build_ui()
        self._load_history()

        pm.output_ready.connect(self._on_output)
        pm.program_started.connect(self._on_started)
        pm.program_stopped.connect(self._on_stopped)
        pm.program_failed.connect(self._on_failed)
        self._update_status()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        bar = QHBoxLayout()
        self.lbl_status = QLabel()
        self.lbl_status.setObjectName("StatusOk")
        bar.addWidget(self.lbl_status)
        bar.addStretch()
        self.btn_start = IconButton("启动程序", object_name="Success")
        self.btn_stop = IconButton("停止程序", object_name="Danger")
        self.btn_close = IconButton("关闭窗口（不停止程序）")
        self.btn_clear = IconButton("清空显示")
        self.btn_open_dir = IconButton("打开日志目录")
        self.cb_autoscroll = QCheckBox("自动滚动")
        self.cb_autoscroll.setChecked(True)
        self.cb_close_on_exit = QCheckBox("程序结束后自动关窗")
        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText("仅看包含关键词的行...")
        self.ed_filter.setFixedWidth(180)
        self.ed_filter.textChanged.connect(self._apply_filter)
        for w in (self.ed_filter, self.cb_autoscroll, self.cb_close_on_exit,
                  self.btn_start, self.btn_stop, self.btn_clear,
                  self.btn_open_dir, self.btn_close):
            bar.addWidget(w)
        root.addLayout(bar)

        self.text = QTextEdit()
        self.text.setObjectName("LiveLogText")
        self.text.setReadOnly(True)
        self.text.document().setMaximumBlockCount(6000)
        self.text.document().setDocumentMargin(8)
        root.addWidget(self.text, 1)

        self.btn_start.clicked.connect(self._start)
        self.btn_stop.clicked.connect(self._stop)
        self.btn_close.clicked.connect(self.close)
        self.btn_clear.clicked.connect(self.text.clear)
        self.btn_open_dir.clicked.connect(self._open_log_dir)
        QShortcut(QKeySequence("Esc"), self, activated=self.close)

    def _load_history(self) -> None:
        try:
            rows = self.log_center.search(program_name=self.name, limit=200, max_lines_per_file=4000)
            rows.reverse()
            for r in rows:
                self._append(f"[{r['time']}] [{r['category']}] {r['message']}",
                             r["category"] in ("STDERR", "EXCEPTION"))
        except Exception:
            pass
        self.text.moveCursor(QTextCursor.End)

    def _append(self, text: str, is_error: bool = False) -> None:
        if not text:
            return
        color = "#fca5a5" if is_error else "#cfe6ff"
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.text.append(f'<span style="color:{color};white-space:pre-wrap;">{safe}</span>')
        if self.cb_autoscroll.isChecked():
            self.text.moveCursor(QTextCursor.End)
            self.text.ensureCursorVisible()

    def _apply_filter(self, _text: str = "") -> None:
        # 关键词仅用于快速定位，不隐藏历史内容，避免误以为日志丢失
        key = self.ed_filter.text().strip()
        if not key:
            return
        cursor = self.text.textCursor()
        cursor.movePosition(QTextCursor.Start)
        found = self.text.document().find(key, cursor)
        if not found.isNull():
            self.text.setTextCursor(found)
            self.text.ensureCursorVisible()

    def _on_output(self, program_id: int, text: str, is_stderr: bool) -> None:
        if program_id != self.program_id:
            return
        self._append(text.rstrip("\r\n"), is_stderr)

    def _on_started(self, program_id: int, pid: int) -> None:
        if program_id == self.program_id:
            self._append(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] [START] 已启动 PID={pid}")
            self._update_status()

    def _on_stopped(self, program_id: int, code: int, status: str) -> None:
        if program_id == self.program_id:
            self._append(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] [STOP] 已结束，退出码={code}，状态={status}",
                         status in ("crashed", "launch_failed"))
            self._update_status()
            if self.cb_close_on_exit.isChecked():
                self.close()

    def _on_failed(self, program_id: int, reason: str) -> None:
        if program_id == self.program_id:
            self._append(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] [ERROR] {reason}", True)
            self._update_status()

    def _update_status(self) -> None:
        st = self.pm.status(self.program_id)
        labels = {
            "running": "正在运行", "starting": "正在启动", "stopping": "正在停止",
            "launch_failed": "启动失败", "crashed": "异常退出", "stopped": "已停止",
        }
        self.lbl_status.setText(f"{self.name} · {labels.get(st, '未启动')}")
        self.btn_start.setEnabled(st not in ("running", "starting", "stopping"))
        self.btn_stop.setEnabled(st in ("running", "starting", "stopping"))

    def _start(self) -> None:
        self.pm.start_program(self.program_id, "manual_live_log")
        self._update_status()

    def _stop(self) -> None:
        self.pm.stop_program(self.program_id)
        self._update_status()

    def _open_log_dir(self) -> None:
        folder = self.log_center._program_dir(self.name)
        if folder.is_dir():
            QDesktopServices.openUrl(folder.as_uri())
