"""Small status label floating in the bottom-left corner of the view, like Dolphin's."""
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QTimer
from PySide6.QtGui import QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QLabel, QWidget


class FloatingStatus(QLabel):
    def __init__(self, host: QWidget):
        super().__init__(host)
        self._text = ""
        self.setMargin(6)
        self._message_timer = QTimer(self, singleShot=True)
        self._message_timer.timeout.connect(lambda: self._show(self._text))
        host.installEventFilter(self)  # follow the host's size

    def set_status(self, text: str) -> None:
        """Permanent text (e.g. the note count)."""
        self._text = text
        if not self._message_timer.isActive():
            self._show(text)

    def show_message(self, text: str, timeout_ms: int = 3000) -> None:
        """Temporary text, then back to the status."""
        self._show(text)
        self._message_timer.start(timeout_ms)

    def _show(self, text: str) -> None:
        self.setText(text)
        self.adjustSize()
        self._place()
        self.raise_()

    def _place(self) -> None:
        host = self.parentWidget()
        if host is not None:
            self.move(0, host.height() - self.height())

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            self._place()
        return False

    def paintEvent(self, event) -> None:
        # Square bottom-left corner on the window edge, rounded top-right, like Dolphin.
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, 0)
        radius = 5.0
        top_right = rect.topRight()
        path = QPainterPath(rect.bottomLeft())
        path.lineTo(rect.topLeft())
        path.lineTo(QPointF(top_right.x() - radius, top_right.y()))
        path.quadTo(top_right, QPointF(top_right.x(), top_right.y() + radius))
        path.lineTo(rect.bottomRight())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(self.palette().color(QPalette.ColorRole.Window))
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Mid), 1))
        painter.drawPath(path)
        painter.end()
        super().paintEvent(event)
