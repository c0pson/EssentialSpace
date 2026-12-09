"""Primary-monitor screen capture, with a backend chosen per session type.

- X11 / Windows / macOS -> mss (grabs the primary monitor directly).
- Wayland               -> a native compositor tool (grim on wlroots, spectacle
                           on KDE) captures the full desktop prompt-free, then it
                           is cropped to the primary monitor. The xdg-desktop-
                           portal is used only as a fallback (it may prompt).
"""
from urllib.parse import urlparse, unquote
import subprocess
import tempfile
import secrets
import shutil
import sys
import os

from PIL import Image


def _is_wayland() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"

def _primary_crop_box(full_size: tuple[int, int]) -> tuple[int, int, int, int] | None:
    """Crop box for the primary monitor within a full-desktop capture, or None.

    mss reports per-monitor geometry even on Wayland (via XWayland), so we use it
    to locate the primary output and map it onto the captured pixels.
    """
    import mss
    with mss.MSS() as sct:
        monitors = sct.monitors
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

def _grab_mss() -> Image.Image:
    import mss
    with mss.MSS() as sct:
        shot = sct.grab(sct.monitors[1])  # [1] = primary monitor; [0] = all combined
        return Image.frombytes("RGB", shot.size, shot.rgb)

def _grab_wayland_cli(out: str) -> bool:
    # Native compositor tools: prompt-free, unlike the portal.
    tools = [
        ("grim", ["grim", out]),                                                    # wlroots: Sway, Hyprland
        ("spectacle", ["spectacle", "--background", "--nonotify", "--fullscreen",   # KDE / KWin
                       "--output", out]),
    ]
    for binary, argv in tools:
        if shutil.which(binary) is None:
            continue
        try:
            subprocess.run(argv, check=True, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            continue
        if os.path.exists(out) and os.path.getsize(out) > 0:
            return True
    return False

def _grab_wayland_portal() -> Image.Image | None:
    # xdg-desktop-portal: desktop-agnostic fallback. May show a permission dialog.
    try:
        from jeepney import DBusAddress, new_method_call, MatchRule
        from jeepney.io.blocking import open_dbus_connection
    except ImportError:
        return None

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

def _grab_wayland_full() -> Image.Image:
    """Full-desktop capture on Wayland (all monitors)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "shot.png")
        if _grab_wayland_cli(out):
            with Image.open(out) as img:
                return img.convert("RGB")
    image = _grab_wayland_portal()
    if image is not None:
        return image
    raise RuntimeError("No working Wayland screenshot backend (tried grim, spectacle, xdg-desktop-portal). Install spectacle (KDE) or grim (wlroots).")

def take_screenshot() -> Image.Image:
    """Capture the primary monitor as an RGB image, choosing a backend per session type."""
    if sys.platform.startswith("linux") and _is_wayland():
        image = _grab_wayland_full()  # Wayland tools grab all monitors...
        box = _primary_crop_box(image.size)
        return image.crop(box) if box else image  # ...so crop to the primary one.
    return _grab_mss()


if __name__ == "__main__":
    img = take_screenshot()
    print(f"captured {img.size[0]}x{img.size[1]} {img.mode}")
