"""/api/status 运行中进程指标与本体屏蔽增量自检。"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402
from core.database import Database  # noqa: E402
from core.logger import LogCenter  # noqa: E402
from core.monitor import Monitor  # noqa: E402
from core.process_manager import ProcessManager  # noqa: E402
from core.webhook import CallbackService  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

APP = QApplication.instance() or QApplication([])
TMP = Path(tempfile.mkdtemp(prefix="pcc_status_", dir="G:/Temp"))
db = Database(str(TMP / "t.db"))
log = LogCenter(db, str(TMP / "logs"))
pm = ProcessManager(db, log)
win = None
svc = None

try:
    script = TMP / "long.py"
    script.write_text("import time\nwhile True: time.sleep(0.2)\n", encoding="utf-8")
    pid = db.add_program({"display_name": "长跑程序", "path": str(script),
                          "interpreter": sys.executable})

    win = MainWindow(db)
    win.show()
    APP.processEvents()
    assert win.pm.start_program(pid, "test")
    end = time.time() + 8.0
    while time.time() < end:
        APP.processEvents()
        if win.pm.status(pid) == "running":
            break
        time.sleep(0.03)
    assert win.pm.status(pid) == "running"
    os_pid = win.pm.entry(pid).pid

    # 1. 复现场景：运行中进程存在时，_status_snapshot 不再把 float 当 dict 用
    win.monitor._tick()
    end = time.time() + 8.0
    while time.time() < end:
        APP.processEvents()
        if os_pid in win.monitor.metrics():
            break
        time.sleep(0.03)
    assert os_pid in win.monitor.metrics(), "采集线程未产出指标"
    snap = win._status_snapshot()
    row = next(r for r in snap["programs"] if r["id"] == pid)
    assert row["status"] == "running" and row["pid"] == os_pid
    assert isinstance(row["cpu"], (int, float)), row
    assert isinstance(row["memory"], int) and row["memory"] > 0, row
    print("1. _status_snapshot 运行中 CPU/内存 PASS:", row)

    # 2. 真实 GET /api/status 返回 ok=True（机器人读取路径）
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    db.set_setting("callback_port", str(port))
    db.set_setting("callback_server_enabled", "false")
    db.set_setting("callback_url", f"http://127.0.0.1:{port}/api/callback")
    svc = CallbackService(db, log, win._status_snapshot)
    ok, msg = svc.start_server()
    assert ok, msg
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=3) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    assert data["ok"] is True, data
    api_row = next(r for r in data["status"]["programs"] if r["id"] == pid)
    assert api_row["cpu"] is not None and api_row["memory"] > 0, api_row
    print("2. GET /api/status 运行中 PASS")

    # 3. 跨线程并发读取不报错
    errors = []

    def reader():
        try:
            for _ in range(30):
                win._status_snapshot()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=reader) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert not errors, errors
    print("3. 并发读取指标 PASS")

    # 4. 本体屏蔽：本体程序不进 /api/status、不触发推送、本体回环回调不记事件
    self_pid = db.add_program({
        "display_name": "PythonControlCenter 本体",
        "path": str(ROOT / "main.py"),
        "interpreter": sys.executable,
    })
    assert all(r["id"] != self_pid for r in win._status_snapshot()["programs"])
    before_events = len(svc.recent_events())
    svc.push_event("crashed", self_pid, "PythonControlCenter 本体", "本体异常")
    time.sleep(0.3)
    assert len(svc.recent_events()) == before_events, "本体事件不应推送"
    # 模拟本体自己 POST 到本机端口（User-Agent 为 PythonControlCenter/1.0.0）
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/callback",
        data=json.dumps({"event": "crashed", "program": "本体"}).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "PythonControlCenter/1.0.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    assert body.get("self") is True and body["ok"] is True
    assert not any(e.get("event") == "external_callback" for e in svc.recent_events()), \
        "本体回环回调不应写入事件记录"
    print("4. 本体进程与本体端口屏蔽 PASS")

    print("STAGE19 STATUS API SELFTEST PASS")
finally:
    try:
        if svc:
            svc.stop_server()
    except Exception:
        pass
    try:
        if win:
            win.pm.stop_all(force=True)
            win._closing = True
            win.close()
            APP.processEvents()
    except Exception:
        pass
    pm.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)
