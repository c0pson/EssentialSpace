"""Choose the global "capture a note" shortcut: on first launch (skippable) and from Settings."""
import subprocess

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QPalette
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from frontend.integration import launchers
from frontend.integration.shortcut import ShortcutBackend, ShortcutError, backend
from frontend.qt.first_run import _CommandLine
from frontend.qt.resources import app_icon


class ShortcutDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, first_run: bool = False,
                 shortcuts: ShortcutBackend | None = None):
        super().__init__(parent)
        self.shortcuts = shortcuts or backend()
        self.setWindowTitle("Capture Shortcut")
        self.setMinimumWidth(480)

        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(48, 48))
        heading = QLabel("Capture a note from anywhere" if first_run else "Capture shortcut")
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        body = QLabel("Press a key combination to take a screenshot and jot a note about it, "
                      "even while EssentialSpace is closed.")
        body.setWordWrap(True)
        titles = QVBoxLayout()
        titles.addWidget(heading)
        titles.addWidget(body)
        header = QHBoxLayout()
        header.setSpacing(14)
        header.addWidget(logo, alignment=Qt.AlignmentFlag.AlignTop)
        header.addLayout(titles, stretch=1)

        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addSpacing(8)

        current = self._current = self.shortcuts.current()
        self._editor: QKeySequenceEdit | None = None
        self._note = QLabel()
        self._note.setWordWrap(True)
        self._note.setForegroundRole(QPalette.ColorRole.PlaceholderText)

        if self.shortcuts.can_set:
            self._editor = QKeySequenceEdit(self.shortcuts.suggested())
            self._editor.setMaximumSequenceLength(1)
            self._editor.setClearButtonEnabled(True)
            self._editor.keySequenceChanged.connect(self._check)
            row = QHBoxLayout()
            row.addWidget(QLabel("Shortcut:"))
            row.addWidget(self._editor, stretch=1)
            layout.addLayout(row)
            layout.addWidget(self._note)
            self._check(self._editor.keySequence())
        else:
            instructions = QLabel(self.shortcuts.instructions())
            instructions.setWordWrap(True)
            layout.addWidget(instructions)
            layout.addWidget(_CommandLine(subprocess.list2cmdline(launchers.capture_command())))

        layout.addStretch(1)

        buttons = QDialogButtonBox()
        if self.shortcuts.can_set:
            apply = buttons.addButton("Set Shortcut", QDialogButtonBox.ButtonRole.AcceptRole)
            apply.setDefault(True)
            buttons.accepted.connect(self._apply)
            if not first_run and not current.isEmpty():
                remove = buttons.addButton("Remove Shortcut", QDialogButtonBox.ButtonRole.DestructiveRole)
                remove.clicked.connect(self._remove)
        else:
            buttons.addButton(QDialogButtonBox.StandardButton.Ok).clicked.connect(self.accept)
        buttons.addButton("Skip" if first_run else "Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # Windows don't account for word-wrapped labels when choosing their height (a Qt limitation),
    # so measure the layout at the real width and grow to fit, on show and on every resize.
    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._fit_height()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_height()

    def _fit_height(self) -> None:
        layout = self.layout()
        if layout is None:
            return
        needed = layout.totalHeightForWidth(self.width()) if layout.hasHeightForWidth() else -1
        needed = max(needed, layout.totalMinimumSize().height())
        if needed > 0 and needed != self.minimumHeight():
            self.setMinimumHeight(needed)
            if self.height() < needed:
                self.resize(self.width(), needed)

    def _check(self, keys: QKeySequence) -> None:
        if keys.isEmpty():
            self._note.setText("Press the keys you want to use.")
        elif keys == self._current:
            self._note.setText("This is your current shortcut.")
        elif conflict := self.shortcuts.conflict(keys):
            self._note.setText(f"Already used by {conflict}. Choose another combination.")
        else:
            self._note.setText(f"Free to use. Set with {self.shortcuts.name}'s global shortcuts.")

    def _apply(self) -> None:
        assert self._editor is not None
        keys = self._editor.keySequence()
        if keys.isEmpty():
            self._note.setText("Press the keys you want to use first.")
            return
        try:
            self.shortcuts.set(keys)
        except ShortcutError as error:
            QMessageBox.warning(self, "Capture Shortcut", str(error))
            return
        self.accept()

    def _remove(self) -> None:
        try:
            self.shortcuts.remove()
        except ShortcutError as error:
            QMessageBox.warning(self, "Capture Shortcut", str(error))
            return
        self.accept()
