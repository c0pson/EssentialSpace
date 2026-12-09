"""EssentialSpace main window, laid out like Dolphin.

  toolbar:  Back  Forward  [ › All notes › Note title ]        Search  ☰
  panels:   Places (filters) | grid of notes / one note | Information
"""
from importlib.metadata import PackageNotFoundError, version
from typing import cast
import sys
import threading

from PySide6.QtCore import QFileSystemWatcher, QObject, QPoint, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QStackedLayout,
    QStyle,
    QToolBar,
    QToolButton,
    QWidget,
)

from backend.database.database import NoteDatabase
from frontend.qt.resources import app_icon, menu_icon, theme_icon
from frontend.qt.first_run import ensure_setup
from frontend.qt.widgets import FloatingStatus, FullNote, InfoPanel, LocationBar, NoteGrid, PlacesBar
from frontend.qt.widgets.note_grid import DEFAULT_ZOOM
from frontend.qt.widgets.small_note import note_title

APP_NAME = "EssentialSpace"

# Where the window is: the grid (None) or one open note (its id). Back / Forward move through these.
Location = int | None


class _TagSignals(QObject):
    """Carries backfill progress from its thread to the GUI thread."""

    progress = Signal(int, int)  # done, total
    finished = Signal(int)       # notes tagged, -1 on failure


