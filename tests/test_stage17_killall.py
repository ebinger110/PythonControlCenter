"""增量自检：一键结束所有 Python 进程（释放端口占用）与自我保护。"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication, QMessageBox
from core.database import Database
from core.logger import LogCenter
from core.process_manager import ProcessManager
from ui.main_window import MainWindow

TMP = Path(tempfile.mkdtemp(prefix="pcc_killall_", dir="G:/Temp"))
APP = QApplication.instance() or QApplication([])


def pump(cond=None, timeout: float = 6.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        APP.processEvents()
        if cond is None or cond():
            return True
        time.sleep(0.02)
    return cond() if cond else True


def alive(pid: int) -> bool:
    import psutil
    try:
        p = psutil.Process(pid)
        return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def main():
    import psutil
    db = Database(TMP / "test.db")
    log = LogCenter(db, TMP / "logs")
    db.set_setting("default_python", sys.executable)
    script = TMP / "managed.py"
    script.write_text("import time\nprint('managed started', flush=True)\ntime.sleep(60)\n", encoding="utf-8")
    pid = db.add_program({"display_name": "托管测试", "path": str(script), "auto_restart": 1,
                          "max_restarts": 3, "restart_interval": 0.5})

    pm = ProcessManager(db, log)
    pm.start_program(pid, "manual")
    pump(cond=lambda: pm.status(pid) == "running", timeout=6.0)
    managed_pid = pm.pid(pid)
    assert managed_pid and alive(managed_pid)

    # 未登记的独立 Python 进程（模拟占端口的遗留脚本）
    rogue = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    assert alive(rogue.pid)

    listed = pm.list_python_processes()
    listed_pids = {c["pid"] for c in listed}
    assert rogue.pid in listed_pids, listed_pids
    assert managed_pid in listed_pids, listed_pids
    assert next(c for c in listed if c["pid"] == os.getpid())["protected"], "当前管理中心进程必须标记为受保护"
    assert all(not c["protected"] for c in listed if c["pid"] in (rogue.pid, managed_pid))

    result = pm.kill_all_python_processes()
    assert result["managed"] >= 1 and result["other"] >= 1, result
    assert not alive(rogue.pid), "未登记 Python 进程应被结束"
    assert not alive(managed_pid), "托管子程序应被结束"
    pump(cond=lambda: pm.status(pid) == "stopped", timeout=4.0)
    assert pm.status(pid) == "stopped", "用户主动结束不应触发自动重启"
    assert alive(os.getpid()), "管理中心自身不能被结束"
    print("1. 结束所有 Python 进程与自我保护 PASS")

    # GUI 按钮 + 二次确认流程
    win = MainWindow(db)
    win.show()
    APP.processEvents()
    rogue2 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    assert alive(rogue2.pid)
    with patch.object(QMessageBox, "warning", return_value=QMessageBox.Yes), \
         patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
         patch.object(QMessageBox, "information", return_value=QMessageBox.Ok):
        win.dashboard.btn_kill_python.click()
        APP.processEvents()
    assert not alive(rogue2.pid), "点击仪表盘按钮后应结束遗留 Python 进程"
    assert alive(os.getpid())
    print("2. 仪表盘按钮与二次确认 PASS")

    # 取消时不应结束任何进程
    rogue3 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    assert alive(rogue3.pid)
    with patch.object(QMessageBox, "warning", return_value=QMessageBox.No):
        win.monitor_page.kill_all_python_requested.emit()
        APP.processEvents()
    assert alive(rogue3.pid), "点取消时不能结束任何进程"
    rogue3.terminate()
    print("3. 取消操作 PASS")

    print("STAGE17 KILL-ALL SELFTEST PASS")
    win.close()
    APP.processEvents()


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
