from notifypy import Notify
import random

from frontend.qt.user_note_popup import ask_for_note

from backend.screenshot import take_screenshot
from frontend.assets import LOGO_PNG
from frontend.qt.first_run import ensure_setup

WAIT_MESSAGE_START = [
    "Imagining", "Cooking", "Sticking together", "Painting"
]

def send_notification():
    notification = Notify()

    notification.application_name = "Desktop Essential Space"
    notification.title = "Desktop Essential Space"
    notification.icon = str(LOGO_PNG)
    notification.message = f"{random.choice(WAIT_MESSAGE_START)} this special thought for you..."

    notification.send(block=False)

def main():
    import sys
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("EssentialSpace")
    app.setOrganizationName("EssentialSpace")
    app.setDesktopFileName("essential-space-capture")  # Wayland: this process is the capture entry

    if not ensure_setup():
        return

    user_image = take_screenshot()

    user_note = ask_for_note(user_image)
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
