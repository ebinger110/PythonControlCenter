"""各类对话框：程序编辑、分组编辑、批量编辑、退出确认、依赖检查。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QSpinBox, QTextEdit,
    QVBoxLayout, QWidget,
)

from core.paths import safe_path_text
from .common import SectionTitle, add_form_row, scrollable

DELAY_MARK = "  [延迟 "


def _button_box(standard) -> QDialogButtonBox:
    """统一按钮文案为中文，避免系统默认显示英文 OK / Cancel。"""
    box = QDialogButtonBox(standard)
    for role, label in ((QDialogButtonBox.Ok, "确定"),
                        (QDialogButtonBox.Cancel, "取消"),
                        (QDialogButtonBox.Close, "关闭")):
        btn = box.button(role)
        if btn is not None:
            btn.setText(label)
            btn.setMinimumWidth(76)
    return box


def _apply_delay_text(item: QListWidgetItem, delay: float) -> None:
    """更新列表项上的延迟标记，重复调用不会叠加。"""
    base = item.text().split(DELAY_MARK)[0]
    item.setText(f"{base}{DELAY_MARK}{delay:.1f}s]" if delay else base)


class ProgramDialog(QDialog):
    """新增 / 编辑程序配置。"""

    def __init__(self, db, program: dict | None = None, parent=None):
        super().__init__(parent)
        self.db = db
        self.program = program or {}
        self.data: dict = {}
        self.setWindowTitle("编辑程序配置" if program else "添加新程序")
        self.setMinimumWidth(680)
        self.setMinimumHeight(640)
        self._build_ui()
        self._load()

    def _build_ui(self) -> None:
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        tip = QLabel(
            "<span style='color:#fb7185;font-weight:700'>* 必填</span>"
            "<span style='color:#8ba5c4'>　其余均为可选项，可留空；"
            "「Python 解释器」留空表示使用「系统设置」里的默认 Python 环境。</span>")
        tip.setObjectName("FormHint")
        root.addWidget(tip)

        form = QFormLayout()
        form.setSpacing(10)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("必填，例如：西游之旅")
        self.ed_original = QLineEdit()
        self.ed_original.setReadOnly(True)
        self.ed_original.setPlaceholderText("选择文件后自动填充")
        self.ed_path = QLineEdit()
        self.ed_path.setPlaceholderText("必填，支持 .py / .pyw / .bat / .cmd / .exe")
        btn_path = QPushButton("浏览...")
        btn_path.clicked.connect(lambda: self._browse(self.ed_path, "选择程序文件", "file"))
        path_row = QHBoxLayout()
        path_row.addWidget(self.ed_path, 1)
        path_row.addWidget(btn_path)

        self.ed_interp = QComboBox()
        self.ed_interp.setEditable(True)
        self.ed_interp.setPlaceholderText("可选：留空=默认环境，点右侧小箭头选择已识别版本")
        self.ed_interp.setMaxVisibleItems(8)
        self.ed_interp.setToolTip("点右侧小三角展开已识别的 Python 版本；悬停每项可看完整路径")
        self.ed_interp.addItem("（留空 = 使用默认环境）", "")
        for idx_env, env in enumerate(self.db.list_environments(), 1):
            label = f"{idx_env}. {env['name']} · {env['version'] or '版本未知'}"
            self.ed_interp.addItem(label, env["python_path"])
            self.ed_interp.setItemData(
                self.ed_interp.count() - 1,
                f"路径：{env['python_path']}\n版本：{env['version'] or '未知'}",
                Qt.ToolTipRole,
            )
        self.ed_interp.setCurrentIndex(0)
        btn_interp = QPushButton("浏览...")
        btn_interp.clicked.connect(lambda: self._browse(self.ed_interp, "选择 python.exe", "python"))
        interp_row = QHBoxLayout()
        interp_row.addWidget(self.ed_interp, 1)
        interp_row.addWidget(btn_interp)

        self.ed_args = QLineEdit()
        self.ed_args.setPlaceholderText("可选，例如 --port 8000")
        self.ed_workdir = QLineEdit()
        self.ed_workdir.setPlaceholderText("可选，留空则使用程序所在目录")
        btn_workdir = QPushButton("浏览...")
        btn_workdir.clicked.connect(lambda: self._browse(self.ed_workdir, "选择工作目录", "dir"))
        workdir_row = QHBoxLayout()
        workdir_row.addWidget(self.ed_workdir, 1)
        workdir_row.addWidget(btn_workdir)

        self.cb_category = QComboBox()
        for cat in self.db.list_categories():
            self.cb_category.addItem(cat["name"])
        self.ed_notes = QLineEdit()
        self.ed_notes.setPlaceholderText("可选")
        self.ed_icon = QLineEdit()
        self.ed_icon.setPlaceholderText("可选，支持 .ico / .png")
        btn_icon = QPushButton("浏览...")
        btn_icon.clicked.connect(lambda: self._browse(self.ed_icon, "选择图标", "icon"))
        icon_row = QHBoxLayout()
        icon_row.addWidget(self.ed_icon, 1)
        icon_row.addWidget(btn_icon)

        add_form_row(form, "显示名称", self.ed_name, required=True, parent=content)
        add_form_row(form, "原始文件名", self.ed_original, parent=content)
        add_form_row(form, "程序路径", path_row, required=True, parent=content)
        add_form_row(form, "Python 解释器", interp_row, parent=content)
        add_form_row(form, "启动参数", self.ed_args, parent=content)
        add_form_row(form, "工作目录", workdir_row, parent=content)
        add_form_row(form, "程序分类", self.cb_category, parent=content)
        add_form_row(form, "备注", self.ed_notes, parent=content)
        add_form_row(form, "自定义图标", icon_row, parent=content)
        root.addLayout(form)

        # 启动与重启策略
        root.addWidget(SectionTitle("启动与重启策略"))
        row1 = QHBoxLayout()
        self.cb_batch = QCheckBox("加入批量启动")
        self.cb_favorite = QCheckBox("收藏")
        self.cb_enabled = QCheckBox("启用")
        self.cb_autostart = QCheckBox("开机启动（需确认）")
        row1.addWidget(self.cb_batch)
        row1.addWidget(self.cb_favorite)
        row1.addWidget(self.cb_enabled)
        row1.addWidget(self.cb_autostart)
        row1.addStretch()
        root.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("启动延迟(秒)"))
        self.sp_delay = QDoubleSpinBox()
        self.sp_delay.setRange(0, 3600)
        self.sp_delay.setDecimals(1)
        row2.addWidget(self.sp_delay)
        row2.addWidget(QLabel("最大重启次数"))
        self.sp_restarts = QSpinBox()
        self.sp_restarts.setRange(0, 20)
        row2.addWidget(self.sp_restarts)
        row2.addWidget(QLabel("重启间隔(秒)"))
        self.sp_interval = QDoubleSpinBox()
        self.sp_interval.setRange(0.5, 3600)
        self.sp_interval.setDecimals(1)
        row2.addWidget(self.sp_interval)
        row2.addStretch()
        root.addLayout(row2)

        row3 = QHBoxLayout()
        self.cb_autorestart = QCheckBox("允许异常退出后自动重启")
        self.cb_protection = QCheckBox("连续失败保护（快速退出不重试）")
        row3.addWidget(self.cb_autorestart)
        row3.addWidget(self.cb_protection)
        row3.addStretch()
        root.addLayout(row3)

        buttons = _button_box(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrollable(content))

    def _browse(self, target: QLineEdit, title: str, kind: str) -> None:
        if kind == "dir":
            path = QFileDialog.getExistingDirectory(self, title)
        elif kind == "python":
            path, _ = QFileDialog.getOpenFileName(self, title, filter="Python 解释器 (python.exe);;所有文件 (*)")
        elif kind == "icon":
            path, _ = QFileDialog.getOpenFileName(self, title, filter="图标 (*.ico *.png *.svg);;所有文件 (*)")
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, title, filter="程序文件 (*.py *.pyw *.bat *.cmd *.exe *.lnk);;所有文件 (*)")
        if path:
            text = safe_path_text(path)
            if isinstance(target, QComboBox):
                idx = target.findData(text)
                if idx >= 0:
                    target.setCurrentIndex(idx)
                else:
                    target.setCurrentText(text)
            else:
                target.setText(text)
            if target is self.ed_path and not self.ed_name.text():
                self.ed_name.setText(Path(path).stem)

    def _load(self) -> None:
        p = self.program
        self.ed_name.setText(p.get("display_name", ""))
        self.ed_original.setText(p.get("original_name", ""))
        self.ed_path.setText(p.get("path", ""))
        interp = p.get("interpreter", "") or ""
        idx = self.ed_interp.findData(interp)
        if idx >= 0:
            self.ed_interp.setCurrentIndex(idx)
        else:
            self.ed_interp.setCurrentText(interp)
        self.ed_args.setText(p.get("arguments", ""))
        self.ed_workdir.setText(p.get("working_dir", ""))
        self.ed_notes.setText(p.get("notes", ""))
        self.ed_icon.setText(p.get("icon_path", ""))
        idx = self.cb_category.findText(p.get("category", "其他"))
        if idx >= 0:
            self.cb_category.setCurrentIndex(idx)
        self.cb_batch.setChecked(bool(p.get("in_batch_launch", 1)))
        self.cb_favorite.setChecked(bool(p.get("favorite", 0)))
        self.cb_enabled.setChecked(bool(p.get("enabled", 1)))
        self.cb_autostart.setChecked(bool(p.get("auto_start", 0)))
        self.sp_delay.setValue(float(p.get("launch_delay", 0) or 0))
        self.cb_autorestart.setChecked(bool(p.get("auto_restart", 0)))
        self.sp_restarts.setValue(int(p.get("max_restarts", 3) or 3))
        self.sp_interval.setValue(float(p.get("restart_interval", 3.0) or 3.0))
        self.cb_protection.setChecked(bool(p.get("failure_protection", 1)))

    def accept(self) -> None:
        name = self.ed_name.text().strip()
        path = safe_path_text(self.ed_path.text().strip())
        if not name or not path:
            QMessageBox.warning(self, "填写不完整", "请填写显示名称和程序路径")
            return
        if not Path(path).exists():
            QMessageBox.warning(self, "路径无效", f"程序文件不存在：\n{path}")
            return
        idx = self.ed_interp.currentIndex()
        item_text = self.ed_interp.itemText(idx) if idx >= 0 else ""
        item_data = self.ed_interp.itemData(idx) if idx >= 0 else None
        shown = self.ed_interp.currentText().strip()
        # 选中下拉项时取该项绑定的真实路径（首项为空表示使用默认环境），手动输入时取输入文本
        interp_text = str(item_data or "") if (idx >= 0 and shown == item_text) else shown
        interp = safe_path_text(interp_text) if interp_text else ""
        if interp_text and not Path(interp).is_file():
            QMessageBox.warning(
                self, "解释器路径无效",
                f"找不到 Python 解释器：{interp_text}\n\n"
                "请从下拉框直接选择已识别的环境，或点「浏览...」选择完整的 python.exe。\n"
                "不要只填相对路径（例如 Python312\\python.exe）。",
            )
            return
        old_autostart = bool(self.program.get("auto_start", 0))
        new_autostart = self.cb_autostart.isChecked()
        if new_autostart and not old_autostart:
            reply = QMessageBox.question(
                self, "开机启动确认",
                f"确定要在 Windows 开机时自动启动「{name}」吗？\n"
                "该操作会写入当前用户的开机启动项，之后可在系统设置中取消。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                self.cb_autostart.setChecked(False)
                return
        self.data = {
            "display_name": name,
            "original_name": self.ed_original.text().strip() or Path(path).name,
            "path": path,
            "interpreter": interp,
            "arguments": self.ed_args.text().strip(),
            "working_dir": safe_path_text(self.ed_workdir.text().strip()),
            "category": self.cb_category.currentText(),
            "notes": self.ed_notes.text().strip(),
            "icon_path": safe_path_text(self.ed_icon.text().strip()),
            "in_batch_launch": int(self.cb_batch.isChecked()),
            "favorite": int(self.cb_favorite.isChecked()),
            "enabled": int(self.cb_enabled.isChecked()),
            "auto_start": int(new_autostart),
            "launch_delay": self.sp_delay.value(),
            "auto_restart": int(self.cb_autorestart.isChecked()),
            "max_restarts": self.sp_restarts.value(),
            "restart_interval": self.sp_interval.value(),
            "failure_protection": int(self.cb_protection.isChecked()),
        }
        super().accept()


class GroupDialog(QDialog):
    """新建 / 编辑启动分组及成员顺序。"""

    def __init__(self, db, group: dict | None = None, parent=None):
        super().__init__(parent)
        self.db = db
        self.group = group or {}
        self.result_data: dict = {}
        self.setWindowTitle("编辑启动分组" if group else "新建启动分组")
        self.setMinimumWidth(560)
        self._build_ui()
        self._load()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()
        self.ed_name = QLineEdit()
        self.ed_desc = QLineEdit()
        form.addRow("分组名称 *", self.ed_name)
        form.addRow("分组说明", self.ed_desc)
        root.addLayout(form)
        root.addWidget(QLabel("选择成员（上下移动可调整启动顺序，双击成员可设置启动延迟）："))
        self.list_all = QListWidget()
        self.list_all.setSelectionMode(QListWidget.MultiSelection)
        for p in self.db.list_programs():
            self.list_all.addItem(QListWidgetItem(f"{p['display_name']}  [{p['category']}]"))
            self.list_all.item(self.list_all.count() - 1).setData(Qt.UserRole, p["id"])
        root.addWidget(self.list_all)

        row = QHBoxLayout()
        btn_up = QPushButton("上移")
        btn_down = QPushButton("下移")
        btn_delay = QPushButton("设置选中成员延迟")
        btn_up.clicked.connect(lambda: self._move(-1))
        btn_down.clicked.connect(lambda: self._move(1))
        btn_delay.clicked.connect(self._set_delay)
        row.addWidget(btn_up)
        row.addWidget(btn_down)
        row.addWidget(btn_delay)
        row.addStretch()
        root.addLayout(row)

        buttons = _button_box(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _move(self, direction: int) -> None:
        row = self.list_all.currentRow()
        target = row + direction
        if row < 0 or target < 0 or target >= self.list_all.count():
            return
        item = self.list_all.takeItem(row)
        self.list_all.insertItem(target, item)
        self.list_all.setCurrentRow(target)

    def _set_delay(self) -> None:
        items = self.list_all.selectedItems()
        if not items:
            return
        from PySide6.QtWidgets import QInputDialog
        delay, ok = QInputDialog.getDouble(self, "启动延迟", "延迟秒数：", 0.0, 0.0, 3600.0, 1)
        if ok:
            for item in items:
                item.setData(Qt.UserRole + 1, delay)
                _apply_delay_text(item, delay)

    def _load(self) -> None:
        if not self.group:
            return
        self.ed_name.setText(self.group.get("name", ""))
        self.ed_desc.setText(self.group.get("description", ""))
        items_map = {}
        for gi in self.db.list_group_items(self.group["id"]):
            items_map[gi["program_id"]] = gi["launch_delay"]
        self.list_all.clearSelection()
        for i in range(self.list_all.count()):
            item = self.list_all.item(i)
            pid = item.data(Qt.UserRole)
            if pid in items_map:
                item.setSelected(True)
                delay = float(items_map[pid])
                item.setData(Qt.UserRole + 1, delay)
                _apply_delay_text(item, delay)

    def accept(self) -> None:
        name = self.ed_name.text().strip()
        if not name:
            QMessageBox.warning(self, "提示", "请填写分组名称")
            return
        items = []
        for i in range(self.list_all.count()):
            item = self.list_all.item(i)
            if item.isSelected():
                items.append((item.data(Qt.UserRole), i, float(item.data(Qt.UserRole + 1) or 0.0)))
        self.result_data = {
            "name": name,
            "description": self.ed_desc.text().strip(),
            "items": items,
        }
        super().accept()


class BatchEditDialog(QDialog):
    """批量编辑多个程序的共同属性。"""

    def __init__(self, db, count: int, parent=None):
        super().__init__(parent)
        self.data: dict = {}
        self.setWindowTitle(f"批量编辑（已选 {count} 个程序）")
        self.setMinimumWidth(400)
        root = QVBoxLayout(self)
        form = QFormLayout()
        self.cb_category = QComboBox()
        self.cb_category.addItem("（不修改）")
        for cat in db.list_categories():
            self.cb_category.addItem(cat["name"])
        self.cb_batch = QComboBox()
        self.cb_batch.addItems(["（不修改）", "加入批量启动", "移出批量启动"])
        self.cb_fav = QComboBox()
        self.cb_fav.addItems(["（不修改）", "设为收藏", "取消收藏"])
        self.cb_enabled = QComboBox()
        self.cb_enabled.addItems(["（不修改）", "启用", "停用"])
        form.addRow("分类", self.cb_category)
        form.addRow("批量启动", self.cb_batch)
        form.addRow("收藏", self.cb_fav)
        form.addRow("启用状态", self.cb_enabled)
        root.addLayout(form)
        buttons = _button_box(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def accept(self) -> None:
        if self.cb_category.currentIndex() > 0:
            self.data["category"] = self.cb_category.currentText()
        if self.cb_batch.currentIndex() == 1:
            self.data["in_batch_launch"] = 1
        elif self.cb_batch.currentIndex() == 2:
            self.data["in_batch_launch"] = 0
        if self.cb_fav.currentIndex() == 1:
            self.data["favorite"] = 1
        elif self.cb_fav.currentIndex() == 2:
            self.data["favorite"] = 0
        if self.cb_enabled.currentIndex() == 1:
            self.data["enabled"] = 1
        elif self.cb_enabled.currentIndex() == 2:
            self.data["enabled"] = 0
        super().accept()


class ExitDialog(QDialog):
    """退出管理中心时的三选对话框。"""

    def __init__(self, running_count: int, parent=None):
        super().__init__(parent)
        self.choice = "cancel"  # close_only | stop_all | cancel
        self.setWindowTitle("退出 Python Control Center")
        self.setMinimumWidth(440)
        root = QVBoxLayout(self)
        root.addWidget(QLabel(
            f"当前有 {running_count} 个子程序正在运行。\n"
            "请选择退出方式（默认不会强制终止您的程序）："
        ))
        self.btn_close_only = QPushButton("只关闭管理中心，保留子程序运行")
        self.btn_stop_all = QPushButton("关闭管理中心并停止所有子程序")
        self.btn_cancel = QPushButton("取消退出")
        self.btn_close_only.clicked.connect(lambda: self._done("close_only"))
        self.btn_stop_all.clicked.connect(lambda: self._done("stop_all"))
        self.btn_cancel.clicked.connect(lambda: self._done("cancel"))
        for btn in (self.btn_close_only, self.btn_stop_all, self.btn_cancel):
            btn.setMinimumHeight(36)
            root.addWidget(btn)

    def _done(self, choice: str) -> None:
        self.choice = choice
        self.accept()


class DependencyDialog(QDialog):
    """显示解释器依赖检查结果，不做任何自动安装/卸载。"""

    def __init__(self, title: str, lines: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(560, 380)
        root = QVBoxLayout(self)
        root.addWidget(QLabel("仅检查依赖是否存在，不会自动升级或卸载任何包："))
        txt = QTextEdit()
        txt.setReadOnly(True)
        txt.setPlainText("\n".join(lines) if lines else "未发现可检查的依赖文件")
        root.addWidget(txt)
        buttons = _button_box(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        root.addWidget(buttons)
