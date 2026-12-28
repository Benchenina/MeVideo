import os
import sys
import ctypes
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from app.config import app_dir
from app.player import MeVideo


def find_app_icon_path() -> Path | None:
    candidates = [
        Path(app_dir) / "MeVideo.ico",
    ]
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "MeVideo.ico")
    for p in candidates:
        if p.is_file():
            return p
    return None


if __name__ == "__main__":
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MeVideo.Player.App")
        except Exception:
            pass

    app = QApplication(sys.argv)
    ico_path = find_app_icon_path()
    app_icon = QIcon(str(ico_path)) if ico_path else QIcon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    init_file = sys.argv[1] if len(sys.argv) > 1 else None
    player = MeVideo(init_file)
    if not app_icon.isNull():
        player.setWindowIcon(app_icon)
    player.setWindowState(Qt.WindowState.WindowNoState)
    player.showNormal()
    sys.exit(app.exec())
