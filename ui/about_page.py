"""关于作者与软件介绍页面：展示开发者信息、联系方式与头像。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget,
)

from core.paths import APP_TITLE, APP_VERSION, resource_dir
from .common import CardFrame, IconButton, PageHeader, SectionTitle

AUTHOR = "白镜璃"
QQ_NUMBER = "319882348"
QQ_GROUP = "123425947"


def avatar_pixmap(size: int = 96) -> QPixmap:
    """读取圆形头像资源，缺失时返回空 QPixmap。"""
    path = resource_dir() / "resources" / "icons" / "avatar_round.png"
    if not path.is_file():
        path = resource_dir() / "resources" / "icons" / "avatar.jpg"
    if not path.is_file():
        return QPixmap()
    return QPixmap(str(path)).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


class AboutPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)
        root.addWidget(PageHeader(
            "关于作者与软件介绍",
            f"{APP_TITLE} · 由 {AUTHOR} 开发维护"))

        # 作者卡片
        author_card = CardFrame()
        al = QHBoxLayout(author_card)
        al.setContentsMargins(28, 24, 28, 24)
        al.setSpacing(26)
        avatar = QLabel()
        avatar.setObjectName("AuthorAvatar")
        pix = avatar_pixmap(132)
        if not pix.isNull():
            avatar.setPixmap(pix)
        avatar.setFixedSize(140, 140)
        avatar.setAlignment(Qt.AlignCenter)
        al.addWidget(avatar)

        info = QVBoxLayout()
        info.setSpacing(8)
        name = QLabel(AUTHOR)
        name.setObjectName("AuthorName")
        info.addWidget(name)
        role = QLabel(f"{APP_TITLE} 开发者 · v{APP_VERSION}")
        role.setObjectName("PageSubtitle")
        info.addWidget(role)
        desc = QLabel(
            "专注 Windows 本地 Python 程序统一管理：扫描登记、独立启停、批量分组、\n"
            "实时监控、日志追踪、多版本 Python 环境与异常回调推送。")
        desc.setObjectName("Hint")
        desc.setWordWrap(True)
        info.addWidget(desc)
        al.addLayout(info, 1)
        al.addStretch()
        root.addWidget(author_card)

        # 联系方式
        contact = CardFrame()
        cl = QVBoxLayout(contact)
        cl.setContentsMargins(20, 14, 20, 16)
        cl.setSpacing(10)
        cl.addWidget(SectionTitle("联系方式（点击复制）"))
        grid = QGridLayout()
        grid.setSpacing(10)
        for row, (label, value) in enumerate((
            ("开发者 QQ", QQ_NUMBER),
            ("交流 QQ 群", QQ_GROUP),
        )):
            tag = QLabel(label)
            tag.setObjectName("CardTitle")
            val = QLabel(value)
            val.setObjectName("StatValue")
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            btn = IconButton("复制")
            btn.setFixedWidth(64)
            btn.clicked.connect(lambda _=False, v=value: self._copy(v))
            grid.addWidget(tag, row, 0)
            grid.addWidget(val, row, 1)
            grid.addWidget(btn, row, 2)
        grid.setColumnStretch(1, 1)
        cl.addLayout(grid)
        root.addWidget(contact)

        # 软件说明
        intro = CardFrame()
        il = QVBoxLayout(intro)
        il.setContentsMargins(20, 14, 20, 16)
        il.setSpacing(8)
        il.addWidget(SectionTitle("软件说明与安全原则"))
        lines = [
            "• 本软件只是统一管理中心，你原有的每个 Python 程序仍保持独立文件、独立解释器，不会被合并或改写。",
            "• 删除程序只删除本软件里的配置记录，绝不删除或修改磁盘上的原始 Python 源文件。",
            "• 停止程序只终止目标 PID 及其递归子进程，并校验进程创建时间，不会误杀其他无关程序。",
            "• 配置、数据库和日志默认保存在软件所在目录，不写入 C 盘；所有开机启动操作均需你确认。",
            "• 支持单独启动带实时日志窗口、自定义端口回调推送与最小化到任务栏托盘运行。",
        ]
        for text in lines:
            lbl = QLabel(text)
            lbl.setObjectName("Hint")
            lbl.setWordWrap(True)
            il.addWidget(lbl)
        il.addStretch(1)
        root.addWidget(intro, 1)

    @staticmethod
    def _copy(text: str) -> None:
        QApplication.clipboard().setText(text)
