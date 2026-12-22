"""增量自检：单个 .py 运行日志实时输出 + 日志表格填充性能。"""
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
from core.process_manager import ProcessManager
from ui.log_page import LogPage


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
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage14_", dir="G:/Temp"))
    pm = None
    try:
        db = Database(tmp / "test.db")
        log = LogCenter(db, tmp / "logs")
        script = tmp / "unbuffered.py"
        # 故意不 flush，长跑不退出，验证日志能否实时出来
        script.write_text(
            "import time\nprint('实时日志测试 无flush')\ntime.sleep(20)\n",
            encoding="utf-8",
        )
        pid = db.add_program({"display_name": "实时日志测试", "path": str(script),
                              "interpreter": sys.executable})
        pm = ProcessManager(db, log)
        assert pm.start_program(pid)
        assert pm.entry(pid).process.processEnvironment().value("PYTHONUNBUFFERED") == "1"
        ok = pump(app, lambda: any("实时日志测试 无flush" in r["message"]
                                   for r in log.search(category="STDOUT")))
        assert ok, "单个 .py 运行期间标准输出未实时写入日志"
        assert pm.status(pid) == "running", "日志不应等到程序退出才出现"

        # 日志表格填充性能（200 行 + 固定列宽）
        lp = LogPage(db, log)
        assert lp.tbl_file.columnWidth(0) == 155
        assert pump(app, lambda: lp.tbl_file.rowCount() > 0)
        t0 = time.monotonic()
        lp._on_worker_done(("search", (
            [{"time": "2026-12-23 04:00:00", "program": "测试", "category": "STDOUT",
              "level": "INFO", "message": "x" * 500} for _ in range(200)],
            [], 1024,
        )))
        elapsed = time.monotonic() - t0
        assert lp.tbl_file.rowCount() == 200
        assert elapsed < 1.0, f"日志表格填充过慢: {elapsed:.2f}s"
        print(f"STAGE14 SELFTEST PASS (fill 200 rows: {elapsed:.3f}s)")
    finally:
        if pm is not None:
            pm.stop_all(force=True)
            pump(app, lambda: pm.running_count() == 0, timeout=4.0)
            pm.shutdown()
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
