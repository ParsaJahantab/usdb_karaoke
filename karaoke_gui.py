#!/usr/bin/env python3
"""
Karaoke Studio: the desktop app for karaoke_downloader.py.

    python karaoke_gui.py

Download  - queue songs ("Artist - Title"), search USDB, import playlists, drag-reorder, live progress.
Library   - cover-art grid and compact list views; details, lyrics, timing, video choice, repair.
Settings  - browser for USDB, library folder, quality, appearance, diagnostics and debug tools.
"""

from __future__ import annotations

import argparse
import hashlib
import html as htmllib
import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
import weakref
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (QByteArray, QEasingCurve, QObject, QPoint, QProcess, QPropertyAnimation, QRect,
                            QRectF, QRunnable, QSettings, QSize, Qt, QThread, QThreadPool, QTimer, QUrl,
                            Property, QtMsgType, Signal, Slot, qInstallMessageHandler)
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QIcon,
                           QKeySequence, QPainter, QPainterPath, QPalette, QPen, QPixmap, QShortcut)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QFileDialog, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QLayout, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
                               QSystemTrayIcon, QTableWidget, QTableWidgetItem, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
except ImportError:  # some minimal Qt installs have no multimedia
    QAudioOutput = QMediaPlayer = None

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
import karaoke_downloader as core  # noqa: E402

THUMB_DIR = core.cache_root() / "thumbs"
USDB_DETAIL = "https://usdb.animux.de/index.php?link=detail&id={}"
MONO_FONTS = '"JetBrains Mono", "Cascadia Mono", "SF Mono", "Consolas", "Menlo", "DejaVu Sans Mono", monospace'

# --------------------------------------------------------------------------- #
# Theme ("Warm Audio Studio" — matte charcoal dark & warm paper light)
# --------------------------------------------------------------------------- #
DARK = {
    "BG": "#141413",
    "SIDEBAR": "#1a1a18",
    "SURFACE": "#1f1f1c",
    "SURFACE2": "#272723",
    "HOVER": "#30302b",
    "ROW_HOVER": "#252521",
    "BORDER": "#31312c",
    "BORDER_STRONG": "#46453e",
    "TEXT": "#ebe8e1",
    "STRONG": "#faf8f4",
    "MUTED": "#969187",
    "DETAIL": "#b4afa5",
    "DISABLED_BG": "#242420",
    "DISABLED_FG": "#66625a",
    "SCROLL": "#3d3c36",
    "LOG_BG": "#10100f",
    "LOG_FG": "#c8c3b9",
    "A1": "#d9532f",
    "A1_HOVER": "#e36442",
    "A1_PRESSED": "#bd4423",
    "A1_SOFT": "rgba(217,83,47,0.16)",
    "A1_BORDER": "rgba(217,83,47,0.45)",
    "DANGER_SOFT": "rgba(235,87,87,0.14)",
    "DANGER_BORDER": "rgba(235,87,87,0.48)",
    "OK": "#4aba74",
    "WARN": "#e0a33a",
    "FAIL": "#eb5757",
    "INFO": "#5aa2db",
    "CHECK": "#c49a6c",
    "SWITCH_OFF": "#2e2e29",
    "SWITCH_KNOB": "#f5f3ee",
    "BADGE_HALO": "#141413",
}

LIGHT = {
    "BG": "#f5f3ee",
    "SIDEBAR": "#ece8df",
    "SURFACE": "#ffffff",
    "SURFACE2": "#ece8e0",
    "HOVER": "#e2ddd3",
    "ROW_HOVER": "#f7f5f0",
    "BORDER": "#dbd5c9",
    "BORDER_STRONG": "#c0b8a8",
    "TEXT": "#1c1b18",
    "STRONG": "#11100e",
    "MUTED": "#69645b",
    "DETAIL": "#4d4942",
    "DISABLED_BG": "#e6e2d9",
    "DISABLED_FG": "#8b857a",
    "SCROLL": "#c5beb1",
    "LOG_BG": "#faf8f4",
    "LOG_FG": "#38352f",
    "A1": "#c2411f",
    "A1_HOVER": "#d14d2a",
    "A1_PRESSED": "#a33417",
    "A1_SOFT": "rgba(194,65,31,0.11)",
    "A1_BORDER": "rgba(194,65,31,0.42)",
    "DANGER_SOFT": "rgba(197,48,48,0.10)",
    "DANGER_BORDER": "rgba(197,48,48,0.42)",
    "OK": "#19733c",
    "WARN": "#a66308",
    "FAIL": "#c53030",
    "INFO": "#1d6b9e",
    "CHECK": "#8c6239",
    "SWITCH_OFF": "#d6d0c4",
    "SWITCH_KNOB": "#ffffff",
    "BADGE_HALO": "#ffffff",
}

C: dict[str, str] = dict(DARK)
QSS: str = ""

QSS_TEMPLATE = """
* {
    font-family: "Segoe UI", "SF Pro Text", "Ubuntu", "Cantarell", "Helvetica Neue", sans-serif;
    color: @TEXT;
}
QMainWindow, #root, QWidget#page, QDialog, QMessageBox, QInputDialog { background: @BG; }

/* Sidebar */
#sidebar { background: @SIDEBAR; border-right: 1px solid @BORDER; }
#navButton {
    text-align: left; padding: 9px 12px 9px 13px; border: none; border-left: 3px solid transparent;
    border-radius: 6px; color: @MUTED; font-size: 13px; font-weight: 500; background: transparent;
}
#navButton:hover { background: @HOVER; color: @TEXT; }
#navButton:checked {
    color: @STRONG; font-weight: 600; background: @A1_SOFT; border-left: 3px solid @A1;
}
#navBadge {
    background: @SURFACE2; color: @MUTED; border: 1px solid @BORDER; border-radius: 9px;
    padding: 1px 7px; font-size: 11px; font-weight: 600;
    font-family: @MONO;
}
#sideFooter { border-top: 1px solid @BORDER; padding-top: 10px; }
#statusBtn {
    text-align: left; background: @SURFACE; border: 1px solid @BORDER; border-radius: 7px;
    padding: 8px 10px; color: @TEXT; font-size: 12px; font-weight: 500;
}
#statusBtn:hover { border-color: @BORDER_STRONG; background: @HOVER; }
#themeSeg { background: @SURFACE2; border: 1px solid @BORDER; border-radius: 7px; padding: 2px; }
#segBtn {
    background: transparent; border: none; border-radius: 5px; padding: 5px 8px;
    color: @MUTED; font-size: 11px; font-weight: 600;
}
#segBtn:hover { color: @TEXT; }
#segBtn:checked { background: @SURFACE; color: @STRONG; border: 1px solid @BORDER; }

/* Typography */
#h1 { font-size: 22px; font-weight: 700; color: @STRONG; }
#h2 { font-size: 17px; font-weight: 700; color: @STRONG; }
#subtitle { color: @MUTED; font-size: 13px; }
#sectionTitle { font-size: 14px; font-weight: 600; color: @STRONG; }
#sectionHeader { font-size: 11px; font-weight: 700; color: @MUTED; letter-spacing: 0.8px; }
#hint { color: @MUTED; font-size: 12px; }
#statLabel { color: @MUTED; font-size: 12px; font-family: @MONO; }
#mono { font-family: @MONO; font-size: 12px; color: @DETAIL; }
#errorHint { color: @FAIL; font-size: 12px; font-weight: 600; }
#warnHint { color: @WARN; font-size: 12px; font-weight: 600; }
#okHint { color: @OK; font-size: 12px; font-weight: 600; }
#divider { background: @BORDER; max-height: 1px; min-height: 1px; }

/* Surfaces */
#card, #panel { background: @SURFACE; border: 1px solid @BORDER; border-radius: 8px; }
#dock { background: @SURFACE; border-top: 1px solid @BORDER; }
#queueBox { background: @SURFACE; border: 1px solid @BORDER; border-radius: 8px; }

/* Inputs */
QLineEdit, QSpinBox {
    background: @SURFACE2; border: 1px solid @BORDER; border-radius: 6px; padding: 7px 11px;
    font-size: 13px; color: @TEXT; selection-background-color: @A1; selection-color: #ffffff;
}
QLineEdit:focus, QSpinBox:focus { border: 1px solid @A1; background: @SURFACE; }
QLineEdit:disabled, QSpinBox:disabled { background: @DISABLED_BG; color: @DISABLED_FG; }
QSpinBox { font-family: @MONO; }
QSpinBox::up-button, QSpinBox::down-button { width: 0; border: none; }

/* Buttons (including default styling for QMessageBox / QInputDialog) */
QPushButton, QToolButton {
    background: @SURFACE2; border: 1px solid @BORDER; border-radius: 6px; padding: 7px 13px;
    font-size: 13px; font-weight: 500; color: @TEXT;
}
QPushButton:hover, QToolButton:hover { border-color: @BORDER_STRONG; background: @HOVER; }
QPushButton:pressed, QToolButton:pressed { background: @SURFACE; }
QPushButton:disabled, QToolButton:disabled {
    background: @DISABLED_BG; border-color: @BORDER; color: @DISABLED_FG;
}
QPushButton:focus, QToolButton:focus { border-color: @A1; }

#primary {
    border: 1px solid @A1; border-radius: 6px; padding: 8px 16px; font-weight: 600; font-size: 13px;
    color: #ffffff; background: @A1;
}
#primary:hover { background: @A1_HOVER; border-color: @A1_HOVER; }
#primary:pressed { background: @A1_PRESSED; border-color: @A1_PRESSED; }
#primary:disabled { background: @DISABLED_BG; border-color: @BORDER; color: @DISABLED_FG; }
#primary:focus { border-color: @STRONG; }

#startBtn {
    border: 1px solid @A1; border-radius: 7px; padding: 9px 24px; font-weight: 600; font-size: 14px;
    color: #ffffff; background: @A1;
}
#startBtn:hover { background: @A1_HOVER; border-color: @A1_HOVER; }
#startBtn:pressed { background: @A1_PRESSED; border-color: @A1_PRESSED; }
#startBtn:disabled { background: @DISABLED_BG; border-color: @BORDER; color: @DISABLED_FG; }

#secondary {
    background: @SURFACE2; border: 1px solid @BORDER; border-radius: 6px; padding: 6px 12px;
    font-weight: 500; color: @TEXT;
}
#secondary:hover { border-color: @BORDER_STRONG; background: @HOVER; }
#secondary:disabled { background: @DISABLED_BG; color: @DISABLED_FG; }
#secondary::menu-indicator, #iconButton::menu-indicator { width: 0; }

#danger {
    background: transparent; border: 1px solid @DANGER_BORDER; color: @FAIL; border-radius: 6px;
    padding: 7px 14px; font-weight: 600; font-size: 13px;
}
#danger:hover { background: @DANGER_SOFT; }
#danger:disabled { border-color: @BORDER; color: @DISABLED_FG; background: transparent; }

#chip {
    background: transparent; border: 1px solid @BORDER; border-radius: 6px; padding: 5px 11px;
    color: @MUTED; font-size: 12px; font-weight: 500;
}
#chip:hover { color: @TEXT; border-color: @BORDER_STRONG; background: @SURFACE2; }
#chip:checked { background: @A1_SOFT; border-color: @A1_BORDER; color: @STRONG; font-weight: 600; }

#iconButton {
    background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 5px;
}
#iconButton:hover { background: @HOVER; border-color: @BORDER; }
#iconButton:focus { border-color: @A1; }

#linkButton {
    background: transparent; border: none; color: @MUTED; font-size: 12px; font-weight: 500; padding: 4px 6px;
}
#linkButton:hover { color: @TEXT; background: @HOVER; border-radius: 5px; }

/* Lists & Queue */
QListWidget#queue, QListWidget#plain { background: transparent; border: none; outline: none; }
QListWidget#queue::item {
    background: transparent; border: none; border-bottom: 1px solid @BORDER; margin: 0; padding: 0;
}
QListWidget#queue::item:selected { background: @A1_SOFT; }
QListWidget#queue::item:hover { background: @ROW_HOVER; }
QListWidget#plain::item { background: transparent; border: none; margin: 0; padding: 2px 0; }
QListWidget#plain::item:selected { background: @A1_SOFT; border-radius: 8px; }

#songRow { background: transparent; border: none; }
#videoRow { background: @SURFACE; border: 1px solid @BORDER; border-radius: 8px; }
#videoRow:hover { border-color: @BORDER_STRONG; }
#songTitle { font-size: 13px; font-weight: 600; color: @STRONG; }
#songArtist { color: @MUTED; font-size: 12px; }
#songDetail { color: @DETAIL; font-size: 12px; }
#songMeta { color: @MUTED; font-size: 11px; font-family: @MONO; }

/* Progress bars */
QProgressBar {
    background: @SURFACE2; border: none; border-radius: 2px; max-height: 4px; min-height: 4px;
    color: transparent;
}
QProgressBar::chunk { border-radius: 2px; background: @A1; }
#overallBar { min-height: 5px; max-height: 5px; border-radius: 2px; }
#overallBar::chunk { border-radius: 2px; }

/* Text views */
QPlainTextEdit#log {
    background: @LOG_BG; border: 1px solid @BORDER; border-radius: 7px; padding: 8px 10px;
    font-family: @MONO; font-size: 12px; color: @LOG_FG;
}
QPlainTextEdit#lyrics {
    background: @SURFACE; border: 1px solid @BORDER; border-radius: 7px; padding: 12px 14px;
    font-size: 13px; color: @TEXT;
}

/* Scrollbars */
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px 1px; }
QScrollBar::handle:vertical { background: @SCROLL; border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: @MUTED; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QScrollBar:horizontal { height: 9px; background: transparent; margin: 1px 2px; }
QScrollBar::handle:horizontal { background: @SCROLL; border-radius: 4px; min-width: 28px; }

/* ComboBox & Menus */
QComboBox {
    background: @SURFACE2; border: 1px solid @BORDER; border-radius: 6px; padding: 6px 11px;
    font-size: 13px; color: @TEXT;
}
QComboBox:hover, QComboBox:focus { border-color: @A1; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url(@CHEVRON); width: 11px; height: 11px; }
QComboBox QAbstractItemView {
    background: @SURFACE; border: 1px solid @BORDER_STRONG; border-radius: 6px; padding: 4px;
    selection-background-color: @A1_SOFT; selection-color: @STRONG; outline: none;
}
QMenu { background: @SURFACE; border: 1px solid @BORDER_STRONG; border-radius: 7px; padding: 4px; }
QMenu::item { padding: 6px 24px 6px 10px; border-radius: 5px; color: @TEXT; }
QMenu::item:selected { background: @A1_SOFT; color: @STRONG; }
QMenu::item:disabled { color: @DISABLED_FG; }
QMenu::separator { height: 1px; background: @BORDER; margin: 4px 6px; }
QToolTip {
    background: @SURFACE; color: @TEXT; border: 1px solid @BORDER_STRONG; padding: 5px 8px;
    border-radius: 5px; font-size: 12px;
}

/* Tabs & Tables */
QTabWidget::pane { border: none; top: -1px; }
QTabBar::tab {
    background: transparent; color: @MUTED; padding: 7px 14px; margin-right: 4px;
    border: none; border-bottom: 2px solid transparent; font-weight: 600; font-size: 13px;
}
QTabBar::tab:selected { color: @STRONG; border-bottom: 2px solid @A1; }
QTabBar::tab:hover { color: @TEXT; }
QTableWidget {
    background: @SURFACE; border: 1px solid @BORDER; border-radius: 7px; gridline-color: transparent;
    selection-background-color: @A1_SOFT; selection-color: @STRONG; outline: none;
}
QTableWidget::item { padding: 6px; border-bottom: 1px solid @BORDER; }
QHeaderView::section {
    background: @SURFACE2; color: @MUTED; border: none; border-bottom: 1px solid @BORDER;
    padding: 7px 6px; font-weight: 600; font-size: 12px;
}

/* Library cards & rows */
#songCard { background: @SURFACE; border: 1px solid @BORDER; border-radius: 8px; }
#songCard:hover, #songCard:focus { border-color: @BORDER_STRONG; }
#cardTitle { font-size: 13px; font-weight: 600; color: @STRONG; }
#cardArtist { color: @MUTED; font-size: 12px; }
#libListRow { background: transparent; border: none; border-bottom: 1px solid @BORDER; }
#libListRow:hover, #libListRow:focus { background: @ROW_HOVER; }

/* Misc */
#toastFrame {
    background: @SURFACE; border: 1px solid @BORDER_STRONG; border-radius: 8px;
}
#empty { color: @MUTED; font-size: 14px; }
#badge { border-radius: 5px; padding: 2px 7px; font-size: 11px; font-weight: 600; }
"""

SVG = {  # 24x24 studio stroke icons
    "download": '<path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M5 21h14"/>',
    "library": '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
    "settings": '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/>'
                '<circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
    "play": '<path d="M7 4.5l12 7.5-12 7.5z" fill="currentColor"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="1.5" fill="currentColor"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "trash": '<path d="M4 7h16"/><path d="M10 11v6M14 11v6"/><path d="M6 7l1 13h10l1-13"/><path d="M9 7V4h6v3"/>',
    "repair": '<path d="M20 12a8 8 0 0 1-14.3 4.9"/><path d="M4 12A8 8 0 0 1 18.3 7.1"/><path d="M18 3v4h-4"/>'
              '<path d="M6 21v-4h4"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "paste": '<rect x="6" y="4" width="12" height="17" rx="2"/><path d="M9 3h6v3H9z"/><path d="M9 11h6M9 15h4"/>',
    "copy": '<rect x="9" y="9" width="11" height="11" rx="2"/>'
            '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    "import": '<path d="M12 3v11"/><path d="M8 10l4 4 4-4"/><path d="M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
    "export": '<path d="M12 15V4"/><path d="M8 8l4-4 4 4"/><path d="M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
    "check": '<path d="M5 12l5 5 9-10"/>',
    "x": '<path d="M6 6l12 12M18 6L6 18"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "film": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 5v14M17 5v14M3 9h4M3 15h4M17 9h4M17 15h4"/>',
    "text": '<path d="M4 6h16M4 10h12M4 14h16M4 18h9"/>',
    "external": '<path d="M14 4h6v6"/><path d="M20 4l-9 9"/>'
                '<path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    "playlist": '<path d="M4 6h12M4 12h12M4 18h7"/><circle cx="17" cy="18" r="2"/><path d="M19 18V10l2 1"/>',
    "pulse": '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    "terminal": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M12 15h5"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    "alert": '<path d="M12 3l10 18H2z"/><path d="M12 10v4M12 17h.01"/>',
    "more": '<circle cx="5" cy="12" r="1.5" fill="currentColor"/><circle cx="12" cy="12" r="1.5" fill="currentColor"/>'
            '<circle cx="19" cy="12" r="1.5" fill="currentColor"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3M14 9l2 2"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18a14 14 0 0 1 0-18"/>',
    "volume": '<path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16 9a4 4 0 0 1 0 6M19 6a8 8 0 0 1 0 12"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/>'
             '<path d="M21 16l-5-5-9 9"/>',
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8"/>',
    "music": '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2'
           'M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5z"/>',
    "monitor": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>'
            '<rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="4" cy="6" r="1" fill="currentColor"/>'
            '<circle cx="4" cy="12" r="1" fill="currentColor"/><circle cx="4" cy="18" r="1" fill="currentColor"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M14 6l4 4"/>',
    "up": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "down": '<path d="M12 5v14M6 13l6 6 6-6"/>',
    "bug": '<path d="M9 9h6v7a3 3 0 0 1-6 0V9z"/><path d="M9 9V7a3 3 0 0 1 6 0v2"/>'
           '<path d="M4 11h5M15 11h5M5 16h4M15 16h4M6 7l3 2M18 7l-3 2"/>',
    "dot": '<circle cx="12" cy="12" r="5" fill="currentColor" stroke="none"/>',
}

_ICON_CACHE: dict = {}
_THEMED: dict[int, tuple[weakref.ref, str, str, int, str]] = {}  # id -> (ref, name, role, size, mode)


def role_color(role: str) -> str:
    return {
        "white": "#ffffff", "text": C["TEXT"], "strong": C["STRONG"], "muted": C["MUTED"],
        "accent": C["A1"], "ok": C["OK"], "warn": C["WARN"], "fail": C["FAIL"], "info": C["INFO"],
    }.get(role, role)


def icon_pixmap(name: str, color: str, size: int = 18) -> QPixmap:
    screen = QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen else 1.0
    key = (name, color, size, dpr)
    if key not in _ICON_CACHE:
        body = SVG.get(name, SVG["dot"]).replace("currentColor", color)
        data = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
                f'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        renderer = QSvgRenderer(QByteArray(data.encode()))
        pix = QPixmap(int(size * dpr), int(size * dpr))
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        renderer.render(p)
        p.end()
        pix.setDevicePixelRatio(dpr)
        _ICON_CACHE[key] = pix
    return _ICON_CACHE[key]


def make_icon(name: str, role: str = "text", size: int = 18) -> QIcon:
    return QIcon(icon_pixmap(name, role_color(role), size))


def _prune_themed() -> None:
    dead = [k for k, (ref, *_rest) in _THEMED.items() if ref() is None]
    for k in dead:
        _THEMED.pop(k, None)


def set_icon(widget, name: str, role: str = "text", size: int = 16) -> None:
    """Give a button or action an icon that automatically tracks the theme (deduplicated per widget)."""
    widget.setIcon(make_icon(name, role, size))
    if hasattr(widget, "setIconSize"):
        widget.setIconSize(QSize(size, size))
    _THEMED[id(widget)] = (weakref.ref(widget), name, role, size, "icon")
    if len(_THEMED) > 400:
        _prune_themed()


def set_pixmap_icon(lbl: QLabel, name: str, role: str = "muted", size: int = 18) -> None:
    """Give a QLabel a vector pixmap that automatically recolors on theme switches."""
    lbl.setPixmap(icon_pixmap(name, role_color(role), size))
    _THEMED[id(lbl)] = (weakref.ref(lbl), name, role, size, "pixmap")


def themed_action(menu: QMenu, icon_name: str, text: str, fn, role: str = "text") -> QAction:
    act = menu.addAction(text, fn)
    set_icon(act, icon_name, role)
    return act


def recolor_icons() -> None:
    dead = []
    for key, (ref, name, role, size, mode) in list(_THEMED.items()):
        w = ref()
        if w is None:
            dead.append(key)
            continue
        try:
            if mode == "pixmap":
                w.setPixmap(icon_pixmap(name, role_color(role), size))
            else:
                w.setIcon(make_icon(name, role, size))
        except RuntimeError:
            dead.append(key)
    for key in dead:
        _THEMED.pop(key, None)


def build_palette() -> QPalette:
    """Keep Qt's native QPalette aligned with C so QMessageBox / QInputDialog / placeholders match."""
    pal = QPalette()
    bg = QColor(C["BG"])
    surface = QColor(C["SURFACE"])
    surface2 = QColor(C["SURFACE2"])
    text = QColor(C["TEXT"])
    muted = QColor(C["MUTED"])
    accent = QColor(C["A1"])
    disabled_fg = QColor(C["DISABLED_FG"])
    disabled_bg = QColor(C["DISABLED_BG"])
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        pal.setColor(group, QPalette.ColorRole.Window, bg)
        pal.setColor(group, QPalette.ColorRole.WindowText, text)
        pal.setColor(group, QPalette.ColorRole.Base, surface)
        pal.setColor(group, QPalette.ColorRole.AlternateBase, surface2)
        pal.setColor(group, QPalette.ColorRole.ToolTipBase, surface)
        pal.setColor(group, QPalette.ColorRole.ToolTipText, text)
        pal.setColor(group, QPalette.ColorRole.Text, text)
        pal.setColor(group, QPalette.ColorRole.PlaceholderText, muted)
        pal.setColor(group, QPalette.ColorRole.Button, surface2)
        pal.setColor(group, QPalette.ColorRole.ButtonText, text)
        pal.setColor(group, QPalette.ColorRole.BrightText, QColor(C["STRONG"]))
        pal.setColor(group, QPalette.ColorRole.Highlight, accent)
        pal.setColor(group, QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        pal.setColor(group, QPalette.ColorRole.Link, accent)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, disabled_fg)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, disabled_fg)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled_fg)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, disabled_bg)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, disabled_bg)
    return pal


