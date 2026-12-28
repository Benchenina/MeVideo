# MeVideo

A sleek, frameless, **portable** media player built with **Python**, **PyQt6**, and **libmpv**.


## Requirements & Runtime Dependency
- Python 3.x with packages from `requirements.txt`
- **`libmpv-2.dll` (required, not committed to Git):** This file is excluded via `.gitignore` because the build in this workspace is ~119 MB (above GitHub's 100 MB file limit). Place a compatible `libmpv-2.dll` in the repository root before running `main.py` or building with PyInstaller.


## Folder Structure
```text
MeVideo/
├── main.py              # Entry point, DPI/AppUserModelID, icon loading
├── requirements.txt
├── README.md
├── MeVideo.ico
├── libmpv-2.dll
└── app/
    ├── __init__.py
    ├── config.py        # Portable paths, extensions, defaults, mpv bootstrap
    ├── theme.py         # SVG icons, accent helpers, gradients, scrollbar CSS
    ├── media.py         # Thumbnail cache & ffmpeg generator
    ├── widgets.py       # SeekSlider, OverlayBarFrame, RoundedContainer, ScreenshotBlinkOverlay
    ├── overlays.py      # SideNavArrow, VolumeOSD, FavoriteOSD
    ├── sidebar.py       # QueueListModel, QueueItemDelegate, AnimatedSideBar
    ├── dialogs.py       # SettingsDialog, AudioMixerDialog
    └── player.py        # MeVideo main window & playback/shortcut controller
```

## Build Instructions (PyInstaller --onedir)
```powershell
python -m PyInstaller --noconfirm --clean --onedir --windowed --name MeVideo --icon="MeVideo.ico" --add-data "MeVideo.ico;." --paths . main.py
copy MeVideo.ico dist\MeVideo\
copy libmpv-2.dll dist\MeVideo\
```