class EssentialSpaceApp(QMainWindow):
    def __init__(self, database: NoteDatabase | None = None):
        super().__init__()
        self.db = database or NoteDatabase()
        self.settings = QSettings()
        self._history: list[Location] = [None]
        self._history_pos = 0

        # panels
        self.places = PlacesBar()
        self.grid = NoteGrid(self.db.thumbnail)
        self.full_note = FullNote()
        self.info = InfoPanel()

        self.center = QWidget()
        self._center_stack = QStackedLayout(self.center)
        self._center_stack.addWidget(self.grid)
        self._center_stack.addWidget(self.full_note)
        self.status = FloatingStatus(self.center)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.places)
        self.splitter.addWidget(self.center)
        self.splitter.addWidget(self.info)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setCollapsible(1, False)
        self.splitter.setSizes([190, 680, 260])
        self.setCentralWidget(self.splitter)

        self.location = LocationBar()

        self._create_actions()
        self._create_menus()
        self._create_toolbar()
        self.statusBar().hide()  # the floating label replaces it

        self.places.filterChanged.connect(self._on_filter_changed)
        self.grid.selectionChanged.connect(self._update_info)
        self.grid.noteActivated.connect(self.open_note)
        self.grid.contextMenuRequested.connect(self._show_context_menu)
        self.location.rootClicked.connect(self.go_all_notes)
        self.location.filterClicked.connect(lambda: self.navigate(None))
        self.location.searchOpened.connect(lambda: self.search_action.setChecked(True))
        self.location.searchClosed.connect(lambda: self.search_action.setChecked(False))
        self.grid.zoomChanged.connect(self._update_zoom_actions)
        self.location.searchChanged.connect(self._on_search_changed)
        self.full_note.saveRequested.connect(self._on_save_requested)
        self.full_note.backRequested.connect(lambda: self.navigate(None))
        self.full_note.doneToggled.connect(self._on_done_toggled)
        self.full_note.dirtyChanged.connect(self.setWindowModified)

        # Notes are also added by the capture process (on_invoke): follow the database file.
        self._db_watcher = QFileSystemWatcher([str(self.db.path)], self)
        self._db_debounce = QTimer(self, singleShot=True, interval=300)
        self._db_debounce.timeout.connect(self._on_database_changed)
        self._db_watcher.fileChanged.connect(self._db_debounce.start)

        self.resize(1200, 760)
        self._restore_settings()
        self._apply_location()
        self.reload_notes()
        self._tag_untagged_in_background()

    # -- construction ------------------------------------------------------

    def _action(self, text: str, icon: QIcon | None = None, shortcut=None, slot=None, *,
                checkable: bool = False, icon_text: str | None = None) -> QAction:
        action = QAction(icon or QIcon(), text, self)
        if shortcut is not None:
            if isinstance(shortcut, list):
                action.setShortcuts(shortcut)
            else:
                action.setShortcut(shortcut)
        if icon_text:
            action.setIconText(icon_text)
        action.setCheckable(checkable)
        if slot is not None:
            (action.toggled if checkable else action.triggered).connect(slot)
        self.addAction(action)  # shortcuts work even with the menubar hidden
        return action

    def _create_actions(self) -> None:
        SP = QStyle.StandardPixmap
        self.back_action = self._action(
            "&Back", theme_icon("go-previous", QIcon.ThemeIcon.GoPrevious, SP.SP_ArrowBack),
            [QKeySequence(QKeySequence.StandardKey.Back), QKeySequence(Qt.Key.Key_Backspace)], self.go_back)
        self.forward_action = self._action(
            "&Forward", theme_icon("go-next", QIcon.ThemeIcon.GoNext, SP.SP_ArrowForward),
            QKeySequence.StandardKey.Forward, self.go_forward)
        self.refresh_action = self._action(
            "&Reload", theme_icon("view-refresh", QIcon.ThemeIcon.ViewRefresh, SP.SP_BrowserReload),
            QKeySequence.StandardKey.Refresh, self.reload_notes)
        self.search_action = self._action(
            "&Search…", theme_icon("edit-find", QIcon.ThemeIcon.EditFind), QKeySequence.StandardKey.Find,
            self._set_search_open, checkable=True)
        self.home_action = self._action(
            "&All Notes", theme_icon("go-home", QIcon.ThemeIcon.GoHome, SP.SP_DirHomeIcon), "Alt+Home",
            self.go_all_notes)
        self.zoom_in_action = self._action(
            "Zoom &In", theme_icon("zoom-in", QIcon.ThemeIcon.ZoomIn),
            [QKeySequence(QKeySequence.StandardKey.ZoomIn), QKeySequence("Ctrl+=")], self.grid.zoom_in)
        self.zoom_out_action = self._action(
            "Zoom &Out", theme_icon("zoom-out", QIcon.ThemeIcon.ZoomOut), QKeySequence.StandardKey.ZoomOut,
            self.grid.zoom_out)
        self.zoom_reset_action = self._action(
            "&Reset Zoom", theme_icon("zoom-original", QIcon.ThemeIcon.ZoomFitBest), "Ctrl+0",
            lambda: self.grid.set_zoom(DEFAULT_ZOOM))

        self.open_action = self._action("&Open", theme_icon("document-open", QIcon.ThemeIcon.DocumentOpen),
                                        slot=self._open_selected)
        self.edit_action = self._action(
            "&Edit", theme_icon("document-edit", QIcon.ThemeIcon.InsertText, SP.SP_FileDialogDetailedView),
            QKeySequence("Ctrl+E"), self._edit_current)
        self.done_action = self._action(
            "Mark as &Done", theme_icon("checkmark", SP.SP_DialogApplyButton), QKeySequence("Ctrl+D"),
            checkable=True)
        self.done_action.triggered.connect(self._toggle_done_current)
        self.delete_action = self._action(
            "&Delete", theme_icon("edit-delete", QIcon.ThemeIcon.EditDelete, SP.SP_TrashIcon),
            QKeySequence.StandardKey.Delete, self.delete_current_note)
        self.delete_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.grid.addAction(self.delete_action)  # Del only in the grid, not while typing in the editor

        self.show_places_action = self._action("Show &Places Panel", theme_icon("sidebar-show"), "F9",
                                               self.places.setVisible, checkable=True)
        self.show_info_action = self._action("Show &Information Panel", theme_icon("documentinfo"), "F11",
                                             self.info.setVisible, checkable=True)
        self.show_menubar_action = self._action("Show &Menubar", theme_icon("show-menu"), "Ctrl+M",
                                                checkable=True)
        # Deferred: this is usually clicked inside the menubar's own Settings menu, and hiding the
        # menubar (or opening a dialog) while that menu is still closing crashes Qt (segfault).
        self.show_menubar_action.triggered.connect(
            lambda shown: QTimer.singleShot(0, lambda: self._on_show_menubar_triggered(shown)))
        self.show_status_action = self._action("Show &Statusbar", None, None, self.status.setVisible,
                                               checkable=True)
        self.fullscreen_action = self._action(
            "F&ull Screen Mode", theme_icon("view-fullscreen", QIcon.ThemeIcon.ViewFullscreen),
            QKeySequence.StandardKey.FullScreen, self._set_fullscreen, checkable=True)
        for action in (self.show_places_action, self.show_info_action, self.show_status_action):
            action.setChecked(True)

        self.shortcut_action = self._action(
            "Configure Capture &Shortcut…",
            theme_icon("configure-shortcuts", QIcon.ThemeIcon.InputKeyboard), slot=self.configure_capture_shortcut)
        self.about_action = self._action(f"&About {APP_NAME}", app_icon(), slot=self._show_about)
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)
        self.about_qt_action = self._action("About &Qt", theme_icon("qtcreator", QIcon.ThemeIcon.HelpAbout),
                                            slot=QApplication.aboutQt)
        self.about_qt_action.setMenuRole(QAction.MenuRole.AboutQtRole)
        self.quit_action = self._action("&Quit", theme_icon("application-exit", QIcon.ThemeIcon.ApplicationExit),
                                        QKeySequence.StandardKey.Quit, self.close)
        self.quit_action.setMenuRole(QAction.MenuRole.QuitRole)

    def _create_menus(self) -> None:
        menubar = self.menuBar()
        file_menu = menubar.addMenu("&File")
        file_menu.addActions([self.refresh_action])
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        note_menu = menubar.addMenu("&Note")
        note_menu.addActions([self.open_action, self.edit_action, self.full_note.save_action,
                              self.full_note.cancel_action])
        note_menu.addSeparator()
        note_menu.addAction(self.done_action)
        note_menu.addSeparator()
        note_menu.addAction(self.delete_action)

        go_menu = menubar.addMenu("&Go")
        go_menu.addActions([self.back_action, self.forward_action, self.home_action])

        view_menu = menubar.addMenu("&View")
        view_menu.addActions([self.zoom_in_action, self.zoom_out_action, self.zoom_reset_action])
        view_menu.addSeparator()
        view_menu.addAction(self.search_action)
        view_menu.addSeparator()
        view_menu.addActions([self.show_places_action, self.show_info_action])

        settings_menu = menubar.addMenu("&Settings")
        self._settings_menu = settings_menu  # toolbar toggle added once the toolbar exists

        help_menu = menubar.addMenu("&Help")
        help_menu.addActions([self.about_action, self.about_qt_action])

    def _create_toolbar(self) -> None:
        self.toolbar = QToolBar("Main Toolbar", self)
        self.toolbar.setObjectName("mainToolBar")  # for saveState / restoreState
        self.toolbar.setMovable(False)
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbar)

        self.toolbar.addActions([self.back_action, self.forward_action])
        self.toolbar.addWidget(self.location)
        self.toolbar.addAction(self.search_action)

        show_toolbar_action = self.toolbar.toggleViewAction()
        show_toolbar_action.setText("Show &Toolbar")
        self._settings_menu.addActions([self.show_menubar_action, show_toolbar_action, self.show_status_action])
        self._settings_menu.addSeparator()
        self._settings_menu.addAction(self.fullscreen_action)
        self._settings_menu.addSeparator()
        self._settings_menu.addMenu(self._performance_menu())
        self._settings_menu.addAction(self.shortcut_action)

        # Dolphin-style hamburger: the useful actions directly, not a copy of the menubar.
        hamburger_menu = QMenu(self)
        hamburger_menu.addActions([self.home_action, self.search_action, self.refresh_action])
        hamburger_menu.addSeparator()
        hamburger_menu.addActions([self.zoom_in_action, self.zoom_out_action])
        hamburger_menu.addSeparator()
        hamburger_menu.addActions([self.show_places_action, self.show_info_action, self.show_status_action])
        hamburger_menu.addSeparator()
        hamburger_menu.addActions([self.show_menubar_action, show_toolbar_action, self.fullscreen_action])
        hamburger_menu.addSeparator()
        hamburger_menu.addMenu(self._performance_menu())
        hamburger_menu.addAction(self.shortcut_action)
        hamburger_menu.addSeparator()
        hamburger_menu.addActions([self.about_action, self.quit_action])

        self._hamburger = QToolButton()
        self._hamburger.setIcon(menu_icon(self))
        self._hamburger.setToolTip("Main menu")
        self._hamburger.setMenu(hamburger_menu)
        self._hamburger.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._hamburger_action = self.toolbar.addWidget(self._hamburger)

    def createPopupMenu(self) -> QMenu:
        """Right-click on the toolbar: the bar toggles, like KDE apps."""
        menu = super().createPopupMenu() or QMenu(self)
        menu.addSeparator()
        menu.addActions([self.show_menubar_action, self.show_status_action])
        return menu

    # -- notes -------------------------------------------------------------

    def reload_notes(self) -> None:
        total, open_count, done = self.db.counts()
        self.places.set_counts(total, open_count, done)
        if self.places.set_tags(self.db.tags()):  # the selected tag no longer exists
            self._show_list_title()

        text = self.location.search_text()
        done_filter, tag = self.places.done_filter(), self.places.tag_filter()
        where = f"notes tagged “{tag}”" if tag else self.places.filter_name().lower()
        if text:
            notes = self.db.search_notes(text, limit=None, done=done_filter, tag=tag)
            empty = ("No matching notes", f"Nothing in {where} matches “{text}”.")
        else:
            notes = self.db.list_notes(limit=None, done=done_filter, tag=tag)
            if total == 0:
                empty = ("No notes yet", "Notes you capture with EssentialSpace appear here.")
            else:
                empty = (f"No {where}" if tag else f"No {where} notes", "")
        self.grid.set_notes(notes, self.grid.selected_id(), empty_title=empty[0], empty_hint=empty[1])
        self.status.set_status(f"{len(notes)} note{'s' * (len(notes) != 1)}")

        # The open note may have been deleted by another process.
        current = self._current_location()
        if current is not None and not self.full_note.is_editing() and not self.db.exists(current):
            self._drop_from_history(current)
        self._update_info()

    def _tag_untagged_in_background(self) -> None:
        """Give older notes (from before tagging existed, or whose tagging failed) a tag."""
        if not self.db.untagged():
            return
        self._tag_signals = _TagSignals(self)
        self._tag_signals.progress.connect(
            lambda done, total: self.status.show_message(f"Tagging older notes… {done} of {total}", 60_000))
        self._tag_signals.finished.connect(self._on_backfill_finished)

        def work() -> None:
            from backend.agents.tagger import tag_untagged
            try:
                count = tag_untagged(NoteDatabase(self.db.path),
                                     report=lambda done, total, _tag: self._tag_signals.progress.emit(done, total))
            except Exception as error:  # e.g. Ollama stopped meanwhile: try again next start
                print(f"Tagging older notes failed: {error}", file=sys.stderr)
                count = -1
            self._tag_signals.finished.emit(count)

        threading.Thread(target=work, name="tag-backfill", daemon=True).start()

    def _on_backfill_finished(self, count: int) -> None:
        self.reload_notes()
        if count > 0:
            self.status.show_message(f"Tagged {count} older note{'s' * (count != 1)}")
        elif count < 0:
            self.status.show_message("Couldn't tag older notes, will retry next time")

    def open_note(self, note_id: int) -> None:
        self.navigate(note_id)

    def navigate(self, location: Location) -> None:
        if location == self._current_location():
            return
        if not self._confirm_leave_edit():
            return
        del self._history[self._history_pos + 1:]
        self._history.append(location)
        self._history_pos += 1
        self._apply_location()

    def go_back(self) -> None:
        if self._history_pos > 0 and self._confirm_leave_edit():
            self._history_pos -= 1
            self._apply_location()

    def go_forward(self) -> None:
        if self._history_pos < len(self._history) - 1 and self._confirm_leave_edit():
            self._history_pos += 1
            self._apply_location()

    def _current_location(self) -> Location:
        return self._history[self._history_pos]

    def _apply_location(self) -> None:
        location = self._current_location()
        if location is not None:
            note = self.db.get_note(location)
            if note is None:  # deleted meanwhile
                self._drop_from_history(location)
                return
            self.full_note.show_note(note)
            self._center_stack.setCurrentWidget(self.full_note)
            self.grid.select(location)
            self.location.set_path(self._filter_crumb(), note_title(note.note))
            self.setWindowTitle(note_title(note.note) + "[*]")
        else:
            self.full_note.clear()
            self._center_stack.setCurrentWidget(self.grid)
            self.location.set_path(self._filter_crumb())
            self.setWindowTitle(self.places.filter_name() + "[*]")
            self.grid.focus_view()
        self.setWindowModified(False)
        self.back_action.setEnabled(self._history_pos > 0)
        self.forward_action.setEnabled(self._history_pos < len(self._history) - 1)
        self._update_info()

    def _drop_from_history(self, note_id: int) -> None:
        """Forget a deleted note everywhere in Back/Forward, then show what's left."""
        if self._current_location() == note_id:
            self.full_note.discard_edit()
        kept, position = [], 0
        for index, location in enumerate(self._history):
            if location == note_id or (kept and kept[-1] == location):
                continue
            kept.append(location)
            if index <= self._history_pos:
                position = len(kept) - 1
        self._history = kept or [None]
        self._history_pos = min(position, len(self._history) - 1)
        self.grid.forget(note_id)
        self._apply_location()

    def _target_id(self) -> int | None:
        """The note actions apply to: the open one, else the one selected in the grid."""
        current = self._current_location()
        return current if current is not None else self.grid.selected_id()

    def _update_info(self, *_) -> None:
        target = self._target_id()
        note = self.full_note.note() if self._current_location() is not None else self.grid.selected_note()
        if note is not None and note.id == target:
            self.info.show_note(note, self.grid.thumbnail_original(note.id))
        else:
            total, open_count, done = self.db.counts()
            self.info.show_summary(self.places.filter_name(), total, open_count, done)
        has_target = target is not None
        for action in (self.edit_action, self.done_action, self.delete_action):
            action.setEnabled(has_target)
        self.open_action.setEnabled(has_target and self._current_location() is None)
        self.done_action.setChecked(bool(note and note.done))

    # -- note actions --------------------------------------------------------

    def _open_selected(self) -> None:
        if (note_id := self.grid.selected_id()) is not None:
            self.navigate(note_id)

    def _edit_current(self) -> None:
        target = self._target_id()
        if target is None:
            return
        if self._current_location() != target:
            self.navigate(target)
        if self._current_location() == target:
            self.full_note.start_edit()

    def _toggle_done_current(self, done: bool) -> None:
        target = self._target_id()
        if target is None:
            return
        if self._current_location() == target:
            self.full_note.set_done_state(done)
        self._on_done_toggled(target, done)

    def _on_done_toggled(self, note_id: int, done: bool) -> None:
        if not self.db.set_done(note_id, done):
            self.full_note.set_done_state(not done)
            QMessageBox.critical(self, "Update Failed", "This note no longer exists.")
            return
        self.reload_notes()
        self.status.show_message("Marked as done" if done else "Marked as open")

    def _on_save_requested(self, note_id: int, text: str) -> None:
        if not self.db.update_note(note_id, text):
            QMessageBox.critical(self, "Save Failed", "This note no longer exists, so it could not be saved.")
            return
        self.full_note.mark_saved(text)
        self.location.set_path(self._filter_crumb(), note_title(text))
        self.setWindowTitle(note_title(text) + "[*]")
        self.reload_notes()
        self.status.show_message("Note saved")

    def delete_current_note(self) -> None:
        note_id = self._target_id()
        if note_id is None:
            return
        note = self.full_note.note() if self._current_location() == note_id else self.grid.selected_note()
        title = note_title(note.note) if note else "this note"
        answer = QMessageBox.warning(
            self, "Delete Note", f"Delete “{title}” and its screenshot?\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.full_note.discard_edit()
        self.db.delete_note(note_id)
        self._drop_from_history(note_id)
        self.reload_notes()
        self.status.show_message("Note deleted")

    def _show_context_menu(self, note_id: int | None, pos: QPoint) -> None:
        menu = QMenu(self)
        if note_id is not None:
            menu.addActions([self.open_action, self.edit_action, self.done_action])
            menu.addSeparator()
            menu.addAction(self.delete_action)
        else:
            menu.addActions([self.search_action, self.refresh_action])
        menu.exec(pos)

    def _on_filter_changed(self) -> None:
        self.reload_notes()
        if self._current_location() is None:
            self.location.set_path(self._filter_crumb())
            self.setWindowTitle(self.places.filter_name() + "[*]")
        else:
            self.navigate(None)  # picking a place goes back to the list, like Dolphin

    def _on_search_changed(self, text: str) -> None:
        if text and self._current_location() is not None:
            self.navigate(None)
        self.reload_notes()

    def _set_search_open(self, shown: bool) -> None:
        if shown and not self.location.is_searching():
            self.location.open_search()
        elif not shown and self.location.is_searching():
            self.location.close_search()

    def go_all_notes(self) -> None:
        """Home: the All notes list, whatever filter, search or note is showing."""
        self.location.close_search()
        if not self.places.is_all():
            self.places.set_filter_key("all")  # filterChanged also returns to the list
        self.navigate(None)

    def _filter_crumb(self) -> str | None:
        """Middle breadcrumb: the filter, unless it's All notes (that's always the first crumb)."""
        return None if self.places.is_all() else self.places.filter_name()

    def _show_list_title(self) -> None:
        if self._current_location() is None:
            self.location.set_path(self._filter_crumb())
            self.setWindowTitle(self.places.filter_name() + "[*]")

    def _update_zoom_actions(self, *_) -> None:
        self.zoom_in_action.setEnabled(self.grid.can_zoom_in())
        self.zoom_out_action.setEnabled(self.grid.can_zoom_out())

    def _on_database_changed(self) -> None:
        # Some filesystems replace the file, which drops it from the watcher.
        if str(self.db.path) not in self._db_watcher.files() and self.db.path.exists():
            self._db_watcher.addPath(str(self.db.path))
        self.reload_notes()

    def _confirm_leave_edit(self) -> bool:
        """Before leaving a note being edited: offer to save. False means stay."""
        if not self.full_note.is_dirty():
            self.full_note.discard_edit()
            return True
        answer = QMessageBox.warning(
            self, "Unsaved Changes", f"“{self.full_note.title()}” has unsaved changes.\nDo you want to save them?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Save:
            self.full_note.save()
            return not self.full_note.is_dirty()  # still dirty if saving failed
        if answer == QMessageBox.StandardButton.Discard:
            self.full_note.discard_edit()
            return True
        return False

    # -- bars & window state -------------------------------------------------

    def _on_show_menubar_triggered(self, shown: bool) -> None:
        if not shown and not self.settings.value("hideMenubarNoticeDismissed", False, type=bool):
            shortcut = self.show_menubar_action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            box = QMessageBox(
                QMessageBox.Icon.Information, "Hide Menubar",
                f"This will hide the menu bar completely. You can show it again by typing {shortcut}.",
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, self,
            )
            # Keep our own reference: PySide doesn't hand an inline QCheckBox to the box, so Python
            # deleted it immediately and box.checkBox() later returned a dangling pointer (segfault).
            dont_ask = QCheckBox("Do not show again", box)
            box.setCheckBox(dont_ask)
            if box.exec() != QMessageBox.StandardButton.Ok:
                self.show_menubar_action.setChecked(True)
                return
            if dont_ask.isChecked():
                self.settings.setValue("hideMenubarNoticeDismissed", True)
        self._set_menubar_visible(shown)

    def _set_menubar_visible(self, shown: bool) -> None:
        self.menuBar().setVisible(shown)
        self.show_menubar_action.setChecked(shown)
        self._hamburger_action.setVisible(not shown)

    def _set_fullscreen(self, fullscreen: bool) -> None:
        if fullscreen:
            self.setWindowState(self.windowState() | Qt.WindowState.WindowFullScreen)
        else:
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowFullScreen)

    def _performance_menu(self) -> QMenu:
        """Settings > Performance: one shared group of radio actions (the menubar and ☰ show the same)."""
        if not hasattr(self, "_performance_actions"):
            from backend.config import ConfigParser
            from backend.performance import PROFILES
            current = ConfigParser().get_performance().name
            self._performance_group = QActionGroup(self)
            self._performance_actions = []
            for name, item in PROFILES.items():
                action = QAction(item.label, self, checkable=True)
                action.setToolTip(item.description)
                action.setStatusTip(item.description)
                action.setChecked(name == current)
                action.triggered.connect(lambda _=False, n=name: self._set_performance(n))
                self._performance_group.addAction(action)
                self._performance_actions.append(action)
        menu = QMenu("&Performance", self)
        menu.setIcon(theme_icon("speedometer", QIcon.ThemeIcon.Computer))
        menu.setToolTipsVisible(True)
        menu.addActions(self._performance_actions)
        return menu

    def _set_performance(self, name: str) -> None:
        from backend.config import ConfigParser
        from backend.performance import PROFILES
        ConfigParser().set_performance(name)
        self.status.show_message(f"Performance: {PROFILES[name].label}. Applies to the next capture.", 5000)

    def configure_capture_shortcut(self, first_run: bool = False) -> None:
        from frontend.qt.shortcut_dialog import ShortcutDialog
        dialog = ShortcutDialog(self, first_run=first_run)
        accepted = dialog.exec() == ShortcutDialog.DialogCode.Accepted
        if first_run:
            self.settings.setValue("setup/shortcutAsked", True)  # asked once; Settings has it from now on
        if accepted and dialog.shortcuts.can_set:
            keys = dialog.shortcuts.current()
            self.status.show_message(
                f"Capture shortcut: {keys.toString(QKeySequence.SequenceFormat.NativeText)}" if not keys.isEmpty()
                else "Capture shortcut removed")

    def ask_for_capture_shortcut_once(self) -> None:
        """First launch: offer to set the shortcut (skippable); afterwards it lives in Settings."""
        if not self.settings.value("setup/shortcutAsked", False, type=bool):
            self.configure_capture_shortcut(first_run=True)

    def _show_about(self) -> None:
        try:
            app_version = version("essential-space")
        except PackageNotFoundError:
            app_version = "dev"
        QMessageBox.about(
            self, f"About {APP_NAME}",
            f"<h3>{APP_NAME} {app_version}</h3>"
            "<p>Capture a screenshot with a thought, and get a tidy note back — "
            "written by local AI models.</p>",
        )

    def _restore_settings(self) -> None:
        s = self.settings
        if geometry := s.value("window/geometry"):
            self.restoreGeometry(geometry)
        if state := s.value("window/state"):
            self.restoreState(state)  # toolbar visibility
        if splitter := s.value("window/splitter"):
            self.splitter.restoreState(splitter)
        # Dolphin's default: no menubar, everything reachable from the ☰ button.
        self._set_menubar_visible(bool(s.value("window/menubar", False, type=bool)))
        self.show_status_action.setChecked(bool(s.value("window/statusbar", True, type=bool)))
        self.show_places_action.setChecked(bool(s.value("window/places", True, type=bool)))
        self.show_info_action.setChecked(bool(s.value("window/info", True, type=bool)))
        saved_filter = s.value("notes/filter", "all")
        self.places.set_filter_key(saved_filter if isinstance(saved_filter, str) else "all")
        self.grid.set_zoom(cast(int, s.value("notes/zoom", DEFAULT_ZOOM, type=int)))
        self._update_zoom_actions()

    def _save_settings(self) -> None:
        s = self.settings
        s.setValue("window/geometry", self.saveGeometry())
        s.setValue("window/state", self.saveState())
        s.setValue("window/splitter", self.splitter.saveState())
        s.setValue("window/menubar", self.menuBar().isVisible())
        s.setValue("window/statusbar", self.show_status_action.isChecked())
        s.setValue("window/places", self.show_places_action.isChecked())
        s.setValue("window/info", self.show_info_action.isChecked())
        s.setValue("notes/filter", self.places.filter_key())
        s.setValue("notes/zoom", self.grid.zoom())

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange:
            self.fullscreen_action.setChecked(self.isFullScreen())
        elif event.type() == event.Type.PaletteChange and hasattr(self, "_hamburger"):
            self._hamburger.setIcon(menu_icon(self))  # light/dark switch: redraw in the new text colour

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._confirm_leave_edit():
            event.ignore()
            return
        self._save_settings()
        event.accept()


def _set_windows_app_id() -> None:
    # Without this Windows groups the window under python.exe and shows its icon in the taskbar.
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("EssentialSpace.App")


def _parse_args(argv: list[str]):
    import argparse
    parser = argparse.ArgumentParser(prog="essential-space", description="EssentialSpace notes.")
    parser.add_argument("--setup", action="store_true",
                        help="open the model setup (Ollama check, model list, download) even if all is installed")
    parser.add_argument("--uninstall", action="store_true",
                        help="remove the launcher entries and the capture shortcut (run before uninstalling)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {_app_version()}")
    return parser.parse_known_args(argv[1:])[0]  # unknown ones (Qt's -style etc.) go to Qt


def _app_version() -> str:
    try:
        return version("essential-space")
    except PackageNotFoundError:
        return "dev"


def _reactivate_capture_shortcut() -> None:
    """KDE: make sure a set capture shortcut is actually live (cheap; never blocks startup)."""
    try:
        from frontend.integration.shortcut import KdeShortcut, backend
        shortcuts = backend()
        if isinstance(shortcuts, KdeShortcut):
            shortcuts.ensure_active()
    except Exception as error:
        print(f"Couldn't check the capture shortcut: {error}", file=sys.stderr)


def _uninstall() -> int:
    from frontend.integration import launchers
    from frontend.integration.shortcut import ShortcutError, backend
    try:
        shortcuts = backend()
        if shortcuts.can_set and not shortcuts.current().isEmpty():
            shortcuts.remove()
            print("Removed the capture shortcut.")
    except ShortcutError as error:
        print(f"Couldn't remove the capture shortcut: {error}", file=sys.stderr)
    launchers.uninstall()
    print("Removed the launcher entries. Your notes and settings are kept.")
    return 0


def main() -> int:
    args = _parse_args(sys.argv)
    if args.uninstall:
        return _uninstall()

    _set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)    # titles become "Note title — EssentialSpace"
    app.setDesktopFileName("essential-space")  # Wayland matches the window to essential-space.desktop
    app.setWindowIcon(app_icon())

    from frontend.integration import launchers
    launchers.install()  # app-menu entries; rewritten only when something changed
    _reactivate_capture_shortcut()

    if not ensure_setup(force=args.setup):  # first run: Ollama check, model consent, downloads
        return 0

    window = EssentialSpaceApp()
    window.show()
    QTimer.singleShot(400, window.ask_for_capture_shortcut_once)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
