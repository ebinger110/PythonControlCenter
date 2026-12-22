"""增量自检：编辑程序解释器下拉框与相对路径拦截。"""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication
from core.database import Database
from ui.dialogs import ProgramDialog


def main():
    app = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage13_", dir="G:/Temp"))
    try:
        db = Database(tmp / "test.db")
        db.upsert_environment({"name": "系统 3.8.6", "python_path": sys.executable,
                               "version": "3.8.6", "is_default": True})
        db.upsert_environment({"name": "系统 3.12.3", "python_path": sys.executable + ".fake",
                               "version": "3.12.3"})
        script = tmp / "英雄联盟.py"
        script.write_text("print('ok')\n", encoding="utf-8")
        program = {"display_name": "英雄联盟", "path": str(script), "category": "游戏"}

        print("step1: dialog", flush=True)
        dlg = ProgramDialog(db, program)
        assert dlg.ed_interp.isEditable()
        assert dlg.ed_interp.count() == 3  # 空项 + 2 个环境
        assert dlg.ed_interp.itemText(1).startswith("1. 系统 3.8.6")
        print("step2: select env", flush=True)

        # 从下拉框选择环境：保存绝对路径
        dlg.ed_interp.setCurrentIndex(1)
        dlg.accept()
        assert dlg.data and dlg.data["interpreter"] == sys.executable, dlg.data
        print("step3: relative path", flush=True)

        # 相对路径应被拒绝
        with patch("ui.dialogs.QMessageBox.warning") as warn:
            dlg2 = ProgramDialog(db, program)
            dlg2.ed_interp.setCurrentText("Python312\\python.exe")
            dlg2.accept()
            assert not dlg2.data
            assert warn.called
        print("step4: empty interpreter", flush=True)

        # 留空表示使用默认环境
        dlg3 = ProgramDialog(db, program)
        dlg3.ed_interp.setCurrentText("")
        dlg3.accept()
        assert dlg3.data and dlg3.data["interpreter"] == "", dlg3.data
        print("STAGE13 SELFTEST PASS", flush=True)
    finally:
        for current, dirs, files in os.walk(tmp, topdown=False):
            for f in files:
                try:
                    os.remove(os.path.join(current, f))
                except OSError:
                    pass
            for d in dirs:
                try:
                    os.rmdir(os.path.join(current, d))
                except OSError:
                    pass
        try:
            tmp.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    main()
