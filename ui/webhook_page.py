"""回调推送设置页：自定义端口、服务开关、异常事件自动推送与事件记录。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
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
        er = QHBoxLayout()
        er.addWidget(SectionTitle("最近推送与回调事件"))
        er.addStretch()
        btn_refresh = IconButton("刷新")
        btn_refresh.clicked.connect(self.refresh_events)
        er.addWidget(btn_refresh)
        el.addLayout(er)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["时间", "方向", "事件", "程序", "结果", "详情"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        for col in range(5):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        el.addWidget(self.table, 1)
        root.addWidget(events, 1)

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
        port = self.sp_port.value()
        self.lbl_status.setText(
            f"服务状态：运行中（http://127.0.0.1:{port}）" if running
            else f"服务状态：已关闭（端口 {port}）")
        self.btn_toggle.setText("停止服务" if running else "启动服务")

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
