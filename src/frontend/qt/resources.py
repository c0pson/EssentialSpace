"""Icons and colours shared by the GUI, resolved from the platform theme."""
import sys

from PySide6.QtCore import QLineF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QStyle, QWidget

from frontend.assets import LOGO_ICO, LOGO_PNG


def app_icon() -> QIcon:
    """The logo: window, taskbar and launcher icon, and the picture inside the app."""
    return QIcon(str(LOGO_ICO if sys.platform == "win32" and LOGO_ICO.exists() else LOGO_PNG))


def theme_icon(name: str, *fallbacks: QIcon.ThemeIcon | QStyle.StandardPixmap) -> QIcon:
    """Icon from the desktop theme (Breeze on KDE), else the first fallback that exists.

    QIcon.ThemeIcon fallbacks map to native icons on Windows and macOS;
    QStyle.StandardPixmap fallbacks are drawn by the current style everywhere.
    """
    icon = QIcon.fromTheme(name)
    for fallback in fallbacks:
        if not icon.isNull():
            break
        if isinstance(fallback, QIcon.ThemeIcon):
            icon = QIcon.fromTheme(fallback)
        else:
            icon = QApplication.style().standardIcon(fallback)
    return icon


def menu_icon(widget: QWidget) -> QIcon:
    """Hamburger icon: the theme's own where it has one (Breeze), else three drawn lines."""
    icon = QIcon.fromTheme("application-menu")
    if not icon.isNull():
        return icon
    color = widget.palette().color(QPalette.ColorRole.ButtonText)
    icon = QIcon()
    for size in (16, 22, 32, 48):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(color, max(1.5, size / 11), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        margin = size * 0.2
        for y in (0.3, 0.5, 0.7):
            painter.drawLine(QLineF(margin, size * y, size - margin, size * y))
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def accent(widget: QWidget) -> QColor:
    """The theme's accent colour, read at use time.

    Highlight rather than QPalette.Accent: KDE puts its accent in Highlight and
    does not always provide Accent (Qt then falls back to a stock blue), while
    on Windows and macOS Highlight follows the system accent as well.
    """
    return widget.palette().color(QPalette.ColorRole.Highlight)


def mix(a: QColor, b: QColor, amount: float) -> QColor:
    """Blend b into a; amount 0 gives a, 1 gives b."""
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * amount,
        a.greenF() + (b.greenF() - a.greenF()) * amount,
        a.blueF() + (b.blueF() - a.blueF()) * amount,
    )
