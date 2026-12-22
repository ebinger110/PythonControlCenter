"""日志中心：后台线程检索、筛选、清理、导出，避免海量日志阻塞界面。"""

from __future__ import annotations

from datetime import datetime, timedelta

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox, QDateEdit, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QSpinBox, QTabWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.logger import LOG_CATEGORIES
from .common import IconButton, PageHeader, format_bytes


class LogWorker(QThread):
    """日志检索/导出/清理统一放在后台线程，结果以 object 信号回传。"""
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, log_center, db, kind: str, params: dict | None = None, parent=None):
        super().__init__(parent)
        self.log = log_center
        self.db = db
        self.kind = kind
        self.params = params or {}

    def run(self):
        try:
            if self.kind == "search":
                p = self.params
                rows = self.log.search(
                    p.get("program"), p.get("category"), p.get("keyword"),
                    p.get("start"), p.get("end"), p.get("limit", 500),
                )
                pid = p.get("program_id")
                db_rows = self.db.list_operation_logs(
                    limit=p.get("limit", 500), program_id=pid,
                    category=p.get("category"), keyword=p.get("keyword"),
                    start_date=p.get("start"), end_date=p.get("end"),
                )
                size = self.log.log_folder_size()
                self.done.emit(("search", (rows, db_rows, size)))
            elif self.kind == "export":
                records = self.params.get("records")
                if records is None:
                    if self.params.get("tab_index", 0) == 0:
                        records = self.log.search(limit=100000, max_lines_per_file=10 ** 9)
                    else:
                        records = self.db.list_operation_logs(limit=100000)
                path = self.log.export_logs(self.params["path"], records)
                self.done.emit(("export", str(path)))
            elif self.kind == "clean":
                removed = self.log.clean_old_logs(int(self.params["days"]))
                self.db.clear_operation_logs(int(self.params["days"]))
                self.log.system(f"清理旧日志，删除文件 {removed} 个")
                self.done.emit(("clean", removed))
        except Exception as exc:
            self.failed.emit(str(exc))


