"""Capture entry point: screenshot the screen, ask for a note, turn both into a note.

The capture is started before anything else and runs alongside the slow start-up
(Qt, the setup check's ollama / huggingface imports, building the popup), so the
popup opens as soon as the screenshot is ready. Heavy imports therefore live
inside main(), after start_screenshot().
"""
from backend.screenshot import start_screenshot

WAIT_MESSAGE_START = [
    "Imagining", "Cooking", "Sticking together", "Painting"
]

def send_notification():
    import random
    from notifypy import Notify
    from frontend.assets import LOGO_PNG

    notification = Notify()

    notification.application_name = "Desktop Essential Space"
    notification.title = "Desktop Essential Space"
    notification.icon = str(LOGO_PNG)
    notification.message = f"{random.choice(WAIT_MESSAGE_START)} this special thought for you..."

    notification.send(block=False)

def main():
    pending = start_screenshot()  # first: everything below overlaps with the capture

    import sys
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("EssentialSpace")
    app.setOrganizationName("EssentialSpace")
    app.setDesktopFileName("essential-space-capture")  # Wayland: this process is the capture entry

    from frontend.qt.first_run import ensure_setup
    from frontend.qt.user_note_popup import UserNotePopup, ask_for_note
    popup = UserNotePopup()  # built now, shown once the screenshot is in

    user_image = pending.result()  # wait before ensure_setup: a setup dialog must not end up in the shot

    if not ensure_setup():
        return

    user_note = ask_for_note(user_image, popup)
    if user_note is None:
        return
    from backend.config import ConfigParser
    from backend.performance import lower_priority
    from backend.process import process
    config = ConfigParser()
    lower_priority(config.get_performance())  # the desktop keeps priority over the note-making
    send_notification()
    process(user_image, user_note, config)


if __name__ == "__main__":
    main()
