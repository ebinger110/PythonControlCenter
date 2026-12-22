"""增量自检：子进程注入 UTF-8 输出编码，解决 Windows GBK 下 print(emoji) 崩溃。"""
import os
import subprocess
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
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage12_", dir="G:/Temp"))
    pm = None
    try:
        db = Database(tmp / "test.db")
        log = LogCenter(db, tmp / "logs")
        script = tmp / "emoji.py"
        script.write_text(
            "print('\\U0001f389 西游之旅服务器启动中...')\n"
            "print('\\U0001f354 美团外卖跑单游戏 启动成功')\n"
            "print('\\U0001f3af 一站到底API')\n",
            encoding="utf-8",
        )

        # 先验证模拟服务器 GBK 环境确实会崩
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "gbk"
        bad = subprocess.run([sys.executable, str(script)], env=env,
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert bad.returncode != 0 and "UnicodeEncodeError" in bad.stderr, bad.stderr

        # 经管理中心启动应注入 UTF-8 并成功
        pid = db.add_program({"display_name": " emoji测试", "path": str(script),
                              "interpreter": sys.executable})
        pm = ProcessManager(db, log)
        assert pm.start_program(pid)
        assert pm.entry(pid).process.processEnvironment().value("PYTHONIOENCODING") == "utf-8"
        assert pump(app, lambda: pm.status(pid) in ("stopped", "crashed")), pm.status(pid)
        assert pm.status(pid) == "stopped", pm.status(pid)
        assert pm.entry(pid).exit_code == 0
        stdout = "\n".join(r["message"] for r in log.search(category="STDOUT"))
        assert "\U0001f389" in stdout and "\U0001f354" in stdout and "\U0001f3af" in stdout, stdout

        # 报错退出文案应直白
        bad_script = tmp / "bad.py"
        bad_script.write_text("raise RuntimeError('boom')\n", encoding="utf-8")
        bid = db.add_program({"display_name": "报错测试", "path": str(bad_script),
                              "interpreter": sys.executable})
        assert pm.start_program(bid)
        assert pump(app, lambda: pm.status(bid) == "crashed")
        exc = "\n".join(r["message"] for r in log.search(category="EXCEPTION"))
        assert "程序报错退出，退出码=1" in exc and "ExitStatus.NormalExit" not in exc, exc
        pm.shutdown()
        print("STAGE12 SELFTEST PASS")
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
