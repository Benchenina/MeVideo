import sys
import os
import locale
from pathlib import Path

# Ensure locale compatibility for libmpv on Linux/macOS
try:
    locale.setlocale(locale.LC_NUMERIC, "C")
except locale.Error:
    pass

# Portable root directory (works both as .py script and frozen PyInstaller .exe)
if getattr(sys, "frozen", False):
    app_dir = os.path.dirname(os.path.abspath(sys.executable))
else:
    # app/config.py -> project root
    app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Allow Python to find libmpv-2.dll in the root folder as well as app/
if os.name == "nt":
    os.environ["PATH"] = app_dir + os.pathsep + os.environ.get("PATH", "")
    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(app_dir)

try:
    import mpv
except ImportError:
    print("ERROR: python-mpv is not installed or libmpv binary is missing.")
    print("Install with: pip install python-mpv")
    print("On Windows, also place libmpv-2.dll in this folder or on your PATH.")
    sys.exit(1)

VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv",
    ".m4v", ".mpg", ".mpeg", ".ts", ".m2ts", ".3gp", ".ogv"
}
SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa", ".vtt", ".sub"}

# All config/data files stored right next to the app (portable mode)
CONFIG_DIR = Path(app_dir)
HISTORY_FILE = CONFIG_DIR / "playback_history.json"
FAVORITES_FILE = CONFIG_DIR / "favorites.json"
PLAYLISTS_FILE = CONFIG_DIR / "playlists.json"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
THUMB_DIR = CONFIG_DIR / "thumbnails"

DEFAULT_SHORTCUTS = {
    "play_pause": "Space",
    "seek_forward": "Right",
    "seek_backward": "Left",
    "vol_up": "Up",
    "vol_down": "Down",
    "mute": "M",
    "fullscreen": "F",
    "next_video": "N",
    "prev_video": "P",
    "screenshot": "S",
    "sub_delay_minus": "Z",
    "sub_delay_plus": "X",
    "frame_step_forward": ";",
    "frame_step_back": ",",
    "toggle_favorite": "H",
    "open_file": "Ctrl+O",
}

DEFAULT_SETTINGS = {
    "accent_color": "#6366f1",
    "follow_windows_accent": True,
    "match_video_accent": False,
    "color_anim_mode": "fade",  # "fade" or "shift_right"
    "hide_resume_button": True,
    "hide_side_arrows": False,
    "track_watch_history": True,
    "lock_favorites_only": False,
    "transport_position": "center",  # "left" or "center"
    "auto_play_next": True,
    "loop_mode": "off",       # "off", "all", "one"
    "shuffle_mode": False,    # False = sequential, True = random
    "seek_step_seconds": 5,
    "volume_step": 5,
    "autohide_ms": 1000,
    "window_width": 1060,
    "window_height": 630,
    "shortcuts": dict(DEFAULT_SHORTCUTS),
}