def build_qss() -> str:
    chevron = core.cache_root() / f"chevron-{C['MUTED'].lstrip('#')}.svg"
    try:
        chevron.parent.mkdir(parents=True, exist_ok=True)
        chevron.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{C["MUTED"]}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
            '<polyline points="6 9 12 15 18 9"/></svg>',
            encoding="utf-8",
        )
    except OSError:
        core.log.debug("could not write combobox chevron icon", exc_info=True)
    qss = QSS_TEMPLATE.replace("@CHEVRON", chevron.as_posix()).replace("@MONO", MONO_FONTS)
    for key in sorted(C, key=len, reverse=True):
        qss = qss.replace("@" + key, C[key])
    return qss


def system_prefers_dark() -> bool:
    hints = QGuiApplication.styleHints()
    scheme_fn = getattr(hints, "colorScheme", None)
    if scheme_fn is not None:
        scheme = scheme_fn()
        if scheme == Qt.ColorScheme.Light:
            return False
        if scheme == Qt.ColorScheme.Dark:
            return True
    app = QApplication.instance()
    if app:
        return app.palette().color(QPalette.ColorRole.Window).lightness() < 128
    return True


def apply_theme(mode: str) -> None:
    """mode: 'dark', 'light' or 'system'."""
    global QSS
    dark = mode == "dark" or (mode == "system" and system_prefers_dark())
    C.clear()
    C.update(DARK if dark else LIGHT)
    QSS = build_qss()
    app = QApplication.instance()
    if app:
        app.setPalette(build_palette())
        app.setStyleSheet(QSS)
        recolor_icons()
        for w in app.allWidgets():
            w.update()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _qs_int(qs: QSettings, key: str, default: int) -> int:
    try:
        val = qs.value(key, default)
        return int(val) if val is not None and str(val).strip() != "" else default
    except (TypeError, ValueError):
        return default


def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("divider")
    line.setFrameShape(QFrame.Shape.NoFrame)
    line.setFixedHeight(1)
    return line


def button(text: str, name: str = "secondary", icon: str | None = None, tip: str | None = None,
           role: str | None = None) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.TabFocus)
    b.setAutoDefault(False)
    if icon:
        default_role = {"primary": "white", "startBtn": "white", "danger": "fail",
                        "iconButton": "muted", "navButton": "muted"}.get(name, "text")
        set_icon(b, icon, role or default_role)
    if tip:
        b.setToolTip(tip)
    return b


def badge(text: str, role_or_color: str) -> QLabel:
    color = role_color(role_or_color)
    q = QColor(color)
    lab = QLabel(text)
    lab.setObjectName("badge")
    lab.setStyleSheet(
        f"background: rgba({q.red()},{q.green()},{q.blue()},0.13); color: {color};"
        f"border: 1px solid rgba({q.red()},{q.green()},{q.blue()},0.34);")
    return lab


def card(margins=(18, 14, 18, 14), spacing: int = 10) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return frame, lay


def split_song(raw: str) -> tuple[str, str]:
    """'Artist - Title | link' -> ('Artist', 'Title')."""
    text = raw.split("|", 1)[0].strip()
    sid = core.usdb_id_from(text)
    if sid is not None:
        return "USDB", f"Song #{sid}"
    artist, sep, title = text.partition(" - ")
    return (artist.strip(), title.strip()) if sep else ("", text)


def fmt_duration(seconds: float) -> str:
    seconds = int(round(seconds or 0))
    return f"{seconds // 60}:{seconds % 60:02d}"


def fmt_size(n: float) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} kB"


