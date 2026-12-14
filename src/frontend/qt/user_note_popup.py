from sys import argv

from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
)
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtCore import Qt

from frontend.qt.resources import app_icon


def _to_pixmap(image) -> QPixmap:
    """PIL RGB image -> QPixmap, straight from its bytes (faster than PIL.ImageQt)."""
    rgb = image.convert("RGB")
    width, height = rgb.size
    qimage = QImage(rgb.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimage)  # copies the pixels, so the bytes may go


class UserNotePopup(QMainWindow):
    """Asks for a note about a screenshot.

    Can be built before the screenshot exists (pass None) so the widgets are ready
    while the capture runs; then call show_screenshot() to fill it in and open it.
    """

    def __init__(self, screenshot=None):
        super().__init__()
        self.setWindowTitle("EssentialSpace")

        self.note: str | None = None

        central = QWidget()
        layout = QVBoxLayout(central)

        self._pixmap = QPixmap()

        self.label = QLabel()
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.input = QLineEdit()
        self.input.setPlaceholderText("Add a note and press Enter...")
        self.input.returnPressed.connect(self._submit)

        send_button = QPushButton("Send")
        send_button.clicked.connect(self._submit)

        input_row = QHBoxLayout()
        input_row.addWidget(self.input, stretch=1)
        input_row.addWidget(send_button)

        layout.addWidget(self.label, stretch=1)
        layout.addLayout(input_row)
        self.setCentralWidget(central)

        self.input.setFocus()
        if screenshot is not None:
            self.show_screenshot(screenshot)

    def show_screenshot(self, screenshot) -> None:
        self._pixmap = _to_pixmap(screenshot)
        self.showMaximized()
        self._rescale()

    def _rescale(self) -> None:
        if self._pixmap.isNull():
            return
        self.label.setPixmap(
            self._pixmap.scaled(
                self.label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
        )

    def _submit(self) -> None:
        self.note = self.input.text()
        self.close()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rescale()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)


def ask_for_note(screenshot, window: UserNotePopup | None = None) -> str | None:
    """Show the popup for screenshot and wait for the note (None if dismissed).

    window: a popup built ahead of time (UserNotePopup(None)); one is made if omitted.
    """
    app = QApplication.instance() or QApplication(argv)
    app.setWindowIcon(app_icon())  # type: ignore[attr-defined]
    if window is None:
        window = UserNotePopup()
    window.show_screenshot(screenshot)
    app.exec()
    return window.note
