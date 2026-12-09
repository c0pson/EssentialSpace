"""Grid of note tiles, the main view (like Dolphin's icon view)."""
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QListView,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QWidget,
)

from backend.database.database import StoredNote
from frontend.qt.widgets.placeholder import Placeholder
from frontend.qt.widgets.small_note import NOTE_ROLE, THUMB_ROLE, SmallNote


# Thumbnail widths for each zoom step (3:2 boxes), like Dolphin's icon sizes.
ZOOM_WIDTHS = [72, 96, 120, 150, 190, 240, 300]
DEFAULT_ZOOM = 3


class NoteGrid(QStackedWidget):
    selectionChanged = Signal(object)                  # note id or None
    zoomChanged = Signal(int)                          # zoom step
    noteActivated = Signal(int)                        # double-click / Enter
    contextMenuRequested = Signal(object, QPoint)      # note id (or None for empty space), global pos

    def __init__(self, thumbnail_loader: Callable[[int], bytes | None], parent: QWidget | None = None):
        super().__init__(parent)
        self._load_thumbnail = thumbnail_loader
        self._originals: dict[int, QPixmap] = {}   # decoded thumbnails, full stored size
        self._thumbnails: dict[int, QPixmap] = {}  # scaled for the current zoom
        self._zoom = DEFAULT_ZOOM

        self._list = QListWidget()
        self._list.setViewMode(QListView.ViewMode.IconMode)
        self._list.setResizeMode(QListView.ResizeMode.Adjust)
        self._list.setMovement(QListView.Movement.Static)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setSpacing(6)
        self._list.setMouseTracking(True)  # hover highlight
        self._list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._delegate = SmallNote(self._list)
        self._list.setItemDelegate(self._delegate)
        self._list.viewport().installEventFilter(self)  # Ctrl+wheel zoom, click on empty space

        # itemSelectionChanged, not currentItemChanged: that one fires before the item is
        # selected, so listeners saw "nothing selected" and greyed out the note actions.
        self._list.itemSelectionChanged.connect(lambda: self.selectionChanged.emit(self.selected_id()))
        self._list.itemActivated.connect(lambda item: self.noteActivated.emit(item.data(NOTE_ROLE).id))
        self._list.customContextMenuRequested.connect(self._on_context_menu)

        self._empty = Placeholder()

        self.addWidget(self._list)
        self.addWidget(self._empty)

    def set_notes(self, notes: list[StoredNote], selected_id: int | None = None, *,
                  empty_title: str = "No notes", empty_hint: str = "") -> None:
        previous = self.selected_id()
        self._list.blockSignals(True)
        self._list.clear()
        for note in notes:
            item = QListWidgetItem()
            item.setData(NOTE_ROLE, note)
            item.setData(THUMB_ROLE, self._thumbnail(note.id))
            item.setToolTip(note.note[:300])
            self._list.addItem(item)
        self._list.blockSignals(False)

        self._empty.set_text(empty_title, empty_hint)
        self.setCurrentWidget(self._list if notes else self._empty)
        self.select(selected_id)
        if self.selected_id() != previous:
            self.selectionChanged.emit(self.selected_id())

    def select(self, note_id: int | None) -> None:
        for row in range(self._list.count()):
            item = self._list.item(row)
            if item.data(NOTE_ROLE).id == note_id:
                self._list.setCurrentItem(item)
                self._list.scrollToItem(item)
                return
        self._list.setCurrentItem(None)
        self._list.clearSelection()

    def selected_id(self) -> int | None:
        item = self._list.currentItem()
        return item.data(NOTE_ROLE).id if item and item.isSelected() else None

    def selected_note(self) -> StoredNote | None:
        item = self._list.currentItem()
        return item.data(NOTE_ROLE) if item and item.isSelected() else None

    def thumbnail(self, note_id: int) -> QPixmap | None:
        return self._thumbnail(note_id)

    def forget(self, note_id: int) -> None:
        self._thumbnails.pop(note_id, None)
        self._originals.pop(note_id, None)

    # -- zoom ------------------------------------------------------------------

    def zoom(self) -> int:
        return self._zoom

    def set_zoom(self, step: int) -> None:
        step = max(0, min(step, len(ZOOM_WIDTHS) - 1))
        if step == self._zoom and self._delegate.thumb_size.width() == ZOOM_WIDTHS[step]:
            return
        self._zoom = step
        width = ZOOM_WIDTHS[step]
        self._delegate.thumb_size = QSize(width, width * 2 // 3)
        self._thumbnails.clear()
        for row in range(self._list.count()):
            item = self._list.item(row)
            item.setData(THUMB_ROLE, self._thumbnail(item.data(NOTE_ROLE).id))
        self._list.doItemsLayout()
        if (item := self._list.currentItem()) is not None:
            self._list.scrollToItem(item)
        self.zoomChanged.emit(step)

    def zoom_in(self) -> None:
        self.set_zoom(self._zoom + 1)

    def zoom_out(self) -> None:
        self.set_zoom(self._zoom - 1)

    def can_zoom_in(self) -> bool:
        return self._zoom < len(ZOOM_WIDTHS) - 1

    def can_zoom_out(self) -> bool:
        return self._zoom > 0

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (event.type() == QEvent.Type.Wheel and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            delta = event.angleDelta().y()
            if delta:
                self.zoom_in() if delta > 0 else self.zoom_out()
            return True
        # A press on empty space clears the selection (Qt keeps it; file managers don't).
        if event.type() == QEvent.Type.MouseButtonPress and not self._list.indexAt(event.position().toPoint()).isValid():
            self.select(None)
        return super().eventFilter(watched, event)

    def focus_view(self) -> None:
        self._list.setFocus(Qt.FocusReason.OtherFocusReason)

    def _thumbnail(self, note_id: int) -> QPixmap | None:
        if note_id not in self._thumbnails:
            original = self._original(note_id)
            if original is None:
                return None
            ratio = self.devicePixelRatioF()
            pixmap = original.scaled(self._delegate.thumb_size * ratio, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            pixmap.setDevicePixelRatio(ratio)
            self._thumbnails[note_id] = pixmap
        return self._thumbnails[note_id]

    def _original(self, note_id: int) -> QPixmap | None:
        if note_id not in self._originals:
            data = self._load_thumbnail(note_id)
            if not data:
                return None
            pixmap = QPixmap()
            pixmap.loadFromData(data)
            self._originals[note_id] = pixmap
        return self._originals[note_id]

    def thumbnail_original(self, note_id: int) -> QPixmap | None:
        """The stored thumbnail at full size, e.g. for the information panel."""
        return self._original(note_id)

    def _on_context_menu(self, pos: QPoint) -> None:
        item = self._list.itemAt(pos)
        if item is not None:
            self._list.setCurrentItem(item)
        self.contextMenuRequested.emit(item.data(NOTE_ROLE).id if item else None,
                                       self._list.viewport().mapToGlobal(pos))
