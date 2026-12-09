"""Launcher entries, so EssentialSpace shows up in the app menu and the shortcut has something to run.

Linux:   ~/.local/share/applications/essential-space.desktop          (the app; "Capture a Note" action)
         ~/.local/share/applications/essential-space-capture.desktop  (hidden; what the shortcut launches)
Windows: Start Menu\\Programs\\EssentialSpace.lnk and EssentialSpace Capture.lnk
macOS:   nothing (that needs an .app bundle)

install() is safe to call on every start: files are only rewritten when their content
changed (e.g. after reinstalling into another environment).
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys

APP_ID = "essential-space"                    # also QGuiApplication.desktopFileName: links windows to the entry
CAPTURE_ID = "essential-space-capture"
ICON_NAME = "essential-space"                 # our logo, installed into the hicolor theme


def command(script: str, module: str) -> list[str]:
    """How to run an entry point: the installed script next to this Python, else `python -m module`."""
    folder = Path(sys.executable).parent
    for candidate in (folder / script, folder / f"{script}.exe", folder / "Scripts" / f"{script}.exe"):
        if candidate.exists():
            return [str(candidate)]
    found = shutil.which(script)
    return [found] if found else [sys.executable, "-m", module]


def app_command() -> list[str]:
    return command("essential-space", "frontend.qt.app")


def capture_command() -> list[str]:
    return command("essential-space-capture", "backend.on_invoke")


# -- Linux -----------------------------------------------------------------------

def _applications_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "applications"


def _exec_line(argv: list[str]) -> str:
    """Desktop-entry Exec quoting: quote each argument that needs it."""
    def quote(arg: str) -> str:
        if any(c in arg for c in ' \t"\'\\$`'):
            return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`") + '"'
        return arg
    return " ".join(quote(a) for a in argv)


def _icon_path() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "icons" / "hicolor" / "256x256" / "apps" / f"{ICON_NAME}.png"


def _install_icon() -> bool:
    """Copy the logo into the hicolor theme; True if it was (re)written."""
    from frontend.assets import LOGO_PNG
    target = _icon_path()
    data = LOGO_PNG.read_bytes()
    if target.exists() and target.read_bytes() == data:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return True


def _desktop_entries() -> dict[str, str]:
    icon = ICON_NAME
    capture = _exec_line(capture_command())
    return {
        f"{APP_ID}.desktop": f"""[Desktop Entry]
Type=Application
Name=EssentialSpace
GenericName=Notes
Comment=Turn a screenshot and a quick thought into a tidy note
Exec={_exec_line(app_command())}
Icon={icon}
Terminal=false
Categories=Office;
Keywords=notes;screenshot;capture;
StartupNotify=true
Actions=capture;

[Desktop Action capture]
Name=Capture a Note
Exec={capture}
""",
        f"{CAPTURE_ID}.desktop": f"""[Desktop Entry]
Type=Application
Name=EssentialSpace Capture
Comment=Take a screenshot and add a note to it
Exec={capture}
Icon={icon}
Terminal=false
NoDisplay=true
""",
    }


def _refresh_desktop_caches(folder: Path) -> None:
    # KDE's service cache (kglobalaccel finds desktop files through it), then the freedesktop one.
    for argv in (["kbuildsycoca6"], ["kbuildsycoca5"], ["update-desktop-database", str(folder)]):
        if shutil.which(argv[0]):
            subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=60)
            if argv[0].startswith("kbuildsycoca"):
                break


def _install_linux() -> bool:
    folder = _applications_dir()
    folder.mkdir(parents=True, exist_ok=True)
    changed = _install_icon()
    for name, content in _desktop_entries().items():
        path = folder / name
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8")
            changed = True
    if changed:
        _refresh_desktop_caches(folder)
    return changed


def _uninstall_linux() -> None:
    folder = _applications_dir()
    for name in (f"{APP_ID}.desktop", f"{CAPTURE_ID}.desktop"):
        (folder / name).unlink(missing_ok=True)
    _icon_path().unlink(missing_ok=True)
    _refresh_desktop_caches(folder)


def capture_desktop_file() -> Path:
    return _applications_dir() / f"{CAPTURE_ID}.desktop"


# -- Windows -----------------------------------------------------------------------

def start_menu_dir() -> Path:
    return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def write_windows_shortcut(path: Path, argv: list[str], hotkey: str = "") -> None:
    """A .lnk via the WScript.Shell COM object (PowerShell, so no pywin32 needed)."""
    from frontend.assets import LOGO_ICO

    def ps(text: str) -> str:
        return "'" + text.replace("'", "''") + "'"

    script = (
        f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({ps(str(path))}); "
        f"$s.TargetPath = {ps(argv[0])}; $s.Arguments = {ps(subprocess.list2cmdline(argv[1:]))}; "
        f"$s.IconLocation = {ps(str(LOGO_ICO))}; $s.Hotkey = {ps(hotkey)}; $s.Save()"
    )
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                   check=True, capture_output=True, timeout=30)


def _install_windows() -> bool:
    folder = start_menu_dir()
    app_link = folder / "EssentialSpace.lnk"
    if app_link.exists():
        return False
    folder.mkdir(parents=True, exist_ok=True)
    write_windows_shortcut(app_link, app_command())
    return True


def _uninstall_windows() -> None:
    for name in ("EssentialSpace.lnk", "EssentialSpace Capture.lnk"):
        (start_menu_dir() / name).unlink(missing_ok=True)


# -- public ------------------------------------------------------------------------

def install() -> bool:
    """Create or update the launcher entries; True if anything was written."""
    try:
        if sys.platform.startswith("linux"):
            return _install_linux()
        if sys.platform == "win32":
            return _install_windows()
    except Exception as error:  # never stop the app from starting over a launcher
        print(f"Could not install launcher entries: {error}", file=sys.stderr)
    return False


def uninstall() -> None:
    if sys.platform.startswith("linux"):
        _uninstall_linux()
    elif sys.platform == "win32":
        _uninstall_windows()
