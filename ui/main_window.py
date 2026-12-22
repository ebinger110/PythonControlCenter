"""主窗口：左侧导航、顶部状态栏、页面集成、全局信号协调与安全退出。"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from core.database import Database
from core.logger import LogCenter
from core.monitor import Monitor
from core.paths import APP_TITLE, APP_VERSION, resource_dir
from core.process_manager import ProcessManager
from .batch_page import BatchPage
from .common import PageHeader
from .dashboard import DashboardPage
from .dialogs import ExitDialog, ProgramDialog
from .environment_page import EnvironmentPage
from .log_page import LogPage
from .monitor_page import MonitorPage
from .program_manager import ProgramManagerPage
from .settings_page import SettingsPage
from .shortcut_page import ShortcutPage

NAV_ITEMS = [
    ("首页仪表盘", "◈"),
    ("全部程序", "▤"),
    ("程序分类", "◫"),
    ("批量任务", "⚡"),
    ("运行监控", "◉"),
    ("日志中心", "≡"),
    ("快捷方式管理", "⌕"),
    ("环境管理", "⌘"),
    ("系统设置", "⚙"),
]


class MainWindow(QMainWindow):
    def __init__(self, db: Database | None = None, auto_launch_id: int | None = None, parent=None):
        super().__init__(parent)
        self.db = db or Database()
        self.log = LogCenter(self.db)
        self.pm = ProcessManager(self.db, self.log, self)
        interval = int(self.db.get_setting("refresh_interval_ms", "1500") or 1500)
        self.refresh_interval = interval
        self.monitor = Monitor(self.pm, interval, self)
        self._nav_buttons: list[QPushButton] = []
        self._auto_launch_id = auto_launch_id
        self._closing = False
        self._last_logs_refresh = 0.0
        self._build_ui()
        self._connect_signals()
        self._apply_window_position()
        self.log.system(f"{APP_TITLE} v{APP_VERSION} 启动")
        self.monitor.start()
        self._update_topbar()
        if auto_launch_id is not None:
            QTimer.singleShot(400, lambda: self._auto_launch(auto_launch_id))

    def _icon(self) -> QIcon:
        ico = resource_dir() / "resources" / "icons" / "app.ico"
        return QIcon(str(ico)) if ico.is_file() else QIcon()

    def _build_ui(self) -> None:
        self.setWindowTitle(f"{APP_TITLE} — Python 智能程序统一管理中心")
        self.setWindowIcon(self._icon())
        self.resize(1400, 900)
        self.setMinimumSize(1100, 700)

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 左侧导航
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(218)
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(10, 14, 10, 14)
        sl.setSpacing(4)
        brand = QLabel("Python Control Center")
        brand.setObjectName("BrandTitle")
        sub = QLabel(f"智能程序统一管理中心 · v{APP_VERSION}")
        sub.setObjectName("BrandSub")
        sl.addWidget(brand)
        sl.addWidget(sub)
        sl.addSpacing(12)
        sec = QLabel("控制台导航")
        sec.setObjectName("NavSection")
        sl.addWidget(sec)
        for idx, (text, symbol) in enumerate(NAV_ITEMS):
            btn = QPushButton(f"  {symbol}   {text}")
            btn.setObjectName("NavButton")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self.navigate(i))
            sl.addWidget(btn)
            self._nav_buttons.append(btn)
        sl.addStretch()
        foot = QLabel(f"数据目录：{self.db.db_path.parent}")
        foot.setObjectName("BrandSub")
        foot.setWordWrap(True)
        sl.addWidget(foot)
        root.addWidget(sidebar)

        # 右侧主体
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("TopBar")
        topbar.setFixedHeight(62)
        tl = QHBoxLayout(topbar)
        tl.setContentsMargins(22, 8, 22, 8)
        title = QLabel("控制中心")
        title.setObjectName("BrandTitle")
        self.ed_global_search = QLineEdit()
        self.ed_global_search.setPlaceholderText("全局搜索程序名称、路径...")
        self.ed_global_search.setFixedWidth(260)
        self.ed_global_search.returnPressed.connect(self._global_search)
        self.lbl_clock = QLabel()
        self.lbl_clock.setObjectName("TopInfo")
        self.lbl_top_running = QLabel("运行中：0")
        self.lbl_top_running.setObjectName("StatusOk")
        self.lbl_system_status = QLabel("系统状态：正常")
        self.lbl_system_status.setObjectName("StatusOk")
        tl.addWidget(title)
        tl.addSpacing(14)
        tl.addWidget(self.ed_global_search)
        tl.addStretch()
        tl.addWidget(self.lbl_top_running)
        tl.addWidget(self.lbl_system_status)
        tl.addWidget(self.lbl_clock)
        rl.addWidget(topbar)

        self.stack = QStackedWidget()
        self.dashboard = DashboardPage(self.db, self.log, self.pm)
        self.programs = ProgramManagerPage(self.db, self.pm, self.log, category_mode=False)
        self.categories = ProgramManagerPage(self.db, self.pm, self.log, category_mode=True)
        self.batch = BatchPage(self.db, self.pm, self.log)
        self.monitor_page = MonitorPage(self.db, self.pm)
        self.logs = LogPage(self.db, self.log)
        self.shortcuts = ShortcutPage(self.db, self.log)
        self.environments = EnvironmentPage(self.db, self.log)
        self.settings = SettingsPage(self.db, self.log)
        for page in (self.dashboard, self.programs, self.categories, self.batch,
                     self.monitor_page, self.logs, self.shortcuts,
                     self.environments, self.settings):
            self.stack.addWidget(page)
        rl.addWidget(self.stack, 1)
        root.addWidget(right, 1)

        self.statusBar().showMessage("就绪 — 所有程序独立运行，停止某一个不会影响其他程序")
        self.navigate(0)
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start(1000)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._periodic_refresh)
        self._refresh_timer.start(self.refresh_interval)

    def _connect_signals(self) -> None:
        self.pm.state_changed.connect(self._on_state_changed)
        self.pm.batch_progress.connect(self.batch.on_batch_progress)
        self.monitor.metrics_ready.connect(self.monitor_page.set_metrics)

        self.dashboard.quick_launch_all.connect(self.launch_all_programs)
        self.dashboard.quick_stop_all.connect(self.stop_all_programs)
        self.dashboard.refresh_requested.connect(self.refresh_all)
        self.dashboard.add_program_requested.connect(self.add_program_from_dashboard)

        for page in (self.programs, self.categories):
            page.start_requested.connect(self.pm.start_program)
            page.stop_requested.connect(lambda pid: self.pm.stop_program(pid))
            page.programs_changed.connect(self.refresh_all)

        self.monitor_page.start_requested.connect(self.pm.start_program)
        self.monitor_page.stop_requested.connect(lambda pid: self.pm.stop_program(pid))
        self.monitor_page.force_stop_requested.connect(self.pm.force_stop)

        self.batch.programs_changed.connect(self.refresh_all)
        self.batch.stop_all_requested.connect(self.stop_all_programs)
        self.shortcuts.programs_changed.connect(self.refresh_all)
        self.environments.environments_changed.connect(self.refresh_all)

    def _apply_window_position(self) -> None:
        pos = self.db.get_setting("window_position", "remember")
        geom = self.db.get_setting("window_geometry", "")
        if geom:
            try:
                self.restoreGeometry(bytes.fromhex(geom))
            except Exception:
                pass
        if pos == "center":
            screen = self.screen().availableGeometry()
            self.move(screen.center().x() - self.width() // 2,
                      screen.center().y() - self.height() // 2)
        elif pos == "maximize":
            self.showMaximized()

    def _update_clock(self) -> None:
        self.lbl_clock.setText(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

    def _update_topbar(self) -> None:
        self._update_clock()
        running = self.pm.running_count()
        failed = sum(1 for st in self.pm.status_map().values() if st in ("launch_failed", "crashed"))
        self.lbl_top_running.setText(f"运行中：{running}")
        self.lbl_top_running.setObjectName("StatusOk" if running else "TopInfo")
        self.lbl_top_running.style().unpolish(self.lbl_top_running)
        self.lbl_top_running.style().polish(self.lbl_top_running)
        if failed:
            self.lbl_system_status.setText(f"异常程序：{failed}")
            self.lbl_system_status.setObjectName("StatusErr")
        else:
            self.lbl_system_status.setText("系统状态：正常")
            self.lbl_system_status.setObjectName("StatusOk")
        self.lbl_system_status.style().unpolish(self.lbl_system_status)
        self.lbl_system_status.style().polish(self.lbl_system_status)

    def navigate(self, index: int) -> None:
        if 0 <= index < len(self._nav_buttons):
            self.stack.setCurrentIndex(index)
            for i, btn in enumerate(self._nav_buttons):
                btn.setChecked(i == index)
            self._periodic_refresh()

    def _global_search(self) -> None:
        keyword = self.ed_global_search.text().strip()
        self.navigate(1)
        self.programs.ed_search.setText(keyword)
        self.programs.refresh()

    def add_program_from_dashboard(self) -> None:
        self.navigate(1)
        dlg = ProgramDialog(self.db, parent=self)
        if dlg.exec():
            self.db.add_program(dlg.data)
            self.log.system(f"添加程序：{dlg.data['display_name']}")
            self.refresh_all()

    def launch_all_programs(self) -> None:
        programs = [p for p in self.db.list_programs()
                    if p.get("enabled", 1) and (not self.batch.cb_batch_only.isChecked()
                                                or p.get("in_batch_launch"))]
        ids = [p["id"] for p in programs]
        if not ids:
            QMessageBox.information(self, "提示", "没有可启动的程序")
            return
        self.log.system(f"一键启动全部：{len(ids)} 个程序")
        self.pm.batch_start(ids, "batch")

    def stop_all_programs(self) -> None:
        if self.pm.running_count() == 0:
            QMessageBox.information(self, "提示", "当前没有正在运行的程序")
            return
        reply = QMessageBox.question(
            self, "确认一键停止",
            f"确定停止全部 {self.pm.running_count()} 个正在运行的程序吗？\n"
            "只会终止这些程序及其子进程，不影响其他无关程序。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            count = self.pm.stop_all(force=False)
            self.log.system(f"一键停止全部，共发出停止指令 {count} 个")

    def _on_state_changed(self, _pid: int, _status: str) -> None:
        self._update_topbar()
        self.dashboard.refresh()
        self.monitor_page.refresh()
        self.programs.refresh()
        self.categories.refresh()
        self.batch.refresh()

    def _periodic_refresh(self) -> None:
        self._update_topbar()
        current = self.stack.currentWidget()
        if current is self.dashboard:
            self.dashboard.refresh()
        elif current is self.monitor_page:
            self.monitor_page.refresh()
        elif current is self.logs:
            import time
            now = time.monotonic()
            if now - self._last_logs_refresh >= 15.0:
                self._last_logs_refresh = now
                self.logs.refresh()
        elif current is self.batch:
            self.batch.refresh()
        elif current is self.programs:
            self.programs.refresh()
        elif current is self.categories:
            self.categories.refresh()

    def refresh_all(self) -> None:
        self._update_topbar()
        self.dashboard.refresh()
        self.programs.refresh()
        self.categories.refresh()
        self.batch.refresh()
        self.monitor_page.refresh()
        self.logs.refresh()

    def _auto_launch(self, program_id: int) -> None:
        if self.db.get_program(program_id):
            self.log.system(f"开机自动启动程序 ID={program_id}")
            self.pm.start_program(program_id, "auto_start")

    def closeEvent(self, event) -> None:
        if self._closing:
            super().closeEvent(event)
            return
        running = self.pm.running_count()
        choice = "close_only"
        if running > 0:
            dlg = ExitDialog(running, self)
            dlg.exec()
            choice = dlg.choice
            if choice == "cancel":
                event.ignore()
                return
            if choice == "stop_all":
                self.pm.stop_all(force=False)
                # 优雅停止等待，超时提供强制停止选项
                deadline = datetime.now().timestamp() + 2.5
                while self.pm.running_count() > 0 and datetime.now().timestamp() < deadline:
                    from PySide6.QtWidgets import QApplication
                    QApplication.processEvents()
                if self.pm.running_count() > 0:
                    reply = QMessageBox.question(
                        self, "停止超时",
                        f"仍有 {self.pm.running_count()} 个程序未在规定时间内结束。\n"
                        "是否仅强制终止这些程序及其子进程？选择「否」将保留它们继续运行。",
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                    )
                    if reply == QMessageBox.Yes:
                        self.pm.stop_all(force=True)
        self._closing = True
        self.db.set_setting("window_geometry", bytes(self.saveGeometry()).hex())
        self.monitor.stop()
        self.pm.shutdown()
        self.log.system("管理中心退出（" +
                        ("已停止子程序" if choice == "stop_all" else "保留子程序运行") + "）")
        super().closeEvent(event)
