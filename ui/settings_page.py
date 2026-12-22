"""系统设置页面：开机启动、默认环境、扫描目录、刷新、日志、备份与恢复。"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from core.startup import APP_RUN_NAME, app_command, get_startup_entry, set_startup_entry
from .common import CardFrame, IconButton, PageHeader, SectionTitle, add_form_row, scrollable


class SettingsPage(QWidget):
    def __init__(self, db, log_center, parent=None):
        super().__init__(parent)
        self.db = db
        self.log = log_center
        self._build_ui()
        self._load()

    def _build_ui(self) -> None:
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        root.addWidget(PageHeader("系统设置", "所有设置自动保存到本地数据库与配置文件"))

        card = CardFrame()
        form = QFormLayout(card)
        form.setSpacing(12)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setContentsMargins(16, 14, 16, 14)

        self.cb_autostart_app = QCheckBox("开机自动启动管理中心（写入当前用户启动项，需确认）")
        add_form_row(form, "开机启动", self.cb_autostart_app, parent=card)

        self.cb_default_python = QComboBox()
        self.cb_default_python.setMinimumWidth(320)
        self.cb_default_python.setToolTip("选择默认 Python 解释器；完整路径可在「环境管理」查看")
        add_form_row(form, "默认 Python 环境", self.cb_default_python, parent=card)

        scan_row = QHBoxLayout()
        self.ed_scan_dirs = QLineEdit()
        self.ed_scan_dirs.setPlaceholderText("多个目录用分号 ; 分隔（可留空）")
        btn_scan_browse = QPushButton("选择...")
        btn_scan_browse.clicked.connect(self._browse_scan_dir)
        scan_row.addWidget(self.ed_scan_dirs, 1)
        scan_row.addWidget(btn_scan_browse)
        add_form_row(form, "默认扫描目录", scan_row, parent=card)

        self.sp_batch_interval = QDoubleSpinBox()
        self.sp_batch_interval.setRange(0.0, 30.0)
        self.sp_batch_interval.setDecimals(1)
        self.sp_batch_interval.setSuffix(" 秒")
        add_form_row(form, "批量启动间隔", self.sp_batch_interval, parent=card)

        self.sp_refresh = QSpinBox()
        self.sp_refresh.setRange(500, 30000)
        self.sp_refresh.setSingleStep(500)
        self.sp_refresh.setSuffix(" ms")
        add_form_row(form, "自动刷新间隔", self.sp_refresh, parent=card)

        self.sp_log_days = QSpinBox()
        self.sp_log_days.setRange(1, 365)
        self.sp_log_days.setSuffix(" 天")
        add_form_row(form, "日志保存天数", self.sp_log_days, parent=card)

        self.sp_log_mb = QSpinBox()
        self.sp_log_mb.setRange(1, 100)
        self.sp_log_mb.setSuffix(" MB / 单文件")
        add_form_row(form, "日志轮转大小", self.sp_log_mb, parent=card)

        self.cb_auto_scan = QCheckBox("启动时自动扫描默认目录（只登记，不运行）")
        add_form_row(form, "自动扫描", self.cb_auto_scan, parent=card)

        self.cb_minimize_tray = QCheckBox("最小化时隐藏到任务栏托盘（双击托盘图标恢复）")
        add_form_row(form, "托盘最小化", self.cb_minimize_tray, parent=card)
        self.cb_close_tray = QCheckBox("关闭主窗口时最小化到托盘运行（不退出，子程序继续运行）")
        add_form_row(form, "托盘运行", self.cb_close_tray, parent=card)

        self.cb_window_pos = QComboBox()
        self.cb_window_pos.addItems(["记住上次位置", "启动时居中", "最大化启动"])
        add_form_row(form, "窗口启动位置", self.cb_window_pos, parent=card)

        self.cb_theme = QComboBox()
        self.cb_theme.addItems(["dark_tech（深色科技风）"])
        add_form_row(form, "软件主题", self.cb_theme, parent=card)

        root.addWidget(card)

        btn_row = QHBoxLayout()
        btn_save = IconButton("保存设置", object_name="Primary")
        btn_save.clicked.connect(self.save_settings)
        btn_backup = IconButton("备份数据库")
        btn_backup.clicked.connect(self.backup_db)
        btn_restore = IconButton("恢复数据库", object_name="Danger")
        btn_restore.clicked.connect(self.restore_db)
        btn_export = IconButton("导出程序配置")
        btn_export.clicked.connect(self.export_config)
        btn_import = IconButton("导入程序配置")
        btn_import.clicked.connect(self.import_config)
        btn_row.addWidget(btn_save)
        btn_row.addStretch()
        btn_row.addWidget(btn_backup)
        btn_row.addWidget(btn_restore)
        btn_row.addWidget(btn_export)
        btn_row.addWidget(btn_import)
        root.addLayout(btn_row)

        backup_card = CardFrame()
        bl = QVBoxLayout(backup_card)
        bl.setContentsMargins(14, 8, 14, 8)
        bl.addWidget(SectionTitle("数据安全说明"))
        bl.addWidget(QLabel(
            "• 本软件只管理配置与运行进程，不会修改、重命名或删除您原有的 Python 源文件。\n"
            "• 数据库、配置与日志均保存在本软件所在目录（G 盘），不写入 C 盘。\n"
            "• 恢复数据库前会自动创建一份当前数据库的备份。\n"
            "• 所有开机启动操作都会先征求您的确认。"))
        root.addWidget(backup_card)
        root.addStretch()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrollable(content))

    def _browse_scan_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "添加默认扫描目录")
        if path:
            existing = self.ed_scan_dirs.text().strip()
            self.ed_scan_dirs.setText((existing + ";" if existing else "") + path)

    def _load(self) -> None:
        self.cb_autostart_app.setChecked(bool(get_startup_entry(APP_RUN_NAME)))
        self.cb_default_python.clear()
        self.cb_default_python.addItem("（跟随系统默认）", "")
        for idx_env, env in enumerate(self.db.list_environments(), 1):
            label = f"{idx_env}. {env['name']} · {env['version']}"
            self.cb_default_python.addItem(label, env["python_path"])
            self.cb_default_python.setItemData(
                self.cb_default_python.count() - 1,
                f"路径：{env['python_path']}\n版本：{env['version'] or '未知'}",
                Qt.ToolTipRole,
            )
        default_py = self.db.get_setting("default_python", "")
        idx = self.cb_default_python.findData(default_py)
        self.cb_default_python.setCurrentIndex(max(0, idx))
        try:
            dirs = json.loads(self.db.get_setting("scan_dirs", "[]"))
        except Exception:
            dirs = []
        self.ed_scan_dirs.setText(";".join(str(d) for d in dirs) if isinstance(dirs, list) else "")
        self.sp_batch_interval.setValue(float(self.db.get_setting("batch_launch_interval", "0.8") or 0.8))
        self.sp_refresh.setValue(int(self.db.get_setting("refresh_interval_ms", "1500") or 1500))
        self.sp_log_days.setValue(int(self.db.get_setting("log_retention_days", "30") or 30))
        self.sp_log_mb.setValue(max(1, int(int(self.db.get_setting("log_max_bytes", "5242880") or 5242880) / 1048576)))
        self.cb_auto_scan.setChecked(self.db.get_setting("auto_scan_on_start", "false").lower() == "true")
        self.cb_minimize_tray.setChecked(self.db.get_setting("minimize_to_tray", "true").lower() == "true")
        self.cb_close_tray.setChecked(self.db.get_setting("close_to_tray", "true").lower() == "true")
        pos = self.db.get_setting("window_position", "remember")
        self.cb_window_pos.setCurrentIndex(
            {"remember": 0, "center": 1, "maximize": 2}.get(pos, 0))

    def save_settings(self) -> None:
        want_autostart = self.cb_autostart_app.isChecked()
        has_autostart = bool(get_startup_entry(APP_RUN_NAME))
        if want_autostart != has_autostart:
            if want_autostart:
                reply = QMessageBox.question(
                    self, "开机启动确认",
                    "确定让 Windows 开机时自动启动 Python Control Center 吗？\n"
                    "将写入当前用户的开机启动项，可在系统设置中随时取消。",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                )
                if reply != QMessageBox.Yes:
                    self.cb_autostart_app.setChecked(False)
                    return
                ok = set_startup_entry(APP_RUN_NAME, app_command())
            else:
                ok = set_startup_entry(APP_RUN_NAME, None)
            if not ok:
                QMessageBox.warning(self, "设置失败", "无法更新开机启动项，请检查权限")
                self.cb_autostart_app.setChecked(has_autostart)
                return

        dirs = [d.strip() for d in self.ed_scan_dirs.text().split(";") if d.strip()]
        values = {
            "default_python": self.cb_default_python.currentData() or "",
            "scan_dirs": json.dumps(dirs, ensure_ascii=False),
            "batch_launch_interval": f"{self.sp_batch_interval.value():.1f}",
            "refresh_interval_ms": str(self.sp_refresh.value()),
            "log_retention_days": str(self.sp_log_days.value()),
            "log_max_bytes": str(self.sp_log_mb.value() * 1048576),
            "auto_scan_on_start": "true" if self.cb_auto_scan.isChecked() else "false",
            "minimize_to_tray": "true" if self.cb_minimize_tray.isChecked() else "false",
            "close_to_tray": "true" if self.cb_close_tray.isChecked() else "false",
            "window_position": ["remember", "center", "maximize"][self.cb_window_pos.currentIndex()],
            "theme": "dark_tech",
            "auto_start_app": "true" if want_autostart else "false",
        }
        for k, v in values.items():
            self.db.set_setting(k, v)
        # 同步 config/settings.json（跟随数据库所在应用目录，避免多实例或测试污染项目根）
        path = self.db.db_path.parent.parent / "config" / "settings.json"
        try:
            existing = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except Exception:
            existing = {}
        existing.update({
            "default_python": values["default_python"],
            "scan_dirs": dirs,
            "batch_launch_interval": values["batch_launch_interval"],
            "refresh_interval_ms": values["refresh_interval_ms"],
            "log_retention_days": values["log_retention_days"],
            "log_max_bytes": values["log_max_bytes"],
            "auto_scan_on_start": self.cb_auto_scan.isChecked(),
            "minimize_to_tray": self.cb_minimize_tray.isChecked(),
            "close_to_tray": self.cb_close_tray.isChecked(),
            "window_position": values["window_position"],
            "theme": "dark_tech",
            "auto_start_app": want_autostart,
        })
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
        if self.log:
            self.log.system("系统设置已保存")
        QMessageBox.information(self, "已保存", "系统设置已保存到本地")

    def backup_db(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "备份数据库", "control_center_backup.db", "SQLite 数据库 (*.db)")
        if path:
            try:
                out = self.db.backup(path)
                self.log.system(f"数据库备份：{out}")
                QMessageBox.information(self, "备份完成", f"备份已保存到：\n{out}")
            except Exception as exc:
                QMessageBox.critical(self, "备份失败", str(exc))

    def restore_db(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "恢复数据库", "", "SQLite 数据库 (*.db)")
        if not path:
            return
        reply = QMessageBox.question(
            self, "确认恢复",
            "恢复数据库会覆盖当前所有程序配置、分组与历史记录。\n"
            "系统会自动先备份当前数据库，确定继续吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        try:
            self.db.backup()
            self.db.restore(path)
            self._load()
            self.log.system(f"数据库已从备份恢复：{path}", "WARN")
            QMessageBox.information(self, "恢复完成", "数据库已恢复，请重启软件以完全生效")
        except Exception as exc:
            QMessageBox.critical(self, "恢复失败", str(exc))

    def export_config(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出程序配置", "pcc_config.json",
                                              "JSON 配置文件 (*.json)")
        if path:
            try:
                self.db.export_config(path)
                QMessageBox.information(self, "导出完成", "配置已导出")
            except Exception as exc:
                QMessageBox.critical(self, "导出失败", str(exc))

    def import_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入程序配置", "",
                                              "JSON 配置文件 (*.json)")
        if path:
            try:
                counts = self.db.import_config(path, merge=True)
                self._load()
                QMessageBox.information(self, "导入完成", f"已合并导入 {counts['programs']} 个程序")
            except Exception as exc:
                QMessageBox.critical(self, "导入失败", str(exc))
