"""全部程序 / 程序分类页面：程序配置管理与独立启停。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from .common import IconButton, PageHeader, StatusBadge, clear_cell_widgets, status_text
from .dialogs import BatchEditDialog, ProgramDialog


COLUMNS = ["选", "★", "程序名称", "分类", "状态", "程序路径", "解释器", "参数", "延迟(s)", "备注"]


class ProgramManagerPage(QWidget):
    programs_changed = Signal()
    start_requested = Signal(int)
    stop_requested = Signal(int)
    live_log_requested = Signal(int)

    def __init__(self, db, pm, log_center, category_mode: bool = False, parent=None):
        super().__init__(parent)
        self.db = db
        self.pm = pm
        self.log = log_center
        self.category_mode = category_mode
        self._rows: list[dict] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        title = "程序分类" if self.category_mode else "全部程序"
        sub = "按分类组织和管理程序，双击名称可直接启动" if self.category_mode else \
              "统一管理所有独立 Python 程序 — 删除配置不会删除原始文件"
        root.addWidget(PageHeader(title, sub))

        # 工具栏
        bar = QHBoxLayout()
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("搜索程序名称、路径、备注...")
        self.ed_search.textChanged.connect(lambda _: self.refresh())
        self.cb_category = QComboBox()
        self.cb_category.addItem("全部分类")
        self.cb_category.currentTextChanged.connect(lambda _: self.refresh())
        self.cb_status = QComboBox()
        self.cb_status.addItems(["全部状态", "运行中", "已停止", "启动异常"])
        self.cb_status.currentTextChanged.connect(lambda _: self.refresh())
        self.cb_favorite = QCheckBox("仅看收藏")
        self.cb_favorite.stateChanged.connect(lambda _: self.refresh())
        bar.addWidget(self.ed_search, 2)
        bar.addWidget(self.cb_category, 1)
        bar.addWidget(self.cb_status, 1)
        bar.addWidget(self.cb_favorite)
        bar.addStretch()
        root.addLayout(bar)

        action_bar = QHBoxLayout()
        self.btn_add = IconButton("添加程序", object_name="Primary")
        self.btn_edit = IconButton("编辑")
        self.btn_start = IconButton("启动", object_name="Success")
        self.btn_live_log = IconButton("带日志窗口启动", object_name="Primary")
        self.btn_stop = IconButton("■ 停止", object_name="Danger")
        self.btn_batch_edit = IconButton("批量编辑")
        self.btn_batch_delete = IconButton("批量删除配置", object_name="Danger")
        self.btn_import = IconButton("导入配置")
        self.btn_export = IconButton("导出配置")
        self.btn_refresh = IconButton("刷新")
        for btn in (self.btn_add, self.btn_edit, self.btn_start, self.btn_live_log, self.btn_stop,
                    self.btn_batch_edit, self.btn_batch_delete,
                    self.btn_import, self.btn_export, self.btn_refresh):
            action_bar.addWidget(btn)
        action_bar.addStretch()
        self.btn_add.clicked.connect(self.add_program)
        self.btn_edit.clicked.connect(self.edit_program)
        self.btn_start.clicked.connect(self.start_selected)
        self.btn_live_log.clicked.connect(self._open_live_log)
        self.btn_stop.clicked.connect(self.stop_selected)
        self.btn_batch_edit.clicked.connect(self.batch_edit)
        self.btn_batch_delete.clicked.connect(self.batch_delete)
        self.btn_import.clicked.connect(self.import_config)
        self.btn_export.clicked.connect(self.export_config)
        self.btn_refresh.clicked.connect(self.refresh)
        root.addLayout(action_bar)

        # 主体：分类模式下左侧分类列表
        body = QHBoxLayout()
        if self.category_mode:
            self.cat_list = QListWidget()
            self.cat_list.setMinimumWidth(150)
            self.cat_list.setMaximumWidth(180)
            self.cat_list.currentItemChanged.connect(lambda _a, _b: self.refresh())
            btn_add_cat = IconButton("新增分类")
            btn_add_cat.clicked.connect(self.add_category)
            cat_box = QVBoxLayout()
            cat_box.addWidget(self.cat_list)
            cat_box.addWidget(btn_add_cat)
            body.addLayout(cat_box, 0)
            self._load_category_list()
        else:
            self.cat_list = None

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        # 长路径中间省略，保留开头盘符与末尾文件名，便于区分程序
        self.table.setTextElideMode(Qt.ElideMiddle)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Interactive)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        header.setSectionResizeMode(5, QHeaderView.Stretch)   # 程序路径占满剩余宽度
        header.setSectionResizeMode(6, QHeaderView.Interactive)
        header.setSectionResizeMode(7, QHeaderView.Interactive)
        header.setSectionResizeMode(8, QHeaderView.Fixed)
        header.setSectionResizeMode(9, QHeaderView.Interactive)
        self.table.setColumnWidth(0, 42)
        self.table.setColumnWidth(1, 36)
        self.table.setColumnWidth(2, 150)
        self.table.setColumnWidth(3, 78)
        self.table.setColumnWidth(4, 92)
        self.table.setColumnWidth(6, 150)
        self.table.setColumnWidth(7, 100)
        self.table.setColumnWidth(8, 68)
        self.table.setColumnWidth(9, 130)
        self.table.setMinimumWidth(720)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.doubleClicked.connect(self._on_double_click)
        body.addWidget(self.table, 1)
        root.addLayout(body, 1)

    def _load_category_list(self) -> None:
        if not self.cat_list:
            return
        self.cat_list.clear()
        self.cat_list.addItem(QListWidgetItem("全部程序"))
        for cat in self.db.list_categories():
            self.cat_list.addItem(QListWidgetItem(cat["name"]))

    def _selected_program_ids(self) -> list[int]:
        ids = []
        for row in range(self.table.rowCount()):
            cb = self.table.cellWidget(row, 0)
            if isinstance(cb, QCheckBox) and cb.isChecked():
                item = self.table.item(row, 2)
                if item:
                    ids.append(item.data(Qt.UserRole))
        selected_rows = {idx.row() for idx in self.table.selectedIndexes()}
        for row in selected_rows:
            item = self.table.item(row, 2)
            if item:
                pid = item.data(Qt.UserRole)
                if pid not in ids:
                    ids.append(pid)
        return ids

    def refresh(self) -> None:
        # 更新分类下拉
        cats = [c["name"] for c in self.db.list_categories()]
        current_cat = self.cb_category.currentText()
        self.cb_category.blockSignals(True)
        self.cb_category.clear()
        self.cb_category.addItem("全部分类")
        self.cb_category.addItems(cats)
        idx = self.cb_category.findText(current_cat)
        self.cb_category.setCurrentIndex(max(0, idx))
        self.cb_category.blockSignals(False)

        keyword = self.ed_search.text().strip().lower()
        cat_filter = self.cb_category.currentText()
        if self.category_mode and self.cat_list and self.cat_list.currentItem():
            cat_filter = self.cat_list.currentItem().text()
            if cat_filter == "全部程序":
                cat_filter = "全部分类"
        status_filter = self.cb_status.currentText()
        only_fav = self.cb_favorite.isChecked()

        rows = []
        for p in self.db.list_programs():
            st = self.pm.status(p["id"])
            if keyword and not any(keyword in str(p.get(k, "")).lower()
                                   for k in ("display_name", "path", "notes", "arguments")):
                continue
            if cat_filter != "全部分类" and p["category"] != cat_filter:
                continue
            if status_filter == "运行中" and st not in ("starting", "running", "stopping"):
                continue
            if status_filter == "已停止" and st not in ("not_started", "stopped"):
                continue
            if status_filter == "启动异常" and st not in ("launch_failed", "crashed"):
                continue
            if only_fav and not p.get("favorite"):
                continue
            rows.append(p)
        clear_cell_widgets(self.table)
        self._rows = rows
        self.table.setRowCount(len(rows))
        env_names = {e["python_path"].lower(): e["name"] for e in self.db.list_environments()}
        for i, p in enumerate(rows):
            cb = QCheckBox()
            cb.setObjectName("RowCheck")
            cb.setToolTip("勾选后可批量操作")
            cb.setChecked(False)
            self.table.setCellWidget(i, 0, cb)
            fav = QTableWidgetItem("★" if p.get("favorite") else "☆")
            fav.setTextAlignment(Qt.AlignCenter)
            fav.setData(Qt.UserRole, p["id"])  # 用第 2 列也存一份
            self.table.setItem(i, 1, fav)
            name_item = QTableWidgetItem(p["display_name"])
            name_item.setData(Qt.UserRole, p["id"])
            name_item.setToolTip(f"双击启动：{p['display_name']}\n路径：{p.get('path', '')}")
            self.table.setItem(i, 2, name_item)
            self.table.setItem(i, 3, QTableWidgetItem(p.get("category", "")))
            self.table.setCellWidget(i, 4, StatusBadge(self.pm.status(p["id"])))
            for col, key in ((5, "path"), (7, "arguments")):
                val = p.get(key) or ""
                item = QTableWidgetItem(val)
                item.setToolTip(val)
                self.table.setItem(i, col, item)
            interp = p.get("interpreter") or ""
            if interp:
                short = env_names.get(interp.lower(), Path(interp).name)
                interp_item = QTableWidgetItem(short)
                interp_item.setToolTip(interp)
            else:
                interp_item = QTableWidgetItem("默认环境")
                interp_item.setToolTip("使用「系统设置」中指定的默认 Python 环境")
            self.table.setItem(i, 6, interp_item)
            self.table.setItem(i, 8, QTableWidgetItem(f"{p.get('launch_delay', 0):.1f}"))
            self.table.setItem(i, 9, QTableWidgetItem(p.get("notes", "")))

    def _on_double_click(self, index) -> None:
        if index.column() == 1:
            pid = self.table.item(index.row(), 2).data(Qt.UserRole)
            p = self.db.get_program(pid)
            if p:
                self.db.update_program(pid, {"favorite": 0 if p["favorite"] else 1})
                self.refresh()
                self.programs_changed.emit()
        elif index.column() >= 2:
            self.start_selected(only_row=index.row())

    def add_program(self) -> None:
        dlg = ProgramDialog(self.db, parent=self)
        if dlg.exec():
            self.db.add_program(dlg.data)
            self._sync_autostart()
            self.log.system(f"添加程序：{dlg.data['display_name']}")
            self.refresh()
            self.programs_changed.emit()

    def edit_program(self) -> None:
        ids = self._selected_program_ids()
        if len(ids) != 1:
            QMessageBox.information(self, "提示", "请选中一个程序进行编辑")
            return
        p = self.db.get_program(ids[0])
        dlg = ProgramDialog(self.db, p, self)
        if dlg.exec():
            self.db.update_program(ids[0], dlg.data)
            self._sync_autostart()
            self.log.system(f"更新程序配置：{dlg.data['display_name']}")
            self.refresh()
            self.programs_changed.emit()

    def _sync_autostart(self) -> None:
        try:
            from core.startup import sync_program_startup
            sync_program_startup(self.db.list_programs())
        except Exception:
            pass

    def start_selected(self, only_row: int | None = None) -> None:
        ids = ([self.table.item(only_row, 2).data(Qt.UserRole)]
               if only_row is not None else self._selected_program_ids())
        if not ids:
            QMessageBox.information(self, "提示", "请先选中要启动的程序")
            return
        for pid in ids:
            if self.pm.status(pid) in ("starting", "running", "stopping"):
                continue
            self.start_requested.emit(pid)

    def _open_live_log(self) -> None:
        ids = self._selected_program_ids()
        if not ids:
            QMessageBox.information(self, "提示", "请先选中一个程序")
            return
        self.live_log_requested.emit(ids[0])

    def stop_selected(self) -> None:
        ids = self._selected_program_ids()
        if not ids:
            QMessageBox.information(self, "提示", "请先选中要停止的程序")
            return
        for pid in ids:
            self.stop_requested.emit(pid)

    def batch_edit(self) -> None:
        ids = self._selected_program_ids()
        if not ids:
            QMessageBox.information(self, "提示", "请先选中要批量编辑的程序")
            return
        dlg = BatchEditDialog(self.db, len(ids), self)
        if dlg.exec() and dlg.data:
            for pid in ids:
                self.db.update_program(pid, dlg.data)
            self.refresh()
            self.programs_changed.emit()

    def batch_delete(self) -> None:
        ids = self._selected_program_ids()
        if not ids:
            QMessageBox.information(self, "提示", "请先选中要删除的程序")
            return
        names = "\n".join(f"• {self.db.get_program(i)['display_name']}" for i in ids)
        reply = QMessageBox.question(
            self, "确认删除程序配置",
            f"即将删除以下 {len(ids)} 个程序的配置记录：\n{names}\n\n"
            "注意：仅删除管理中心里的配置，绝对不会删除或修改磁盘上的原始 Python 文件。\n"
            "确定继续吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            count = self.db.delete_programs(ids)
            self._sync_autostart()
            self.log.system(f"删除 {count} 个程序配置（原始文件未动）", "WARN")
            self.refresh()
            self.programs_changed.emit()

    def add_category(self) -> None:
        name, ok = QInputDialog.getText(self, "新增分类", "分类名称：")
        if ok and name.strip():
            try:
                self.db.add_category(name.strip())
                self._load_category_list()
                self.refresh()
            except Exception as exc:
                QMessageBox.warning(self, "新增失败", str(exc))

    def export_config(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "导出程序配置", "pcc_config.json", "JSON 配置文件 (*.json)")
        if path:
            try:
                self.db.export_config(path)
                self.log.system(f"导出配置：{path}")
                QMessageBox.information(self, "完成", "配置已导出")
            except Exception as exc:
                QMessageBox.critical(self, "导出失败", str(exc))

    def import_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "导入程序配置", "", "JSON 配置文件 (*.json)")
        if not path:
            return
        reply = QMessageBox.question(
            self, "导入方式",
            "选择「是」按路径合并导入（保留现有程序）；\n"
            "选择「否」覆盖现有程序与分组配置。",
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel, QMessageBox.Yes,
        )
        if reply == QMessageBox.Cancel:
            return
        try:
            counts = self.db.import_config(path, merge=(reply == QMessageBox.Yes))
            self._load_category_list()
            self.refresh()
            self.programs_changed.emit()
            self.log.system(f"导入配置：{counts}")
            QMessageBox.information(self, "导入完成",
                                    f"导入程序 {counts['programs']} 个、分组 {counts['groups']} 个")
        except Exception as exc:
            QMessageBox.critical(self, "导入失败", str(exc))
