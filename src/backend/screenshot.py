"""Primary-monitor screen capture, with a backend chosen per session type.

- X11 / Windows / macOS -> mss (grabs the primary monitor directly).
- Wayland               -> a native compositor tool (grim on wlroots, spectacle
                           on KDE) captures the full desktop prompt-free, then it
                           is cropped to the primary monitor. The xdg-desktop-
                           portal is used only as a fallback (it may prompt).

Capturing is split in two so the caller can overlap it with its own start-up:
start_screenshot() launches the capture at once and returns; .result() waits
for it. On Wayland the compositor tool runs as a separate process, so imports
and widget building happen while it works.

Kept light on imports on purpose: it is imported first so the capture starts
as early as possible.
"""
from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlparse, unquote
import subprocess
import tempfile
import secrets
import shutil
import sys
import os

if TYPE_CHECKING:
    from PIL import Image


def _is_wayland() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"

def _primary_crop_box(full_size: tuple[int, int], monitors: list[dict]) -> tuple[int, int, int, int] | None:
    """Crop box for the primary monitor within a full-desktop capture, or None.

    mss reports per-monitor geometry even on Wayland (via XWayland), so we use it
    to locate the primary output and map it onto the captured pixels.
    """
    if len(monitors) < 2:
        return None
    virtual = monitors[0]  # bounding box of all monitors
    primary = next((m for m in monitors[1:] if m.get("is_primary")), monitors[1])
    # Handle HiDPI: captured pixel size may differ from logical geometry.
    sx = full_size[0] / virtual["width"]
    sy = full_size[1] / virtual["height"]
    left = round((primary["left"] - virtual["left"]) * sx)
    top = round((primary["top"] - virtual["top"]) * sy)
    return (left, top, left + round(primary["width"] * sx), top + round(primary["height"] * sy))

def _monitors() -> list[dict]:
    try:
        import mss
        with mss.MSS() as sct:
            return list(sct.monitors)
    except Exception:  # no XWayland etc.: fall back to the uncropped desktop
        return []

def _grab_mss() -> Image.Image:
    import mss
    from PIL import Image
    with mss.MSS() as sct:
        shot = sct.grab(sct.monitors[1])  # [1] = primary monitor; [0] = all combined
        return Image.frombytes("RGB", shot.size, shot.rgb)

def _wayland_cli_tools(out_dir: str) -> list[tuple[list[str], str]]:
    """(argv, output file) per available native compositor tool: prompt-free, unlike the portal.

    BMP rather than PNG: the tool skips compressing ~7 MP, which is most of its run time,
    and decoding is near-free. The file lives in a temp dir and is deleted right after.
    """
    tools = []
    if shutil.which("grim"):  # wlroots: Sway, Hyprland (no BMP; uncompressed PPM is the fast one)
        out = os.path.join(out_dir, "shot.ppm")
        tools.append((["grim", "-t", "ppm", out], out))
    if shutil.which("spectacle"):  # KDE / KWin: format follows the file extension
        out = os.path.join(out_dir, "shot.bmp")
        tools.append((["spectacle", "--background", "--nonotify", "--fullscreen", "--output", out], out))
    return tools

def _grab_wayland_portal() -> Image.Image | None:
    # xdg-desktop-portal: desktop-agnostic fallback. May show a permission dialog.
    try:
        from jeepney import DBusAddress, new_method_call, MatchRule
        from jeepney.io.blocking import open_dbus_connection
    except ImportError:
        return None
    from PIL import Image

    portal = DBusAddress(
        "/org/freedesktop/portal/desktop",
        bus_name="org.freedesktop.portal.Desktop",
        interface="org.freedesktop.portal.Screenshot",
    )
    conn = open_dbus_connection(bus="SESSION")
    try:
        token = "essential_" + secrets.token_hex(8)
        sender = conn.unique_name[1:].replace(".", "_")
        request_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        rule = MatchRule(type="signal", interface="org.freedesktop.portal.Request",
                         member="Response", path=request_path)
        call = new_method_call(
            portal, "Screenshot", "sa{sv}",
            ("", {"handle_token": ("s", token), "interactive": ("b", False)}),
        )
        with conn.filter(rule) as responses:
            conn.send_and_get_reply(call)
            try:
                signal = conn.recv_until_filtered(responses, timeout=60)
            except TimeoutError:
                return None
    finally:
        conn.close()

    code, results = signal.body
    if code != 0 or "uri" not in results:
        return None
    path = unquote(urlparse(results["uri"][1]).path)
    with Image.open(path) as img:
        image = img.convert("RGB")
    try:
        os.remove(path)
    except OSError:
        pass
    return image


class PendingScreenshot:
    """A capture already under way; result() waits for it and returns the primary monitor."""

    def __init__(self) -> None:
        self._image: Image.Image | None = None
        self._tmp: str | None = None
        self._proc: subprocess.Popen | None = None
        self._out: str | None = None
        self._tools: list[tuple[list[str], str]] = []
        if sys.platform.startswith("linux") and _is_wayland():
            self._tmp = tempfile.mkdtemp(prefix="essential-shot-")
            self._tools = _wayland_cli_tools(self._tmp)
            self._launch_next()
        else:
            self._image = _grab_mss()  # direct grab: tens of milliseconds, nothing to overlap

    def _launch_next(self) -> bool:
        while self._tools:
            argv, self._out = self._tools.pop(0)
            try:
                self._proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                continue
        self._proc = None
        return False

    def _wait_cli(self) -> Image.Image | None:
        from PIL import Image
        while self._proc is not None:
            try:
                ok = self._proc.wait(timeout=15) == 0
            except subprocess.TimeoutExpired:
                self._proc.kill()
                ok = False
            if ok and self._out and os.path.exists(self._out) and os.path.getsize(self._out) > 0:
                with Image.open(self._out) as img:
                    return img.convert("RGB")
            self._launch_next()  # this tool failed: try the next one
        return None

    def result(self) -> Image.Image:
        if self._image is not None:
            return self._image
        try:
            monitors = _monitors()  # cheap, and done while the capture tool may still be running
            image = self._wait_cli() or _grab_wayland_portal()
        finally:
            if self._tmp:
                shutil.rmtree(self._tmp, ignore_errors=True)
                self._tmp = None
        if image is None:
            raise RuntimeError("No working Wayland screenshot backend (tried grim, spectacle, xdg-desktop-portal). "
                               "Install spectacle (KDE) or grim (wlroots).")
        box = _primary_crop_box(image.size, monitors)  # Wayland tools grab all monitors...
        self._image = image.crop(box) if box else image  # ...so crop to the primary one.
        return self._image


def start_screenshot() -> PendingScreenshot:
    """Begin capturing the primary monitor now; call .result() on the return value for the image."""
    return PendingScreenshot()

def take_screenshot() -> Image.Image:
    """Capture the primary monitor as an RGB image, choosing a backend per session type."""
    return start_screenshot().result()


if __name__ == "__main__":
    import time
    start = time.perf_counter()
    img = take_screenshot()
    print(f"captured {img.size[0]}x{img.size[1]} {img.mode} in {time.perf_counter() - start:.3f} s")
