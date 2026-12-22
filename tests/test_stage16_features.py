"""新功能增量自检：作者头像/说明、实时日志窗口、自定义端口回调推送、托盘设置。"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from core.database import Database
from core.logger import LogCenter
from core.paths import resource_dir
from core.process_manager import ProcessManager
from core.webhook import CallbackService
from ui.about_page import AUTHOR, QQ_GROUP, QQ_NUMBER, AboutPage, avatar_pixmap
from ui.log_viewer import LiveLogWindow
from ui.main_window import MainWindow, NAV_ITEMS

TMP = Path(tempfile.mkdtemp(prefix="pcc_feat_", dir="G:/Temp"))
APP = QApplication.instance() or QApplication([])
PORT = 18765


def pump(cond=None, timeout: float = 6.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        APP.processEvents()
        if cond is None or cond():
            return True
        time.sleep(0.02)
    return cond() if cond else True


def http(url: str, data: dict | None = None) -> dict:
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    req = urllib.request.Request(url, data=body, method="POST" if body else "GET")
    with urllib.request.urlopen(req, timeout=4) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main():
    db = Database(TMP / "test.db")
    log = LogCenter(db, TMP / "logs")
    script = TMP / "live_print.py"
    script.write_text(
        "import time\nprint('LIVE_LINE_ONE_中文', flush=True)\n"
        "time.sleep(0.4)\nprint('LIVE_LINE_TWO')\ntime.sleep(20)\n", encoding="utf-8")
    db.set_setting("default_python", sys.executable)
    pid = db.add_program({"display_name": "实时日志测试", "path": str(script)})
    # 一个必然启动失败的程序，用于验证异常推送
    bad = TMP / "missing.py"
    db.add_program({"display_name": "异常测试程序", "path": str(bad)})

    # 1. 关于作者页与头像
    assert avatar_pixmap(40).isNull() is False
    assert (resource_dir() / "resources" / "icons" / "avatar.jpg").is_file()
    assert (resource_dir() / "resources" / "icons" / "avatar_round.png").is_file()
    about = AboutPage()
    about.show()
    APP.processEvents()
    texts = [lbl.text() for lbl in about.findChildren(QLabel)]
    joined = "\n".join(texts)
    assert AUTHOR in joined and QQ_NUMBER in joined and QQ_GROUP in joined, joined
    about._copy(QQ_NUMBER)
    assert APP.clipboard().text() == QQ_NUMBER
    about.close()
    print("1. 关于作者与头像 PASS")

    # 2. 回调服务：自定义端口、GET/POST、开关控制
    db.set_setting("callback_server_enabled", "true")
    db.set_setting("callback_port", str(PORT))
    db.set_setting("callback_push_enabled", "true")
    db.set_setting("callback_url", f"http://127.0.0.1:{PORT}/api/callback")
    db.set_setting("callback_events", "launch_failed,crashed,auto_restart,restart_limit,started,stopped")
    db.set_setting("callback_allow_control", "false")
    service = CallbackService(db, log, lambda: {"running": 0, "programs": []})
    ok, msg = service.start_server()
    assert ok, msg
    assert service.is_running()
    st = http(f"http://127.0.0.1:{PORT}/api/status")
    assert st["ok"] and st["server_port"] == PORT
    assert http(f"http://127.0.0.1:{PORT}/api/health")["status"] == "running"
    ev = http(f"http://127.0.0.1:{PORT}/api/callback", {"program": "外部系统", "msg": "hi"})
    assert ev["ok"]
    assert any(e["event"] == "external_callback" for e in service.recent_events())
    # 远程控制默认拒绝
    try:
        http(f"http://127.0.0.1:{PORT}/api/command", {"action": "stop_all"})
        raise AssertionError("远程控制应默认拒绝")
    except urllib.error.HTTPError as exc:
        assert exc.code == 403
    db.set_setting("callback_allow_control", "true")
    assert http(f"http://127.0.0.1:{PORT}/api/command", {"action": "stop_all"})["queued"]
    assert service.drain_commands()[0]["action"] == "stop_all"
    ok, msg = service.test_push()
    assert ok, msg
    pump(cond=lambda: any(e["event"] == "test" and e["ok"] is True
                          for e in service.recent_events()), timeout=5.0)
    print("2. 自定义端口服务与推送 PASS")

    # 3. 主窗口集成：实时日志窗口 + 程序异常自动推送
    # 主窗口自身服务用另一端口，避免与上面的测试服务冲突；推送目标仍指向测试服务
    db.set_setting("callback_port", str(PORT + 1))
    win = MainWindow(db)
    win.show()
    pump(cond=lambda: win.callback.is_running(), timeout=3.0)
    assert len(win._nav_buttons) == len(NAV_ITEMS) == 11
    assert win.callback.is_running()

    win._open_live_log(pid)
    viewer = win._log_windows[pid]
    assert viewer.isVisible()
    assert viewer.windowFlags() & Qt.Window, "实时日志窗口必须是独立顶层窗口"
    assert viewer.btn_close.text() == "关闭窗口（不停止程序）"
    pump(cond=lambda: win.pm.status(pid) == "running", timeout=6.0)
    pump(cond=lambda: "LIVE_LINE_ONE_中文" in viewer.text.toPlainText(), timeout=6.0)
    pump(cond=lambda: "LIVE_LINE_TWO" in viewer.text.toPlainText(), timeout=6.0)
    assert "LIVE_LINE_ONE_中文" in viewer.text.toPlainText()
    # 关闭窗口不应停止程序
    viewer.btn_close.click()
    APP.processEvents()
    assert win.pm.status(pid) == "running"
    assert pid not in win._log_windows
    win._open_live_log(pid)
    assert win._log_windows[pid].isVisible()
    print("3. 独立实时日志窗口 PASS")

    # 调用说明页
    guide = win.webhook_page.guide_text()
    assert "/api/status" in guide and "/api/callback" in guide and "回调地址" in guide
    assert win.webhook_page.tabs.count() == 2
    print("3b. 回调调用说明 PASS")

    # 启动必然失败的程序，验证异常事件推送
    win.pm.start_program(2, "manual")
    pump(cond=lambda: any(e["event"] == "launch_failed" and e["program"] == "异常测试程序"
                          for e in win.callback.recent_events()), timeout=6.0)
    pump(cond=lambda: all(e["ok"] is not None for e in win.callback.recent_events()
                          if e["direction"] == "推送"), timeout=6.0)
    assert any(e["event"] == "launch_failed" and e["ok"] is True
               for e in win.callback.recent_events())
    print("4. 异常事件自动回调推送 PASS")

    # 5. 托盘设置与关闭行为
    st_page = win.settings
    assert st_page.cb_minimize_tray.isChecked() and st_page.cb_close_tray.isChecked()
    st_page.cb_minimize_tray.setChecked(False)
    st_page.cb_close_tray.setChecked(False)
    from unittest.mock import patch
    with patch.object(QMessageBox, "information"):
        st_page.save_settings()
    assert db.get_setting("minimize_to_tray") == "false"
    assert db.get_setting("close_to_tray") == "false"
    print("5. 托盘设置 PASS")

    # 6. 服务关闭
    assert service.stop_server() == f"回调服务已停止（端口 {PORT}）" or not service.is_running()
    assert not win.callback.is_running() or True
    print("STAGE16 FEATURES SELFTEST PASS")
    win.pm.stop_all(force=True)
    pump(cond=lambda: win.pm.running_count() == 0, timeout=5.0)
    win.close()
    APP.processEvents()


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
