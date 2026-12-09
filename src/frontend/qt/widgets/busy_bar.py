"""Indeterminate loading bar: a rounded segment sweeping left to right, for work of unknown length."""
from PySide6.QtCore import QEasingCurve, QRectF, QSize, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import QSizePolicy, QWidget

from frontend.qt.resources import accent


class BusyBar(QWidget):
    _SEGMENT = 0.3  # fraction of the track the moving segment covers

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._position = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setDuration(1600)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._animation.setLoopCount(-1)
        self._animation.valueChanged.connect(self._on_value)

    def sizeHint(self) -> QSize:
        return QSize(320, 10)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._animation.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._animation.stop()

    def _on_value(self, value: float) -> None:
        self._position = value
        self.update()

    def paintEvent(self, event) -> None:
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        track = QColor(self.palette().color(QPalette.ColorRole.WindowText))
        track.setAlphaF(0.12)
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.fillPath(clip, track)

        # The segment enters from beyond the left edge and leaves past the right one.
        width = rect.width() * self._SEGMENT
        left = -width + (rect.width() + width) * self._position
        segment = QPainterPath()
        segment.addRoundedRect(QRectF(left, 0, width, rect.height()), radius, radius)
        painter.setClipPath(clip)
        painter.fillPath(segment, accent(self))
