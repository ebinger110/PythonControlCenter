"""回调推送设置页：自定义端口、服务开关、异常事件自动推送与事件记录。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem,
    QTextEdit, QVBoxLayout, QWidget,
)

from core.webhook import DEFAULT_EVENTS, DEFAULT_PORT, DEFAULT_URL, EVENT_CHOICES
from .common import CardFrame, IconButton, PageHeader, SectionTitle


class WebhookPage(QWidget):
    def __init__(self, db, log_center, service, parent=None):
        super().__init__(parent)
        self.db = db
        self.log = log_center
        self.service = service
        self._build_ui()
        self._load()
        self.refresh_events()
        service.status_changed.connect(self._on_status_changed)
        service.events_changed.connect(self.refresh_events)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        root.addWidget(PageHeader(
            "回调推送",
            "自定义本机服务端口与异常事件推送 — 哪个程序出问题自动通知，服务可随时开关"))

        top = QHBoxLayout()
        self.lbl_status = QLabel("服务状态：未启动")
        self.lbl_status.setObjectName("StatusOk")
        top.addWidget(self.lbl_status)
        top.addStretch()
        self.btn_toggle = IconButton("启动服务", object_name="Primary")
        self.btn_test = IconButton("测试推送")
        self.btn_save = IconButton("保存设置", object_name="Success")
        self.btn_toggle.clicked.connect(self.toggle_service)
        self.btn_test.clicked.connect(self.test_push)
        self.btn_save.clicked.connect(self.save_settings)
        for b in (self.btn_test, self.btn_toggle, self.btn_save):
            top.addWidget(b)
        root.addLayout(top)

        card = CardFrame()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 12, 18, 14)
        cl.setSpacing(8)
        cl.addWidget(SectionTitle("服务与推送配置"))
        form = QFormLayout()
        form.setSpacing(8)

        self.cb_server = QCheckBox("开启本机 HTTP 服务（仅监听 127.0.0.1）")
        form.addRow("内置服务", self.cb_server)
        self.sp_port = QSpinBox()
        self.sp_port.setRange(1, 65535)
        self.sp_port.setValue(DEFAULT_PORT)
        self.sp_port.setFixedWidth(130)
        form.addRow("自定义端口", self.sp_port)
        self.cb_control = QCheckBox("允许 POST /api/command 远程启停（默认关闭，谨慎开启）")
        form.addRow("远程控制", self.cb_control)

        self.cb_push = QCheckBox("程序异常时自动向回调地址推送")
        form.addRow("自动推送", self.cb_push)
        self.ed_url = QLineEdit()
        self.ed_url.setPlaceholderText("例如 http://127.0.0.1:8765/api/callback 或你的服务器地址")
        form.addRow("回调地址", self.ed_url)
        self.ed_token = QLineEdit()
        self.ed_token.setPlaceholderText("可选，作为 X-Token / Authorization 请求头发送")
        form.addRow("访问令牌", self.ed_token)

        events_box = QHBoxLayout()
        self.event_checks: dict[str, QCheckBox] = {}
        for key, label in EVENT_CHOICES:
            cb = QCheckBox(label)
            self.event_checks[key] = cb
            events_box.addWidget(cb)
        events_box.addStretch()
        form.addRow("推送事件", events_box)
        cl.addLayout(form)
        root.addWidget(card)

        api_hint = QLabel(
            "接口说明：GET /api/status 查看运行状态 · GET /api/events 查看最近事件 · "
            "POST /api/callback 接收外部回调。推送为后台线程，不会阻塞界面。")
        api_hint.setObjectName("Hint")
        api_hint.setWordWrap(True)
        root.addWidget(api_hint)

        events = CardFrame()
        el = QVBoxLayout(events)
        el.setContentsMargins(14, 10, 14, 12)
        el.setSpacing(8)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_events_tab(), "最近推送与回调事件")
        self.tabs.addTab(self._build_guide_tab(), "调用说明（回调地址 / 接口 / 示例）")
        el.addWidget(self.tabs, 1)
        root.addWidget(events, 1)

    def _build_events_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        er = QHBoxLayout()
        er.addWidget(SectionTitle("事件记录（推送失败会标红，可点刷新查看结果）"))
        er.addStretch()
        btn_refresh = IconButton("刷新")
        btn_refresh.clicked.connect(self.refresh_events)
        er.addWidget(btn_refresh)
        lay.addLayout(er)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["时间", "方向", "事件", "程序", "结果", "详情"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        for col in range(5):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        lay.addWidget(self.table, 1)
        return tab

    def _build_guide_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        bar = QHBoxLayout()
        bar.addWidget(SectionTitle("回调地址与调用说明"))
        bar.addStretch()
        btn_copy = IconButton("复制说明")
        btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.txt_guide.toPlainText()))
        bar.addWidget(btn_copy)
        lay.addLayout(bar)
        self.txt_guide = QTextEdit()
        self.txt_guide.setObjectName("LiveLogText")
        self.txt_guide.setReadOnly(True)
        self.txt_guide.setPlainText(self.guide_text())
        lay.addWidget(self.txt_guide, 1)
        return tab

    def guide_text(self) -> str:
        port = self.service.running_port() or self.service.port()
        url = self.service.target_url()
        return f"""【一、回调地址是什么】
1. 本机内置服务地址：http://127.0.0.1:{port}
   （只允许本机访问，端口在上方「自定义端口」里改，开关「开启本机 HTTP 服务」控制启停）
