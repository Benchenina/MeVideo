from PyQt6.QtCore import Qt, QTimer, QSize, QRect
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSlider
from app.theme import make_icon

class SideNavArrow(QPushButton):
    def __init__(self, direction: str, parent=None):
        super().__init__(parent)
        self.direction = direction  # "prev" or "next"
        self.setWindowFlags(
            Qt.WindowType.Tool |
            Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._accent_hex = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(26, 78)  # Horizontally thin, vertically wide
        icon_name = "chevron_left" if direction == "prev" else "chevron_right"
        self.setIcon(make_icon(icon_name, "#ffffff", 18))
        self.setIconSize(QSize(18, 18))
        self.setToolTip("Previous Video" if direction == "prev" else "Next Video")
        self.set_accent_color("#6366f1")

    def set_accent_color(self, hex_color: str):
        if hex_color == self._accent_hex:
            return
        self._accent_hex = hex_color
        c = QColor(hex_color)
        if not c.isValid():
            c = QColor("#6366f1")
        r, g, b = c.red(), c.green(), c.blue()
        self.setStyleSheet(f"""
            QPushButton {{
                background-color: rgba(16, 16, 22, 130);
                border: 1px solid rgba(255, 255, 255, 38);
                border-radius: 10px;
                padding: 0px;
            }}
            QPushButton:hover {{
                background-color: rgba(36, 36, 48, 210);
                border: 1px solid rgba(255, 255, 255, 85);
            }}
            QPushButton:pressed {{
                background-color: rgba({r}, {g}, {b}, 220);
                border: 1px solid rgba({r}, {g}, {b}, 255);
            }}
        """)

class VolumeOSD(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("VolumeOSD")
        self.setWindowFlags(
            Qt.WindowType.Tool |
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFixedSize(260, 46)

        self._accent = None
        self._cur_opacity = 0.0
        self._target_opacity = 0.90
        self._fade_dir = 0

        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(16)
        self._fade_timer.timeout.connect(self._step_fade)

        self._hide_timer = QTimer(self)
        self._hide_timer.setInterval(1100)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.fade_out)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(10)

        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(20, 20)
        lay.addWidget(self.icon_lbl)

        self.bar = QSlider(Qt.Orientation.Horizontal)
        self.bar.setRange(0, 200)
        self.bar.setValue(100)
        lay.addWidget(self.bar, 1)

        self.pct_lbl = QLabel("100%")
        self.pct_lbl.setFixedWidth(44)
        self.pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pct_lbl.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; font-family: monospace; background: transparent;")
        lay.addWidget(self.pct_lbl)

        self.set_accent_color("#6366f1")

    def set_accent_color(self, hex_color: str):
        if hex_color == self._accent:
            return
        self._accent = hex_color
        self.bar.setStyleSheet(f"""
            QSlider {{ background: transparent; }}
            QSlider::groove:horizontal {{
                height: 5px;
                background: rgba(255, 255, 255, 55);
                border-radius: 2px;
            }}
            QSlider::sub-page:horizontal {{
                background: {hex_color};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                width: 0px;
                height: 0px;
                background: transparent;
            }}
        """)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setBrush(QColor(16, 16, 22, 210))
        painter.setPen(QColor(255, 255, 255, 45))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 13, 13)
        painter.end()

    def show_volume(self, value: int, muted: bool, parent_geo: QRect):
        val = 0 if muted else max(0, min(200, int(value)))
        self.bar.setValue(val)
        self.pct_lbl.setText("MUTE" if muted else f"{val}%")
        if muted or val == 0:
            icon_name = "vol_mute"
        elif val < 50:
            icon_name = "vol_low"
        else:
            icon_name = "vol_high"
        self.icon_lbl.setPixmap(make_icon(icon_name, "#ffffff", 18).pixmap(18, 18))

        x = parent_geo.x() + (parent_geo.width() - self.width()) // 2
        y = parent_geo.y() + 22
        self.move(x, y)

        self._fade_dir = 1
        if not self.isVisible():
            self._cur_opacity = 0.25
            self.setWindowOpacity(self._cur_opacity)
            self.show()
        self.raise_()
        if not self._fade_timer.isActive():
            self._fade_timer.start()
        self._hide_timer.start()

    def fade_out(self):
        if not self.isVisible():
            return
        self._fade_dir = -1
        if not self._fade_timer.isActive():
            self._fade_timer.start()

    def _step_fade(self):
        step = 0.12
        if self._fade_dir == 1:
            self._cur_opacity = min(self._target_opacity, self._cur_opacity + step)
            self.setWindowOpacity(self._cur_opacity)
            if self._cur_opacity >= self._target_opacity:
                self._fade_dir = 0
                self._fade_timer.stop()
        elif self._fade_dir == -1:
            self._cur_opacity = max(0.0, self._cur_opacity - step)
            self.setWindowOpacity(self._cur_opacity)
            if self._cur_opacity <= 0.0:
                self._fade_dir = 0
                self._fade_timer.stop()
                self.hide()
        else:
            self._fade_timer.stop()

class FavoriteOSD(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("FavoriteOSD")
        self.setWindowFlags(
            Qt.WindowType.Tool |
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

        self._cur_opacity = 0.0
        self._target_opacity = 0.92
        self._fade_dir = 0

        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(16)
        self._fade_timer.timeout.connect(self._step_fade)

        self._hide_timer = QTimer(self)
        self._hide_timer.setInterval(1100)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.fade_out)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 8, 18, 8)
        lay.setSpacing(10)

        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(20, 20)
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        self.text_lbl = QLabel("Added to Favorites")
        self.text_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text_lbl.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; background: transparent;")
        lay.addWidget(self.text_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setBrush(QColor(16, 16, 22, 215))
        painter.setPen(QColor(255, 255, 255, 45))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 12, 12)
        painter.end()

    def show_favorite_status(self, added: bool, parent_geo: QRect):
        if added:
            self.icon_lbl.setPixmap(make_icon("heart_filled", "#f43f5e", 18).pixmap(18, 18))
            msg = "Added to Favorites"
        else:
            self.icon_lbl.setPixmap(make_icon("heart_outline", "#e2e2ee", 18).pixmap(18, 18))
            msg = "Removed from Favorites"

        self.text_lbl.setText(msg)
        fm = self.text_lbl.fontMetrics()
        text_w = fm.horizontalAdvance(msg) + 6
        text_h = max(20, fm.height())
        self.text_lbl.setFixedSize(text_w, text_h)

        lay = self.layout()
        margins = lay.contentsMargins()
        total_w = margins.left() + self.icon_lbl.width() + lay.spacing() + text_w + margins.right()
        total_h = max(42, margins.top() + max(self.icon_lbl.height(), text_h) + margins.bottom())
        self.setFixedSize(total_w, total_h)
        lay.activate()

        x = parent_geo.x() + (parent_geo.width() - total_w) // 2
        y = parent_geo.y() + 74
        self.move(x, y)

        self._fade_dir = 1
        if not self.isVisible():
            self._cur_opacity = 0.25
            self.setWindowOpacity(self._cur_opacity)
            self.show()
        self.raise_()
        if not self._fade_timer.isActive():
            self._fade_timer.start()
        self._hide_timer.start()

    def fade_out(self):
        if not self.isVisible():
            return
        self._fade_dir = -1
        if not self._fade_timer.isActive():
            self._fade_timer.start()

    def _step_fade(self):
        step = 0.12
        if self._fade_dir == 1:
            self._cur_opacity = min(self._target_opacity, self._cur_opacity + step)
            self.setWindowOpacity(self._cur_opacity)
            if self._cur_opacity >= self._target_opacity:
                self._fade_dir = 0
                self._fade_timer.stop()
        elif self._fade_dir == -1:
            self._cur_opacity = max(0.0, self._cur_opacity - step)
            self.setWindowOpacity(self._cur_opacity)
            if self._cur_opacity <= 0.0:
                self._fade_dir = 0
                self._fade_timer.stop()
                self.hide()
        else:
            self._fade_timer.stop()
