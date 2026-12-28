import os
import json
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QKeySequence
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QTabWidget, QWidget,
    QCheckBox, QLabel, QPushButton, QComboBox, QSpinBox, QKeySequenceEdit,
    QColorDialog, QMessageBox, QListWidget, QListWidgetItem, QFileDialog,
    QInputDialog, QDialogButtonBox, QGroupBox, QSlider
)
from app.config import DEFAULT_SHORTCUTS
from app.theme import SCROLLBAR_CSS, get_windows_accent_color

class SettingsDialog(QDialog):
    def __init__(self, settings: dict, favorites: list = None, playlists: dict = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MeVideo Settings")
        self.setMinimumSize(560, 440)
        self.settings = json.loads(json.dumps(settings))
        self.favorites = list(favorites) if favorites is not None else []
        self.playlists = json.loads(json.dumps(playlists)) if playlists is not None else {}
        self.selected_color = self.settings.get("accent_color", "#6366f1")
        self.shortcut_edits = {}

        self.setStyleSheet("""
            QDialog { background-color: #18181f; color: #f0f0f5; }
            QTabWidget::pane { border: 1px solid #2e2e3a; border-radius: 6px; padding: 8px; }
            QTabBar::tab { background: #23232e; color: #c8c8d8; padding: 6px 14px; border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }
            QTabBar::tab:selected { background: #2f2f3d; color: #ffffff; }
            QLabel { color: #e2e2ee; }
            QSpinBox, QKeySequenceEdit {
                background-color: #252531; color: #ffffff; border: 1px solid #3a3a4a;
                border-radius: 5px; padding: 4px 8px;
            }
            QPushButton {
                background-color: #2c2c3a; color: #f0f0f5; border: none;
                border-radius: 6px; padding: 6px 12px;
            }
            QPushButton:hover { background-color: #3c3c4f; }
            QPushButton:disabled { color: #6e6e80; background-color: #22222b; }
            QCheckBox { color: #e2e2ee; spacing: 8px; }
            QListWidget {
                background-color: #20202b; color: #e8e8f2;
                border: 1px solid #353545; border-radius: 6px; padding: 4px;
            }
            QListWidget::item { padding: 5px 8px; border-radius: 4px; }
            QListWidget::item:selected { background-color: #6366f1; color: #ffffff; }
        """ + SCROLLBAR_CSS)

        layout = QVBoxLayout(self)
        tabs = QTabWidget()

        gen_tab = QWidget()
        gen_form = QFormLayout(gen_tab)
        gen_form.setSpacing(12)

        self.follow_win_cb = QCheckBox("Follow Windows accent color")
        self.follow_win_cb.setChecked(bool(self.settings.get("follow_windows_accent", False)))
        self.follow_win_cb.toggled.connect(self._on_follow_win_toggled)
        gen_form.addRow("System Theme:", self.follow_win_cb)

        self.match_video_cb = QCheckBox("Match current video color")
        self.match_video_cb.setChecked(bool(self.settings.get("match_video_accent", False)))
        self.match_video_cb.toggled.connect(self._on_match_video_toggled)
        gen_form.addRow("Adaptive Theme:", self.match_video_cb)

        color_row = QHBoxLayout()
        self.color_preview = QLabel("      ")
        self.color_preview.setFixedSize(36, 24)
        self.pick_btn = QPushButton("Choose Custom Color...")
        self.pick_btn.clicked.connect(self._pick_color)
        color_row.addWidget(self.color_preview)
        color_row.addWidget(self.pick_btn)
        color_row.addStretch(1)
        gen_form.addRow("Theme Accent Color:", color_row)

        self.color_anim_combo = QComboBox()
        self.color_anim_combo.addItem("Fade", "fade")
        self.color_anim_combo.addItem("Shift Right", "shift_right")
        self.color_anim_combo.addItem("None", "none")
        cur_anim = self.settings.get("color_anim_mode", "fade")
        anim_idx = self.color_anim_combo.findData(cur_anim)
        self.color_anim_combo.setCurrentIndex(anim_idx if anim_idx >= 0 else 0)
        gen_form.addRow("Color Change Animation:", self.color_anim_combo)
        self._sync_theme_controls()

        self.hide_resume_cb = QCheckBox("Always hide Resume button")
        self.hide_resume_cb.setChecked(bool(self.settings.get("hide_resume_button", False)))
        gen_form.addRow("Resume Button:", self.hide_resume_cb)

        self.track_history_cb = QCheckBox("Track watch history")
        self.track_history_cb.setChecked(bool(self.settings.get("track_watch_history", True)))
        gen_form.addRow("Watch History:", self.track_history_cb)

        self.clear_history_btn = QPushButton("Clear Current Watch History")
        self.clear_history_requested = False
        self.clear_history_btn.clicked.connect(self._request_clear_history)
        gen_form.addRow("", self.clear_history_btn)

        self.hide_side_arrows_cb = QCheckBox("Always hide side arrow buttons")
        self.hide_side_arrows_cb.setChecked(bool(self.settings.get("hide_side_arrows", False)))
        gen_form.addRow("Side Arrows:", self.hide_side_arrows_cb)

        self.transport_pos_combo = QComboBox()
        self.transport_pos_combo.addItem("Left side", "left")
        self.transport_pos_combo.addItem("Middle (centered)", "center")
        cur_pos = self.settings.get("transport_position", "left")
        idx = self.transport_pos_combo.findData(cur_pos)
        self.transport_pos_combo.setCurrentIndex(idx if idx >= 0 else 0)
        gen_form.addRow("Play / Prev / Next Position:", self.transport_pos_combo)

        self.seek_spin = QSpinBox()
        self.seek_spin.setRange(1, 120)
        self.seek_spin.setSuffix(" s")
        self.seek_spin.setValue(int(self.settings.get("seek_step_seconds", 5)))
        gen_form.addRow("Seek Step (Left/Right):", self.seek_spin)

        self.vol_spin = QSpinBox()
        self.vol_spin.setRange(1, 25)
        self.vol_spin.setSuffix(" %")
        self.vol_spin.setValue(int(self.settings.get("volume_step", 5)))
        gen_form.addRow("Volume Step (Up/Down/Wheel):", self.vol_spin)

        self.autohide_spin = QSpinBox()
        self.autohide_spin.setRange(500, 10000)
        self.autohide_spin.setSingleStep(100)
        self.autohide_spin.setSuffix(" ms")
        self.autohide_spin.setValue(int(self.settings.get("autohide_ms", 2600)))
        gen_form.addRow("Fullscreen Bar Auto-Hide:", self.autohide_spin)

        tabs.addTab(gen_tab, "General & Theme")

        sc_tab = QWidget()
        sc_form = QFormLayout(sc_tab)
        sc_form.setSpacing(8)
        labels = {
            "play_pause": "Play / Pause",
            "seek_forward": "Seek Forward",
            "seek_backward": "Seek Backward",
            "vol_up": "Volume Up",
            "vol_down": "Volume Down",
            "mute": "Mute",
            "fullscreen": "Toggle Fullscreen",
            "next_video": "Next Video",
            "prev_video": "Previous Video",
            "screenshot": "Take Screenshot",
            "sub_delay_minus": "Subtitle Delay -0.5s",
            "sub_delay_plus": "Subtitle Delay +0.5s",
            "frame_step_forward": "Next Frame",
            "frame_step_back": "Previous Frame",
            "toggle_favorite": "Toggle Favorite",
            "open_file": "Open Video File",
        }
        current_sc = self.settings.get("shortcuts", {})
        for key, label in labels.items():
            edit = QKeySequenceEdit(QKeySequence(current_sc.get(key, DEFAULT_SHORTCUTS[key])))
            self.shortcut_edits[key] = edit
            sc_form.addRow(label + ":", edit)

        reset_sc_btn = QPushButton("Reset Shortcuts to Default")
        reset_sc_btn.clicked.connect(self._reset_shortcuts)
        sc_form.addRow("", reset_sc_btn)

        tabs.addTab(sc_tab, "Shortcuts")

        # ---- Favorites Management Tab ----
        fav_tab = QWidget()
        fav_layout = QVBoxLayout(fav_tab)
        fav_layout.setSpacing(8)
        self.fav_list_widget = QListWidget()
        fav_layout.addWidget(self.fav_list_widget, 1)

        fav_btns = QHBoxLayout()
        add_fav_btn = QPushButton("Add Video(s)...")
        add_fav_btn.clicked.connect(self._add_favorites)
        rm_fav_btn = QPushButton("Remove Selected")
        rm_fav_btn.clicked.connect(self._remove_selected_favorites)
        clr_fav_btn = QPushButton("Clear All")
        clr_fav_btn.clicked.connect(self._clear_favorites)
        fav_btns.addWidget(add_fav_btn)
        fav_btns.addWidget(rm_fav_btn)
        fav_btns.addStretch(1)
        fav_btns.addWidget(clr_fav_btn)
        fav_layout.addLayout(fav_btns)
        self._refresh_fav_list_widget()
        tabs.addTab(fav_tab, "Favorites")

        # ---- Playlists Management Tab ----
        pl_tab = QWidget()
        pl_outer = QHBoxLayout(pl_tab)
        pl_outer.setSpacing(10)

        pl_left = QVBoxLayout()
        pl_left.addWidget(QLabel("Playlists:"))
        self.pl_names_list = QListWidget()
        self.pl_names_list.currentItemChanged.connect(self._on_playlist_selected)
        pl_left.addWidget(self.pl_names_list, 1)

        pl_lbtns = QHBoxLayout()
        new_pl_btn = QPushButton("New")
        new_pl_btn.clicked.connect(self._new_playlist)
        ren_pl_btn = QPushButton("Rename")
        ren_pl_btn.clicked.connect(self._rename_playlist)
        del_pl_btn = QPushButton("Delete")
        del_pl_btn.clicked.connect(self._delete_playlist)
        pl_lbtns.addWidget(new_pl_btn)
        pl_lbtns.addWidget(ren_pl_btn)
        pl_lbtns.addWidget(del_pl_btn)
        pl_left.addLayout(pl_lbtns)
        pl_outer.addLayout(pl_left, 1)

        pl_right = QVBoxLayout()
        pl_right.addWidget(QLabel("Videos in Selected Playlist:"))
        self.pl_videos_list = QListWidget()
        pl_right.addWidget(self.pl_videos_list, 1)

        pl_rbtns = QHBoxLayout()
        add_pl_vid_btn = QPushButton("Add Video(s)...")
        add_pl_vid_btn.clicked.connect(self._add_videos_to_playlist)
        rm_pl_vid_btn = QPushButton("Remove Selected")
        rm_pl_vid_btn.clicked.connect(self._remove_selected_playlist_videos)
        pl_rbtns.addWidget(add_pl_vid_btn)
        pl_rbtns.addWidget(rm_pl_vid_btn)
        pl_right.addLayout(pl_rbtns)
        pl_outer.addLayout(pl_right, 2)

        self._refresh_pl_names_widget()
        tabs.addTab(pl_tab, "Playlists")

        layout.addWidget(tabs)

        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)

    def _sync_theme_controls(self):
        follow_win = self.follow_win_cb.isChecked()
        match_vid = self.match_video_cb.isChecked()
        self.pick_btn.setEnabled(not follow_win and not match_vid)
        if match_vid:
            display_color = getattr(self.parent(), "_video_accent_color", None) or self.selected_color
        elif follow_win:
            display_color = get_windows_accent_color()
        else:
            display_color = self.selected_color
        self.color_preview.setStyleSheet(
            f"background-color: {display_color}; border: 1px solid #ffffff; border-radius: 4px;"
        )

    def _on_follow_win_toggled(self, checked: bool):
        if checked and self.match_video_cb.isChecked():
            self.match_video_cb.blockSignals(True)
            self.match_video_cb.setChecked(False)
            self.match_video_cb.blockSignals(False)
        self._sync_theme_controls()

    def _on_match_video_toggled(self, checked: bool):
        if checked and self.follow_win_cb.isChecked():
            self.follow_win_cb.blockSignals(True)
            self.follow_win_cb.setChecked(False)
            self.follow_win_cb.blockSignals(False)
        self._sync_theme_controls()

    def _pick_color(self):
        c = QColorDialog.getColor(QColor(self.selected_color), self, "Select Accent Color")
        if c.isValid():
            self.selected_color = c.name()
            self._sync_theme_controls()

    def _reset_shortcuts(self):
        for key, edit in self.shortcut_edits.items():
            edit.setKeySequence(QKeySequence(DEFAULT_SHORTCUTS[key]))

    def _request_clear_history(self):
        reply = QMessageBox.question(
            self,
            "Clear Watch History",
            "Clear all saved watch history entries?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.clear_history_requested = True
            self.clear_history_btn.setText("Watch History Will Be Cleared on Save")
            self.clear_history_btn.setEnabled(False)

    def get_settings(self) -> dict:
        self.settings["follow_windows_accent"] = self.follow_win_cb.isChecked()
        self.settings["match_video_accent"] = self.match_video_cb.isChecked()
        self.settings["color_anim_mode"] = self.color_anim_combo.currentData() or "fade"
        self.settings["accent_color"] = self.selected_color
        self.settings["hide_resume_button"] = self.hide_resume_cb.isChecked()
        self.settings["track_watch_history"] = self.track_history_cb.isChecked()
        self.settings["hide_side_arrows"] = self.hide_side_arrows_cb.isChecked()
        self.settings["transport_position"] = self.transport_pos_combo.currentData() or "left"
        self.settings["seek_step_seconds"] = self.seek_spin.value()
        self.settings["volume_step"] = self.vol_spin.value()
        self.settings["autohide_ms"] = self.autohide_spin.value()
        sc = {}
        for key, edit in self.shortcut_edits.items():
            seq = edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
            sc[key] = seq if seq else DEFAULT_SHORTCUTS[key]
        self.settings["shortcuts"] = sc
        return self.settings

    def get_favorites(self) -> list:
        return list(self.favorites)

    def get_playlists(self) -> dict:
        return self.playlists

    def _refresh_fav_list_widget(self):
        self.fav_list_widget.clear()
        for p in self.favorites:
            label = os.path.basename(p)
            if not os.path.isfile(p):
                label += " (missing)"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, p)
            item.setToolTip(p)
            self.fav_list_widget.addItem(item)

    def _add_favorites(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Add Favorite Videos", "",
            "Video Files (*.mp4 *.mkv *.avi *.mov *.webm *.wmv *.flv *.m4v *.mpg *.mpeg *.ts *.m2ts *.3gp *.ogv);;All Files (*)"
        )
        for f in files:
            rp = str(Path(f).resolve())
            if rp not in self.favorites:
                self.favorites.append(rp)
        self._refresh_fav_list_widget()

    def _remove_selected_favorites(self):
        for item in self.fav_list_widget.selectedItems():
            p = item.data(Qt.ItemDataRole.UserRole)
            if p in self.favorites:
                self.favorites.remove(p)
        self._refresh_fav_list_widget()

    def _clear_favorites(self):
        self.favorites.clear()
        self._refresh_fav_list_widget()

    def _current_pl_name(self):
        item = self.pl_names_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _refresh_pl_names_widget(self, select_name: str = None):
        self.pl_names_list.clear()
        target_row = 0 if self.playlists else -1
        for i, name in enumerate(sorted(self.playlists.keys(), key=str.lower)):
            item = QListWidgetItem(f"{name} ({len(self.playlists[name])})")
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.pl_names_list.addItem(item)
            if select_name and name == select_name:
                target_row = i
        if target_row >= 0:
            self.pl_names_list.setCurrentRow(target_row)
        else:
            self.pl_videos_list.clear()

    def _on_playlist_selected(self, current, previous):
        self.pl_videos_list.clear()
        if not current:
            return
        name = current.data(Qt.ItemDataRole.UserRole)
        for p in self.playlists.get(name, []):
            label = os.path.basename(p)
            if not os.path.isfile(p):
                label += " (missing)"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, p)
            item.setToolTip(p)
            self.pl_videos_list.addItem(item)

    def _new_playlist(self):
        name, ok = QInputDialog.getText(self, "New Playlist", "Playlist name:")
        if ok and name.strip():
            name = name.strip()
            self.playlists.setdefault(name, [])
            self._refresh_pl_names_widget(select_name=name)

    def _rename_playlist(self):
        old_name = self._current_pl_name()
        if not old_name:
            return
        new_name, ok = QInputDialog.getText(self, "Rename Playlist", "New name:", text=old_name)
        if ok and new_name.strip() and new_name.strip() != old_name:
            new_name = new_name.strip()
            if new_name in self.playlists:
                QMessageBox.warning(self, "Rename Playlist", "A playlist with that name already exists.")
                return
            self.playlists[new_name] = self.playlists.pop(old_name)
            self._refresh_pl_names_widget(select_name=new_name)

    def _delete_playlist(self):
        name = self._current_pl_name()
        if not name:
            return
        self.playlists.pop(name, None)
        self._refresh_pl_names_widget()

    def _add_videos_to_playlist(self):
        name = self._current_pl_name()
        if not name:
            return
        files, _ = QFileDialog.getOpenFileNames(
            self, f"Add Videos to {name}", "",
            "Video Files (*.mp4 *.mkv *.avi *.mov *.webm *.wmv *.flv *.m4v *.mpg *.mpeg *.ts *.m2ts *.3gp *.ogv);;All Files (*)"
        )
        vids = self.playlists.setdefault(name, [])
        for f in files:
            rp = str(Path(f).resolve())
            if rp not in vids:
                vids.append(rp)
        self._refresh_pl_names_widget(select_name=name)

    def _remove_selected_playlist_videos(self):
        name = self._current_pl_name()
        if not name:
            return
        vids = self.playlists.get(name, [])
        for item in self.pl_videos_list.selectedItems():
            p = item.data(Qt.ItemDataRole.UserRole)
            if p in vids:
                vids.remove(p)
        self._refresh_pl_names_widget(select_name=name)

