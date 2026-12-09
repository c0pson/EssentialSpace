"""Toolbar path bar, like Dolphin's: "› All notes › Note title", turning into a search field."""
from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPalette
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QStackedLayout,
    QToolButton,
    QWidget,
)

from frontend.qt.resources import theme_icon


class _Crumbs(QFrame):
    """Rounded, slightly raised background, read from the palette at paint time."""

    clicked = Signal()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.palette().color(QPalette.ColorRole.AlternateBase))
        painter.drawRoundedRect(QRectF(self.rect()), 4, 4)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()  # click on empty space: start searching, like Dolphin's editable path


class LocationBar(QWidget):
    rootClicked = Signal()            # "All notes" crumb: all notes, back to the list
    filterClicked = Signal()          # "Open" / "Done" crumb: back to that list
    searchChanged = Signal(str)       # debounced
    searchOpened = Signal()
    searchClosed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # breadcrumb page
        self._crumbs = _Crumbs()
        self._crumbs.clicked.connect(self.open_search)
        self._root = self._crumb_button("All notes")
        self._root.clicked.connect(self.rootClicked)
        self._filter = self._crumb_button()
        self._filter.clicked.connect(self.filterClicked)
        # The current page: a label, so it stays left-aligned and elides (tool buttons centre their text).
        self._leaf = QLabel()
        self._leaf.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._leaf.setContentsMargins(5, 0, 0, 0)
        self._filter_chevron, self._leaf_chevron = self._chevron(), self._chevron()

        row = QHBoxLayout(self._crumbs)
        row.setContentsMargins(6, 2, 4, 2)
        row.setSpacing(0)
        row.addWidget(self._chevron())
        row.addWidget(self._root)
        row.addWidget(self._filter_chevron)
        row.addWidget(self._filter)
        row.addWidget(self._leaf_chevron)
        row.addWidget(self._leaf, stretch=1)
        row.addStretch(0)  # keeps the crumbs left-aligned while the leaf is hidden

        # search page
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search notes…")
        self._search.setClearButtonEnabled(True)
        self._search.addAction(theme_icon("edit-find", QIcon.ThemeIcon.EditFind),
                               QLineEdit.ActionPosition.LeadingPosition)
        self._search.installEventFilter(self)
        self._debounce = QTimer(self, singleShot=True, interval=250)
        self._debounce.timeout.connect(lambda: self.searchChanged.emit(self.search_text()))
        self._search.textChanged.connect(self._debounce.start)

        self._stack = QStackedLayout(self)
        self._stack.addWidget(self._crumbs)
        self._stack.addWidget(self._search)

        height = self._search.sizeHint().height()
        self._crumbs.setFixedHeight(height)
        self.setFixedHeight(height)
        self.set_path()
        self._leaf.installEventFilter(self)  # re-elide whenever its width changes (after setup)

    @staticmethod
    def _crumb_button(text: str = "") -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.setAutoRaise(True)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    @staticmethod
    def _chevron() -> QLabel:
        chevron = QLabel("›")
        chevron.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        chevron.setContentsMargins(4, 0, 4, 0)
        return chevron

    def set_path(self, filter_name: str | None = None, leaf: str | None = None) -> None:
        """All notes › [filter_name] › [leaf]; the last crumb is bold, like Dolphin."""
        self._filter.setText(filter_name or "")
        self._filter_chevron.setVisible(bool(filter_name))
        self._filter.setVisible(bool(filter_name))
        self._leaf_chevron.setVisible(bool(leaf))
        self._leaf.setVisible(bool(leaf))
        self._leaf_text = leaf or ""
        self._elide_leaf()
        self._leaf.setToolTip(leaf or "")
        last = self._leaf if leaf else self._filter if filter_name else self._root
        for crumb in (self._root, self._filter, self._leaf):
            font = crumb.font()
            font.setBold(crumb is last)
            crumb.setFont(font)

    def _elide_leaf(self) -> None:
        text = getattr(self, "_leaf_text", "")
        width = max(0, self._leaf.width() - 8)
        self._leaf.setText(self._leaf.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width) if width else text)

    def is_searching(self) -> bool:
        return self._stack.currentWidget() is self._search

    def search_text(self) -> str:
        return self._search.text().strip() if self.is_searching() else ""

    def open_search(self) -> None:
        self._stack.setCurrentWidget(self._search)
        self._search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._search.selectAll()
        self.searchOpened.emit()

    def close_search(self) -> None:
        if not self.is_searching():
            return
        had_text = bool(self._search.text())
        self._search.clear()
        self._debounce.stop()
        self._stack.setCurrentWidget(self._crumbs)
        if had_text:
            self.searchChanged.emit("")
        self.searchClosed.emit()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._leaf and event.type() == QEvent.Type.Resize:
            self._elide_leaf()
        if watched is self._search:
            if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.close_search()
                return True
            if event.type() == QEvent.Type.FocusOut and not self._search.text():
                QTimer.singleShot(0, self.close_search)  # empty search loses focus: back to the path
        return super().eventFilter(watched, event)
