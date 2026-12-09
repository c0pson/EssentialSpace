"""First-run setup: Ollama check, model consent, then downloading behind a loading screen.

ensure_setup() is called before the app or the capture popup opens. When everything
is installed it returns at once without showing anything.
"""
from dataclasses import fields
import sys
import threading
import time

from PySide6.QtCore import QObject, QPropertyAnimation, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QFontDatabase, QGuiApplication, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from backend.agents.models import SOURCE, Model, Models
from backend.setup import (
    OLLAMA_DOWNLOAD_URL,
    ModelSetup,
    OllamaState,
    configured_models,
    model_url,
    ollama_install_commands,
    ollama_state,
)
from frontend.qt.resources import app_icon, theme_icon
from frontend.qt.widgets.busy_bar import BusyBar

# What each configured model is for, keyed by the Models field name.
MODEL_ROLES = {
    "vision": "Reads your screenshots",
    "note_generation": "Writes your notes",
    "matcher": "Checks the note fits the screenshot",
}
SOURCE_NAMES = {SOURCE.OLLAMA: "Ollama", SOURCE.HUGGING_FACE: "Hugging Face"}

# The first-run marker: which models the user agreed to download. Asking again only
# when the configuration names a model they haven't agreed to yet.
_ACCEPTED_KEY = "setup/acceptedModels"


def _settings() -> QSettings:
    return QSettings("EssentialSpace", "EssentialSpace")  # explicit: may run before app names are set


def accepted_models() -> set[str]:
    value = _settings().value(_ACCEPTED_KEY, [])
    return {value} if isinstance(value, str) else set(value or [])


def _remember_accepted(models: list[Model]) -> None:
    _settings().setValue(_ACCEPTED_KEY, sorted(accepted_models() | {m.name for m in models}))


def _needs_ollama(models: Models) -> bool:
    return any(model.source == SOURCE.OLLAMA for model in models)


def ensure_setup(force: bool = False) -> bool:
    """True when the models are ready (after setup if needed); False if the user quit setup.

    force: show the setup window even when everything is installed (essential-space --setup).
    """
    app = QApplication.instance() or QApplication(sys.argv)
    models = configured_models()
    ready = (not _needs_ollama(models) or ollama_state() is OllamaState.READY) and not ModelSetup(models).missing()
    if ready and not force:
        return True
    app.setWindowIcon(app_icon())  # type: ignore[attr-defined]
    return SetupDialog(models, force=force).exec() == QDialog.DialogCode.Accepted


class _Emitter(QObject):
    """Carries progress from the download thread to the GUI thread (queued signals)."""

    progress = Signal(str, str)
    finished = Signal()
    failed = Signal(str)


class _CommandLine(QWidget):
    """A terminal command in a read-only field with a Copy button."""

    def __init__(self, command: str, parent: QWidget | None = None):
        super().__init__(parent)
        field = QLineEdit(command)
        field.setReadOnly(True)
        field.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        field.setCursorPosition(0)
        copy = QToolButton()
        copy.setIcon(theme_icon("edit-copy", QIcon.ThemeIcon.EditCopy))
        copy.setText("Copy")
        copy.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        copy.setToolTip("Copy to clipboard")

        def copy_command() -> None:
            QGuiApplication.clipboard().setText(command)
            copy.setText("Copied")
            QTimer.singleShot(1500, lambda: copy.setText("Copy"))

        copy.clicked.connect(copy_command)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(field, stretch=1)
        row.addWidget(copy)