class AudioMixerDialog(QDialog):
    def __init__(self, mpv_instance, parent=None, state: dict = None):
        super().__init__(parent)
        self.mpv = mpv_instance
        self.state = state if state is not None else {}
        self.setWindowTitle("Audio Mixer")
        self.setMinimumSize(420, 360)
        self.setStyleSheet("""
            QDialog { background-color: #18181f; color: #f0f0f5; }
            QLabel { color: #e2e2ee; font-size: 12px; }
            QGroupBox {
                border: 1px solid #2e2e3c;
                border-radius: 8px;
                margin-top: 10px;
                padding-top: 12px;
                color: #d6d6e6;
                font-weight: 600;
            }
            QPushButton {
                background-color: #2c2c3a;
                color: #f0f0f5;
                border: none;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
            }
            QPushButton:hover { background-color: #3c3c4f; }
            QSlider::groove:horizontal {
                height: 5px;
                background: rgba(255,255,255,55);
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #6366f1;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                width: 12px;
                height: 12px;
                margin: -4px 0;
                border-radius: 6px;
                background: #ffffff;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.mode_info = QLabel()
        self.mode_info.setWordWrap(True)
        layout.addWidget(self.mode_info)

        # 1. Multi-track selector
        track_box = QGroupBox("Audio Tracks")
        t_lay = QVBoxLayout(track_box)
        self.track_combo = QComboBox()
        self.track_combo.currentIndexChanged.connect(self._on_track_changed)
        t_lay.addWidget(self.track_combo)
        layout.addWidget(track_box)

        # 2. Voice / Center vs Music / Sides balance
        bal_box = QGroupBox("Voice / Dialogue vs. Music / Sides (Approx.)")
        b_lay = QVBoxLayout(bal_box)

        row_v = QHBoxLayout()
        row_v.addWidget(QLabel("Voice / Center:"))
        self.voice_slider = QSlider(Qt.Orientation.Horizontal)
        self.voice_slider.setRange(0, 200)
        self.voice_slider.setValue(100)
        self.voice_lbl = QLabel("100%")
        self.voice_lbl.setFixedWidth(44)
        self.voice_slider.valueChanged.connect(lambda v: (self.voice_lbl.setText(f"{v}%"), self._apply_filters()))
        row_v.addWidget(self.voice_slider, 1)
        row_v.addWidget(self.voice_lbl)
        b_lay.addLayout(row_v)

        row_m = QHBoxLayout()
        row_m.addWidget(QLabel("Music / Sides:"))
        self.music_slider = QSlider(Qt.Orientation.Horizontal)
        self.music_slider.setRange(0, 200)
        self.music_slider.setValue(100)
        self.music_lbl = QLabel("100%")
        self.music_lbl.setFixedWidth(44)
        self.music_slider.valueChanged.connect(lambda v: (self.music_lbl.setText(f"{v}%"), self._apply_filters()))
        row_m.addWidget(self.music_slider, 1)
        row_m.addWidget(self.music_lbl)
        b_lay.addLayout(row_m)

        layout.addWidget(bal_box)

        # 3. Quick presets
        preset_box = QGroupBox("Presets")
        p_lay = QHBoxLayout(preset_box)
        self.preset_mode = "default"
        for label, mode in [
            ("Default", "default"),
            ("Voice Focus", "voice"),
            ("Karaoke / Cut Voice", "karaoke"),
            ("Night Mode", "night"),
        ]:
            btn = QPushButton(label)
            btn.clicked.connect(lambda checked, m=mode: self._apply_preset(m))
            p_lay.addWidget(btn)
        layout.addWidget(preset_box)

        # Bottom buttons
        bot = QHBoxLayout()
        reset_btn = QPushButton("Reset Audio")
        reset_btn.clicked.connect(self.reset_audio)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        bot.addWidget(reset_btn)
        bot.addStretch(1)
        bot.addWidget(close_btn)
        layout.addLayout(bot)

        self._populate_tracks()
        self._restore_state()

    def _restore_state(self):
        """Show the settings already applied to this video, without re-applying them."""
        self.preset_mode = self.state.get("preset", "default")
        for key, slider, label in (
            ("voice", self.voice_slider, self.voice_lbl),
            ("music", self.music_slider, self.music_lbl),
        ):
            value = self.state.get(key, 100)
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)
            label.setText(f"{value}%")

    def _remember_state(self):
        self.state.update(
            preset=self.preset_mode,
            voice=self.voice_slider.value(),
            music=self.music_slider.value(),
        )

    def _populate_tracks(self):
        self.track_combo.blockSignals(True)
        self.track_combo.clear()
        audio_tracks = []
        try:
            for t in (self.mpv.track_list or []):
                if t.get("type") == "audio":
                    audio_tracks.append(t)
        except Exception:
            audio_tracks = []

        if not audio_tracks:
            self.track_combo.addItem("No audio tracks detected", None)
            self.track_combo.setEnabled(False)
            self.mode_info.setText("Mode: Single/Unknown layout — DSP presets & balance controls available.")
        else:
            self.track_combo.setEnabled(True)
            for t in audio_tracks:
                tid = t.get("id")
                title = t.get("title") or t.get("lang") or f"Audio {tid}"
                ch = t.get("demux-channel-count") or t.get("channel-count")
                suffix = f" ({ch}ch)" if ch else ""
                active = " [active]" if t.get("selected") else ""
                self.track_combo.addItem(f"{title}{suffix}{active}", tid)
                if t.get("selected"):
                    self.track_combo.setCurrentIndex(self.track_combo.count() - 1)
            if len(audio_tracks) > 1:
                self.mode_info.setText(
                    f"Mode: Multi-track ({len(audio_tracks)} tracks) — switch tracks above, or use DSP balance for single-mix tuning."
                )
            else:
                self.mode_info.setText(
                    "Mode: Single audio track — uses best-effort DSP filters (EQ/pan/dynaudnorm) when adjusted."
                )
        self.track_combo.blockSignals(False)

    def _on_track_changed(self, idx: int):
        tid = self.track_combo.itemData(idx)
        if tid is not None and self.mpv:
            try:
                self.mpv.aid = tid
            except Exception:
                pass

    def _apply_preset(self, mode: str):
        self.preset_mode = mode
        if mode == "default":
            self.voice_slider.setValue(100)
            self.music_slider.setValue(100)
            self.reset_audio()
            return
        elif mode == "voice":
            self.voice_slider.setValue(140)
            self.music_slider.setValue(55)
        elif mode == "karaoke":
            self.voice_slider.setValue(0)
            self.music_slider.setValue(120)
        elif mode == "night":
            self.voice_slider.setValue(115)
            self.music_slider.setValue(85)
        self._apply_filters()

    def _set_af(self, af_str: str):
        if not self.mpv:
            return
        try:
            self.mpv.af = af_str
        except Exception:
            try:
                self.mpv.command("af", "set", af_str)
            except Exception:
                pass

    def _apply_filters(self):
        if not self.mpv:
            return
        v = self.voice_slider.value() / 100.0
        m = self.music_slider.value() / 100.0
        filters = []

        # Inspect active audio track channel count when available
        ch_count = 2
        try:
            for t in (self.mpv.track_list or []):
                if t.get("type") == "audio" and t.get("selected"):
                    ch_count = int(t.get("demux-channel-count") or t.get("channel-count") or 2)
                    break
        except Exception:
            ch_count = 2

        if self.preset_mode == "karaoke":
            filters.append("lavfi=[pan=stereo|c0=c0-c1|c1=c1-c0]")
        elif ch_count >= 6 and (abs(v - 1.0) > 0.02 or abs(m - 1.0) > 0.02):
            fc_g = max(0.0, min(2.5, v))
            side_g = max(0.0, min(2.5, m))
            filters.append(
                f"lavfi=[pan=stereo|c0={side_g:.2f}*FL+{fc_g:.2f}*FC+{side_g:.2f}*BL|c1={side_g:.2f}*FR+{fc_g:.2f}*FC+{side_g:.2f}*BR]"
            )
        elif abs(v - 1.0) > 0.02 or abs(m - 1.0) > 0.02:
            # Use valid FFmpeg pan channel names (FL/FR) and avoid clipping to silence
            # when both sliders are near normal or only music is adjusted.
            mid_g = max(0.0, min(2.0, v))
            side_g = max(0.0, min(2.0, m))
            # Blend between original stereo (1.0) and mid/side adjusted stereo
            # so lowering music/sides stays audible and never silently mutes next tracks.
            c0_expr = f"{0.5*(mid_g+side_g):.2f}*FL+{0.5*(mid_g-side_g):.2f}*FR"
            c1_expr = f"{0.5*(mid_g-side_g):.2f}*FL+{0.5*(mid_g+side_g):.2f}*FR"
            filters.append(f"lavfi=[pan=stereo|c0={c0_expr}|c1={c1_expr}]")
            if v > m + 0.15:
                filters.append("lavfi=[highpass=f=180,equalizer=f=2400:width_type=q:w=1.2:g=3]")
            elif m > v + 0.25:
                filters.append("lavfi=[lowpass=f=3200,equalizer=f=120:width_type=q:w=1.0:g=2]")

        if self.preset_mode == "night":
            filters.append("lavfi=[dynaudnorm]")

        af_str = ",".join(filters) if filters else ""
        self._set_af(af_str)
        self._remember_state()

    def reset_audio(self):
        self.preset_mode = "default"
        self.voice_slider.blockSignals(True)
        self.music_slider.blockSignals(True)
        self.voice_slider.setValue(100)
        self.music_slider.setValue(100)
        self.voice_lbl.setText("100%")
        self.music_lbl.setText("100%")
        self.voice_slider.blockSignals(False)
        self.music_slider.blockSignals(False)
        try:
            self.mpv.af = ""
        except Exception:
            pass
        self._remember_state()
