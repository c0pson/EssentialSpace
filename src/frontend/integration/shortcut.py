"""The global "capture a note" shortcut, registered with the desktop so it works while the app is closed.

KDE Plasma  kglobalaccel (D-Bus) launches essential-space-capture.desktop, the same thing
            System Settings > Shortcuts > "Add Application" does.
GNOME       a custom keybinding in gsettings running the capture command.
Windows     a Start Menu shortcut with a shortcut key (Windows only allows Ctrl+Alt+… there).
Elsewhere   (macOS, Sway, Hyprland, …) the app shows the command to bind by hand.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
import os
import shutil
import subprocess
import sys

from PySide6.QtCore import QKeyCombination, Qt
from PySide6.QtGui import QKeySequence

from frontend.integration import launchers

FRIENDLY_NAME = "EssentialSpace"
ACTION_NAME = "Capture a note"


class ShortcutError(RuntimeError):
    pass


class ShortcutBackend(ABC):
    name = ""
    can_set = True  # False: the user binds it by hand, the app only explains how

    @abstractmethod
    def current(self) -> QKeySequence: ...

    @abstractmethod
    def set(self, keys: QKeySequence) -> None: ...

    @abstractmethod
    def remove(self) -> None: ...

    def conflict(self, keys: QKeySequence) -> str | None:
        """What already uses these keys, if the desktop can tell."""
        return None

    def defaults(self) -> list[QKeySequence]:
        return [QKeySequence("Meta+Shift+N"), QKeySequence("Meta+Alt+N"), QKeySequence("Ctrl+Alt+N")]

    def suggested(self) -> QKeySequence:
        """The current shortcut, else the first default nothing else uses."""
        if not (current := self.current()).isEmpty():
            return current
        return next((keys for keys in self.defaults() if not self.conflict(keys)), self.defaults()[0])

    def instructions(self) -> str:
        return ""


# -- KDE Plasma ----------------------------------------------------------------------

class KdeShortcut(ShortcutBackend):
    """kglobalaccel over D-Bus. A component named after a .desktop file is a "service":
    kglobalaccel launches that file itself, so the app needn't be running."""

    name = "KDE Plasma"
    _SET_PRESENT = 0x2     # mark the shortcut active: without it KDE stores the keys but doesn't listen for them
    _NO_AUTOLOADING = 0x4  # set exactly these keys instead of loading the saved ones

    def __init__(self):
        from jeepney import DBusAddress
        self._address = DBusAddress("/kglobalaccel", bus_name="org.kde.kglobalaccel", interface="org.kde.KGlobalAccel")
        self._component = f"{launchers.CAPTURE_ID}.desktop"
        self._action_id = [self._component, "_launch", FRIENDLY_NAME, ACTION_NAME]

    def _call(self, method: str, signature: str, *args):
        from jeepney import new_method_call
        from jeepney.io.blocking import open_dbus_connection
        connection = open_dbus_connection(bus="SESSION")
        try:
            reply = connection.send_and_get_reply(new_method_call(self._address, method, signature, args), timeout=5)
        finally:
            connection.close()
        return reply.body

    @staticmethod
    def _encode(keys: QKeySequence) -> list[tuple[list[int]]]:
        # QKeySequence on kglobalaccel's D-Bus API: a struct of 4 combined key codes, 0 = unused.
        codes = [keys[i].toCombined() for i in range(keys.count())]
        return [(codes + [0] * (4 - len(codes)),)] if codes else []

    @staticmethod
    def _decode(value) -> QKeySequence:
        for (codes,) in value:
            codes = [code for code in codes if code]
            if codes:
                # Not QKeySequence(int): PySide6 drops the modifiers that way (Meta+Shift+N reads as "N").
                return QKeySequence(*(QKeyCombination.fromCombined(code) for code in codes))
        return QKeySequence()

    @staticmethod
    def available() -> bool:
        if "KDE" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
            return False
        try:
            import jeepney  # noqa: F401
        except ImportError:
            return False
        return True

    def current(self) -> QKeySequence:
        # No doRegister here: reading must not create an (empty) entry in the user's shortcut config.
        try:
            (keys,) = self._call("shortcutKeys", "as", self._action_id)
            return self._decode(keys)
        except Exception:
            return QKeySequence()

    def set(self, keys: QKeySequence) -> None:
        launchers.install()  # kglobalaccel needs the .desktop file to launch
        try:
            self._call("doRegister", "as", self._action_id)
            (applied,) = self._call("setShortcutKeys", "asa(ai)u", self._action_id, self._encode(keys),
                                    self._SET_PRESENT | self._NO_AUTOLOADING)
        except Exception as error:
            raise ShortcutError(f"KDE didn't accept the shortcut: {error}") from error
        if self._decode(applied) != keys:
            raise ShortcutError(f"{keys.toString(QKeySequence.SequenceFormat.NativeText)} is already in use.")

    def is_active(self) -> bool:
        """Whether KDE is actually listening for the keys (not just storing them)."""
        try:
            (path,) = self._call("getComponent", "s", self._component)
            from jeepney import DBusAddress, new_method_call
            from jeepney.io.blocking import open_dbus_connection
            component = DBusAddress(path, bus_name="org.kde.kglobalaccel", interface="org.kde.kglobalaccel.Component")
            connection = open_dbus_connection(bus="SESSION")
            try:
                return bool(connection.send_and_get_reply(new_method_call(component, "isActive"), timeout=5).body[0])
            finally:
                connection.close()
        except Exception:
            return False

    def ensure_active(self) -> None:
        """Re-activate a stored but inactive shortcut (what an older version of this app left behind)."""
        keys = self.current()
        if not keys.isEmpty() and not self.is_active():
            self.set(keys)

    def remove(self) -> None:
        try:
            self._call("setShortcutKeys", "asa(ai)u", self._action_id, [], self._NO_AUTOLOADING)
            self._call("unregister", "ss", self._component, "_launch")
        except Exception as error:
            raise ShortcutError(f"Couldn't remove the shortcut: {error}") from error

    def conflict(self, keys: QKeySequence) -> str | None:
        if keys.isEmpty():
            return None
        try:
            (shortcuts,) = self._call("getGlobalShortcutsByKey", "i", keys[0].toCombined())
        except Exception:
            return None
        for info in shortcuts:
            # (actionUnique, actionFriendly, componentUnique, componentFriendly,
            #  contextUnique, contextFriendly, keys, defaultKeys), e.g. ("_launch", "Launch Spectacle",
            #  "org.kde.spectacle.desktop", "Spectacle", "default", "Default Context", …)
            if info[2] != self._component:
                return f"“{info[1] or info[0]}” in {info[3] or info[2]}"
        return None


