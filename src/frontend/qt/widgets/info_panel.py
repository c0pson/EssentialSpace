"""Right panel, like Dolphin's Information panel: preview and facts about the selected note."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette, QPixmap
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from backend.database.database import StoredNote
from frontend.qt.resources import app_icon
from frontend.qt.widgets.small_note import format_date, full_date, note_title


class InfoPanel(QScrollArea):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(180)
        self._source = QPixmap()

        self._preview = QLabel()
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        self._title = QLabel()
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setWordWrap(True)
        font = self._title.font()
        font.setBold(True)
        self._title.setFont(font)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)

        self._form = QFormLayout()
        self._form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        self._form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._fields: dict[str, QLabel] = {}
        for name in ("Created", "Status", "Tag", "Your input", "Screenshot"):
            label = QLabel(f"{name}:")
            label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
            value = QLabel()
            value.setWordWrap(True)
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._form.addRow(label, value)
            self._fields[name] = value

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 12, 10, 12)
        layout.setSpacing(10)
        layout.addWidget(self._preview)
        layout.addWidget(self._title)
        layout.addWidget(line)
        layout.addLayout(self._form)
        layout.addStretch(1)
        self.setWidget(content)

    def show_note(self, note: StoredNote, thumbnail: QPixmap | None) -> None:
        self._source = thumbnail or QPixmap()
        self._title.setText(note_title(note.note))
        values = {
            "Created": format_date(note),
            "Status": "Done" if note.done else "Open",
            "Tag": note.tag or "—",
            "Your input": note.user_input.strip() or "—",
            "Screenshot": note.image_description.strip() or "—",
        }
        for name, value in values.items():
            self._set_row(name, value)
        self._fields["Created"].setToolTip(full_date(note.created_at))
        self._rescale()

    def show_summary(self, title: str, total: int, open_count: int, done: int) -> None:
        """Nothing selected: describe the current list, like Dolphin describes the folder."""
        self._source = app_icon().pixmap(256, 256)
        self._title.setText(title)
        self._set_row("Created", None)
        self._set_row("Status", f"{total} notes: {open_count} open, {done} done")
        for name in ("Tag", "Your input", "Screenshot"):
            self._set_row(name, None)
        self._rescale()

    def _set_row(self, name: str, value: str | None) -> None:
        self._form.setRowVisible(self._fields[name], value is not None)
        self._fields[name].setText(value or "")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self) -> None:
        if self._source.isNull():
            self._preview.clear()
            self._preview.setFixedHeight(0)
            return
        ratio = self.devicePixelRatioF()
        width = max(64, self.viewport().width() - 20)
        scaled = self._source.scaled(int(width * ratio), int(width * 0.75 * ratio),
                                     Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(ratio)
        self._preview.setPixmap(scaled)
        self._preview.setFixedHeight(int(scaled.height() / ratio))