class SetupDialog(QDialog):
    # The loading screen stays up at least this long, so a quick check doesn't just flash past.
    MIN_LOADING_MS = 1500

    def __init__(self, models: Models, parent: QWidget | None = None, force: bool = False):
        super().__init__(parent)
        self.models = models
        self._force = force
        self._loading_started = 0.0
        self.setup = ModelSetup(models)
        self.setWindowTitle("EssentialSpace Setup")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(560, 400)

        self._pages = QStackedWidget()
        self._ollama_page = self._build_ollama_page()
        self._models_page = QWidget()  # rebuilt each time it's shown: install state changes
        self._loading_page = self._build_loading_page()
        self._error_page = self._build_error_page()
        for page in (self._ollama_page, self._models_page, self._loading_page, self._error_page):
            self._pages.addWidget(page)

        layout = QVBoxLayout(self)
        layout.addWidget(self._pages)

        self._emitter = _Emitter(self)
        self._emitter.progress.connect(self._on_progress)
        self._emitter.finished.connect(self._on_finished)
        self._emitter.failed.connect(self._on_failed)

        QTimer.singleShot(0, self._start)

    # -- flow ----------------------------------------------------------------

    def _start(self) -> None:
        if _needs_ollama(self.models) and (state := ollama_state()) is not OllamaState.READY:
            self._show_ollama_page(state)
        else:
            self._continue_to_models()

    def _continue_to_models(self) -> None:
        missing = self.setup.missing()
        if not missing and not self._force:
            self.accept()
        elif self._force and not {m.name for m in self.models} <= accepted_models():
            self._show_models_page()  # forced run without a recorded consent: ask, like a first run
        elif {m.name for m in missing} <= accepted_models():
            self._start_download()  # already agreed to these before; just fetch them again
        else:
            self._show_models_page()

    def _start_download(self) -> None:
        self._loading_started = time.monotonic()
        self._set_status("Checking models…", "")
        self._pages.setCurrentWidget(self._loading_page)

        def work() -> None:
            try:
                ModelSetup(self.models, report=self._emitter.progress.emit).run()
            except Exception as error:  # surfaced on the error page
                self._emitter.failed.emit(str(error))
            else:
                self._emitter.finished.emit()

        # Daemon: closing the window mid-download just ends the app; pulls resume next time.
        threading.Thread(target=work, name="model-setup", daemon=True).start()

    def _on_progress(self, message: str, detail: str) -> None:
        self._set_status(message, detail)

    def _on_finished(self) -> None:
        self._set_status("All set!", "")
        shown_ms = (time.monotonic() - self._loading_started) * 1000
        QTimer.singleShot(int(max(600, self.MIN_LOADING_MS - shown_ms)), self.accept)

    def _on_failed(self, message: str) -> None:
        self._error_text.setText(message)
        self._pages.setCurrentWidget(self._error_page)

    # -- pages ---------------------------------------------------------------

    def _header(self, title: str, text: str) -> QWidget:
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(48, 48))
        heading = QLabel(title)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        body = QLabel(text)
        body.setWordWrap(True)
        body.setTextFormat(Qt.TextFormat.RichText)
        body.setOpenExternalLinks(True)

        titles = QVBoxLayout()
        titles.setSpacing(4)
        titles.addWidget(heading)
        titles.addWidget(body)
        header = QWidget()
        row = QHBoxLayout(header)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)
        row.addWidget(logo, alignment=Qt.AlignmentFlag.AlignTop)
        row.addLayout(titles, stretch=1)
        self._last_body = body
        return header

    def _build_ollama_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(self._header("Ollama is needed", ""))
        self._ollama_text = self._last_body
        layout.addSpacing(8)
        for label, command in ollama_install_commands():
            caption = QLabel(label)
            caption.setForegroundRole(QPalette.ColorRole.PlaceholderText)
            layout.addWidget(caption)
            layout.addWidget(_CommandLine(command))
        link = QLabel(f'Or download it from <a href="{OLLAMA_DOWNLOAD_URL}">{OLLAMA_DOWNLOAD_URL}</a>.')
        link.setOpenExternalLinks(True)
        layout.addSpacing(4)
        layout.addWidget(link)
        self._ollama_hint = QLabel()
        self._ollama_hint.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        layout.addWidget(self._ollama_hint)
        layout.addStretch(1)

        buttons = QDialogButtonBox()
        check = buttons.addButton("Check Again", QDialogButtonBox.ButtonRole.AcceptRole)
        check.setIcon(theme_icon("view-refresh", QIcon.ThemeIcon.ViewRefresh))
        buttons.addButton("Quit", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._check_ollama_again)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        return page

    def _show_ollama_page(self, state: OllamaState) -> None:
        if state is OllamaState.NOT_INSTALLED:
            text = ("EssentialSpace runs its AI models locally with <b>Ollama</b>, which isn't installed yet. "
                    "Install it from a terminal, then press <i>Check Again</i>.")
        else:
            text = ("<b>Ollama</b> is installed but not running. Start it from a terminal, "
                    "then press <i>Check Again</i>.")
        self._ollama_text.setText(text)
        self._pages.setCurrentWidget(self._ollama_page)

    def _check_ollama_again(self) -> None:
        state = ollama_state()
        if state is OllamaState.READY:
            self._ollama_hint.clear()
            self._continue_to_models()
        else:
            self._show_ollama_page(state)
            self._ollama_hint.setText("Still not reachable. " +
                                      ("Is the install finished?" if state is OllamaState.NOT_INSTALLED
                                       else "Is `ollama serve` running?"))

    def _show_models_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(self._header(
            "Download the AI models",
            "EssentialSpace runs these models on your own computer, so your screenshots and notes never "
            "leave it. They are downloaded once and take a few gigabytes of disk space.",
        ))
        layout.addSpacing(10)

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(10)
        for row, field in enumerate(fields(self.models)):
            model: Model = getattr(self.models, field.name)
            role = QLabel(MODEL_ROLES.get(field.name, field.name))
            link = QLabel(f'<a href="{model_url(model)}">{model.name}</a>')
            link.setOpenExternalLinks(True)
            link.setToolTip(model_url(model))
            source = QLabel(SOURCE_NAMES.get(model.source, str(model.source)))
            installed = self.setup.is_available(model)
            status = QLabel("Installed" if installed else "To download")
            for dim in (source, status) if installed else (source,):
                dim.setForegroundRole(QPalette.ColorRole.PlaceholderText)
            grid.addWidget(role, row, 0)
            grid.addWidget(link, row, 1)
            grid.addWidget(source, row, 2)
            grid.addWidget(status, row, 3, alignment=Qt.AlignmentFlag.AlignRight)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        layout.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("OK, Download")
        buttons.accepted.connect(self._on_models_accepted)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._pages.removeWidget(self._models_page)
        self._models_page.deleteLater()
        self._models_page = page
        self._pages.insertWidget(1, page)
        self._pages.setCurrentWidget(page)

    def _on_models_accepted(self) -> None:
        _remember_accepted(list(self.models))
        self._start_download()

    def _build_loading_page(self) -> QWidget:
        page = QWidget()
        self._status = QLabel()
        self._status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status.setWordWrap(True)
        font = self._status.font()
        font.setBold(True)
        self._status.setFont(font)
        self._status_fade = QGraphicsOpacityEffect(self._status)
        self._status.setGraphicsEffect(self._status_fade)
        self._fade = QPropertyAnimation(self._status_fade, b"opacity", self)
        self._fade.setDuration(250)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)

        self._busy = BusyBar()
        self._busy.setMaximumWidth(420)

        self._detail = QLabel()
        self._detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._detail.setForegroundRole(QPalette.ColorRole.PlaceholderText)

        layout = QVBoxLayout(page)
        layout.addStretch(3)
        layout.addWidget(self._status)
        layout.addSpacing(18)
        layout.addWidget(self._busy, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(12)
        layout.addWidget(self._detail)
        layout.addStretch(4)
        return page

    def _set_status(self, message: str, detail: str) -> None:
        if message != self._status.text():
            self._status.setText(message)
            self._fade.stop()
            self._fade.start()  # switching text fades in
        self._detail.setText(detail)

    def _build_error_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(self._header("Setup didn't finish", "Something went wrong while getting the models ready:"))
        self._error_text = QLabel()
        self._error_text.setWordWrap(True)
        self._error_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._error_text.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        layout.addSpacing(8)
        layout.addWidget(self._error_text)
        layout.addStretch(1)
        buttons = QDialogButtonBox()
        retry = buttons.addButton("Try Again", QDialogButtonBox.ButtonRole.AcceptRole)
        retry.setIcon(theme_icon("view-refresh", QIcon.ThemeIcon.ViewRefresh))
        buttons.addButton("Quit", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._start)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        return page
