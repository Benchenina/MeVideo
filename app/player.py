import os
import json
import ctypes
import random
import time
from pathlib import Path
from PyQt6.QtCore import Qt, QTimer, QPoint, QEvent, QSize, QRect, QFile, QStandardPaths
from PyQt6.QtGui import (
    QMouseEvent, QWheelEvent, QDragEnterEvent, QDropEvent, QKeyEvent,
    QAction, QColor, QKeySequence, QRegion, QPainterPath, QCursor, QImage
)
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QSlider, QLabel, QFileDialog, QComboBox, QMenu,
    QSizeGrip, QFrame, QMessageBox, QDialog, QInputDialog, QKeySequenceEdit, QSpinBox
)
from app.config import (
    app_dir, mpv, HISTORY_FILE, FAVORITES_FILE,
    PLAYLISTS_FILE, SETTINGS_FILE, VIDEO_EXTENSIONS, SUBTITLE_EXTENSIONS,
    DEFAULT_SHORTCUTS, DEFAULT_SETTINGS
)
from app.theme import (
    get_windows_accent_color, extract_dominant_color_from_image,
    make_icon, format_time, lighten_hex, _accent_gradient_css
)
from app.widgets import SeekSlider, OverlayBarFrame, RoundedContainer, ScreenshotBlinkOverlay
from app.overlays import SideNavArrow, VolumeOSD, FavoriteOSD
from app.sidebar import AnimatedSideBar
from app.dialogs import SettingsDialog, AudioMixerDialog

_user32 = None
if os.name == "nt":
    from ctypes import wintypes
    _user32 = ctypes.WinDLL("user32")
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.WindowFromPoint.argtypes = [wintypes.POINT]
    _user32.WindowFromPoint.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]

# The only event types the application-wide filter cares about
_FILTERED_EVENTS = frozenset((
    QEvent.Type.KeyPress, QEvent.Type.MouseMove,
    QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
))


