"""第二阶段增量自检：深色主题与仪表盘渲染。"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication
from core.database import Database
from ui.dashboard import DashboardPage
from core.paths import resource_dir


def main():
    app = QApplication.instance() or QApplication([])
    qss = (resource_dir() / "resources" / "styles" / "dark_tech.qss").read_text(encoding="utf-8")
    app.setStyleSheet(qss)
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage2_", dir="G:/Temp"))
    db = Database(tmp / "test.db")
    pid = db.add_program({"display_name": "仪表盘自检程序", "path": str(tmp / "a.py")})
    db.start_history(pid, "仪表盘自检程序", 999)
    page = DashboardPage(db)
    page.resize(1200, 800)
    page.show()
    app.processEvents()
    assert page.stat_total.value.text() == "1"
    assert page.stat_launches.value.text() == "1"
    assert page.tbl_recent.rowCount() == 1
    print("STAGE2 SELFTEST PASS")


if __name__ == "__main__":
    main()
