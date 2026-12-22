"""UI 适配增量自检：控件高度、下拉可读性、必填标识、表格列宽、窗口最小/最大化。"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QLabel, QLineEdit, QSpinBox,
)
from core.database import Database  # noqa: E402
from core.environment_manager import EnvironmentManager  # noqa: E402
from core.logger import LogCenter  # noqa: E402
from core.paths import load_stylesheet, resource_dir  # noqa: E402
from core.process_manager import ProcessManager  # noqa: E402
from ui.dialogs import ProgramDialog  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.program_manager import ProgramManagerPage  # noqa: E402
from ui.settings_page import SettingsPage  # noqa: E402

APP = QApplication.instance() or QApplication([])
sheet = load_stylesheet()
assert sheet and "{RES_ICONS}" not in sheet, "样式资源占位符未替换"
icons = resource_dir() / "resources" / "icons"
assert (icons / "combo_down.png").is_file() and (icons / "combo_up.png").is_file()
APP.setStyleSheet(sheet)
TMP = Path(tempfile.mkdtemp(prefix="pcc_uifit_", dir="G:/Temp"))
db = Database(str(TMP / "t.db"))
log = LogCenter(db, str(TMP / "logs"))
pm = ProcessManager(db, log)

try:
    EnvironmentManager(db).add_environment(sys.executable)
    db.add_program({"display_name": "远程扫码",
                    "path": r"C:\Users\Administrator\Desktop\api\远程扫码.py",
                    "interpreter": sys.executable})

    # 1. 系统设置：最小窗口下控件不被压扁
    sp = SettingsPage(db, log)
    sp.resize(1100, 700)
    sp.show()
    APP.processEvents()
    inputs = []
    for cls in (QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox):
        inputs.extend(sp.findChildren(cls))
    assert inputs
    small = [(type(w).__name__, w.height()) for w in inputs if w.height() < 30]
    assert not small, f"设置页控件被压扁：{small}"
    checks = sp.findChildren(QCheckBox)
    assert checks and all(c.height() >= 26 for c in checks)
    assert sp.cb_default_python.count() >= 2
    assert sp.cb_default_python.itemData(1, Qt.ToolTipRole)
    assert sp.cb_default_python.itemText(1).startswith("1. ")
    print("1. 设置页最小窗口控件高度与下拉说明 PASS")
    sp.close()

    # 2. 新增程序弹窗：必填标识、可选提示、解释器下拉项清晰
    dlg = ProgramDialog(db)
    dlg.resize(680, 640)
    dlg.show()
    APP.processEvents()
    assert dlg.ed_interp.count() >= 2
    assert dlg.ed_interp.itemText(1).startswith("1. ")
    assert dlg.ed_interp.itemData(1, Qt.ToolTipRole)
    assert dlg.ed_interp.isEditable()
    assert dlg.ed_interp.height() >= 30
    dlg_inputs = []
    for cls in (QLineEdit, QComboBox, QDoubleSpinBox):
        dlg_inputs.extend(dlg.findChildren(cls))
    assert all(w.height() >= 30 for w in dlg_inputs)
    assert all(c.height() >= 26 for c in dlg.findChildren(QCheckBox))
    labels = [w.text() for w in dlg.findChildren(QLabel)]
    assert any("必填" in t for t in labels), "缺少必填说明"
    assert any("*" in t for t in labels if "显示名称" in t)
    assert any("*" in t for t in labels if "程序路径" in t)
    assert dlg.ed_name.placeholderText() and dlg.ed_args.placeholderText()
    print("2. 新增程序必填/可选标识与解释器下拉 PASS")
    dlg.close()

    # 3. 程序列表：路径列足够宽、解释器显示短名、勾选框明确
    pg = ProgramManagerPage(db, pm, log)
    pg.resize(1100, 700)
    pg.show()
    APP.processEvents()
    assert pg.table.columnWidth(5) >= 180, pg.table.columnWidth(5)
    assert pg.table.item(0, 6).text() != sys.executable, "解释器列应显示可读短名"
    assert pg.table.item(0, 5).toolTip().endswith("远程扫码.py")
    cb = pg.table.cellWidget(0, 0)
    assert isinstance(cb, QCheckBox) and cb.height() >= 26
    print("3. 程序列表列宽与解释器短名 PASS")
    pg.close()

    # 4. 主窗口最小/最大化稳定性
    win = MainWindow(db)
    win.setMinimumSize(1100, 700)
    win.resize(1100, 700)
    win.show()
    APP.processEvents()
    for idx in range(len(win._nav_buttons)):
        win.navigate(idx)
        APP.processEvents()
    win.resize(1920, 1080)
    APP.processEvents()
    win.navigate(1)
    APP.processEvents()
    assert win.stack.currentWidget() is win.programs
    win._closing = True
    win.close()
    APP.processEvents()
    print("4. 主窗口最小/最大化与全页面切换 PASS")

    print("STAGE20 UI FIT SELFTEST PASS")
finally:
    try:
        pm.shutdown()
    except Exception:
        pass
    shutil.rmtree(TMP, ignore_errors=True)
