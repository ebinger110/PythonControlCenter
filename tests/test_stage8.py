"""增量自检：打包模式下解释器留空时不得把 EXE 自身当解释器，并给出明确提示。"""
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication
import core.paths as paths
from core.database import Database
from core.logger import LogCenter
from core.process_manager import ProcessManager


def pump(app, predicate, timeout=6.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.03)
    return predicate()


def main():
    app = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage8_", dir="G:/Temp"))
    pm = None
    try:
        db = Database(tmp / "test.db")
        log = LogCenter(db, tmp / "logs")
        script = tmp / "hello.py"
        script.write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
        pid = db.add_program({"display_name": "解释器留空测试", "path": str(script),
                              "interpreter": ""})

        # 模拟打包环境且 PATH 中找不到 python.exe
        with patch.object(paths, "is_frozen", return_value=True), \
             patch("shutil.which", return_value=None):
            assert paths.fallback_python() == ""
            pm = ProcessManager(db, log)
            assert pm._default_python() == ""
            exe, args, _ = pm.build_command(db.get_program(pid))
            assert exe != "PythonControlCenter.exe", exe
            assert not pm.start_program(pid)
            assert pm.status(pid) == "launch_failed"
            assert "未设置有效的 Python 解释器" in pm.entry(pid).failure_reason
            assert any("未设置有效的 Python 解释器" in r["message"]
                       for r in log.search(category="EXCEPTION"))

        # 设置默认环境后应能正常启动
        db.set_setting("default_python", sys.executable)
        pm2 = ProcessManager(db, log)
        assert pm2.start_program(pid)
        assert pump(app, lambda: pm2.status(pid) == "running"), pm2.status(pid)
        pm2.stop_program(pid)
        assert pump(app, lambda: pm2.status(pid) == "stopped")
        pm2.shutdown()
        print("STAGE8 SELFTEST PASS")
    finally:
        if pm is not None:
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