# -- GNOME -------------------------------------------------------------------------

class GnomeShortcut(ShortcutBackend):
    name = "GNOME"
    _SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
    _PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/essential-space/"
    _MODIFIERS = {"Ctrl": "<Control>", "Alt": "<Alt>", "Shift": "<Shift>", "Meta": "<Super>"}

    @staticmethod
    def available() -> bool:
        return "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper() and bool(shutil.which("gsettings"))

    def _gsettings(self, *args: str) -> str:
        result = subprocess.run(["gsettings", *args], capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            raise ShortcutError(result.stderr.strip() or "gsettings failed")
        return result.stdout.strip()

    def _key(self) -> str:
        return f"{self._SCHEMA}.custom-keybinding:{self._PATH}"

    def _list(self) -> list[str]:
        raw = self._gsettings("get", self._SCHEMA, "custom-keybindings").removeprefix("@as ")
        return [item.strip().strip("'") for item in raw.strip("[]").split(",") if item.strip()]

    def _to_gnome(self, keys: QKeySequence) -> str:
        parts = keys.toString(QKeySequence.SequenceFormat.PortableText).split("+")
        key = parts.pop()
        return "".join(self._MODIFIERS.get(p, "") for p in parts) + (key.lower() if len(key) == 1 else key)

    def _from_gnome(self, binding: str) -> QKeySequence:
        text = binding.strip("'")
        for qt_name, gnome in self._MODIFIERS.items():
            text = text.replace(gnome, f"{qt_name}+")
        return QKeySequence(text.replace("<Primary>", "Ctrl+").upper() if len(text.split("+")[-1]) == 1 else text)

    def current(self) -> QKeySequence:
        try:
            if self._PATH not in self._list():
                return QKeySequence()
            return self._from_gnome(self._gsettings("get", self._key(), "binding"))
        except Exception:
            return QKeySequence()

    def set(self, keys: QKeySequence) -> None:
        command = subprocess.list2cmdline(launchers.capture_command())
        self._gsettings("set", self._key(), "name", f"{FRIENDLY_NAME}: {ACTION_NAME}")
        self._gsettings("set", self._key(), "command", command)
        self._gsettings("set", self._key(), "binding", self._to_gnome(keys))
        paths = self._list()
        if self._PATH not in paths:
            paths.append(self._PATH)
            self._gsettings("set", self._SCHEMA, "custom-keybindings", str(paths))

    def remove(self) -> None:
        paths = [p for p in self._list() if p != self._PATH]
        self._gsettings("set", self._SCHEMA, "custom-keybindings", str(paths))
        self._gsettings("reset-recursively", self._key())


# -- Windows -------------------------------------------------------------------------

class WindowsShortcut(ShortcutBackend):
    """A Start Menu shortcut's "Shortcut key": Windows itself launches it, only Ctrl+Alt+<key>."""

    name = "Windows"

    def _link(self):
        return launchers.start_menu_dir() / "EssentialSpace Capture.lnk"

    def defaults(self) -> list[QKeySequence]:
        return [QKeySequence("Ctrl+Alt+N"), QKeySequence("Ctrl+Alt+E")]

    def current(self) -> QKeySequence:
        from PySide6.QtCore import QSettings
        return QKeySequence(str(QSettings("EssentialSpace", "EssentialSpace").value("shortcut/windows", "")))

    def set(self, keys: QKeySequence) -> None:
        combo = keys[0] if keys.count() else None
        mods = combo.keyboardModifiers() if combo else Qt.KeyboardModifier.NoModifier
        if not (mods & Qt.KeyboardModifier.ControlModifier and mods & Qt.KeyboardModifier.AltModifier):
            raise ShortcutError("On Windows the shortcut must use Ctrl+Alt plus a key, e.g. Ctrl+Alt+N.")
        hotkey = keys.toString(QKeySequence.SequenceFormat.PortableText).upper()
        launchers.write_windows_shortcut(self._link(), launchers.capture_command(), hotkey)
        from PySide6.QtCore import QSettings
        QSettings("EssentialSpace", "EssentialSpace").setValue("shortcut/windows", keys.toString())

    def remove(self) -> None:
        self._link().unlink(missing_ok=True)
        from PySide6.QtCore import QSettings
        QSettings("EssentialSpace", "EssentialSpace").remove("shortcut/windows")


# -- everything else: explain ----------------------------------------------------------

class ManualShortcut(ShortcutBackend):
    can_set = False

    def __init__(self):
        self.name = "macOS" if sys.platform == "darwin" else (os.environ.get("XDG_CURRENT_DESKTOP") or "your desktop")

    def current(self) -> QKeySequence:
        return QKeySequence()

    def set(self, keys: QKeySequence) -> None:
        raise ShortcutError("This desktop doesn't let apps set global shortcuts.")

    def remove(self) -> None:
        pass

    def instructions(self) -> str:
        if sys.platform == "darwin":
            return ("macOS doesn't let apps add global shortcuts. In the Shortcuts app, make a shortcut "
                    "with a “Run Shell Script” action running the command below, then give it a key in "
                    "its details.")
        return ("Add a keyboard shortcut in your desktop or window manager settings "
                "(e.g. a `bindsym` in Sway, `bind` in Hyprland) that runs this command:")


def backend() -> ShortcutBackend:
    if sys.platform.startswith("linux"):
        if KdeShortcut.available():
            return KdeShortcut()
        if GnomeShortcut.available():
            return GnomeShortcut()
    if sys.platform == "win32":
        return WindowsShortcut()
    return ManualShortcut()
