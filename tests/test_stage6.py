"""第六阶段增量自检：主窗口集成、9个导航页切换、全局搜索、设置页与退出流程。"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication
from core.database import Database
from ui.main_window import MainWindow, NAV_ITEMS


def main():
    app = QApplication.instance() or QApplication([])
    from core.paths import resource_dir
    qss = (resource_dir() / "resources" / "styles" / "dark_tech.qss").read_text(encoding="utf-8")
    app.setStyleSheet(qss)
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage6_", dir="G:/Temp"))
    try:
        db = Database(tmp / "test.db")
        db.add_program({"display_name": "自检机器人", "path": str(tmp / "bot.py"),
                        "category": "机器人", "favorite": 1, "in_batch_launch": 1})
        win = MainWindow(db)
        win.resize(1400, 900)
        win.show()
        app.processEvents()
        assert len(win._nav_buttons) == len(NAV_ITEMS)
        assert win.stack.count() == len(NAV_ITEMS)
        for idx in range(9):
            win.navigate(idx)
            app.processEvents()
            assert win.stack.currentIndex() == idx
            assert win._nav_buttons[idx].isChecked()
        assert win.programs.table.rowCount() == 1
        win.ed_global_search.setText("自检")
        win._global_search()
        assert win.stack.currentIndex() == 1
        assert win.programs.table.rowCount() == 1
        win.ed_global_search.setText("不存在的程序")
        win._global_search()
        assert win.programs.table.rowCount() == 0
        win.refresh_all()
        win._periodic_refresh()
        assert win.pm.running_count() == 0
        win.close()
        app.processEvents()
        print("STAGE6 SELFTEST PASS", "nav items:", [x[0] for x in NAV_ITEMS])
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