2. 异常推送目标地址：{url}
   程序出问题时，管理中心会向这个地址 POST 一条 JSON。
   默认填的是本机的 /api/callback，便于直接在「最近事件」里看到推送效果。
   要推到自己的服务器、QQ 机器人或第三方 Webhook，就把「回调地址」改成对应 URL。
3. 若填写了「访问令牌」，每次推送会附带请求头：
   X-Token: <令牌>
   Authorization: Bearer <令牌>

【二、本程序提供的接口（先开启本机 HTTP 服务）】
GET  http://127.0.0.1:{port}/api/status     查看所有程序运行状态
GET  http://127.0.0.1:{port}/api/events     查看最近推送与回调事件
GET  http://127.0.0.1:{port}/api/health     健康检查，返回 ok
POST http://127.0.0.1:{port}/api/callback   接收外部系统发来的回调（写进事件记录）
POST http://127.0.0.1:{port}/api/command    远程启停（默认关闭，需勾选「允许远程控制」）
     请求体示例：{{"action": "start", "program_id": 1}}
     action 可取：start / stop / stop_all

【三、程序异常时推送的 JSON 格式】
POST {url}
Content-Type: application/json

{{
  "app": "PythonControlCenter",
  "version": "1.0.0",
  "time": "2026-12-23 06:09:11",
  "event": "crashed",
  "program_id": 3,
  "program": "一站到底",
  "detail": "程序报错退出，退出码=1（进程已自行结束）",
  "exit_code": 1
}}
event 取值：launch_failed（启动失败）、crashed（异常退出）、
auto_restart（自动重启）、restart_limit（达到重试上限）、
started（启动成功）、stopped（正常停止）。可在「推送事件」里勾选。

【四、命令行测试示例】
curl http://127.0.0.1:{port}/api/status
curl -X POST http://127.0.0.1:{port}/api/callback -H "Content-Type: application/json" -d "{{\\"program\\":\\"测试\\",\\"msg\\":\\"hello\\"}}"

【五、说明】
- 推送在后台线程执行，超时 4 秒、失败自动重试 1 次，不会卡住界面。
- 服务只绑定 127.0.0.1，不对外网开放；远程控制默认关闭，需要时再开。
- 点上方「测试推送」可立即验证回调地址是否通顺。"""

    def _load(self) -> None:
        self.cb_server.setChecked(self.service.server_enabled())
        self.sp_port.setValue(self.service.port())
        self.cb_control.setChecked(self.service.allow_remote_control())
        self.cb_push.setChecked(self.service.push_enabled())
        self.ed_url.setText(self.service.target_url())
        self.ed_token.setText(self.db.get_setting("callback_token", ""))
        selected = self.service.event_types()
        for key, cb in self.event_checks.items():
            cb.setChecked(key in selected)
        self._on_status_changed(self.service.is_running(), "")

    def _on_status_changed(self, running: bool, msg: str = "") -> None:
        port = self.service.running_port() or self.sp_port.value()
        self.lbl_status.setText(
            f"服务状态：运行中（http://127.0.0.1:{port}）" if running
            else f"服务状态：已关闭（端口 {port}）")
        self.btn_toggle.setText("停止服务" if running else "启动服务")
        self.txt_guide.setPlainText(self.guide_text())

    def save_settings(self) -> None:
        events = ",".join(k for k, cb in self.event_checks.items() if cb.isChecked())
        if self.cb_push.isChecked() and not events:
            QMessageBox.warning(self, "提示", "请至少勾选一种要推送的事件")
            return
        url = self.ed_url.text().strip()
        if url and not (url.startswith("http://") or url.startswith("https://")):
            QMessageBox.warning(self, "回调地址无效", "回调地址必须以 http:// 或 https:// 开头")
            return
        old_port = self.service.port()
        self.db.set_setting("callback_server_enabled", "true" if self.cb_server.isChecked() else "false")
        self.db.set_setting("callback_port", str(self.sp_port.value()))
        self.db.set_setting("callback_allow_control", "true" if self.cb_control.isChecked() else "false")
        self.db.set_setting("callback_push_enabled", "true" if self.cb_push.isChecked() else "false")
        self.db.set_setting("callback_url", url or DEFAULT_URL)
        self.db.set_setting("callback_token", self.ed_token.text().strip())
        self.db.set_setting("callback_events", events or DEFAULT_EVENTS)
        if self.service.is_running() and old_port != self.service.port():
            self.service.stop_server()
        ok, msg = self.service.sync_with_setting()
        self._on_status_changed(self.service.is_running(), msg)
        self.txt_guide.setPlainText(self.guide_text())
        self.log.system(f"回调配置已保存：{msg}")
        QMessageBox.information(self, "已保存", msg if ok else f"配置已保存，但{msg}")

    def toggle_service(self) -> None:
        if self.service.is_running():
            msg = self.service.stop_server()
        else:
            ok, msg = self.service.start_server()
            if not ok:
                QMessageBox.warning(self, "启动失败", msg)
        self._on_status_changed(self.service.is_running(), msg)
        self.refresh_events()

    def test_push(self) -> None:
        ok, msg = self.service.test_push()
        self.refresh_events()
        if ok:
            QMessageBox.information(self, "测试推送", msg)
        else:
            QMessageBox.warning(self, "测试推送", msg)

    def refresh_events(self) -> None:
        rows = self.service.recent_events(60)
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            ok = r.get("ok")
            result = "成功" if ok is True else ("失败" if ok is False else "发送中")
            values = (r.get("time", ""), r.get("direction", ""), r.get("event", ""),
                      r.get("program", ""), result, r.get("detail", ""))
            for col, val in enumerate(values):
                self.table.setItem(i, col, QTableWidgetItem(str(val)))
