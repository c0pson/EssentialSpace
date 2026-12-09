"""Small note tile for the grid (Dolphin icon-view style), plus text helpers."""
from datetime import datetime
import re

from PySide6.QtCore import QDate, QLocale, QTime, QModelIndex, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from backend.database.database import StoredNote
from frontend.qt.resources import accent, mix

_MARKDOWN_PREFIX = re.compile(r"^\s*(#{1,6}\s+|[-*+]\s+|\d+\.\s+|>\s*)+")
_MARKDOWN_INLINE = re.compile(r"[*_`~]+")

NOTE_ROLE = Qt.ItemDataRole.UserRole + 1   # StoredNote
THUMB_ROLE = Qt.ItemDataRole.UserRole + 2  # QPixmap, pre-scaled to the delegate's thumb_size


def _plain(line: str) -> str:
    return _MARKDOWN_INLINE.sub("", _MARKDOWN_PREFIX.sub("", line)).strip()


def note_title(text: str) -> str:
    """First non-empty line of a Markdown note, without Markdown markup."""
    for line in text.splitlines():
        if title := _plain(line):
            return title
    return "Untitled note"


def full_date(when: datetime) -> str:
    """Locale date and time joined by "at", e.g. 21/11/2026 at 20:20."""
    locale = QLocale()
    date = locale.toString(QDate(when.year, when.month, when.day), QLocale.FormatType.ShortFormat)
    time = locale.toString(QTime(when.hour, when.minute), QLocale.FormatType.ShortFormat)
    return f"{date} at {time}"


def format_date(note: StoredNote, now: datetime | None = None) -> str:
    """Relative while recent (Just now, 5 minutes ago, Today at 20:20, Yesterday at 20:20,
    3 days ago); the full date after a week."""
    when, now = note.created_at, now or datetime.now()
    seconds = (now - when).total_seconds()
    if seconds < 0:  # clock changes, imported notes
        return full_date(when)
    if seconds < 60:
        return "Just now"
    if seconds < 3600:
        minutes = int(seconds // 60)
        return f"{minutes} minute{'s' * (minutes != 1)} ago"
    time = QLocale().toString(QTime(when.hour, when.minute), QLocale.FormatType.ShortFormat)
    days = (now.date() - when.date()).days
    if days == 0:
        return f"Today at {time}"
    if days == 1:
        return f"Yesterday at {time}"
    if days < 7:
        return f"{days} days ago"
    return full_date(when)


def _two_lines(metrics: QFontMetrics, text: str, width: int) -> list[str]:
    """Word-wrap into at most two lines, eliding the second."""
    words, first = text.split(), ""
    while words and metrics.horizontalAdvance(f"{first} {words[0]}".strip()) <= width:
        first = f"{first} {words.pop(0)}".strip()
    if not first:  # a single word wider than the tile
        return [metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)]
    rest = " ".join(words)
    return [first, metrics.elidedText(rest, Qt.TextElideMode.ElideRight, width)] if rest else [first]


class SmallNote(QStyledItemDelegate):
    """Paints one note as a tile: screenshot thumbnail, title below, done badge."""

    _PAD = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.thumb_size = QSize(150, 100)  # changed by the grid's zoom
    _RADIUS = 6.0
    _SELECTION_OPACITY = 0.45  # of the style's selection fill

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        lines = option.fontMetrics.lineSpacing() * 2
        return QSize(self.thumb_size.width() + 2 * self._PAD + 16,
                     self.thumb_size.height() + lines + 3 * self._PAD)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        note: StoredNote | None = index.data(NOTE_ROLE)
        if note is None:
            return
        palette = option.palette
        color = accent(option.widget) if option.widget else palette.color(QPalette.ColorRole.Highlight)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # selection / hover: drawn by the platform style (Breeze, Windows, macOS…), but toned
        # down, since some styles fill a selected tile almost solidly with the accent
        tile = QRectF(option.rect).adjusted(2, 2, -2, -2)
        style = option.widget.style() if option.widget else QApplication.style()
        painter.setOpacity(self._SELECTION_OPACITY if selected else 1.0)
        style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, option.widget)
        painter.setOpacity(1.0)

        # thumbnail, centred in its box
        box = QRect(0, 0, self.thumb_size.width(), self.thumb_size.height())
        box.moveCenter(option.rect.center())
        box.moveTop(option.rect.top() + self._PAD)
        pixmap: QPixmap | None = index.data(THUMB_ROLE)
        if pixmap is not None and not pixmap.isNull():
            size = pixmap.deviceIndependentSize().toSize()
            target = QRect(0, 0, size.width(), size.height())
            target.moveCenter(box.center())
            target.moveBottom(box.bottom())  # sit on a common baseline
        else:
            target = box
        path = QPainterPath()
        path.addRoundedRect(QRectF(target), 4, 4)
        if pixmap is not None and not pixmap.isNull():
            painter.setClipPath(path)
            painter.drawPixmap(target, pixmap)
            painter.setClipping(False)
        else:
            painter.fillPath(path, palette.color(QPalette.ColorRole.AlternateBase))
        painter.setPen(QPen(palette.color(QPalette.ColorRole.Mid), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        if note.done:
            self._paint_done_badge(painter, QPointF(target.right() - 4, target.bottom() - 4), color, palette)

        # title, two lines max, centred
        font = option.font
        font.setStrikeOut(note.done)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        text_width = int(tile.width()) - 2 * self._PAD
        # The toned-down selection is light enough for the normal text colour.
        text_color = palette.color(QPalette.ColorRole.Text)
        if note.done:  # faded text, not PlaceholderText: some schemes make that a low-contrast hue
            text_color = mix(text_color, palette.color(QPalette.ColorRole.Base), 0.45)
        painter.setPen(text_color)
        y = box.bottom() + self._PAD
        for line in _two_lines(metrics, note_title(note.note), text_width):
            painter.drawText(QRect(int(tile.left()) + self._PAD, y, text_width, metrics.lineSpacing()),
                             Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, line)
            y += metrics.lineSpacing()
        painter.restore()

    @staticmethod
    def _paint_done_badge(painter: QPainter, corner: QPointF, color: QColor, palette: QPalette) -> None:
        radius = 11.0
        centre = corner - QPointF(radius, radius) + QPointF(4, 4)
        painter.setPen(QPen(palette.color(QPalette.ColorRole.Base), 2))
        painter.setBrush(color)
        painter.drawEllipse(centre, radius, radius)
        pen = QPen(palette.color(QPalette.ColorRole.HighlightedText), 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline([centre + QPointF(-5, 0), centre + QPointF(-1.5, 3.5), centre + QPointF(5, -3.5)])
