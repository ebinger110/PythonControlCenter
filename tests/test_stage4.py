"""第四阶段增量自检：QProcess 独立启停、批量启动、日志输出、不误杀、UI 渲染。"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import psutil
from PySide6.QtWidgets import QApplication
from core.database import Database
from core.logger import LogCenter
from core.process_manager import ProcessManager
from ui.program_manager import ProgramManagerPage
from ui.monitor_page import MonitorPage
from ui.batch_page import BatchPage


def pump(app, predicate, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.03)
    app.processEvents()
    return predicate()


def main():
    app = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage4_", dir="G:/Temp"))
    pm = None
    try:
        db = Database(tmp / "test.db")
        log = LogCenter(db, tmp / "logs")
        pm = ProcessManager(db, log)

        script_a = tmp / "程序A.py"
        script_b = tmp / "程序B.py"
        script_a.write_text(
            "import sys, time\nprint('hello 中文输出', flush=True)\n"
            "print('err line', file=sys.stderr, flush=True)\ntime.sleep(30)\n",
            encoding="utf-8",
        )
        script_b.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
        missing = tmp / "不存在.py"

        a_id = db.add_program({"display_name": "程序A", "path": str(script_a),
                               "interpreter": sys.executable})
        b_id = db.add_program({"display_name": "程序B", "path": str(script_b),
                               "interpreter": sys.executable, "auto_restart": 1,
                               "max_restarts": 3})
        bad_id = db.add_program({"display_name": "坏程序", "path": str(missing),
                                 "interpreter": sys.executable})

        assert pm.start_program(a_id)
        assert pump(app, lambda: pm.status(a_id) == "running"), pm.status(a_id)
        assert pm.running_count() == 1
        a_pid = pm.entry(a_id).pid
        assert a_pid and psutil.pid_exists(a_pid)
        assert pm.runtime_seconds(a_id) >= 0
        assert pump(app, lambda: any("hello 中文输出" in r["message"]
                                     for r in log.search(category="STDOUT"))), "未捕获标准输出"
        assert any("err line" in r["message"] for r in log.search(category="STDERR"))

        assert pm.start_program(b_id)
        assert pump(app, lambda: pm.status(b_id) == "running")
        b_pid = pm.entry(b_id).pid
        assert pm.running_count() == 2

        # 单独停止 A，B 必须仍存活
        assert pm.stop_program(a_id)
        assert pump(app, lambda: pm.status(a_id) == "stopped"), pm.status(a_id)
        assert pm.status(b_id) == "running"
        assert psutil.pid_exists(b_pid)

        # 批量启动：失败项不影响后续成功项
        pm.stop_program(b_id)
        assert pump(app, lambda: pm.status(b_id) == "stopped")
        pm.batch_start([bad_id, b_id])
        ok = pump(app, lambda: pm.status(b_id) == "running" and pm.status(bad_id) == "launch_failed")
        assert ok, f"状态异常: A={pm.status(a_id)} B={pm.status(b_id)} BAD={pm.status(bad_id)} reason={pm.entry(bad_id).failure_reason if pm.entry(bad_id) else None}"
        assert pm.status(bad_id) == "launch_failed"
        assert pm.entry(bad_id).failure_reason

        # 用户主动停止后不自动重启
        assert pm.stop_program(b_id)
        assert pump(app, lambda: pm.status(b_id) == "stopped")
        time.sleep(1.2)
        app.processEvents()
        assert pm.status(b_id) == "stopped"
        assert pm.running_count() == 0

        # UI 页面渲染
        p1 = ProgramManagerPage(db, pm, log)
        p2 = ProgramManagerPage(db, pm, log, category_mode=True)
        p3 = MonitorPage(db, pm)
        p4 = BatchPage(db, pm, log)
        p3.set_metrics({b_pid: {"cpu": 1.2, "memory": 1024 * 1024, "threads": 2, "status": "running"}})
        p4.on_batch_progress(2, 2, 1, 1)
        for w in (p1, p2, p3, p4):
            w.resize(1100, 700)
            w.show()
        app.processEvents()
        assert p1.table.rowCount() == 3
        assert p3.table.rowCount() == 3
        assert p4.list_groups.count() == 0
        pm.shutdown()
        print("STAGE4 SELFTEST PASS")
    finally:
        if pm is not None:
            try:
                pm.stop_all(force=True)
                pump(app, lambda: pm.running_count() == 0, timeout=4.0)
                pm.shutdown()
            except Exception:
                pass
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
