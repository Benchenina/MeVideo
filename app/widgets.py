from PyQt6.QtCore import Qt, QTimer, QPoint, pyqtSignal, QRect
from PyQt6.QtGui import QMouseEvent, QPainter, QColor, QRegion, QPainterPath
from PyQt6.QtWidgets import QFrame, QSlider, QToolTip
from app.theme import format_time

class SeekSlider(QSlider):
    seekRequested = pyqtSignal(float)

    def __init__(self, orientation=Qt.Orientation.Horizontal, parent=None):
        super().__init__(orientation, parent)
        self.setMouseTracking(True)
        self.duration = 0.0
        self._dragging = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_duration(self, duration: float):
        self.duration = max(0.0, float(duration or 0.0))

    def _pos_to_ratio(self, x: float) -> float:
        w = max(1, self.width())
        return min(1.0, max(0.0, x / w))

    def _scrub_to_x(self, x: float):
        ratio = self._pos_to_ratio(x)
        target_sec = ratio * self.duration
        self.setValue(int(ratio * self.maximum()))
        self.seekRequested.emit(target_sec)
        QToolTip.showText(
            self.mapToGlobal(QPoint(int(x), -30)),
            format_time(target_sec),
            self
        )

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton and self.duration > 0:
            self._dragging = True
            self.sliderPressed.emit()
            self._scrub_to_x(event.position().x())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if self.duration > 0:
            if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
                self._scrub_to_x(event.position().x())
                event.accept()
                return
            ratio = self._pos_to_ratio(event.position().x())
            target_sec = ratio * self.duration
            QToolTip.showText(
                self.mapToGlobal(QPoint(int(event.position().x()), -30)),
                format_time(target_sec),
                self
            )
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            if self.duration > 0:
                self._scrub_to_x(event.position().x())
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

class OverlayBarFrame(QFrame):
    def __init__(self, object_name: str, parent=None):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.translucent_mode = False
        self._target_opacity = 0.80  # Translucent glass opacity when visible in fullscreen
        self._cur_opacity = 1.0
        self._fade_dir = 0  # 1 = fading in, -1 = fading out, 0 = idle
        self._hiding = False

        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(16)  # ~60fps smooth timer fade
        self._fade_timer.timeout.connect(self._step_fade)

    def _update_mask(self):
        if self.translucent_mode and self.width() > 0 and self.height() > 0:
            path = QPainterPath()
            path.addRoundedRect(0, 0, self.width(), self.height(), 14, 14)
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))
        else:
            self.clearMask()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_content"):
            self._content.setGeometry(0, 0, self.SIDEBAR_WIDTH, self.height())
        self._update_mask()

    def reset_for_dock(self):
        """Stop any fade timer and restore full opacity when docking back."""
        self._fade_timer.stop()
        self._fade_dir = 0
        self._hiding = False
        self._cur_opacity = 1.0
        self.setWindowOpacity(1.0)
        self.clearMask()
        self.show()

    def fade_in(self):
        if self._fade_dir == 1 and self.isVisible() and self.windowOpacity() > 0.1:
            self.raise_()
            return
        self._hiding = False
        self._fade_dir = 1
        if not self.isVisible() or self._cur_opacity > self._target_opacity or self.windowOpacity() <= 0.05:
            self._cur_opacity = 0.15
            self.setWindowOpacity(self._cur_opacity)
            self.show()
        self.raise_()
        if not self._fade_timer.isActive():
            self._fade_timer.start()

    def fade_out(self):
        if not self.isVisible() or self._fade_dir == -1:
            return
        self._hiding = True
        self._fade_dir = -1
        if not self._fade_timer.isActive():
            self._fade_timer.start()

    def _step_fade(self):
        step = 0.18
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
                self._hiding = False
                self.hide()
        else:
            self._fade_timer.stop()

    def paintEvent(self, event):
        if self.translucent_mode:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            # Soft translucent dark glass background
            painter.setBrush(QColor(14, 14, 20, 185))
            painter.setPen(QColor(255, 255, 255, 42))
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 14, 14)
            painter.end()
        else:
            super().paintEvent(event)

class RoundedContainer(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("MainContainer")

class ScreenshotBlinkOverlay(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ScreenshotBlinkOverlay")
        self.setWindowFlags(
            Qt.WindowType.Tool |
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

        self._accent = "#6366f1"
        self._alpha = 0
        self._phase = 0  # 0 = idle, 1 = flash in, -1 = fade out

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)

    def set_accent_color(self, hex_color: str):
        c = QColor(hex_color)
        if c.isValid():
            self._accent = hex_color

    def paintEvent(self, event):
        if self._alpha <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        col = QColor(self._accent)
        if not col.isValid():
            col = QColor("#6366f1")
        col.setAlpha(int(max(0, min(255, self._alpha))))

        pen_width = 3
        pen = painter.pen()
        pen.setColor(col)
        pen.setWidth(pen_width)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rect = self.rect().adjusted(2, 2, -2, -2)
        painter.drawRoundedRect(rect, 12, 12)
        painter.end()

    def trigger(self, target_geo: QRect, accent_color: str = None):
        if accent_color:
            self.set_accent_color(accent_color)
        self.setGeometry(target_geo)
        self._alpha = 245
        self._phase = -1
        self.setWindowOpacity(1.0)
        if not self.isVisible():
            self.show()
        self.raise_()
        self.update()
        if not self._timer.isActive():
            self._timer.start()

    def _step(self):
        if self._phase == -1:
            self._alpha -= 14
            if self._alpha <= 0:
                self._alpha = 0
                self._phase = 0
                self._timer.stop()
                self.hide()
                return
            self.setWindowOpacity(max(0.0, self._alpha / 255.0))
            self.update()
        else:
            self._timer.stop()
