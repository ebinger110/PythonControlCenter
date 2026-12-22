"""公共 UI 控件与自绘图表（无第三方图表依赖，打包更轻）。"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QTableWidget, QVBoxLayout, QWidget


def clear_cell_widgets(table: QTableWidget) -> None:
    """重建表格行前必须先移除旧 cellWidget，否则它们会堆积在左上角遮挡内容。"""
    for row in range(table.rowCount()):
        for col in range(table.columnCount()):
            widget = table.cellWidget(row, col)
            if widget is not None:
                table.removeCellWidget(row, col)
                # 立即脱离父对象，避免 deleteLater 执行前旧控件仍留在视口左上角遮挡首行
                widget.setParent(None)
                widget.deleteLater()

STATUS_TEXT = {
    "not_started": "未启动",
    "starting": "正在启动",
    "running": "正在运行",
    "stopping": "正在停止",
    "stopped": "已停止",
    "launch_failed": "启动失败",
    "crashed": "异常退出",
}
STATUS_COLOR = {
    "not_started": "#64748b",
    "starting": "#fbbf24",
    "running": "#34d399",
    "stopping": "#38bdf8",
    "stopped": "#8296b0",
    "launch_failed": "#fb7185",
    "crashed": "#f97316",
}


def status_text(status: str) -> str:
    return STATUS_TEXT.get(status, status or "未启动")


def status_color(status: str) -> str:
    return STATUS_COLOR.get(status, "#8296b0")


def format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}小时{m}分"
    if m:
        return f"{m}分{s}秒"
    return f"{s}秒"


def format_bytes(num: float) -> str:
    num = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"


class CardFrame(QFrame):
    """带圆角边框的卡片容器。"""

    def __init__(self, parent=None, highlighted: bool = False, object_name: str | None = None):
        super().__init__(parent)
        self.setObjectName(object_name or ("CardHighlight" if highlighted else "Card"))
        self.setFrameShape(QFrame.NoFrame)


class SectionTitle(QLabel):
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName("CardTitle")


def form_label(text: str, required: bool = False, parent=None) -> QLabel:
    """统一表单标签：右对齐、固定最小宽度，必填项用红色星号明确标出。"""
    lbl = QLabel(parent)
    lbl.setObjectName("FormLabel")
    lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    plain = text.replace(" *", "").replace("*", "").strip()
    if required:
        lbl.setText(f"<span style='color:#b7d0ea'>{plain}</span> "
                    "<span style='color:#fb7185;font-weight:700'>*</span>")
        lbl.setToolTip("必填项")
    else:
        lbl.setText(plain)
        lbl.setToolTip("可选项，可留空")
    return lbl


def add_form_row(form, label: str, field, required: bool = False, parent=None) -> None:
    """向 QFormLayout 添加统一样式的表单行。"""
    form.addRow(form_label(label, required, parent), field)


def scrollable(widget: QWidget, parent=None):
    """把表单卡片包进无边框滚动区，窗口缩小时滚动而不是压扁控件。"""
    from PySide6.QtWidgets import QScrollArea
    area = QScrollArea(parent)
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.NoFrame)
    area.setWidget(widget)
    area.setStyleSheet("QScrollArea { background: transparent; }")
    return area


class StatusBadge(QLabel):
    """彩色状态徽章。"""

    def __init__(self, status: str = "not_started", parent=None):
        super().__init__(parent)
        self.set_status(status)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumWidth(74)

    def set_status(self, status: str) -> None:
        color = status_color(status)
        self.setText(status_text(status))
        self.setStyleSheet(
            f"color:{color}; background:{color}1f; border:1px solid {color}55;"
            f"border-radius:9px; padding:3px 8px; font-size:11px; font-weight:600;"
        )


class DonutChart(QWidget):
    """程序运行状态环形统计图。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(190)
        self._segments: list[tuple[str, int, str]] = []

    def set_data(self, segments: list[tuple[str, int, str]]) -> None:
        self._segments = segments
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        size = min(w - 150, h - 20)
        size = max(90, size)
        cx, cy = size // 2 + 20, h // 2
        outer = QRectF(cx - size / 2, cy - size / 2, size, size)
        inner_ratio = 0.62
        # 「总数」只作图例与中心数字，不能当作一个扇区参与求和
        total = sum(v for label, v, _ in self._segments if label != "总数") or 1
        start = -90 * 16
        painter.setPen(Qt.NoPen)
        for label, value, color in self._segments:
            if label == "总数" or value <= 0:
                continue
            span = int(360 * 16 * value / total)
            painter.setBrush(QBrush(QColor(color)))
            painter.drawPie(outer, start, span)
            start += span
        hole = QRectF(
            cx - size * inner_ratio / 2, cy - size * inner_ratio / 2,
            size * inner_ratio, size * inner_ratio,
        )
        painter.setBrush(QColor("#101c33"))
        painter.drawEllipse(hole)
        painter.setPen(QColor("#e8f6ff"))
        font = QFont("Microsoft YaHei UI", 16, QFont.Bold)
        painter.setFont(font)
        painter.drawText(hole, Qt.AlignCenter, str(total))
        # 图例
        lx = cx + size // 2 + 24
        ly = cy - len(self._segments) * 13
        for label, value, color in self._segments:
            painter.setBrush(QBrush(QColor(color)))
            painter.drawRoundedRect(QRectF(lx, ly + 3, 9, 9), 2, 2)
            painter.setPen(QColor("#b8d0ea"))
            f = QFont("Microsoft YaHei UI", 10)
            painter.setFont(f)
            painter.drawText(QRectF(lx + 16, ly, 110, 16), Qt.AlignVCenter,
                             f"{label}  {value}")
            ly += 26


