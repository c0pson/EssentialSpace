"""Full view of one note: screenshot, rendered note, plain-text editor and done toggle."""
from dataclasses import replace

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPalette, QPixmap, QTextBlockFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from backend.database.database import StoredNote
from frontend.qt.resources import theme_icon
from frontend.qt.widgets.small_note import format_date, full_date, note_title


class FittedImage(QLabel):
    """An image scaled to fit the label, keeping its proportions; rescales on resize."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._pixmap = QPixmap()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def set_pixmap(self, pixmap: QPixmap) -> None:
        self._pixmap = pixmap
        self._rescale()

    def has_image(self) -> bool:
        return not self._pixmap.isNull()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self) -> None:
        if self._pixmap.isNull():
            self.clear()
            return
        ratio = self.devicePixelRatioF()
        scaled = self._pixmap.scaled(
            self.size() * ratio, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        scaled.setDevicePixelRatio(ratio)
        self.setPixmap(scaled)


class ScreenshotView(FittedImage):
    """The note's screenshot; double-click opens it in its own window."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumHeight(80)
        self.setToolTip("Double-click to open in a window")

    def set_png(self, data: bytes | None) -> None:
        pixmap = QPixmap()
        if data:
            pixmap.loadFromData(data, "PNG")
        self.set_pixmap(pixmap)

    def mouseDoubleClickEvent(self, event) -> None:
        if self.has_image():
            _ScreenshotDialog(self._pixmap, self.window()).exec()


