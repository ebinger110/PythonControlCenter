"""运行监控页面：实时展示 PID、CPU、内存、启动时间与运行时长。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .common import IconButton, PageHeader, StatusBadge, clear_cell_widgets, format_bytes, format_duration


class MonitorPage(QWidget):
    start_requested = Signal(int)
    stop_requested = Signal(int)
    force_stop_requested = Signal(int)
    live_log_requested = Signal(int)
    kill_all_python_requested = Signal()

    def __init__(self, db, pm, parent=None):
        super().__init__(parent)
        self.db = db
        self.pm = pm
        self._metrics: dict[int, dict] = {}
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        root.addWidget(PageHeader("运行监控", "定时刷新运行状态与资源占用，监控在后台线程执行"))

        summary = QHBoxLayout()
        self.lbl_running = QLabel("运行中：0")
        self.lbl_running.setObjectName("StatusOk")
        self.lbl_cpu = QLabel("总 CPU：0.0%")
        self.lbl_cpu.setObjectName("TopInfo")
        self.lbl_mem = QLabel("总内存：0 B")
        self.lbl_mem.setObjectName("TopInfo")
        self.lbl_hint = QLabel("仅终止目标程序及其子进程，不会误杀其他程序")
        self.lbl_hint.setObjectName("Hint")
        summary.addWidget(self.lbl_running)
        summary.addWidget(self.lbl_cpu)
        summary.addWidget(self.lbl_mem)
        summary.addStretch()
        summary.addWidget(self.lbl_hint)
        btn_kill = IconButton("结束所有 Python 进程", object_name="Danger")
        btn_kill.setToolTip("释放被占用的端口：结束所有 python.exe / pythonw.exe，执行前会确认")
        btn_kill.clicked.connect(self.kill_all_python_requested.emit)
        btn_log = IconButton("实时日志", object_name="Primary")
        btn_log.clicked.connect(self._open_live_log)
        btn_refresh = IconButton("立即刷新")
        btn_refresh.clicked.connect(self.refresh)
        summary.addWidget(btn_kill)
        summary.addWidget(btn_log)
        summary.addWidget(btn_refresh)
        root.addLayout(summary)

        headers = ["程序名称", "运行状态", "PID", "CPU", "内存", "启动时间",
                   "已运行时长", "最近退出码", "操作"]
        self.table = QTableWidget(0, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, len(headers) - 1):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(len(headers) - 1, QHeaderView.Fixed)
        self.table.setColumnWidth(len(headers) - 1, 140)
        self.table.verticalHeader().setDefaultSectionSize(36)
        root.addWidget(self.table, 1)

    def _open_live_log(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= self.table.rowCount():
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "提示", "请先选中一行程序")
            return
        item = self.table.item(row, 0)
        if item is not None:
            self.live_log_requested.emit(item.data(Qt.UserRole))

    def set_metrics(self, metrics: dict[int, dict]) -> None:
        self._metrics = metrics or {}
        self.refresh()

    def _action_row(self, pid: int) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(4)
        st = self.pm.status(pid)
        if st in ("starting", "running", "stopping"):
            b1 = QPushButton("停止")
            b1.setFixedSize(56, 24)
            b1.clicked.connect(lambda _=False, p=pid: self.stop_requested.emit(p))
            b2 = QPushButton("强制")
            b2.setObjectName("Danger")
            b2.setFixedSize(56, 24)
            b2.clicked.connect(lambda _=False, p=pid: self.force_stop_requested.emit(p))
            lay.addWidget(b1)
            lay.addWidget(b2)
        else:
            b1 = QPushButton("启动")
            b1.setObjectName("Success")
            b1.setFixedSize(56, 24)
            b1.clicked.connect(lambda _=False, p=pid: self.start_requested.emit(p))
            lay.addWidget(b1)
        lay.addStretch()
        return row

    def refresh(self) -> None:
        programs = self.db.list_programs()
        clear_cell_widgets(self.table)
        self.table.setRowCount(len(programs))
        total_cpu, total_mem, running = 0.0, 0, 0
        for i, p in enumerate(programs):
            pid = p["id"]
            st = self.pm.status(pid)
            entry = self.pm.entry(pid)
            if st in ("starting", "running", "stopping"):
                running += 1
            m = self._metrics.get(entry.pid) if entry and entry.pid else None
            if m:
                total_cpu += m["cpu"]
                total_mem += m["memory"]
            name_item = QTableWidgetItem(p["display_name"])
            name_item.setData(Qt.UserRole, pid)
            self.table.setItem(i, 0, name_item)
            self.table.setCellWidget(i, 1, StatusBadge(st))
            self.table.setItem(i, 2, QTableWidgetItem(str(entry.pid) if entry and entry.pid else "-"))
            self.table.setItem(i, 3, QTableWidgetItem(f"{m['cpu']:.1f}%" if m else "-"))
            self.table.setItem(i, 4, QTableWidgetItem(format_bytes(m["memory"]) if m else "-"))
            started = entry.started_at.strftime("%H:%M:%S") if entry and entry.started_at else "-"
            self.table.setItem(i, 5, QTableWidgetItem(started))
            self.table.setItem(i, 6, QTableWidgetItem(
                format_duration(self.pm.runtime_seconds(pid)) if entry and entry.started_at else "-"))
            self.table.setItem(i, 7, QTableWidgetItem(
                str(p["last_exit_code"]) if p.get("last_exit_code") is not None else "-"))
            self.table.setCellWidget(i, 8, self._action_row(pid))
        self.lbl_running.setText(f"运行中：{running}")
        self.lbl_cpu.setText(f"总 CPU：{total_cpu:.1f}%")
        self.lbl_mem.setText(f"总内存：{format_bytes(total_mem)}")
