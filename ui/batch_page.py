"""批量任务页面：一键批量启动/停止、自定义启动分组、顺序与延迟、进度反馈。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .common import CardFrame, IconButton, PageHeader, SectionTitle, StatusBadge, clear_cell_widgets
from .dialogs import GroupDialog


class BatchPage(QWidget):
    programs_changed = Signal()
    start_requested = Signal(int)
    stop_all_requested = Signal()
    kill_all_python_requested = Signal()

    def __init__(self, db, pm, log_center, parent=None):
        super().__init__(parent)
        self.db = db
        self.pm = pm
        self.log = log_center
        self._current_group_id: int | None = None
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)
        root.addWidget(PageHeader(
            "批量任务", "分组启动、顺序控制、独立延迟 — 单个程序失败不影响其他程序"))

        quick = CardFrame()
        ql = QVBoxLayout(quick)
        ql.setContentsMargins(14, 10, 14, 10)
        row = QHBoxLayout()
        self.cb_batch_only = QCheckBox("仅启动「加入批量启动」的程序")
        self.cb_batch_only.setChecked(True)
        self.cb_fav_only = QCheckBox("仅收藏程序")
        self.btn_start_all = IconButton("一键启动全部", object_name="Primary")
        self.btn_stop_all = IconButton("■ 一键停止全部", object_name="Danger")
        self.btn_kill_python = IconButton("结束所有 Python 进程", object_name="Danger")
        self.btn_kill_python.setToolTip("释放端口占用：结束所有 python.exe / pythonw.exe，执行前会确认")
        self.btn_start_all.clicked.connect(self.launch_all)
        self.btn_stop_all.clicked.connect(self.stop_all)
        self.btn_kill_python.clicked.connect(self.kill_all_python_requested.emit)
        row.addWidget(self.cb_batch_only)
        row.addWidget(self.cb_fav_only)
        row.addStretch()
        row.addWidget(self.btn_start_all)
        row.addWidget(self.btn_stop_all)
        row.addWidget(self.btn_kill_python)
        ql.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress.setFormat("准备就绪")
        ql.addWidget(self.progress)
        self.lbl_result = QLabel("启动成功 0 / 失败 0")
        self.lbl_result.setObjectName("Hint")
        ql.addWidget(self.lbl_result)
        root.addWidget(quick)

        groups = CardFrame()
        gl = QVBoxLayout(groups)
        gl.setContentsMargins(14, 10, 14, 10)
        head = QHBoxLayout()
        head.addWidget(SectionTitle("自定义启动分组"))
        head.addStretch()
        btn_new = IconButton("新建分组", object_name="Primary")
        btn_edit = IconButton("编辑分组")
        btn_del = IconButton("删除分组", object_name="Danger")
        btn_run_group = IconButton("启动该分组", object_name="Success")
        btn_new.clicked.connect(self.new_group)
        btn_edit.clicked.connect(self.edit_group)
        btn_del.clicked.connect(self.delete_group)
        btn_run_group.clicked.connect(self.launch_group)
        for b in (btn_new, btn_edit, btn_del, btn_run_group):
            head.addWidget(b)
        gl.addLayout(head)

        split = QHBoxLayout()
        self.list_groups = QListWidget()
        self.list_groups.setMaximumWidth(200)
        self.list_groups.currentItemChanged.connect(self._on_group_selected)
        split.addWidget(self.list_groups)

        right = QVBoxLayout()
        self.lbl_group_desc = QLabel("选择左侧分组查看成员与启动顺序")
        self.lbl_group_desc.setObjectName("Hint")
        right.addWidget(self.lbl_group_desc)
        self.tbl_members = QTableWidget(0, 5)
        self.tbl_members.setHorizontalHeaderLabels(["顺序", "程序名称", "分类", "状态", "启动延迟(s)"])
        self.tbl_members.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_members.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tbl_members.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tbl_members.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.tbl_members.setColumnWidth(3, 88)
        self.tbl_members.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.tbl_members.verticalHeader().setVisible(False)
        self.tbl_members.verticalHeader().setDefaultSectionSize(32)
        right.addWidget(self.tbl_members)

        order_row = QHBoxLayout()
        btn_up = IconButton("上移")
        btn_down = IconButton("下移")
        btn_save_delay = IconButton("保存延迟", object_name="Primary")
        btn_up.clicked.connect(lambda: self._move_member(-1))
        btn_down.clicked.connect(lambda: self._move_member(1))
        btn_save_delay.clicked.connect(self._save_delays)
        order_row.addWidget(btn_up)
        order_row.addWidget(btn_down)
        order_row.addWidget(btn_save_delay)
        order_row.addStretch()
        right.addLayout(order_row)
        split.addLayout(right, 1)
        gl.addLayout(split)
        root.addWidget(groups, 1)

    def refresh(self) -> None:
        current = self._current_group_id
        groups = self.db.list_groups()
        self.list_groups.blockSignals(True)
        self.list_groups.clear()
        for g in groups:
            item = QListWidgetItem(g["name"])
            item.setData(Qt.UserRole, g["id"])
            self.list_groups.addItem(item)
        self.list_groups.blockSignals(False)
        if current is not None:
            for i in range(self.list_groups.count()):
                if self.list_groups.item(i).data(Qt.UserRole) == current:
                    self.list_groups.setCurrentRow(i)
                    break
        elif self.list_groups.count():
            self.list_groups.setCurrentRow(0)
        self._render_group()

    def _current_group(self) -> dict | None:
        item = self.list_groups.currentItem()
        if not item:
            return None
        return self.db.get_group(item.data(Qt.UserRole))

    def _on_group_selected(self, _cur, _prev) -> None:
        g = self._current_group()
        self._current_group_id = g["id"] if g else None
        self._render_group()

    def _render_group(self) -> None:
        g = self._current_group()
        if not g:
            self.lbl_group_desc.setText("暂无分组，点击「新建分组」创建")
            self.tbl_members.setRowCount(0)
            return
        self.lbl_group_desc.setText(f"{g['name']} — {g.get('description') or '按表格顺序依次启动'}")
        items = self.db.list_group_items(g["id"])
        programs = {p["id"]: p for p in self.db.list_programs()}
        clear_cell_widgets(self.tbl_members)
        self.tbl_members.setRowCount(len(items))
        for i, gi in enumerate(items):
            p = programs.get(gi["program_id"])
            if not p:
                continue
            self.tbl_members.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            name_item = QTableWidgetItem(p["display_name"])
            name_item.setData(Qt.UserRole, p["id"])
            self.tbl_members.setItem(i, 1, name_item)
            self.tbl_members.setItem(i, 2, QTableWidgetItem(p["category"]))
            self.tbl_members.setCellWidget(i, 3, StatusBadge(self.pm.status(p["id"])))
            self.tbl_members.setItem(i, 4, QTableWidgetItem(f"{gi['launch_delay']:.1f}"))

    def _group_item_tuples(self) -> list[tuple[int, int, float]]:
        result = []
        for i in range(self.tbl_members.rowCount()):
            item = self.tbl_members.item(i, 1)
            if not item:
                continue
            delay_item = self.tbl_members.item(i, 4)
            try:
                delay = float(delay_item.text()) if delay_item else 0.0
            except ValueError:
                delay = 0.0
            result.append((item.data(Qt.UserRole), i, max(0.0, delay)))
        return result

    def _move_member(self, direction: int) -> None:
        if self.tbl_members.rowCount() == 0:
            return
        row = self.tbl_members.currentRow()
        target = row + direction
        if row < 0 or target < 0 or target >= self.tbl_members.rowCount():
            return
        items = self._group_item_tuples()
        items[row], items[target] = items[target], items[row]
        # 交换后必须按新位置重排 sort_order，否则数据库仍按旧序号返回原顺序
        items = [(pid, idx, delay) for idx, (pid, _old_order, delay) in enumerate(items)]
        g = self._current_group()
        if g:
            self.db.set_group_items(g["id"], items)
            self._render_group()
            self.tbl_members.setCurrentCell(target, 1)

    def _save_delays(self) -> None:
        g = self._current_group()
        if g:
            self.db.set_group_items(g["id"], self._group_item_tuples())
            self._render_group()
            QMessageBox.information(self, "已保存", "成员启动延迟已保存")

    def launch_all(self) -> None:
        programs = [p for p in self.db.list_programs() if p.get("enabled", 1)]
        if self.cb_batch_only.isChecked():
            programs = [p for p in programs if p.get("in_batch_launch")]
        if self.cb_fav_only.isChecked():
            programs = [p for p in programs if p.get("favorite")]
        ids = [p["id"] for p in programs]
        if not ids:
            QMessageBox.information(self, "提示", "没有符合筛选条件的程序")
            return
        self.log.system(f"批量启动 {len(ids)} 个程序")
        self.pm.batch_start(ids, "batch")

    def stop_all(self) -> None:
        self.stop_all_requested.emit()

    def launch_group(self) -> None:
        g = self._current_group()
        if not g:
            return
        items = self.db.list_group_items(g["id"])
        delays = {gi["program_id"]: gi["launch_delay"] for gi in items}
        ids = [gi["program_id"] for gi in items]
        if not ids:
            QMessageBox.information(self, "提示", "该分组还没有成员")
            return
        self.log.system(f"启动分组「{g['name']}」，共 {len(ids)} 个程序")
        self.pm.batch_start(ids, "group", delays)

    def new_group(self) -> None:
        dlg = GroupDialog(self.db, parent=self)
        if dlg.exec() and dlg.result_data:
            d = dlg.result_data
            try:
                gid = self.db.add_group(d["name"], d["description"])
                self.db.set_group_items(gid, d["items"])
                self._current_group_id = gid
                self.refresh()
                self.programs_changed.emit()
            except Exception as exc:
                QMessageBox.warning(self, "创建失败", str(exc))

    def edit_group(self) -> None:
        g = self._current_group()
        if not g:
            return
        dlg = GroupDialog(self.db, g, self)
        if dlg.exec() and dlg.result_data:
            d = dlg.result_data
            self.db.update_group(g["id"], d["name"], d["description"])
            self.db.set_group_items(g["id"], d["items"])
            self.refresh()
            self.programs_changed.emit()

    def delete_group(self) -> None:
        g = self._current_group()
        if not g:
            return
        reply = QMessageBox.question(
            self, "确认删除", f"确定删除分组「{g['name']}」吗？\n（不会删除组内程序本身）",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.db.delete_group(g["id"])
            self._current_group_id = None
            self.refresh()
            self.programs_changed.emit()

    def on_batch_progress(self, done: int, total: int, success: int, failed: int) -> None:
        percent = int(done * 100 / total) if total else 0
        self.progress.setValue(percent)
        if total and done >= total:
            self.progress.setFormat(f"已完成 {done}/{total}")
            self.lbl_result.setText(f"启动成功 {success} / 失败 {failed}")
        elif total:
            self.progress.setFormat(f"批量启动中 {done}/{total}")
            self.lbl_result.setText(f"已派发 {done}，成功 {success}，失败 {failed}")