class LogPage(QWidget):
    def __init__(self, db, log_center, parent=None):
        super().__init__(parent)
        self.db = db
        self.log = log_center
        self._worker: LogWorker | None = None
        self._pending_refresh = False
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(400)
        self._debounce.timeout.connect(self.refresh)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        root.addWidget(PageHeader("日志中心",
                                  "每个程序独立日志文件，后台检索不卡界面，支持自动轮转与导出"))

        bar = QHBoxLayout()
        self.cb_program = QComboBox()
        self.cb_program.setMinimumWidth(140)
        self.cb_program.currentTextChanged.connect(self._schedule_refresh)
        self.cb_category = QComboBox()
        self.cb_category.addItem("全部分类")
        self.cb_category.addItems(LOG_CATEGORIES)
        self.cb_category.currentTextChanged.connect(self._schedule_refresh)
        self.ed_keyword = QLineEdit()
        self.ed_keyword.setPlaceholderText("搜索关键词...")
        self.ed_keyword.textChanged.connect(lambda _: self._schedule_refresh())
        self.ed_start = QDateEdit()
        self.ed_start.setCalendarPopup(True)
        self.ed_start.setDate(datetime.now().date() - timedelta(days=7))
        self.ed_start.dateChanged.connect(self._schedule_refresh)
        self.ed_end = QDateEdit()
        self.ed_end.setCalendarPopup(True)
        self.ed_end.setDate(datetime.now().date())
        self.ed_end.dateChanged.connect(self._schedule_refresh)
        self.sp_limit = QSpinBox()
        self.sp_limit.setRange(50, 5000)
        self.sp_limit.setValue(200)
        self.sp_limit.setPrefix("条数 ")
        self.sp_limit.valueChanged.connect(self._schedule_refresh)
        bar.addWidget(self.cb_program)
        bar.addWidget(self.cb_category)
        bar.addWidget(self.ed_keyword, 2)
        bar.addWidget(QLabel("从"))
        bar.addWidget(self.ed_start)
        bar.addWidget(QLabel("至"))
        bar.addWidget(self.ed_end)
        bar.addWidget(self.sp_limit)
        root.addLayout(bar)

        actions = QHBoxLayout()
        btn_refresh = IconButton("↻ 刷新", object_name="Primary")
        btn_refresh.clicked.connect(self.refresh)
        btn_export = IconButton("导出日志")
        btn_export.clicked.connect(self.export_logs)
        btn_clean = IconButton("清理旧日志", object_name="Danger")
        btn_clean.clicked.connect(self.clean_old)
        btn_open = IconButton("打开日志文件夹")
        btn_open.clicked.connect(self.log.open_logs_folder)
        self.lbl_size = QLabel()
        self.lbl_size.setObjectName("Hint")
        actions.addWidget(btn_refresh)
        actions.addWidget(btn_export)
        actions.addWidget(btn_clean)
        actions.addWidget(btn_open)
        actions.addStretch()
        actions.addWidget(self.lbl_size)
        root.addLayout(actions)

        self.tabs = QTabWidget()
        self.tbl_file = self._make_table()
        self.tbl_db = self._make_table()
        self.tabs.addTab(self.tbl_file, "运行日志文件（含标准/错误输出）")
        self.tabs.addTab(self.tbl_db, "操作日志数据库")
        root.addWidget(self.tabs, 1)

    @staticmethod
    def _make_table() -> QTableWidget:
        table = QTableWidget(0, 5)
        table.setHorizontalHeaderLabels(["时间", "程序", "分类", "级别", "内容"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        # 固定列宽，避免 ResizeToContents 对上千行长日志逐行测量导致卡顿
        for col, width in enumerate((155, 130, 90, 70)):
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Fixed)
            table.setColumnWidth(col, width)
        table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        table.verticalHeader().setDefaultSectionSize(26)
        return table

    def _schedule_refresh(self, *_args) -> None:
        self._debounce.start()

    def _update_program_filter(self) -> None:
        current = self.cb_program.currentText()
        names = ["全部程序", "系统"] + [p["display_name"] for p in self.db.list_programs()]
        self.cb_program.blockSignals(True)
        self.cb_program.clear()
        self.cb_program.addItems(names)
        idx = self.cb_program.findText(current)
        self.cb_program.setCurrentIndex(max(0, idx))
        self.cb_program.blockSignals(False)

    def _start_worker(self, kind: str, params: dict | None = None) -> bool:
        if self._worker is not None and self._worker.isRunning():
            return False
        self._worker = LogWorker(self.log, self.db, kind, params, self)
        self._worker.done.connect(self._on_worker_done)
        self._worker.failed.connect(self._on_worker_failed)
        self._worker.start()
        return True

    def _on_worker_failed(self, message: str) -> None:
        self._worker = None
        self.lbl_size.setText("日志读取失败")
        QMessageBox.critical(self, "日志操作失败", message)

    def refresh(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._pending_refresh = True
            return
        self._update_program_filter()
        program = self.cb_program.currentText()
        program = None if program in ("", "全部程序") else ("系统" if program == "系统" else program)
        category = self.cb_category.currentText()
        category = None if category == "全部分类" else category
        keyword = self.ed_keyword.text().strip() or None
        start = self.ed_start.date().toString("yyyy-MM-dd")
        end = self.ed_end.date().toString("yyyy-MM-dd")
        limit = self.sp_limit.value()
        pid = None
        if program and program != "系统":
            p = self.db.fetch_one("programs", "display_name=?", (program,))
            pid = p["id"] if p else -1
        params = {
            "program": program, "category": category, "keyword": keyword,
            "start": start, "end": end, "limit": limit, "program_id": pid,
        }
        if not self._start_worker("search", params):
            self._pending_refresh = True
            return
        self.lbl_size.setText("正在后台读取日志...")

    def _on_worker_done(self, payload) -> None:
        self._worker = None
        kind, data = payload
        if kind == "search":
            rows, db_rows, size = data
            for table, items in ((self.tbl_file, rows), (self.tbl_db, db_rows)):
                table.setUpdatesEnabled(False)
                try:
                    table.setRowCount(len(items))
                    for i, r in enumerate(items):
                        values = (r["time"], r["program"], r["category"],
                                  r["level"], r["message"]) if table is self.tbl_file else (
                                  r["created_at"], r["program_name"], r["category"],
                                  r["level"], r["message"])
                        for col, val in enumerate(values):
                            table.setItem(i, col, QTableWidgetItem(str(val)))
                finally:
                    table.setUpdatesEnabled(True)
            self.lbl_size.setText(f"日志目录大小：{format_bytes(size)}")
            if self._pending_refresh:
                self._pending_refresh = False
                self.refresh()
        elif kind == "export":
            QMessageBox.information(self, "导出完成", f"日志已保存到：\n{data}")
        elif kind == "clean":
            self.refresh()
            QMessageBox.information(self, "清理完成", f"已删除 {data} 个旧日志文件")

    def export_logs(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "导出日志", f"pcc_logs_{datetime.now():%Y%m%d}.log", "日志文件 (*.log *.txt)")
        if path:
            self.lbl_size.setText("正在后台导出日志...")
            self._start_worker("export", {"path": path, "tab_index": self.tabs.currentIndex()})

    def clean_old(self) -> None:
        days = int(self.db.get_setting("log_retention_days", "30") or 30)
        reply = QMessageBox.question(
            self, "清理旧日志",
            f"确定清理超过 {days} 天的日志文件吗？\n此操作只删除 logs 目录下的旧日志，不影响程序文件。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self._start_worker("clean", {"days": days})
