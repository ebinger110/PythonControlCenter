"""增量自检：后台线程容器信号传递 + 监控页操作列布局。"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication
from core.database import Database
from core.logger import LogCenter
from ui.environment_page import EnvScanWorker, EnvironmentPage
from ui.monitor_page import MonitorPage
from ui.shortcut_page import ScanWorker


def pump(app, predicate, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.03)
    return predicate()


def main():
    app = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage10_", dir="G:/Temp"))
    try:
        db = Database(tmp / "test.db")
        log = LogCenter(db, tmp / "logs")
        (tmp / "demo.py").write_text("print('x')\n", encoding="utf-8")

        got_list, got_dict = [], []
        w1 = ScanWorker([str(tmp)], True, False, db)
        w1.finished_scan.connect(lambda recs: got_list.append(recs))
        w1.start()
        assert pump(app, lambda: bool(got_list)), "ScanWorker 列表信号未送达"
        assert isinstance(got_list[0], list) and len(got_list[0]) == 1, got_list

        from core.environment_manager import EnvironmentManager
        w2 = EnvScanWorker(EnvironmentManager(db), [])
        w2.done.connect(lambda res: got_dict.append(res))
        w2.start()
        assert pump(app, lambda: bool(got_dict)), "EnvScanWorker 字典信号未送达"
        assert isinstance(got_dict[0], dict) and "total" in got_dict[0], got_dict

        # 监控页操作列宽度与按钮尺寸
        pid = db.add_program({"display_name": "布局检查", "path": str(tmp / "demo.py")})
        from core.process_manager import ProcessManager
        pm = ProcessManager(db, log)
        page = MonitorPage(db, pm)
        page.resize(1100, 600)
        page.show()
        app.processEvents()
        assert page.table.columnWidth(8) >= 120
        assert page.table.rowHeight(0) >= 30
        pm.shutdown()
        print("STAGE10 SELFTEST PASS")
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