class _ScreenshotDialog(QDialog):
    """The screenshot fitted to the window, whatever size the window is."""

    def __init__(self, pixmap: QPixmap, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Screenshot")
        image = FittedImage()
        image.set_pixmap(pixmap)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(image)

        # Open at the screenshot's own shape, as large as fits in 90% of the screen (never upscaled).
        available = (parent.screen() if parent else self.screen()).availableSize() * 0.9
        size = pixmap.deviceIndependentSize().toSize()
        if size.width() > available.width() or size.height() > available.height():
            size = size.scaled(available, Qt.AspectRatioMode.KeepAspectRatio)
        self.resize(size)


class FullNote(QWidget):
    """Shows a note with Edit / Save / Cancel / Done buttons; the window adds keyboard shortcuts."""

    backRequested = Signal()           # the Back button: return to the list
    saveRequested = Signal(int, str)   # note_id, new text
    doneToggled = Signal(int, bool)    # note_id, done
    editingChanged = Signal(bool)
    dirtyChanged = Signal(bool)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._note: StoredNote | None = None
        self._dirty = False

        self._create_actions()

        # header: Back, date / tag, and the action buttons
        self._meta = QLabel()
        self._meta.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        self._meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        header = QHBoxLayout()
        header.setContentsMargins(4, 4, 4, 4)
        header.setSpacing(4)
        header.addWidget(self._tool_button(self.back_action))
        header.addSpacing(6)
        header.addWidget(self._meta, stretch=1)
        for action in (self.edit_action, self.save_action, self.cancel_action, self.done_action):
            header.addWidget(self._tool_button(action))

        # body: screenshot above, note (viewer or editor) below, resizable
        self._screenshot = ScreenshotView()

        self._viewer = QTextBrowser()
        self._viewer.setOpenExternalLinks(True)
        self._editor = QPlainTextEdit()
        self._editor.setTabChangesFocus(False)
        self._editor.textChanged.connect(self._on_text_changed)
        self._editor.installEventFilter(self)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._viewer)
        self._stack.addWidget(self._editor)

        self._splitter = QSplitter(Qt.Orientation.Vertical)
        self._splitter.addWidget(self._screenshot)
        self._splitter.addWidget(self._stack)
        self._splitter.setStretchFactor(0, 2)
        self._splitter.setStretchFactor(1, 3)
        self._splitter.setChildrenCollapsible(True)
        self._splitter.setSizes([400, 600])  # the screenshot's size hint is 0, so give a starting split

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(header)
        layout.addWidget(self._splitter, stretch=1)

        self._update_actions()

    def _create_actions(self) -> None:
        self.back_action = QAction(
            theme_icon("go-previous", QIcon.ThemeIcon.GoPrevious, QStyle.StandardPixmap.SP_ArrowBack), "Back", self)
        self.back_action.setToolTip("Back to the notes (Backspace)")
        self.back_action.triggered.connect(self.backRequested)

        self.edit_action = QAction(theme_icon("document-edit", QIcon.ThemeIcon.InsertText, QStyle.StandardPixmap.SP_FileDialogDetailedView), "&Edit Note", self)
        self.edit_action.setIconText("Edit")
        self.edit_action.triggered.connect(self.start_edit)

        self.save_action = QAction(
            theme_icon("document-save", QIcon.ThemeIcon.DocumentSave, QStyle.StandardPixmap.SP_DialogSaveButton),
            "&Save", self,
        )
        self.save_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_action.triggered.connect(self.save)

        self.cancel_action = QAction(
            theme_icon("dialog-cancel", QStyle.StandardPixmap.SP_DialogCancelButton), "&Cancel Editing", self
        )
        self.cancel_action.setIconText("Cancel")
        self.cancel_action.setToolTip("Cancel editing (Esc)")
        self.cancel_action.triggered.connect(self.cancel_edit)

        self.done_action = QAction(
            theme_icon("checkmark", QStyle.StandardPixmap.SP_DialogApplyButton), "Mark as &Done", self
        )
        self.done_action.setIconText("Done")
        self.done_action.setCheckable(True)
        self.done_action.triggered.connect(self._on_done_triggered)

    @staticmethod
    def _tool_button(action: QAction) -> QToolButton:
        button = QToolButton()
        button.setDefaultAction(action)  # follows the action's text, icon, enabled and checked state…
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setAutoRaise(True)
        # …but not its visibility (toolbars do that, lone buttons don't): Save / Cancel only while editing.
        action.changed.connect(lambda: button.setVisible(action.isVisible()))
        if not action.isVisible():
            button.hide()  # (never show() it here: it has no parent yet and would open as a window)
        return button

    # -- public API --------------------------------------------------------

    def note(self) -> StoredNote | None:
        return self._note

    def note_id(self) -> int | None:
        return self._note.id if self._note else None

    def title(self) -> str:
        return note_title(self._note.note) if self._note else ""

    def is_editing(self) -> bool:
        return self._stack.currentWidget() is self._editor

    def is_dirty(self) -> bool:
        return self._dirty

    def show_note(self, note: StoredNote) -> None:
        """Display a note (with its screenshot); leaves edit mode."""
        self._note = note
        self._screenshot.set_png(note.image_png)
        self._screenshot.setVisible(self._screenshot.has_image())
        self._render()
        self._leave_edit()

    def clear(self) -> None:
        self._note = None
        self._screenshot.set_png(None)
        self._viewer.clear()
        self._leave_edit()

    def set_done_state(self, done: bool) -> None:
        """Update the done flag without touching an edit in progress."""
        if self._note:
            self._note = replace(self._note, done=done)
            self._render_meta()
            self._update_actions()

    def mark_saved(self, text: str) -> None:
        """Called once the window has stored the edited text."""
        if self._note:
            self._note = replace(self._note, note=text)
            self._render()
        self._leave_edit()

    def start_edit(self) -> None:
        if not self._note or self.is_editing():
            return
        self._editor.blockSignals(True)
        self._editor.setPlainText(self._note.note)
        self._editor.blockSignals(False)
        self._stack.setCurrentWidget(self._editor)
        self._editor.setFocus()
        self._set_dirty(False)
        self._update_actions()
        self.editingChanged.emit(True)

    def save(self) -> None:
        if not self._note or not self.is_editing():
            return
        if self._dirty:
            self.saveRequested.emit(self._note.id, self._editor.toPlainText())
        else:
            self._leave_edit()

    def cancel_edit(self) -> None:
        """Leave edit mode, asking first if there are unsaved changes."""
        if self._dirty:
            answer = QMessageBox.question(
                self, "Discard Changes", "Discard your changes to this note?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Discard:
                return
        self._leave_edit()

    def discard_edit(self) -> None:
        """Leave edit mode without asking."""
        self._leave_edit()

    # -- internals ---------------------------------------------------------

    def _render(self) -> None:
        if not self._note:
            return
        self._viewer.setMarkdown(self._note.note)
        self._space_out(self._viewer.document())
        self._render_meta()
        self._update_actions()

    def _space_out(self, document: QTextDocument) -> None:
        """Room around headings and a calmer line height (Markdown import leaves them tight)."""
        size = self._viewer.font().pointSizeF()
        size = size if size > 0 else 10.0
        document.setDocumentMargin(14)
        block = document.begin()
        first = True
        while block.isValid():
            fmt = block.blockFormat()
            if fmt.headingLevel():
                fmt.setTopMargin(0 if first else size * 1.6)
                fmt.setBottomMargin(size * 0.9)
            else:
                fmt.setLineHeight(135.0, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            QTextCursor(block).setBlockFormat(fmt)
            first = False
            block = block.next()

    def _render_meta(self) -> None:
        if self._note:
            self._meta.setToolTip(full_date(self._note.created_at))
            parts = [format_date(self._note)]
            if self._note.tag:
                parts.append(f"#{self._note.tag}")
            if self._note.done:
                parts.append("Done")
            self._meta.setText("  ·  ".join(parts))

    def _leave_edit(self) -> None:
        was_editing = self.is_editing()
        self._stack.setCurrentWidget(self._viewer)
        self._set_dirty(False)
        self._update_actions()
        if was_editing:
            self.editingChanged.emit(False)

    def _set_dirty(self, dirty: bool) -> None:
        if dirty != self._dirty:
            self._dirty = dirty
            self.dirtyChanged.emit(dirty)
            self._update_actions()

    def _on_text_changed(self) -> None:
        if self._note and self.is_editing():
            self._set_dirty(self._editor.toPlainText() != self._note.note)

    def _on_done_triggered(self, checked: bool) -> None:
        if self._note:
            self.set_done_state(checked)
            self.doneToggled.emit(self._note.id, checked)

    def _update_actions(self) -> None:
        has_note = self._note is not None
        editing = self.is_editing()
        self.edit_action.setEnabled(has_note and not editing)
        self.edit_action.setVisible(not editing)
        self.save_action.setEnabled(editing and self._dirty)
        self.save_action.setVisible(editing)
        self.cancel_action.setEnabled(editing)
        self.cancel_action.setVisible(editing)
        self.done_action.setEnabled(has_note)
        self.done_action.setChecked(bool(self._note and self._note.done))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._editor and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.cancel_edit()
            return True
        return super().eventFilter(watched, event)