class MeVideo(QMainWindow):
    RESIZE_MARGIN = 8

    def __init__(self, initial_file: str = None):
        super().__init__()
        self.setWindowTitle("MeVideo")
        self.setMinimumSize(520, 340)
        self.setAcceptDrops(True)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.playlist = []
        self.current_index = -1
        self.current_file = None
        self.history = self._load_json(HISTORY_FILE, {})
        self.favorites = self._load_json(FAVORITES_FILE, [])
        self.playlists = self._load_json(PLAYLISTS_FILE, {})
        self.settings = self._load_settings()
        saved_w = max(520, int(self.settings.get("window_width", 1060)))
        saved_h = max(340, int(self.settings.get("window_height", 630)))
        # Guard against a previously saved maximized size in settings.json
        screen = QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            if saved_w >= avail.width() - 10 and saved_h >= avail.height() - 10:
                saved_w = min(1060, max(520, avail.width() - 120))
                saved_h = min(630, max(340, avail.height() - 120))
        self.resize(saved_w, saved_h)
        self._normal_window_size = (saved_w, saved_h)
        self.pending_resume_pos = None
        self.eof_handled = False
        self.current_upscale_mode = "off"
        self._pre_fav_lock_playlist = None
        self._video_accent_color = None
        self._last_video_color_sample = 0.0
        self._displayed_accent_hex = self._get_target_accent_color()
        self._accent_anim_start = QColor(self._displayed_accent_hex)
        self._accent_anim_target = QColor(self._displayed_accent_hex)
        self._accent_anim_progress = 1.0
        self._accent_anim_timer = QTimer(self)
        self._accent_anim_timer.setInterval(24)
        self._accent_anim_timer.timeout.connect(self._step_accent_fade)
        self._accent_shift_prev_hex = self._displayed_accent_hex
        self._accent_shift_next_hex = self._displayed_accent_hex
        self._accent_shift_progress = 1.0
        self._accent_shift_active = False
        self._sampling_accent = False
        self._pending_style_flush = False

        self.is_fullscreen = False
        self._was_maximized_before_fullscreen = False
        self.always_on_top = False
        self.drag_pos = None
        self.resize_edges = None
        self.resize_start_geo = None
        self.resize_start_pos = None
        self.user_dragging_seek = False
        self.video_duration = 0.0
        self.controls_visible = True
        self.top_bar_visible = True
        self._app_menu_closed_at = 0.0
        self._applied_css = None
        self._last_hover_key = None
        self._was_minimized = False
        self._override_cursor_active = False
        self._loaded_at = 0.0
        self._playing_icon = False
        self._wheel_accum = 0
        self._mixer_state = {}
        self._closing = False
        self._title_restore_timer = QTimer(self)
        self._title_restore_timer.setSingleShot(True)
        self._title_restore_timer.setInterval(2500)
        self._title_restore_timer.timeout.connect(self._restore_title)

        self._build_ui()
        self._init_mpv()
        self._apply_styles(fullscreen=False)
        self._update_loop_ui()
        self._update_shuffle_ui()
        self._update_window_mask()
        self._refresh_side_arrows()

        self.ui_timer = QTimer(self)
        self.ui_timer.setInterval(200)
        self.ui_timer.timeout.connect(self._update_playback_state)
        self.ui_timer.start()

        self.hide_timer = QTimer(self)
        self.hide_timer.setInterval(int(self.settings.get("autohide_ms", 2600)))
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self._auto_hide_controls)

        self.cursor_hide_timer = QTimer(self)
        self.cursor_hide_timer.setInterval(max(1000, int(self.settings.get("autohide_ms", 2600))))
        self.cursor_hide_timer.setSingleShot(True)
        self.cursor_hide_timer.timeout.connect(self._hide_fullscreen_cursor)
        self._last_cursor_pos = None

        self.setMouseTracking(True)
        QApplication.instance().installEventFilter(self)

        if initial_file and os.path.isfile(initial_file):
            self.load_file(initial_file)

    # ------------------------------------------------------------------
    # Active Accent Color & Rounded Window Mask
    # ------------------------------------------------------------------
    def _get_target_accent_color(self) -> str:
        if self.settings.get("match_video_accent", False) and self._video_accent_color:
            return self._video_accent_color
        if self.settings.get("follow_windows_accent", False):
            return get_windows_accent_color()
        return self.settings.get("accent_color", "#6366f1")

    def _get_accent_color(self) -> str:
        if hasattr(self, "_displayed_accent_hex") and self._displayed_accent_hex:
            return self._displayed_accent_hex
        return self._get_target_accent_color()

    def _get_accent_css_value(self) -> str:
        if self._accent_shift_active and self._accent_shift_progress < 1.0:
            return _accent_gradient_css(
                self._accent_shift_prev_hex,
                self._accent_shift_next_hex,
                self._accent_shift_progress,
            )
        return self._get_accent_color()

    def _fade_to_accent_color(self, new_hex: str):
        target = QColor(new_hex)
        if not target.isValid():
            return
        cur_hex = self._accent_shift_next_hex if self._accent_shift_active else self._get_accent_color()
        cur = QColor(cur_hex)
        if cur.name() == target.name():
            return
        mode = self.settings.get("color_anim_mode", "fade")
        if mode == "none":
            self._accent_anim_timer.stop()
            self._accent_shift_active = False
            self._accent_shift_progress = 1.0
            self._accent_anim_progress = 1.0
            self._displayed_accent_hex = target.name()
            self._pending_style_flush = False
            self._apply_styles(fullscreen=self.is_fullscreen)
            self._update_loop_ui()
            self._update_shuffle_ui()
            if self.sidebar.is_open:
                self._sync_sidebar()
            return
        if mode == "shift_right":
            self._accent_shift_prev_hex = self._get_accent_color()
            self._accent_shift_next_hex = target.name()
            self._accent_shift_progress = 0.0
            self._accent_shift_active = True
            self._accent_anim_timer.setInterval(24)
            if not self._accent_anim_timer.isActive():
                self._accent_anim_timer.start()
            return
        self._accent_shift_active = False
        self._accent_anim_start = cur
        self._accent_anim_target = target
        self._accent_anim_progress = 0.0
        self._accent_anim_timer.setInterval(33)
        if not self._accent_anim_timer.isActive():
            self._accent_anim_timer.start()

    def _step_accent_fade(self):
        if self._accent_shift_active:
            # Quick, noticeable left-to-right swipe (~420ms) on colored elements only
            self._accent_shift_progress = min(1.0, self._accent_shift_progress + 0.06)
            p = self._accent_shift_progress
            self._apply_styles(fullscreen=self.is_fullscreen)
            if p >= 1.0:
                self._accent_shift_active = False
                self._accent_shift_progress = 1.0
                self._displayed_accent_hex = self._accent_shift_next_hex
                self._accent_anim_timer.stop()
                self._apply_styles(fullscreen=self.is_fullscreen)
                self._update_loop_ui()
                self._update_shuffle_ui()
                if self.sidebar.is_open:
                    self._sync_sidebar()
            return

        # ~30fps cubic-out fade (~330ms) to avoid QSS re-parse lag on animated videos
        self._accent_anim_progress = min(1.0, self._accent_anim_progress + 0.20)
        t = 1.0 - (1.0 - self._accent_anim_progress) ** 3
        s, e = self._accent_anim_start, self._accent_anim_target
        r = int(s.red() + (e.red() - s.red()) * t)
        g = int(s.green() + (e.green() - s.green()) * t)
        b = int(s.blue() + (e.blue() - s.blue()) * t)
        next_hex = QColor(r, g, b).name()
        bar_fading = self.is_fullscreen and (
            self.control_bar._fade_timer.isActive() or self.title_bar._fade_timer.isActive()
        )
        if bar_fading:
            self._pending_style_flush = True
            return
        if next_hex != self._displayed_accent_hex or self._accent_anim_progress >= 1.0:
            self._displayed_accent_hex = next_hex
            self._apply_styles(fullscreen=self.is_fullscreen)
            self._pending_style_flush = False
        if self._accent_anim_progress >= 1.0:
            self._displayed_accent_hex = e.name()
            self._accent_anim_timer.stop()
            if self._pending_style_flush:
                self._apply_styles(fullscreen=self.is_fullscreen)
                self._pending_style_flush = False
            self._update_loop_ui()
            self._update_shuffle_ui()
            if self.sidebar.is_open:
                self._sync_sidebar()

    def _color_distance(self, hex_a: str, hex_b: str) -> float:
        a, b = QColor(hex_a), QColor(hex_b)
        if not a.isValid() or not b.isValid():
            return 999.0
        return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())

    def _sample_video_accent_color(self, force: bool = False):
        if (
            self._closing
            or not self.settings.get("match_video_accent", False)
            or not self.current_file
            or not self.mpv
            or self._sampling_accent
        ):
            return
        now = time.monotonic()
        if not force and (now - self._last_video_color_sample < 1.8):
            return
        self._sampling_accent = True
        self._last_video_color_sample = now
        try:
            # Grab the frame straight into memory: no JPEG encode or temp file
            shot = self.mpv.command("screenshot-raw", "video")
            if shot.get("format") != "bgr0":
                return
            data = shot["data"]  # must outlive the QImage that wraps it
            image = QImage(data, shot["w"], shot["h"], shot["stride"], QImage.Format.Format_RGB32)
            col = extract_dominant_color_from_image(image)
            if col and (
                force
                or not self._video_accent_color
                or self._color_distance(col, self._video_accent_color) >= 24.0
            ):
                self._video_accent_color = col
                self._fade_to_accent_color(col)
        except Exception:
            pass
        finally:
            self._sampling_accent = False

    def _update_window_mask(self):
        if self.is_fullscreen or self.isMaximized():
            self.clearMask()
        else:
            path = QPainterPath()
            path.addRoundedRect(0, 0, self.width(), self.height(), 14, 14)
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def _is_screen_filling_size(self, w: int, h: int) -> bool:
        screen = self.screen() or QApplication.primaryScreen()
        if not screen:
            return False
        avail = screen.availableGeometry()
        return w >= avail.width() - 12 and h >= avail.height() - 12

    def resizeEvent(self, event):
        super().resizeEvent(event)
        state = self.windowState()
        is_normal_state = (
            not self.is_fullscreen
            and not self.isMaximized()
            and not (state & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen | Qt.WindowState.WindowMinimized))
        )
        if is_normal_state:
            w = max(520, self.width())
            h = max(340, self.height())
            if not self._is_screen_filling_size(w, h):
                self._normal_window_size = (w, h)
                self.settings["window_width"] = w
                self.settings["window_height"] = h
        self._update_window_mask()
        if self.is_fullscreen:
            self._position_fullscreen_bars()
        self.sidebar.reposition(self.geometry())
        self._position_side_arrows()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._position_fullscreen_bars()
        self.sidebar.reposition(self.geometry())
        self._position_side_arrows()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() != QEvent.Type.WindowStateChange or not hasattr(self, "cursor_hide_timer"):
            return
        state = self.windowState()
        if state & Qt.WindowState.WindowMinimized:
            self._on_minimized()
        else:
            # Fullscreen was ended by the OS (e.g. a window-manager shortcut)
            if self.is_fullscreen and not (state & Qt.WindowState.WindowFullScreen):
                self.is_fullscreen = False
                was_max = self._was_maximized_before_fullscreen
                self._was_maximized_before_fullscreen = False
                self._leave_fullscreen_ui()
                if was_max:
                    self.setWindowState(
                        (self.windowState() & ~Qt.WindowState.WindowFullScreen)
                        | Qt.WindowState.WindowMaximized
                    )
                    QTimer.singleShot(0, self.showMaximized)
            if self._was_minimized:
                self._on_restored()
        self._update_window_mask()

    def _on_minimized(self):
        """Put away every floating overlay so nothing is left on screen."""
        if self._was_minimized:
            return
        self._was_minimized = True
        self.cursor_hide_timer.stop()
        self._restore_fullscreen_cursor()
        for w in (self.left_arrow_btn, self.right_arrow_btn, self.volume_osd,
                  self.favorite_osd, self.screenshot_blink, self.sidebar):
            w.hide()
        # A hidden button never receives a leave event; clear its stuck hover state
        for bar in (self.title_bar, self.control_bar):
            for btn in bar.findChildren(QPushButton):
                btn.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
        if self.is_fullscreen:
            self.hide_timer.stop()
            for bar in (self.title_bar, self.control_bar):
                bar._fade_timer.stop()
                bar._fade_dir = 0
                bar.hide()
            self.controls_visible = False
            self.top_bar_visible = False

    def _on_restored(self):
        self._was_minimized = False
        if self.sidebar.is_open:
            self.sidebar.show()
            self.sidebar.reposition(self.geometry())
        if self.is_fullscreen:
            self._position_fullscreen_bars()
            self.cursor_hide_timer.start()

    # ------------------------------------------------------------------
    # Cursor hit-testing
    # ------------------------------------------------------------------
    def _cursor_over_app(self) -> bool:
        """True only if the window actually under the mouse belongs to this player."""
        if _user32 is not None:
            point = wintypes.POINT()
            if not _user32.GetCursorPos(ctypes.byref(point)):
                return False
            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(_user32.WindowFromPoint(point), ctypes.byref(pid))
            return pid.value == os.getpid()
        return QApplication.topLevelAt(QCursor.pos()) is not None

    def _cursor_over(self, window: QWidget) -> bool:
        # underMouse() can stay True after a widget is hidden, so test geometry instead
        return (
            window.isVisible()
            and window.geometry().contains(QCursor.pos())
            and self._cursor_over_app()
        )

    # ------------------------------------------------------------------
    # Edge / Corner Resize Detection (works across all child widgets)
    # ------------------------------------------------------------------
    def _hit_test_edges_global(self, global_pos: QPoint):
        if self.is_fullscreen or self.isMaximized():
            return None
        geo = self.geometry()
        m = self.RESIZE_MARGIN
        gx, gy = global_pos.x(), global_pos.y()
        if not geo.adjusted(-m, -m, m, m).contains(global_pos):
            return None
        left = gx <= geo.left() + m
        right = gx >= geo.right() - m
        top = gy <= geo.top() + m
        bottom = gy >= geo.bottom() - m
        if not (left or right or top or bottom):
            return None
        return (left, right, top, bottom)

    def _cursor_for_edges(self, edges):
        if not edges:
            return Qt.CursorShape.ArrowCursor
        left, right, top, bottom = edges
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        if top or bottom:
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def _apply_resize_cursor(self, edges):
        if edges:
            cur = self._cursor_for_edges(edges)
            self.setCursor(cur)
            self.video_widget.setCursor(cur)
            self.title_bar.setCursor(cur)
            self.control_bar.setCursor(cur)
        else:
            self.unsetCursor()
            self.video_widget.unsetCursor()
            self.title_bar.unsetCursor()
            self.control_bar.unsetCursor()

    # ------------------------------------------------------------------
    # Portable JSON Persistence
    # ------------------------------------------------------------------
    def _load_json(self, path: Path, default):
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return data if isinstance(data, type(default)) else default
            except Exception:
                return default
        return default

    def _save_json(self, path: Path, data):
        # Write to a temp file first so a crash can't leave a truncated file behind
        try:
            text = json.dumps(data, indent=2)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            try:
                os.replace(tmp, path)
            except OSError:
                path.write_text(text, encoding="utf-8")
                tmp.unlink(missing_ok=True)
        except Exception:
            pass

    def _load_settings(self) -> dict:
        loaded = self._load_json(SETTINGS_FILE, {})
        merged = json.loads(json.dumps(DEFAULT_SETTINGS))
        if isinstance(loaded, dict):
            for k, v in loaded.items():
                if k == "shortcuts" and isinstance(v, dict):
                    merged["shortcuts"].update(v)
                else:
                    merged[k] = v
        return merged

    def _save_settings(self):
        self._save_json(SETTINGS_FILE, self.settings)

    def _save_history(self):
        if not bool(self.settings.get("track_watch_history", True)):
            return
        if self.current_file and self.mpv:
            try:
                # While mpv is still switching files, time_pos belongs to another video
                if self.mpv.path != self.current_file:
                    return
                pos = self.mpv.time_pos
                dur = self.mpv.duration
                if pos is not None and dur is not None and dur > 15:
                    if pos < dur - 5:
                        self.history[self.current_file] = round(float(pos), 2)
                    else:
                        self.history.pop(self.current_file, None)
                    self._save_json(HISTORY_FILE, self.history)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        self.container = RoundedContainer(self)
        self.setCentralWidget(self.container)

        self.root_layout = QVBoxLayout(self.container)
        self.root_layout.setContentsMargins(0, 0, 0, 0)
        self.root_layout.setSpacing(0)

        # ---- Top Title Bar ----
        self.title_bar = OverlayBarFrame("TitleBar", self.container)
        self.title_bar.setFixedHeight(40)
        self.title_bar.setMouseTracking(True)
        tb_layout = QHBoxLayout(self.title_bar)
        tb_layout.setContentsMargins(10, 0, 10, 0)
        tb_layout.setSpacing(6)

        self.menu_btn = QPushButton()
        self.menu_btn.setIcon(make_icon("menu", "#e4e4ec", 16))
        self.menu_btn.setIconSize(QSize(16, 16))
        self.menu_btn.setToolTip("Menu")
        self.menu_btn.setObjectName("TopBtn")
        self.menu_btn.setFixedSize(28, 28)
        self.menu_btn.clicked.connect(self.show_app_menu)
        tb_layout.addWidget(self.menu_btn)

        self.title_label = QLabel("MeVideo")
        self.title_label.setObjectName("TitleLabel")
        self.title_label.setMinimumWidth(1)  # long file names must not push the window buttons out
        tb_layout.addWidget(self.title_label, 1)

        self.pin_btn = QPushButton()
        self.pin_btn.setIcon(make_icon("pin", "#c8c8d8", 15))
        self.pin_btn.setIconSize(QSize(15, 15))
        self.pin_btn.setToolTip("Always on Top")
        self.pin_btn.setObjectName("TopBtn")
        self.pin_btn.setFixedSize(28, 28)
        self.pin_btn.clicked.connect(self.toggle_always_on_top)
        tb_layout.addWidget(self.pin_btn)

        self.min_btn = QPushButton()
        self.min_btn.setIcon(make_icon("minimize", "#c8c8d8", 15))
        self.min_btn.setIconSize(QSize(15, 15))
        self.min_btn.setToolTip("Minimize")
        self.min_btn.setObjectName("TopBtn")
        self.min_btn.setFixedSize(28, 28)
        self.min_btn.clicked.connect(self.showMinimized)
        tb_layout.addWidget(self.min_btn)

        self.max_btn = QPushButton()
        self.max_btn.setIcon(make_icon("maximize", "#c8c8d8", 13))
        self.max_btn.setIconSize(QSize(13, 13))
        self.max_btn.setToolTip("Maximize / Restore")
        self.max_btn.setObjectName("TopBtn")
        self.max_btn.setFixedSize(28, 28)
        self.max_btn.clicked.connect(self.toggle_maximize)
        tb_layout.addWidget(self.max_btn)

        self.close_btn = QPushButton()
        self.close_btn.setIcon(make_icon("close", "#c8c8d8", 14))
        self.close_btn.setIconSize(QSize(14, 14))
        self.close_btn.setToolTip("Close")
        self.close_btn.setObjectName("CloseBtn")
        self.close_btn.setFixedSize(28, 28)
        self.close_btn.clicked.connect(self.close)
        tb_layout.addWidget(self.close_btn)

        self.root_layout.addWidget(self.title_bar)

        # ---- Video Canvas ----
        self.video_widget = QWidget(self.container)
        self.video_widget.setObjectName("VideoSurface")
        self.video_widget.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.video_widget.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.video_widget.setMouseTracking(True)
        self.root_layout.addWidget(self.video_widget, 1)

        # ---- Bottom Control Bar ----
        self.control_bar = OverlayBarFrame("ControlBar", self.container)
        self.control_bar.setMouseTracking(True)
        self._build_control_bar_contents()
        self.root_layout.addWidget(self.control_bar)

        # ---- Animated Translucent Side Bar (Favorites & Current Playlist) ----
        self.sidebar = AnimatedSideBar(self)
        self.sidebar.videoSelected.connect(self._on_sidebar_video_selected)
        self.sidebar.favoriteRemoved.connect(self._remove_favorite_by_path)
        self.sidebar.favoriteLockToggled.connect(self.set_favorites_lock_enabled)

        # ---- Floating Side Arrow Buttons (Quick Previous / Next) ----
        self.left_arrow_btn = SideNavArrow("prev", self)
        self.left_arrow_btn.clicked.connect(self.play_previous)
        self.right_arrow_btn = SideNavArrow("next", self)
        self.right_arrow_btn.clicked.connect(self.play_next)

        # ---- Top-Center Fullscreen Volume OSD ----
        self.volume_osd = VolumeOSD(self)
        self.volume_osd.hide()

        # ---- Top-Center Fullscreen Favorite Pop-Up ----
        self.favorite_osd = FavoriteOSD(self)
        self.favorite_osd.hide()

        # ---- Thin Border Blink Indicator for Screenshots ----
        self.screenshot_blink = ScreenshotBlinkOverlay(self)
        self.screenshot_blink.hide()

        # Prevent buttons and sliders from stealing keyboard focus from shortcuts
        for w in self.findChildren(QPushButton):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for w in self.sidebar.findChildren(QPushButton):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.left_arrow_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.right_arrow_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.seek_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.vol_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.speed_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.aspect_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _build_control_bar_contents(self):
        cb_outer = QVBoxLayout(self.control_bar)
        cb_outer.setContentsMargins(14, 8, 14, 10)
        cb_outer.setSpacing(6)

        # Row 1: Speed selector (left) | time | seek bar | time | Aspect ratio selector (right)
        seek_row = QHBoxLayout()
        seek_row.setSpacing(8)

        self.speed_combo = QComboBox()
        self.speed_combo.setToolTip("Playback Speed")
        for s in ["0.5x", "0.75x", "1.0x", "1.25x", "1.5x", "2.0x", "2.5x", "3.0x"]:
            self.speed_combo.addItem(s)
        self.speed_combo.setCurrentText("1.0x")
        self.speed_combo.setFixedWidth(74)
        self.speed_combo.currentTextChanged.connect(self.set_speed)
        seek_row.addWidget(self.speed_combo)

        self.time_current = QLabel("00:00")
        self.time_current.setObjectName("TimeLabel")
        self.time_current.setFixedWidth(52)
        self.time_current.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        seek_row.addWidget(self.time_current)

        self.seek_slider = SeekSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.seekRequested.connect(self.seek_to)
        self.seek_slider.sliderPressed.connect(lambda: setattr(self, "user_dragging_seek", True))
        self.seek_slider.sliderReleased.connect(self._on_seek_released)
        seek_row.addWidget(self.seek_slider, 1)

        self.time_total = QLabel("00:00")
        self.time_total.setObjectName("TimeLabel")
        self.time_total.setFixedWidth(52)
        self.time_total.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        seek_row.addWidget(self.time_total)

        self.aspect_combo = QComboBox()
        self.aspect_combo.setToolTip("Aspect Ratio")
        for a in ["Auto", "16:9", "4:3", "21:9", "1:1"]:
            self.aspect_combo.addItem(a)
        self.aspect_combo.setFixedWidth(74)
        self.aspect_combo.currentTextChanged.connect(self.set_aspect_ratio)
        seek_row.addWidget(self.aspect_combo)

        cb_outer.addLayout(seek_row)

        # Row 2: Main controls (Prev/Play/Next positionable between Left and Middle via Settings)
        self.btn_row = QHBoxLayout()
        self.btn_row.setSpacing(4)
        btn_row = self.btn_row

        self.open_btn = QPushButton("Open")
        self.open_btn.setIcon(make_icon("folder", "#f0f0f5", 15))
        self.open_btn.setIconSize(QSize(15, 15))
        self.open_btn.setToolTip("Open Video File")
        self.open_btn.clicked.connect(self.open_file_dialog)

        self.prev_btn = QPushButton()
        self.prev_btn.setIcon(make_icon("prev", "#f0f0f5", 16))
        self.prev_btn.setIconSize(QSize(16, 16))
        self.prev_btn.setToolTip("Previous Video")
        self.prev_btn.setFixedWidth(36)
        self.prev_btn.clicked.connect(self.play_previous)

        self.play_btn = QPushButton()
        self.play_btn.setObjectName("PlayBtn")
        self.play_btn.setIcon(make_icon("play", "#ffffff", 18))
        self.play_btn.setIconSize(QSize(18, 18))
        self.play_btn.setToolTip("Play / Pause")
        self.play_btn.setFixedWidth(44)
        self.play_btn.clicked.connect(self.toggle_play_pause)

        self.next_btn = QPushButton()
        self.next_btn.setIcon(make_icon("next", "#f0f0f5", 16))
        self.next_btn.setIconSize(QSize(16, 16))
        self.next_btn.setToolTip("Next Video")
        self.next_btn.setFixedWidth(36)
        self.next_btn.clicked.connect(self.play_next)

        self.resume_container = QFrame()
        self.resume_container.setObjectName("ResumeContainer")
        rc_layout = QHBoxLayout(self.resume_container)
        rc_layout.setContentsMargins(0, 0, 2, 0)
        rc_layout.setSpacing(0)

        self.resume_btn = QPushButton("Resume")
        self.resume_btn.setObjectName("ResumeBtn")
        self.resume_btn.setIcon(make_icon("resume", "#ffffff", 14))
        self.resume_btn.setIconSize(QSize(14, 14))
        self.resume_btn.setToolTip("Continue where you left off")
        self.resume_btn.clicked.connect(self.resume_last_position)
        rc_layout.addWidget(self.resume_btn)

        self.resume_close_btn = QPushButton()
        self.resume_close_btn.setObjectName("ResumeCloseBtn")
        self.resume_close_btn.setIcon(make_icon("close", "#e0f2fe", 11))
        self.resume_close_btn.setIconSize(QSize(11, 11))
        self.resume_close_btn.setFixedSize(20, 20)
        self.resume_close_btn.setToolTip("Keep Resume button hidden (toggle in menu)")
        self.resume_close_btn.clicked.connect(self.enable_hide_resume_toggle)
        rc_layout.addWidget(self.resume_close_btn)
        self.resume_container.hide()

        self.mute_btn = QPushButton()
        self.mute_btn.setIcon(make_icon("vol_high", "#f0f0f5", 16))
        self.mute_btn.setIconSize(QSize(16, 16))
        self.mute_btn.setToolTip("Mute")
        self.mute_btn.setFixedWidth(34)
        self.mute_btn.clicked.connect(self.toggle_mute)

        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 200)
        self.vol_slider.setValue(100)
        self.vol_slider.setFixedWidth(86)
        self.vol_slider.setToolTip("Volume (up to 200% boost)")
        self.vol_slider.valueChanged.connect(self.set_volume)

        self.vol_label = QLabel("100%")
        self.vol_label.setObjectName("TimeLabel")
        self.vol_label.setFixedWidth(38)

        self.fav_btn = QPushButton()
        self.fav_btn.setIcon(make_icon("heart_outline", "#f0f0f5", 15))
        self.fav_btn.setIconSize(QSize(15, 15))
        self.fav_btn.setToolTip("Add / Remove from Favorites")
        self.fav_btn.setFixedSize(29, 28)
        self.fav_btn.clicked.connect(self.toggle_favorite)

        self.loop_btn = QPushButton()
        self.loop_btn.setFixedSize(29, 28)
        self.loop_btn.clicked.connect(self.cycle_loop_mode)

        self.shuffle_btn = QPushButton()
        self.shuffle_btn.setFixedSize(29, 28)
        self.shuffle_btn.clicked.connect(self.toggle_shuffle_mode)

        self.sub_btn = QPushButton()
        self.sub_btn.setIcon(make_icon("cc", "#f0f0f5", 16))
        self.sub_btn.setIconSize(QSize(16, 16))
        self.sub_btn.setToolTip("Subtitles & Audio Tracks")
        self.sub_btn.setFixedSize(29, 28)
        self.sub_btn.clicked.connect(self.show_tracks_menu)

        self.snap_btn = QPushButton()
        self.snap_btn.setIcon(make_icon("camera", "#f0f0f5", 15))
        self.snap_btn.setIconSize(QSize(15, 15))
        self.snap_btn.setToolTip("Take Screenshot")
        self.snap_btn.setFixedSize(29, 28)
        self.snap_btn.clicked.connect(self.take_screenshot)

        self.del_btn = QPushButton()
        self.del_btn.setIcon(make_icon("trash", "#f87171", 15))
        self.del_btn.setIconSize(QSize(15, 15))
        self.del_btn.setToolTip("Move Current Video to Recycle Bin")
        self.del_btn.setFixedSize(29, 28)
        self.del_btn.clicked.connect(self.delete_current_video)

        self.queue_btn = QPushButton()
        self.queue_btn.setIcon(make_icon("list", "#f0f0f5", 15))
        self.queue_btn.setIconSize(QSize(15, 15))
        self.queue_btn.setToolTip("Open Current Playlist Sidebar")
        self.queue_btn.setFixedSize(29, 28)
        self.queue_btn.clicked.connect(lambda: self.toggle_sidebar("playlist"))

        self.fs_btn = QPushButton()
        self.fs_btn.setIcon(make_icon("fullscreen", "#f0f0f5", 15))
        self.fs_btn.setIconSize(QSize(15, 15))
        self.fs_btn.setToolTip("Fullscreen")
        self.fs_btn.setFixedSize(29, 28)
        self.fs_btn.clicked.connect(self.toggle_fullscreen)

        self.size_grip = QSizeGrip(self.control_bar)
        self.size_grip.setFixedSize(16, 16)

        self._apply_transport_position()
        cb_outer.addLayout(btn_row)

    def _apply_transport_position(self):
        layout = self.btn_row
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(self.control_bar)

        pos = self.settings.get("transport_position", "left")
        layout.addWidget(self.open_btn)

        if pos == "center":
            # Left: Open + Volume; Middle: Prev / Play / Next / Resume; Right: Utility controls
            layout.addSpacing(4)
            layout.addWidget(self.mute_btn)
            layout.addWidget(self.vol_slider)
            layout.addWidget(self.vol_label)
            layout.addStretch(1)
            layout.addWidget(self.prev_btn)
            layout.addWidget(self.play_btn)
            layout.addWidget(self.next_btn)
            layout.addWidget(self.resume_container)
            layout.addStretch(1)
        else:
            layout.addWidget(self.prev_btn)
            layout.addWidget(self.play_btn)
            layout.addWidget(self.next_btn)
            layout.addWidget(self.resume_container)
            layout.addSpacing(4)
            layout.addWidget(self.mute_btn)
            layout.addWidget(self.vol_slider)
            layout.addWidget(self.vol_label)
            layout.addStretch(1)

        for w in (
            self.fav_btn, self.loop_btn, self.shuffle_btn,
            self.sub_btn, self.snap_btn, self.del_btn,
            self.queue_btn, self.fs_btn
        ):
            layout.addWidget(w)
        layout.addWidget(self.size_grip, 0, Qt.AlignmentFlag.AlignBottom)

    # ------------------------------------------------------------------
    # Engine Initialization
    # ------------------------------------------------------------------
    def _init_mpv(self):
        self.mpv = mpv.MPV(
            wid=str(int(self.video_widget.winId())),
            hwdec="auto",
            vo="gpu",
            keep_open="yes",
            sub_auto="fuzzy",
            volume_max=200,
            volume=100,
            osc=False,
            input_default_bindings=False,
            input_vo_keyboard=False,
        )

    # ------------------------------------------------------------------
    # Styling
    # ------------------------------------------------------------------
    def _apply_styles(self, fullscreen: bool = False):
        accent = self._get_accent_color()
        accent_css = self._get_accent_css_value()
        accent_hover = lighten_hex(self._accent_shift_next_hex if self._accent_shift_active else accent, 1.18)

        if fullscreen:
            container_css = """
                #MainContainer {
                    background-color: #000000;
                    border: none;
                    border-radius: 0px;
                }
            """
            bars_css = """
                #ControlBar, #TitleBar {
                    background: transparent;
                    border: none;
                }
            """
        else:
            container_css = """
                #MainContainer {
                    background-color: #141418;
                    border: 1px solid #2d2d36;
                    border-radius: 14px;
                }
            """
            bars_css = """
                #TitleBar {
                    background-color: #1b1b22;
                    border-top-left-radius: 14px;
                    border-top-right-radius: 14px;
                }
                #ControlBar {
                    background-color: #1b1b22;
                    border-bottom-left-radius: 14px;
                    border-bottom-right-radius: 14px;
                    border: none;
                }
            """

        css = container_css + bars_css + f"""
            #TitleLabel {{
                color: #e4e4ec;
                background: transparent;
                font-size: 13px;
                font-weight: 600;
            }}
            #VideoSurface {{
                background-color: #000000;
            }}
            #TimeLabel {{
                color: #e2e2ee;
                background: transparent;
                font-size: 12px;
                font-family: monospace;
            }}
            QPushButton {{
                background-color: rgba(45, 45, 58, 220);
                color: #f0f0f5;
                border: none;
                border-radius: 7px;
                padding: 4px 6px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: rgba(65, 65, 84, 240);
            }}
            #PlayBtn {{
                background: {accent_css};
                font-weight: bold;
            }}
            #PlayBtn:hover {{
                background: {accent_hover};
            }}
            #ResumeContainer {{
                background: {accent_css};
                border-radius: 8px;
            }}
            #ResumeBtn {{
                background-color: transparent;
                color: #ffffff;
                font-weight: 600;
                padding: 5px 6px 5px 9px;
                border-radius: 8px;
            }}
            #ResumeBtn:hover {{
                background-color: rgba(255, 255, 255, 30);
            }}
            #ResumeCloseBtn {{
                background-color: transparent;
                border-radius: 6px;
                padding: 0px;
                margin-right: 2px;
            }}
            #ResumeCloseBtn:hover {{
                background-color: rgba(0, 0, 0, 60);
            }}
            #TopBtn {{
                background-color: transparent;
                border-radius: 6px;
                padding: 2px;
            }}
            #TopBtn:hover {{
                background-color: rgba(80, 80, 100, 180);
            }}
            #CloseBtn {{
                background-color: transparent;
                border-radius: 6px;
                padding: 2px;
            }}
            #CloseBtn:hover {{
                background-color: #e11d48;
            }}
            QComboBox {{
                background-color: rgba(45, 45, 58, 220);
                color: #f0f0f5;
                border: none;
                border-radius: 8px;
                padding: 3px 22px 3px 7px;
                font-size: 11px;
            }}
            QComboBox:hover {{
                background-color: rgba(65, 65, 84, 240);
            }}
            QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 18px;
                border: none;
                border-top-right-radius: 8px;
                border-bottom-right-radius: 8px;
                background: transparent;
            }}
            QComboBox::down-arrow {{
                image: none;
                width: 0px;
                height: 0px;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #e2e2ee;
                margin-right: 5px;
            }}
            QComboBox QAbstractItemView {{
                background-color: #1f1f28;
                color: #f0f0f5;
                border: 1px solid #353545;
                border-radius: 8px;
                selection-background-color: {accent};
                outline: 0;
            }}
            QSlider {{
                background: transparent;
            }}
            QSlider::groove:horizontal {{
                height: 5px;
                background: rgba(255, 255, 255, 55);
                border-radius: 2px;
            }}
            QSlider::sub-page:horizontal {{
                background: {accent_css};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                width: 12px;
                height: 12px;
                margin: -4px 0;
                border-radius: 6px;
                background: #ffffff;
            }}
            QToolTip {{
                background-color: #22222c;
                color: #ffffff;
                border: 1px solid #3f3f4f;
                border-radius: 6px;
                padding: 3px 6px;
            }}
        """
        if css != self._applied_css:  # re-polishing the whole window is expensive
            self._applied_css = css
            self.setStyleSheet(css)

        if self.always_on_top:
            self.pin_btn.setStyleSheet(f"background-color: {accent}; border-radius: 6px;")
        if hasattr(self, "left_arrow_btn"):
            self.left_arrow_btn.set_accent_color(accent)
            self.right_arrow_btn.set_accent_color(accent)
        if hasattr(self, "volume_osd"):
            self.volume_osd.set_accent_color(accent)
        if hasattr(self, "screenshot_blink"):
            self.screenshot_blink.set_accent_color(accent)

    # ------------------------------------------------------------------
    # Sidebar Helpers
    # ------------------------------------------------------------------
    def _sync_sidebar(self):
        self.sidebar.update_data(
            self.favorites, self.playlist, self.current_file, self._get_accent_color(),
            self.history, bool(self.settings.get("track_watch_history", True)),
            bool(self.settings.get("lock_favorites_only", False))
        )

    def toggle_sidebar(self, mode: str):
        if mode == "history" and not bool(self.settings.get("track_watch_history", True)):
            return
        if self.sidebar.is_open and self.sidebar.mode == mode:
            self.sidebar.slide_close()
        else:
            self._sync_sidebar()
            self.sidebar.slide_open(mode, self.geometry())

    def set_favorites_lock_enabled(self, enabled: bool):
        enabled = bool(enabled)
        self.settings["lock_favorites_only"] = enabled
        self._save_settings()
        if enabled:
            if self._pre_fav_lock_playlist is None:
                self._pre_fav_lock_playlist = list(self.playlist)
            favs = [str(Path(p).resolve()) for p in self.favorites if os.path.isfile(p)]
            if favs:
                self.playlist = favs
                cur_norm = os.path.normcase(self.current_file) if self.current_file else None
                self.current_index = next((i for i, p in enumerate(self.playlist) if os.path.normcase(p) == cur_norm), -1)
        else:
            if self._pre_fav_lock_playlist is not None:
                restored = list(self._pre_fav_lock_playlist)
                self._pre_fav_lock_playlist = None
                if restored:
                    self.playlist = restored
                    cur_norm = os.path.normcase(self.current_file) if self.current_file else None
                    self.current_index = next((i for i, p in enumerate(self.playlist) if os.path.normcase(p) == cur_norm), -1)
            elif self.current_file and os.path.isfile(self.current_file):
                self._scan_folder(self.current_file)
        self._sync_sidebar()

    def _get_cycle_pool(self) -> list:
        if bool(self.settings.get("lock_favorites_only", False)):
            favs = [str(Path(p).resolve()) for p in self.favorites if os.path.isfile(p)]
            if favs:
                return favs
        return list(self.playlist)

    def _on_sidebar_video_selected(self, path: str, from_playlist: bool):
        if bool(self.settings.get("lock_favorites_only", False)) and not from_playlist:
            favs = [str(Path(p).resolve()) for p in self.favorites if os.path.isfile(p)]
            if favs:
                self.load_file(path, custom_playlist=favs)
                return
        if from_playlist:
            self.load_file(path, custom_playlist=self.playlist)
        else:
            self.load_file(path)

    # ------------------------------------------------------------------
    # Loop & Shuffle UI
    # ------------------------------------------------------------------
    def _update_loop_ui(self):
        mode = self.settings.get("loop_mode", "off")
        accent = self._get_accent_color()
        if mode == "off":
            self.loop_btn.setIcon(make_icon("loop_all", "#9898aa", 15))
            self.loop_btn.setStyleSheet("")
            self.loop_btn.setToolTip("Loop: Off (click for Loop All)")
        elif mode == "all":
            self.loop_btn.setIcon(make_icon("loop_all", "#ffffff", 15))
            self.loop_btn.setStyleSheet(f"background-color: {accent}; border-radius: 8px;")
            self.loop_btn.setToolTip("Loop: All Videos (click for Loop 1)")
        else:
            self.loop_btn.setIcon(make_icon("loop_one", "#ffffff", 15))
            self.loop_btn.setStyleSheet(f"background-color: {accent}; border-radius: 8px;")
            self.loop_btn.setToolTip("Loop: Current Video (click for Off)")

    def cycle_loop_mode(self):
        order = ["off", "all", "one"]
        current = self.settings.get("loop_mode", "off")
        nxt = order[(order.index(current) + 1) % len(order)] if current in order else "all"
        self.settings["loop_mode"] = nxt
        self._save_settings()
        self._update_loop_ui()

    def _update_shuffle_ui(self):
        is_shuffle = bool(self.settings.get("shuffle_mode", False))
        accent = self._get_accent_color()
        if is_shuffle:
            self.shuffle_btn.setIcon(make_icon("shuffle", "#ffffff", 14))
            self.shuffle_btn.setStyleSheet(f"background-color: {accent}; border-radius: 8px;")
            self.shuffle_btn.setToolTip("Order: Random (click for Sequential)")
        else:
            self.shuffle_btn.setIcon(make_icon("shuffle", "#9898aa", 14))
            self.shuffle_btn.setStyleSheet("")
            self.shuffle_btn.setToolTip("Order: Sequential (click for Random)")

    def toggle_shuffle_mode(self):
        self.settings["shuffle_mode"] = not bool(self.settings.get("shuffle_mode", False))
        self._save_settings()
        self._update_shuffle_ui()

    # ------------------------------------------------------------------
    # Top-Left App Menu
    # ------------------------------------------------------------------
    def _context_menu_style(self) -> str:
        accent = self._get_accent_color()
        return f"""
            QMenu {{
                background-color: #1f1f28;
                color: #f0f0f5;
                border: 1px solid #353545;
                border-radius: 8px;
                padding: 4px;
            }}
            QMenu::item {{
                padding: 6px 22px 6px 12px;
                border-radius: 5px;
            }}
            QMenu::item:selected {{
                background-color: {accent};
            }}
            QMenu::item:disabled {{
                color: #6b6b7d;
            }}
            QMenu::separator {{
                height: 1px;
                background: #353545;
                margin: 4px 8px;
            }}
        """

    def show_app_menu(self):
        if time.monotonic() - self._app_menu_closed_at < 0.25:
            return
        menu = QMenu(self)
        menu.setStyleSheet(self._context_menu_style())
        menu.aboutToHide.connect(lambda: setattr(self, "_app_menu_closed_at", time.monotonic()))

        open_act = QAction("Open a File...", menu)
        open_act.triggered.connect(self.open_file_dialog)
        menu.addAction(open_act)

        open_multi_act = QAction("Open Multiple Videos...", menu)
        open_multi_act.triggered.connect(self.open_multiple_files_dialog)
        menu.addAction(open_multi_act)

        add_pl_menu = menu.addMenu("Add to Playlist")
        add_pl_menu.setEnabled(bool(self.current_file))
        new_pl_act = QAction("+ New Playlist...", menu)
        new_pl_act.triggered.connect(self.add_current_to_new_playlist)
        add_pl_menu.addAction(new_pl_act)
        if self.playlists:
            add_pl_menu.addSeparator()
            for pl_name in sorted(self.playlists.keys(), key=str.lower):
                act = QAction(pl_name, menu)
                act.triggered.connect(lambda checked, n=pl_name: self.add_current_to_playlist(n))
                add_pl_menu.addAction(act)

        pl_list_menu = menu.addMenu("Playlists")
        if not self.playlists:
            empty_pl = QAction("No playlists yet", menu)
            empty_pl.setEnabled(False)
            pl_list_menu.addAction(empty_pl)
        else:
            for pl_name in sorted(self.playlists.keys(), key=str.lower):
                videos = self.playlists.get(pl_name, [])
                sub = pl_list_menu.addMenu(f"{pl_name} ({len(videos)})")
                if not videos:
                    em = QAction("Empty playlist", menu)
                    em.setEnabled(False)
                    sub.addAction(em)
                else:
                    play_all_act = QAction("Play All", menu)
                    play_all_act.triggered.connect(lambda checked, n=pl_name: self.play_saved_playlist(n))
                    sub.addAction(play_all_act)
                    sub.addSeparator()
                    for vp in videos:
                        name = os.path.basename(vp)
                        v_act = QAction(name, menu)
                        if not os.path.isfile(vp):
                            v_act.setText(f"{name} (missing)")
                            v_act.setEnabled(False)
                        else:
                            v_act.triggered.connect(
                                lambda checked, p=vp, n=pl_name: self.play_saved_playlist(n, start_file=p)
                            )
                        sub.addAction(v_act)
                sub.addSeparator()
                del_act = QAction("Delete Playlist", menu)
                del_act.triggered.connect(lambda checked, n=pl_name: self.delete_playlist(n))
                sub.addAction(del_act)

        menu.addSeparator()

        fav_sb_act = QAction("Favorites Sidebar", menu)
        fav_sb_act.triggered.connect(lambda: self.toggle_sidebar("favorites"))
        menu.addAction(fav_sb_act)

        pl_sb_act = QAction("Current Playlist Sidebar", menu)
        pl_sb_act.triggered.connect(lambda: self.toggle_sidebar("playlist"))
        menu.addAction(pl_sb_act)

        hist_enabled = bool(self.settings.get("track_watch_history", True))
        hist_sb_act = QAction("Watch History Sidebar" if hist_enabled else "Watch History Sidebar (Locked)", menu)
        hist_sb_act.setEnabled(hist_enabled)
        hist_sb_act.triggered.connect(lambda: self.toggle_sidebar("history"))
        menu.addAction(hist_sb_act)

        menu.addSeparator()

        hide_resume_act = QAction("Hide Resume Button", menu)
        hide_resume_act.setCheckable(True)
        hide_resume_act.setChecked(bool(self.settings.get("hide_resume_button", False)))
        hide_resume_act.triggered.connect(self.toggle_hide_resume_setting)
        menu.addAction(hide_resume_act)

        hide_arrows_act = QAction("Hide Side Arrows", menu)
        hide_arrows_act.setCheckable(True)
        hide_arrows_act.setChecked(bool(self.settings.get("hide_side_arrows", False)))
        hide_arrows_act.triggered.connect(self.toggle_hide_side_arrows_setting)
        menu.addAction(hide_arrows_act)

        auto_next_act = QAction("Auto-Play Next Video", menu)
        auto_next_act.setCheckable(True)
        auto_next_act.setChecked(bool(self.settings.get("auto_play_next", True)))
        auto_next_act.triggered.connect(self.toggle_auto_play_next_setting)
        menu.addAction(auto_next_act)

        settings_act = QAction("Settings...", menu)
        settings_act.triggered.connect(self.open_settings_dialog)
        menu.addAction(settings_act)

        menu.exec(self.menu_btn.mapToGlobal(QPoint(0, self.menu_btn.height() + 4)))
        menu.deleteLater()

    def _remove_favorite_by_path(self, path: str):
        if path in self.favorites:
            self.favorites.remove(path)
            self._save_json(FAVORITES_FILE, self.favorites)
            self._update_fav_icon()

    def open_settings_dialog(self):
        dlg = SettingsDialog(self.settings, self.favorites, self.playlists, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.settings = dlg.get_settings()
            self.favorites = dlg.get_favorites()
            self.playlists = dlg.get_playlists()
            if getattr(dlg, "clear_history_requested", False):
                self.history.clear()
                self.pending_resume_pos = None
                self.resume_container.hide()
                self._save_json(HISTORY_FILE, self.history)
            self._save_settings()
            self._save_json(FAVORITES_FILE, self.favorites)
            self._save_json(PLAYLISTS_FILE, self.playlists)
            self.hide_timer.setInterval(int(self.settings.get("autohide_ms", 2600)))
            self.cursor_hide_timer.setInterval(max(1000, int(self.settings.get("autohide_ms", 2600))))
            if self.settings.get("match_video_accent", False) and self.current_file:
                self._last_video_color_sample = 0.0
                self._sample_video_accent_color(force=True)
            else:
                self._video_accent_color = None
                self._fade_to_accent_color(self._get_target_accent_color())
            self._apply_styles(fullscreen=self.is_fullscreen)
            self._update_fav_icon()
            self._update_loop_ui()
            self._update_shuffle_ui()
            self._apply_transport_position()
            self._refresh_resume_visibility()
            self._refresh_side_arrows()
            self._sync_sidebar()
        dlg.deleteLater()

    # ------------------------------------------------------------------
    # Playlists Management
    # ------------------------------------------------------------------
    def add_current_to_new_playlist(self):
        if not self.current_file:
            return
        video = self.current_file  # auto-play may move on while the dialog is open
        name, ok = QInputDialog.getText(self, "New Playlist", "Playlist name:")
        if ok and name.strip():
            name = name.strip()
            self.playlists.setdefault(name, [])
            if video not in self.playlists[name]:
                self.playlists[name].append(video)
            self._save_json(PLAYLISTS_FILE, self.playlists)

    def add_current_to_playlist(self, name: str):
        if not self.current_file or name not in self.playlists:
            return
        if self.current_file not in self.playlists[name]:
            self.playlists[name].append(self.current_file)
            self._save_json(PLAYLISTS_FILE, self.playlists)

    def delete_playlist(self, name: str):
        if name in self.playlists:
            self.playlists.pop(name, None)
            self._save_json(PLAYLISTS_FILE, self.playlists)

    def play_saved_playlist(self, name: str, start_file: str = None):
        videos = [p for p in self.playlists.get(name, []) if os.path.isfile(p)]
        if not videos:
            return
        target = start_file if (start_file and start_file in videos) else videos[0]
        self.load_file(target, custom_playlist=videos)

    # ------------------------------------------------------------------
    # File Opening & Folder Scanning
    # ------------------------------------------------------------------
    def _scan_folder(self, file_path: str):
        try:
            # scandir gets the file type with the listing: no extra stat per file
            with os.scandir(Path(file_path).parent) as entries:
                videos = [
                    e.path for e in entries
                    if os.path.splitext(e.name)[1].lower() in VIDEO_EXTENSIONS and e.is_file()
                ]
        except OSError:
            videos = [file_path]
        videos.sort(key=lambda x: os.path.basename(x).lower())
        self.playlist = videos
        try:
            self.current_index = self.playlist.index(str(Path(file_path).resolve()))
        except ValueError:
            self.current_index = -1
            for i, v in enumerate(self.playlist):
                try:
                    if os.path.samefile(v, file_path):
                        self.current_index = i
                        break
                except OSError:
                    pass

    def _update_fav_icon(self):
        if self.current_file and self.current_file in self.favorites:
            self.fav_btn.setIcon(make_icon("heart_filled", "#f43f5e", 16))
        else:
            self.fav_btn.setIcon(make_icon("heart_outline", "#f0f0f5", 16))

    def toggle_favorite(self):
        if not self.current_file:
            return
        if self.current_file in self.favorites:
            self.favorites.remove(self.current_file)
            added = False
        else:
            self.favorites.append(self.current_file)
            added = True
        self._save_json(FAVORITES_FILE, self.favorites)
        self._update_fav_icon()
        if self.is_fullscreen and hasattr(self, "favorite_osd"):
            self.favorite_osd.show_favorite_status(added, self.geometry())
        if self.sidebar.is_open:
            self._sync_sidebar()

    def open_file_dialog(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Video File",
            "",
            "Video Files (*.mp4 *.mkv *.avi *.mov *.webm *.wmv *.flv *.m4v *.mpg *.mpeg *.ts *.m2ts *.3gp *.ogv);;All Files (*)"
        )
        if file_path:
            self.load_file(file_path)

    def open_multiple_files_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Open Multiple Videos",
            "",
            "Video Files (*.mp4 *.mkv *.avi *.mov *.webm *.wmv *.flv *.m4v *.mpg *.mpeg *.ts *.m2ts *.3gp *.ogv);;All Files (*)"
        )
        if files:
            resolved = [str(Path(f).resolve()) for f in files if os.path.isfile(f)]
            if resolved:
                self.load_file(resolved[0], custom_playlist=resolved)

    def _refresh_resume_visibility(self):
        hide_pref = bool(self.settings.get("hide_resume_button", False))
        if self.pending_resume_pos is not None and not hide_pref:
            self.resume_container.show()
        else:
            self.resume_container.hide()

    def _position_side_arrows(self):
        if not hasattr(self, "left_arrow_btn"):
            return
        geo = self.geometry()
        cy = geo.y() + (geo.height() - self.left_arrow_btn.height()) // 2
        self.left_arrow_btn.move(geo.x() + 10, cy)
        self.right_arrow_btn.move(geo.x() + geo.width() - self.right_arrow_btn.width() - 10, cy)

    def _refresh_side_arrows(self, gpos: QPoint = None):
        if not hasattr(self, "left_arrow_btn"):
            return
        near_left = near_right = False
        if (
            gpos is not None
            and not self.settings.get("hide_side_arrows", False)
            and not self.isMinimized()
            and QApplication.activeModalWidget() is None
            and QApplication.activePopupWidget() is None
        ):
            geo = self.geometry()
            edge_zone = 72
            if (geo.y() + 40) <= gpos.y() <= (geo.y() + geo.height() - 60):
                near_left = geo.x() <= gpos.x() <= geo.x() + edge_zone
                # The open sidebar occupies the right edge; don't cover its items
                near_right = (
                    not self.sidebar.is_open
                    and geo.x() + geo.width() - edge_zone <= gpos.x() <= geo.x() + geo.width()
                )
        for button, near in ((self.left_arrow_btn, near_left), (self.right_arrow_btn, near_right)):
            if not near:
                button.hide()
            elif not button.isVisible():
                self._position_side_arrows()
                button.show()
                button.raise_()

    def toggle_hide_side_arrows_setting(self):
        self.settings["hide_side_arrows"] = not bool(self.settings.get("hide_side_arrows", False))
        self._save_settings()
        self._refresh_side_arrows()

    def load_file(self, file_path: str, custom_playlist: list = None):
        self._save_history()
        self.current_file = str(Path(file_path).resolve())

        if custom_playlist is not None:
            self.playlist = [str(Path(p).resolve()) for p in custom_playlist]
            if not bool(self.settings.get("lock_favorites_only", False)):
                self._pre_fav_lock_playlist = list(self.playlist)
            try:
                self.current_index = self.playlist.index(self.current_file)
            except ValueError:
                self.current_index = 0
        else:
            self._scan_folder(self.current_file)
            if not bool(self.settings.get("lock_favorites_only", False)):
                self._pre_fav_lock_playlist = list(self.playlist)

        self.eof_handled = False
        self._loaded_at = time.monotonic()
        self._title_restore_timer.stop()
        self._mixer_state.clear()
        try:
            self.mpv.af = ""
        except Exception:
            pass
        self.set_upscale_mode("off")
        self.mpv.play(self.current_file)
        self.mpv.pause = False
        self._set_play_icon(True)
        self.title_label.setText(os.path.basename(self.current_file))
        self._update_fav_icon()

        saved_pos = self.history.get(self.current_file, 0)
        if saved_pos > 3:
            self.pending_resume_pos = saved_pos
            self.resume_btn.setText(f"Resume {format_time(saved_pos)}")
        else:
            self.pending_resume_pos = None

        self._refresh_resume_visibility()
        if self.sidebar.is_open:
            self._sync_sidebar()

        if self.settings.get("match_video_accent", False):
            self._last_video_color_sample = 0.0
            QTimer.singleShot(120, lambda: self._sample_video_accent_color(force=True))

        if not self.is_fullscreen:
            self._show_controls()

    def resume_last_position(self):
        if self.pending_resume_pos is not None:
            self.seek_to(self.pending_resume_pos)
            self.pending_resume_pos = None
            self.resume_container.hide()
        elif self.current_file:
            self.eof_handled = False
            self.seek_to(0.0)
            self.mpv.pause = False
            self._set_play_icon(True)
            self.resume_container.hide()

    def enable_hide_resume_toggle(self):
        self.settings["hide_resume_button"] = True
        self._save_settings()
        self._refresh_resume_visibility()

    def toggle_hide_resume_setting(self):
        self.settings["hide_resume_button"] = not bool(self.settings.get("hide_resume_button", False))
        self._save_settings()
        self._refresh_resume_visibility()

    def _pick_random_index(self) -> int:
        if len(self.playlist) <= 1:
            return self.current_index
        candidates = [i for i in range(len(self.playlist)) if i != self.current_index]
        return random.choice(candidates)

    def play_next(self):
        pool = self._get_cycle_pool()
        if not pool:
            return
        cur_norm = os.path.normcase(self.current_file) if self.current_file else None
        idx = next((i for i, p in enumerate(pool) if os.path.normcase(p) == cur_norm), -1)
        if self.settings.get("shuffle_mode", False) and len(pool) > 1:
            candidates = [i for i in range(len(pool)) if i != idx]
            nxt = random.choice(candidates) if candidates else 0
            self.load_file(pool[nxt], custom_playlist=pool)
        elif idx + 1 < len(pool):
            self.load_file(pool[idx + 1], custom_playlist=pool)
        elif self.settings.get("loop_mode", "off") == "all" or bool(self.settings.get("lock_favorites_only", False)):
            self.load_file(pool[0], custom_playlist=pool)

    def play_previous(self):
        pool = self._get_cycle_pool()
        if not pool:
            return
        cur_norm = os.path.normcase(self.current_file) if self.current_file else None
        idx = next((i for i, p in enumerate(pool) if os.path.normcase(p) == cur_norm), -1)
        if self.settings.get("shuffle_mode", False) and len(pool) > 1:
            candidates = [i for i in range(len(pool)) if i != idx]
            prv = random.choice(candidates) if candidates else 0
            self.load_file(pool[prv], custom_playlist=pool)
        elif idx - 1 >= 0:
            self.load_file(pool[idx - 1], custom_playlist=pool)
        elif self.settings.get("loop_mode", "off") == "all" or bool(self.settings.get("lock_favorites_only", False)):
            self.load_file(pool[-1], custom_playlist=pool)

    def toggle_auto_play_next_setting(self):
        self.settings["auto_play_next"] = not bool(self.settings.get("auto_play_next", True))
        self._save_settings()

    def _handle_end_of_file(self):
        loop_mode = self.settings.get("loop_mode", "off")
        is_shuffle = bool(self.settings.get("shuffle_mode", False))
        auto_next = bool(self.settings.get("auto_play_next", True))

        if loop_mode == "one":
            self.eof_handled = False
            self.seek_to(0.0)
            self.mpv.pause = False
            self._set_play_icon(True)
            return

        if not auto_next:
            if loop_mode == "all":
                self.eof_handled = False
                self.seek_to(0.0)
                self.mpv.pause = False
                self._set_play_icon(True)
                return
            self.mpv.pause = True
            self._set_play_icon(False)
            if not bool(self.settings.get("hide_resume_button", False)):
                self.resume_btn.setText("Replay")
                self.resume_container.show()
            return

        pool = self._get_cycle_pool()
        if not pool:
            return
        cur_norm = os.path.normcase(self.current_file) if self.current_file else None
        idx = next((i for i, p in enumerate(pool) if os.path.normcase(p) == cur_norm), -1)

        if is_shuffle and len(pool) > 1:
            self.play_next()
            return

        if idx + 1 < len(pool):
            self.load_file(pool[idx + 1], custom_playlist=pool)
        elif loop_mode == "all" or bool(self.settings.get("lock_favorites_only", False)):
            self.load_file(pool[0], custom_playlist=pool)

    # ------------------------------------------------------------------
    # Right-Click Context Menu on Video
    # ------------------------------------------------------------------
    def _build_tracks_submenu_items(self, menu: QMenu):
        load_sub_action = QAction("Load External Subtitle...", menu)
        load_sub_action.triggered.connect(self._open_subtitle_dialog)
        menu.addAction(load_sub_action)

        sub_delay_menu = menu.addMenu("Subtitle Delay")
        for label, delta in [("+0.5s", 0.5), ("-0.5s", -0.5), ("Reset (0s)", None)]:
            act = QAction(label, menu)
            act.triggered.connect(lambda checked, d=delta: self._adjust_sub_delay(d))
            sub_delay_menu.addAction(act)

        menu.addSeparator()

        tracks = self.mpv.track_list or []
        sub_menu = menu.addMenu("Subtitle Tracks")
        no_sub = QAction("Off", menu)
        no_sub.triggered.connect(lambda: setattr(self.mpv, "sid", "no"))
        sub_menu.addAction(no_sub)
        for t in tracks:
            if t.get("type") == "sub":
                tid = t.get("id")
                title = t.get("title") or t.get("lang") or f"Track {tid}"
                act = QAction(f"{title}{' (active)' if t.get('selected') else ''}", menu)
                act.triggered.connect(lambda checked, x=tid: setattr(self.mpv, "sid", x))
                sub_menu.addAction(act)

        audio_menu = menu.addMenu("Audio Tracks")
        for t in tracks:
            if t.get("type") == "audio":
                tid = t.get("id")
                title = t.get("title") or t.get("lang") or f"Audio {tid}"
                act = QAction(f"{title}{' (active)' if t.get('selected') else ''}", menu)
                act.triggered.connect(lambda checked, x=tid: setattr(self.mpv, "aid", x))
                audio_menu.addAction(act)

        menu.addSeparator()
        mixer_act = QAction("Audio Mixer...", menu)
        mixer_act.triggered.connect(self.open_audio_mixer)
        menu.addAction(mixer_act)

    def show_video_context_menu(self, global_pos: QPoint):
        menu = QMenu(self)
        menu.setStyleSheet(self._context_menu_style())

        is_paused = bool(self.mpv.pause) if self.current_file else True
        play_act = QAction("Play" if is_paused else "Pause", menu)
        play_act.setEnabled(bool(self.current_file))
        play_act.triggered.connect(self.toggle_play_pause)
        menu.addAction(play_act)

        prev_act = QAction("Previous Video", menu)
        prev_act.setEnabled(bool(self.playlist))
        prev_act.triggered.connect(self.play_previous)
        menu.addAction(prev_act)

        next_act = QAction("Next Video", menu)
        next_act.setEnabled(bool(self.playlist))
        next_act.triggered.connect(self.play_next)
        menu.addAction(next_act)

        menu.addSeparator()

        is_fav = bool(self.current_file and self.current_file in self.favorites)
        fav_act = QAction("Remove from Favorites" if is_fav else "Add to Favorites", menu)
        fav_act.setEnabled(bool(self.current_file))
        fav_act.triggered.connect(self.toggle_favorite)
        menu.addAction(fav_act)

        hide_resume_act = QAction("Hide Resume Button", menu)
        hide_resume_act.setCheckable(True)
        hide_resume_act.setChecked(bool(self.settings.get("hide_resume_button", False)))
        hide_resume_act.triggered.connect(self.toggle_hide_resume_setting)
        menu.addAction(hide_resume_act)

        hide_arrows_act = QAction("Hide Side Arrows", menu)
        hide_arrows_act.setCheckable(True)
        hide_arrows_act.setChecked(bool(self.settings.get("hide_side_arrows", False)))
        hide_arrows_act.triggered.connect(self.toggle_hide_side_arrows_setting)
        menu.addAction(hide_arrows_act)

        auto_next_act = QAction("Auto-Play Next Video", menu)
        auto_next_act.setCheckable(True)
        auto_next_act.setChecked(bool(self.settings.get("auto_play_next", True)))
        auto_next_act.triggered.connect(self.toggle_auto_play_next_setting)
        menu.addAction(auto_next_act)

        menu.addSeparator()

        speed_menu = menu.addMenu("Playback Speed")
        current_speed = self.speed_combo.currentText()
        for s in ["0.5x", "0.75x", "1.0x", "1.25x", "1.5x", "2.0x", "2.5x", "3.0x"]:
            act = QAction(f"{s}{'  ✓' if s == current_speed else ''}", menu)
            act.triggered.connect(lambda checked, val=s: self.speed_combo.setCurrentText(val))
            speed_menu.addAction(act)

        aspect_menu = menu.addMenu("Aspect Ratio")
        current_aspect = self.aspect_combo.currentText()
        for a in ["Auto", "16:9", "4:3", "21:9", "1:1"]:
            act = QAction(f"{a}{'  ✓' if a == current_aspect else ''}", menu)
            act.triggered.connect(lambda checked, val=a: self.aspect_combo.setCurrentText(val))
            aspect_menu.addAction(act)

        upscale_menu = menu.addMenu("Video Upscale")
        upscale_menu.setEnabled(bool(self.current_file))
        presets = [
            ("Off (Default)", "off"),
            ("Crisp (Spline36)", "spline36"),
            ("Sharp (Lanczos)", "lanczos"),
            ("HQ (EWA Lanczos)", "hq"),
        ]
        for label, mode in presets:
            mark = "  ✓" if self.current_upscale_mode == mode else ""
            act = QAction(f"{label}{mark}", menu)
            act.triggered.connect(lambda checked, m=mode: self.set_upscale_mode(m))
            upscale_menu.addAction(act)

        shaders_dir = Path(app_dir) / "shaders"
        if shaders_dir.is_dir():
            glsl_files = sorted(shaders_dir.glob("*.glsl"))
            if glsl_files:
                upscale_menu.addSeparator()
                for gf in glsl_files:
                    mode_id = f"shader:{gf.name}"
                    mark = "  ✓" if self.current_upscale_mode == mode_id else ""
                    act = QAction(f"Shader: {gf.stem}{mark}", menu)
                    act.triggered.connect(lambda checked, p=str(gf), m=mode_id: self.set_upscale_mode(m, p))
                    upscale_menu.addAction(act)

        sub_audio_menu = menu.addMenu("Subtitles && Audio")
        self._build_tracks_submenu_items(sub_audio_menu)

        ctx_mixer_act = QAction("Audio Mixer...", menu)
        ctx_mixer_act.triggered.connect(self.open_audio_mixer)
        menu.addAction(ctx_mixer_act)

        menu.addSeparator()

        snap_act = QAction("Take Screenshot", menu)
        snap_act.setEnabled(bool(self.current_file))
        snap_act.triggered.connect(self.take_screenshot)
        menu.addAction(snap_act)

        del_act = QAction("Move to Recycle Bin...", menu)
        del_act.setEnabled(bool(self.current_file))
        del_act.triggered.connect(self.delete_current_video)
        menu.addAction(del_act)

        menu.addSeparator()

        fav_sb_act = QAction("Favorites Sidebar", menu)
        fav_sb_act.triggered.connect(lambda: self.toggle_sidebar("favorites"))
        menu.addAction(fav_sb_act)

        pl_sb_act = QAction("Current Queue Sidebar", menu)
        pl_sb_act.triggered.connect(lambda: self.toggle_sidebar("playlist"))
        menu.addAction(pl_sb_act)

        settings_act = QAction("Settings...", menu)
        settings_act.triggered.connect(self.open_settings_dialog)
        menu.addAction(settings_act)

        menu.exec(global_pos)
        menu.deleteLater()

    def open_audio_mixer(self):
        dlg = AudioMixerDialog(self.mpv, self, self._mixer_state)
        dlg.exec()
        dlg.deleteLater()

    def show_tracks_menu(self):
        menu = QMenu(self)
        menu.setStyleSheet(self._context_menu_style())
        self._build_tracks_submenu_items(menu)
        menu.exec(self.sub_btn.mapToGlobal(QPoint(0, -140)))
        menu.deleteLater()

    # ------------------------------------------------------------------
    # Playback Controls
    # ------------------------------------------------------------------
    def _set_play_icon(self, playing: bool):
        if playing != self._playing_icon:
            self._playing_icon = playing
            self.play_btn.setIcon(make_icon("pause" if playing else "play", "#ffffff", 18))

    def toggle_play_pause(self):
        if not self.current_file:
            return
        eof_reached = bool(getattr(self.mpv, "eof_reached", False)) or bool(self.eof_handled)
        if eof_reached and bool(self.mpv.pause):
            self.eof_handled = False
            self.seek_to(0.0)
            self.mpv.pause = False
            self._set_play_icon(True)
            self.resume_container.hide()
            return
        self.mpv.pause = not bool(self.mpv.pause)
        self._set_play_icon(not self.mpv.pause)

    def seek_to(self, seconds: float):
        if not self.current_file:
            return
        try:
            self.mpv.seek(max(0.0, seconds), "absolute")
        except Exception:
            pass

    def seek_relative(self, delta: float):
        if not self.current_file:
            return
        try:
            self.mpv.seek(delta, "relative")
        except Exception:
            pass

    def _on_seek_released(self):
        # SeekSlider has already sought to the exact release point; seeking again
        # from the 0-1000 slider value would land several seconds off on long videos
        self.user_dragging_seek = False

    def set_volume(self, value: int):
        self.mpv.volume = value
        self.vol_label.setText(f"{value}%")
        if value == 0 or self.mpv.mute:
            self.mute_btn.setIcon(make_icon("vol_mute", "#f0f0f5", 16))
        elif value < 50:
            self.mute_btn.setIcon(make_icon("vol_low", "#f0f0f5", 16))
        else:
            self.mute_btn.setIcon(make_icon("vol_high", "#f0f0f5", 16))

    def toggle_mute(self):
        self.mpv.mute = not bool(self.mpv.mute)
        if self.mpv.mute:
            self.mute_btn.setIcon(make_icon("vol_mute", "#f0f0f5", 16))
        else:
            self.set_volume(self.vol_slider.value())

    def set_speed(self, text: str):
        try:
            speed = float(text.replace("x", ""))
            self.mpv.speed = speed
        except ValueError:
            pass

    def set_upscale_mode(self, mode: str, shader_path: str = None):
        """Apply real-time GPU upscaling profile or .glsl shader to the currently playing video only."""
        self.current_upscale_mode = mode
        if not self.mpv:
            return
        try:
            # Reset shaders first
            self.mpv.command("change-list", "glsl-shaders", "clr", "")
        except Exception:
            try:
                setattr(self.mpv, "glsl_shaders", "")
            except Exception:
                pass

        try:
            if mode == "off":
                self.mpv.scale = "bilinear"
                self.mpv.cscale = "bilinear"
                self.mpv.dscale = "mitchell"
                self.mpv.deband = False
                self.mpv.sigmoid_upscaling = False
            elif mode == "spline36":
                self.mpv.scale = "spline36"
                self.mpv.cscale = "spline36"
                self.mpv.dscale = "mitchell"
                self.mpv.deband = False
                self.mpv.sigmoid_upscaling = True
            elif mode == "lanczos":
                self.mpv.scale = "lanczos"
                self.mpv.cscale = "spline36"
                self.mpv.dscale = "catmull_rom"
                self.mpv.deband = True
                self.mpv.sigmoid_upscaling = True
            elif mode == "hq":
                self.mpv.scale = "ewa_lanczos"
                self.mpv.cscale = "ewa_lanczos"
                self.mpv.dscale = "mitchell"
                self.mpv.deband = True
                self.mpv.sigmoid_upscaling = True
            elif mode.startswith("shader:") and shader_path and os.path.isfile(shader_path):
                self.mpv.scale = "spline36"
                self.mpv.cscale = "spline36"
                self.mpv.sigmoid_upscaling = True
                self.mpv.command("change-list", "glsl-shaders", "set", shader_path)
        except Exception:
            pass

    def set_aspect_ratio(self, ratio: str):
        if ratio == "Auto":
            self.mpv.video_aspect_override = "-1"
        else:
            self.mpv.video_aspect_override = ratio

    def _get_system_screenshots_dir(self) -> Path:
        pics = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        if pics:
            base_pics = Path(pics)
            # On Windows, Pictures\Screenshots is the standard Screenshots folder
            if base_pics.name.lower() == "screenshots":
                shots_dir = base_pics
            else:
                shots_dir = base_pics / "Screenshots"
        else:
            shots_dir = Path.home() / "Pictures" / "Screenshots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        return shots_dir

    def _trigger_screenshot_blink(self):
        if hasattr(self, "screenshot_blink"):
            self.screenshot_blink.trigger(self.geometry(), self._get_accent_color())

    def take_screenshot(self):
        if not self.current_file:
            return
        try:
            out_dir = self._get_system_screenshots_dir()
            base = Path(self.current_file).stem
            pos = int(self.mpv.time_pos or 0)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            out_file = out_dir / f"{base}_{pos}s_{stamp}.png"
            n = 2
            while out_file.exists():  # several shots within one second
                out_file = out_dir / f"{base}_{pos}s_{stamp}_{n}.png"
                n += 1

            saved = False
            # Try python-mpv command API first (most reliable across libmpv builds)
            if hasattr(self.mpv, "command"):
                try:
                    self.mpv.command("screenshot-to-file", str(out_file), "video")
                    saved = True
                except Exception:
                    saved = False

            if not saved and hasattr(self.mpv, "screenshot_to_file"):
                self.mpv.screenshot_to_file(str(out_file), "video")
                saved = True

            if not saved:
                raise RuntimeError("mpv screenshot command is unavailable.")

            self._trigger_screenshot_blink()
            self.title_label.setText(f"Saved: {out_file.name}")
            self._title_restore_timer.start()
        except Exception as e:
            QMessageBox.warning(self, "Screenshot Error", str(e))

    def _restore_title(self):
        self.title_label.setText(os.path.basename(self.current_file) if self.current_file else "MeVideo")

    def delete_current_video(self):
        if not self.current_file or not os.path.isfile(self.current_file):
            return
        target = self.current_file
        name = os.path.basename(target)
        reply = QMessageBox.question(
            self,
            "Move to Recycle Bin",
            f"Are you sure you want to move this video to the Recycle Bin?\n\n{name}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        # Auto-play may have moved on while the question was open
        was_current = self.current_file == target

        # Stop playback first so Windows releases the file lock
        if was_current:
            try:
                self.mpv.stop()
            except Exception:
                pass

        moved = False
        for _ in range(5):
            result = QFile.moveToTrash(target)
            # PyQt6 returns (ok, path_in_trash), and a tuple is always truthy
            moved = result[0] if isinstance(result, tuple) else bool(result)
            if moved:
                break
            time.sleep(0.1)  # mpv releases the file asynchronously
        if not moved:
            QMessageBox.warning(
                self,
                "Delete Failed",
                f"Could not move '{name}' to the Recycle Bin. It may be in use by another program."
            )
            # Reload the video if delete failed
            if was_current:
                self.mpv.play(target)
            return

        # Remove from current playlist, favorites, history, and saved playlists
        gone = os.path.normcase(target)

        def keep(paths):
            return [p for p in paths if os.path.normcase(p) != gone]

        old_index = next(
            (i for i, p in enumerate(self.playlist) if os.path.normcase(p) == gone), self.current_index
        )
        self.playlist = keep(self.playlist)
        if self._pre_fav_lock_playlist is not None:
            self._pre_fav_lock_playlist = keep(self._pre_fav_lock_playlist)
        self.favorites = keep(self.favorites)
        self.history.pop(target, None)
        for pl_name in list(self.playlists.keys()):
            self.playlists[pl_name] = keep(self.playlists[pl_name])
        self._save_json(FAVORITES_FILE, self.favorites)
        self._save_json(HISTORY_FILE, self.history)
        self._save_json(PLAYLISTS_FILE, self.playlists)

        if not was_current:
            if self.current_file in self.playlist:
                self.current_index = self.playlist.index(self.current_file)
            if self.sidebar.is_open:
                self._sync_sidebar()
            return

        # Play next available video or reset UI
        self.current_file = None
        if self.playlist:
            next_idx = min(max(0, old_index), len(self.playlist) - 1)
            self.load_file(self.playlist[next_idx], custom_playlist=self.playlist)
        else:
            self.current_index = -1
            self.pending_resume_pos = None
            self.resume_container.hide()
            self._title_restore_timer.stop()
            self.title_label.setText("MeVideo")
            self.time_current.setText("00:00")
            self.time_total.setText("00:00")
            self.video_duration = 0.0
            self.seek_slider.set_duration(0.0)
            self.seek_slider.setValue(0)
            self._set_play_icon(False)
            self._update_fav_icon()
            if self.sidebar.is_open:
                self._sync_sidebar()

    def _open_subtitle_dialog(self):
        sub_path, _ = QFileDialog.getOpenFileName(
            self, "Open Subtitle", "", "Subtitles (*.srt *.ass *.ssa *.vtt *.sub)"
        )
        if sub_path:
            self._add_subtitle(sub_path)

    def _add_subtitle(self, path: str):
        # mpv raises if nothing is playing or the file is unreadable
        try:
            self.mpv.sub_add(path, "select")
        except Exception:
            pass

    def step_frame_forward(self):
        if not self.current_file or not self.mpv:
            return
        try:
            self.mpv.command("frame-step")
            self._set_play_icon(False)
        except Exception:
            pass

    def step_frame_back(self):
        if not self.current_file or not self.mpv:
            return
        try:
            self.mpv.command("frame-back-step")
            self._set_play_icon(False)
        except Exception:
            pass

    def _adjust_sub_delay(self, delta):
        if delta is None:
            self.mpv.sub_delay = 0.0
        else:
            self.mpv.sub_delay = float(self.mpv.sub_delay or 0.0) + delta

    # ------------------------------------------------------------------
    # Fullscreen Floating Top & Bottom Overlay Bars
    # ------------------------------------------------------------------
    def _position_fullscreen_bars(self):
        if not self.is_fullscreen:
            return
        geo = self.geometry()
        bar_w = min(geo.width() - 48, 1180)
        x = geo.x() + (geo.width() - bar_w) // 2

        cb_h = self.control_bar.sizeHint().height()
        self.control_bar.setGeometry(QRect(x, geo.y() + geo.height() - cb_h - 18, bar_w, cb_h))

        tb_w = geo.width() - 36
        self.title_bar.setGeometry(QRect(geo.x() + 18, geo.y() + 12, tb_w, 40))

    def toggle_always_on_top(self):
        self.always_on_top = not self.always_on_top
        accent = self._get_accent_color()
        if self.always_on_top:
            self.pin_btn.setStyleSheet(f"background-color: {accent}; border-radius: 6px;")
            self.pin_btn.setIcon(make_icon("pin", "#ffffff", 15))
        else:
            self.pin_btn.setStyleSheet("")
            self.pin_btn.setIcon(make_icon("pin", "#c8c8d8", 15))
        self._apply_topmost()

    def _apply_topmost(self):
        """Change z-order in place. setWindowFlags() would recreate the window (flicker,
        lost overlays). Owned overlay windows follow the player automatically."""
        flags = self.windowFlags()
        if self.always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        self.overrideWindowFlags(flags)
        if _user32 is not None:
            # HWND_TOPMOST / HWND_NOTOPMOST with SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
            _user32.SetWindowPos(int(self.winId()), -1 if self.always_on_top else -2, 0, 0, 0, 0, 0x13)
        elif self.windowHandle():
            self.windowHandle().setFlags(flags)

    def toggle_maximize(self):
        if self.is_fullscreen:
            # Leave fullscreen properly, landing maximized
            self._was_maximized_before_fullscreen = True
            self.toggle_fullscreen()
            return
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
        self._update_window_mask()

    def _ensure_bottom_bar_visible_on_exit_fullscreen(self):
        """Force bottom control bar into a clean, visible docked state on any fullscreen exit."""
        if self.is_fullscreen:
            return
        self.hide_timer.stop()
        if hasattr(self, "volume_osd"):
            self.volume_osd.hide()
        if hasattr(self, "favorite_osd"):
            self.favorite_osd.hide()
        bar = self.control_bar
        bar._fade_timer.stop()
        bar._fade_dir = 0
        bar._hiding = False
        bar.translucent_mode = False
        # Must run while the bar is still a top-level window: Qt ignores
        # setWindowOpacity() on child widgets, leaving the native window at 0.
        bar.setWindowOpacity(1.0)
        if bar.parent() is not self.container:
            bar.setParent(self.container)
        bar.setWindowFlags(Qt.WindowType.Widget)
        bar.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        bar.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, False)
        bar.clearMask()
        bar._cur_opacity = 1.0
        if self.root_layout.indexOf(bar) == -1:
            self.root_layout.addWidget(bar)
        bar.setVisible(True)
        bar.show()
        bar.raise_()
        self.controls_visible = True

    def _leave_fullscreen_ui(self):
        """Dock both bars again. Shared by every way of leaving fullscreen."""
        self.cursor_hide_timer.stop()
        self._restore_fullscreen_cursor()
        self._ensure_bottom_bar_visible_on_exit_fullscreen()

        self.title_bar.hide()
        self.title_bar.translucent_mode = False
        self.title_bar._fade_timer.stop()
        self.title_bar.setWindowOpacity(1.0)  # before re-parenting, same reason as control_bar
        self.title_bar.setParent(self.container)
        self.title_bar.setWindowFlags(Qt.WindowType.Widget)
        self.title_bar.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.title_bar.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, False)
        self.title_bar.reset_for_dock()
        self.root_layout.insertWidget(0, self.title_bar)
        self.title_bar.show()
        self.top_bar_visible = True

        self.size_grip.show()
        self._apply_styles(fullscreen=False)
        self.fs_btn.setIcon(make_icon("fullscreen", "#f0f0f5", 16))
        self._apply_resize_cursor(None)

    def toggle_fullscreen(self):
        if self.is_fullscreen:
            self.is_fullscreen = False
            was_max = self._was_maximized_before_fullscreen
            self._was_maximized_before_fullscreen = False
            self._leave_fullscreen_ui()
            if was_max:
                # Transition straight to maximized without an intermediate showNormal()
                # frame so the video canvas does not briefly shrink/glitch.
                self.setWindowState(
                    (self.windowState() & ~Qt.WindowState.WindowFullScreen)
                    | Qt.WindowState.WindowMaximized
                )
                self.showMaximized()
            else:
                self.showNormal()
            self._update_window_mask()
            QTimer.singleShot(150, self._ensure_bottom_bar_visible_on_exit_fullscreen)
        else:
            self._was_maximized_before_fullscreen = bool(self.isMaximized() or (self.windowState() & Qt.WindowState.WindowMaximized))
            self.is_fullscreen = True
            self.size_grip.hide()
            self._apply_styles(fullscreen=True)
            self.fs_btn.setIcon(make_icon("fullscreen_exit", "#f0f0f5", 16))
            self.showFullScreen()
            self.clearMask()

            for bar in (self.title_bar, self.control_bar):
                self.root_layout.removeWidget(bar)
                bar.translucent_mode = True
                bar.setParent(self)
                # Owned tool window: stays above the player, never above other apps
                bar.setWindowFlags(
                    Qt.WindowType.Tool |
                    Qt.WindowType.FramelessWindowHint
                )
                bar.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
                bar.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
                bar.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
                bar._fade_timer.stop()
                bar._fade_dir = 0
                bar._hiding = False
                bar._cur_opacity = bar._target_opacity
                bar.setWindowOpacity(bar._target_opacity)
                bar._update_mask()
                bar.hide()

            self._position_fullscreen_bars()
            self.controls_visible = False
            self.top_bar_visible = False
            self._last_cursor_pos = QCursor.pos()
            self.cursor_hide_timer.setInterval(max(1000, int(self.settings.get("autohide_ms", 2600))))
            self.cursor_hide_timer.start()

    def _show_controls(self):
        self.controls_visible = True
        self._apply_resize_cursor(None)
        if self.is_fullscreen:
            self._position_fullscreen_bars()
            self.control_bar.fade_in()
            self.hide_timer.start()
        else:
            self.control_bar.show()

    def _show_top_bar(self):
        self.top_bar_visible = True
        self._apply_resize_cursor(None)
        if self.is_fullscreen:
            self._position_fullscreen_bars()
            self.title_bar.fade_in()
        else:
            self.title_bar.show()

    def _hide_top_bar(self):
        if self.is_fullscreen and not self._cursor_over(self.title_bar):
            self.title_bar.fade_out()
            self.top_bar_visible = False

    def _hide_fullscreen_cursor(self):
        if not self.is_fullscreen:
            return
        if (
            self.sidebar.is_open
            or self._combo_popup_open()
            or self._cursor_over(self.control_bar)
            or self._cursor_over(self.title_bar)
            or QApplication.activeModalWidget() is not None
            or QApplication.activePopupWidget() is not None
        ):
            self.cursor_hide_timer.start()
            return
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.video_widget.setCursor(Qt.CursorShape.BlankCursor)
        QApplication.setOverrideCursor(Qt.CursorShape.BlankCursor)
        self._override_cursor_active = True

    def _restore_fullscreen_cursor(self):
        if getattr(self, "_override_cursor_active", False):
            try:
                QApplication.restoreOverrideCursor()
            except Exception:
                pass
            self._override_cursor_active = False
        self.unsetCursor()
        self.video_widget.unsetCursor()

    def _bump_fullscreen_cursor_timer(self, gpos: QPoint = None):
        if not self.is_fullscreen:
            return
        if gpos is not None:
            if self._last_cursor_pos is not None and (gpos - self._last_cursor_pos).manhattanLength() < 2:
                return
            self._last_cursor_pos = QPoint(gpos)
        self._restore_fullscreen_cursor()
        self.cursor_hide_timer.setInterval(max(1000, int(self.settings.get("autohide_ms", 2600))))
        self.cursor_hide_timer.start()

    def _hide_controls(self):
        if self.is_fullscreen:
            self.control_bar.fade_out()
            self.controls_visible = False
            self.left_arrow_btn.hide()
            self.right_arrow_btn.hide()

    def _combo_popup_open(self) -> bool:
        try:
            return bool(self.speed_combo.view().isVisible() or self.aspect_combo.view().isVisible())
        except Exception:
            return False

    def _auto_hide_controls(self):
        if self.is_fullscreen and not self.user_dragging_seek:
            if self._cursor_over(self.control_bar) or self._combo_popup_open():
                self.hide_timer.start()
                return
            self._hide_controls()

    def _poll_overlays(self):
        """Fallback cursor poll: catches fast flicks and the mouse leaving the window."""
        gpos = QCursor.pos()
        over_app = (
            QApplication.activeModalWidget() is None and self._cursor_over_app()
        )
        if self.left_arrow_btn.isVisible() or self.right_arrow_btn.isVisible():
            self._refresh_side_arrows(gpos if over_app else None)

        if not self.is_fullscreen:
            return
        geo = self.geometry()
        inside = over_app and geo.contains(gpos)
        bottom_zone_top = geo.y() + geo.height() - max(96, self.control_bar.height() + 28)
        if (
            (inside and gpos.y() >= bottom_zone_top)
            or self._cursor_over(self.control_bar)
            or self._combo_popup_open()
        ):
            if not self.controls_visible or not self.control_bar.isVisible():
                self._show_controls()
            self.hide_timer.start()
        elif self.controls_visible and not self.user_dragging_seek and not self.hide_timer.isActive():
            self.hide_timer.start()

        if inside and gpos.y() <= geo.y() + 64:
            if not self.top_bar_visible or not self.title_bar.isVisible():
                self._show_top_bar()
            elif self.title_bar._fade_dir == 0 and self.title_bar.windowOpacity() < self.title_bar._target_opacity - 0.05:
                self.title_bar._cur_opacity = self.title_bar._target_opacity
                self.title_bar.setWindowOpacity(self.title_bar._target_opacity)
        elif self.top_bar_visible:
            self._hide_top_bar()

        if self._pending_style_flush and not (
            self.control_bar._fade_timer.isActive() or self.title_bar._fade_timer.isActive()
        ):
            self._pending_style_flush = False
            self._apply_styles(fullscreen=True)

    def _update_playback_state(self):
        minimized = self.isMinimized()
        if not minimized and self.isVisible():
            self._poll_overlays()
        if not self.current_file:
            return
        try:
            paused = bool(self.mpv.pause)
            if not minimized:  # nothing to redraw while minimized
                pos = self.mpv.time_pos or 0.0
                dur = self.mpv.duration or 0.0
                self.video_duration = dur
                self.seek_slider.set_duration(dur)
                self.time_current.setText(format_time(pos))
                self.time_total.setText(format_time(dur))
                if dur > 0 and not self.user_dragging_seek:
                    self.seek_slider.setValue(int((pos / dur) * 1000))
                # keep_open pauses at the end by itself; keep the icon truthful
                self._set_play_icon(not paused)
                if not paused and self.settings.get("match_video_accent", False):
                    self._sample_video_accent_color(force=False)

            # Right after loading, eof-reached can still describe the previous file
            if time.monotonic() - self._loaded_at < 0.6:
                return
            eof_reached = bool(getattr(self.mpv, "eof_reached", False))
            if eof_reached and not self.eof_handled:
                self.eof_handled = True
                self._handle_end_of_file()
            elif not eof_reached and self.eof_handled:
                # Sought back after the end: re-arm auto-play and drop "Replay"
                self.eof_handled = False
                if self.pending_resume_pos is None:
                    self.resume_container.hide()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Events: Global Edge Resize Cursor, Drag/Drop, Right-Click, Shortcuts
    # ------------------------------------------------------------------
    def _is_text_input_focused(self) -> bool:
        fw = QApplication.focusWidget()
        if fw is None:
            return False
        # Do not hijack shortcuts inside modal dialogs (Settings, Audio Mixer, file pickers, etc.)
        win = fw.window()
        if isinstance(win, QDialog):
            return True
        if isinstance(fw, (QKeySequenceEdit, QSpinBox)):
            return True
        # Also allow typing in any QLineEdit / QTextEdit if present
        if fw.inherits("QLineEdit") or fw.inherits("QTextEdit") or fw.inherits("QPlainTextEdit"):
            return True
        return False

    def _handle_shortcut_event(self, event: QKeyEvent) -> bool:
        seek_step = int(self.settings.get("seek_step_seconds", 5))
        vol_step = int(self.settings.get("volume_step", 5))

        if event.key() == Qt.Key.Key_Escape and self.is_fullscreen:
            self.toggle_fullscreen()
            return True
        elif self._matches_shortcut(event, "play_pause"):
            self.toggle_play_pause()
            return True
        elif self._matches_shortcut(event, "seek_forward"):
            self.seek_relative(seek_step)
            return True
        elif self._matches_shortcut(event, "seek_backward"):
            self.seek_relative(-seek_step)
            return True
        elif self._matches_shortcut(event, "vol_up"):
            self.vol_slider.setValue(min(200, self.vol_slider.value() + vol_step))
            self._show_volume_osd_if_fullscreen()
            return True
        elif self._matches_shortcut(event, "vol_down"):
            self.vol_slider.setValue(max(0, self.vol_slider.value() - vol_step))
            self._show_volume_osd_if_fullscreen()
            return True
        elif self._matches_shortcut(event, "mute"):
            self.toggle_mute()
            return True
        elif self._matches_shortcut(event, "fullscreen"):
            self.toggle_fullscreen()
            return True
        elif self._matches_shortcut(event, "next_video"):
            self.play_next()
            return True
        elif self._matches_shortcut(event, "prev_video"):
            self.play_previous()
            return True
        elif self._matches_shortcut(event, "screenshot"):
            self.take_screenshot()
            return True
        elif self._matches_shortcut(event, "sub_delay_minus"):
            self._adjust_sub_delay(-0.5)
            return True
        elif self._matches_shortcut(event, "sub_delay_plus"):
            self._adjust_sub_delay(0.5)
            return True
        elif self._matches_shortcut(event, "frame_step_forward"):
            self.step_frame_forward()
            return True
        elif self._matches_shortcut(event, "frame_step_back"):
            self.step_frame_back()
            return True
        elif self._matches_shortcut(event, "toggle_favorite"):
            self.toggle_favorite()
            return True
        elif self._matches_shortcut(event, "open_file"):
            self.open_file_dialog()
            return True
        return False

    def eventFilter(self, obj, event):
        etype = event.type()
        if etype not in _FILTERED_EVENTS:  # called for every event in the app: bail early
            return False

        # An open menu or drop-down needs the arrow keys for itself
        if (
            etype == QEvent.Type.KeyPress
            and QApplication.activePopupWidget() is None
            and not self._is_text_input_focused()
        ):
            active_win = QApplication.activeWindow()
            our_windows = (
                self,
                getattr(self, "title_bar", None),
                getattr(self, "control_bar", None),
                getattr(self, "sidebar", None),
                getattr(self, "left_arrow_btn", None),
                getattr(self, "right_arrow_btn", None),
            )
            if active_win in our_windows and self._handle_shortcut_event(event):
                return True

        # Unaccepted mouse moves are re-delivered to each parent: do hover work once
        new_move = False
        if etype == QEvent.Type.MouseMove:
            gpos = event.globalPosition().toPoint()
            key = (event.timestamp(), gpos.x(), gpos.y())
            if key != self._last_hover_key:
                self._last_hover_key = key
                new_move = True
                self._refresh_side_arrows(gpos)

        if not self.is_fullscreen and not self.isMaximized():
            if etype == QEvent.Type.MouseMove:
                gpos = event.globalPosition().toPoint()
                if self.resize_edges and self.resize_start_geo:
                    self._perform_resize(gpos)
                    return True
                if new_move and QApplication.activeModalWidget() is None:
                    self._apply_resize_cursor(self._hit_test_edges_global(gpos))
            elif etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                gpos = event.globalPosition().toPoint()
                edges = self._hit_test_edges_global(gpos)
                if edges and obj in (self, self.container, self.video_widget, self.title_bar, self.control_bar):
                    self.resize_edges = edges
                    self.resize_start_geo = self.geometry()
                    self.resize_start_pos = gpos
                    return True
            elif etype == QEvent.Type.MouseButtonRelease and self.resize_edges:
                self.resize_edges = None
                self.resize_start_geo = None
                self.resize_start_pos = None
                return True

        if obj is self.video_widget and etype == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.RightButton:
                self.show_video_context_menu(event.globalPosition().toPoint())
                return True
            if event.button() == Qt.MouseButton.LeftButton and self.sidebar.is_open:
                self.sidebar.slide_close()
                return True

        if self.is_fullscreen and new_move and QApplication.activeModalWidget() is None:
            gpos = event.globalPosition().toPoint()
            self._bump_fullscreen_cursor_timer(gpos)
            global_y = gpos.y()
            geo = self.geometry()
            top_edge = geo.y()
            bottom_zone_top = geo.y() + geo.height() - max(96, self.control_bar.height() + 28)

            if global_y <= top_edge + 64:
                if not self.top_bar_visible:
                    self._show_top_bar()
            elif self.top_bar_visible:
                self._hide_top_bar()

            in_bottom_zone = geo.contains(gpos) and (global_y >= bottom_zone_top)
            if in_bottom_zone or self._cursor_over(self.control_bar) or self._combo_popup_open():
                if not self.controls_visible or not self.control_bar.isVisible():
                    self._show_controls()
                else:
                    self.hide_timer.start()
            elif self.controls_visible and not self.user_dragging_seek and not self.hide_timer.isActive():
                self.hide_timer.start()

        return False

    def _perform_resize(self, gpos: QPoint):
        delta = gpos - self.resize_start_pos
        geo = QRect(self.resize_start_geo)
        left, right, top, bottom = self.resize_edges
        min_w, min_h = self.minimumWidth(), self.minimumHeight()
        if left:
            geo.setLeft(min(geo.right() - min_w, geo.left() + delta.x()))
        if right:
            geo.setRight(max(geo.left() + min_w, geo.right() + delta.x()))
        if top:
            geo.setTop(min(geo.bottom() - min_h, geo.top() + delta.y()))
        if bottom:
            geo.setBottom(max(geo.top() + min_h, geo.bottom() + delta.y()))
        self.setGeometry(geo)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            ext = Path(path).suffix.lower()
            if ext in VIDEO_EXTENSIONS:
                self.load_file(path)
                break
            elif ext in SUBTITLE_EXTENSIONS and self.current_file:
                self._add_subtitle(path)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.RightButton:
            self.show_video_context_menu(event.globalPosition().toPoint())
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if not self.is_fullscreen and not self.isMaximized():
                edges = self._hit_test_edges_global(event.globalPosition().toPoint())
                if edges:
                    self.resize_edges = edges
                    self.resize_start_geo = self.geometry()
                    self.resize_start_pos = event.globalPosition().toPoint()
                    event.accept()
                    return

            if self.sidebar.is_open and event.position().y() > self.title_bar.height():
                self.sidebar.slide_close()
                event.accept()
                return

            if self.is_fullscreen:
                event.accept()
            elif event.position().y() <= self.title_bar.height():
                self.drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()

    def mouseMoveEvent(self, event: QMouseEvent):
        if self.is_fullscreen:
            self.unsetCursor()
            self.video_widget.unsetCursor()
            return

        if self.resize_edges and self.resize_start_geo and event.buttons() == Qt.MouseButton.LeftButton:
            self._perform_resize(event.globalPosition().toPoint())
            event.accept()
            return

        if self.drag_pos is not None and event.buttons() == Qt.MouseButton.LeftButton:
            if not self.isMaximized() and not self.is_fullscreen:
                self.move(event.globalPosition().toPoint() - self.drag_pos)
                event.accept()
                return

        edges = self._hit_test_edges_global(event.globalPosition().toPoint())
        self._apply_resize_cursor(edges)

    def mouseReleaseEvent(self, event: QMouseEvent):
        self.drag_pos = None
        self.resize_edges = None
        self.resize_start_geo = None
        self.resize_start_pos = None

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if event.position().y() > self.title_bar.height() or self.is_fullscreen:
            self.toggle_fullscreen()

    def _show_volume_osd_if_fullscreen(self):
        if self.is_fullscreen and hasattr(self, "volume_osd"):
            self.volume_osd.show_volume(
                self.vol_slider.value(),
                bool(self.mpv.mute),
                self.geometry()
            )

    def wheelEvent(self, event: QWheelEvent):
        dy = event.angleDelta().y()
        if not dy:  # horizontal scrolling must not change the volume
            return
        # Touchpads send many tiny deltas; act once per wheel notch (120 units)
        if (dy > 0) != (self._wheel_accum > 0):
            self._wheel_accum = 0
        self._wheel_accum += dy
        notches = int(self._wheel_accum / 120)
        if not notches:
            return
        self._wheel_accum -= notches * 120
        step = int(self.settings.get("volume_step", 5))
        new_vol = max(0, min(200, self.vol_slider.value() + notches * step))
        self.vol_slider.setValue(new_vol)
        self._show_volume_osd_if_fullscreen()

    def _matches_shortcut(self, event: QKeyEvent, action_name: str) -> bool:
        sc_str = self.settings.get("shortcuts", {}).get(action_name, DEFAULT_SHORTCUTS.get(action_name, ""))
        if not sc_str:
            return False
        pressed = QKeySequence(event.keyCombination())
        target = QKeySequence(sc_str)
        return pressed.matches(target) == QKeySequence.SequenceMatch.ExactMatch

    def keyPressEvent(self, event: QKeyEvent):
        if self._handle_shortcut_event(event):
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        state = self.windowState()
        is_normal_state = (
            not self.is_fullscreen
            and not self.isMaximized()
            and not (state & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen | Qt.WindowState.WindowMinimized))
        )
        w, h = max(520, self.width()), max(340, self.height())
        if is_normal_state and not self._is_screen_filling_size(w, h):
            self._normal_window_size = (w, h)
            self.settings["window_width"] = w
            self.settings["window_height"] = h
        elif self._normal_window_size:
            self.settings["window_width"], self.settings["window_height"] = self._normal_window_size
        self._save_history()
        self._save_settings()
        # Nothing may touch mpv once it is terminated
        self._closing = True
        QApplication.instance().removeEventFilter(self)
        for timer in (self.ui_timer, self.hide_timer, self._title_restore_timer):
            timer.stop()
        for bar in (self.title_bar, self.control_bar, self.sidebar, self.left_arrow_btn, self.right_arrow_btn, self.volume_osd, self.favorite_osd, self.screenshot_blink):
            try:
                bar.close()
            except Exception:
                pass
        self.cursor_hide_timer.stop()
        self._accent_anim_timer.stop()
        self._restore_fullscreen_cursor()
        try:
            self.mpv.terminate()
        except Exception:
            pass
        event.accept()
