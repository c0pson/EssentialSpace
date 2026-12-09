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
from PySide6.QtGui import QPixmap
from PySide6.QtCore import Qt

from PIL import ImageQt

from frontend.qt.resources import app_icon


class UserNotePopup(QMainWindow):
    def __init__(self, screenshot):
        super().__init__()
        self.setWindowTitle("EssentialSpace")

        self.note: str | None = None

        central = QWidget()
        layout = QVBoxLayout(central)

        self._pixmap = QPixmap.fromImage(ImageQt.ImageQt(screenshot))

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
        self.showMaximized()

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


def ask_for_note(screenshot) -> str | None:
    app = QApplication.instance() or QApplication(argv)
    app.setWindowIcon(app_icon())  # type: ignore[attr-defined]
    window = UserNotePopup(screenshot)
    app.exec()
    return window.note
