import os
from PyQt6.QtCore import Qt, QRect, QSize, QModelIndex, QAbstractListModel, QPropertyAnimation, QEasingCurve, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QRegion
from PyQt6.QtWidgets import (
    QFrame, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QListView, QStyledItemDelegate, QStyle
)
from app.theme import SCROLLBAR_CSS, format_time, make_icon

class QueueListModel(QAbstractListModel):
    def __init__(self, items=None, current_file=None, parent=None):
        super().__init__(parent)
        self._items = list(items) if items else []
        self._names = [os.path.basename(p) for p in self._items]
        self._current_norm = os.path.normcase(current_file) if current_file else None

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._items):
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self._names[row]
        if role == Qt.ItemDataRole.UserRole:
            return self._items[row]
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._names[row]
        if role == Qt.ItemDataRole.UserRole + 1:
            return bool(self._current_norm and os.path.normcase(self._items[row]) == self._current_norm)
        return None

    def set_playlist(self, items, current_file):
        self.beginResetModel()
        self._items = list(items) if items else []
        self._names = [os.path.basename(p) for p in self._items]
        self._current_norm = os.path.normcase(current_file) if current_file else None
        self.endResetModel()

    def set_current_file(self, current_file):
        new_norm = os.path.normcase(current_file) if current_file else None
        if new_norm == self._current_norm:
            return
        self._current_norm = new_norm
        if self._items:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._items) - 1, 0),
                [Qt.ItemDataRole.UserRole + 1]
            )

class QueueItemDelegate(QStyledItemDelegate):
    def __init__(self, accent_color="#6366f1", parent=None):
        super().__init__(parent)
        self.accent_color = accent_color

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 38)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = option.rect.adjusted(2, 2, -2, -2)
        is_current = bool(index.data(Qt.ItemDataRole.UserRole + 1))
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if is_current:
            bg = QColor(255, 255, 255, 30)
            border = QColor(self.accent_color)
        elif is_hover:
            bg = QColor(255, 255, 255, 26)
            border = QColor(self.accent_color)
        else:
            bg = QColor(255, 255, 255, 11)
            border = QColor(255, 255, 255, 18)

        painter.setBrush(bg)
        painter.setPen(border)
        painter.drawRoundedRect(rect, 8, 8)

        # Row index number
        idx_text = f"{index.row() + 1:02d}"
        idx_rect = QRect(rect.left() + 10, rect.top(), 32, rect.height())
        idx_color = QColor(self.accent_color) if is_current else QColor("#8c8ca0")
        font = painter.font()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(idx_color)
        painter.drawText(idx_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, idx_text)

        # Filename text (elided if long)
        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        text_rect = QRect(rect.left() + 44, rect.top(), max(10, rect.width() - 54), rect.height())
        font.setBold(is_current)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff") if is_current else QColor("#e2e2ee"))
        elided = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        painter.restore()

