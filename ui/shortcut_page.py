"""快捷方式管理页面：配置扫描目录、后台扫描、预览并选择性登记。"""

from __future__ import annotations

import json

from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from core.paths import safe_path_text
from core.scanner import Scanner, default_scan_dirs
from .common import CardFrame, IconButton, PageHeader, SectionTitle, clear_cell_widgets


class ScanWorker(QThread):
    finished_scan = Signal(object)
    failed = Signal(str)

    def __init__(self, directories: list[str], recursive: bool, include_existing: bool, db):
        super().__init__()
        self.directories = directories
        self.recursive = recursive
        self.include_existing = include_existing
        self.db = db

    def run(self):
        # 工作线程里显式初始化 COM，确保 win32com 解析 .lnk 不退回逐个 PowerShell 进程
        com_ready = False
        try:
            import pythoncom
            pythoncom.CoInitialize()
            com_ready = True
        except Exception:
            pass
        try:
            records = Scanner(self.db).scan_paths(
                self.directories, self.recursive, self.include_existing
            )
            self.finished_scan.emit(records)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if com_ready:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass


class ShortcutPage(QWidget):
    programs_changed = Signal()

    def __init__(self, db, log_center=None, parent=None):
        super().__init__(parent)
        self.db = db
        self.log_center = log_center
        self._records: list[dict] = []
        self._worker: ScanWorker | None = None
        self._dirs = self._load_dirs()
        self._build_ui()

    def _load_dirs(self) -> list[str]:
        try:
            saved = json.loads(self.db.get_setting("scan_dirs", "[]"))
            if isinstance(saved, list) and saved:
                return [str(x) for x in saved]
        except Exception:
            pass
        return default_scan_dirs()

    def _save_dirs(self) -> None:
        self.db.set_setting("scan_dirs", json.dumps(self._dirs, ensure_ascii=False))

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)
        root.addWidget(PageHeader(
            "快捷方式管理",
            "自动发现 .py / .pyw / .lnk / .bat / .cmd 程序 — 只扫描登记，绝不自动运行"))

        top = CardFrame()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(14, 10, 14, 10)
        tl.addWidget(SectionTitle("扫描目录"))

        self.dir_list = QTableWidget(0, 2)
        self.dir_list.setHorizontalHeaderLabels(["目录路径", "操作"])
        self.dir_list.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.dir_list.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.dir_list.setColumnWidth(1, 78)
        self.dir_list.verticalHeader().setVisible(False)
        self.dir_list.verticalHeader().setDefaultSectionSize(34)
        self.dir_list.setMaximumHeight(210)
        for d in self._dirs:
            self._append_dir_row(d)
        tl.addWidget(self.dir_list)

        dir_actions = QHBoxLayout()
        self.ed_new_dir = QLineEdit()
        self.ed_new_dir.setPlaceholderText("输入文件夹路径，或通过右侧按钮选择")
        btn_browse = IconButton("选择文件夹")
        btn_browse.clicked.connect(self._browse_dir)
        btn_add_dir = IconButton("添加目录", object_name="Primary")
        btn_add_dir.clicked.connect(self._add_dir)
        btn_reset = IconButton("恢复默认目录")
        btn_reset.clicked.connect(self._reset_dirs)
        dir_actions.addWidget(self.ed_new_dir, 1)
        dir_actions.addWidget(btn_browse)
        dir_actions.addWidget(btn_add_dir)
        dir_actions.addWidget(btn_reset)
        tl.addLayout(dir_actions)

        scan_row = QHBoxLayout()
        self.cb_recursive = QCheckBox("包含子目录")
        self.cb_recursive.setChecked(True)
        self.cb_include_existing = QCheckBox("显示已登记的程序（默认自动去重）")
        self.btn_scan = IconButton("开始扫描", object_name="Primary")
        self.btn_scan.clicked.connect(self.start_scan)
        self.lbl_scan_status = QLabel("尚未扫描")
        self.lbl_scan_status.setObjectName("Hint")
        scan_row.addWidget(self.cb_recursive)
        scan_row.addWidget(self.cb_include_existing)
        scan_row.addWidget(self.btn_scan)
        scan_row.addWidget(self.lbl_scan_status)
        scan_row.addStretch()
        tl.addLayout(scan_row)
        root.addWidget(top)

        result_card = CardFrame()
        rl = QVBoxLayout(result_card)
        rl.setContentsMargins(14, 10, 14, 10)
        head = QHBoxLayout()
        head.addWidget(SectionTitle("扫描结果"))
        head.addStretch()
        btn_select_all = IconButton("全选")
        btn_select_all.clicked.connect(lambda: self._toggle_all(True))
        btn_select_none = IconButton("全不选")
        btn_select_none.clicked.connect(lambda: self._toggle_all(False))
        btn_import = IconButton("导入选中程序", object_name="Success")
        btn_import.clicked.connect(self.import_selected)
        head.addWidget(btn_select_all)
        head.addWidget(btn_select_none)
        head.addWidget(btn_import)
        rl.addLayout(head)

        self.tbl_results = QTableWidget(0, 6)
        self.tbl_results.setHorizontalHeaderLabels(
            ["选择", "显示名称", "来源类型", "真实路径", "解释器", "分类"])
        self.tbl_results.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_results.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tbl_results.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tbl_results.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.tbl_results.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.tbl_results.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.tbl_results.verticalHeader().setVisible(False)
        rl.addWidget(self.tbl_results)
        root.addWidget(result_card, 1)

    def _append_dir_row(self, path: str) -> None:
        row = self.dir_list.rowCount()
        self.dir_list.insertRow(row)
        self.dir_list.setItem(row, 0, QTableWidgetItem(path))
        btn = QPushButton("移除")
        btn.setFixedSize(58, 28)
        btn.clicked.connect(lambda _=False, r=row: self._remove_dir_row(r))
        self.dir_list.setCellWidget(row, 1, btn)

    def _remove_dir_row(self, row: int) -> None:
        item = self.dir_list.item(row, 0)
        if item:
            text = item.text()
            self._dirs = [d for d in self._dirs if d != text]
            self._save_dirs()
        self.dir_list.removeRow(row)
        for r in range(self.dir_list.rowCount()):
            btn = self.dir_list.cellWidget(r, 1)
            if btn:
                try:
                    btn.clicked.disconnect()
                except Exception:
                    pass
                btn.clicked.connect(lambda _=False, rr=r: self._remove_dir_row(rr))

    def _browse_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择扫描目录")
        if path:
            self.ed_new_dir.setText(safe_path_text(path))

    def _add_dir(self) -> None:
        text = safe_path_text(self.ed_new_dir.text())
        if not text:
            return
        from pathlib import Path
        if not Path(text).is_dir():
            QMessageBox.warning(self, "目录无效", f"目录不存在：\n{text}")
            return
        if text not in self._dirs:
            self._dirs.append(text)
            self._append_dir_row(text)
            self._save_dirs()
        self.ed_new_dir.clear()

    def _reset_dirs(self) -> None:
        self._dirs = default_scan_dirs()
        self._save_dirs()
        self.dir_list.setRowCount(0)
        for d in self._dirs:
            self._append_dir_row(d)

    def start_scan(self) -> None:
        dirs = [self.dir_list.item(r, 0).text()
                for r in range(self.dir_list.rowCount())
                if self.dir_list.item(r, 0)]
        if not dirs:
            QMessageBox.information(self, "提示", "请先添加至少一个扫描目录")
            return
        self.btn_scan.setEnabled(False)
        self.lbl_scan_status.setText("正在扫描（不会运行任何程序）...")
        self._worker = ScanWorker(dirs, self.cb_recursive.isChecked(),
                                  self.cb_include_existing.isChecked(), self.db)
        self._worker.finished_scan.connect(self._on_scan_done)
        self._worker.failed.connect(self._on_scan_failed)
        self._worker.start()

    def _on_scan_failed(self, message: str) -> None:
        self.btn_scan.setEnabled(True)
        self.lbl_scan_status.setText("扫描失败")
        if self.log_center:
            self.log_center.system(f"扫描失败: {message}", "ERROR")
        QMessageBox.critical(self, "扫描失败", message)

    def _on_scan_done(self, records: list[dict]) -> None:
        self._records = records
        self.btn_scan.setEnabled(True)
        self.lbl_scan_status.setText(f"发现 {len(records)} 个可登记程序")
        clear_cell_widgets(self.tbl_results)
        self.tbl_results.setRowCount(len(records))
        for i, rec in enumerate(records):
            cb = QCheckBox()
            cb.setChecked(True)
            self.tbl_results.setCellWidget(i, 0, cb)
            values = [rec["display_name"], rec["file_type"].upper(),
                      rec["path"], rec.get("interpreter") or "默认环境", rec["category"]]
            for col, val in enumerate(values, start=1):
                item = QTableWidgetItem(val)
                item.setToolTip(val)
                self.tbl_results.setItem(i, col, item)
        if self.log_center:
            self.log_center.system(f"扫描完成，发现 {len(records)} 个候选程序")

    def _toggle_all(self, checked: bool) -> None:
        for i in range(self.tbl_results.rowCount()):
            cb = self.tbl_results.cellWidget(i, 0)
            if isinstance(cb, QCheckBox):
                cb.setChecked(checked)

    def import_selected(self) -> None:
        selected = []
        for i, rec in enumerate(self._records):
            cb = self.tbl_results.cellWidget(i, 0)
            if isinstance(cb, QCheckBox) and cb.isChecked():
                selected.append(rec)
        if not selected:
            QMessageBox.information(self, "提示", "请先勾选要导入的程序")
            return
        scanner = Scanner(self.db)
        count = scanner.import_records(selected)
        if self.log_center:
            self.log_center.system(f"从扫描结果登记 {count} 个程序")
        self.programs_changed.emit()
        QMessageBox.information(self, "登记完成",
                                f"成功登记 {count} 个程序（已自动跳过重复项）。\n"
                                "原始文件未做任何修改。")
        self.start_scan()
