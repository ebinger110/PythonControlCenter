"""Python 环境管理页面：自动发现、手动添加、有效性校验、版本显示、依赖检查。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
    QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.environment_manager import EnvironmentManager
from .common import IconButton, PageHeader
from .dialogs import DependencyDialog


class EnvScanWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, manager: EnvironmentManager, roots: list[str]):
        super().__init__()
        self.manager = manager
        self.roots = roots

    def run(self):
        try:
            self.done.emit(self.manager.scan_all(self.roots))
        except Exception as exc:
            self.failed.emit(str(exc))


class EnvironmentPage(QWidget):
    environments_changed = Signal()

    def __init__(self, db, log_center, parent=None):
        super().__init__(parent)
        self.db = db
        self.log = log_center
        self.manager = EnvironmentManager(db)
        self._worker: EnvScanWorker | None = None
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        root.addWidget(PageHeader(
            "环境管理",
            "不同程序可使用不同的 Python 解释器 — 只检查依赖，绝不自动升级或卸载"))

        bar = QHBoxLayout()
        btn_scan = IconButton("🔍 自动识别系统与虚拟环境", object_name="Primary")
        btn_add = IconButton("＋ 手动选择 python.exe")
        btn_check = IconButton("✓ 校验选中环境")
        btn_default = IconButton("设为默认环境")
        btn_deps = IconButton("检查程序依赖")
        btn_del = IconButton("移除环境", object_name="Danger")
        btn_scan.clicked.connect(self.auto_scan)
        btn_add.clicked.connect(self.add_manual)
        btn_check.clicked.connect(self.check_selected)
        btn_default.clicked.connect(self.set_default)
        btn_deps.clicked.connect(self.check_dependencies)
        btn_del.clicked.connect(self.remove_selected)
        for b in (btn_scan, btn_add, btn_check, btn_default, btn_deps, btn_del):
            bar.addWidget(b)
        bar.addStretch()
        root.addLayout(bar)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["环境名称", "Python 路径", "类型", "版本", "有效", "默认", "最近检查"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for c in (2, 3, 4, 5, 6):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table, 1)

    def _selected_env_id(self) -> int | None:
        rows = {idx.row() for idx in self.table.selectedIndexes()}
        if not rows:
            return None
        item = self.table.item(next(iter(rows)), 0)
        return item.data(Qt.UserRole) if item else None

    def refresh(self) -> None:
        envs = self.db.list_environments()
        self.table.setRowCount(len(envs))
        for i, env in enumerate(envs):
            name = QTableWidgetItem(env["name"])
            name.setData(Qt.UserRole, env["id"])
            self.table.setItem(i, 0, name)
            self.table.setItem(i, 1, QTableWidgetItem(env["python_path"]))
            self.table.setItem(i, 2, QTableWidgetItem(env["env_type"]))
            self.table.setItem(i, 3, QTableWidgetItem(env["version"] or "-"))
            self.table.setItem(i, 4, QTableWidgetItem("有效" if env["valid"] else "无效"))
            self.table.setItem(i, 5, QTableWidgetItem("★ 默认" if env["is_default"] else ""))
            self.table.setItem(i, 6, QTableWidgetItem(env["last_checked"] or "-"))

    def auto_scan(self) -> None:
        from core.scanner import default_scan_dirs
        roots = default_scan_dirs()
        saved = self.db.get_setting("scan_dirs", "[]")
        import json
        try:
            extra = json.loads(saved)
            if isinstance(extra, list):
                roots.extend(str(x) for x in extra)
        except Exception:
            pass
        self._worker = EnvScanWorker(self.manager, roots)
        self._worker.done.connect(self._on_scan_done)
        self._worker.failed.connect(self._on_scan_failed)
        self._worker.start()
        QMessageBox.information(self, "扫描中", "正在后台识别 Python 环境，完成后会提示结果。")

    def _on_scan_done(self, result: dict) -> None:
        self.refresh()
        self.environments_changed.emit()
        if self.log:
            self.log.system(f"扫描 Python 环境：{result}")
        QMessageBox.information(
            self, "识别完成",
            f"探测到 {result['scanned']} 个解释器，环境库共 {result['total']} 个。")

    def _on_scan_failed(self, message: str) -> None:
        QMessageBox.critical(self, "扫描失败", message)

    def add_manual(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 python.exe", filter="Python 解释器 (python.exe);;所有文件 (*)")
        if not path:
            return
        info = self.manager.validate(path)
        if not info["valid"]:
            QMessageBox.warning(self, "解释器无效", f"无法运行该解释器：\n{path}\n{info['reason']}")
            return
        name, ok = QInputDialog.getText(self, "环境名称", "显示名称：",
                                        text=self.manager.display_name(path,
                                             self.manager.detect_env_type(path)))
        if not ok:
            return
        self.manager.add_environment(path, name.strip() or name)
        self.refresh()
        self.environments_changed.emit()
        QMessageBox.information(self, "添加成功", f"已添加 Python {info['version']}")

    def check_selected(self) -> None:
        env_id = self._selected_env_id()
        if env_id is None:
            QMessageBox.information(self, "提示", "请先选中一个环境")
            return
        info = self.manager.recheck(env_id)
        self.refresh()
        self.environments_changed.emit()
        QMessageBox.information(
            self, "校验结果",
            ("有效\n版本：" + info["version"]) if info["valid"]
            else ("无效\n" + info.get("reason", "")))

    def set_default(self) -> None:
        env_id = self._selected_env_id()
        if env_id is None:
            QMessageBox.information(self, "提示", "请先选中一个环境")
            return
        env = self.db.get_environment(env_id)
        if not env or not env["valid"]:
            QMessageBox.warning(self, "无法设置", "请选择有效的解释器")
            return
        self.db.set_default_environment(env_id)
        self.db.set_setting("default_python", env["python_path"])
        self.refresh()
        self.environments_changed.emit()
        QMessageBox.information(self, "已设置", f"默认环境已切换为：{env['name']}")

    def remove_selected(self) -> None:
        env_id = self._selected_env_id()
        if env_id is None:
            return
        env = self.db.get_environment(env_id)
        reply = QMessageBox.question(
            self, "移除环境",
            f"确定从环境库移除「{env['name']}」吗？\n"
            "仅移除配置记录，不会删除磁盘上的 Python 或虚拟环境。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.db.delete_environment(env_id)
            self.refresh()
            self.environments_changed.emit()

    def check_dependencies(self) -> None:
        programs = self.db.list_programs()
        if not programs:
            QMessageBox.information(self, "提示", "请先添加程序，再检查其依赖")
            return
        names = [f"{p['display_name']}  [{p['category']}]" for p in programs]
        item, ok = QInputDialog.getItem(self, "选择程序", "按该程序目录的 requirements.txt 检查：",
                                        names, 0, False)
        if not ok:
            return
        program = programs[names.index(item)]
        interpreter = program.get("interpreter") or self.db.get_setting("default_python") or ""
        if not interpreter:
            envs = [e for e in self.db.list_environments() if e["valid"]]
            if not envs:
                QMessageBox.warning(self, "提示", "请先识别或添加一个有效的 Python 环境")
                return
            interpreter = envs[0]["python_path"]
        deps = self.manager.check_dependencies(interpreter, program["path"])
        lines = [f"程序：{program['display_name']}", f"解释器：{interpreter}", ""]
        if not deps:
            lines.append("未在该程序目录或上级目录找到 requirements.txt，或文件内无依赖声明。")
        else:
            for d in deps:
                lines.append(f"{'✓ 已安装' if d['installed'] else '✗ 缺失'}  "
                             f"{d['name']}" + (f"  ({d['version']})" if d['version'] else ""))
        DependencyDialog(f"依赖检查 · {program['display_name']}", lines, self).exec()