class AnimatedSideBar(QFrame):
    videoSelected = pyqtSignal(str, bool)   # (path, is_from_playlist)
    favoriteRemoved = pyqtSignal(str)
    favoriteLockToggled = pyqtSignal(bool)
    closed = pyqtSignal()

    SIDEBAR_WIDTH = 310

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SideBar")
        self.setWindowFlags(
            Qt.WindowType.Tool |
            Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

        self.mode = "favorites"  # "favorites", "playlist", or "history"
        self.history_enabled = True
        self.favorites_lock_enabled = False
        self.accent_color = "#6366f1"
        self.current_file = None
        self.is_open = False
        self._clip_right = 0

        self._anchor_geo = QRect()

        self.setMinimumSize(0, 0)
        self.anim = QPropertyAnimation(self, b"geometry")
        self.anim.setDuration(210)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.finished.connect(self._on_anim_finished)

        self._build_ui()

    def _update_mask(self):
        if self.width() > 0 and self.height() > 0:
            path = QPainterPath()
            path.addRoundedRect(0, 0, self.width(), self.height(), 14, 14)
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_content"):
            self._content.setGeometry(0, 0, self.SIDEBAR_WIDTH, self.height())
        self._update_mask()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        # Low opacity dark glass background
        painter.setBrush(QColor(16, 16, 22, 155))
        painter.setPen(QColor(255, 255, 255, 36))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 14, 14)
        painter.end()

    def _build_ui(self):
        self._content = QWidget(self)
        self._content.setFixedWidth(self.SIDEBAR_WIDTH)
        outer = QVBoxLayout(self._content)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(6)
        self.header_label = QLabel("Favorites")
        self.header_label.setStyleSheet("color: #ffffff; font-size: 15px; font-weight: 700; background: transparent;")
        header.addWidget(self.header_label, 1)

        self.close_arrow_btn = QPushButton()
        self.close_arrow_btn.setIcon(make_icon("chevron_right", "#e4e4ec", 16))
        self.close_arrow_btn.setIconSize(QSize(16, 16))
        self.close_arrow_btn.setFixedSize(28, 28)
        self.close_arrow_btn.setToolTip("Close sidebar")
        self.close_arrow_btn.setStyleSheet("""
            QPushButton { background-color: rgba(255,255,255,22); border: none; border-radius: 7px; }
            QPushButton:hover { background-color: rgba(255,255,255,48); }
        """)
        self.close_arrow_btn.clicked.connect(self.slide_close)
        header.addWidget(self.close_arrow_btn)
        outer.addLayout(header)

        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        self.tab_fav_btn = QPushButton("Favorites")
        self.tab_fav_btn.clicked.connect(lambda: self._switch_tab("favorites"))
        self.tab_pl_btn = QPushButton("Queue")
        self.tab_pl_btn.clicked.connect(lambda: self._switch_tab("playlist"))
        self.tab_hist_btn = QPushButton("History")
        self.tab_hist_btn.clicked.connect(lambda: self._switch_tab("history"))
        tabs.addWidget(self.tab_fav_btn, 1)
        tabs.addWidget(self.tab_pl_btn, 1)
        tabs.addWidget(self.tab_hist_btn, 1)
        outer.addLayout(tabs)

        self.fav_lock_bar = QHBoxLayout()
        self.fav_lock_bar.setSpacing(6)
        self.fav_lock_btn = QPushButton("Lock to Favorites: Off")
        self.fav_lock_btn.setCheckable(True)
        self.fav_lock_btn.setToolTip("Cycle only through videos in Favorites")
        self.fav_lock_btn.clicked.connect(self._on_fav_lock_clicked)
        self.fav_lock_bar.addWidget(self.fav_lock_btn, 1)
        self.fav_lock_host = QWidget()
        self.fav_lock_host.setLayout(self.fav_lock_bar)
        outer.addWidget(self.fav_lock_host)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; } QWidget { background: transparent; }" + SCROLLBAR_CSS)
        self.list_host = QWidget()
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 0, 4, 0)
        self.list_layout.setSpacing(6)
        self.scroll.setWidget(self.list_host)
        outer.addWidget(self.scroll, 1)

        # Virtualized list view for Current Queue (instant even with 10,000+ videos)
        self.queue_model = QueueListModel(parent=self)
        self.queue_delegate = QueueItemDelegate(self.accent_color, parent=self)
        self.queue_view = QListView()
        self.queue_view.setModel(self.queue_model)
        self.queue_view.setItemDelegate(self.queue_delegate)
        self.queue_view.setUniformItemSizes(True)
        self.queue_view.setMouseTracking(True)
        self.queue_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.queue_view.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.queue_view.setCursor(Qt.CursorShape.PointingHandCursor)
        self.queue_view.setStyleSheet("QListView { background: transparent; border: none; outline: 0; }" + SCROLLBAR_CSS)
        self.queue_view.clicked.connect(self._on_queue_item_clicked)
        self.queue_view.hide()
        outer.addWidget(self.queue_view, 1)

        self._favorites = []
        self._playlist = []
        self._history = {}
        self._fav_dirty = True
        self._hist_dirty = True
        self._style_tabs()

    def _on_queue_item_clicked(self, index: QModelIndex):
        path = index.data(Qt.ItemDataRole.UserRole)
        if path and os.path.isfile(path):
            self.videoSelected.emit(path, True)

    def _switch_tab(self, mode: str):
        self.mode = mode
        self._style_tabs()
        self._populate()

    def set_history_enabled(self, enabled: bool):
        enabled = bool(enabled)
        if enabled == self.history_enabled:
            return
        self.history_enabled = enabled
        if not self.history_enabled and self.mode == "history":
            self.mode = "favorites"
        self._style_tabs()

    def _on_fav_lock_clicked(self, checked: bool):
        self.favorites_lock_enabled = bool(checked)
        self._style_fav_lock_btn()
        self.favoriteLockToggled.emit(self.favorites_lock_enabled)

    def set_favorites_lock_enabled(self, enabled: bool):
        enabled = bool(enabled)
        if enabled == self.favorites_lock_enabled:
            return
        self.favorites_lock_enabled = enabled
        self.fav_lock_btn.blockSignals(True)
        self.fav_lock_btn.setChecked(enabled)
        self.fav_lock_btn.blockSignals(False)
        self._style_fav_lock_btn()

    def _style_fav_lock_btn(self):
        if not hasattr(self, "fav_lock_btn"):
            return
        if self.favorites_lock_enabled:
            self.fav_lock_btn.setText("Favorites Lock: ON")
            self.fav_lock_btn.setStyleSheet(
                f"QPushButton {{ background-color: {self.accent_color}; color: #ffffff; border: none; border-radius: 7px; padding: 5px 8px; font-size: 11px; font-weight: 700; }}"
            )
        else:
            self.fav_lock_btn.setText("Favorites Lock: OFF")
            self.fav_lock_btn.setStyleSheet(
                "QPushButton { background-color: rgba(255,255,255,18); color: #c8c8d8; border: 1px solid rgba(255,255,255,28); border-radius: 7px; padding: 5px 8px; font-size: 11px; font-weight: 600; }"
                "QPushButton:hover { background-color: rgba(255,255,255,34); }"
            )

    def _style_tabs(self):
        active_css = f"QPushButton {{ background-color: {self.accent_color}; color: #ffffff; border: none; border-radius: 7px; padding: 5px; font-size: 12px; font-weight: 600; }}"
        idle_css = "QPushButton { background-color: rgba(255,255,255,20); color: #c8c8d8; border: none; border-radius: 7px; padding: 5px; font-size: 12px; } QPushButton:hover { background-color: rgba(255,255,255,38); }"
        self.tab_fav_btn.setStyleSheet(active_css if self.mode == "favorites" else idle_css)
        self.tab_pl_btn.setStyleSheet(active_css if self.mode == "playlist" else idle_css)
        if hasattr(self, "tab_hist_btn"):
            self.tab_hist_btn.setVisible(self.history_enabled)
            self.tab_hist_btn.setStyleSheet(active_css if self.mode == "history" else idle_css)
        if hasattr(self, "fav_lock_host"):
            self.fav_lock_host.setVisible(self.mode == "favorites")
        self._style_fav_lock_btn()
        titles = {"favorites": "Favorites", "playlist": "Current Playlist", "history": "Watch History"}
        self.header_label.setText(titles.get(self.mode, "Favorites"))

    def update_data(self, favorites: list, playlist: list, current_file: str, accent_color: str, history: dict = None, history_enabled: bool = True, favorites_lock_enabled: bool = False):
        accent_changed = accent_color != self.accent_color
        if favorites != self._favorites or current_file != self.current_file:
            self._fav_dirty = True
        new_hist = dict(history) if isinstance(history, dict) else {}
        if new_hist != self._history or current_file != self.current_file:
            self._hist_dirty = True
        self._favorites = list(favorites)
        self._history = new_hist
        if playlist is not self._playlist and (len(playlist) != len(self._playlist) or playlist != self._playlist):
            self._playlist = list(playlist)
            self.queue_model.set_playlist(self._playlist, current_file)
        else:
            self.queue_model.set_current_file(current_file)
        self.current_file = current_file
        self.accent_color = accent_color
        self.queue_delegate.accent_color = accent_color
        self.set_history_enabled(history_enabled)
        self.set_favorites_lock_enabled(favorites_lock_enabled)
        if accent_changed:
            # Rows bake the accent into their stylesheet, so rebuild them
            self._fav_dirty = True
            self._hist_dirty = True
            self._style_tabs()
        self._populate()

    def _populate(self):
        if self.mode == "playlist":
            self.scroll.hide()
            self.queue_view.show()
            self.queue_view.viewport().update()
            return

        self.queue_view.hide()
        self.scroll.show()
        if self.mode == "history":
            if not self._hist_dirty and self.list_layout.count() > 0:
                return
            self._hist_dirty = False
            while self.list_layout.count():
                item = self.list_layout.takeAt(0)
                w = item.widget()
                if w:
                    w.deleteLater()
            if not self._history:
                lbl = QLabel("No watch history yet.")
                lbl.setStyleSheet("color: #9898aa; font-size: 12px; padding: 24px 6px;")
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.list_layout.addWidget(lbl)
                self.list_layout.addStretch(1)
                return
            for vp, pos in self._history.items():
                self.list_layout.addWidget(self._build_hist_row(vp, pos))
            self.list_layout.addStretch(1)
            return

        if not self._fav_dirty and self.list_layout.count() > 0:
            return
        self._fav_dirty = False

        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        if not self._favorites:
            lbl = QLabel("No favorite videos yet.")
            lbl.setStyleSheet("color: #9898aa; font-size: 12px; padding: 24px 6px;")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.list_layout.addWidget(lbl)
            self.list_layout.addStretch(1)
            return

        for vp in self._favorites:
            self.list_layout.addWidget(self._build_fav_row(vp))
        self.list_layout.addStretch(1)

    def _build_fav_row(self, video_path: str) -> QFrame:
        is_current = bool(self.current_file and os.path.normcase(self.current_file) == os.path.normcase(video_path))
        row = QFrame()
        row.setFixedHeight(40)
        border_col = self.accent_color if is_current else "rgba(255,255,255,22)"
        bg_col = "rgba(255,255,255,26)" if is_current else "rgba(255,255,255,12)"
        row.setStyleSheet(f"""
            QFrame {{
                background-color: {bg_col};
                border: 1px solid {border_col};
                border-radius: 9px;
            }}
            QFrame:hover {{
                background-color: rgba(255,255,255,34);
                border: 1px solid {self.accent_color};
            }}
        """)
        row.setCursor(Qt.CursorShape.PointingHandCursor)

        h = QHBoxLayout(row)
        h.setContentsMargins(8, 7, 8, 7)
        h.setSpacing(8)

        name = os.path.basename(video_path)
        if not os.path.isfile(video_path):
            name += " (missing)"
        title = QLabel(name)
        title.setWordWrap(False)
        title.setStyleSheet(
            f"border: none; color: {'#ffffff' if is_current else '#f0f0f8'}; "
            f"font-size: 12px; font-weight: {'600' if is_current else '400'};"
        )
        title.setToolTip(video_path)
        h.addWidget(title, 1)

        rm = QPushButton()
        rm.setIcon(make_icon("close", "#d4d4e4", 11))
        rm.setIconSize(QSize(11, 11))
        rm.setFixedSize(22, 22)
        rm.setToolTip("Remove from Favorites")
        rm.setStyleSheet("""
            QPushButton { background-color: rgba(0,0,0,90); border: none; border-radius: 6px; }
            QPushButton:hover { background-color: #e11d48; }
        """)
        rm.clicked.connect(lambda checked, p=video_path: self._remove_fav(p))
        h.addWidget(rm, 0, Qt.AlignmentFlag.AlignVCenter)

        def on_press(event, p=video_path):
            if event.button() == Qt.MouseButton.LeftButton and os.path.isfile(p):
                self.videoSelected.emit(p, False)

        row.mousePressEvent = on_press
        return row

    def _build_queue_row(self, index: int, video_path: str) -> QFrame:
        """Lightweight text-only row for Current Queue (no thumbnails for speed)."""
        is_current = bool(self.current_file and os.path.normcase(self.current_file) == os.path.normcase(video_path))
        row = QFrame()
        border_col = self.accent_color if is_current else "rgba(255,255,255,16)"
        bg_col = "rgba(255,255,255,28)" if is_current else "rgba(255,255,255,10)"
        row.setStyleSheet(f"""
            QFrame {{
                background-color: {bg_col};
                border: 1px solid {border_col};
                border-radius: 8px;
            }}
            QFrame:hover {{
                background-color: rgba(255,255,255,34);
                border: 1px solid {self.accent_color};
            }}
        """)
        row.setCursor(Qt.CursorShape.PointingHandCursor)

        h = QHBoxLayout(row)
        h.setContentsMargins(10, 7, 10, 7)
        h.setSpacing(8)

        idx_lbl = QLabel(f"{index:02d}")
        idx_lbl.setFixedWidth(22)
        idx_color = self.accent_color if is_current else "#8c8ca0"
        idx_lbl.setStyleSheet(f"border: none; color: {idx_color}; font-size: 11px; font-weight: 700; font-family: monospace;")
        h.addWidget(idx_lbl)

        name = os.path.basename(video_path)
        if not os.path.isfile(video_path):
            name += " (missing)"
        title = QLabel(name)
        title.setWordWrap(False)
        title.setStyleSheet(f"border: none; color: {'#ffffff' if is_current else '#e2e2ee'}; font-size: 12px; font-weight: {'600' if is_current else '400'};")
        title.setToolTip(name)
        h.addWidget(title, 1)

        def on_press(event, p=video_path):
            if event.button() == Qt.MouseButton.LeftButton and os.path.isfile(p):
                self.videoSelected.emit(p, True)

        row.mousePressEvent = on_press
        return row

    def _build_hist_row(self, video_path: str, pos: float) -> QFrame:
        is_current = bool(self.current_file and os.path.normcase(self.current_file) == os.path.normcase(video_path))
        row = QFrame()
        border_col = self.accent_color if is_current else "rgba(255,255,255,22)"
        bg_col = "rgba(255,255,255,26)" if is_current else "rgba(255,255,255,12)"
        row.setStyleSheet(f"""
            QFrame {{
                background-color: {bg_col};
                border: 1px solid {border_col};
                border-radius: 9px;
            }}
            QFrame:hover {{
                background-color: rgba(255,255,255,34);
                border: 1px solid {self.accent_color};
            }}
        """)
        row.setCursor(Qt.CursorShape.PointingHandCursor)

        h = QHBoxLayout(row)
        h.setContentsMargins(8, 7, 8, 7)
        h.setSpacing(8)

        name = os.path.basename(video_path)
        if not os.path.isfile(video_path):
            name += " (missing)"
        title = QLabel(name)
        title.setWordWrap(False)
        title.setStyleSheet("border: none; color: #f0f0f8; font-size: 12px;")
        title.setToolTip(video_path)
        h.addWidget(title, 1)

        try:
            pos_str = format_time(float(pos))
        except Exception:
            pos_str = "00:00"
        pos_lbl = QLabel(pos_str)
        pos_lbl.setStyleSheet("border: none; color: #a8a8be; font-size: 11px; font-family: monospace;")
        h.addWidget(pos_lbl)

        def on_press(event, p=video_path):
            if event.button() == Qt.MouseButton.LeftButton and os.path.isfile(p):
                self.videoSelected.emit(p, False)

        row.mousePressEvent = on_press
        return row

    def _remove_fav(self, video_path: str):
        if video_path in self._favorites:
            self._favorites.remove(video_path)
            self._fav_dirty = True
            self.favoriteRemoved.emit(video_path)
            self._populate()

    def _calc_target_geo(self, parent_geo: QRect) -> QRect:
        margin_top = 50
        margin_bottom = 96
        h = max(220, parent_geo.height() - margin_top - margin_bottom)
        x = parent_geo.x() + parent_geo.width() - self.SIDEBAR_WIDTH - 12
        y = parent_geo.y() + margin_top
        return QRect(x, y, self.SIDEBAR_WIDTH, h)

    def slide_open(self, mode: str, parent_geo: QRect):
        if mode == "history" and not self.history_enabled:
            mode = "favorites"
        if self.mode != mode:
            self.mode = mode
            self._style_tabs()
            self._populate()

        target = self._calc_target_geo(parent_geo)
        right_edge = target.x() + target.width()
        start = QRect(right_edge, target.y(), 0, target.height())
        self._anchor_geo = target

        self.anim.stop()
        if not self.is_open:
            self.setGeometry(start)
            self.show()
            self.raise_()
            self.anim.setStartValue(start)
            self.anim.setEndValue(target)
            self.anim.start()
            self.is_open = True
        else:
            self.setGeometry(target)
            self.raise_()

    def slide_close(self):
        if not self.is_open:
            return
        cur = self.geometry()
        right_edge = cur.x() + cur.width()
        end = QRect(right_edge, cur.y(), 0, cur.height())
        self.anim.stop()
        self.anim.setStartValue(cur)
        self.anim.setEndValue(end)
        self.is_open = False
        self.anim.start()

    def _on_anim_finished(self):
        if not self.is_open:
            self.hide()
            self.closed.emit()

    def reposition(self, parent_geo: QRect):
        if self.is_open and self.anim.state() != QPropertyAnimation.State.Running:
            target = self._calc_target_geo(parent_geo)
            self._anchor_geo = target
            self.setGeometry(target)
