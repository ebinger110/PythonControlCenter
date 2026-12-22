"""增量自检：海量日志检索不卡死 + 各表格操作列按钮布局。"""
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication
from core.database import Database
from core.logger import LogCenter
from core.paths import safe_name
from ui.batch_page import BatchPage
from ui.log_page import LogPage
from ui.main_window import MainWindow
from ui.monitor_page import MonitorPage
from ui.program_manager import ProgramManagerPage
from ui.shortcut_page import ShortcutPage


def pump(app, predicate, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def main():
    app = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage11_", dir="G:/Temp"))
    try:
        db = Database(tmp / "test.db")
        log = LogCenter(db, tmp / "logs")
        # 构造约 40000 行日志（10 个程序 × 2 天 × 2000 行）
        for p in range(10):
            folder = log.root / safe_name(f"程序{p}")
            folder.mkdir(parents=True, exist_ok=True)
            for d in range(2):
                day = (datetime.now() - timedelta(days=d)).strftime("%Y-%m-%d")
                lines = [f"[{day} 12:00:{s % 60:02d}] [STDOUT] [INFO] "
                         f"程序{p} 第{d}天 第{s}行 日志内容\n" for s in range(2000)]
                (folder / f"{day}.log").write_text("".join(lines), encoding="utf-8")

        t0 = time.monotonic()
        rows = log.search(limit=300)
        elapsed = time.monotonic() - t0
        assert len(rows) == 300, len(rows)
        assert elapsed < 2.0, f"日志检索过慢: {elapsed:.2f}s"
        print(f"search 40000 lines -> {len(rows)} rows in {elapsed:.3f}s")

        # 日志页后台检索
        lp = LogPage(db, log)
        assert pump(app, lambda: lp.tbl_file.rowCount() > 0, timeout=5.0)
        assert lp.tbl_file.rowCount() <= 500
        assert "日志目录大小" in lp.lbl_size.text()

        # 主窗口切换到日志中心不卡死
        win = MainWindow(db)
        win.show()
        assert pump(app, lambda: win.logs.tbl_file.rowCount() > 0, timeout=5.0)
        win.navigate(5)
        app.processEvents()
        assert win.stack.currentIndex() == 5
        win.close()

        # 布局检查
        sp = ShortcutPage(db, log)
        sp.resize(1100, 700)
        sp.show()
        app.processEvents()
        assert sp.dir_list.columnWidth(1) >= 70, sp.dir_list.columnWidth(1)
        remove_btn = sp.dir_list.cellWidget(0, 1)
        assert remove_btn and remove_btn.width() >= 50
        pm = ProgramManagerPage(db, None, log)
        assert pm.table.columnWidth(0) >= 34 and pm.table.columnWidth(4) >= 80
        mp = MonitorPage(db, None)
        assert mp.table.columnWidth(8) >= 120
        bp = BatchPage(db, None, log)
        assert bp.tbl_members.columnWidth(3) >= 80
        print("STAGE11 SELFTEST PASS")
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
