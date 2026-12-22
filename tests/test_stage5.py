"""第五阶段增量自检：日志中心 UI、Python 环境识别/校验/依赖检查。"""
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
from core.environment_manager import EnvironmentManager
from ui.log_page import LogPage
from ui.environment_page import EnvironmentPage


def main():
    app = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage5_", dir="G:/Temp"))
    try:
        db = Database(tmp / "test.db")
        log = LogCenter(db, tmp / "logs")
        em = EnvironmentManager(db)

        info = em.validate(sys.executable)
        assert info["valid"] and info["version"], info
        assert em.detect_env_type(sys.executable) in ("system", "venv")
        assert em.display_name(sys.executable, em.detect_env_type(sys.executable))

        # 构造虚拟环境目录结构（不执行其中的假 python.exe）
        venv = tmp / "myvenv"
        (venv / "Scripts").mkdir(parents=True)
        (venv / "pyvenv.cfg").write_text("home = C:\\Python\n", encoding="utf-8")
        fake_py = venv / "Scripts" / "python.exe"
        fake_py.write_bytes(b"")
        assert em.detect_env_type(fake_py) == "venv"
        assert str(fake_py) in em.discover_venvs([tmp])
        assert not em.validate(fake_py)["valid"]

        # 添加到环境库
        rec = em.add_environment(sys.executable, is_default=True)
        assert rec["valid"] and rec["version"]
        assert db.list_environments()[0]["is_default"] == 1
        assert em.recheck(db.list_environments()[0]["id"])["valid"]

        # 依赖检查（只读，不安装）
        script_dir = tmp / "app"
        script_dir.mkdir()
        (script_dir / "requirements.txt").write_text(
            "psutil>=5.9.0\nnonexistent_pcc_package_xyz==1.0\n", encoding="utf-8")
        deps = em.check_dependencies(sys.executable, str(script_dir / "main.py"))
        assert len(deps) == 2, deps
        by_name = {d["name"]: d for d in deps}
        assert by_name["psutil"]["installed"] is True
        assert by_name["nonexistent_pcc_package_xyz"]["installed"] is False

        # 日志与 UI
        log.start("自检程序", 1, 123)
        log.stdout("自检程序", "输出一行\n", 1)
        lp = LogPage(db, log)
        deadline = time.time() + 5
        while time.time() < deadline and lp.tbl_file.rowCount() < 1:
            app.processEvents()
            time.sleep(0.02)
        assert lp.tbl_file.rowCount() >= 1
        assert lp.tbl_db.rowCount() >= 1
        ep = EnvironmentPage(db, log)
        ep.refresh()
        assert ep.table.rowCount() >= 1
        for w in (lp, ep):
            w.resize(1100, 700)
            w.show()
        app.processEvents()
        print("STAGE5 SELFTEST PASS")
        print("deps:", deps)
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
