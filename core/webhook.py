"""自定义端口回调服务与异常事件 Webhook 推送。

设计要点：
- 内置 HTTP 服务仅监听 127.0.0.1（本机），端口可自定义，可随时开启/关闭。
- 提供 GET /api/status、GET /api/events、POST /api/callback（接收外部回调）；
  远程控制 POST /api/command 默认关闭，需显式开启开关。
- 程序启动失败、异常退出、自动重启、达到重试上限等事件可通过后台线程 POST
  推送到用户配置的回调地址，绝不阻塞 GUI 主线程。
- 绝不自动安装/升级依赖，绝不修改用户原有程序。
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from PySide6.QtCore import QObject, Signal

from .paths import APP_NAME, APP_VERSION

EVENT_CHOICES = [
    ("launch_failed", "启动失败"),
    ("crashed", "异常退出"),
    ("auto_restart", "自动重启"),
    ("restart_limit", "重启上限/失败保护"),
    ("started", "启动成功"),
    ("stopped", "正常停止"),
]
DEFAULT_EVENTS = "launch_failed,crashed,auto_restart,restart_limit"
DEFAULT_PORT = 8765
DEFAULT_URL = "http://127.0.0.1:8765/api/callback"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class CallbackService(QObject):
    """本机 HTTP 服务 + 异常事件推送。"""

    status_changed = Signal(bool, str)
    events_changed = Signal()

    def __init__(self, db, log_center, status_provider: Callable[[], dict] | None = None,
                 parent=None):
        super().__init__(parent)
        self.db = db
        self.log = log_center
        self.status_provider = status_provider or (lambda: {})
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._events: deque[dict] = deque(maxlen=200)
        self._lock = threading.Lock()
        self._pending_commands: list[dict] = []

    # ---------------- 配置读取 ----------------

    def server_enabled(self) -> bool:
        return self.db.get_setting("callback_server_enabled", "false").lower() == "true"

    def push_enabled(self) -> bool:
        return self.db.get_setting("callback_push_enabled", "true").lower() == "true"

    def port(self) -> int:
        try:
            return max(1, min(65535, int(self.db.get_setting("callback_port", str(DEFAULT_PORT)))))
        except (ValueError, TypeError):
            return DEFAULT_PORT

    def target_url(self) -> str:
        return (self.db.get_setting("callback_url", DEFAULT_URL) or DEFAULT_URL).strip()

    def event_types(self) -> set[str]:
        raw = self.db.get_setting("callback_events", DEFAULT_EVENTS) or DEFAULT_EVENTS
        return {x.strip() for x in raw.split(",") if x.strip()}

    def allow_remote_control(self) -> bool:
        return self.db.get_setting("callback_allow_control", "false").lower() == "true"

    def is_running(self) -> bool:
        return self._server is not None

    def running_port(self) -> int | None:
        """服务实际监听的端口；未运行时返回 None。"""
        return self._server.server_port if self._server is not None else None

    def recent_events(self, limit: int = 50) -> list[dict]:
        with self._lock:
            return list(reversed(self._events))[:limit]

    def drain_commands(self) -> list[dict]:
        with self._lock:
            cmds = list(self._pending_commands)
            self._pending_commands.clear()
        return cmds

    def _add_event(self, event: dict) -> None:
        with self._lock:
            self._events.append(event)

    # ---------------- 服务启停 ----------------

    def start_server(self) -> tuple[bool, str]:
        if self._server is not None:
            return True, f"服务已在端口 {self.port()} 运行"
        port = self.port()
        service = self
        handler = type("_CallbackHandler", (BaseHTTPRequestHandler,), {
            "do_GET": lambda self: service._handle_get(self),
            "do_POST": lambda self: service._handle_post(self),
            "log_message": lambda self, fmt, *args: None,
        })
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        except OSError as exc:
            msg = f"端口 {port} 无法启动：{exc}"
            self.log.system(msg, "ERROR")
            return False, msg
        server.daemon_threads = True
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, daemon=True,
                                        name="PCC-CallbackServer")
        self._thread.start()
        msg = f"回调服务已启动：http://127.0.0.1:{port}"
        self.log.system(msg)
        self._add_event({"time": now_str(), "direction": "服务", "event": "server_start",
                         "program": APP_NAME, "detail": msg, "ok": True})
        self.status_changed.emit(True, msg)
        return True, msg

    def stop_server(self) -> str:
        if self._server is None:
            return "服务未运行"
        port = self._server.server_port
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass
        self._server = None
        self._thread = None
        msg = f"回调服务已停止（端口 {port}）"
        self.log.system(msg)
        self._add_event({"time": now_str(), "direction": "服务", "event": "server_stop",
                         "program": APP_NAME, "detail": msg, "ok": True})
        self.status_changed.emit(False, msg)
        return msg

    def sync_with_setting(self) -> tuple[bool, str]:
        """按设置决定是否启动/停止服务。"""
        if self.server_enabled():
            return self.start_server()
        return True, self.stop_server() if self.is_running() else "服务已关闭"

    # ---------------- HTTP 处理 ----------------

    @staticmethod
    def _json_response(handler: BaseHTTPRequestHandler, data: dict, code: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        handler.send_response(code)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def _handle_get(self, handler: BaseHTTPRequestHandler) -> None:
        path = handler.path.split("?", 1)[0]
        try:
            if path in ("/", "/api/status"):
                self._json_response(handler, {
                    "ok": True, "app": APP_NAME, "version": APP_VERSION,
                    "server_port": self.port(), "time": now_str(),
                    "status": self.status_provider(),
                })
            elif path == "/api/events":
                self._json_response(handler, {"ok": True, "events": self.recent_events(50)})
            elif path == "/api/health":
                self._json_response(handler, {"ok": True, "status": "running"})
            else:
                self._json_response(handler, {"ok": False, "error": "not found"}, 404)
        except Exception as exc:
            self._json_response(handler, {"ok": False, "error": str(exc)}, 500)

    def _handle_post(self, handler: BaseHTTPRequestHandler) -> None:
        path = handler.path.split("?", 1)[0]
        try:
            length = int(handler.headers.get("Content-Length", "0"))
            raw = handler.rfile.read(min(max(length, 0), 1024 * 256))
            try:
                data = json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                data = {"raw": raw.decode("utf-8", errors="replace")}
            if not isinstance(data, dict):
                data = {"raw": str(data)}
        except Exception as exc:
            self._json_response(handler, {"ok": False, "error": str(exc)}, 400)
            return

        if path == "/api/callback":
            # 屏蔽本程序自己推向本机端口的回环回调，避免"自己推给自己"刷屏
            ua = str(handler.headers.get("User-Agent", ""))
            if ua.startswith(f"{APP_NAME}/"):
                self._json_response(handler, {"ok": True, "received": True, "self": True})
                return
            self._add_event({
                "time": now_str(), "direction": "接收", "event": "external_callback",
                "program": str(data.get("program", "外部系统")),
                "detail": json.dumps(data, ensure_ascii=False)[:600], "ok": True,
            })
            try:
                self.log.system(f"收到外部回调：{json.dumps(data, ensure_ascii=False)[:300]}")
            except Exception:
                pass
            self.events_changed.emit()
            self._json_response(handler, {"ok": True, "received": True})
            return

        if path == "/api/command":
            if not self.allow_remote_control():
                self._json_response(handler, {"ok": False, "error": "远程控制未开启"}, 403)
                return
            action = str(data.get("action", ""))
            if action not in ("start", "stop", "stop_all"):
                self._json_response(handler, {"ok": False, "error": "不支持的 action"}, 400)
                return
            with self._lock:
                self._pending_commands.append({
                    "action": action, "program_id": data.get("program_id"), "time": now_str(),
                })
            self._add_event({
                "time": now_str(), "direction": "接收", "event": "command_" + action,
                "program": str(data.get("program_id", "-")), "detail": action, "ok": True,
            })
            self.events_changed.emit()
            self._json_response(handler, {"ok": True, "queued": True})
            return

        self._json_response(handler, {"ok": False, "error": "not found"}, 404)

    # ---------------- 异常事件推送 ----------------

    def _is_self_event(self, program_id: int | None, program_name: str) -> bool:
        """屏蔽管理中心本体自身的进程与端口，不把本体异常推送出去。"""
        if "pythoncontrolcenter" in (program_name or "").lower():
            return True
        if program_id is None:
            return False
        try:
            row = self.db.get_program(program_id)
        except Exception:
            return False
        if not row:
            return False
        path = str(row.get("path", "")).lower()
        name = str(row.get("display_name", "")).lower()
        if "pythoncontrolcenter.exe" in path or "pythoncontrolcenter" in name:
            return True
        if (not getattr(sys, "frozen", False) and "pythoncontrolcenter" in path
                and path.endswith("main.py")):
            return True
        return False

    def push_event(self, event_type: str, program_id: int | None = None,
                   program_name: str = "", detail: str = "", extra: dict | None = None) -> None:
        """由 GUI 线程调用；实际网络请求在后台线程执行。"""
        if self._is_self_event(program_id, program_name):
            return
        if not self.push_enabled() or event_type not in self.event_types():
            return
        url = self.target_url()
        if not (url.startswith("http://") or url.startswith("https://")):
            self._add_event({
                "time": now_str(), "direction": "推送", "event": event_type,
                "program": program_name, "detail": "回调地址必须以 http:// 或 https:// 开头",
                "ok": False,
            })
            self.events_changed.emit()
            return
        payload = {
            "app": APP_NAME, "version": APP_VERSION,
            "time": now_str(), "event": event_type,
            "program_id": program_id, "program": program_name,
            "detail": detail,
        }
        if extra:
            payload.update(extra)
        push_id = f"{time.time_ns()}-{threading.get_ident()}"
        self._add_event({
            "time": payload["time"], "direction": "推送", "event": event_type,
            "program": program_name, "detail": detail[:400] or url, "ok": None,
            "_push_id": push_id,
        })
        self.events_changed.emit()
        threading.Thread(target=self._post_payload, args=(url, payload, push_id),
                         daemon=True, name="PCC-WebhookPush").start()

    def _post_payload(self, url: str, payload: dict, push_id: str = "") -> None:
        token = self.db.get_setting("callback_token", "")
        headers = {"Content-Type": "application/json; charset=utf-8",
                   "User-Agent": f"{APP_NAME}/{APP_VERSION}"}
        if token:
            headers["X-Token"] = token
            headers["Authorization"] = "Bearer " + token
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        last_error = ""
        for _attempt in range(2):
            try:
                req = urllib.request.Request(url, data=body, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=4) as resp:
                    code = getattr(resp, "status", 200)
                self._record_push_result(payload, True, f"HTTP {code}", push_id)
                return
            except Exception as exc:
                last_error = str(exc)
        self._record_push_result(payload, False, last_error[:300], push_id)

    def _record_push_result(self, payload: dict, ok: bool, detail: str,
                            push_id: str = "") -> None:
        with self._lock:
            for ev in reversed(self._events):
                if push_id and ev.get("_push_id") == push_id:
                    ev["ok"] = ok
                    ev["detail"] = detail
                    break
                if (not push_id and ev.get("direction") == "推送"
                        and ev.get("event") == payload.get("event")
                        and ev.get("program") == payload.get("program")
                        and ev.get("ok") is None):
                    ev["ok"] = ok
                    ev["detail"] = detail
                    break
        try:
            self.log.system(
                f"回调推送 {'成功' if ok else '失败'} [{payload.get('event')}] "
                f"{payload.get('program')}: {detail}", "INFO" if ok else "WARN")
        except Exception:
            pass

    def test_push(self) -> tuple[bool, str]:
        """立即发送一条测试事件（同步等待结果，最多 8 秒）。"""
        url = self.target_url()
        if not (url.startswith("http://") or url.startswith("https://")):
            return False, "回调地址必须以 http:// 或 https:// 开头"
        payload = {"app": APP_NAME, "version": APP_VERSION, "time": now_str(),
                   "event": "test", "program_id": None, "program": "测试",
                   "detail": "这是一条来自 Python Control Center 的测试推送"}
        token = self.db.get_setting("callback_token", "")
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if token:
            headers["X-Token"] = token
            headers["Authorization"] = "Bearer " + token
        try:
            req = urllib.request.Request(
                url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=6) as resp:
                return True, f"推送成功 HTTP {getattr(resp, 'status', 200)}"
        except Exception as exc:
            return False, f"推送失败：{exc}"
