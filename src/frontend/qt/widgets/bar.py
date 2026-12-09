"""Left panel, like Dolphin's Places: All notes / Open / Done, then the tags, with counts.

Icons are painted from the palette at draw time, so they follow the theme (and light/dark
switches) on every platform: a list for All notes, an empty ring for Open, a filled check
for Done (the same badge done tiles carry) and a coloured dot per tag.
"""
import zlib

from PySide6.QtCore import QModelIndex, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from frontend.qt.resources import accent

KIND_ROLE = Qt.ItemDataRole.UserRole + 1   # "all" | "open" | "done" | "tag" | "separator" | "header"
KEY_ROLE = Qt.ItemDataRole.UserRole + 2    # filter key: "all", "open", "done" or "tag:<name>"
COUNT_ROLE = Qt.ItemDataRole.UserRole + 3

STATUS_PLACES = [("all", "All notes"), ("open", "Open"), ("done", "Done")]
DONE_BY_KEY: dict[str, bool | None] = {"all": None, "open": False, "done": True}


_TAG_HUES = 12  # evenly spaced, so two tags never get near-identical colours unless they collide exactly


def tag_color(tag: str) -> QColor:
    """A stable colour per tag (crc32, not hash(): that changes between runs)."""
    return QColor.fromHslF((zlib.crc32(tag.encode()) % _TAG_HUES) / _TAG_HUES, 0.50, 0.58)


class _PlaceDelegate(QStyledItemDelegate):
    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        kind = index.data(KIND_ROLE)
        if kind == "separator":
            return QSize(160, 13)
        if kind == "header":
            return QSize(160, option.fontMetrics.height() + 8)
        return QSize(160, option.fontMetrics.height() + 12)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        palette, kind = option.palette, index.data(KIND_ROLE)
        rect = QRect(option.rect).adjusted(4, 1, -4, -1)
        text_color = palette.color(QPalette.ColorRole.WindowText)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if kind == "separator":
            line = QColor(text_color)
            line.setAlphaF(0.15)
            painter.setPen(QPen(line, 1))
            y = rect.center().y() + 0.5
            painter.drawLine(QPointF(rect.left() + 6, y), QPointF(rect.right() - 6, y))
            painter.restore()
            return
        if kind == "header":
            painter.setPen(palette.color(QPalette.ColorRole.PlaceholderText))
            painter.drawText(rect.adjusted(6, 0, 0, 0), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft,
                             index.data(Qt.ItemDataRole.DisplayRole))
            painter.restore()
            return

        # selection / hover: drawn by the platform style, like any other list
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, option.widget)
        color = accent(option.widget) if option.widget else palette.color(QPalette.ColorRole.Highlight)
        if option.state & QStyle.StateFlag.State_Selected:
            text_color = palette.color(QPalette.ColorRole.HighlightedText)

        size = option.fontMetrics.height()
        icon = QRectF(rect.left() + 8, rect.center().y() - size / 2 + 1, size, size)
        self._paint_icon(painter, icon, kind, index.data(Qt.ItemDataRole.DisplayRole), text_color, color, palette)

        count = str(index.data(COUNT_ROLE) or 0)
        count_width = option.fontMetrics.horizontalAdvance(count) + 8
        text_rect = QRect(int(icon.right()) + 9, rect.top(), rect.width() - size - 26 - count_width, rect.height())
        painter.setPen(text_color)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         option.fontMetrics.elidedText(index.data(Qt.ItemDataRole.DisplayRole),
                                                       Qt.TextElideMode.ElideRight, text_rect.width()))
        painter.setPen(palette.color(QPalette.ColorRole.PlaceholderText))
        painter.drawText(QRect(rect.right() - count_width - 4, rect.top(), count_width, rect.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, count)
        painter.restore()

    @staticmethod
    def _paint_icon(painter: QPainter, box: QRectF, kind: str, label: str, text: QColor, color: QColor,
                    palette: QPalette) -> None:
        centre, radius = box.center(), box.width() * 0.42
        pen = QPen(text, max(1.4, box.width() / 11))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        if kind == "all":  # bulleted list
            painter.setPen(pen)
            for row in (-1, 0, 1):
                y = centre.y() + row * box.height() * 0.28
                painter.drawPoint(QPointF(box.left() + box.width() * 0.18, y))
                painter.drawLine(QPointF(box.left() + box.width() * 0.38, y), QPointF(box.right() - 1, y))
        elif kind == "open":  # empty ring: still to do
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(centre, radius, radius)
        elif kind == "done":  # filled accent circle with a check
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(centre, radius + 0.5, radius + 0.5)
            check = QPen(palette.color(QPalette.ColorRole.HighlightedText), max(1.5, box.width() / 9))
            check.setCapStyle(Qt.PenCapStyle.RoundCap)
            check.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(check)
            r = radius
            painter.drawPolyline([centre + QPointF(-r * 0.45, 0), centre + QPointF(-r * 0.12, r * 0.33),
                                  centre + QPointF(r * 0.48, -r * 0.33)])
        elif kind == "tag":  # coloured dot
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tag_color(label))
            painter.drawEllipse(centre, radius * 0.62, radius * 0.62)