class BarChart(QWidget):
    """每日启动次数柱状图。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(190)
        self._data: list[dict] = []

    def set_data(self, data: list[dict]) -> None:
        self._data = data
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        top, bottom = 24, 30
        plot_h = max(40, h - top - bottom)
        left, right = 24, 14
        n = max(1, len(self._data))
        slot = (w - left - right) / n
        bar_w = min(42, slot * 0.55)
        max_v = max([d["count"] for d in self._data] + [1])
        # 网格线
        painter.setPen(QPen(QColor("#1b3052"), 1))
        for i in range(4):
            y = top + plot_h * i / 3
            painter.drawLine(left, y, w - right, y)
        grad = QLinearGradient(0, top, 0, top + plot_h)
        grad.setColorAt(0, QColor("#22d3ee"))
        grad.setColorAt(1, QColor("#1d4ed8"))
        painter.setBrush(QBrush(grad))
        painter.setPen(Qt.NoPen)
        for idx, row in enumerate(self._data):
            ratio = row["count"] / max_v
            bh = max(2, plot_h * ratio)
            x = left + idx * slot + (slot - bar_w) / 2
            y = top + plot_h - bh
            painter.drawRoundedRect(QRectF(x, y, bar_w, bh), 4, 4)
            painter.setPen(QColor("#a5c8e8"))
            f = QFont("Microsoft YaHei UI", 9)
            painter.setFont(f)
            painter.drawText(QRectF(x - 12, y - 16, bar_w + 24, 15), Qt.AlignCenter,
                             str(row["count"]))
            painter.setPen(QColor("#6c8aad"))
            painter.drawText(QRectF(x - 18, top + plot_h + 6, bar_w + 36, 18),
                             Qt.AlignCenter, row["date"][5:])


class RankingChart(QWidget):
    """程序运行时间排行条形图。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(190)
        self._rows: list[dict] = []

    def set_data(self, rows: list[dict]) -> None:
        self._rows = rows[:5]
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if not self._rows:
            painter.setPen(QColor("#6c8aad"))
            painter.setFont(QFont("Microsoft YaHei UI", 11))
            painter.drawText(self.rect(), Qt.AlignCenter, "暂无运行记录")
            return
        max_v = max([r["total_seconds"] for r in self._rows] + [1])
        row_h = min(32, (h - 10) / len(self._rows))
        for idx, row in enumerate(self._rows):
            y = 6 + idx * row_h
            name = row["program_name"]
            painter.setPen(QColor("#bcd3ec"))
            painter.setFont(QFont("Microsoft YaHei UI", 10))
            painter.drawText(QRectF(8, y, 110, row_h - 4), Qt.AlignVCenter | Qt.AlignLeft, name)
            bar_x, bar_w = 120, w - 230
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#162944"))
            painter.drawRoundedRect(QRectF(bar_x, y + 5, max(10, bar_w), row_h - 14), 4, 4)
            fill = max(4, bar_w * row["total_seconds"] / max_v)
            grad = QLinearGradient(bar_x, 0, bar_x + fill, 0)
            grad.setColorAt(0, QColor("#0ea5e9"))
            grad.setColorAt(1, QColor("#34d399"))
            painter.setBrush(QBrush(grad))
            painter.drawRoundedRect(QRectF(bar_x, y + 5, fill, row_h - 14), 4, 4)
            painter.setPen(QColor("#9db8d6"))
            painter.drawText(QRectF(bar_x + bar_w + 10, y, 100, row_h - 4),
                             Qt.AlignVCenter, format_duration(row["total_seconds"]))


class PageHeader(QWidget):
    """统一页面标题栏。"""

    def __init__(self, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("PageTitle")
        layout.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setObjectName("PageSubtitle")
            layout.addWidget(s)


class IconButton(QPushButton):
    """紧凑型图标/文字按钮。"""

    def __init__(self, text: str, parent=None, object_name: str | None = None,
                 tooltip: str = ""):
        super().__init__(text, parent)
        if object_name:
            self.setObjectName(object_name)
        if tooltip:
            self.setToolTip(tooltip)
