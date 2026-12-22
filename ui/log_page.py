"""日志中心：实时查看、搜索、按程序/分类/时间筛选、清理、导出、打开日志目录。"""

from __future__ import annotations

from datetime import datetime, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDateEdit, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QTabWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.logger import LOG_CATEGORIES
from .common import IconButton, PageHeader


class LogPage(QWidget):
    def __init__(self, db, log_center, parent=None):
        super().__init__(parent)
        self.db = db
        self.log = log_center
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        root.addWidget(PageHeader("日志中心",
                                  "每个程序独立日志文件，支持自动轮转与按条件检索"))

        bar = QHBoxLayout()
        self.cb_program = QComboBox()
        self.cb_program.setMinimumWidth(140)
        self.cb_category = QComboBox()
        self.cb_category.addItem("全部分类")
        self.cb_category.addItems(LOG_CATEGORIES)
        self.ed_keyword = QLineEdit()
        self.ed_keyword.setPlaceholderText("搜索关键词...")
        self.ed_keyword.textChanged.connect(lambda _: self.refresh())
        self.ed_start = QDateEdit()
        self.ed_start.setCalendarPopup(True)
        self.ed_start.setDate(datetime.now().date() - timedelta(days=7))
        self.ed_end = QDateEdit()
        self.ed_end.setCalendarPopup(True)
        self.ed_end.setDate(datetime.now().date())
        self.sp_limit = QSpinBox()
        self.sp_limit.setRange(50, 5000)
        self.sp_limit.setValue(500)
        self.sp_limit.setPrefix("条数 ")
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
        for col in range(4):
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        return table

    def _update_program_filter(self) -> None:
        current = self.cb_program.currentText()
        names = ["全部程序", "系统"] + [p["display_name"] for p in self.db.list_programs()]
        self.cb_program.blockSignals(True)
        self.cb_program.clear()
        self.cb_program.addItems(names)
        idx = self.cb_program.findText(current)
        self.cb_program.setCurrentIndex(max(0, idx))
        self.cb_program.blockSignals(False)

    def refresh(self) -> None:
        self._update_program_filter()
        program = self.cb_program.currentText()
        program = None if program in ("", "全部程序") else ("系统" if program == "系统" else program)
        category = self.cb_category.currentText()
        category = None if category == "全部分类" else category
        keyword = self.ed_keyword.text().strip() or None
        start = self.ed_start.date().toString("yyyy-MM-dd")
        end = self.ed_end.date().toString("yyyy-MM-dd")
        limit = self.sp_limit.value()

        rows = self.log.search(program, category, keyword, start, end, limit)
        self.tbl_file.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for col, val in enumerate((r["time"], r["program"], r["category"],
                                       r["level"], r["message"])):
                self.tbl_file.setItem(i, col, QTableWidgetItem(val))

        pid = None
        if program and program != "系统":
            p = self.db.fetch_one("programs", "display_name=?", (program,))
            pid = p["id"] if p else -1
        db_rows = self.db.list_operation_logs(
            limit=limit, program_id=pid, category=category,
            keyword=keyword, start_date=start, end_date=end,
        )
        self.tbl_db.setRowCount(len(db_rows))
        for i, r in enumerate(db_rows):
            for col, val in enumerate((r["created_at"], r["program_name"], r["category"],
                                       r["level"], r["message"])):
                self.tbl_db.setItem(i, col, QTableWidgetItem(val))

        from .common import format_bytes
        self.lbl_size.setText(f"日志目录大小：{format_bytes(self.log.log_folder_size())}")

    def _current_records(self) -> list[dict]:
        if self.tabs.currentIndex() == 0:
            return self.log.search(limit=100000)
        return self.db.list_operation_logs(limit=100000)

    def export_logs(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "导出日志", f"pcc_logs_{datetime.now():%Y%m%d}.log", "日志文件 (*.log *.txt)")
        if path:
            try:
                self.log.export_logs(path, self._current_records())
                QMessageBox.information(self, "导出完成", f"日志已保存到：\n{path}")
            except Exception as exc:
                QMessageBox.critical(self, "导出失败", str(exc))

    def clean_old(self) -> None:
        days = int(self.db.get_setting("log_retention_days", "30") or 30)
        reply = QMessageBox.question(
            self, "清理旧日志",
            f"确定清理超过 {days} 天的日志文件吗？\n此操作只删除 logs 目录下的旧日志，不影响程序文件。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            removed = self.log.clean_old_logs(days)
            self.db.clear_operation_logs(days)
            self.log.system(f"清理旧日志，删除文件 {removed} 个")
            self.refresh()
            QMessageBox.information(self, "清理完成", f"已删除 {removed} 个旧日志文件")