class PlacesBar(QWidget):
    filterChanged = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)

        header = QLabel("Notes")
        header.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        header.setContentsMargins(10, 6, 0, 2)

        self._list = QListWidget()
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.viewport().setBackgroundRole(QPalette.ColorRole.Window)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setMouseTracking(True)
        self._list.setItemDelegate(_PlaceDelegate(self._list))
        self._wanted: str | None = None  # a tag filter asked for before the tags were loaded
        for key, label in STATUS_PLACES:
            self._list.addItem(self._item(key, label, key))
        self._list.setCurrentRow(0)
        self._list.currentItemChanged.connect(lambda *_: self.filterChanged.emit())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        layout.addWidget(self._list, stretch=1)

        self.setMinimumWidth(140)

    @staticmethod
    def _item(kind: str, label: str, key: str | None = None) -> QListWidgetItem:
        item = QListWidgetItem(label)
        item.setData(KIND_ROLE, kind)
        item.setData(KEY_ROLE, key)
        if key is None:  # separator / header: not selectable, skipped by the keyboard
            item.setFlags(Qt.ItemFlag.NoItemFlags)
        return item

    # -- the current filter ------------------------------------------------------

    def filter_key(self) -> str:
        item = self._list.currentItem()
        return item.data(KEY_ROLE) if item and item.data(KEY_ROLE) else "all"

    def set_filter_key(self, key: str) -> bool:
        """Select a place by key; False (and All notes) if it doesn't exist (yet).

        A tag that isn't listed yet is remembered and selected once set_tags() brings it,
        e.g. the filter restored at startup before the tags were loaded.
        """
        for row in range(self._list.count()):
            if self._list.item(row).data(KEY_ROLE) == key:
                self._wanted = None
                self._list.setCurrentRow(row)
                return True
        self._wanted = key if key.startswith("tag:") else None
        self._list.setCurrentRow(0)
        return False

    def is_all(self) -> bool:
        return self.filter_key() == "all"

    def done_filter(self) -> bool | None:
        return DONE_BY_KEY.get(self.filter_key())

    def tag_filter(self) -> str | None:
        key = self.filter_key()
        return key.removeprefix("tag:") if key.startswith("tag:") else None

    def filter_name(self) -> str:
        item = self._list.currentItem()
        return item.text() if item and item.data(KEY_ROLE) else "All notes"

    # -- contents ------------------------------------------------------------------

    def set_counts(self, total: int, open_count: int, done: int) -> None:
        for row, count in enumerate((total, open_count, done)):
            self._list.item(row).setData(COUNT_ROLE, count)

    def set_tags(self, tags: list[tuple[str, int]]) -> bool:
        """Rebuild the tag list. Returns True if that changed the selection (the selected tag is gone,
        or a remembered one arrived); no filterChanged is emitted, the caller is already reloading."""
        current = self.filter_key()
        target = self._wanted or current
        self._list.blockSignals(True)
        while self._list.count() > len(STATUS_PLACES):
            self._list.takeItem(self._list.count() - 1)
        if tags:
            self._list.addItem(self._item("separator", ""))
            self._list.addItem(self._item("header", "Tags"))
            for tag, count in tags:
                item = self._item("tag", tag, f"tag:{tag}")
                item.setData(COUNT_ROLE, count)
                self._list.addItem(item)
        wanted = self._wanted
        if not self.set_filter_key(target):
            # Only a tag that was asked for before it existed keeps waiting; one that just
            # disappeared from under the selection is dropped (set_filter_key remembered it).
            self._wanted = wanted
        self._list.blockSignals(False)
        self._list.viewport().update()
        return self.filter_key() != current
