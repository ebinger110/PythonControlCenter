"""首页仪表盘：统计卡片、可视化图表、快捷操作与最近运行记录。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget, QHeaderView,
)

from .common import (BarChart, CardFrame, DonutChart, IconButton, PageHeader,
                     RankingChart, SectionTitle, StatusBadge, clear_cell_widgets,
                     format_duration)


class StatCard(CardFrame):
    def __init__(self, caption: str, accent: str = "#38bdf8", parent=None):
        super().__init__(parent, highlighted=False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(2)
        cap = QLabel(caption)
        cap.setObjectName("StatCaption")
        self.value = QLabel("0")
        self.value.setObjectName("StatValue")
        self.value.setStyleSheet(f"color:{accent};")
        lay.addWidget(cap)
        lay.addWidget(self.value)

    def set_value(self, text) -> None:
        self.value.setText(str(text))


class DashboardPage(QWidget):
    quick_launch_all = Signal()
    quick_stop_all = Signal()
    kill_all_python_requested = Signal()
    refresh_requested = Signal()
    add_program_requested = Signal()

    def __init__(self, db, log_center=None, process_manager=None, parent=None):
        super().__init__(parent)
        self.db = db
        self.log_center = log_center
        self.pm = process_manager
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        header_row = QHBoxLayout()
        header_row.addWidget(PageHeader(
            "首页仪表盘", "统一管理所有 Python 程序，实时掌握运行状态"))
        header_row.addStretch()
        self.btn_launch_all = IconButton("一键启动全部", object_name="Primary")
        self.btn_stop_all = IconButton("一键停止全部", object_name="Danger")
        self.btn_kill_python = IconButton("结束所有 Python 进程", object_name="Danger")
        self.btn_kill_python.setToolTip("强制结束所有 python.exe / pythonw.exe 以释放端口，会先弹出确认")
        self.btn_refresh = IconButton("刷新程序列表")
        self.btn_add = IconButton("添加新程序", object_name="Success")
        for btn in (self.btn_launch_all, self.btn_stop_all, self.btn_kill_python,
                    self.btn_refresh, self.btn_add):
            header_row.addWidget(btn)
        self.btn_launch_all.clicked.connect(self.quick_launch_all.emit)
        self.btn_stop_all.clicked.connect(self.quick_stop_all.emit)
        self.btn_kill_python.clicked.connect(self.kill_all_python_requested.emit)
        self.btn_refresh.clicked.connect(self.refresh_requested.emit)
        self.btn_add.clicked.connect(self.add_program_requested.emit)
        root.addLayout(header_row)

        # 统计卡片
        stats_grid = QGridLayout()
        stats_grid.setSpacing(12)
        self.stat_total = StatCard("程序总数量", "#38bdf8")
        self.stat_running = StatCard("正在运行", "#34d399")
        self.stat_stopped = StatCard("已停止", "#8296b0")
        self.stat_failed = StatCard("启动异常", "#fb7185")
        self.stat_launches = StatCard("今日启动次数", "#a78bfa")
        self.stat_runtime = StatCard("今日运行时间", "#22d3ee")
        self.cards = [self.stat_total, self.stat_running, self.stat_stopped,
                      self.stat_failed, self.stat_launches, self.stat_runtime]
        for idx, card in enumerate(self.cards):
            stats_grid.addWidget(card, 0, idx)
        root.addLayout(stats_grid)

        # 三个可视化图表
        charts = QGridLayout()
        charts.setSpacing(12)
        c1 = CardFrame()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(14, 10, 14, 10)
        l1.addWidget(SectionTitle("程序运行状态统计"))
        self.donut = DonutChart()
        l1.addWidget(self.donut)

        c2 = CardFrame()
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(14, 10, 14, 10)
        l2.addWidget(SectionTitle("每日启动次数（近 7 天）"))
        self.bar = BarChart()
        l2.addWidget(self.bar)

        c3 = CardFrame()
        l3 = QVBoxLayout(c3)
        l3.setContentsMargins(14, 10, 14, 10)
        l3.addWidget(SectionTitle("程序运行时间排行（近 7 天）"))
        self.ranking = RankingChart()
        l3.addWidget(self.ranking)

        charts.addWidget(c1, 0, 0)
        charts.addWidget(c2, 0, 1)
        charts.addWidget(c3, 0, 2)
        root.addLayout(charts)

        # 最近运行记录
        recent = CardFrame()
        rl = QVBoxLayout(recent)
        rl.setContentsMargins(14, 10, 14, 10)
        rl.addWidget(SectionTitle("最近运行记录"))
        self.tbl_recent = QTableWidget(0, 5)
        self.tbl_recent.setHorizontalHeaderLabels(["程序名称", "状态", "PID", "启动时间", "时长"])
        self.tbl_recent.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 5):
            self.tbl_recent.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.tbl_recent.verticalHeader().setVisible(False)
        self.tbl_recent.setMaximumHeight(155)
        rl.addWidget(self.tbl_recent)
        rl.addStretch(1)
        root.addWidget(recent)

    def refresh(self) -> None:
        statuses = self.pm.status_map() if self.pm else {}
        stats = self.db.dashboard_stats(statuses)
        self.stat_total.set_value(stats["total"])
        self.stat_running.set_value(stats["running"])
        self.stat_stopped.set_value(stats["stopped"])
        self.stat_failed.set_value(stats["failed"])
        self.stat_launches.set_value(stats["today_launches"])
        self.stat_runtime.set_value(format_duration(stats["today_runtime_seconds"]))

        self.donut.set_data([
            ("运行中", stats["running"], "#34d399"),
            ("已停止", stats["stopped"], "#475569"),
            ("异常", stats["failed"], "#fb7185"),
            ("总数", stats["total"], "#38bdf8"),
        ])
        self.bar.set_data(self.db.daily_launch_counts(7))
        self.ranking.set_data(self.db.runtime_ranking(7, 5))

        rows = self.db.list_history(limit=8)
        clear_cell_widgets(self.tbl_recent)
        self.tbl_recent.setRowCount(len(rows))
        for i, row in enumerate(rows):
            self.tbl_recent.setItem(i, 0, QTableWidgetItem(row["program_name"]))
            badge = StatusBadge(row["status"])
            self.tbl_recent.setCellWidget(i, 1, badge)
            self.tbl_recent.setItem(i, 2, QTableWidgetItem(str(row["pid"] or "-")))
            self.tbl_recent.setItem(i, 3, QTableWidgetItem(row["started_at"]))
            self.tbl_recent.setItem(i, 4, QTableWidgetItem(
                format_duration(row["duration_seconds"] or 0)))
