"""主窗口：左侧导航、顶部状态栏、页面集成、全局信号协调与安全退出。"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPushButton, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from core.database import Database
from core.logger import LogCenter
from core.monitor import Monitor
from core.paths import APP_TITLE, APP_VERSION, resource_dir
from core.process_manager import ProcessManager
from core.webhook import CallbackService
from .about_page import AboutPage, avatar_pixmap
from .batch_page import BatchPage
from .common import PageHeader
from .dashboard import DashboardPage
from .dialogs import ExitDialog, ProgramDialog
from .environment_page import EnvironmentPage
from .log_page import LogPage
from .log_viewer import LiveLogWindow
from .monitor_page import MonitorPage
from .program_manager import ProgramManagerPage
from .settings_page import SettingsPage
from .shortcut_page import ShortcutPage
from .webhook_page import WebhookPage

# 仅使用 Windows 中文字体（微软雅黑）确定支持的几何符号，避免导航图标显示成方框
NAV_ITEMS = [
    ("首页仪表盘", "◆"),
    ("全部程序", "▪"),
    ("程序分类", "◇"),
    ("批量任务", "▲"),
    ("运行监控", "◎"),
    ("日志中心", "▫"),
    ("快捷方式管理", "▽"),
    ("环境管理", "●"),
    ("系统设置", "★"),
    ("回调推送", "○"),
    ("关于作者", "☆"),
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
        self.callback = CallbackService(self.db, self.log, self._status_snapshot, self)
        self._nav_buttons: list[QPushButton] = []
        self._auto_launch_id = auto_launch_id
        self._closing = False
        self._quitting = False
        self._last_logs_refresh = 0.0
        self._log_windows: dict[int, LiveLogWindow] = {}
        self.tray: QSystemTrayIcon | None = None
        self._build_ui()
        self._connect_signals()
        self._setup_tray()
        self._apply_window_position()
        self.log.system(f"{APP_TITLE} v{APP_VERSION} 启动")
        self.monitor.start()
        self._cmd_timer = QTimer(self)
        self._cmd_timer.timeout.connect(self._process_callback_commands)
        self._cmd_timer.start(500)
        if self.callback.server_enabled():
            QTimer.singleShot(500, lambda: self.callback.sync_with_setting())
        self._update_topbar()
        if auto_launch_id is not None:
            QTimer.singleShot(400, lambda: self._auto_launch(auto_launch_id))

    def _icon(self) -> QIcon:
        ico = resource_dir() / "resources" / "icons" / "app.ico"
        return QIcon(str(ico)) if ico.is_file() else QIcon()

    # ---------------- 任务栏托盘 ----------------

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self._icon(), self)
        menu = QMenu()
        act_show = menu.addAction("显示主界面")
        act_launch = menu.addAction("一键启动全部")
        act_stop = menu.addAction("一键停止全部")
        menu.addSeparator()
        act_logs = menu.addAction("打开日志目录")
        act_quit = menu.addAction("退出管理中心")
        act_show.triggered.connect(self._restore_from_tray)
        act_launch.triggered.connect(self.launch_all_programs)
        act_stop.triggered.connect(self.stop_all_programs)
        act_logs.triggered.connect(lambda: QDesktopServices.openUrl(self.log.root.as_uri()))
        act_quit.triggered.connect(self._request_quit)
        tray.setContextMenu(menu)
        tray.setToolTip(f"{APP_TITLE} — Python 智能程序统一管理中心")
        tray.activated.connect(
            lambda reason: self._restore_from_tray()
            if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger) else None)
        tray.show()
        self.tray = tray

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _request_quit(self) -> None:
        self._quitting = True
        self.close()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if (event.type() == QEvent.WindowStateChange and self.isMinimized()
                and self.tray is not None and self.tray.isVisible()
                and self.db.get_setting("minimize_to_tray", "true").lower() == "true"):
            event.ignore()
            self.hide()
            self.tray.showMessage(
                APP_TITLE, "已最小化到任务栏托盘，双击图标可恢复窗口", self._icon(), 2000)

    # ---------------- 实时日志窗口 ----------------

    def _open_live_log(self, program_id: int) -> None:
        if not self.db.get_program(program_id):
            return
        win = self._log_windows.get(program_id)
        if win is None:
            win = LiveLogWindow(self.db, self.pm, self.log, program_id, self)
            self._log_windows[program_id] = win
            win.destroyed.connect(lambda _=None, pid=program_id: self._log_windows.pop(pid, None))
        if self.pm.status(program_id) not in ("starting", "running", "stopping"):
            self.pm.start_program(program_id, "manual_live_log")
        win.showNormal()
        win.raise_()
        win.activateWindow()

    # ---------------- 回调推送事件 ----------------

    def _prog_name(self, program_id: int) -> str:
        p = self.db.get_program(program_id)
        return p["display_name"] if p else f"程序 {program_id}"

    @staticmethod
    def _is_self_program(program: dict) -> bool:
        """判断登记的程序是否指向管理中心本体（本体一律屏蔽，不监控、不推送）。"""
        path = str(program.get("path", "")).lower()
        name = str(program.get("display_name", "")).lower()
        if "pythoncontrolcenter.exe" in path or "pythoncontrolcenter" in name:
            return True
        if not getattr(sys, "frozen", False) and "pythoncontrolcenter" in path \
                and path.endswith("main.py"):
            return True
        return False

    def _status_snapshot(self) -> dict:
        """供本机 HTTP 服务读取的纯数据快照，不触碰任何 Qt 控件。"""
        statuses = self.pm.status_map()
        active = self.pm.active_pids()
        metrics = self.monitor.metrics()
        self_pid = os.getpid()
        result = []
        for p in self.db.list_programs():
            entry = self.pm.entry(p["id"])
            os_pid = entry.pid if entry else None
            # 屏蔽管理中心本体进程与本体端口，不把自己当成受管程序上报
            if (os_pid and os_pid == self_pid) or self._is_self_program(p):
                continue
            m = metrics.get(os_pid) if os_pid else None
            if not isinstance(m, dict):
                m = None
            result.append({
                "id": p["id"], "name": p["display_name"],
                "status": statuses.get(p["id"], "not_started"),
                "pid": os_pid, "cpu": m.get("cpu") if m else None,
                "memory": m.get("memory") if m else None,
                "uptime": round(self.pm.runtime_seconds(p["id"]), 1),
            })
        return {"running": sum(1 for r in result if r["status"] in ("starting", "running")),
                "programs": result, "active_os_pids": len(active)}

    def _process_callback_commands(self) -> None:
        for cmd in self.callback.drain_commands():
            action = cmd.get("action")
            pid = cmd.get("program_id")
            if action == "stop_all":
                self.stop_all_programs()
            elif action == "start" and pid:
                self.pm.start_program(int(pid), "api")
            elif action == "stop" and pid:
                self.pm.stop_program(int(pid))

    def _on_event_started(self, program_id: int, os_pid: int) -> None:
        self.callback.push_event("started", program_id, self._prog_name(program_id),
                                 f"PID={os_pid}")

    def _on_event_stopped(self, program_id: int, code: int, status: str) -> None:
        if status == "crashed":
            self.callback.push_event("crashed", program_id, self._prog_name(program_id),
                                     f"程序报错退出，退出码={code}", {"exit_code": code})
        elif status == "stopped":
            self.callback.push_event("stopped", program_id, self._prog_name(program_id),
                                     f"正常结束，退出码={code}", {"exit_code": code})

    def _on_event_failed(self, program_id: int, reason: str) -> None:
        self.callback.push_event("launch_failed", program_id, self._prog_name(program_id), reason)

    def _on_event_auto_restart(self, program_id: int, attempt: int, max_restarts: int) -> None:
        self.callback.push_event("auto_restart", program_id, self._prog_name(program_id),
                                 f"第 {attempt}/{max_restarts} 次自动重启",
                                 {"attempt": attempt, "max_restarts": max_restarts})

    def _on_event_restart_limit(self, program_id: int, max_restarts: int, reason: str) -> None:
        self.callback.push_event("restart_limit", program_id, self._prog_name(program_id),
                                 reason, {"max_restarts": max_restarts})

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
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        avatar = QLabel()
        avatar.setObjectName("SidebarAvatar")
        pix = avatar_pixmap(40)
        if not pix.isNull():
            avatar.setPixmap(pix)
        avatar.setFixedSize(40, 40)
        avatar.setAlignment(Qt.AlignCenter)
        brand_row.addWidget(avatar)
        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        brand = QLabel("Python Control Center")
        brand.setObjectName("SidebarBrand")
        brand.setWordWrap(True)
        sub = QLabel(f"智能程序统一管理中心 · v{APP_VERSION}")
        sub.setObjectName("BrandSub")
        sub.setWordWrap(True)
        brand_col.addWidget(brand)
        brand_col.addWidget(sub)
        brand_row.addLayout(brand_col, 1)
        sl.addLayout(brand_row)
        sl.addSpacing(10)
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
        self.webhook_page = WebhookPage(self.db, self.log, self.callback)
        self.about = AboutPage()
        for page in (self.dashboard, self.programs, self.categories, self.batch,
                     self.monitor_page, self.logs, self.shortcuts,
                     self.environments, self.settings, self.webhook_page, self.about):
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

        # 实时日志窗口与异常回调推送
        for page in (self.programs, self.categories):
            page.live_log_requested.connect(self._open_live_log)
        self.monitor_page.live_log_requested.connect(self._open_live_log)
        self.pm.program_started.connect(self._on_event_started)
        self.pm.program_stopped.connect(self._on_event_stopped)
        self.pm.program_failed.connect(self._on_event_failed)
        self.pm.auto_restart_scheduled.connect(self._on_event_auto_restart)
        self.pm.restart_limit_reached.connect(self._on_event_restart_limit)

        self.dashboard.quick_launch_all.connect(self.launch_all_programs)
        self.dashboard.quick_stop_all.connect(self.stop_all_programs)
        self.dashboard.kill_all_python_requested.connect(self._kill_all_python)
        self.monitor_page.kill_all_python_requested.connect(self._kill_all_python)
        self.batch.kill_all_python_requested.connect(self._kill_all_python)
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

    def _kill_all_python(self) -> None:
        """一键结束所有 Python 进程以释放被占用的端口（必须二次确认）。"""
        candidates = self.pm.list_python_processes()
        targets = [c for c in candidates if not c["protected"]]
        detail_lines = [f"PID {c['pid']}  {c['name']}  {c['cmdline']}" for c in targets[:30]]
        if len(targets) > 30:
            detail_lines.append(f"... 另有 {len(targets) - 30} 个进程未列出")
        detail = "\n".join(detail_lines) if detail_lines else "当前没有可结束的 Python 进程"
        reply = QMessageBox.warning(
            self, "确认结束所有 Python 进程",
            f"即将结束 {len(targets)} 个 python.exe / pythonw.exe 进程（用于释放被占用的端口）。\n\n"
            "注意：这会一并结束未在本中心登记的其他 Python 程序，可能中断正在运行的任务。\n"
            "管理中心自身、非 Python 程序以及系统进程不会被结束。\n\n"
            "确定继续吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        reply = QMessageBox.question(
            self, "最后确认",
            "此操作不可撤销，确定立刻结束上述 Python 进程吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        result = self.pm.kill_all_python_processes()
        self.refresh_all()
        QMessageBox.information(
            self, "已结束",
            f"结束完成：本中心管理 {result['managed']} 个，其他 Python 进程 {result['other']} 个，"
            f"共 {result['total']} 个。\n已保护管理中心自身（{result['protected']} 个保护 PID）。")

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
        # 关闭窗口时默认隐藏到任务栏托盘，子程序继续运行；从托盘菜单「退出管理中心」才真正退出
        if (not self._quitting and self.tray is not None and self.tray.isVisible()
                and self.db.get_setting("close_to_tray", "true").lower() == "true"):
            self.db.set_setting("window_geometry", bytes(self.saveGeometry()).hex())
            self.hide()
            event.ignore()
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
        self._clock_timer.stop()
        self._refresh_timer.stop()
        self._cmd_timer.stop()
        self.db.set_setting("window_geometry", bytes(self.saveGeometry()).hex())
        self.callback.stop_server()
        if self.tray is not None:
            self.tray.hide()
        self.monitor.stop()
        self.pm.shutdown()
        self.log.system("管理中心退出（" +
                        ("已停止子程序" if choice == "stop_all" else "保留子程序运行") + "）")
        super().closeEvent(event)
