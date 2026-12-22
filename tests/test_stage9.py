"""增量自检：Monitor 后台线程是否真正采集到运行中 PID 的 CPU/内存。"""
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
from core.monitor import Monitor
from core.process_manager import ProcessManager
from ui.monitor_page import MonitorPage


def pump(app, predicate, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.03)
    return predicate()


def main():
    app = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage9_", dir="G:/Temp"))
    pm = None
    mon = None
    try:
        db = Database(tmp / "test.db")
        log = LogCenter(db, tmp / "logs")
        script = tmp / "busy.py"
        script.write_text(
            "import time\nx=0\n"
            "while True:\n    x += 1\n    time.sleep(0.01)\n",
            encoding="utf-8",
        )
        pid = db.add_program({"display_name": "监控自检", "path": str(script),
                              "interpreter": sys.executable})
        pm = ProcessManager(db, log)
        mon = Monitor(pm, 600)
        received = []
        mon.metrics_ready.connect(lambda m: received.append(m))
        page = MonitorPage(db, pm)
        mon.metrics_ready.connect(page.set_metrics)
        mon.start()
        assert pm.start_program(pid)
        assert pump(app, lambda: pm.status(pid) == "running")
        app_pid = pm.entry(pid).pid
        ok = pump(app, lambda: any(app_pid in m and m[app_pid]["memory"] > 0 for m in received),
                  timeout=8.0)
        print("active_pids:", pm.active_pids())
        print("received samples:", len(received), "last:", received[-1] if received else None)
        assert ok, "Monitor 未采集到运行中进程的 CPU/内存"
        assert page._metrics.get(app_pid, {}).get("memory", 0) > 0
        print("STAGE9 SELFTEST PASS")
    finally:
        if mon is not None:
            mon.stop()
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
