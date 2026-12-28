import os
import hashlib
import subprocess
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap
from app.config import THUMB_DIR
from app.theme import make_pixmap

_THUMB_MEM_CACHE = {}

def get_thumbnail_path(video_path: str) -> Path:
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.md5(video_path.encode("utf-8")).hexdigest()
    return THUMB_DIR / f"{digest}.jpg"

def generate_thumbnail(video_path: str) -> QPixmap:
    if video_path in _THUMB_MEM_CACHE:
        return _THUMB_MEM_CACHE[video_path]
    thumb_path = get_thumbnail_path(video_path)
    if thumb_path.exists() and thumb_path.stat().st_size > 0:
        pm = QPixmap(str(thumb_path))
        if not pm.isNull():
            _THUMB_MEM_CACHE[video_path] = pm
            return pm

    if os.path.isfile(video_path):
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            subprocess.run(
                [
                    "ffmpeg", "-y", "-ss", "00:00:03", "-i", video_path,
                    "-frames:v", "1", "-q:v", "4", "-vf", "scale=240:-1",
                    str(thumb_path)
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=6,
                creationflags=creationflags
            )
            if thumb_path.exists() and thumb_path.stat().st_size > 0:
                pm = QPixmap(str(thumb_path))
                if not pm.isNull():
                    _THUMB_MEM_CACHE[video_path] = pm
                    return pm
        except Exception:
            pass

    placeholder = QPixmap(112, 63)
    placeholder.fill(QColor("#23232e"))
    painter = QPainter(placeholder)
    icon_pm = make_pixmap("video_thumb", "#6b6b80", 28)
    painter.drawPixmap(
        (placeholder.width() - icon_pm.width()) // 2,
        (placeholder.height() - icon_pm.height()) // 2,
        icon_pm
    )
    painter.end()
    _THUMB_MEM_CACHE[video_path] = placeholder
    return placeholder
