"""回调服务端到端增量自检：接口、开关、端口、令牌、异常推送、远程命令、页面交互。"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402
from core.database import Database  # noqa: E402
from core.logger import LogCenter  # noqa: E402
from core.process_manager import ProcessManager  # noqa: E402
from core.webhook import CallbackService  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.webhook_page import WebhookPage  # noqa: E402

APP = QApplication.instance() or QApplication([])
TMP = Path(tempfile.mkdtemp(prefix="pcc_cb_", dir="G:/Temp"))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(url: str, data: dict | None = None, headers: dict | None = None,
         timeout: float = 3.0) -> tuple[int, dict]:
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    hdrs = dict(headers or {})
    if body is not None:
        hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
    req = urllib.request.Request(url, data=body, headers=hdrs,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def pump(cond, timeout: float = 8.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        APP.processEvents()
        if cond():
            return True
        time.sleep(0.03)
    return False


# 接收端：模拟用户的服务器 / QQ 机器人接口
RECEIVED: list[dict] = []


class SinkHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw}
        RECEIVED.append({
            "path": self.path,
            "payload": payload,
            "headers": {k.lower(): v for k, v in self.headers.items()},
        })
        body = b'{"ok":true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


sink = ThreadingHTTPServer(("127.0.0.1", free_port()), SinkHandler)
sink.daemon_threads = True
threading.Thread(target=sink.serve_forever, daemon=True).start()
SINK_URL = f"http://127.0.0.1:{sink.server_port}/api/callback"

db = Database(str(TMP / "t.db"))
log = LogCenter(db, str(TMP / "logs"))
pm = ProcessManager(db, log)
port = free_port()
db.set_setting("callback_port", str(port))
db.set_setting("callback_url", SINK_URL)
db.set_setting("callback_token", "secret-123")
db.set_setting("callback_events", "launch_failed,crashed,auto_restart,restart_limit,started,stopped")
db.set_setting("callback_push_enabled", "true")
db.set_setting("callback_server_enabled", "true")
svc = CallbackService(db, log, lambda: {"running": 0, "programs": []})

try:
    # 1. 服务启停与基础接口
    ok, msg = svc.start_server()
    assert ok and svc.is_running(), msg
    base = f"http://127.0.0.1:{port}"
    code, data = http(base + "/api/health")
    assert code == 200 and data["ok"] is True and data["status"] == "running"
    code, data = http(base + "/api/status")
    assert code == 200 and data["server_port"] == port and "status" in data
    code, data = http(base + "/api/events")
    assert code == 200 and isinstance(data["events"], list)
    code, data = http(base + "/api/not_exist")
    assert code == 404 and data["ok"] is False
    print("1. 服务启停与 GET 接口 PASS")

    # 2. 外部回调写事件记录
    code, data = http(base + "/api/callback", {"program": "外部系统", "msg": "hello"})
    assert code == 200 and data["received"] is True
    assert any(e["direction"] == "接收" and e["event"] == "external_callback"
               for e in svc.recent_events())
    print("2. 接收外部回调 PASS")

    # 3. 远程控制默认关闭 / 开启后入队
    code, data = http(base + "/api/command", {"action": "start", "program_id": 1})
    assert code == 403 and data["ok"] is False
    db.set_setting("callback_allow_control", "true")
    code, data = http(base + "/api/command", {"action": "start", "program_id": 1})
    assert code == 200 and data["queued"] is True
    assert svc.drain_commands()[0]["program_id"] == 1
    assert svc.drain_commands() == []
    code, _ = http(base + "/api/command", {"action": "unknown"})
    assert code == 400
    print("3. 远程控制开关与入队 PASS")

    # 4. 异常推送：事件过滤、字段、令牌头
    before = len(RECEIVED)
    svc.push_event("crashed", 3, "一站到底", "程序报错退出，退出码=1", {"exit_code": 1})
    assert pump(lambda: len(RECEIVED) > before, 6.0)
    rec = RECEIVED[-1]
    assert rec["path"] == "/api/callback"
    assert rec["headers"].get("x-token") == "secret-123"
    assert rec["headers"].get("authorization") == "Bearer secret-123"
    p = rec["payload"]
    assert p["app"] == "PythonControlCenter" and p["event"] == "crashed"
    assert p["program_id"] == 3 and p["program"] == "一站到底"
    assert p["exit_code"] == 1 and "time" in p and "version" in p
    db.set_setting("callback_events", "crashed")
    before = len(RECEIVED)
    svc.push_event("crashed", 3, "同一程序", "第一次")
    svc.push_event("crashed", 3, "同一程序", "第二次")
    assert pump(lambda: len(RECEIVED) >= before + 2, 6.0)
    assert pump(lambda: sum(1 for e in svc.recent_events()
                            if e.get("direction") == "推送" and e.get("event") == "crashed"
                            and e.get("program") == "同一程序" and e.get("ok") is True) == 2, 6.0)
    before = len(RECEIVED)
    svc.push_event("started", 3, "一站到底", "PID=1")
    time.sleep(0.4)
    assert len(RECEIVED) == before, "未勾选的事件不应推送"
    db.set_setting("callback_push_enabled", "false")
    svc.push_event("crashed", 3, "一站到底", "不应推送")
    time.sleep(0.4)
    assert len(RECEIVED) == before, "关闭自动推送后不应推送"
    db.set_setting("callback_push_enabled", "true")
    print("4. 推送 JSON、令牌头、事件开关 PASS")

    # 5. 非法地址与测试推送
    db.set_setting("callback_url", "ftp://bad")
    ok, msg = svc.test_push()
    assert not ok and "http" in msg
    svc.push_event("crashed", 3, "bad", "非法地址")
    assert any(e["ok"] is False for e in svc.recent_events())
    db.set_setting("callback_url", SINK_URL)
    before = len(RECEIVED)
    ok, msg = svc.test_push()
    assert ok and len(RECEIVED) > before and RECEIVED[-1]["payload"]["event"] == "test"
    print("5. 非法地址拦截与测试推送 PASS")

    # 6. 端口冲突与关闭服务
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    busy_port = blocker.getsockname()[1]
    db.set_setting("callback_port", str(busy_port))
    ok, msg = svc.start_server()  # 已在运行，应提示无需重复启动
    assert ok
    svc.stop_server()
    assert not svc.is_running()
    ok, msg = svc.start_server()
    assert not ok and "无法启动" in msg, msg
    db.set_setting("callback_port", str(port))
    ok, msg = svc.start_server()
    assert ok
    blocker.close()
    print("6. 端口冲突与关闭服务 PASS")

    # 7. 页面交互：保存设置 / 说明动态端口 / 启停
    from unittest.mock import patch
    with patch("ui.webhook_page.QMessageBox.information"), \
            patch("ui.webhook_page.QMessageBox.warning"):
        page = WebhookPage(db, log, svc)
        page.sp_port.setValue(port + 1)
        page.ed_url.setText(SINK_URL)
        page.save_settings()
    assert svc.port() == port + 1 and svc.is_running()
    assert f"127.0.0.1:{port + 1}" in page.txt_guide.toPlainText()
    page.sp_port.setValue(port + 99)  # 未保存的端口不应覆盖状态栏显示
    page._on_status_changed(True, "")
    assert f"127.0.0.1:{port + 1}" in page.lbl_status.text()
    assert f"127.0.0.1:{port + 1}" in page.txt_guide.toPlainText()
    page.btn_toggle.click()
    assert not svc.is_running()
    page.btn_toggle.click()
    assert svc.is_running()
    print("7. 页面保存与启停 PASS")

    # 8. 主窗口集成：真实崩溃脚本触发 crashed 推送
    win = MainWindow(db)
    win.callback.stop_server()
    win.callback = svc
    win.webhook_page.service = svc
    svc.status_provider = win._status_snapshot
    win.show()
    APP.processEvents()
    bad = TMP / "crash_demo.py"
    bad.write_text("import sys\nprint('boom')\nsys.exit(1)\n", encoding="utf-8")
    pid = db.add_program({"display_name": "崩溃测试程序", "path": str(bad),
                          "interpreter": sys.executable})
    before = len(RECEIVED)
    assert win.pm.start_program(pid, "test")
    assert pump(lambda: win.pm.status(pid) in ("crashed", "stopped", "launch_failed"), 8.0)
    assert pump(lambda: len(RECEIVED) > before, 8.0)
    assert any(r["payload"].get("event") == "crashed" and r["payload"].get("program_id") == pid
               and r["payload"].get("exit_code") == 1 for r in RECEIVED[before:]), \
        [r["payload"] for r in RECEIVED[before:]]
    print("8. 真实程序崩溃自动推送 PASS")

    # 9. 远程命令真实启停（第 7 步已改端口，按当前端口访问）
    base = f"http://127.0.0.1:{svc.port()}"
    good = TMP / "long_demo.py"
    good.write_text("import time\nwhile True: time.sleep(0.2)\n", encoding="utf-8")
    pid2 = db.add_program({"display_name": "长跑测试程序", "path": str(good),
                           "interpreter": sys.executable})
    code, data = http(base + "/api/command", {"action": "start", "program_id": pid2})
    assert code == 200
    assert pump(lambda: win.pm.status(pid2) == "running", 8.0)
    code, data = http(base + "/api/command", {"action": "stop", "program_id": pid2})
    assert code == 200
    assert pump(lambda: win.pm.status(pid2) == "stopped", 8.0)
    code, data = http(base + "/api/status")
    assert any(x["id"] == pid2 for x in data["status"]["programs"])
    print("9. 远程命令真实启停 PASS")

    print("STAGE18 CALLBACK SELFTEST PASS")
finally:
    try:
        svc.stop_server()
    except Exception:
        pass
    try:
        sink.shutdown()
        sink.server_close()
    except Exception:
        pass
    try:
        win._closing = True
        win.close()
        APP.processEvents()
    except Exception:
        pass
    pm.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)