def open_path(path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def open_url(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


def _paint_studio_mark(p: QPainter, rect: QRectF) -> None:
    """Minimal geometric studio-meter mark: matte slate plate + acoustic bars + terracotta active bar."""
    p.setRenderHint(QPainter.Antialiasing)
    r = rect.width() * 0.22
    p.setBrush(QColor("#1e1d1a"))
    p.setPen(QPen(QColor("#383630"), max(1.0, rect.width() / 42)))
    p.drawRoundedRect(rect, r, r)
    # Four clean equalizer bars (bar 3 in signature studio terracotta)
    w = rect.width()
    bar_w = w * 0.115
    gap = w * 0.08
    total_w = 4 * bar_w + 3 * gap
    x0 = rect.left() + (w - total_w) / 2
    heights = (0.34, 0.56, 0.72, 0.44)
    for i, frac in enumerate(heights):
        bh = w * frac * 0.68
        bx = x0 + i * (bar_w + gap)
        by = rect.top() + (w - bh) / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(DARK["A1"] if i == 2 else "#ece9e2"))
        p.drawRoundedRect(QRectF(bx, by, bar_w, bh), bar_w / 2, bar_w / 2)


def app_icon() -> QIcon:
    pix = QPixmap(128, 128)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    _paint_studio_mark(p, QRectF(6, 6, 116, 116))
    p.end()
    return QIcon(pix)


def state_info(state: str) -> tuple[str, str]:
    return {
        "queued": ("Queued", C["MUTED"]),
        "lyrics": ("Lyrics", C["INFO"]),
        "waiting": ("Lyrics ready", C["INFO"]),
        "downloading": ("Downloading", C["A1"]),
        "checking": ("Checking", C["CHECK"]),
        "ok": ("Done", C["OK"]),
        "warn": ("Check timing", C["WARN"]),
        "fail": ("Failed", C["FAIL"]),
        "stopped": ("Stopped", C["MUTED"]),
    }.get(state, (state, C["MUTED"]))


ACTIVE_STATES = {"lyrics", "waiting", "downloading", "checking"}
ACTION_LABELS = {
    "search_usdb": ("Search USDB…", "search"),
    "choose_video": ("Choose video…", "film"),
    "retry": ("Retry", "repair"),
    "update_ytdlp": ("Update yt-dlp", "download"),
    "repair": ("Repair", "repair"),
    "open_log": ("Open log", "terminal"),
}


# --------------------------------------------------------------------------- #
# Custom studio widgets
# --------------------------------------------------------------------------- #
class Logo(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(46)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        _paint_studio_mark(p, QRectF(2, 5, 36, 36))
        f = QFont(self.font())
        f.setPixelSize(15)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(C["STRONG"]))
        p.drawText(QRect(48, 5, 154, 22), Qt.AlignLeft | Qt.AlignVCenter, "Karaoke Studio")
        mf = QFont(self.font())
        mf.setFamily("monospace")
        mf.setPixelSize(11)
        p.setFont(mf)
        p.setPen(QColor(C["MUTED"]))
        p.drawText(QRect(48, 25, 154, 16), Qt.AlignLeft | Qt.AlignVCenter, f"v{core.__version__}")


class TrackBadge(QWidget):
    """Compact 36x36 slot in queue rows: cover art if available, else tabular track index / state mark."""

    def __init__(self, index: int = 1):
        super().__init__()
        self.setFixedSize(36, 36)
        self.index = index
        self.state = "queued"
        self.pix: QPixmap | None = None

    def set_index(self, index: int) -> None:
        self.index = index
        self.update()

    def set_state(self, state: str) -> None:
        self.state = state
        self.update()

    def set_cover(self, folder: str) -> None:
        self.pix = None
        if folder:
            p = Path(folder)
            covers = sorted(p.glob("*[[]CO[]].jpg")) if p.is_dir() else []
            if covers:
                pm = QPixmap(str(covers[0]))
                if not pm.isNull():
                    self.pix = pm
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        if self.pix and not self.pix.isNull():
            path = QPainterPath()
            path.addRoundedRect(rect, 6, 6)
            p.setClipPath(path)
            scaled = self.pix.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap((self.width() - scaled.width()) // 2, (self.height() - scaled.height()) // 2, scaled)
            p.setClipping(False)
            p.setPen(QPen(QColor(C["BORDER"]), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect, 6, 6)
            return

        p.setBrush(QColor(C["SURFACE2"]))
        border = C["A1_BORDER"] if self.state in ACTIVE_STATES else C["BORDER"]
        p.setPen(QPen(QColor(border), 1))
        p.drawRoundedRect(rect, 6, 6)

        icon_map = {"ok": ("check", "ok"), "warn": ("alert", "warn"), "fail": ("x", "fail"),
                    "downloading": ("download", "accent"), "lyrics": ("text", "info"),
                    "waiting": ("clock", "info"), "checking": ("pulse", "muted")}
        if self.state in icon_map:
            ic, role = icon_map[self.state]
            p.drawPixmap(QRect(10, 10, 16, 16), icon_pixmap(ic, role_color(role), 16))
        else:
            f = QFont(self.font())
            f.setFamily("monospace")
            f.setPixelSize(12)
            f.setWeight(QFont.Weight.DemiBold)
            p.setFont(f)
            p.setPen(QColor(C["MUTED"]))
            p.drawText(self.rect(), Qt.AlignCenter, f"{self.index:02d}")


class Pill(QWidget):
    """Flat, restrained studio status tag with crisp painted dot."""

    def __init__(self, state: str = "queued"):
        super().__init__()
        self.state = state
        self._text, self._color = state_info(state)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_state(self, state: str) -> None:
        self.state = state
        self._text, self._color = state_info(state)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        f = QFont(self.font())
        f.setPixelSize(11)
        f.setWeight(QFont.Weight.DemiBold)
        tw = QFontMetrics(f).horizontalAdvance(self._text)
        dot_space = 12 if self.state in ACTIVE_STATES else 0
        return QSize(tw + dot_space + 18, 22)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        q = QColor(self._color)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setBrush(QColor(q.red(), q.green(), q.blue(), 30))
        p.setPen(QPen(QColor(q.red(), q.green(), q.blue(), 95), 1))
        p.drawRoundedRect(rect, 5, 5)
        x = 9
        if self.state in ACTIVE_STATES:
            p.setPen(Qt.NoPen)
            p.setBrush(q)
            p.drawEllipse(QRectF(x, (self.height() - 6) / 2, 6, 6))
            x += 11
        f = QFont(self.font())
        f.setPixelSize(11)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(q)
        p.drawText(QRect(x, 0, self.width() - x - 6, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self._text)


class Switch(QCheckBox):
    """Tactile hardware-style on/off switch with high contrast in both Light and Dark themes."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)
        self._pos = 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _get_knob(self) -> float:
        return self._pos

    def _set_knob(self, value: float) -> None:
        self._pos = value
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def setChecked(self, on: bool) -> None:  # noqa: N802
        super().setChecked(on)
        self._anim.stop()
        self._pos = 1.0 if on else 0.0
        self.update()

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self.font())
        return QSize(50 + fm.horizontalAdvance(self.text()), max(24, fm.height() + 6))

    def hitButton(self, pos: QPoint) -> bool:  # noqa: N802
        return self.contentsRect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        tw, th = 38.0, 20.0
        y = (self.height() - th) / 2
        track = QRectF(0.5, y + 0.5, tw - 1, th - 1)
        p.setBrush(QColor(C["SWITCH_OFF"]))
        p.setPen(QPen(QColor(C["A1"] if self.hasFocus() else C["BORDER_STRONG"]), 1))
        p.drawRoundedRect(track, th / 2, th / 2)
        if self._pos > 0:
            p.setOpacity(self._pos)
            p.setBrush(QColor(C["A1"]))
            p.setPen(QPen(QColor(C["A1"]), 1))
            p.drawRoundedRect(track, th / 2, th / 2)
            p.setOpacity(1.0)
        knob_d = th - 6
        kx = 3 + self._pos * (tw - th)
        knob_rect = QRectF(kx, y + 3, knob_d, knob_d)
        p.setBrush(QColor(C["SWITCH_KNOB"]) if self.isEnabled() else QColor(C["DISABLED_FG"]))
        p.setPen(QPen(QColor(C["BORDER_STRONG"]), 0.8) if self._pos < 0.5 else Qt.NoPen)
        p.drawEllipse(knob_rect)
        p.setPen(QColor(C["TEXT"] if self.isEnabled() else C["MUTED"]))
        p.drawText(QRect(48, 0, self.width() - 48, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())


class Toast(QFrame):
    """Non-blocking notification pill with optional Undo button and resize-aware positioning."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toastFrame")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 9, 12, 9)
        lay.setSpacing(10)
        self._msg = label("", wrap=True)
        self._msg.setMaximumWidth(460)
        lay.addWidget(self._msg, 1)
        self._action_btn = button("", "linkButton")
        self._action_btn.hide()
        self._action_btn.clicked.connect(self._run_action)
        lay.addWidget(self._action_btn)
        self._action_fn = None
        self.hide()
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._fading_out = False
        self._anim.finished.connect(self._on_anim_finished)
        self._timer = QTimer(self, singleShot=True, timeout=self._fade_out)

    def show_message(self, text: str, kind: str = "info", ms: int = 3800,
                     action_label: str = "", action_fn=None) -> None:
        color = {"ok": C["OK"], "warn": C["WARN"], "fail": C["FAIL"]}.get(kind, C["A1"])
        self.setStyleSheet(f"#toastFrame {{ border-left: 3px solid {color}; }}")
        self._msg.setText(text)
        self._action_fn = action_fn
        if action_label and action_fn:
            self._action_btn.setText(action_label)
            self._action_btn.show()
        else:
            self._action_btn.hide()
        self.adjustSize()
        self.reposition()
        self.raise_()
        self.show()
        self._fading_out = False
        self._anim.stop()
        self._anim.setDuration(150)
        self._anim.setStartValue(self._fx.opacity() if self.isVisible() else 0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._timer.start(ms)

    def reposition(self) -> None:
        par = self.parentWidget()
        if not par:
            return
        self.adjustSize()
        x = max(16, par.width() - self.width() - 24)
        y = max(16, par.height() - self.height() - 84)
        self.move(x, y)

    def _run_action(self) -> None:
        fn = self._action_fn
        self._action_fn = None
        self._timer.stop()
        self.hide()
        if fn:
            fn()

    def _fade_out(self) -> None:
        self._fading_out = True
        self._anim.stop()
        self._anim.setDuration(300)
        self._anim.setStartValue(self._fx.opacity())
        self._anim.setEndValue(0.0)
        self._anim.start()

    @Slot()
    def _on_anim_finished(self) -> None:
        if self._fading_out:
            self._fading_out = False
            self.hide()


class FlowLayout(QLayout):
    """Left-aligned responsive grid with consistent column width."""

    def __init__(self, parent=None, spacing: int = 14):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing

    def addItem(self, item):  # noqa: N802
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self):  # noqa: N802
        return True

    def heightForWidth(self, width):  # noqa: N802
        return self._layout(QRect(0, 0, width, 0), test=True)

    def setGeometry(self, rect):  # noqa: N802
        super().setGeometry(rect)
        self._layout(rect, test=False)

    def sizeHint(self):  # noqa: N802
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _layout(self, rect, test):
        m = self.contentsMargins()
        left, right = rect.x() + m.left(), rect.right() - m.right()
        width = max(1, right - left + 1)
        rows, row, row_w = [], [], 0
        for item in self._items:
            if item.widget() and item.widget().isHidden():
                continue
            w = item.sizeHint().width()
            if row and row_w + self._spacing + w > width:
                rows.append(row)
                row, row_w = [], 0
            row_w += (self._spacing if row else 0) + w
            row.append(item)
        if row:
            rows.append(row)
        y = rect.y() + m.top()
        for r in rows:
            x, line_h = left, 0
            for item in r:
                if not test:
                    item.setGeometry(QRect(QPoint(x, y), item.sizeHint()))
                x += item.sizeHint().width() + self._spacing
                line_h = max(line_h, item.sizeHint().height())
            y += line_h + self._spacing
        return max(0, y - self._spacing) - rect.y() + m.bottom()


class NetImage(QLabel):
    """Rounded image container (local QPixmap or async HTTP thumbnail)."""
    _nam: QNetworkAccessManager | None = None

    def __init__(self, w: int, h: int, radius: int = 7):
        super().__init__()
        self.setFixedSize(w, h)
        self.radius = radius
        self.pix: QPixmap | None = None

    def load(self, url: str) -> None:
        if not url:
            return
        if NetImage._nam is None:
            NetImage._nam = QNetworkAccessManager(QApplication.instance())
        reply = NetImage._nam.get(QNetworkRequest(QUrl(url)))
        ref = weakref.ref(self)
        reply.finished.connect(lambda r=reply, ref=ref: NetImage._done(ref, r))

    @staticmethod
    def _done(ref, reply) -> None:
        me = ref()
        data = bytes(reply.readAll())
        reply.deleteLater()
        if me is None:
            return
        pix = QPixmap()
        if pix.loadFromData(data):
            try:
                me.pix = pix
                me.update()
            except RuntimeError:
                pass

    def set_pixmap(self, pix: QPixmap | None) -> None:
        self.pix = pix
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        path = QPainterPath()
        path.addRoundedRect(rect, self.radius, self.radius)
        p.setClipPath(path)
        if self.pix and not self.pix.isNull():
            scaled = self.pix.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap((self.width() - scaled.width()) // 2, (self.height() - scaled.height()) // 2, scaled)
        else:
            p.fillRect(self.rect(), QColor(C["SURFACE2"]))
            s = min(self.width(), self.height()) // 3
            p.drawPixmap(QRect((self.width() - s) // 2, (self.height() - s) // 2, s, s),
                         icon_pixmap("music", C["MUTED"], s))
        p.setClipping(False)
        p.setPen(QPen(QColor(C["BORDER"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect, self.radius, self.radius)


# --------------------------------------------------------------------------- #
# Background work
# --------------------------------------------------------------------------- #
class QtLogHandler(logging.Handler):
    def __init__(self, signal, level: int = logging.INFO):
        super().__init__(level)
        self.signal = signal
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))

    def emit(self, record):
        try:
            self.signal.emit(self.format(record), record.levelno)
        except RuntimeError:
            pass


class LoginBroker(QObject):
    """Lets a worker thread ask the GUI for a USDB login and wait for the answer."""
    login_request = Signal(str, bool, str)

    def __init__(self, parent=None, respect_global_cancel: bool = True):
        super().__init__(parent)
        self._answer = None
        self._answered = threading.Event()
        self.cancelled = threading.Event()
        self.respect_global_cancel = respect_global_cancel

    def prompt(self, label_: str, headless: bool, error: str):
        if self.cancelled.is_set() or (self.respect_global_cancel and core.CANCEL.is_set()):
            return None
        self._answer = None
        self._answered.clear()
        self.login_request.emit(label_, headless, error)
        while not self._answered.wait(0.2):
            if self.cancelled.is_set() or (self.respect_global_cancel and core.CANCEL.is_set()):
                return None
        return self._answer

    def answer_login(self, answer) -> None:
        self._answer = answer
        self._answered.set()


class Job(LoginBroker):
    """Runs a download, repair or song action in a worker thread and reports back with signals."""
    event = Signal(str, object)
    log_line = Signal(str, int)
    finished = Signal(int, str)

    def __init__(self, kind: str, args: argparse.Namespace, work, needs_browser: bool = True):
        super().__init__(respect_global_cancel=True)
        self.kind, self.args, self.work, self.needs_browser = kind, args, work, needs_browser
        self.want_video = not args.no_video

    @Slot()
    def run(self) -> None:
        handler = QtLogHandler(self.log_line, logging.DEBUG)
        core.log.addHandler(handler)
        prev_debug = core.DEBUG_SNAPSHOTS
        core.DEBUG_SNAPSHOTS = bool(getattr(self.args, "debug", False))
        core.CANCEL.clear()
        core.set_event_handler(self._emit)
        core.login_prompt = self.prompt
        lock = None
        code, error = 1, ""
        try:
            self.args.output.mkdir(parents=True, exist_ok=True)
            lock = core.acquire_lock(self.args.output)
            if lock is None:
                raise SystemExit("Another download is already running in this library folder.")
            try:
                self.args.browser_setup = core.choose_browser(self.args)
            except SystemExit:
                if self.needs_browser:
                    raise
                self.args.browser_setup = None
            code = self.work(self) or 0
        except core.Cancelled:
            code, error = -1, "Stopped"
        except SystemExit as exc:
            if exc.code in (None, 0):
                code, error = 0, ""
            else:
                code, error = 1, str(exc.code) if not isinstance(exc.code, int) else "Stopped with an error"
        except Exception as exc:
            code, error = 1, f"{type(exc).__name__}: {exc}"
            core.log.exception("The job failed")
        finally:
            core.DEBUG_SNAPSHOTS = prev_debug
            core.set_event_handler(None)
            core.login_prompt = None
            core.log.removeHandler(handler)
            if lock:
                try:
                    lock.close()
                except OSError:
                    pass
            self.finished.emit(code, error)

    def _emit(self, event: str, data: dict) -> None:
        self.event.emit(event, data)


class _Call(QObject):
    """Delivers a background function's result back on the GUI thread."""
    done = Signal(object, object)

    def __init__(self, on_done, on_error, parent):
        super().__init__(parent)
        self.on_done, self.on_error = on_done, on_error
        self.done.connect(self._deliver)

    @Slot(object, object)
    def _deliver(self, result, error) -> None:
        try:
            par = self.parent()
            if isinstance(par, QDialog) and not par.isVisible():
                return
            if error is not None:
                if self.on_error:
                    self.on_error(error)
                else:
                    core.log.error("Background task failed: %s", error)
            else:
                self.on_done(result)
        finally:
            self.deleteLater()


class _Task(QRunnable):
    def __init__(self, fn, call: _Call):
        super().__init__()
        self.fn, self.call = fn, call

    def run(self) -> None:
        try:
            result = self.fn()
        except BaseException as exc:  # noqa: BLE001
            core.log.debug("background task failed", exc_info=True)
            try:
                self.call.done.emit(None, exc)
            except RuntimeError:
                pass
            return
        try:
            self.call.done.emit(result, None)
        except RuntimeError:
            pass


def run_async(parent: QObject, fn, on_done, on_error=None) -> None:
    """Run fn() on a worker thread; on_done(result) / on_error(exception) run on the GUI thread."""
    QThreadPool.globalInstance().start(_Task(fn, _Call(on_done, on_error, parent)))


class CheckJob(QObject):
    result = Signal(str, list, dict)   # folder, problems (dicts), meta
    progress = Signal(int, int)
    finished = Signal()

    def __init__(self, folders: list[Path], args, force: bool):
        super().__init__()
        self.folders, self.args, self.force = folders, args, force
        self.stop = False

    @Slot()
    def run(self):
        try:
            for i, folder in enumerate(self.folders, 1):
                if self.stop:
                    break
                try:
                    problems = [p.__dict__ for p in core.check_song_folder_cached(folder, self.args, self.force)]
                    meta = core.load_meta(folder)
                except Exception as exc:  # never wedge the check thread on corrupt files/JSON
                    core.log.debug("check failed for %s", folder, exc_info=True)
                    problems, meta = [{"kind": "error", "text": str(exc), "severity": "error"}], {}
                self.result.emit(str(folder), problems, meta)
                self.progress.emit(i, len(self.folders))
        finally:
            self.finished.emit()


class ThumbSignals(QObject):
    ready = Signal(str, str)


class ThumbTask(QRunnable):
    """Cover-first thumbnail loader: uses square [CO].jpg if present, else extracts an atomic video frame."""

    def __init__(self, folder: Path, signals: ThumbSignals):
        super().__init__()
        self.folder, self.signals = folder, signals

    def run(self):
        try:
            covers = sorted(self.folder.glob("*[[]CO[]].jpg"))
            if covers:
                self.signals.ready.emit(str(self.folder), str(covers[0]))
                return
            media = sorted(self.folder.glob("*.mp4"))
            if not media:
                return
            mp4 = media[0]
            key = hashlib.md5(f"{mp4}:{mp4.stat().st_mtime_ns}".encode()).hexdigest()
            out = THUMB_DIR / f"{key}.jpg"
            if not out.exists():
                THUMB_DIR.mkdir(parents=True, exist_ok=True)
                seconds = core.media_seconds(mp4) or 60
                tmp = THUMB_DIR / f".{key}.{os.getpid()}.{threading.get_ident()}.jpg"
                try:
                    run = subprocess.run(
                        ["ffmpeg", "-v", "error", "-y", "-ss", f"{seconds * 0.3:.1f}", "-i", str(mp4),
                         "-frames:v", "1", "-vf", "crop='min(iw,ih)':'min(iw,ih)',scale=360:360",
                         "-q:v", "4", str(tmp)],
                        capture_output=True, text=True, timeout=60,
                    )
                    if run.returncode == 0 and tmp.exists():
                        os.replace(tmp, out)
                    else:
                        core.log.debug("thumb ffmpeg failed for %s: %s", mp4.name, (run.stderr or "").strip()[:160])
                finally:
                    tmp.unlink(missing_ok=True)
            if out.exists():
                self.signals.ready.emit(str(self.folder), str(out))
        except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
            core.log.debug("thumb generation skipped for %s: %s", self.folder.name, exc)


class UsdbWorker(QThread):
    """Keeps one hidden browser for the in-app USDB search; closes it after 5 idle minutes."""
    results = Signal(int, object, object)
    IDLE_SECONDS = 300

    def __init__(self, parent):
        super().__init__(parent)
        self.broker = LoginBroker(respect_global_cancel=False)
        self.requests: queue.Queue = queue.Queue()
        self.browser: core.Browser | None = None
        self._key = None
        self._next = 0
        self._stop = False

    def search(self, artist: str, title: str, args: argparse.Namespace) -> int:
        self._next += 1
        self.requests.put((self._next, artist, title, args))
        if not self.isRunning():
            self._stop = False
            self.broker.cancelled.clear()
            self.start()
        return self._next

    def run(self) -> None:
        last = time.monotonic()
        while not self._stop:
            try:
                item = self.requests.get(timeout=5)
            except queue.Empty:
                if self.browser and time.monotonic() - last > self.IDLE_SECONDS:
                    self._close()
                continue
            if item is None:
                break
            rid, artist, title, args = item
            if rid < self._next:  # superseded by a newer search before we even started
                continue
            try:
                self.results.emit(rid, self._search(artist, title, args), None)
            except SystemExit as exc:
                self.results.emit(rid, [], str(exc.code))
                self._close()
            except Exception as exc:
                core.log.exception("USDB search failed")
                self.results.emit(rid, [], f"{type(exc).__name__}: {exc}")
                self._close()
            last = time.monotonic()
        self._close()

    def _search(self, artist: str, title: str, args) -> list:
        key = (args.browser, args.browser_profile, args.browser_binary, str(args.browser_data or ""))
        if self.browser is None or key != self._key:
            self._close()
            args.headless = True
            args.browser_setup = core.choose_browser(args)
            self.browser = core.Browser(args, name="search", prompt=self.broker.prompt)
            self._key = key
        driver = self.browser.get()
        try:
            hits = core.usdb_search(driver, artist, title)
        except core.UsdbSessionExpired:
            core.usdb_ensure_login(driver, True, args.browser_setup.kind.label, self.broker.prompt)
            hits = core.usdb_search(driver, artist, title)
        if title and not artist:
            known = {h.song_id for h in hits}
            hits += [h for h in core.usdb_search(driver, title, "") if h.song_id not in known]
        return core.rank_hits(hits, core.SongRequest(raw=f"{artist} - {title}", artist=artist, title=title))

    def _close(self) -> None:
        if self.browser:
            self.browser.quit()
            self.browser = None

    def shutdown(self) -> None:
        self._stop = True
        self.broker.cancelled.set()
        self.requests.put(None)
        self.wait(10000)


class CrashReporter(QObject):
    """Turns unexpected errors (in any thread) into a friendly queued dialog instead of a silent failure."""
    crashed = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._orig_sys = sys.excepthook
        self._orig_thread = threading.excepthook
        self._orig_unraisable = getattr(sys, "unraisablehook", None)

    def install(self) -> None:
        sys.excepthook = self._hook
        threading.excepthook = lambda a: self._hook(a.exc_type, a.exc_value, a.exc_traceback)
        if hasattr(sys, "unraisablehook"):
            sys.unraisablehook = self._unraisable

    def uninstall(self) -> None:
        sys.excepthook = self._orig_sys
        threading.excepthook = self._orig_thread
        if self._orig_unraisable is not None and hasattr(sys, "unraisablehook"):
            sys.unraisablehook = self._orig_unraisable

    def _unraisable(self, args) -> None:
        details = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        core.log.error("Unraisable exception in %r:\n%s", args.object, details)

    def _hook(self, exc_type, exc, tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            return
        details = "".join(traceback.format_exception(exc_type, exc, tb))
        core.log.error("Unexpected error:\n%s", details)
        try:
            self.crashed.emit(f"{exc_type.__name__}: {exc}", details)
        except RuntimeError:
            pass


def qt_message_handler(mode, context, message) -> None:
    if "propagateSizeHints" in message:
        return
    level = {
        QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR,
        QtMsgType.QtFatalMsg: logging.CRITICAL,
    }.get(mode, logging.DEBUG)
    where = ""
    if context and getattr(context, "file", None):
        where = f" [{context.file}:{context.line}]"
    elif context and getattr(context, "category", None) and context.category != "default":
        where = f" [{context.category}]"
    logging.getLogger("qt").log(level, "%s%s", message, where)


# --------------------------------------------------------------------------- #
# Dialogs
# --------------------------------------------------------------------------- #
class Dialog(QDialog):
    def __init__(self, parent, title: str, width: int = 520, height: int | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        if height:
            self.resize(width, height)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(24, 20, 24, 18)
        self.lay.setSpacing(12)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if isinstance(self.focusWidget(), QPushButton):
            self.setFocus(Qt.OtherFocusReason)

    def buttons(self, *right: QWidget, left: tuple = ()) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        for b in left:
            row.addWidget(b)
        row.addStretch()
        for b in right:
            row.addWidget(b)
        self.lay.addLayout(row)
        return row


class ErrorDialog(Dialog):
    def __init__(self, parent, message: str, details: str = ""):
        super().__init__(parent, "Something went wrong", 560)
        head = QHBoxLayout()
        head.setSpacing(12)
        ic = QLabel()
        set_pixmap_icon(ic, "alert", "fail", 26)
        head.addWidget(ic, 0, Qt.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(4)
        texts.addWidget(label("Something went wrong", "sectionTitle"))
        texts.addWidget(label(message, "hint", wrap=True))
        texts.addWidget(label("The app keeps running. Full details were written to the log file.", "hint", wrap=True))
        head.addLayout(texts, 1)
        self.lay.addLayout(head)
        self.details = QPlainTextEdit(details)
        self.details.setObjectName("log")
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(200)
        self.details.hide()
        self.lay.addWidget(self.details)
        left_btns: list[QWidget] = []
        if details.strip():
            toggle = button("Show details", "linkButton")
            toggle.clicked.connect(lambda: self._toggle_details(toggle))
            left_btns.append(toggle)
        copy = button("Copy details", icon="copy")
        copy.clicked.connect(lambda: self._copy(copy, message, details))
        logs = button("Open log folder", icon="folder")
        logs.clicked.connect(lambda: open_path(core.log_dir()))
        close = button("Close", "primary")
        close.clicked.connect(self.accept)
        self.buttons(copy, logs, close, left=tuple(left_btns))

    def _toggle_details(self, toggle: QPushButton) -> None:
        show = not self.details.isVisible()
        self.details.setVisible(show)
        toggle.setText("Hide details" if show else "Show details")
        self.adjustSize()

    def _copy(self, btn: QPushButton, message: str, details: str) -> None:
        QGuiApplication.clipboard().setText(f"{message}\n\n{details}".strip())
        btn.setText("Copied")
        QTimer.singleShot(1800, lambda: btn.setText("Copy details"))


class LoginDialog(Dialog):
    def __init__(self, parent, browser_label: str, headless: bool, error: str):
        super().__init__(parent, "Log in to USDB", 480)
        self.answer = None
        title = QHBoxLayout()
        title.setSpacing(10)
        ic = QLabel()
        set_pixmap_icon(ic, "key", "accent", 20)
        title.addWidget(ic)
        title.addWidget(label("USDB needs you to log in", "sectionTitle"), 1)
        self.lay.addLayout(title)
        if error:
            self.lay.addWidget(label(error, "errorHint", wrap=True))
        if not headless:
            self.lay.addWidget(label(f"A {browser_label} window opened by this app shows the USDB page. Log in "
                                     "there, then click “I'm logged in”.", "hint", wrap=True))
            b = button(f"I'm logged in in {browser_label}", "primary", "check")
            b.clicked.connect(lambda: self._done(("browser", None)))
            self.lay.addWidget(b)
            self.lay.addWidget(label("or use your username and password", "hint"), 0, Qt.AlignHCenter)
        else:
            self.lay.addWidget(label("The browser is hidden, so log in with your USDB username and password. "
                                     "(Or cancel, log in on usdb.animux.de in your own browser, and try again.)",
                                     "hint", wrap=True))
        self.user = QLineEdit()
        self.user.setPlaceholderText("USDB username")
        self.pw = QLineEdit()
        self.pw.setPlaceholderText("Password")
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw.returnPressed.connect(self._creds)
        self.lay.addWidget(self.user)
        self.lay.addWidget(self.pw)
        self.lay.addWidget(label("Your password is only used for this session and never saved.", "hint"))
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        login = button("Log in", "primary" if headless else "secondary")
        login.clicked.connect(self._creds)
        self.buttons(cancel, login)

    def _creds(self) -> None:
        if self.user.text().strip() and self.pw.text():
            self._done(("credentials", (self.user.text().strip(), self.pw.text())))

    def _done(self, answer) -> None:
        self.answer = answer
        self.accept()


class PasteDialog(Dialog):
    def __init__(self, parent, title="Paste songs", intro="Paste a song list", text=""):
        super().__init__(parent, title, 560, 440)
        self.lay.addWidget(label(intro, "sectionTitle"))
        self.lay.addWidget(label("One song per line, as Artist - Title. Lines starting with # are ignored. "
                                 "Add | <YouTube link> to choose the video, or | usdb:12345 for an exact song.",
                                 "hint", wrap=True))
        self.text = QPlainTextEdit(text)
        self.text.setObjectName("log")
        self.text.setPlaceholderText("Queen - Bohemian Rhapsody\nABBA - Dancing Queen\n…")
        self.lay.addWidget(self.text, 1)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = button("Add to queue", "primary", "plus")
        self.ok.clicked.connect(self.accept)
        self.buttons(cancel, self.ok)

    def lines(self) -> list[str]:
        return self.text.toPlainText().splitlines()


class PlaylistDialog(PasteDialog):
    def __init__(self, main):
        super().__init__(main, "Import a YouTube playlist", "Import a YouTube playlist")
        self.main = main
        row = QHBoxLayout()
        row.setSpacing(8)
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://www.youtube.com/playlist?list=…")
        self.url.returnPressed.connect(self._load)
        self.load_btn = button("Load", "primary", "download")
        self.load_btn.clicked.connect(self._load)
        row.addWidget(self.url, 1)
        row.addWidget(self.load_btn)
        self.lay.insertLayout(1, row)
        self.status = label("Paste a playlist link and click Load. You can edit the list before adding it.", "hint")
        self.lay.insertWidget(2, self.status)
        self.text.setPlaceholderText("The songs will appear here as Artist - Title")
        self.ok.setEnabled(False)

    def _load(self) -> None:
        url = self.url.text().strip()
        if not url:
            return
        self.load_btn.setEnabled(False)
        self.status.setText("Reading the playlist…")
        args = self.main.build_args()
        args.browser_setup = None
        run_async(self, lambda: core.playlist_to_song_lines(url, args), self._loaded, self._failed)

    def _loaded(self, lines: list[str]) -> None:
        self.load_btn.setEnabled(True)
        if not lines:
            self.status.setText("No videos found. Is the playlist public?")
            return
        self.text.setPlainText("\n".join(lines))
        self.status.setText(f"{len(lines)} songs loaded. Review the names, then add them.")
        self.ok.setEnabled(True)

    def _failed(self, exc) -> None:
        self.load_btn.setEnabled(True)
        self.status.setText(f"Couldn't read the playlist: {exc}")


class UsdbSearchDialog(Dialog):
    """Search USDB through the app's hidden browser and pick the exact version of a song."""

    def __init__(self, main, artist: str = "", title: str = "", pick_one: bool = False):
        super().__init__(main, "Search USDB", 900, 610)
        self.main, self.pick_one, self.picked = main, pick_one, None
        self.hits: list = []
        self.request_id = 0
        self._sample_id = None
        self.lay.addWidget(label("Search USDB", "h2"))
        self.lay.addWidget(label("Best match is on top; double-click any row to add it.", "hint"))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.artist = QLineEdit(artist)
        self.artist.setPlaceholderText("Artist")
        self.title_edit = QLineEdit(title)
        self.title_edit.setPlaceholderText("Title")
        for e in (self.artist, self.title_edit):
            e.returnPressed.connect(self.search)
            row.addWidget(e, 1)
        self.search_btn = button("Search", "primary", "search")
        self.search_btn.clicked.connect(self.search)
        row.addWidget(self.search_btn)
        self.lay.addLayout(row)
        self.status = label("", "hint")
        self.lay.addWidget(self.status)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Artist", "Title", "Edition", "Language", "Year", "Rating", "Views"])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setSortingEnabled(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setStretchLastSection(False)
        for i, w in enumerate((180, 240, 150, 90, 60, 70, 70)):
            self.table.setColumnWidth(i, w)
        self.table.doubleClicked.connect(lambda _: self.add())
        self.table.itemSelectionChanged.connect(self._selection)
        self.lay.addWidget(self.table, 1)
        self.sample = button("Play sample", icon="play", tip="Listen to a 30-second preview (when USDB has one)")
        self.sample.clicked.connect(self._play_sample)
        self.open_btn = button("Open on USDB", icon="external")
        self.open_btn.clicked.connect(lambda: self._current() and open_url(USDB_DETAIL.format(self._current().song_id)))
        close = button("Close")
        close.clicked.connect(self.reject)
        self.add_btn = button("Use this song" if pick_one else "Add to queue", "primary", "plus")
        self.add_btn.clicked.connect(self.add)
        self.buttons(close, self.add_btn, left=(self.sample, self.open_btn))
        self.player = None
        self._selection()
        main.usdb_worker().results.connect(self._results)
        if artist or title:
            QTimer.singleShot(100, self.search)

    def search(self) -> None:
        artist, title = self.artist.text().strip(), self.title_edit.text().strip()
        if not (artist or title):
            return
        self.status.setText("Searching USDB… (the first search starts a hidden browser, about 5 seconds)")
        self.search_btn.setEnabled(False)
        self.request_id = self.main.usdb_worker().search(artist, title, self.main.build_args())

    @Slot(int, object, object)
    def _results(self, rid: int, hits, error) -> None:
        if rid != self.request_id:
            return
        self.search_btn.setEnabled(True)
        if error:
            self.status.setText(f"Search failed: {error}")
            return
        self.hits = hits
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for h in hits:
            r = self.table.rowCount()
            self.table.insertRow(r)
            values = [h.artist, h.title, h.edition, h.language, h.year, f"{h.rating}/5" if h.rating else "—", h.views]
            for c, v in enumerate(values):
                item = QTableWidgetItem()
                if c == 6:
                    item.setData(Qt.DisplayRole, int(v))
                else:
                    item.setText(str(v))
                if c == 0:
                    item.setData(Qt.UserRole, h.song_id)
                item.setToolTip(f"{h.label}\n{h.edition}\nGolden notes: {h.golden or '?'} · by {h.creator or '?'}")
                self.table.setItem(r, c, item)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.status.setText(
            f"{len(hits)} songs found." if hits else "No songs found. Try fewer words or just the title.")
        if hits:
            self.table.selectRow(0)

    def _current(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        sid = self.table.item(rows[0].row(), 0).data(Qt.UserRole)
        return next((h for h in self.hits if h.song_id == sid), None)

    def _reset_sample_btn(self) -> None:
        self._sample_id = None
        self.sample.setText("Play sample")
        set_icon(self.sample, "play", "text")

    def _selection(self) -> None:
        hit = self._current()
        for b in (self.add_btn, self.open_btn):
            b.setEnabled(hit is not None)
        playing = bool(self.player and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState)
        if playing and (not hit or hit.song_id != self._sample_id):
            self.player.stop()
            self._reset_sample_btn()
        self.sample.setEnabled(bool(hit and hit.sample_url and QMediaPlayer))

    def _play_sample(self) -> None:
        hit = self._current()
        if not hit or not QMediaPlayer:
            return
        if self.player is None:
            self.player = QMediaPlayer(self)
            self.audio = QAudioOutput(self)
            self.player.setAudioOutput(self.audio)
            self.player.mediaStatusChanged.connect(self._sample_status)
            self.player.errorOccurred.connect(self._sample_error)
        playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        if playing and self._sample_id == hit.song_id:
            self.player.stop()
            self._reset_sample_btn()
            return
        self._sample_id = hit.song_id
        self.player.setSource(QUrl(hit.sample_url))
        self.player.play()
        self.sample.setText("Stop sample")
        set_icon(self.sample, "stop", "text")

    def _sample_status(self, status) -> None:
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._reset_sample_btn()

    def _sample_error(self, _err, msg: str) -> None:
        self._reset_sample_btn()
        self.status.setText(f"Could not play sample: {msg or 'audio stream unavailable'}")

    def add(self) -> None:
        hit = self._current()
        if not hit:
            return
        line = f"{hit.label} | usdb:{hit.song_id}"
        if self.pick_one:
            self.picked = line
            self.accept()
            return
        if self.main.download.add_lines([line]):
            self.main.toast(f"Added {hit.label}.", "ok")
        else:
            self.main.toast("That song is already in the queue.", "warn")

    def done(self, r) -> None:  # noqa: A003
        if self.player:
            self.player.stop()
        try:
            self.main.usdb_worker().results.disconnect(self._results)
        except (RuntimeError, TypeError):
            pass
        super().done(r)


class VideoRow(QFrame):
    def __init__(self, cand: dict, lyrics_end: float, tags: list[tuple[str, str]]):
        super().__init__()
        self.cand = cand
        self.setObjectName("videoRow")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 10, 12, 10)
        lay.setSpacing(12)
        img = NetImage(156, 88, 6)
        img.load(cand["thumbnail"])
        lay.addWidget(img)
        texts = QVBoxLayout()
        texts.setSpacing(4)
        texts.addWidget(label(cand["title"], "songTitle", wrap=True))
        texts.addWidget(label(f"{cand['channel'] or 'YouTube'}  ·  {fmt_duration(cand['duration'])}", "songMeta"))
        badges = QHBoxLayout()
        badges.setSpacing(6)
        d = cand["duration"] or 0
        if not d:
            badges.addWidget(badge("Length unknown", "muted"))
        elif d + 1 < lyrics_end:
            badges.addWidget(badge("Too short", "fail"))
        elif d > lyrics_end + core.AUDIO_TOO_LONG_SECONDS:
            badges.addWidget(badge("Much longer than lyrics", "warn"))
        else:
            badges.addWidget(badge("Fits lyrics", "ok"))
        for text, role in tags:
            badges.addWidget(badge(text, role))
        badges.addStretch()
        texts.addLayout(badges)
        lay.addLayout(texts, 1)


class VideoPickerDialog(Dialog):
    """Choose which YouTube video a song uses."""

    def __init__(self, main, folder: Path):
        super().__init__(main, "Choose a video", 760, 620)
        self.main, self.folder, self.vid = main, folder, None
        self.lay.addWidget(label("Choose a video", "h2"))
        self.lay.addWidget(label(f"For “{folder.name}”. Videos linked on USDB match the lyric timing best. "
                                 "Existing files stay untouched until the new video passes verification.",
                                 "hint", wrap=True))
        self.status = label("Looking for videos on YouTube…", "hint")
        self.lay.addWidget(self.status)
        self.list = QListWidget()
        self.list.setObjectName("plain")
        self.list.setSpacing(4)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.itemDoubleClicked.connect(lambda _: self._use_selected())
        self.list.itemSelectionChanged.connect(lambda: self.use_btn.setEnabled(bool(self.list.selectedItems())))
        self.lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.link = QLineEdit()
        self.link.setPlaceholderText("…or paste a YouTube link")
        self.link.returnPressed.connect(self._use_link)
        use_link = button("Use link", icon="check")
        use_link.clicked.connect(self._use_link)
        row.addWidget(self.link, 1)
        row.addWidget(use_link)
        self.lay.addLayout(row)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        self.use_btn = button("Use this video", "primary", "check")
        self.use_btn.setEnabled(False)
        self.use_btn.clicked.connect(self._use_selected)
        self.buttons(cancel, self.use_btn)
        args = main.build_args()
        args.browser_setup = None
        run_async(self, lambda: self._load(folder, args), self._loaded, self._failed)

    @staticmethod
    def _load(folder: Path, args):
        r = core._folder_result(folder)
        end = core.lyrics_end_seconds(r.txt)
        items, seen = [], set()
        for vid in dict.fromkeys(r.video_ids):
            info = core.youtube_video_info(vid, args, end)
            if info:
                info["usdb"] = True
                items.append(info)
                seen.add(vid)
        for c in core.youtube_candidates(r.search_query, args, end):
            if c["id"] not in seen:
                items.append(c)
        return end, r.video_used, set(r.bad_videos), items

    def _loaded(self, data) -> None:
        end, used, bad, items = data
        self.status.setText(f"Lyrics run to {fmt_duration(end)} · {len(items)} videos found.")
        for cand in items:
            tags = []
            if cand.get("usdb"):
                tags.append(("USDB linked", "accent"))
            if cand["id"] == used:
                tags.append(("Current", "ok"))
            if cand["id"] in bad:
                tags.append(("Rejected before", "fail"))
            row = VideoRow(cand, end, tags)
            item = QListWidgetItem()
            item.setSizeHint(QSize(100, 110))
            item.setData(Qt.UserRole, cand["id"])
            self.list.addItem(item)
            self.list.setItemWidget(item, row)

    def _failed(self, exc) -> None:
        self.status.setText(f"Couldn't search YouTube: {exc}. You can still paste a link.")

    def _use_selected(self) -> None:
        items = self.list.selectedItems()
        if items:
            self.vid = items[0].data(Qt.UserRole)
            self.accept()

    def _use_link(self) -> None:
        vid = core.youtube_id_from_url(self.link.text().strip())
        if vid:
            self.vid = vid
            self.accept()
        else:
            self.status.setText("That doesn't look like a YouTube link.")


class TimingPanel(QWidget):
    """Shift when the lyrics start (#GAP) and audition it by ear."""

    def __init__(self, main, folder: Path):
        super().__init__()
        self.main, self.folder = main, folder
        txt_path = core.main_txt(folder)
        self.has_txt = txt_path is not None
        self.txt = txt_path.read_text(encoding="utf-8", errors="replace") if txt_path else ""
        self.mp3 = folder / f"{txt_path.stem}.mp3" if txt_path else None
        self.first_line = (core.lyrics_text(self.txt).split("\n") or [""])[0]
        self.player = None
        self._pending: int | None = None
        self._loaded_url: QUrl | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 14, 4, 4)
        lay.setSpacing(12)
        lay.addWidget(label("Adjust #GAP if lyrics appear too early or too late.", "hint", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(label("Lyrics start", "sectionTitle"))
        self.spin = QSpinBox()
        self.spin.setRange(0, 900000)
        self.spin.setSingleStep(100)
        self.spin.setSuffix(" ms")
        self.spin.setValue(int(core.gap_ms(self.txt)))
        self.spin.setMinimumWidth(130)
        self.spin.setEnabled(self.has_txt)
        row.addWidget(self.spin)
        for delta in (-500, -100, 100, 500):
            b = button(f"{delta:+d}", "secondary")
            b.setMinimumWidth(62)
            b.setEnabled(self.has_txt)
            b.clicked.connect(lambda _=False, d=delta: self.spin.setValue(self.spin.value() + d))
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        prow = QHBoxLayout()
        self.play_btn = button("Play 3 s before first line", "secondary", "play")
        self.play_btn.clicked.connect(self._toggle_play)
        self.play_btn.setEnabled(bool(QMediaPlayer and self.mp3 and self.mp3.exists()))
        prow.addWidget(self.play_btn)
        prow.addStretch()
        lay.addLayout(prow)
        self.countdown = label("" if self.has_txt else "No lyrics .txt file found in this folder.",
                               "sectionTitle" if self.has_txt else "errorHint", wrap=True)
        self.countdown.setMinimumHeight(44)
        lay.addWidget(self.countdown)
        lay.addStretch()
        brow = QHBoxLayout()
        meta = core.load_meta(folder)
        self.reset_btn = button("Reset to original", icon="repair")
        self.reset_btn.setEnabled(self.has_txt and meta.get("original_gap") is not None)
        self.reset_btn.clicked.connect(self._reset)
        self.save_btn = button("Save timing", "primary", "check")
        self.save_btn.setEnabled(self.has_txt)
        self.save_btn.clicked.connect(self._save)
        brow.addWidget(self.reset_btn)
        brow.addStretch()
        brow.addWidget(self.save_btn)
        lay.addLayout(brow)
        self.timer = QTimer(self, interval=60, timeout=self._tick)

    def _toggle_play(self) -> None:
        if self.player and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.stop()
            return
        if not (QMediaPlayer and self.mp3 and self.mp3.exists()):
            return
        if self.player is None:
            self.player = QMediaPlayer(self)
            self.audio = QAudioOutput(self)
            self.player.setAudioOutput(self.audio)
            self.player.mediaStatusChanged.connect(self._status)
            self.player.errorOccurred.connect(self._error)
        self._pending = max(0, self.spin.value() - 3000)
        url = QUrl.fromLocalFile(str(self.mp3))
        self.play_btn.setText("Stop")
        set_icon(self.play_btn, "stop", "text")
        if self._loaded_url == url and self.player.mediaStatus() in (
            QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia,
            QMediaPlayer.MediaStatus.EndOfMedia,
        ):
            # Already loaded: seek directly so repeat Play->Stop->Play never hangs in Qt6.
            self._start_at_pending()
        else:
            self._loaded_url = url
            self.player.setSource(url)

    def _start_at_pending(self) -> None:
        if self.player and self._pending is not None:
            self.player.setPosition(self._pending)
            self._pending = None
            self.player.play()
            self.timer.start()

    def _status(self, status) -> None:
        if status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
            self._start_at_pending()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.stop()

    def _error(self, _err, msg: str) -> None:
        self.stop()
        self.countdown.setText(f"Could not play audio: {msg or 'unreadable file'}")

    def _tick(self) -> None:
        if not self.player:
            self.stop()
            return
        left = (self.spin.value() - self.player.position()) / 1000
        if left > 0:
            self.countdown.setText(f"First line in {left:.1f} s  —  “{self.first_line}”")
        elif left > -5:
            self.countdown.setText(f"Now  —  “{self.first_line}”")
        else:
            self.stop()

    def stop(self) -> None:
        self.timer.stop()
        self._pending = None
        if self.player:
            self.player.stop()
        self.play_btn.setText("Play 3 s before first line")
        set_icon(self.play_btn, "play", "text")
        if self.has_txt:
            self.countdown.setText("")

    def _save(self) -> None:
        try:
            core.save_gap(self.folder, self.spin.value())
        except OSError as exc:
            self.main.toast(f"Could not save timing: {exc}", "fail")
            return
        self.reset_btn.setEnabled(True)
        self.main.toast(f"Saved: lyrics start at {self.spin.value() / 1000:.2f} s.", "ok")
        self.main.library.refresh_folder(self.folder)

    def _reset(self) -> None:
        try:
            original = core.reset_gap(self.folder)
        except OSError as exc:
            self.main.toast(f"Could not reset timing: {exc}", "fail")
            return
        if original is not None:
            self.spin.setValue(int(original))
            self.reset_btn.setEnabled(False)
            self.main.toast("Timing reset to USDB's original.", "ok")


class SongDetailsDialog(Dialog):
    def __init__(self, main, folder: Path):
        super().__init__(main, folder.name, 880, 660)
        self.main, self.folder = main, folder
        txt_path = core.main_txt(folder)
        txt = txt_path.read_text(encoding="utf-8", errors="replace") if txt_path else ""
        headers, meta = core.read_headers(txt), core.load_meta(folder)
        base = txt_path.stem if txt_path else folder.name
        problems = core.check_song_folder_cached(folder, main.build_args())

        top = QHBoxLayout()
        top.setSpacing(18)
        cover = NetImage(136, 136, 8)
        cover_file = core.find_cover(folder, base, txt)
        if cover_file:
            cover.set_pixmap(QPixmap(str(cover_file)))
        top.addWidget(cover, 0, Qt.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(6)
        info.addWidget(label(headers.get("TITLE", folder.name), "h1", wrap=True))
        info.addWidget(label(headers.get("ARTIST", ""), "subtitle"))
        chips = QHBoxLayout()
        chips.setSpacing(6)
        for key in ("LANGUAGE", "YEAR", "GENRE", "EDITION"):
            if headers.get(key):
                chips.addWidget(badge(headers[key][:40], "muted"))
        chips.addStretch()
        info.addLayout(chips)
        errors = [p for p in problems if p.severity == "error"]
        if errors:
            info.addWidget(label("; ".join(map(str, errors)), "errorHint", wrap=True))
        elif meta.get("video_from_search") and not meta.get("video_chosen_by_user"):
            info.addWidget(label("Video came from YouTube search — verify sync in the Timing tab.",
                                 "warnHint", wrap=True))
        else:
            info.addWidget(label("Lyrics, audio and video verified OK.", "okHint"))
        links = QHBoxLayout()
        links.setSpacing(6)
        play = button("Play", "primary", "play")
        play.clicked.connect(lambda: main.library.play(folder))
        links.addWidget(play)
        f_btn = button("Open folder", icon="folder")
        f_btn.clicked.connect(lambda: open_path(folder))
        links.addWidget(f_btn)
        if meta.get("usdb_id"):
            u = button("USDB", icon="external")
            u.clicked.connect(lambda: open_url(USDB_DETAIL.format(meta["usdb_id"])))
            links.addWidget(u)
        if meta.get("video_used"):
            y = button("YouTube", icon="external")
            y.clicked.connect(lambda: open_url(f"https://www.youtube.com/watch?v={meta['video_used']}"))
            links.addWidget(y)
        links.addStretch()
        info.addLayout(links)
        top.addLayout(info, 1)
        self.lay.addLayout(top)
        self.lay.addWidget(divider())

        tabs = QTabWidget()
        lyrics = QPlainTextEdit(core.lyrics_text(txt) or "(no lyrics)")
        lyrics.setObjectName("lyrics")
        lyrics.setReadOnly(True)
        tabs.addTab(lyrics, make_icon("text", "muted"), "Lyrics")
        self.timing = TimingPanel(main, folder)
        tabs.addTab(self.timing, make_icon("clock", "muted"), "Timing")
        self._file_labels: dict[str, QLabel] = {}
        tabs.addTab(self._files_tab(folder, base, txt, meta), make_icon("folder", "muted"), "Files")
        self.lay.addWidget(tabs, 1)

        choose = button("Choose video…", icon="film")
        choose.clicked.connect(lambda: self._then(main.choose_video, folder))
        refetch = button("Re-fetch lyrics", icon="text",
                         tip="Download lyrics from USDB again (keeps audio, video and timing)")
        refetch.clicked.connect(lambda: self._then(main.start_refetch, folder))
        only_cover = bool(problems) and all(p.kind in ("cover", "headers") and p.severity != "error"
                                            for p in problems)
        repair = button("Add cover" if only_cover else "Repair", icon="image" if only_cover else "repair")
        repair.setVisible(bool(problems))
        repair.clicked.connect(lambda: self._then(main.start_repair, [str(folder)]))
        delete = button("Delete song", "danger", "trash")
        delete.clicked.connect(lambda: self._then(main.library.delete, str(folder)))
        close = button("Close", "primary")
        close.clicked.connect(self.accept)
        self.buttons(delete, close, left=(choose, refetch, repair))
        busy = main.job is not None
        for b in (choose, refetch, repair):
            b.setEnabled(not busy)
            if busy:
                b.setToolTip("Wait for the current job to finish")

        # Probe media durations asynchronously so opening details stays instant.
        run_async(self, lambda: self._probe_durations(folder, base), self._apply_durations)

    def _files_tab(self, folder: Path, base: str, txt: str, meta: dict) -> QWidget:
        w = QWidget()
        grid = QGridLayout(w)
        grid.setContentsMargins(4, 14, 4, 4)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        rows = []
        for ext, name in ((".txt", "Lyrics"), (".mp3", "Audio"), (".mp4", "Video")):
            f = folder / f"{base}{ext}"
            if f.exists():
                try:
                    sz = fmt_size(f.stat().st_size)
                except OSError:
                    sz = "?"
                rows.append((name, f"{f.name}  ·  {sz}", ext))
            else:
                rows.append((name, "missing", ""))
        cover = core.find_cover(folder, base, txt)
        rows.append(("Cover", cover.name if cover else "none", ""))
        rows.append(("Lyrics start", f"{core.gap_ms(txt) / 1000:.2f} s", ""))
        rows.append(("Lyrics end", fmt_duration(core.lyrics_end_seconds(txt)), ""))
        rows.append(("Volume levelled", "Yes" if meta.get("normalized") else "No", ""))
        if meta.get("added"):
            rows.append(("Added", meta["added"].replace("T", " "), ""))
        if meta.get("bad_videos"):
            rows.append(("Rejected videos", str(len(meta["bad_videos"])), ""))
        for i, (k, v, ext) in enumerate(rows):
            grid.addWidget(label(k, "hint"), i, 0, Qt.AlignTop)
            val = label(v, "mono" if ext or k in ("Lyrics start", "Lyrics end", "Added") else None, wrap=True)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(val, i, 1)
            if ext in (".mp3", ".mp4"):
                self._file_labels[ext] = val
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(len(rows), 1)
        return w

    @staticmethod
    def _probe_durations(folder: Path, base: str) -> dict[str, float]:
        out: dict[str, float] = {}
        for ext in (".mp3", ".mp4"):
            f = folder / f"{base}{ext}"
            if f.exists():
                out[ext] = core.media_seconds(f)
        return out

    def _apply_durations(self, durations: dict[str, float]) -> None:
        for ext, secs in durations.items():
            lbl = self._file_labels.get(ext)
            if lbl and secs > 0:
                lbl.setText(f"{lbl.text()}  ·  {fmt_duration(secs)}")

    def _then(self, fn, arg) -> None:
        self.accept()
        fn(arg)

    def done(self, r) -> None:  # noqa: A003
        self.timing.stop()
        super().done(r)


class DiagnosticsDialog(Dialog):
    def __init__(self, main):
        super().__init__(main, "Diagnostics", 760, 600)
        self.main = main
        self.checks: list = []
        self.lay.addWidget(label("Diagnostics", "h2"))
        self.lay.addWidget(label("Checks everything Karaoke Studio needs. Warnings and failures include next steps.",
                                 "hint", wrap=True))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["", "Check", "Result"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(True)
        self.table.setColumnWidth(0, 32)
        self.table.setColumnWidth(1, 200)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.lay.addWidget(self.table, 1)
        self.status = label("Running checks…", "hint")
        self.lay.addWidget(self.status)
        self.login_btn = button("Test USDB login", icon="key",
                                tip="Opens USDB in an isolated hidden browser to verify login")
        self.login_btn.clicked.connect(lambda: self.run(True))
        copy = button("Copy report", icon="copy")
        copy.clicked.connect(self._copy)
        logs = button("Open log folder", icon="folder")
        logs.clicked.connect(lambda: open_path(core.log_dir()))
        close = button("Close", "primary")
        close.clicked.connect(self.accept)
        self.buttons(close, left=(self.login_btn, copy, logs))
        self.run(False)

    def run(self, test_login: bool) -> None:
        self.login_btn.setEnabled(False)
        self.status.setText("Running checks… (YouTube and login checks take a few seconds)")
        args = self.main.build_args()
        run_async(self, lambda: core.run_diagnostics(args, test_login=test_login), self._show, self._failed)

    def _show(self, checks) -> None:
        self.checks = checks
        self.login_btn.setEnabled(True)
        self.table.setRowCount(0)
        roles = {"ok": ("check", "ok"), "warn": ("alert", "warn"), "fail": ("x", "fail"), "info": ("info", "muted")}
        for c in checks:
            r = self.table.rowCount()
            self.table.insertRow(r)
            name_, role = roles.get(c.status, ("info", "muted"))
            ic = QTableWidgetItem()
            ic.setIcon(make_icon(name_, role, 15))
            self.table.setItem(r, 0, ic)
            self.table.setItem(r, 1, QTableWidgetItem(c.name))
            text = c.detail + (f"\n→ {c.hint}" if c.hint and c.status in ("warn", "fail") else "")
            item = QTableWidgetItem(text)
            if c.status in ("warn", "fail"):
                item.setForeground(QColor(C["WARN"] if c.status == "warn" else C["FAIL"]))
            self.table.setItem(r, 2, item)
        self.table.resizeRowsToContents()
        bad = sum(c.status == "fail" for c in checks)
        warn = sum(c.status == "warn" for c in checks)
        self.status.setText("Everything looks good." if not (bad or warn) else
                            f"{bad} problem{'s' * (bad != 1)}, {warn} warning{'s' * (warn != 1)}.")

    def _failed(self, exc) -> None:
        self.login_btn.setEnabled(True)
        self.status.setText(f"The checks failed: {exc}")

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(core.format_diagnostics(self.checks))
        self.main.toast("Diagnostics copied to clipboard.", "ok")


class SetupWizard(Dialog):
    """First start: check requirements, pick browser, choose library folder."""

    def __init__(self, main):
        super().__init__(main, "Welcome to Karaoke Studio", 600, 560)
        self.main = main
        self.lay.addWidget(label("Welcome to Karaoke Studio", "h1"))
        self.lay.addWidget(label("Check your environment, USDB browser login, and library folder.", "subtitle"))
        self.lay.addWidget(divider())

        self.lay.addWidget(label("1. REQUIREMENTS", "sectionHeader"))
        self.req_box = QVBoxLayout()
        self.req_box.setSpacing(6)
        self.lay.addLayout(self.req_box)
        self.lay.addWidget(divider())

        self.lay.addWidget(label("2. USDB LOGIN", "sectionHeader"))
        self.lay.addWidget(label("Log in on usdb.animux.de in your regular browser, then click Refresh.",
                                 "hint", wrap=True))
        brow = QHBoxLayout()
        brow.setSpacing(8)
        self.browser = QComboBox()
        brow.addWidget(self.browser, 1)
        again = button("Refresh", icon="repair")
        again.clicked.connect(self._fill_browsers)
        brow.addWidget(again)
        site = button("Open USDB", icon="external")
        site.clicked.connect(lambda: open_url("https://usdb.animux.de/"))
        brow.addWidget(site)
        self.lay.addLayout(brow)
        self.lay.addWidget(divider())

        self.lay.addWidget(label("3. LIBRARY FOLDER", "sectionHeader"))
        frow = QHBoxLayout()
        frow.setSpacing(8)
        self.folder = QLineEdit(main.settings.output.text())
        frow.addWidget(self.folder, 1)
        pick = button("Browse…", icon="folder")
        pick.clicked.connect(self._browse)
        frow.addWidget(pick)
        self.lay.addLayout(frow)
        self.lay.addStretch()

        skip = button("Skip")
        skip.clicked.connect(self.reject)
        done = button("Finish setup", "primary", "check")
        done.clicked.connect(self._finish)
        self.buttons(skip, done)
        self._requirements()
        self._fill_browsers()

    def _requirements(self) -> None:
        items = [
            ("ffmpeg & ffprobe", bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), core.FFMPEG_HELP),
            ("JavaScript runtime (Deno or Node.js)", any(shutil.which(n) for n in ("deno", "node", "bun")),
             "Recommended for reliable YouTube downloads: install Deno (deno.com) or Node.js."),
        ]
        for name, ok, hint in items:
            row = QHBoxLayout()
            row.setSpacing(8)
            ic = QLabel()
            set_pixmap_icon(ic, "check" if ok else "alert", "ok" if ok else "warn", 16)
            row.addWidget(ic, 0, Qt.AlignTop)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            texts.addWidget(label(name))
            if not ok:
                texts.addWidget(label(hint, "hint", wrap=True))
            row.addLayout(texts, 1)
            self.req_box.addLayout(row)

    def _fill_browsers(self) -> None:
        self.main.settings.detect_browsers_sync()
        self.browser.clear()
        s = self.main.settings.browser
        for i in range(s.count()):
            self.browser.addItem(s.itemIcon(i), s.itemText(i), s.itemData(i))
            if not s.model().item(i).isEnabled():
                self.browser.model().item(i).setEnabled(False)
        self.browser.setCurrentIndex(s.currentIndex())

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Library folder", self.folder.text())
        if path:
            self.folder.setText(path)

    def _finish(self) -> None:
        s = self.main.settings
        s.output.setText(self.folder.text().strip() or str(core.default_library_dir()))
        s.browser.setCurrentIndex(max(0, s.browser.findData(self.browser.currentData())))
        s.save()
        self.accept()


# --------------------------------------------------------------------------- #
# Download page
# --------------------------------------------------------------------------- #
class SongRow(QFrame):
    remove_requested = Signal(str)
    action_requested = Signal(str, str)        # raw, action
    replace_requested = Signal(str, str)       # raw, new line
    menu_requested = Signal(str, QPoint)

    def __init__(self, raw: str, index: int = 1, in_library: bool = False):
        super().__init__()
        self.raw = raw
        self.state = "queued"
        self.folder = ""
        self.fraction = 0.0
        self.started: float | None = None
        self._kind, self._video = "mp3", True
        self._action: str | None = None
        self._suggestions: list[tuple[int, str]] = []
        self._hint = ""
        self._in_library = in_library
        self.setObjectName("songRow")
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self.menu_requested.emit(self.raw, self.mapToGlobal(pos)))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 10, 9)
        lay.setSpacing(12)
        self.badge_slot = TrackBadge(index)
        lay.addWidget(self.badge_slot)

        texts = QVBoxLayout()
        texts.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = label("", "songTitle")
        self.artist = label("", "songArtist")
        self.lib_tag = badge("In library", "muted")
        self.lib_tag.setVisible(in_library)
        top.addWidget(self.title)
        top.addWidget(self.artist)
        top.addWidget(self.lib_tag)
        top.addStretch()
        texts.addLayout(top)
        self.detail = label("Waiting to start", "songDetail")
        texts.addWidget(self.detail)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.hide()
        texts.addWidget(self.bar)
        lay.addLayout(texts, 1)

        self.suggest_btn = button("Did you mean…", icon="search")
        self.suggest_btn.hide()
        lay.addWidget(self.suggest_btn)
        self.action_btn = button("")
        self.action_btn.hide()
        self.action_btn.clicked.connect(lambda: self.action_requested.emit(self.raw, self._action or ""))
        lay.addWidget(self.action_btn)
        self.pill = Pill("queued")
        lay.addWidget(self.pill, 0, Qt.AlignVCenter)
        self.open_btn = button("", "iconButton", "folder", "Open the song's folder")
        self.open_btn.clicked.connect(lambda: self.folder and open_path(self.folder))
        self.open_btn.hide()
        lay.addWidget(self.open_btn)
        self.more_btn = button("", "iconButton", "more", "More actions")
        self.more_btn.clicked.connect(lambda: self.menu_requested.emit(
            self.raw, self.more_btn.mapToGlobal(QPoint(0, self.more_btn.height()))))
        lay.addWidget(self.more_btn)
        self.set_raw(raw)

    def set_raw(self, raw: str) -> None:
        self.raw = raw
        artist, title = split_song(raw)
        self.title.setText(title or raw)
        self.artist.setText(artist)
        self.setToolTip(raw)

    def set_index(self, index: int) -> None:
        self.badge_slot.set_index(index)

    def set_in_library(self, present: bool) -> None:
        self._in_library = present
        self.lib_tag.setVisible(present and self.state == "queued")

    def snapshot(self) -> dict:
        """Full row state preserved across drag-reorder / move."""
        return {
            "state": self.state, "detail": self.detail.text(), "detail_tip": self.detail.toolTip(),
            "folder": self.folder, "fraction": self.fraction, "started": self.started,
            "kind": self._kind, "video": self._video, "action": self._action,
            "suggestions": list(self._suggestions), "hint": self._hint, "in_library": self._in_library,
            "bar_value": self.bar.value(),
        }

    def restore(self, snap: dict) -> None:
        self.started = snap["started"]
        self._kind, self._video = snap["kind"], snap["video"]
        self.fraction = snap["fraction"]
        self._in_library = snap["in_library"]
        self.set_state(snap["state"], snap["detail"])
        if snap["detail_tip"]:
            self.detail.setToolTip(snap["detail_tip"])
        self.bar.setValue(snap["bar_value"])
        self.folder = snap["folder"]
        self.badge_slot.set_cover(self.folder)
        self.open_btn.setVisible(bool(self.folder) and Path(self.folder).exists())
        self._apply_failure_controls(snap["action"], snap["suggestions"], snap["hint"])

    def set_state(self, state: str, detail: str | None = None) -> None:
        if state in ACTIVE_STATES and self.started is None:
            self.started = time.monotonic()
        self.state = state
        self.pill.set_state(state)
        self.badge_slot.set_state(state)
        self.lib_tag.setVisible(self._in_library and state == "queued")
        if detail is not None:
            self.detail.setText(detail)
            self.detail.setToolTip(detail)
        self.bar.setVisible(state in ("downloading", "checking"))
        if state == "checking":
            self.bar.setValue(1000)
        if state in ("queued", *ACTIVE_STATES):
            self._action = None
            self._suggestions = []
            self.action_btn.hide()
            self.suggest_btn.hide()

    def set_kind(self, kind: str, video: bool) -> None:
        self._kind, self._video = kind, video
        self.bar.setValue(0 if kind == "mp3" or not video else 500)

    def set_fraction(self, fraction: float, speed: float = 0, eta=None) -> None:
        value = fraction if not self._video else fraction * 0.5 + (0.5 if self._kind == "mp4" else 0.0)
        self.fraction = value
        self.bar.setValue(int(value * 1000))
        what = "audio" if self._kind == "mp3" else "video"
        parts = [f"Downloading {what}", f"{fraction * 100:.0f}%"]
        if speed:
            parts.append(f"{speed / 1e6:.1f} MB/s")
        if eta:
            parts.append(f"{int(eta)} s left")
        self.detail.setText("  ·  ".join(parts))

    def _apply_failure_controls(self, action: str | None, suggestions: list, hint: str) -> None:
        self._action = action if self.state == "fail" else None
        self._suggestions = list(suggestions) if self.state == "fail" else []
        self._hint = hint
        if self._action in ACTION_LABELS:
            text, ic = ACTION_LABELS[self._action]
            self.action_btn.setText(text)
            set_icon(self.action_btn, ic, "text")
            self.action_btn.show()
        else:
            self.action_btn.hide()
        if self._suggestions:
            menu = QMenu(self)
            for sid, lab_ in self._suggestions:
                act = menu.addAction(f"{lab_}   (usdb:{sid})")
                act.triggered.connect(lambda _=False, line=f"{lab_} | usdb:{sid}":
                                      self.replace_requested.emit(self.raw, line))
            self.suggest_btn.setMenu(menu)
            self.suggest_btn.show()
        else:
            self.suggest_btn.hide()

    def set_result(self, data: dict, video: bool) -> None:
        notes = data.get("notes") or []
        state = data["state"]
        elapsed = f"  ·  {fmt_duration(time.monotonic() - self.started)}" if self.started else ""
        if notes:
            detail = "; ".join(notes)
        else:
            detail = "Lyrics, MP3 and MP4 ready" if video else "Lyrics and MP3 ready"
        self.set_state(state, detail + (elapsed if state != "fail" else ""))
        self.started = None
        self.folder = data.get("folder", "")
        self.badge_slot.set_cover(self.folder)
        self.open_btn.setVisible(bool(self.folder) and Path(self.folder).exists())
        hint = data.get("hint") or ""
        if hint and state == "fail":
            self.detail.setToolTip(f"{detail}\n\nWhat to do: {hint}")
        self._apply_failure_controls(data.get("action"), data.get("suggestions") or [], hint)


class QueueListWidget(QListWidget):
    """QListWidget with safe drag-reorder (preserves item widgets) and Delete key removal."""
    reordered = Signal(str, int)     # raw, target row index
    delete_pressed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("queue")
        self.setSpacing(0)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def dropEvent(self, event):  # noqa: N802
        if event.source() is not self:
            event.ignore()
            return
        src_item = self.currentItem()
        if not src_item:
            event.ignore()
            return
        raw = src_item.data(Qt.UserRole)
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        target_item = self.itemAt(pos)
        target_idx = self.row(target_item) if target_item is not None else self.count() - 1
        event.ignore()  # handle reorder cleanly ourselves so Qt never destroys item widgets
        if raw:
            self.reordered.emit(raw, target_idx)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_pressed.emit()
            return
        super().keyPressEvent(event)


class DownloadPage(QWidget):
    start_requested = Signal()
    stop_requested = Signal()
    queue_changed = Signal()

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.setObjectName("page")
        self.rows: dict[str, SongRow] = {}
        self.items: dict[str, QListWidgetItem] = {}
        self._log_entries: list[tuple[int, str]] = []
        self._last_removed: list[tuple[int, str]] = []
        self._running = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(28, 24, 28, 16)
        root.setSpacing(14)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label("Download", "h1"))
        titles.addWidget(label("Fetch UltraStar lyrics from USDB and verified audio/video from YouTube.", "subtitle"))
        head.addLayout(titles, 1)
        self.count_label = label("", "statLabel")
        head.addWidget(self.count_label, 0, Qt.AlignBottom)
        root.addLayout(head)

        add_panel, ac = card((14, 12, 14, 12), 10)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.input = QLineEdit()
        self.input.setPlaceholderText("Artist - Title   (optional: | usdb:12345  or  | YouTube URL)")
        self.input.returnPressed.connect(self._add_from_input)
        row.addWidget(self.input, 1)
        add = button("Add", "primary", "plus")
        add.clicked.connect(self._add_from_input)
        row.addWidget(add)
        ac.addLayout(row)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        search = button("Search USDB", icon="search", tip="Find the exact song and version on USDB")
        search.clicked.connect(lambda: main.open_search())
        paste = button("Paste list", icon="paste")
        paste.clicked.connect(self._paste)
        playlist = button("Playlist", icon="playlist", tip="Import a YouTube playlist")
        playlist.clicked.connect(self._playlist)
        file_btn = QToolButton()
        file_btn.setObjectName("secondary")
        file_btn.setText("File")
        file_btn.setCursor(Qt.PointingHandCursor)
        file_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        set_icon(file_btn, "import", "text")
        file_btn.setPopupMode(QToolButton.InstantPopup)
        fmenu = QMenu(file_btn)
        themed_action(fmenu, "import", "Import song list (.txt)…", self._import)
        themed_action(fmenu, "export", "Export queue…", self._export)
        themed_action(fmenu, "export", "Export failed songs…", self._export_failed)
        file_btn.setMenu(fmenu)

        self.retry_failed_btn = button("Retry failed", icon="repair")
        self.retry_failed_btn.hide()
        self.retry_failed_btn.clicked.connect(self._retry_failed)
        self.remove_sel_btn = button("Remove selected", icon="trash")
        self.remove_sel_btn.hide()
        self.remove_sel_btn.clicked.connect(self._remove_selected)
        self.clear_done = button("Clear done", icon="check")
        self.clear_done.clicked.connect(self._clear_finished)
        self.clear_all = button("Clear all", icon="x")
        self.clear_all.clicked.connect(self._clear_all)
        for b in (search, paste, playlist, file_btn):
            tools.addWidget(b)
        tools.addStretch()
        for b in (self.retry_failed_btn, self.remove_sel_btn, self.clear_done, self.clear_all):
            tools.addWidget(b)
        ac.addLayout(tools)
        root.addWidget(add_panel)

        # Queue filter strip (shown when queue has items)
        self.filter_bar = QWidget()
        fb = QHBoxLayout(self.filter_bar)
        fb.setContentsMargins(0, 0, 0, 0)
        fb.setSpacing(6)
        self.q_filters = QButtonGroup(self)
        for i, name in enumerate(("All", "Queued", "Done", "Failed")):
            ch = button(name, "chip")
            ch.setCheckable(True)
            ch.setChecked(i == 0)
            self.q_filters.addButton(ch, i)
            fb.addWidget(ch)
        self.q_filters.idClicked.connect(lambda _: self._apply_filter())
        fb.addStretch()
        self.q_search = QLineEdit()
        self.q_search.setPlaceholderText("Filter queue…")
        self.q_search.setMaximumWidth(220)
        self.q_search.textChanged.connect(self._apply_filter)
        fb.addWidget(self.q_search)
        self.filter_bar.hide()
        root.addWidget(self.filter_bar)

        self.stack = QStackedWidget()
        empty = QFrame()
        empty.setObjectName("queueBox")
        el = QVBoxLayout(empty)
        el.setSpacing(10)
        el.addStretch()
        big = QLabel()
        set_pixmap_icon(big, "music", "muted", 40)
        big.setAlignment(Qt.AlignCenter)
        el.addWidget(big)
        msg = label("Queue is empty", "sectionTitle")
        msg.setAlignment(Qt.AlignCenter)
        el.addWidget(msg)
        sub = label("Type Artist - Title above, drop a .txt file anywhere, or start from one of these:", "hint")
        sub.setAlignment(Qt.AlignCenter)
        el.addWidget(sub)
        ctas = QHBoxLayout()
        ctas.setSpacing(8)
        ctas.addStretch()
        e_search = button("Search USDB", "primary", "search")
        e_search.clicked.connect(lambda: main.open_search())
        e_paste = button("Paste list", icon="paste")
        e_paste.clicked.connect(self._paste)
        e_import = button("Import .txt", icon="import")
        e_import.clicked.connect(self._import)
        for b in (e_search, e_paste, e_import):
            ctas.addWidget(b)
        ctas.addStretch()
        el.addLayout(ctas)
        el.addStretch()

        queue_box = QFrame()
        queue_box.setObjectName("queueBox")
        ql = QVBoxLayout(queue_box)
        ql.setContentsMargins(0, 0, 0, 0)
        self.queue = QueueListWidget()
        self.queue.reordered.connect(self.move_to)
        self.queue.delete_pressed.connect(self._remove_selected)
        self.queue.itemSelectionChanged.connect(self._selection_changed)
        ql.addWidget(self.queue)

        self.stack.addWidget(empty)
        self.stack.addWidget(queue_box)
        root.addWidget(self.stack, 1)

        # Collapsible console drawer
        self.log_box = QFrame()
        self.log_box.setObjectName("panel")
        ll = QVBoxLayout(self.log_box)
        ll.setContentsMargins(10, 8, 10, 8)
        ll.setSpacing(6)
        lh = QHBoxLayout()
        lh.setSpacing(6)
        lh.addWidget(label("CONSOLE", "sectionHeader"))
        self.debug_toggle = button("Debug", "chip", tip="Include DEBUG log lines in the console")
        self.debug_toggle.setCheckable(True)
        self.debug_toggle.toggled.connect(self._rerender_log)
        lh.addWidget(self.debug_toggle)
        lh.addStretch()
        copy_log = button("Copy", "linkButton", "copy", role="muted")
        copy_log.clicked.connect(self._copy_log)
        open_log = button("Open log file", "linkButton", "external", role="muted")
        open_log.clicked.connect(lambda: open_path(core.LOG_FILE or core.log_dir()))
        clear_log = button("Clear", "linkButton", "x", role="muted")
        clear_log.clicked.connect(self.clear_log)
        for b in (copy_log, open_log, clear_log):
            lh.addWidget(b)
        ll.addLayout(lh)
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(4000)
        self.log.setFixedHeight(160)
        ll.addWidget(self.log)
        self.log_box.hide()
        root.addWidget(self.log_box)

        outer.addWidget(body, 1)

        # Studio transport dock
        dock = QFrame()
        dock.setObjectName("dock")
        dl = QHBoxLayout(dock)
        dl.setContentsMargins(28, 12, 28, 12)
        dl.setSpacing(14)
        status = QVBoxLayout()
        status.setSpacing(6)
        top = QHBoxLayout()
        self.status = label("Ready", "sectionTitle")
        top.addWidget(self.status)
        top.addStretch()
        self.speed = label("", "statLabel")
        top.addWidget(self.speed)
        self.log_toggle = button("Log", "linkButton", "terminal", role="muted")
        self.log_toggle.clicked.connect(self._toggle_log)
        top.addWidget(self.log_toggle)
        status.addLayout(top)
        self.overall = QProgressBar()
        self.overall.setObjectName("overallBar")
        self.overall.setRange(0, 1000)
        self.overall.setTextVisible(False)
        status.addWidget(self.overall)
        dl.addLayout(status, 1)
        self.stop_btn = button("Stop", "danger", "stop", "Stop after the current step (Esc)")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_requested)
        dl.addWidget(self.stop_btn)
        self.start_btn = button("Start", "startBtn", "play", "Download waiting songs (Ctrl+Enter)")
        self.start_btn.clicked.connect(self.start_requested)
        dl.addWidget(self.start_btn)
        outer.addWidget(dock)

        self._update_counts()

    # ----- queue management
    def _library_names(self) -> set[str]:
        return {Path(k).name.lower() for k in self.main.library.cards} if hasattr(self.main, "library") else set()

    def _is_in_library(self, raw: str, lib_names: set[str]) -> bool:
        artist, title = split_song(raw)
        if not artist or not title:
            return False
        return core.safe_name(f"{artist} - {title}").lower() in lib_names

    def refresh_library_markers(self) -> None:
        lib = self._library_names()
        for raw, row in self.rows.items():
            row.set_in_library(self._is_in_library(raw, lib))

    def _reindex(self) -> None:
        for i in range(self.queue.count()):
            w = self.queue.itemWidget(self.queue.item(i))
            if isinstance(w, SongRow):
                w.set_index(i + 1)

    def add_lines(self, lines, report_problems: bool = False) -> int:
        problems: list[str] = []
        valid = {req.raw for req in core.parse_song_lines(lines, problems)}
        lib = self._library_names()
        added = 0
        for line in lines:
            raw = line.strip()
            if raw not in valid or raw in self.rows:
                continue
            self._insert(raw, self.queue.count(), in_library=self._is_in_library(raw, lib))
            added += 1
        self._reindex()
        self._update_counts()
        self._apply_filter()
        if added:
            self.queue_changed.emit()
        if report_problems and problems:
            skipped = f"Skipped {len(problems)} line{'s' * (len(problems) != 1)}: {problems[0]}"
            if len(problems) > 1:
                skipped += " …"
            prefix = f"Added {added}. " if added else ""
            self.main.toast(prefix + skipped, "warn")
        return added

    def _insert(self, raw: str, index: int, in_library: bool = False) -> SongRow:
        row = SongRow(raw, index + 1, in_library=in_library)
        row.remove_requested.connect(self.remove)
        row.action_requested.connect(self.main.row_action)
        row.replace_requested.connect(self.replace)
        row.menu_requested.connect(self.main.row_menu)
        item = QListWidgetItem()
        item.setData(Qt.UserRole, raw)
        item.setSizeHint(QSize(100, 66))
        self.queue.insertItem(index, item)
        self.queue.setItemWidget(item, row)
        self.rows[raw], self.items[raw] = row, item
        return row

    def remove(self, raw: str, emit_change: bool = True, allow_undo: bool = False) -> None:
        if raw in self.rows and self.rows[raw].state not in ACTIVE_STATES:
            idx = self.queue.row(self.items[raw])
            self.items.pop(raw)
            self.rows.pop(raw)
            self.queue.takeItem(idx)
            self._reindex()
            self._update_counts()
            if emit_change:
                self.queue_changed.emit()
            if allow_undo:
                self._last_removed = [(idx, raw)]
                self.main.toast(f"Removed {split_song(raw)[1] or raw}.", "info",
                                action_label="Undo", action_fn=self._undo_remove)

    def _undo_remove(self) -> None:
        if not self._last_removed:
            return
        lib = self._library_names()
        for idx, raw in sorted(self._last_removed):
            if raw not in self.rows:
                self._insert(raw, min(idx, self.queue.count()), in_library=self._is_in_library(raw, lib))
        self._last_removed = []
        self._reindex()
        self._update_counts()
        self._apply_filter()
        self.queue_changed.emit()

    def replace(self, old: str, new: str) -> None:
        """Swap a song for a corrected line (keeps its place in the queue)."""
        new = new.strip()
        if old not in self.rows or not new or self.rows[old].state in ACTIVE_STATES:
            return
        if new in self.rows and new != old:
            self.main.toast("That song is already in the queue.", "warn")
            return
        index = self.queue.row(self.items[old])
        self.remove(old, emit_change=False)
        self._insert(new, index, in_library=self._is_in_library(new, self._library_names()))
        self._reindex()
        self._update_counts()
        self._apply_filter()
        self.queue_changed.emit()

    def move_to(self, raw: str, new: int) -> None:
        if raw not in self.rows or self.rows[raw].state in ACTIVE_STATES:
            return
        old = self.queue.row(self.items[raw])
        new = max(0, min(self.queue.count() - 1, new))
        if new == old:
            return
        snap = self.rows[raw].snapshot()
        self.queue.takeItem(old)
        self.rows.pop(raw)
        self.items.pop(raw)
        fresh = self._insert(raw, new, in_library=snap["in_library"])
        fresh.restore(snap)
        self._reindex()
        self._apply_filter()
        self.queue_changed.emit()

    def move(self, raw: str, where: str) -> None:
        if raw not in self.rows:
            return
        old = self.queue.row(self.items[raw])
        new = {"up": old - 1, "down": old + 1, "top": 0, "bottom": self.queue.count() - 1}[where]
        self.move_to(raw, new)

    def lines(self) -> list[str]:
        return [self.queue.item(i).data(Qt.UserRole) for i in range(self.queue.count())]

    def pending(self) -> list[str]:
        return [raw for raw in self.lines() if self.rows[raw].state in ("queued", "fail", "stopped")]

    def set_running(self, running: bool) -> None:
        self._running = running
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.queue.setDragEnabled(not running)
        for w in (self.clear_done, self.clear_all, self.retry_failed_btn, self.remove_sel_btn):
            w.setEnabled(not running)

    def refresh_theme(self) -> None:
        for row in self.rows.values():
            row.pill.set_state(row.state)
            row.badge_slot.update()
        self._rerender_log()

    def _selection_changed(self) -> None:
        sel = [it.data(Qt.UserRole) for it in self.queue.selectedItems()
               if it.data(Qt.UserRole) in self.rows and self.rows[it.data(Qt.UserRole)].state not in ACTIVE_STATES]
        self.remove_sel_btn.setVisible(bool(sel) and not self._running)
        if sel:
            self.remove_sel_btn.setText(f"Remove ({len(sel)})")

    def _apply_filter(self) -> None:
        mode = self.q_filters.checkedId()
        q = self.q_search.text().strip().lower()
        for raw, item in self.items.items():
            row = self.rows[raw]
            ok = not q or q in raw.lower() or q in row.detail.text().lower()
            if mode == 1:
                ok = ok and row.state in ("queued", "stopped", *ACTIVE_STATES)
            elif mode == 2:
                ok = ok and row.state in ("ok", "warn")
            elif mode == 3:
                ok = ok and row.state == "fail"
            item.setHidden(not ok)

    def _update_counts(self) -> None:
        n = len(self.rows)
        done = sum(r.state in ("ok", "warn") for r in self.rows.values())
        failed = sum(r.state == "fail" for r in self.rows.values())
        parts = [f"{n} song{'s' * (n != 1)}"]
        if done:
            parts.append(f"{done} done")
        if failed:
            parts.append(f"{failed} failed")
        self.count_label.setText("  ·  ".join(parts) if n else "")
        self.stack.setCurrentIndex(1 if n else 0)
        self.filter_bar.setVisible(n > 0)
        self.retry_failed_btn.setVisible(failed > 0)
        self.clear_done.setVisible(done > 0)
        self.clear_all.setVisible(n > 0)
        self._selection_changed()
        if hasattr(self.main, "update_nav_badges"):
            self.main.update_nav_badges()

    def _add_from_input(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        problems: list[str] = []
        if not core.parse_song_lines([text], problems):
            self.main.toast(problems[0].split(": ", 1)[-1] if problems else "That isn't a song.", "warn")
            return
        if self.add_lines([text]):
            self.input.clear()
            self.queue.scrollToBottom()
            if self._running:
                self.main.toast("Queued for the next run (click Start after this batch finishes).", "info")
        else:
            self.main.toast("That song is already in the queue.", "warn")

    def _paste(self) -> None:
        dlg = PasteDialog(self.window())
        if dlg.exec():
            lines = dlg.lines()
            problems: list[str] = []
            core.parse_song_lines(lines, problems)
            n = self.add_lines(lines, report_problems=True)
            if not problems:
                self.main.toast(f"Added {n} song{'s' * (n != 1)}.", "ok" if n else "info")

    def _playlist(self) -> None:
        dlg = PlaylistDialog(self.main)
        if dlg.exec():
            lines = dlg.lines()
            problems: list[str] = []
            core.parse_song_lines(lines, problems)
            n = self.add_lines(lines, report_problems=True)
            if not problems:
                self.main.toast(f"Added {n} song{'s' * (n != 1)} from playlist.", "ok" if n else "info")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import song list", str(APP_DIR), "Text files (*.txt)")
        if path:
            self.import_file(Path(path))

    def import_file(self, path: Path) -> None:
        try:
            lines = path.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            self.main.toast(f"Couldn't read {path.name}: {exc}", "fail")
            return
        problems: list[str] = []
        core.parse_song_lines(lines, problems)
        n = self.add_lines(lines, report_problems=True)
        if not problems:
            self.main.toast(f"Imported {n} song{'s' * (n != 1)} from {path.name}.", "ok" if n else "info")

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export queue", str(Path.home() / "songs.txt"),
                                              "Text files (*.txt)")
        if path:
            try:
                core.write_text_atomic(Path(path), "\n".join(self.lines()) + "\n")
                self.main.toast(f"Saved {len(self.rows)} songs to {Path(path).name}.", "ok")
            except OSError as exc:
                self.main.toast(f"Could not save {Path(path).name}: {exc}", "fail")

    def _export_failed(self) -> None:
        failed = [raw for raw in self.lines() if self.rows[raw].state == "fail"]
        if not failed:
            self.main.toast("No failed songs in the queue.", "info")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export failed songs", str(Path.home() / "failed_songs.txt"),
                                              "Text files (*.txt)")
        if path:
            try:
                core.write_text_atomic(Path(path), "\n".join(failed) + "\n")
                self.main.toast(f"Saved {len(failed)} failed songs to {Path(path).name}.", "ok")
            except OSError as exc:
                self.main.toast(f"Could not save {Path(path).name}: {exc}", "fail")

    def _retry_failed(self) -> None:
        failed = [raw for raw in self.lines() if self.rows[raw].state == "fail"]
        if failed:
            self.main.start_download(failed)

    def _remove_selected(self) -> None:
        if self._running:
            return
        targets = [(self.queue.row(it), it.data(Qt.UserRole)) for it in self.queue.selectedItems()
                   if it.data(Qt.UserRole) in self.rows and self.rows[it.data(Qt.UserRole)].state not in ACTIVE_STATES]
        if not targets:
            return
        self._last_removed = sorted(targets)
        for _idx, raw in sorted(targets, reverse=True):
            self.remove(raw, emit_change=False)
        self.queue_changed.emit()
        n = len(targets)
        self.main.toast(f"Removed {n} song{'s' * (n != 1)}.", "info",
                        action_label="Undo", action_fn=self._undo_remove)

    def _clear_finished(self) -> None:
        targets = [(self.queue.row(self.items[r]), r) for r, row in self.rows.items() if row.state in ("ok", "warn")]
        if not targets:
            return
        self._last_removed = sorted(targets)
        for _idx, raw in sorted(targets, reverse=True):
            self.remove(raw, emit_change=False)
        self.queue_changed.emit()
        self.main.toast(f"Cleared {len(targets)} finished song{'s' * (len(targets) != 1)}.", "info",
                        action_label="Undo", action_fn=self._undo_remove)

    def _clear_all(self) -> None:
        if self.rows and QMessageBox.question(self, "Clear queue", "Remove every song from the queue?") \
                == QMessageBox.Yes:
            for raw in list(self.rows):
                self.remove(raw, emit_change=False)
            self.queue_changed.emit()

    def _toggle_log(self) -> None:
        show = not self.log_box.isVisible()
        self.log_box.setVisible(show)
        self.log_toggle.setText("Hide log" if show else "Log")

    def show_log(self) -> None:
        self.log_box.show()
        self.log_toggle.setText("Hide log")

    def clear_log(self) -> None:
        self._log_entries.clear()
        self.log.clear()

    def _copy_log(self) -> None:
        QGuiApplication.clipboard().setText(self.log.toPlainText())
        self.main.toast("Console log copied.", "ok")

    def _format_log_html(self, text: str, level: int) -> str:
        if level >= logging.ERROR:
            color = C["FAIL"]
        elif level >= logging.WARNING:
            color = C["WARN"]
        elif level < logging.INFO:
            color = C["MUTED"]
        else:
            color = C["LOG_FG"]
        safe = htmllib.escape(text).replace("\n", "<br>").replace("  ", "&nbsp;&nbsp;")
        return f'<span style="color:{color}">{safe}</span>'

    def _rerender_log(self) -> None:
        show_debug = self.debug_toggle.isChecked()
        self.log.clear()
        for level, text in self._log_entries:
            if show_debug or level >= logging.INFO:
                self.log.appendHtml(self._format_log_html(text, level))

    def append_log(self, text: str, level: int) -> None:
        self._log_entries.append((level, text))
        if len(self._log_entries) > 4000:
            self._log_entries = self._log_entries[-3500:]
        if self.debug_toggle.isChecked() or level >= logging.INFO:
            self.log.appendHtml(self._format_log_html(text, level))

    def on_event(self, event: str, data: dict, video: bool) -> None:
        row = self.rows.get(data.get("song") or "")
        if event == "song_state" and row:
            row.set_state(data["state"], data.get("detail"))
            if data.get("kind"):
                row.set_kind(data["kind"], video)
        elif event == "download_progress" and row:
            row.set_fraction(data.get("fraction", 0.0), data.get("speed") or 0, data.get("eta"))
        elif event == "song_done" and row:
            row.set_result(data, video)
            self._update_counts()
            self._apply_filter()


# --------------------------------------------------------------------------- #
# Library page
# --------------------------------------------------------------------------- #
class Thumb(QWidget):
    """Square cover-art plate. Healthy songs stay uncluttered; only warnings/errors show a corner badge."""

    def __init__(self, title: str, w: int, h: int, radius: int = 7):
        super().__init__()
        self.setFixedSize(w, h)
        self.title = title
        self.radius = radius
        self.pix: QPixmap | None = None
        self.badge_kind: str | None = None   # None | "warn" | "fail" | "checking"

    def set_pixmap(self, path: str) -> None:
        pm = QPixmap(path)
        if not pm.isNull():
            self.pix = pm.scaled(self.size() * 2, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            self.update()

    def set_badge(self, kind: str | None) -> None:
        self.badge_kind = kind
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(0, 0, self.width(), self.height())
        clip = QPainterPath()
        clip.addRoundedRect(r, self.radius, self.radius)
        p.setClipPath(clip)
        if self.pix and not self.pix.isNull():
            scaled = self.pix.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap((self.width() - scaled.width()) // 2, (self.height() - scaled.height()) // 2, scaled)
        else:
            p.fillRect(r, QColor(C["SURFACE2"]))
            # Subtle vinyl-groove ring + clean music icon (no rainbow gradient)
            cx, cy = r.center().x(), r.center().y()
            p.setPen(QPen(QColor(C["BORDER"]), 1))
            p.setBrush(Qt.NoBrush)
            rad = min(r.width(), r.height()) * 0.34
            p.drawEllipse(QRectF(cx - rad, cy - rad, rad * 2, rad * 2))
            s = max(18, int(min(r.width(), r.height()) * 0.24))
            p.drawPixmap(QRect(int(cx - s / 2), int(cy - s / 2), s, s), icon_pixmap("music", C["MUTED"], s))
        p.setClipping(False)
        p.setPen(QPen(QColor(C["BORDER"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), self.radius, self.radius)

        if self.badge_kind in ("fail", "warn"):
            color = C["FAIL"] if self.badge_kind == "fail" else C["WARN"]
            ic_name = "x" if self.badge_kind == "fail" else "alert"
            halo = QColor(C["BADGE_HALO"])
            halo.setAlpha(230)
            br = QRectF(r.width() - 28, 6, 22, 22)
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawRoundedRect(br, 6, 6)
            p.setBrush(QColor(color))
            p.drawRoundedRect(br.adjusted(2, 2, -2, -2), 4, 4)
            p.drawPixmap(QRect(int(br.x() + 5), int(br.y() + 5), 12, 12), icon_pixmap(ic_name, "#ffffff", 12))


class SongCard(QFrame):
    play = Signal(str)
    repair = Signal(str)
    open_details = Signal(str)

    W, TH = 204, 184

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder
        self.problems: list[dict] | None = None
        self.meta: dict = {}
        self.thumb_path = ""
        self.setObjectName("songCard")
        self.setFixedWidth(self.W)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self._artist, self._title = split_song(folder.name)
        self.search_text = folder.name.lower()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.thumb = Thumb(folder.name, self.W - 16, self.TH, radius=6)
        lay.addWidget(self.thumb, 0, Qt.AlignHCenter)

        meta_box = QVBoxLayout()
        meta_box.setContentsMargins(2, 2, 2, 0)
        meta_box.setSpacing(1)
        self.title_label = label("", "cardTitle")
        self.title_label.setToolTip(folder.name)
        self.artist_label = label("", "cardArtist")
        self._set_elided()
        meta_box.addWidget(self.title_label)
        meta_box.addWidget(self.artist_label)
        lay.addLayout(meta_box)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 2, 0, 0)
        actions.setSpacing(2)
        play_btn = button("", "iconButton", "play", "Play")
        play_btn.clicked.connect(lambda: self.play.emit(str(self.folder)))
        folder_btn = button("", "iconButton", "folder", "Open folder")
        folder_btn.clicked.connect(lambda: open_path(self.folder))
        self.repair_btn = button("", "iconButton", "repair", "Repair this song", role="fail")
        self.repair_btn.clicked.connect(lambda: self.repair.emit(str(self.folder)))
        self.repair_btn.hide()
        self.meta_tag = label("", "songMeta")
        info_btn = button("", "iconButton", "info", "Details, lyrics and timing")
        info_btn.clicked.connect(lambda: self.open_details.emit(str(self.folder)))
        for b in (play_btn, folder_btn, self.repair_btn):
            actions.addWidget(b)
        actions.addStretch()
        actions.addWidget(self.meta_tag)
        actions.addWidget(info_btn)
        lay.addLayout(actions)

    def _set_elided(self) -> None:
        max_w = self.W - 22
        self.title_label.setText(self.title_label.fontMetrics().elidedText(self._title or self.folder.name,
                                                                           Qt.ElideRight, max_w))
        self.artist_label.setText(self.artist_label.fontMetrics().elidedText(self._artist, Qt.ElideRight, max_w))

    def set_thumb(self, path: str) -> None:
        self.thumb_path = path
        self.thumb.set_pixmap(path)

    def errors(self) -> list[str]:
        return [p["text"] for p in self.problems or [] if p.get("severity", "error") == "error"]

    def needs_timing_check(self) -> bool:
        return bool(self.meta.get("video_from_search")) and not self.meta.get("video_chosen_by_user")

    def set_status(self, problems: list[dict], meta: dict) -> None:
        self.problems, self.meta = problems, meta
        errors = self.errors()
        warnings = [p["text"] for p in problems if p.get("severity") == "warning"]
        info = meta.get("info") or {}
        year = (info.get("year") or "")[:4]
        lang = (info.get("language") or "").split(",")[0].strip()[:3].upper()
        self.meta_tag.setText(" · ".join(x for x in (lang, year) if x))
        if errors:
            self.thumb.set_badge("fail")
            self.setToolTip("Problems:\n• " + "\n• ".join(errors))
        elif self.needs_timing_check():
            self.thumb.set_badge("warn")
            self.setToolTip("OK, but the video came from YouTube search — verify #GAP timing.")
        else:
            self.thumb.set_badge(None)
            self.setToolTip("Verified OK" + ("\nNote: " + "; ".join(warnings) if warnings else ""))
        self.repair_btn.setVisible(bool(errors))
        self.meta_tag.setVisible(not errors)

    def sort_key(self, mode: str):
        info = self.meta.get("info") or {}
        if mode == "title":
            return (info.get("title") or self._title).lower()
        if mode == "added":
            added = self.meta.get("added")
            if not added:
                try:
                    added = datetime.fromtimestamp(self.folder.stat().st_mtime).isoformat()
                except OSError:
                    added = ""
            return "".join(chr(0x10FFFF - ord(c)) for c in added)
        if mode == "problems":
            return (0 if self.errors() else 1 if self.needs_timing_check() else 2, self.folder.name.lower())
        return ((info.get("artist") or self._artist).lower(), (info.get("title") or self._title).lower())

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.open_details.emit(str(self.folder))
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.open_details.emit(str(self.folder))
            return
        super().keyPressEvent(event)


class LibraryListRow(QFrame):
    """High-density scannable row for Library List view."""

    def __init__(self, card_: SongCard):
        super().__init__()
        self.card = card_
        self.setObjectName("libListRow")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 7, 10, 7)
        lay.setSpacing(12)
        self.thumb = Thumb(card_.folder.name, 40, 40, radius=5)
        if card_.thumb_path:
            self.thumb.set_pixmap(card_.thumb_path)
        lay.addWidget(self.thumb)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(label(card_._title or card_.folder.name, "songTitle"))
        texts.addWidget(label(card_._artist, "songArtist"))
        lay.addLayout(texts, 1)
        self.meta_lbl = label("", "songMeta")
        lay.addWidget(self.meta_lbl)
        self.pill = Pill("ok")
        lay.addWidget(self.pill)
        play_btn = button("", "iconButton", "play", "Play")
        play_btn.clicked.connect(lambda: card_.play.emit(str(card_.folder)))
        folder_btn = button("", "iconButton", "folder", "Open folder")
        folder_btn.clicked.connect(lambda: open_path(card_.folder))
        self.repair_btn = button("", "iconButton", "repair", "Repair", role="fail")
        self.repair_btn.clicked.connect(lambda: card_.repair.emit(str(card_.folder)))
        self.repair_btn.hide()
        info_btn = button("", "iconButton", "info", "Details")
        info_btn.clicked.connect(lambda: card_.open_details.emit(str(card_.folder)))
        for b in (play_btn, folder_btn, self.repair_btn, info_btn):
            lay.addWidget(b)
        self.sync()

    def sync(self) -> None:
        info = self.card.meta.get("info") or {}
        parts = [x for x in ((info.get("language") or "").split(",")[0].strip(), (info.get("year") or "")[:4]) if x]
        self.meta_lbl.setText("  ·  ".join(parts))
        errors = self.card.errors()
        if errors:
            self.pill.set_state("fail")
            self.repair_btn.show()
        elif self.card.needs_timing_check():
            self.pill.set_state("warn")
            self.repair_btn.hide()
        else:
            self.pill.set_state("ok")
            self.repair_btn.hide()
        if self.card.thumb_path:
            self.thumb.set_pixmap(self.card.thumb_path)

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.card.open_details.emit(str(self.card.folder))
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.card.open_details.emit(str(self.card.folder))
            return
        super().keyPressEvent(event)


class LibraryPage(QWidget):
    repair_requested = Signal(list)

    def __init__(self, main):
        super().__init__()
        self.setObjectName("page")
        self.main = main
        self.cards: dict[str, SongCard] = {}
        self._list_rows: dict[str, LibraryListRow] = {}
        self.check_thread: QThread | None = None
        self.check_job: CheckJob | None = None
        self._retiring_checks: list[tuple[QThread, CheckJob]] = []
        self._cached_size: int | None = None
        self._view_mode = main.qs.value("library_view", "grid")
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self.thumb_signals = ThumbSignals()
        self.thumb_signals.ready.connect(self._thumb_ready)

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 16)
        root.setSpacing(12)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label("Library", "h1"))
        self.stats = label("", "statLabel")
        titles.addWidget(self.stats)
        head.addLayout(titles, 1)
        open_btn = button("Open folder", icon="folder")
        open_btn.clicked.connect(lambda: open_path(self.main.output_dir()))
        self.check_btn = button("Check all", icon="search", tip="Re-verify every song file")
        self.check_btn.clicked.connect(lambda: self.refresh(force=True))
        self.repair_btn = button("Repair problems", "primary", "repair")
        self.repair_btn.clicked.connect(self._repair_all)
        more = QToolButton()
        more.setObjectName("secondary")
        more.setCursor(Qt.PointingHandCursor)
        set_icon(more, "more", "text")
        more.setToolTip("More library actions")
        more.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(more)
        themed_action(menu, "image", "Add missing covers", self._add_covers)
        themed_action(menu, "volume", "Even out volume of every song", self._normalize_all)
        menu.addSeparator()
        themed_action(menu, "text", "Open download report", self._open_report)
        more.setMenu(menu)
        for b in (open_btn, self.check_btn, self.repair_btn, more):
            head.addWidget(b, 0, Qt.AlignBottom)
        root.addLayout(head)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search songs or artists   (Ctrl+F)")
        set_icon(self.search.addAction(make_icon("search", "muted"), QLineEdit.LeadingPosition), "search", "muted")
        self.search.textChanged.connect(self._filter)
        bar.addWidget(self.search, 1)
        self.filters = QButtonGroup(self)
        for i, name in enumerate(("All", "Problems", "Check timing")):
            chip = button(name, "chip")
            chip.setCheckable(True)
            chip.setChecked(i == 0)
            self.filters.addButton(chip, i)
            bar.addWidget(chip)
        self.filters.idClicked.connect(lambda _: self._filter())
        self.language = QComboBox()
        self.language.addItem("All languages", "")
        self.language.currentIndexChanged.connect(self._filter)
        bar.addWidget(self.language)
        self.sort = QComboBox()
        for text, key in (("Artist A–Z", "artist"), ("Title A–Z", "title"), ("Recently added", "added"),
                          ("Problems first", "problems")):
            self.sort.addItem(text, key)
        self.sort.setCurrentIndex(max(0, self.sort.findData(main.qs.value("library_sort", "artist"))))
        self.sort.currentIndexChanged.connect(self._resort)
        bar.addWidget(self.sort)

        # Grid / List segmented toggle
        view_seg = QFrame()
        view_seg.setObjectName("themeSeg")
        vsl = QHBoxLayout(view_seg)
        vsl.setContentsMargins(2, 2, 2, 2)
        vsl.setSpacing(2)
        self.view_group = QButtonGroup(self)
        for idx, (mode_key, ic, tip) in enumerate((("grid", "grid", "Cover grid view"),
                                                   ("list", "list", "Compact list view"))):
            vb = button("", "segBtn", ic, tip, role="muted")
            vb.setCheckable(True)
            vb.setChecked(self._view_mode == mode_key)
            self.view_group.addButton(vb, idx)
            vsl.addWidget(vb)
        self.view_group.idClicked.connect(self._switch_view)
        bar.addWidget(view_seg)
        root.addLayout(bar)

        # Grid view
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.grid_host = QWidget()
        self.flow = FlowLayout(self.grid_host, spacing=14)
        self.flow.setContentsMargins(2, 4, 2, 16)
        self.scroll.setWidget(self.grid_host)

        # Compact List view
        self.list_scroll = QScrollArea()
        self.list_scroll.setWidgetResizable(True)
        list_wrap = QFrame()
        list_wrap.setObjectName("queueBox")
        self.list_lay = QVBoxLayout(list_wrap)
        self.list_lay.setContentsMargins(0, 0, 0, 0)
        self.list_lay.setSpacing(0)
        self.list_lay.addStretch()
        self.list_scroll.setWidget(list_wrap)

        self.view_stack = QStackedWidget()
        self.view_stack.addWidget(self.scroll)
        self.view_stack.addWidget(self.list_scroll)
        self.view_stack.setCurrentIndex(1 if self._view_mode == "list" else 0)
        root.addWidget(self.view_stack, 1)

        # Actionable empty state
        self.empty = QFrame()
        self.empty.setObjectName("queueBox")
        el = QVBoxLayout(self.empty)
        el.setSpacing(10)
        el.addStretch()
        e_ic = QLabel()
        set_pixmap_icon(e_ic, "library", "muted", 38)
        e_ic.setAlignment(Qt.AlignCenter)
        el.addWidget(e_ic)
        el.addWidget(label("Your library is empty", "sectionTitle"), 0, Qt.AlignCenter)
        el.addWidget(label("Download songs on the Download page to build your UltraStar library.", "hint"),
                     0, Qt.AlignCenter)
        go_dl = button("Go to Download", "primary", "download")
        go_dl.clicked.connect(lambda: main.nav.button(0).click())
        el.addWidget(go_dl, 0, Qt.AlignCenter)
        el.addStretch()
        root.addWidget(self.empty, 1)
        self.empty.hide()

        # Actionable no-match state
        self.no_match = QFrame()
        self.no_match.setObjectName("queueBox")
        nl = QVBoxLayout(self.no_match)
        nl.setSpacing(10)
        nl.addStretch()
        nl.addWidget(label("No songs match your current filters", "sectionTitle"), 0, Qt.AlignCenter)
        clear_f = button("Clear filters", icon="x")
        clear_f.clicked.connect(self._clear_filters)
        nl.addWidget(clear_f, 0, Qt.AlignCenter)
        nl.addStretch()
        root.addWidget(self.no_match, 1)
        self.no_match.hide()

    def _switch_view(self, idx: int) -> None:
        self._view_mode = "list" if idx == 1 else "grid"
        self.main.qs.setValue("library_view", self._view_mode)
        self.view_stack.setCurrentIndex(idx)
        if idx == 1:
            self._rebuild_list_view()

    def _clear_filters(self) -> None:
        self.search.clear()
        self.filters.button(0).setChecked(True)
        self.language.setCurrentIndex(0)
        self._filter()

    def set_busy(self, busy: bool) -> None:
        self.repair_btn.setEnabled(not busy)
        for c in self.cards.values():
            c.repair_btn.setEnabled(not busy)

    def refresh_theme(self) -> None:
        for row in self._list_rows.values():
            row.pill.set_state(row.pill.state)

    def refresh(self, force: bool = False) -> None:
        out = self.main.output_dir()
        folders = core.song_folders(out)
        wanted = {str(f) for f in folders}
        for key in [k for k in self.cards if k not in wanted]:
            card_ = self.cards.pop(key)
            self.flow.removeWidget(card_)
            card_.deleteLater()
            if key in self._list_rows:
                lr = self._list_rows.pop(key)
                self.list_lay.removeWidget(lr)
                lr.deleteLater()
        for f in folders:
            if str(f) not in self.cards:
                card_ = SongCard(f)
                card_.play.connect(self.play)
                card_.repair.connect(lambda folder: self.repair_requested.emit([folder]))
                card_.open_details.connect(self.main.open_details)
                self.cards[str(f)] = card_
                self.flow.addWidget(card_)
                self.pool.start(ThumbTask(f, self.thumb_signals))
        self._resort()
        self.empty.setVisible(not folders)
        self._start_check(folders, force)
        self._filter()
        if hasattr(self.main, "download"):
            self.main.download.refresh_library_markers()
        if hasattr(self.main, "update_nav_badges"):
            self.main.update_nav_badges()

    def refresh_folder(self, folder: Path) -> None:
        c = self.cards.get(str(folder))
        if not c:
            return
        self.pool.start(ThumbTask(folder, self.thumb_signals))
        args = self.main.build_args()
        run_async(
            self,
            lambda: ([p.__dict__ for p in core.check_song_folder_cached(folder, args)], core.load_meta(folder)),
            lambda res: self._folder_refreshed(str(folder), res),
        )

    def _folder_refreshed(self, key: str, res) -> None:
        problems, meta = res
        if key in self.cards:
            self.cards[key].set_status(problems, meta)
            if key in self._list_rows:
                self._list_rows[key].sync()
            self._update_stats()

    def _start_check(self, folders: list[Path], force: bool) -> None:
        if self.check_job and self.check_thread:
            self.check_job.stop = True
            self._retiring_checks.append((self.check_thread, self.check_job))
        self.check_btn.setEnabled(False)
        thread = QThread(self)
        job = CheckJob(folders, self.main.build_args(), force)
        self.check_thread = thread
        self.check_job = job
        job.moveToThread(thread)
        thread.started.connect(job.run)
        job.result.connect(self._check_result)
        job.progress.connect(self._check_progress)
        job.finished.connect(thread.quit)
        job.finished.connect(self._check_finished)
        thread.finished.connect(job.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(lambda t=thread, j=job: self._drop_retired_check(t, j))
        thread.start()
        self._update_stats(checking=(0, len(folders)))

    def _drop_retired_check(self, thread: QThread, job: CheckJob) -> None:
        self._retiring_checks = [(t, j) for t, j in self._retiring_checks if t is not thread and j is not job]
        if self.check_thread is thread:
            self.check_thread = None
        if self.check_job is job:
            self.check_job = None

    @Slot(int, int)
    def _check_progress(self, i: int, n: int) -> None:
        if self.sender() is not self.check_job:
            return
        if n < 40 or i % 10 == 0 or i == n:
            self._update_stats(checking=(i, n))

    @Slot()
    def _check_finished(self) -> None:
        if self.sender() is not self.check_job:
            return
        self.check_btn.setEnabled(True)
        self._compute_size_async()
        self._update_stats()
        langs = sorted({(c.meta.get("info") or {}).get("language", "").split(",")[0].strip()
                        for c in self.cards.values()} - {""})
        current = self.language.currentData()
        self.language.blockSignals(True)
        self.language.clear()
        self.language.addItem("All languages", "")
        for lang in langs:
            self.language.addItem(lang, lang)
        self.language.setCurrentIndex(max(0, self.language.findData(current)))
        self.language.blockSignals(False)
        self._resort()
        self._filter()

    @Slot(str, list, dict)
    def _check_result(self, folder: str, problems: list, meta: dict) -> None:
        if self.sender() is not self.check_job:
            return
        if folder in self.cards:
            self.cards[folder].set_status(problems, meta)
            if folder in self._list_rows:
                self._list_rows[folder].sync()

    def _compute_size_async(self) -> None:
        folders = [c.folder for c in self.cards.values()]

        def calc() -> int:
            total = 0
            for fld in folders:
                try:
                    for f in fld.iterdir():
                        if f.is_file():
                            total += f.stat().st_size
                except OSError:
                    continue
            return total

        run_async(self, calc, self._size_ready)

    def _size_ready(self, total: int) -> None:
        self._cached_size = total
        self._update_stats()

    def _update_stats(self, checking=None) -> None:
        n = len(self.cards)
        bad = sum(1 for c in self.cards.values() if c.errors())
        parts = [f"{n} song{'s' * (n != 1)}"]
        if checking is None:
            if self._cached_size is not None:
                parts.append(fmt_size(self._cached_size))
            parts.append("All OK" if not bad else f"{bad} with problems")
        else:
            parts.append(f"checking {checking[0]}/{checking[1]}…")
        self.stats.setText("  ·  ".join(parts))
        self.repair_btn.setVisible(bool(bad))

    def _rebuild_list_view(self) -> None:
        # Rebuild ordered list rows from FlowLayout order
        while self.list_lay.count() > 1:
            it = self.list_lay.takeAt(0)
            if it and it.widget():
                it.widget().setParent(None)
                it.widget().deleteLater()
        self._list_rows.clear()
        for i in range(self.flow.count()):
            card_ = self.flow.itemAt(i).widget()
            if isinstance(card_, SongCard):
                lr = LibraryListRow(card_)
                lr.setVisible(not card_.isHidden())
                self._list_rows[str(card_.folder)] = lr
                self.list_lay.insertWidget(self.list_lay.count() - 1, lr)

    def _resort(self) -> None:
        mode = self.sort.currentData() or "artist"
        self.main.qs.setValue("library_sort", mode)
        items = [self.flow.takeAt(0) for _ in range(self.flow.count())]
        items.sort(key=lambda it: it.widget().sort_key(mode))
        for it in items:
            self.flow.addItem(it)
        self.flow.invalidate()
        if self._view_mode == "list":
            self._rebuild_list_view()

    def _filter(self) -> None:
        q = self.search.text().strip().lower()
        mode = self.filters.checkedId()
        lang = self.language.currentData() or ""
        for key, c in self.cards.items():
            show = q in c.search_text
            if mode == 1:
                show = show and bool(c.errors())
            elif mode == 2:
                show = show and c.needs_timing_check()
            if lang:
                show = show and lang in (c.meta.get("info") or {}).get("language", "")
            c.setVisible(show)
            if key in self._list_rows:
                self._list_rows[key].setVisible(show)
        shown = sum(not c.isHidden() for c in self.cards.values())
        self.no_match.setVisible(bool(self.cards) and shown == 0)
        self.view_stack.setVisible(shown > 0)
        self.flow.invalidate()
        self.grid_host.updateGeometry()

    @Slot(str, str)
    def _thumb_ready(self, folder: str, path: str) -> None:
        if folder in self.cards:
            self.cards[folder].set_thumb(path)
            if folder in self._list_rows:
                self._list_rows[folder].thumb.set_pixmap(path)

    def play(self, folder) -> None:
        folder = Path(folder)
        media = sorted(folder.glob("*.mp4")) or sorted(folder.glob("*.mp3"))
        if media:
            open_path(media[0])

    def delete(self, folder: str) -> None:
        name = Path(folder).name
        if QMessageBox.question(self, "Delete song", f"Delete “{name}” and all its files?") != QMessageBox.Yes:
            return
        out = self.main.output_dir().resolve()
        target = Path(folder).resolve()
        if target.parent != out:
            return
        try:
            shutil.rmtree(target)
        except OSError as exc:
            self.main.toast(f"Could not delete {name}: {exc}", "fail")
            return
        self.main.toast(f"Deleted {name}.", "ok")
        self.refresh()

    def _repair_all(self) -> None:
        broken = [str(c.folder) for c in self.cards.values() if c.errors()]
        if broken:
            self.repair_requested.emit(broken)
        else:
            self.main.toast("Nothing to repair, every song is OK.", "ok")

    def _add_covers(self) -> None:
        missing = [str(c.folder) for c in self.cards.values()
                   if any(p.get("kind") == "cover" for p in c.problems or [])]
        if not missing:
            self.main.toast("Every song already has a cover.", "ok")
            return
        self.main.start_repair(missing, title=f"Adding covers to {len(missing)} songs")

    def _normalize_all(self) -> None:
        if QMessageBox.question(self, "Even out volume",
                                "Level every un-normalized song to -16 LUFS? This re-encodes each MP3 "
                                "(about 5 seconds per song).") != QMessageBox.Yes:
            return
        folders = [str(c.folder) for c in self.cards.values() if not c.meta.get("normalized")]
        if not folders:
            self.main.toast("Every song is already levelled.", "ok")
            return
        self.main.start_repair(folders, normalize=True, title=f"Evening out volume of {len(folders)} songs")

    def _open_report(self) -> None:
        report = core.data_root() / "report.log"
        if report.exists():
            open_path(report)
        else:
            self.main.toast("No report yet; one is written after each download.", "info")


# --------------------------------------------------------------------------- #
# Settings page
# --------------------------------------------------------------------------- #
@dataclass
class Settings:
    output: str
    browser: str
    profile: str
    browser_binary: str
    browser_data: str
    quality: int          # 0 = audio only
    jobs: int
    covers: bool
    normalize: bool
    remove_tilde: bool
    retry: bool
    headless: bool
    yt_cookies: bool
    force: bool
    debug: bool
    verbose: bool
    theme: str


class SettingsPage(QWidget):
    changed = Signal()
    theme_changed = Signal(str)

    def __init__(self, main, qs: QSettings):
        super().__init__()
        self.setObjectName("page")
        self.main, self.qs = main, qs
        self.browser_status: list = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        host = QWidget()
        host.setObjectName("page")
        scroll.setWidget(host)
        wrap = QHBoxLayout(host)
        wrap.setContentsMargins(28, 24, 28, 32)
        sheet = QWidget()
        sheet.setMaximumWidth(780)
        root = QVBoxLayout(sheet)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(18)
        wrap.addWidget(sheet, 1)
        wrap.addStretch()

        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(label("Settings", "h1"))
        head.addWidget(label("Changes are saved automatically.", "subtitle"))
        root.addLayout(head)

        # --- USDB Browser
        root.addLayout(self._section("globe", "USDB BROWSER",
                                     "Borrows a copy of your browser's USDB cookies so your browser can stay open."))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.browser = QComboBox()
        self.browser.setMinimumWidth(310)
        row.addWidget(self.browser, 1)
        self.refresh_btn = button("Refresh", icon="repair")
        self.refresh_btn.clicked.connect(self.detect_browsers_async)
        row.addWidget(self.refresh_btn)
        site = button("Open USDB", icon="external", tip="Open usdb.animux.de in your browser to log in")
        site.clicked.connect(lambda: open_url("https://usdb.animux.de/"))
        row.addWidget(site)
        root.addLayout(row)
        self.browser_hint = label("", "hint", wrap=True)
        root.addWidget(self.browser_hint)

        bgrid = QGridLayout()
        bgrid.setHorizontalSpacing(12)
        bgrid.setVerticalSpacing(8)
        bgrid.addWidget(label("Profile", "hint"), 0, 0)
        self.profile = QLineEdit()
        self.profile.setPlaceholderText("Default   ·   e.g. Profile 1 or Firefox profile name")
        bgrid.addWidget(self.profile, 0, 1)
        bgrid.addWidget(label("Custom binary", "hint"), 1, 0)
        self.browser_binary = QLineEdit()
        self.browser_binary.setPlaceholderText("Optional path to browser executable (requires specific browser)")
        bgrid.addWidget(self.browser_binary, 1, 1)
        bgrid.addWidget(label("Custom data dir", "hint"), 2, 0)
        self.browser_data = QLineEdit()
        self.browser_data.setPlaceholderText("Optional path to browser user-data folder")
        bgrid.addWidget(self.browser_data, 2, 1)
        bgrid.setColumnStretch(1, 1)
        root.addLayout(bgrid)
        root.addWidget(divider())

        # --- Library
        root.addLayout(self._section("folder", "LIBRARY", "Every downloaded song is stored in its own subfolder here."))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.output = QLineEdit()
        row.addWidget(self.output, 1)
        browse = button("Browse…", icon="folder")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        root.addLayout(row)
        self.output_hint = label("", "errorHint", wrap=True)
        self.output_hint.hide()
        root.addWidget(self.output_hint)
        root.addWidget(divider())

        # --- Downloads
        root.addLayout(self._section("film", "DOWNLOADS", ""))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(label("Video quality", "hint"))
        self.quality = QComboBox()
        for text, value in (("Audio only (MP3)", 0), ("480p", 480), ("720p  (recommended)", 720), ("1080p", 1080)):
            self.quality.addItem(text, value)
        row.addWidget(self.quality)
        row.addSpacing(14)
        row.addWidget(label("Parallel downloads", "hint"))
        self.jobs = QComboBox()
        for n in (1, 2, 3, 4):
            self.jobs.addItem(f"{n}" + ("  (recommended)" if n == 2 else ""), n)
        row.addWidget(self.jobs)
        row.addStretch()
        root.addLayout(row)

        self.covers = Switch("Add square cover images")
        self.normalize = Switch("Level volume (EBU R128, -16 LUFS)")
        self.remove_tilde = Switch("Remove “~” held-note markers from lyrics")
        self.retry = Switch("Automatically retry failed songs once")
        self.headless = Switch("Hide browser window during USDB lookups")
        self.yt_cookies = Switch("Always send browser YouTube cookies to yt-dlp")
        self.force = Switch("Re-download audio and video even if already verified")
        sw_box = QVBoxLayout()
        sw_box.setSpacing(4)
        for w, hint in (
            (self.covers, "Uses USDB cover first, then YouTube thumbnail or video frame."),
            (self.normalize, "Re-encodes each MP3 once after download (a few seconds per song)."),
            (self.remove_tilde, "Merges held-note “~” markers for games that display them literally."),
            (self.retry, "Gives failed songs a second pass at the end of a batch."),
            (self.headless, "If USDB asks for login, you can still sign in with username/password."),
            (self.yt_cookies, "Normally enabled automatically only when YouTube requests sign-in."),
            (self.force, "Equivalent to CLI --force. Leave off for normal incremental runs."),
        ):
            sw_box.addWidget(w)
            h = label(hint, "hint", wrap=True)
            h.setContentsMargins(48, 0, 0, 6)
            sw_box.addWidget(h)
        root.addLayout(sw_box)
        root.addWidget(divider())

        # --- Appearance
        root.addLayout(self._section(
            "sun", "APPEARANCE",
            "Switch between warm paper Light mode, matte charcoal Dark mode, or follow your OS."))
        arow = QHBoxLayout()
        arow.setSpacing(8)
        seg = QFrame()
        seg.setObjectName("themeSeg")
        sl = QHBoxLayout(seg)
        sl.setContentsMargins(3, 3, 3, 3)
        sl.setSpacing(2)
        self.theme_group = QButtonGroup(self)
        self._theme_keys = ["light", "dark", "system"]
        for i, (text, ic) in enumerate((("Light", "sun"), ("Dark", "moon"), ("System", "monitor"))):
            b = button(f" {text}", "segBtn", ic, role="muted")
            b.setCheckable(True)
            self.theme_group.addButton(b, i)
            sl.addWidget(b)
        arow.addWidget(seg)
        arow.addStretch()
        root.addLayout(arow)
        root.addWidget(divider())

        # --- Diagnostics & Debugging
        root.addLayout(self._section("pulse", "DIAGNOSTICS & DEBUGGING",
                                     "Keep yt-dlp fresh and capture extra diagnostics when troubleshooting."))
        drow = QHBoxLayout()
        drow.setSpacing(8)
        self.update_btn = button("Update yt-dlp", icon="download")
        self.update_btn.clicked.connect(self._update_ytdlp)
        diag = button("Diagnostics…", icon="pulse")
        diag.clicked.connect(self.main.open_diagnostics)
        logs = button("Open log folder", icon="terminal")
        logs.clicked.connect(lambda: open_path(core.log_dir()))
        wizard = button("Run setup again", icon="check")
        wizard.clicked.connect(self.main.open_setup)
        for b in (self.update_btn, diag, logs, wizard):
            drow.addWidget(b)
        drow.addStretch()
        root.addLayout(drow)

        self.debug_snapshots = Switch("Save USDB HTML/PNG debug snapshots (--debug)")
        self.verbose_logs = Switch("Show DEBUG lines in console drawer by default (--verbose)")
        dbg_box = QVBoxLayout()
        dbg_box.setSpacing(4)
        for w, hint in (
            (self.debug_snapshots, f"Saved in {core.cache_root() / 'debug'} (newest 30 kept)."),
            (self.verbose_logs, "Full DEBUG logs are always written to the daily log file."),
        ):
            dbg_box.addWidget(w)
            h = label(hint, "hint", wrap=True)
            h.setContentsMargins(48, 0, 0, 4)
            dbg_box.addWidget(h)
        root.addLayout(dbg_box)

        self.ytdlp_version = label("", "mono")
        root.addWidget(self.ytdlp_version)
        root.addWidget(label(f"Karaoke Studio {core.__version__}  ·  Python {sys.version.split()[0]}  ·  "
                             f"logs: {core.log_dir()}", "hint", wrap=True))
        root.addStretch()

        self._load()
        for w in (self.covers, self.normalize, self.remove_tilde, self.retry, self.headless,
                  self.yt_cookies, self.force, self.debug_snapshots, self.verbose_logs):
            w.toggled.connect(self.save)
        for combo in (self.browser, self.quality, self.jobs):
            combo.currentIndexChanged.connect(self.save)
        self.browser.currentIndexChanged.connect(self._update_browser_fields)
        self.theme_group.idClicked.connect(self._theme_clicked)
        for edit in (self.profile, self.browser_binary, self.browser_data):
            edit.editingFinished.connect(self.save)
            edit.editingFinished.connect(self.detect_browsers_async)
        self.output.editingFinished.connect(self.save)
        self._show_ytdlp_version()

    def _section(self, icon_name: str, title: str, hint: str) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setSpacing(3)
        head = QHBoxLayout()
        head.setSpacing(7)
        ic = QLabel()
        set_pixmap_icon(ic, icon_name, "accent", 15)
        head.addWidget(ic)
        head.addWidget(label(title, "sectionHeader"), 1)
        box.addLayout(head)
        if hint:
            box.addWidget(label(hint, "hint", wrap=True))
        return box

    def _load(self) -> None:
        g = self.qs.value
        self.output.setText(str(g("output", str(core.default_library_dir()))))
        self.profile.setText(str(g("profile", "")))
        self.browser_binary.setText(str(g("browser_binary", "")))
        self.browser_data.setText(str(g("browser_data", "")))
        self.quality.setCurrentIndex(max(0, self.quality.findData(_qs_int(self.qs, "quality", 720))))
        self.jobs.setCurrentIndex(max(0, self.jobs.findData(_qs_int(self.qs, "jobs", 2))))
        self.covers.setChecked(g("covers", True, type=bool))
        self.normalize.setChecked(g("normalize", False, type=bool))
        self.remove_tilde.setChecked(g("remove_tilde", True, type=bool))
        self.retry.setChecked(g("retry", True, type=bool))
        self.headless.setChecked(g("headless", False, type=bool))
        self.yt_cookies.setChecked(g("yt_cookies", False, type=bool))
        self.force.setChecked(g("force", False, type=bool))
        self.debug_snapshots.setChecked(g("debug", False, type=bool))
        self.verbose_logs.setChecked(g("verbose", False, type=bool))
        saved_theme = str(g("theme", "dark"))
        idx = self._theme_keys.index(saved_theme) if saved_theme in self._theme_keys else 1
        self.theme_group.button(idx).setChecked(True)
        # Seed browser dropdown with saved selection immediately, then scan asynchronously.
        saved_browser = str(g("browser", "auto"))
        self.browser.clear()
        self.browser.addItem("Automatic (checking browsers…)", "auto")
        if saved_browser != "auto" and saved_browser in core.BROWSERS:
            self.browser.addItem(core.BROWSERS[saved_browser].label, saved_browser)
            self.browser.setCurrentIndex(1)
        self._update_browser_fields()
        self._check_output()
        QTimer.singleShot(50, self.detect_browsers_async)

    def _update_browser_fields(self) -> None:
        specific = (self.browser.currentData() or "auto") != "auto"
        tip = "" if specific else "Select a specific browser above to customize profile, binary, or data directory."
        for w in (self.profile, self.browser_binary, self.browser_data):
            w.setEnabled(specific)
            w.setToolTip(tip)

    def set_theme_selection(self, mode: str) -> None:
        if mode in self._theme_keys:
            idx = self._theme_keys.index(mode)
            self.theme_group.blockSignals(True)
            self.theme_group.button(idx).setChecked(True)
            self.theme_group.blockSignals(False)

    def _theme_clicked(self, idx: int) -> None:
        mode = self._theme_keys[idx]
        self.save()
        self.theme_changed.emit(mode)

    def save(self, *_):
        for k, val in self.values().__dict__.items():
            self.qs.setValue(k, val)
        self._check_output()
        self.changed.emit()

    def _check_output(self) -> None:
        out = Path(self.output.text().strip() or core.default_library_dir()).expanduser()
        probe = out if out.exists() else next((p for p in out.parents if p.exists()), None)
        ok = probe is not None and probe.is_dir() and os.access(probe, os.W_OK)
        self.output_hint.setText("" if ok else "This folder can't be written to. Choose another one.")
        self.output_hint.setVisible(not ok)

    def values(self) -> Settings:
        checked = self.theme_group.checkedId()
        theme = self._theme_keys[checked] if 0 <= checked < len(self._theme_keys) else "dark"
        return Settings(
            output=self.output.text().strip() or str(core.default_library_dir()),
            browser=self.browser.currentData() or "auto",
            profile=self.profile.text().strip(),
            browser_binary=self.browser_binary.text().strip(),
            browser_data=self.browser_data.text().strip(),
            quality=self.quality.currentData() if self.quality.currentData() is not None else 720,
            jobs=self.jobs.currentData() or 2,
            covers=self.covers.isChecked(),
            normalize=self.normalize.isChecked(),
            remove_tilde=self.remove_tilde.isChecked(),
            retry=self.retry.isChecked(),
            headless=self.headless.isChecked(),
            yt_cookies=self.yt_cookies.isChecked(),
            force=self.force.isChecked(),
            debug=self.debug_snapshots.isChecked(),
            verbose=self.verbose_logs.isChecked(),
            theme=theme,
        )

    def _scan_browsers(self, selected: str, profile: str, binary: str, data_dir: str) -> list:
        found = []
        for name, kind in core.BROWSERS.items():
            custom = name == selected
            ns = argparse.Namespace(
                browser_binary=(binary or None) if custom else None,
                browser_data=(Path(data_dir) if data_dir else None) if custom else None,
                browser_profile=(profile or None) if custom else None,
            )
            setup = core.resolve_browser(name, ns)
            found.append((name, kind.label, setup, bool(setup and core.has_usdb_cookie(setup))))
        return found

    def detect_browsers_sync(self) -> None:
        wanted = self.browser.currentData() or str(self.qs.value("browser", "auto"))
        found = self._scan_browsers(wanted, self.profile.text().strip(),
                                    self.browser_binary.text().strip(), self.browser_data.text().strip())
        self._apply_browsers(found, wanted)

    def detect_browsers_async(self) -> None:
        wanted = self.browser.currentData() or str(self.qs.value("browser", "auto"))
        prof = self.profile.text().strip()
        binary = self.browser_binary.text().strip()
        data_dir = self.browser_data.text().strip()
        self.refresh_btn.setEnabled(False)
        run_async(
            self,
            lambda: self._scan_browsers(wanted, prof, binary, data_dir),
            lambda found: self._apply_browsers(found, wanted),
            lambda _exc: self.refresh_btn.setEnabled(True),
        )

    def _apply_browsers(self, found: list, wanted: str) -> None:
        self.refresh_btn.setEnabled(True)
        self.browser_status = found
        self._populate_browser_combo(wanted)
        self._update_browser_fields()
        self.changed.emit()

    def _populate_browser_combo(self, wanted: str | None = None) -> None:
        wanted = wanted or self.browser.currentData() or str(self.qs.value("browser", "auto"))
        found = self.browser_status
        if not found:
            return
        self.browser.blockSignals(True)
        self.browser.clear()
        logged = [f for f in found if f[3]]
        self.browser.addItem(
            make_icon("check" if logged else "dot", "ok" if logged else "muted", 14),
            f"Automatic  →  {logged[0][1]} (logged in)" if logged else "Automatic",
            "auto",
        )
        for name, lab, setup, ok in found:
            if setup:
                self.browser.addItem(
                    make_icon("dot", "ok" if ok else "warn", 14),
                    f"{lab}  —  {'logged in to USDB' if ok else 'not logged in to USDB'}",
                    name,
                )
            else:
                self.browser.addItem(make_icon("dot", "muted", 14), f"{lab}  —  not installed", name)
                self.browser.model().item(self.browser.count() - 1).setEnabled(False)
        self.browser.setCurrentIndex(max(0, self.browser.findData(wanted)))
        self.browser.blockSignals(False)
        self.browser_hint.setText(
            "A green indicator means that browser has an active USDB cookie."
            if logged else
            "No browser is logged in to USDB yet. Click “Open USDB”, sign in, then click Refresh."
        )

    def refresh_theme(self) -> None:
        self._populate_browser_combo()

    def browser_summary(self) -> tuple[str, str]:
        choice = self.browser.currentData() or "auto"
        if not self.browser_status:
            return ("Checking browsers…", "muted")
        if choice == "auto":
            logged = [f for f in self.browser_status if f[3]]
            return (f"{logged[0][1]} · USDB OK", "ok") if logged else ("No USDB login found", "warn")
        for name, lab, _setup, ok in self.browser_status:
            if name == choice:
                return (f"{lab} · USDB OK", "ok") if ok else (f"{lab} · not logged in", "warn")
        return "Browser not found", "fail"

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Library folder", self.output.text())
        if path:
            self.output.setText(path)
            self.save()

    def _show_ytdlp_version(self) -> None:
        v = core._version_of("yt-dlp")
        self.ytdlp_version.setText(f"yt-dlp {v}" if v else "yt-dlp not installed")

    def _update_ytdlp(self) -> None:
        if getattr(sys, "frozen", False):
            QMessageBox.information(self, "Update yt-dlp",
                                    "This is a standalone build of Karaoke Studio. Download the latest release "
                                    "from GitHub to update yt-dlp.")
            return
        self.update_btn.setEnabled(False)
        self.ytdlp_version.setText("Updating yt-dlp…")
        proc = QProcess(self)
        proc.finished.connect(lambda code, _status, p=proc: self._updated(code, p))
        proc.errorOccurred.connect(lambda _err, p=proc: self._update_spawn_error(p))
        proc.start(sys.executable, ["-m", "pip", "install", "-q", "-U", "yt-dlp[default]"])

    def _update_spawn_error(self, proc: QProcess) -> None:
        self.update_btn.setEnabled(True)
        self.ytdlp_version.setText("Could not start pip.")
        self.main.toast("Could not start pip to update yt-dlp.", "fail")
        proc.deleteLater()

    def _updated(self, code: int, proc: QProcess) -> None:
        err = bytes(proc.readAllStandardError()).decode(errors="replace").strip().splitlines()
        proc.deleteLater()
        self.update_btn.setEnabled(True)
        if code == 0:
            def read_ver() -> str:
                r = subprocess.run([sys.executable, "-c", "import yt_dlp.version as v; print(v.__version__)"],
                                   capture_output=True, text=True, timeout=15)
                return r.stdout.strip() or "?"

            run_async(
                self,
                read_ver,
                lambda ver: (
                    self.ytdlp_version.setText(f"yt-dlp {ver}  (restart app to load the new version)"),
                    self.main.toast("yt-dlp is up to date.", "ok"),
                ),
                lambda _exc: self.ytdlp_version.setText("yt-dlp updated (restart app)."),
            )
        else:
            self.ytdlp_version.setText("Update failed: " + (err[-1] if err else f"exit code {code}"))
            self.main.toast("Updating yt-dlp failed.", "fail")


# --------------------------------------------------------------------------- #
# Main window
# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Karaoke Studio")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(940, 640)
        self.setAcceptDrops(True)
        self.qs = QSettings("usdb_karaoke", "Karaoke Studio")
        self.job: Job | None = None
        self.job_kind = ""
        self.job_thread: QThread | None = None
        self._usdb_worker: UsdbWorker | None = None
        self.progress = {"lyrics_done": 0, "finished": 0, "total": 0}
        self.overall_step = (0, 0, 0)
        self.speeds: dict[str, float] = {}

        # Apply saved theme BEFORE constructing any child widgets so icons/palette match from frame 1.
        saved_theme = str(self.qs.value("theme", "dark"))
        apply_theme(saved_theme)

        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        # Left navigation rail
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(216)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(12, 16, 12, 14)
        sl.setSpacing(4)
        sl.addWidget(Logo())
        sl.addSpacing(14)

        self.nav = QButtonGroup(self)
        self.pages = QStackedWidget()
        self.settings = SettingsPage(self, self.qs)
        self.download = DownloadPage(self)
        self.library = LibraryPage(self)
        self._nav_badges: dict[int, QLabel] = {}
        for i, (ic, name, page, key) in enumerate((
            ("download", "Download", self.download, "Ctrl+1"),
            ("library", "Library", self.library, "Ctrl+2"),
            ("settings", "Settings", self.settings, "Ctrl+3"),
        )):
            row_w = QWidget()
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(4)
            b = button(f" {name}", "navButton", ic, f"{name} ({key})")
            b.setCheckable(True)
            self.nav.addButton(b, i)
            rl.addWidget(b, 1)
            if i in (0, 1):
                nb = label("", "navBadge")
                nb.hide()
                self._nav_badges[i] = nb
                rl.addWidget(nb)
            sl.addWidget(row_w)
            self.pages.addWidget(page)
        self.nav.idClicked.connect(self._go)
        sl.addStretch()

        self.job_label = label("", "hint", wrap=True)
        sl.addWidget(self.job_label)

        # Sidebar footer: USDB status button + 1-click theme switcher
        footer = QFrame()
        footer.setObjectName("sideFooter")
        fl = QVBoxLayout(footer)
        fl.setContentsMargins(0, 10, 0, 0)
        fl.setSpacing(8)
        self.status_btn = button("Checking USDB…", "statusBtn", "dot",
                                 "Open Diagnostics (USDB & environment check)", role="muted")
        self.status_btn.clicked.connect(self.open_diagnostics)
        fl.addWidget(self.status_btn)

        tseg = QFrame()
        tseg.setObjectName("themeSeg")
        tsl = QHBoxLayout(tseg)
        tsl.setContentsMargins(2, 2, 2, 2)
        tsl.setSpacing(2)
        self.quick_theme = QButtonGroup(self)
        self._theme_keys = ["light", "dark", "system"]
        for i, (lab_, ic, tip) in enumerate((
            ("Light", "sun", "Warm paper light mode"),
            ("Dark", "moon", "Matte charcoal dark mode"),
            ("Auto", "monitor", "Follow system theme"),
        )):
            tb = button(f" {lab_}", "segBtn", ic, tip, role="muted")
            set_icon(tb, ic, "muted", 13)
            tb.setCheckable(True)
            tb.setChecked(self._theme_keys[i] == saved_theme)
            self.quick_theme.addButton(tb, i)
            tsl.addWidget(tb, 1)
        self.quick_theme.idClicked.connect(self._quick_theme_clicked)
        fl.addWidget(tseg)
        sl.addWidget(footer)

        h.addWidget(side)
        h.addWidget(self.pages, 1)
        self._toast = Toast(central)

        self.download.add_lines(self.qs.value("queue", [], type=list) or [])
        self.download.debug_toggle.setChecked(self.settings.values().verbose)
        self.download.queue_changed.connect(lambda: self.qs.setValue("queue", self.download.lines()))
        self.download.start_requested.connect(self.start_download)
        self.download.stop_requested.connect(self.stop_job)
        self.library.repair_requested.connect(self.start_repair)
        self.settings.changed.connect(self._settings_changed)
        self.settings.theme_changed.connect(self.set_theme)
        hints = QGuiApplication.styleHints()
        self._scheme_slot = None
        if hasattr(hints, "colorSchemeChanged"):
            self._scheme_slot = self._on_system_scheme_changed
            hints.colorSchemeChanged.connect(self._scheme_slot)
        self._settings_changed()

        for keys, fn in (
            ("Ctrl+Return", self._shortcut_start), ("Ctrl+Enter", self._shortcut_start),
            ("Ctrl+1", lambda: self.nav.button(0).click()),
            ("Ctrl+2", lambda: self.nav.button(1).click()),
            ("Ctrl+3", lambda: self.nav.button(2).click()),
            ("Ctrl+F", self._focus_search),
            ("Ctrl+V", self._paste_clipboard),
        ):
            QShortcut(QKeySequence(keys), self, activated=fn)
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self._shortcut_escape)

        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon(), self)
            self.tray.setToolTip("Karaoke Studio")
            self.tray.activated.connect(lambda *_: (self.showNormal(), self.raise_(), self.activateWindow()))

        geometry = self.qs.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        else:
            self.resize(1240, 820)
        page = _qs_int(self.qs, "page", 0)
        page = page if 0 <= page < 3 else 0
        self.nav.button(page).setChecked(True)
        self.pages.setCurrentIndex(page)
        self.update_nav_badges()
        QTimer.singleShot(200, self.library.refresh)
        if not self.qs.value("setup_done", False, type=bool):
            QTimer.singleShot(400, self.open_setup)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "_toast") and self._toast.isVisible():
            self._toast.reposition()

    # ----- helpers
    def toast(self, text: str, kind: str = "info", action_label: str = "", action_fn=None) -> None:
        self._toast.show_message(text, kind, action_label=action_label, action_fn=action_fn)

    def output_dir(self) -> Path:
        return Path(self.settings.values().output).expanduser()

    def build_args(self) -> argparse.Namespace:
        s = self.settings.values()
        specific = s.browser != "auto"
        return argparse.Namespace(
            songs=None, output=self.output_dir(), check=False, full=False, repair=False,
            max_height=s.quality or 720, no_video=s.quality == 0, covers=s.covers, normalize=s.normalize,
            keep_tilde=not s.remove_tilde, force=s.force, jobs=s.jobs, no_retry=not s.retry, headless=s.headless,
            browser=s.browser,
            browser_binary=(s.browser_binary or None) if specific else None,
            browser_data=(Path(s.browser_data).expanduser() if s.browser_data else None) if specific else None,
            browser_profile=(s.profile or None) if specific else None,
            yt_cookies=s.yt_cookies, verbose=s.verbose, debug=s.debug,
            report_dir=str(core.data_root()), browser_setup=None,
        )

    def update_nav_badges(self) -> None:
        if not hasattr(self, "_nav_badges"):
            return
        if hasattr(self, "download") and 0 in self._nav_badges:
            q_n = len(self.download.rows)
            self._nav_badges[0].setText(str(q_n))
            self._nav_badges[0].setVisible(q_n > 0)
        if hasattr(self, "library") and 1 in self._nav_badges:
            l_n = len(self.library.cards)
            self._nav_badges[1].setText(str(l_n))
            self._nav_badges[1].setVisible(l_n > 0)

    def _go(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        self.qs.setValue("page", index)
        if index == 1 and not self.job and not self.library.cards:
            self.library.refresh()

    def _settings_changed(self) -> None:
        text, role = self.settings.browser_summary()
        self.status_btn.setText(f" {text}")
        set_icon(self.status_btn, "dot", role, 12)
        self.download.debug_toggle.setChecked(self.settings.values().verbose)

    def _quick_theme_clicked(self, idx: int) -> None:
        mode = self._theme_keys[idx]
        self.settings.set_theme_selection(mode)
        self.settings.save()
        self.set_theme(mode)

    @Slot()
    def _on_system_scheme_changed(self) -> None:
        if self.settings.values().theme == "system":
            self.set_theme("system")

    def set_theme(self, mode: str) -> None:
        apply_theme(mode)
        if mode in self._theme_keys:
            idx = self._theme_keys.index(mode)
            self.quick_theme.blockSignals(True)
            self.quick_theme.button(idx).setChecked(True)
            self.quick_theme.blockSignals(False)
            self.settings.set_theme_selection(mode)
        self.download.refresh_theme()
        self.library.refresh_theme()
        self.settings.refresh_theme()
        self._settings_changed()

    def _focus_search(self) -> None:
        if self.pages.currentIndex() == 0 and self.download.rows:
            self.download.q_search.setFocus()
            self.download.q_search.selectAll()
            return
        self.nav.button(1).click()
        self.library.search.setFocus()
        self.library.search.selectAll()

    def _paste_clipboard(self) -> None:
        if self.pages.currentIndex() != 0:
            return
        text = QGuiApplication.clipboard().text()
        if text.strip():
            problems: list[str] = []
            core.parse_song_lines(text.splitlines(), problems)
            n = self.download.add_lines(text.splitlines(), report_problems=True)
            if not problems:
                self.toast(f"Added {n} song{'s' * (n != 1)} from clipboard.", "ok" if n else "warn")

    def _shortcut_start(self) -> None:
        if self.pages.currentIndex() == 0 and not self.job:
            self.start_download()

    def _shortcut_escape(self) -> None:
        if not self.job:
            return
        if self.pages.currentIndex() == 0:
            self.stop_job()
        elif QMessageBox.question(self, "Stop job", "Stop the running download job?") == QMessageBox.Yes:
            self.stop_job()

    def usdb_worker(self) -> UsdbWorker:
        if self._usdb_worker is None:
            self._usdb_worker = UsdbWorker(self)
            self._usdb_worker.broker.login_request.connect(self._login)
        return self._usdb_worker

    # ----- dialogs
    def open_search(self, artist: str = "", title: str = "") -> None:
        UsdbSearchDialog(self, artist, title).exec()

    def open_details(self, folder: str) -> None:
        if Path(folder).is_dir():
            SongDetailsDialog(self, Path(folder)).exec()

    def open_diagnostics(self) -> None:
        DiagnosticsDialog(self).exec()

    def open_setup(self) -> None:
        SetupWizard(self).exec()
        self.qs.setValue("setup_done", True)

    def choose_video(self, folder) -> None:
        if self.job:
            self.toast("Wait for the current job to finish first.", "warn")
            return
        folder = Path(folder)
        dlg = VideoPickerDialog(self, folder)
        if dlg.exec() and dlg.vid:
            vid = dlg.vid
            self._start_job(
                Job("video", self.build_args(),
                    lambda job: core.report([core.replace_video(folder, vid, job.args)], job.args,
                                            update_failed=False),
                    needs_browser=False),
                f"Downloading chosen video for {folder.name}",
            )

    def row_action(self, raw: str, action: str) -> None:
        row = self.download.rows.get(raw)
        if not row:
            return
        if action == "search_usdb":
            self._search_for_row(raw)
        elif action == "choose_video" and row.folder:
            self.choose_video(row.folder)
        elif action == "repair" and row.folder:
            self.start_repair([row.folder])
        elif action == "retry":
            self.start_download([raw])
        elif action == "update_ytdlp":
            self.nav.button(2).click()
            self.settings._update_ytdlp()
        elif action == "open_log":
            open_path(core.log_dir())

    def _search_for_row(self, raw: str) -> None:
        artist, title = split_song(raw)
        dlg = UsdbSearchDialog(self, "" if artist == "USDB" else artist, title, pick_one=True)
        if dlg.exec() and dlg.picked:
            self.download.replace(raw, dlg.picked)
            self.toast("Updated song. Press Start (or Retry) to download it.", "ok")

    def row_menu(self, raw: str, pos: QPoint) -> None:
        row = self.download.rows.get(raw)
        if not row:
            return
        busy = row.state in ACTIVE_STATES
        menu = QMenu(self)
        themed_action(menu, "play", "Download now", lambda: self.start_download([raw])).setEnabled(
            not self.job and not busy)
        themed_action(menu, "edit", "Edit…", lambda: self._edit_row(raw)).setEnabled(not busy)
        themed_action(menu, "search", "Search USDB…", lambda: self._search_for_row(raw)).setEnabled(not busy)
        themed_action(menu, "film", "Choose video…", lambda: self.choose_video(row.folder)).setEnabled(
            bool(row.folder) and not self.job)
        if row.folder:
            themed_action(menu, "info", "Details…", lambda: self.open_details(row.folder))
            themed_action(menu, "folder", "Open folder", lambda: open_path(row.folder))
        menu.addSeparator()
        themed_action(menu, "up", "Move to top", lambda: self.download.move(raw, "top")).setEnabled(not busy)
        menu.addAction("Move up", lambda: self.download.move(raw, "up")).setEnabled(not busy)
        menu.addAction("Move down", lambda: self.download.move(raw, "down")).setEnabled(not busy)
        themed_action(menu, "down", "Move to bottom", lambda: self.download.move(raw, "bottom")).setEnabled(not busy)
        menu.addSeparator()
        themed_action(menu, "x", "Remove", lambda: self.download.remove(raw, allow_undo=True), role="fail").setEnabled(
            not busy)
        menu.exec(pos)

    def _edit_row(self, raw: str) -> None:
        text, ok = QInputDialog.getText(
            self, "Edit song", "Artist - Title   (optional: | usdb:<id> or | <YouTube URL>)", text=raw)
        if ok and text.strip() and text.strip() != raw:
            problems: list[str] = []
            if not core.parse_song_lines([text], problems):
                self.toast(problems[0] if problems else "That isn't a song.", "warn")
                return
            self.download.replace(raw, text.strip())

    # ----- jobs
    def start_download(self, raws: list[str] | None = None) -> None:
        if self.job:
            self.toast("Wait for the current job to finish first.", "warn")
            return
        pending = raws if raws else self.download.pending()
        if not pending:
            self.toast("Add some songs first (or all queued songs are done).", "warn")
            return
        for raw in pending:
            self.download.rows[raw].set_state("queued", "Waiting to start")
        songs = core.parse_song_lines(pending)
        self.progress = {"lyrics_done": 0, "finished": 0, "total": len(songs)}
        self.nav.button(0).click()
        self._start_job(Job("download", self.build_args(), lambda job: core.run_songs(job.args, songs)),
                        f"Downloading {len(songs)} song{'s' * (len(songs) != 1)}")

    def start_repair(self, folders: list, normalize: bool = False, title: str | None = None) -> None:
        if self.job:
            self.toast("Wait for the current job to finish first.", "warn")
            return
        args = self.build_args()
        args.normalize = normalize or args.normalize
        paths = [Path(f) for f in folders]
        self.nav.button(0).click()
        self._start_job(Job("repair", args, lambda job: core.repair_library(job.args, paths)),
                        title or f"Repairing {len(paths)} song{'s' * (len(paths) != 1)}")

    def start_refetch(self, folder) -> None:
        if self.job:
            self.toast("Wait for the current job to finish first.", "warn")
            return
        folder = Path(folder)

        def work(job: Job) -> int:
            browser = core.Browser(job.args)
            try:
                result = core.refetch_lyrics(folder, job.args, browser)
            finally:
                browser.quit()
            return core.report([result], job.args, update_failed=False)

        self._start_job(Job("lyrics", self.build_args(), work), f"Re-fetching lyrics for {folder.name}")

    def _start_job(self, job: Job, what: str) -> None:
        self.job = job
        self.job_kind = job.kind
        self.speeds.clear()
        thread = QThread(self)
        self.job_thread = thread
        job.moveToThread(thread)
        thread.started.connect(job.run)
        job.event.connect(self._on_event)
        job.log_line.connect(self.download.append_log)
        job.login_request.connect(self._login)
        job.finished.connect(self._job_finished)
        job.finished.connect(thread.quit)
        thread.finished.connect(job.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(lambda t=thread: self._clear_job_thread(t))
        self.download.set_running(True)
        self.library.set_busy(True)
        self.download.overall.setValue(0)
        self.download.status.setText(what + "…")
        self.download.speed.setText("")
        self.job_label.setText(f"Active: {what}…")
        self.job_title = what
        self.download.clear_log()
        self.job_started = time.monotonic()
        if self.tray:
            self.tray.show()
        thread.start()

    def _clear_job_thread(self, thread: QThread) -> None:
        if self.job_thread is thread:
            self.job_thread = None

    def stop_job(self) -> None:
        if self.job:
            core.CANCEL.set()
            self.download.status.setText("Stopping…")
            self.download.stop_btn.setEnabled(False)

    def _on_event(self, event: str, data: dict) -> None:
        video = self.job.want_video if self.job else (self.settings.values().quality != 0)
        if self.job_kind == "download":
            self.download.on_event(event, data, video)
        if event == "progress":
            self.progress = {k: data.get(k, 0) for k in ("lyrics_done", "finished", "total")}
            self._update_overall()
        elif event == "overall":
            self.overall_step = (data["step"], data["done"], data["total"])
            if self.job_kind != "download":
                self._update_overall()
        elif event == "download_progress":
            if data.get("song"):
                self.speeds[data["song"]] = data.get("speed") or 0
            self._update_overall()
        elif event == "song_done":
            self.speeds.pop(data.get("song") or "", None)
            if self.job_kind != "download":
                state = data["state"].upper()
                self.download.append_log(
                    f"{data['song']}: {state}"
                    + (f" ({'; '.join(data.get('notes') or [])})" if data.get("notes") else ""),
                    logging.INFO if data["state"] != "fail" else logging.WARNING,
                )
        elif event == "hint":
            self.toast(data["text"], "warn")

    def _update_overall(self) -> None:
        if self.job_kind == "download":
            p = self.progress
            total = max(1, p["total"])
            active = sum(r.fraction for r in self.download.rows.values() if r.state == "downloading")
            value = (0.25 * p["lyrics_done"] + 0.75 * p["finished"] + 0.75 * active) / total
            parts = []
            if p["lyrics_done"] < p["total"]:
                parts.append(f"Lyrics {p['lyrics_done']}/{p['total']}")
            downloading = sum(r.state == "downloading" for r in self.download.rows.values())
            if downloading:
                parts.append(f"downloading {downloading}")
            parts.append(f"{p['finished']}/{p['total']} done")
            self.download.status.setText("  ·  ".join(parts))
        else:
            _step, done, total = self.overall_step
            value = done / max(1, total)
            if total:
                self.download.status.setText(f"{self.job_title}  ({min(done + 1, total)}/{total})")
        self.download.overall.setValue(int(min(1.0, value) * 1000))
        speed = sum(self.speeds.values())
        self.download.speed.setText(f"{speed / 1e6:.1f} MB/s" if speed > 0 else "")

    def _login(self, browser_label: str, headless: bool, error: str) -> None:
        broker = self.sender()
        if broker is not None and broker.cancelled.is_set():
            broker.answer_login(None)
            return
        self.raise_()
        self.activateWindow()
        dlg = LoginDialog(self, browser_label, headless, error)
        answer = dlg.answer if dlg.exec() else None
        if broker is not None:
            broker.answer_login(answer)

    def _job_finished(self, code: int, error: str) -> None:
        kind = self.job_kind
        self.job = None
        self.download.set_running(False)
        self.library.set_busy(False)
        self.job_label.setText("")
        self.download.speed.setText("")
        for row in self.download.rows.values():
            if row.state in ACTIVE_STATES or (code == -1 and row.state == "queued"):
                row.set_state("stopped", "Stopped before finishing")
        self.download._update_counts()
        rows = self.download.rows.values()
        message, level = "", "ok"
        if code == -1:
            self.download.status.setText("Stopped")
            message, level = "Stopped. Press Start to continue where you left off.", "warn"
        elif error:
            self.download.status.setText("Stopped with an error")
            message, level = error, "fail"
            self.download.show_log()
        else:
            self.download.overall.setValue(1000)
            if kind == "download":
                ok = sum(r.state in ("ok", "warn") for r in rows)
                failed = sum(r.state == "fail" for r in rows)
                self.download.status.setText(f"Finished · {ok} ready" + (f" · {failed} failed" if failed else ""))
                message = (f"Finished: {ok} song{'s' * (ok != 1)} ready"
                           + (f", {failed} failed" if failed else "") + ".")
                level = "warn" if failed else "ok"
            else:
                self.download.status.setText("Finished")
                message = {
                    "repair": "Repair finished. Library verified.",
                    "video": "Video replaced." if code == 0 else "Chosen video failed; previous files kept.",
                    "lyrics": "Lyrics refreshed." if code == 0 else "Re-fetching lyrics failed; see log.",
                }.get(kind, "Finished.")
                level = "ok" if code == 0 else "warn"
                if code:
                    self.download.show_log()
        self.toast(message, level)
        if self.tray and (not self.isActiveWindow() or self.isMinimized()) \
                and time.monotonic() - getattr(self, "job_started", 0) > 20:
            self.tray.showMessage("Karaoke Studio", message, QSystemTrayIcon.MessageIcon.Information, 8000)
        if self.tray:
            QTimer.singleShot(12000, lambda: self.job is None and self.tray and self.tray.hide())
        self.library.refresh()
        self._settings_changed()

    @Slot(str, str)
    def show_crash(self, message: str, details: str) -> None:
        if getattr(self, "_crash_open", False):
            return
        self._crash_open = True
        try:
            ErrorDialog(self, message, details).exec()
        finally:
            self._crash_open = False

    # ----- drag & drop
    def dragEnterEvent(self, event):  # noqa: N802
        md = event.mimeData()
        if (md.hasUrls() and any(u.toLocalFile().lower().endswith(".txt") for u in md.urls())) or md.hasText():
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802
        md = event.mimeData()
        self.nav.button(0).click()
        files = [Path(u.toLocalFile()) for u in md.urls() if u.toLocalFile().lower().endswith(".txt")]
        if files:
            for f in files:
                self.download.import_file(f)
        elif md.hasText():
            problems: list[str] = []
            core.parse_song_lines(md.text().splitlines(), problems)
            n = self.download.add_lines(md.text().splitlines(), report_problems=True)
            if not problems:
                self.toast(f"Added {n} song{'s' * (n != 1)}.", "ok" if n else "warn")
        event.acceptProposedAction()

    def closeEvent(self, event):  # noqa: N802
        if self.job:
            if QMessageBox.question(self, "Quit", "A download is running. Stop it and quit?") != QMessageBox.Yes:
                event.ignore()
                return
            core.CANCEL.set()
            try:
                if self.job_thread and self.job_thread.isRunning():
                    self.job_thread.quit()
                    self.job_thread.wait(15000)
            except RuntimeError:
                pass
        self.qs.setValue("geometry", self.saveGeometry())
        if self._scheme_slot is not None:
            try:
                QGuiApplication.styleHints().colorSchemeChanged.disconnect(self._scheme_slot)
            except (RuntimeError, TypeError):
                pass
        if self.library.check_job:
            self.library.check_job.stop = True
        for thread, job in [(self.library.check_thread, self.library.check_job), *self.library._retiring_checks]:
            if job:
                job.stop = True
            try:
                if thread and thread.isRunning():
                    thread.quit()
                    thread.wait(5000)
            except RuntimeError:
                pass
        if self._usdb_worker:
            self._usdb_worker.shutdown()
        self.library.pool.clear()
        self.library.pool.waitForDone(3000)
        QThreadPool.globalInstance().clear()
        QThreadPool.globalInstance().waitForDone(3000)
        if self.tray:
            self.tray.hide()
        event.accept()


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Karaoke Studio")
    app.setStyle("Fusion")
    core.setup_logging(console=False)
    qInstallMessageHandler(qt_message_handler)
    core.log.info("Karaoke Studio %s started", core.__version__)

    # Apply the user's saved theme before any dialog or MainWindow is constructed.
    qs = QSettings("usdb_karaoke", "Karaoke Studio")
    apply_theme(str(qs.value("theme", "dark")))

    reporter = CrashReporter(app)
    reporter.install()

    def _fallback_crash(message: str, details: str) -> None:
        ErrorDialog(None, message, details).exec()

    reporter.crashed.connect(_fallback_crash, Qt.ConnectionType.QueuedConnection)
    try:
        for tool in ("ffmpeg", "ffprobe"):
            if not shutil.which(tool):
                QMessageBox.critical(None, "Karaoke Studio", f"{tool} is not installed.\n\n{core.FFMPEG_HELP}")
                return 1
        win = MainWindow()
        reporter.crashed.disconnect(_fallback_crash)
        reporter.crashed.connect(win.show_crash, Qt.ConnectionType.QueuedConnection)
        win.show()
        return app.exec()
    finally:
        reporter.uninstall()


if __name__ == "__main__":
    sys.exit(main())
