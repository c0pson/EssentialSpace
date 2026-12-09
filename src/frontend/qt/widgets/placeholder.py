"""Centered logo and message, for empty views."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QVBoxLayout, QWidget

from frontend.qt.resources import app_icon


class Placeholder(QWidget):
    def __init__(self, title: str = "", hint: str = "", parent: QWidget | None = None):
        super().__init__(parent)

        self._logo = QLabel()
        self._logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        opacity = QGraphicsOpacityEffect(self._logo)
        opacity.setOpacity(0.3)
        self._logo.setGraphicsEffect(opacity)

        self._title = QLabel()
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = self._title.font()
        font.setBold(True)
        self._title.setFont(font)
        self._title.setForegroundRole(QPalette.ColorRole.PlaceholderText)

        self._hint = QLabel()
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setWordWrap(True)
        self._hint.setForegroundRole(QPalette.ColorRole.PlaceholderText)

        layout = QVBoxLayout(self)
        layout.addStretch(1)
        layout.addWidget(self._logo)
        layout.addSpacing(12)
        layout.addWidget(self._title)
        layout.addWidget(self._hint)
        layout.addStretch(1)

        self.set_text(title, hint)
        self._update_logo()

    def set_text(self, title: str, hint: str = "") -> None:
        self._title.setText(title)
        self._hint.setText(hint)
        self._hint.setVisible(bool(hint))

    def _update_logo(self) -> None:
        self._logo.setPixmap(app_icon().pixmap(QSize(112, 112), self.devicePixelRatioF()))

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.DevicePixelRatioChange:
            self._update_logo()
