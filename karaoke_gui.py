#!/usr/bin/env python3
"""
Karaoke Studio: a desktop app for karaoke_downloader.py.

    .venv/bin/python karaoke_gui.py

Download page  - queue songs ("Artist - Title"), start/stop, live progress.
Library page   - every downloaded song with a thumbnail and a health badge;
                 check / repair / play / open folder / delete.
Settings page  - browser for USDB, output folder, video quality, options.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import shutil
import subprocess
import sys
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QObject, QPoint, QProcess, QPropertyAnimation, QRect, QRectF,
                            QRunnable, QSettings, QSize, Qt, QThread, QThreadPool, QTimer, QUrl, Property,
                            Signal, Slot)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontDatabase, QFontMetrics, QIcon,
                           QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog,
                               QFrame, QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QHBoxLayout,
                               QLabel, QLayout, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
import karaoke_downloader as core  # noqa: E402

THUMB_DIR = core.cache_root() / "thumbs"

# --------------------------------------------------------------------------- #
# Look & feel
# --------------------------------------------------------------------------- #
C = {
    "BG": "#0d0d17", "SIDEBAR": "#11111d", "SURFACE": "#171726", "SURFACE2": "#1f1f33",
    "BORDER": "#2a2a42", "TEXT": "#ececf5", "MUTED": "#8d8daa",
    "A1": "#8b5cf6", "A2": "#ec4899", "OK": "#22c55e", "WARN": "#f59e0b", "FAIL": "#ef4444",
    "INFO": "#38bdf8",
}

STATES = {  # state -> (label, color)
    "queued": ("Queued", C["MUTED"]),
    "lyrics": ("Lyrics", C["INFO"]),
    "waiting": ("Lyrics ready", "#7dd3fc"),
    "downloading": ("Downloading", C["A1"]),
    "checking": ("Checking", "#c084fc"),
    "ok": ("Done", C["OK"]),
    "warn": ("Done · check", C["WARN"]),
    "fail": ("Failed", C["FAIL"]),
    "stopped": ("Stopped", C["MUTED"]),
}
ACTIVE_STATES = {"lyrics", "waiting", "downloading", "checking"}

AVATAR_GRADIENTS = [("#8b5cf6", "#ec4899"), ("#06b6d4", "#3b82f6"), ("#f59e0b", "#ef4444"),
                    ("#10b981", "#06b6d4"), ("#ec4899", "#f97316"), ("#6366f1", "#a855f7"),
                    ("#14b8a6", "#84cc16"), ("#f43f5e", "#a855f7")]

QSS = """
* { font-family: "Inter", "Segoe UI", "SF Pro Text", "Helvetica Neue", "Cantarell", "Ubuntu", sans-serif;
    color: @TEXT; }
QMainWindow, #root { background: @BG; }
QWidget#page { background: @BG; }
#sidebar { background: @SIDEBAR; border-right: 1px solid @BORDER; }
#navButton { text-align: left; padding: 11px 16px; border: none; border-radius: 10px; color: @MUTED;
             font-size: 14px; font-weight: 500; background: transparent; }
#navButton:hover { background: rgba(139,92,246,0.10); color: @TEXT; }
#navButton:checked { color: white;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 rgba(139,92,246,0.32), stop:1 rgba(236,72,153,0.08)); }
#h1 { font-size: 26px; font-weight: 700; }
#subtitle { color: @MUTED; font-size: 13px; }
#sectionTitle { font-size: 15px; font-weight: 600; }
#hint { color: @MUTED; font-size: 12px; }
#statLabel { color: @MUTED; font-size: 13px; }
#card { background: @SURFACE; border: 1px solid @BORDER; border-radius: 16px; }
QLineEdit { background: @SURFACE2; border: 1px solid @BORDER; border-radius: 10px; padding: 10px 14px;
            font-size: 14px; selection-background-color: @A1; }
QLineEdit:focus { border: 1px solid @A1; }
QPushButton { font-size: 13px; }
#primary { border: none; border-radius: 10px; padding: 10px 22px; font-weight: 600; font-size: 14px; color: white;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 @A1, stop:1 @A2); }
#primary:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #a07cfa, stop:1 #f26aae); }
#primary:pressed { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #7c4ee6, stop:1 #d63c88); }
#primary:disabled { background: #2e2e48; color: #6f6f8c; }
#bigStart { font-size: 16px; padding: 13px 34px; border-radius: 12px; }
#secondary { background: @SURFACE2; border: 1px solid @BORDER; border-radius: 10px; padding: 9px 16px;
             font-weight: 500; }
#secondary:hover { border-color: @A1; background: #25253c; }
#secondary:disabled { color: #5d5d78; border-color: #22223a; }
#danger { background: transparent; border: 1px solid rgba(239,68,68,0.55); color: #fca5a5; border-radius: 12px;
          padding: 12px 22px; font-weight: 600; font-size: 14px; }
#danger:hover { background: rgba(239,68,68,0.12); }
#danger:disabled { border-color: @BORDER; color: #4f4f68; }
#chip { background: @SURFACE2; border: 1px solid @BORDER; border-radius: 15px; padding: 6px 14px; color: @MUTED;
        font-weight: 500; }
#chip:hover { color: @TEXT; }
#chip:checked { background: rgba(139,92,246,0.25); border-color: @A1; color: white; }
#iconButton { background: transparent; border: none; border-radius: 8px; padding: 4px 7px; font-size: 14px;
              color: @MUTED; }
#iconButton:hover { background: @SURFACE2; color: white; }
#linkButton { background: transparent; border: none; color: @MUTED; font-size: 13px; padding: 4px; }
#linkButton:hover { color: white; }
QListWidget#queue { background: transparent; border: none; outline: none; }
QListWidget#queue::item { background: transparent; border: none; margin: 0; padding: 0; }
QListWidget#queue::item:selected, QListWidget#queue::item:hover { background: transparent; }
#songRow { background: @SURFACE; border: 1px solid @BORDER; border-radius: 14px; }
#songRow:hover { border-color: #3b3b5c; }
#songTitle { font-size: 14px; font-weight: 600; }
#songArtist { color: @MUTED; font-size: 12px; }
#songDetail { color: #a5a5c0; font-size: 12px; }
QProgressBar { background: @SURFACE2; border: none; border-radius: 3px; max-height: 6px; min-height: 6px;
               color: transparent; }
QProgressBar::chunk { border-radius: 3px;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 @A1, stop:1 @A2); }
#overallBar { min-height: 10px; max-height: 10px; border-radius: 5px; }
#overallBar::chunk { border-radius: 5px; }
QPlainTextEdit#log { background: #09090f; border: 1px solid @BORDER; border-radius: 12px; padding: 8px;
                     font-family: "JetBrains Mono", "Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono", monospace; font-size: 12px; color: #b9b9d0; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 4px 2px; }
QScrollBar::handle:vertical { background: #33334f; border-radius: 3px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: @A1; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QScrollBar:horizontal { height: 0; }
QComboBox { background: @SURFACE2; border: 1px solid @BORDER; border-radius: 10px; padding: 9px 14px;
            font-size: 14px; min-width: 300px; }
QComboBox:hover { border-color: @A1; }
QComboBox::drop-down { border: none; width: 30px; }
QComboBox::down-arrow { image: url(@CHEVRON); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: @SURFACE2; border: 1px solid @BORDER; border-radius: 8px; padding: 6px;
                              selection-background-color: rgba(139,92,246,0.35); outline: none; }
QToolTip { background: @SURFACE2; color: @TEXT; border: 1px solid @BORDER; padding: 6px 8px; }
QDialog, QMessageBox { background: @SURFACE; }
#songCard { background: @SURFACE; border: 1px solid @BORDER; border-radius: 14px; }
#songCard:hover { border-color: @A1; }
#cardTitle { font-size: 13px; font-weight: 600; }
#cardArtist { color: @MUTED; font-size: 12px; }
#toast { background: @SURFACE2; border: 1px solid @BORDER; border-radius: 12px; padding: 12px 18px;
         font-size: 13px; }
#empty { color: @MUTED; font-size: 15px; }
"""
_CHEVRON = THUMB_DIR.parent / "chevron.svg"
try:
    _CHEVRON.parent.mkdir(parents=True, exist_ok=True)
    _CHEVRON.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
                        'stroke="#a5a5c0" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">'
                        '<polyline points="6 9 12 15 18 9"/></svg>', encoding="utf-8")
except OSError:
    pass
QSS = QSS.replace("@CHEVRON", _CHEVRON.as_posix())
for _k, _v in sorted(C.items(), key=lambda kv: -len(kv[0])):
    QSS = QSS.replace("@" + _k, _v)


_EMOJI_FAMILY: str | None = None


def emoji_font(px: int) -> QFont:
    """The colour-emoji font of this system (Linux, Windows or macOS)."""
    global _EMOJI_FAMILY
    if _EMOJI_FAMILY is None:
        available = set(QFontDatabase.families())
        _EMOJI_FAMILY = next((f for f in ("Noto Color Emoji", "Segoe UI Emoji", "Apple Color Emoji",
                                          "Twemoji", "EmojiOne Color") if f in available), "")
    f = QFont(_EMOJI_FAMILY) if _EMOJI_FAMILY else QFont()
    f.setPixelSize(px)
    return f


def shadow(widget: QWidget, blur: int = 30, alpha: int = 110, dy: int = 8) -> None:
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, dy)
    effect.setColor(QColor(0, 0, 0, alpha))
    widget.setGraphicsEffect(effect)


def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def button(text: str, name: str = "secondary", tip: str | None = None) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    if tip:
        b.setToolTip(tip)
    return b


def gradient_pair(text: str) -> tuple[str, str]:
    return AVATAR_GRADIENTS[int(hashlib.md5(text.lower().encode()).hexdigest(), 16) % len(AVATAR_GRADIENTS)]


def split_song(raw: str) -> tuple[str, str]:
    """'Artist - Title | link' -> ('Artist', 'Title')."""
    text = raw.split("|", 1)[0].strip()
    if text.lower().startswith("usdb:"):
        return "USDB", f"Song #{text[5:].strip()}"
    artist, sep, title = text.partition(" - ")
    return (artist.strip(), title.strip()) if sep else ("", text)


def app_icon() -> QIcon:
    pix = QPixmap(128, 128)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, 128, 128)
    g.setColorAt(0, QColor(C["A1"]))
    g.setColorAt(1, QColor(C["A2"]))
    p.setBrush(g)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(4, 4, 120, 120), 30, 30)
    p.setFont(emoji_font(70))
    p.setPen(QColor("white"))
    p.drawText(QRect(0, 0, 128, 132), Qt.AlignCenter, "🎤")
    p.end()
    return QIcon(pix)


# --------------------------------------------------------------------------- #
# Small widgets
# --------------------------------------------------------------------------- #
class Logo(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(56)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, 44, 44)
        g.setColorAt(0, QColor(C["A1"]))
        g.setColorAt(1, QColor(C["A2"]))
        p.setBrush(g)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(4, 6, 44, 44), 12, 12)
        p.setFont(emoji_font(24))
        p.setPen(QColor("white"))
        p.drawText(QRect(4, 6, 44, 46), Qt.AlignCenter, "🎤")
        f = QFont("Inter")
        f.setPixelSize(17)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor(C["TEXT"]))
        p.drawText(QRect(60, 8, 200, 24), Qt.AlignLeft | Qt.AlignVCenter, "Karaoke Studio")
        f.setPixelSize(11)
        f.setWeight(QFont.Medium)
        p.setFont(f)
        p.setPen(QColor(C["MUTED"]))
        p.drawText(QRect(60, 30, 200, 18), Qt.AlignLeft | Qt.AlignVCenter, "Sing along at home")


class Avatar(QWidget):
    def __init__(self, text: str, size: int = 42):
        super().__init__()
        self.setFixedSize(size, size)
        self.text = text
        words = [w for w in split_song(text)[0].split() if w[:1].isalnum()] or ["♪"]
        self.initials = "".join(w[0] for w in words[:2]).upper()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        a, b = gradient_pair(split_song(self.text)[0] or self.text)
        g = QLinearGradient(0, 0, self.width(), self.height())
        g.setColorAt(0, QColor(a))
        g.setColorAt(1, QColor(b))
        p.setBrush(g)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 12, 12)
        f = QFont("Inter")
        f.setPixelSize(15)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(self.rect(), Qt.AlignCenter, self.initials)


class Pill(QLabel):
    def set_state(self, state: str) -> None:
        text, color = STATES.get(state, (state, C["MUTED"]))
        dot = "●" if state in ACTIVE_STATES else ""
        self.setText(f"{dot} {text}".strip())
        q = QColor(color)
        self.setStyleSheet(
            f"background: rgba({q.red()},{q.green()},{q.blue()},0.16); color: {color};"
            f"border: 1px solid rgba({q.red()},{q.green()},{q.blue()},0.45); border-radius: 11px;"
            "padding: 3px 11px; font-size: 12px; font-weight: 600;")


class Switch(QCheckBox):
    """A pretty animated on/off switch."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)
        self._pos = 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _get_knob(self) -> float:
        return self._pos

    def _set_knob(self, value: float) -> None:
        self._pos = value
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def setChecked(self, on: bool) -> None:  # noqa: N802 (Qt name)
        super().setChecked(on)
        self._anim.stop()
        self._pos = 1.0 if on else 0.0
        self.update()

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        return QSize(56 + fm.horizontalAdvance(self.text()), max(26, fm.height() + 6))

    def hitButton(self, pos: QPoint) -> bool:  # noqa: N802
        return self.contentsRect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        h = 22
        y = (self.height() - h) / 2
        track = QRectF(0, y, 42, h)
        if self._pos > 0:
            g = QLinearGradient(0, 0, 42, 0)
            g.setColorAt(0, QColor(C["A1"]))
            g.setColorAt(1, QColor(C["A2"]))
            p.setOpacity(1.0)
            p.setBrush(QColor(C["SURFACE2"]))
            p.setPen(QPen(QColor(C["BORDER"]), 1))
            p.drawRoundedRect(track, h / 2, h / 2)
            p.setOpacity(self._pos)
            p.setBrush(g)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(track, h / 2, h / 2)
            p.setOpacity(1.0)
        else:
            p.setBrush(QColor(C["SURFACE2"]))
            p.setPen(QPen(QColor(C["BORDER"]), 1))
            p.drawRoundedRect(track, h / 2, h / 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white") if self.isEnabled() else QColor("#777790"))
        x = 3 + self._pos * (42 - h)
        p.drawEllipse(QRectF(x, y + 3, h - 6, h - 6))
        p.setPen(QColor(C["TEXT"] if self.isEnabled() else C["MUTED"]))
        p.drawText(QRect(54, 0, self.width() - 54, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())


class Toast(QLabel):
    """A little message that fades in at the bottom of the window."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setWordWrap(True)
        self.hide()
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._timer = QTimer(self, singleShot=True, timeout=self._fade_out)

    def show_message(self, text: str, kind: str = "info", ms: int = 3500) -> None:
        color = {"ok": C["OK"], "warn": C["WARN"], "fail": C["FAIL"]}.get(kind, C["A1"])
        self.setStyleSheet(f"#toast {{ border-left: 4px solid {color}; }}")
        self.setText(text)
        self.setMaximumWidth(560)
        self.adjustSize()
        par = self.parentWidget()
        self.move((par.width() - self.width()) // 2 + 116, par.height() - self.height() - 124)
        self.raise_()
        self.show()
        self._anim.stop()
        self._anim.setDuration(180)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._timer.start(ms)

    def _fade_out(self) -> None:
        self._anim.stop()
        self._anim.setDuration(400)
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.finished.connect(self._hide_once)
        self._anim.start()

    def _hide_once(self) -> None:
        self._anim.finished.disconnect(self._hide_once)
        self.hide()


class FlowLayout(QLayout):
    """Lays out widgets left to right, wrapping (Qt's flow layout example)."""

    def __init__(self, parent=None, spacing: int = 16):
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
        """Rows of cards, each row centred."""
        m = self.contentsMargins()
        left, right = rect.x() + m.left(), rect.right() - m.right()
        width = right - left + 1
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
        # every row uses the column grid of a full row, so cards line up
        card_w = max((it.sizeHint().width() for r in rows for it in r), default=0)
        per_row = max(1, (width + self._spacing) // (card_w + self._spacing)) if card_w else 1
        grid_w = per_row * card_w + (per_row - 1) * self._spacing
        x0 = left + max(0, (width - grid_w) // 2)
        y = rect.y() + m.top()
        for r in rows:
            x, line_h = x0, 0
            for item in r:
                if not test:
                    item.setGeometry(QRect(QPoint(x, y), item.sizeHint()))
                x += item.sizeHint().width() + self._spacing
                line_h = max(line_h, item.sizeHint().height())
            y += line_h + self._spacing
        return max(0, y - self._spacing) - rect.y() + m.bottom()


# --------------------------------------------------------------------------- #
# Background work
# --------------------------------------------------------------------------- #
class QtLogHandler(logging.Handler):
    def __init__(self, signal):
        super().__init__()
        self.signal = signal
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))

    def emit(self, record):
        try:
            self.signal.emit(self.format(record), record.levelno)
        except RuntimeError:
            pass


class Job(QObject):
    """Runs a download or repair in a worker thread and reports back with signals."""
    event = Signal(str, object)
    log_line = Signal(str, int)
    login_request = Signal(str, bool, str)
    finished = Signal(int, str)

    def __init__(self, kind: str, args: argparse.Namespace, songs=None, folders=None):
        super().__init__()
        self.kind, self.args, self.songs, self.folders = kind, args, songs, folders
        self._answer = None
        self._answered = threading.Event()

    @Slot()
    def run(self) -> None:
        handler = QtLogHandler(self.log_line)
        core.log.addHandler(handler)
        core.log.setLevel(logging.INFO)
        core.CANCEL.clear()
        core.set_event_handler(lambda e, d: self.event.emit(e, d))
        core.login_prompt = self._prompt
        lock = None
        code, error = 1, ""
        try:
            self.args.output.mkdir(parents=True, exist_ok=True)
            lock = core.acquire_lock(self.args.output)
            if lock is None:
                raise SystemExit("Another download is already running in this output folder.")
            self.args.browser_setup = core.choose_browser(self.args)
            if self.kind == "download":
                code = core.run_songs(self.args, self.songs)
            else:
                code = core.repair_library(self.args, self.folders)
        except core.Cancelled:
            code, error = -1, "Stopped"
        except SystemExit as exc:
            code, error = 1, str(exc.code) if not isinstance(exc.code, int) else "Stopped with an error"
        except Exception as exc:  # show it instead of crashing the app
            code, error = 1, f"{type(exc).__name__}: {exc}"
            core.log.error(traceback.format_exc())
        finally:
            core.set_event_handler(None)
            core.login_prompt = None
            core.log.removeHandler(handler)
            if lock:
                lock.close()
            self.finished.emit(code, error)

    def _prompt(self, label: str, headless: bool, error: str):
        self._answer = None
        self._answered.clear()
        self.login_request.emit(label, headless, error)
        while not self._answered.wait(0.2):
            if core.CANCEL.is_set():
                return None
        return self._answer

    def answer_login(self, answer) -> None:  # called from the GUI thread
        self._answer = answer
        self._answered.set()


class CheckJob(QObject):
    result = Signal(str, list)   # folder, problems
    progress = Signal(int, int)
    finished = Signal()

    def __init__(self, folders: list[Path], args):
        super().__init__()
        self.folders, self.args = folders, args
        self.stop = False

    @Slot()
    def run(self):
        for i, folder in enumerate(self.folders, 1):
            if self.stop:
                break
            try:
                problems = [str(p) for p in core.check_song_folder(folder, self.args)]
            except OSError as exc:
                problems = [str(exc)]
            self.result.emit(str(folder), problems)
            self.progress.emit(i, len(self.folders))
        self.finished.emit()


class ThumbSignals(QObject):
    ready = Signal(str, str)


class ThumbTask(QRunnable):
    def __init__(self, folder: Path, signals: ThumbSignals):
        super().__init__()
        self.folder, self.signals = folder, signals

    def run(self):
        media = sorted(self.folder.glob("*.mp4"))
        if not media:
            return
        mp4 = media[0]
        key = hashlib.md5(f"{mp4}:{mp4.stat().st_mtime}".encode()).hexdigest()
        out = THUMB_DIR / f"{key}.jpg"
        if not out.exists():
            THUMB_DIR.mkdir(parents=True, exist_ok=True)
            seconds = core.media_seconds(mp4) or 60
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{seconds * 0.3:.1f}", "-i", str(mp4),
                            "-frames:v", "1", "-vf", "scale=440:-2", "-q:v", "4", str(out)],
                           capture_output=True, timeout=60)
        if out.exists():
            self.signals.ready.emit(str(self.folder), str(out))


# --------------------------------------------------------------------------- #
# Download page
# --------------------------------------------------------------------------- #
class SongRow(QFrame):
    remove_requested = Signal(str)

    def __init__(self, raw: str):
        super().__init__()
        self.raw = raw
        self.state = "queued"
        self.folder = ""
        self.setObjectName("songRow")
        artist, title = split_song(raw)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(14)
        lay.addWidget(Avatar(raw))
        texts = QVBoxLayout()
        texts.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = label(title or raw, "songTitle")
        self.artist = label(artist, "songArtist")
        top.addWidget(self.title)
        top.addWidget(self.artist)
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
        self.pill = Pill()
        self.pill.set_state("queued")
        lay.addWidget(self.pill, 0, Qt.AlignVCenter)
        self.open_btn = button("📁", "iconButton", "Open the song's folder")
        self.open_btn.clicked.connect(self._open)
        self.open_btn.hide()
        lay.addWidget(self.open_btn)
        self.remove_btn = button("✕", "iconButton", "Remove from the queue")
        self.remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.raw))
        lay.addWidget(self.remove_btn)
        self._kind = "mp3"
        self._video = True

    def set_state(self, state: str, detail: str | None = None) -> None:
        self.state = state
        self.pill.set_state(state)
        if detail is not None:
            self.detail.setText(detail)
            self.detail.setToolTip(detail)
        self.bar.setVisible(state in ("downloading", "checking"))
        if state == "checking":
            self.bar.setValue(1000)

    def set_kind(self, kind: str, video: bool) -> None:
        self._kind, self._video = kind, video
        self.bar.setValue(0 if kind == "mp3" else 500)

    def set_fraction(self, fraction: float) -> None:
        if not self._video:
            value = fraction
        else:
            value = fraction * 0.5 + (0.5 if self._kind == "mp4" else 0.0)
        self.bar.setValue(int(value * 1000))

    def set_folder(self, folder: str) -> None:
        self.folder = folder
        self.open_btn.setVisible(bool(folder) and Path(folder).exists())

    def _open(self) -> None:
        if self.folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder))


class PasteDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Paste songs")
        self.resize(560, 460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(12)
        lay.addWidget(label("Paste a song list", "sectionTitle"))
        lay.addWidget(label("One song per line, as  Artist - Title.  Lines starting with # are ignored. "
                            "You can add  | <YouTube link>  to force a video, or write  usdb:12345.",
                            "hint", wrap=True))
        self.text = QPlainTextEdit()
        self.text.setObjectName("log")
        self.text.setPlaceholderText("Queen - Bohemian Rhapsody\nABBA - Dancing Queen\n…")
        lay.addWidget(self.text, 1)
        row = QHBoxLayout()
        row.addStretch()
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        ok = button("Add to queue", "primary")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def lines(self) -> list[str]:
        return self.text.toPlainText().splitlines()


class DownloadPage(QWidget):
    start_requested = Signal()
    stop_requested = Signal()
    queue_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.rows: dict[str, SongRow] = {}
        self.items: dict[str, QListWidgetItem] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(36, 30, 36, 24)
        root.setSpacing(18)

        head = QVBoxLayout()
        head.setSpacing(4)
        head.addWidget(label("Download songs", "h1"))
        head.addWidget(label("Lyrics come from USDB, audio and video from YouTube. "
                             "Every song is checked and repaired automatically.", "subtitle"))
        root.addLayout(head)

        add_card = QFrame()
        add_card.setObjectName("card")
        shadow(add_card, 24, 70, 6)
        ac = QVBoxLayout(add_card)
        ac.setContentsMargins(18, 16, 18, 16)
        ac.setSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.input = QLineEdit()
        self.input.setPlaceholderText("Artist - Title      e.g.  Bruno Mars - Just The Way You Are")
        self.input.returnPressed.connect(self._add_from_input)
        row.addWidget(self.input, 1)
        add = button("＋  Add", "primary")
        add.clicked.connect(self._add_from_input)
        row.addWidget(add)
        ac.addLayout(row)
        tools = QHBoxLayout()
        tools.setSpacing(8)
        paste = button("📋  Paste list")
        paste.clicked.connect(self._paste)
        imp = button("📂  Import .txt")
        imp.clicked.connect(self._import)
        exp = button("💾  Export")
        exp.clicked.connect(self._export)
        self.clear_done = button("🧹  Clear finished")
        self.clear_done.clicked.connect(self._clear_finished)
        self.clear_all = button("Clear all")
        self.clear_all.clicked.connect(self._clear_all)
        for b in (paste, imp, exp, self.clear_done):
            tools.addWidget(b)
        tools.addStretch()
        self.count_label = label("", "statLabel")
        tools.addWidget(self.count_label)
        tools.addWidget(self.clear_all)
        ac.addLayout(tools)
        root.addWidget(add_card)

        self.stack = QStackedWidget()
        self.queue = QListWidget()
        self.queue.setObjectName("queue")
        self.queue.setSpacing(5)
        self.queue.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.queue.setSelectionMode(QListWidget.NoSelection)
        self.queue.setFocusPolicy(Qt.NoFocus)
        empty = QWidget()
        el = QVBoxLayout(empty)
        el.addStretch()
        big = label("🎶", "empty")
        big.setStyleSheet("font-size: 54px;")
        big.setAlignment(Qt.AlignCenter)
        el.addWidget(big)
        msg = label("Your queue is empty.\nAdd a song above, or paste a whole list.", "empty")
        msg.setAlignment(Qt.AlignCenter)
        el.addWidget(msg)
        el.addStretch()
        self.stack.addWidget(empty)
        self.stack.addWidget(self.queue)
        root.addWidget(self.stack, 1)

        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(4000)
        self.log.setFixedHeight(190)
        self.log.hide()
        root.addWidget(self.log)

        bar_card = QFrame()
        bar_card.setObjectName("card")
        shadow(bar_card, 30, 90, 8)
        bc = QHBoxLayout(bar_card)
        bc.setContentsMargins(20, 16, 16, 16)
        bc.setSpacing(16)
        status = QVBoxLayout()
        status.setSpacing(8)
        top = QHBoxLayout()
        self.status = label("Ready", "sectionTitle")
        top.addWidget(self.status)
        top.addStretch()
        self.log_toggle = button("Show log ▾", "linkButton")
        self.log_toggle.clicked.connect(self._toggle_log)
        top.addWidget(self.log_toggle)
        status.addLayout(top)
        self.overall = QProgressBar()
        self.overall.setObjectName("overallBar")
        self.overall.setRange(0, 1000)
        self.overall.setTextVisible(False)
        status.addWidget(self.overall)
        bc.addLayout(status, 1)
        self.stop_btn = button("■  Stop", "danger")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_requested)
        bc.addWidget(self.stop_btn)
        self.start_btn = button("▶  Start", "primary")
        self.start_btn.setProperty("big", True)
        self.start_btn.setStyleSheet("font-size: 16px; padding: 13px 34px; border-radius: 12px;")
        self.start_btn.clicked.connect(self.start_requested)
        bc.addWidget(self.start_btn)
        root.addWidget(bar_card)
        self._update_counts()

    # ----- queue management
    def add_lines(self, lines) -> int:
        added = 0
        for line in lines:
            raw = line.strip()
            if not raw or raw.startswith("#") or raw in self.rows:
                continue
            row = SongRow(raw)
            row.remove_requested.connect(self.remove)
            item = QListWidgetItem()
            item.setSizeHint(QSize(100, 78))
            self.queue.addItem(item)
            self.queue.setItemWidget(item, row)
            self.rows[raw], self.items[raw] = row, item
            added += 1
        self._update_counts()
        if added:
            self.queue_changed.emit()
        return added

    def remove(self, raw: str) -> None:
        if raw in self.rows and self.rows[raw].state not in ACTIVE_STATES:
            item = self.items.pop(raw)
            self.rows.pop(raw)
            self.queue.takeItem(self.queue.row(item))
            self._update_counts()
            self.queue_changed.emit()

    def lines(self) -> list[str]:
        return list(self.rows)

    def pending(self) -> list[str]:
        return [raw for raw, r in self.rows.items() if r.state in ("queued", "fail", "stopped")]

    def set_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        for w in (self.clear_done, self.clear_all):
            w.setEnabled(not running)
        for r in self.rows.values():
            r.remove_btn.setEnabled(not running)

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

    def _add_from_input(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        if self.add_lines([text]):
            self.input.clear()
            self.queue.scrollToBottom()
        else:
            self.window().toast("That song is already in the queue.", "warn")

    def _paste(self) -> None:
        dlg = PasteDialog(self.window())
        if dlg.exec():
            n = self.add_lines(dlg.lines())
            self.window().toast(f"Added {n} song{'s' * (n != 1)}.", "ok")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import a song list", str(APP_DIR), "Text files (*.txt)")
        if path:
            n = self.add_lines(Path(path).read_text(encoding="utf-8").splitlines())
            self.window().toast(f"Imported {n} song{'s' * (n != 1)} from {Path(path).name}.", "ok")

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export the queue", str(APP_DIR / "songs_queue.txt"),
                                              "Text files (*.txt)")
        if path:
            Path(path).write_text("\n".join(self.lines()) + "\n", encoding="utf-8")
            self.window().toast(f"Saved {len(self.rows)} songs to {Path(path).name}.", "ok")

    def _clear_finished(self) -> None:
        for raw in [r for r, row in self.rows.items() if row.state in ("ok", "warn")]:
            self.remove(raw)

    def _clear_all(self) -> None:
        if self.rows and QMessageBox.question(self, "Clear queue", "Remove every song from the queue?") \
                == QMessageBox.Yes:
            for raw in list(self.rows):
                self.remove(raw)

    def _toggle_log(self) -> None:
        self.log.setVisible(not self.log.isVisible())
        self.log_toggle.setText("Hide log ▴" if self.log.isVisible() else "Show log ▾")

    # ----- progress
    def append_log(self, text: str, level: int) -> None:
        color = {logging.WARNING: C["WARN"], logging.ERROR: C["FAIL"]}.get(level)
        if color:
            text = f'<span style="color:{color}">{text.replace("<", "&lt;")}</span>'
        else:
            text = text.replace("<", "&lt;")
        self.log.appendHtml(text)

    def on_event(self, event: str, data: dict, video: bool) -> None:
        row = self.rows.get(data.get("song") or "")
        if event == "song_state" and row:
            row.set_state(data["state"], data.get("detail"))
            if data.get("kind"):
                row.set_kind(data["kind"], video)
        elif event == "download_progress" and row:
            row.set_fraction(data.get("fraction", 0.0))
        elif event == "song_done" and row:
            notes = data.get("notes") or []
            detail = "; ".join(notes) if notes else ("Lyrics, MP3 and MP4 ready" if video else "Lyrics and MP3 ready")
            row.set_state(data["state"], detail)
            row.set_folder(data.get("folder", ""))
            self._update_counts()


# --------------------------------------------------------------------------- #
# Library page
# --------------------------------------------------------------------------- #
class Thumb(QWidget):
    def __init__(self, title: str, w: int, h: int):
        super().__init__()
        self.setFixedSize(w, h)
        self.title = title
        self.pix: QPixmap | None = None
        self.badge = "…"
        self.badge_color = C["MUTED"]

    def set_pixmap(self, path: str) -> None:
        self.pix = QPixmap(path)
        self.update()

    def set_badge(self, text: str, color: str) -> None:
        self.badge, self.badge_color = text, color
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(0, 0, self.width(), self.height())
        clip = QPainterPath()
        clip.setFillRule(Qt.WindingFill)
        clip.addRoundedRect(r, 13, 13)
        clip.addRect(QRectF(0, r.height() / 2, r.width(), r.height() / 2))  # square bottom corners
        p.setClipPath(clip.simplified())
        if self.pix and not self.pix.isNull():
            scaled = self.pix.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap((self.width() - scaled.width()) // 2, (self.height() - scaled.height()) // 2, scaled)
            g = QLinearGradient(0, r.height() * 0.55, 0, r.height())
            g.setColorAt(0, QColor(0, 0, 0, 0))
            g.setColorAt(1, QColor(0, 0, 0, 120))
            p.fillRect(r, g)
        else:
            a, b = gradient_pair(self.title)
            g = QLinearGradient(0, 0, r.width(), r.height())
            g.setColorAt(0, QColor(a))
            g.setColorAt(1, QColor(b))
            p.fillRect(r, g)
            p.setFont(emoji_font(38))
            p.setPen(QColor(255, 255, 255, 200))
            p.drawText(r, Qt.AlignCenter, "🎵")
        p.setClipping(False)
        q = QColor(self.badge_color)
        badge = QRectF(r.width() - 34, 8, 26, 26)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(13, 13, 23, 210))
        p.drawEllipse(badge)
        p.setBrush(QColor(q.red(), q.green(), q.blue(), 230))
        p.drawEllipse(badge.adjusted(3, 3, -3, -3))
        f = QFont("Inter")
        f.setPixelSize(12)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(badge, Qt.AlignCenter, self.badge)


class SongCard(QFrame):
    play = Signal(str)
    repair = Signal(str)
    delete = Signal(str)

    W, TH = 214, 120

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder
        self.problems: list[str] | None = None
        self.setObjectName("songCard")
        self.setFixedWidth(self.W)
        self.setCursor(Qt.PointingHandCursor)
        artist, title = split_song(folder.name)
        self.search_text = folder.name.lower()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 10)
        lay.setSpacing(4)
        self.thumb = Thumb(folder.name, self.W - 2, self.TH)
        lay.addWidget(self.thumb, 0, Qt.AlignHCenter)
        inner = QVBoxLayout()
        inner.setContentsMargins(12, 6, 12, 0)
        inner.setSpacing(1)
        fm_t = QFontMetrics(QFont("Inter", 10, QFont.DemiBold))
        t = label(fm_t.elidedText(title or folder.name, Qt.ElideRight, self.W - 26), "cardTitle")
        t.setToolTip(folder.name)
        a = label(QFontMetrics(QFont("Inter", 9)).elidedText(artist, Qt.ElideRight, self.W - 26), "cardArtist")
        inner.addWidget(t)
        inner.addWidget(a)
        lay.addLayout(inner)
        actions = QHBoxLayout()
        actions.setContentsMargins(8, 2, 8, 0)
        actions.setSpacing(2)
        self.play_btn = button("▶", "iconButton", "Play the video")
        self.play_btn.clicked.connect(lambda: self.play.emit(str(self.folder)))
        folder_btn = button("📁", "iconButton", "Open folder")
        folder_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))))
        self.repair_btn = button("🔧", "iconButton", "Repair this song")
        self.repair_btn.clicked.connect(lambda: self.repair.emit(str(self.folder)))
        self.repair_btn.hide()
        del_btn = button("🗑", "iconButton", "Delete this song")
        del_btn.clicked.connect(lambda: self.delete.emit(str(self.folder)))
        for b in (self.play_btn, folder_btn, self.repair_btn):
            actions.addWidget(b)
        actions.addStretch()
        actions.addWidget(del_btn)
        lay.addLayout(actions)

    def set_problems(self, problems: list[str]) -> None:
        self.problems = problems
        meta = core.load_meta(self.folder)
        if problems:
            self.thumb.set_badge("✕", C["FAIL"])
            self.setToolTip("Problems:\n• " + "\n• ".join(problems))
        elif meta.get("video_from_search"):
            self.thumb.set_badge("!", C["WARN"])
            self.setToolTip("OK, but the video came from a YouTube search:\ncheck that the lyrics are in time.")
        else:
            self.thumb.set_badge("✓", C["OK"])
            self.setToolTip("Lyrics, MP3 and MP4 all OK")
        self.repair_btn.setVisible(bool(problems))

    def mouseDoubleClickEvent(self, _):  # noqa: N802
        self.play.emit(str(self.folder))


class LibraryPage(QWidget):
    repair_requested = Signal(list)

    def __init__(self, main):
        super().__init__()
        self.setObjectName("page")
        self.main = main
        self.cards: dict[str, SongCard] = {}
        self.check_thread: QThread | None = None
        self.check_job: CheckJob | None = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self.thumb_signals = ThumbSignals()
        self.thumb_signals.ready.connect(self._thumb_ready)

        root = QVBoxLayout(self)
        root.setContentsMargins(36, 30, 36, 20)
        root.setSpacing(16)
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(4)
        titles.addWidget(label("Library", "h1"))
        self.stats = label("", "subtitle")
        titles.addWidget(self.stats)
        head.addLayout(titles, 1)
        self.check_btn = button("🔍  Check all")
        self.check_btn.clicked.connect(self.refresh)
        self.repair_btn = button("🔧  Repair problems", "primary")
        self.repair_btn.clicked.connect(self._repair_all)
        open_btn = button("📂  Open folder")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.main.output_dir()))))
        for b in (open_btn, self.check_btn, self.repair_btn):
            head.addWidget(b, 0, Qt.AlignBottom)
        root.addLayout(head)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔎  Search songs or artists")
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
        root.addLayout(bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.grid_host = QWidget()
        self.flow = FlowLayout(self.grid_host, spacing=16)
        self.flow.setContentsMargins(2, 4, 2, 20)
        self.scroll.setWidget(self.grid_host)
        root.addWidget(self.scroll, 1)
        self.empty = label("No songs yet. Download some on the Download page 🎤", "empty")
        self.empty.setAlignment(Qt.AlignCenter)
        root.addWidget(self.empty, 1)
        self.empty.hide()
        self.no_match = label("No songs match. Try another search or filter.", "empty")
        self.no_match.setAlignment(Qt.AlignCenter)
        root.addWidget(self.no_match, 1)
        self.no_match.hide()

    def set_busy(self, busy: bool) -> None:
        self.repair_btn.setEnabled(not busy)
        for c in self.cards.values():
            c.repair_btn.setEnabled(not busy)

    def refresh(self) -> None:
        out = self.main.output_dir()
        folders = core.song_folders(out) if out.exists() else []
        wanted = {str(f) for f in folders}
        for key in [k for k in self.cards if k not in wanted]:
            card = self.cards.pop(key)
            self.flow.removeWidget(card)
            card.deleteLater()
        for f in folders:
            if str(f) not in self.cards:
                card = SongCard(f)
                card.play.connect(self._play)
                card.repair.connect(lambda folder: self.repair_requested.emit([folder]))
                card.delete.connect(self._delete)
                self.cards[str(f)] = card
                self.flow.addWidget(card)
                self.pool.start(ThumbTask(f, self.thumb_signals))
        # keep the grid alphabetical
        items = sorted((self.flow.takeAt(0) for _ in range(self.flow.count())),
                       key=lambda it: it.widget().folder.name.lower())
        for it in items:
            self.flow.addItem(it)
        self.empty.setVisible(not folders)
        self.scroll.setVisible(bool(folders))
        self._start_check(folders)
        self._filter()

    def refresh_folders(self, folders: list[str]) -> None:
        self.refresh()

    def _start_check(self, folders: list[Path]) -> None:
        if self.check_job:
            self.check_job.stop = True
        self.check_btn.setEnabled(False)
        self.check_thread = QThread(self)
        self.check_job = CheckJob(folders, self.main.build_args())
        self.check_job.moveToThread(self.check_thread)
        self.check_thread.started.connect(self.check_job.run)
        self.check_job.result.connect(self._check_result)
        self.check_job.progress.connect(self._check_progress)
        self.check_job.finished.connect(self.check_thread.quit)
        self.check_job.finished.connect(self._check_finished)
        self.check_thread.finished.connect(self.check_thread.deleteLater)
        self.check_thread.start()
        self._update_stats(checking=(0, len(folders)))

    @Slot(int, int)
    def _check_progress(self, i: int, n: int) -> None:
        self._update_stats(checking=(i, n))

    @Slot()
    def _check_finished(self) -> None:
        if self.sender() is not self.check_job:
            return  # an older check that was replaced
        self.check_btn.setEnabled(True)
        self._update_stats()
        self._filter()

    @Slot(str, list)
    def _check_result(self, folder: str, problems: list) -> None:
        if folder in self.cards:
            self.cards[folder].set_problems(problems)

    def _update_stats(self, checking=None) -> None:
        n = len(self.cards)
        size = sum(f.stat().st_size for c in self.cards.values() for f in c.folder.glob("*") if f.is_file()) \
            if checking is None else None
        bad = sum(1 for c in self.cards.values() if c.problems)
        text = f"{n} song{'s' * (n != 1)}"
        if size is not None:
            text += f"  ·  {size / 1e9:.1f} GB"
        if checking:
            text += f"  ·  checking {checking[0]}/{checking[1]}…"
        else:
            text += "  ·  " + ("all OK ✓" if not bad else f"{bad} with problems")
        self.stats.setText(text)
        self.repair_btn.setVisible(bool(bad))

    def _filter(self) -> None:
        q = self.search.text().strip().lower()
        mode = self.filters.checkedId()
        for c in self.cards.values():
            show = q in c.search_text
            if mode == 1:
                show = show and bool(c.problems)
            elif mode == 2:
                show = show and bool(core.load_meta(c.folder).get("video_from_search"))
            c.setVisible(show)
        shown = sum(not c.isHidden() for c in self.cards.values())
        self.no_match.setVisible(bool(self.cards) and shown == 0)
        self.scroll.setVisible(shown > 0)
        self.flow.invalidate()
        self.grid_host.updateGeometry()

    @Slot(str, str)
    def _thumb_ready(self, folder: str, path: str) -> None:
        if folder in self.cards:
            self.cards[folder].thumb.set_pixmap(path)

    def _play(self, folder: str) -> None:
        media = sorted(Path(folder).glob("*.mp4")) or sorted(Path(folder).glob("*.mp3"))
        if media:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(media[0])))

    def _delete(self, folder: str) -> None:
        name = Path(folder).name
        if QMessageBox.question(self, "Delete song", f"Delete “{name}” and all its files?") != QMessageBox.Yes:
            return
        out = self.main.output_dir().resolve()
        target = Path(folder).resolve()
        if target.parent != out:  # only ever delete a song folder inside the library
            return
        shutil.rmtree(target)
        self.main.toast(f"Deleted {name}.", "ok")
        self.refresh()

    def _repair_all(self) -> None:
        broken = [str(c.folder) for c in self.cards.values() if c.problems]
        if broken:
            self.repair_requested.emit(broken)
        else:
            self.main.toast("Nothing to repair, every song is OK.", "ok")


# --------------------------------------------------------------------------- #
# Settings page
# --------------------------------------------------------------------------- #
@dataclass
class Settings:
    output: str
    browser: str
    profile: str
    quality: int          # 0 = audio only
    remove_tilde: bool
    retry: bool
    headless: bool
    yt_cookies: bool


class SettingsPage(QWidget):
    changed = Signal()

    def __init__(self, qs: QSettings):
        super().__init__()
        self.setObjectName("page")
        self.qs = qs
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        host = QWidget()
        host.setObjectName("page")
        scroll.setWidget(host)
        root = QVBoxLayout(host)
        root.setContentsMargins(36, 30, 36, 30)
        root.setSpacing(18)
        head = QVBoxLayout()
        head.setSpacing(4)
        head.addWidget(label("Settings", "h1"))
        head.addWidget(label("Saved automatically.", "subtitle"))
        root.addLayout(head)

        # --- browser
        card, lay = self._card("🌐  Browser for USDB",
                               "USDB needs you to be logged in. The app borrows the login of a browser "
                               "you already use. It works on a copy, so your browser can stay open.")
        row = QHBoxLayout()
        self.browser = QComboBox()
        row.addWidget(self.browser)
        refresh = button("↻  Refresh")
        refresh.clicked.connect(self.detect_browsers)
        row.addWidget(refresh)
        row.addStretch()
        lay.addLayout(row)
        self.browser_hint = label("", "hint", wrap=True)
        lay.addWidget(self.browser_hint)
        prow = QHBoxLayout()
        prow.addWidget(label("Profile (optional)", "hint"))
        self.profile = QLineEdit()
        self.profile.setPlaceholderText("Default   ·   e.g. “Profile 1”, or a Firefox profile name")
        self.profile.setMaximumWidth(380)
        prow.addWidget(self.profile)
        prow.addStretch()
        lay.addLayout(prow)
        root.addWidget(card)

        # --- output
        card, lay = self._card("📁  Library folder", "Every song gets its own folder in here.")
        row = QHBoxLayout()
        self.output = QLineEdit()
        row.addWidget(self.output, 1)
        browse = button("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        lay.addLayout(row)
        root.addWidget(card)

        # --- downloads
        card, lay = self._card("🎬  Downloads", "")
        row = QHBoxLayout()
        row.addWidget(label("Video quality", "hint"))
        self.quality = QComboBox()
        for text, value in (("Audio only (no video)", 0), ("480p", 480), ("720p  (recommended)", 720),
                            ("1080p", 1080)):
            self.quality.addItem(text, value)
        row.addWidget(self.quality)
        row.addStretch()
        lay.addLayout(row)
        self.remove_tilde = Switch("Remove “~” held-note markers from the lyrics")
        self.retry = Switch("Automatically give failed songs a second try")
        self.headless = Switch("Hide the browser window while it works")
        self.yt_cookies = Switch("Always use my browser's YouTube login for downloads")
        for w, hint in ((self.remove_tilde, "For karaoke apps that show the “~” on screen."),
                        (self.retry, "Recommended. Songs that still fail are listed at the end."),
                        (self.headless, "If USDB needs a login, you can still sign in with your username "
                                        "and password."),
                        (self.yt_cookies, "Normally turned on by itself only when YouTube asks for it.")):
            lay.addWidget(w)
            h = label(hint, "hint")
            h.setContentsMargins(54, 0, 0, 6)
            lay.addWidget(h)
        root.addWidget(card)

        # --- maintenance
        card, lay = self._card("🛠  Maintenance",
                               "YouTube changes often. If downloads start failing, updating yt-dlp usually fixes it.")
        row = QHBoxLayout()
        self.update_btn = button("⬆  Update yt-dlp")
        self.update_btn.clicked.connect(self._update_ytdlp)
        row.addWidget(self.update_btn)
        self.ytdlp_version = label("", "hint")
        row.addWidget(self.ytdlp_version)
        row.addStretch()
        lay.addLayout(row)
        root.addWidget(card)
        root.addStretch()

        self._load()
        for w in (self.remove_tilde, self.retry, self.headless, self.yt_cookies):
            w.toggled.connect(self._save)
        self.browser.currentIndexChanged.connect(self._save)
        self.quality.currentIndexChanged.connect(self._save)
        self.profile.editingFinished.connect(self._save)
        self.profile.editingFinished.connect(self.detect_browsers)
        self.output.editingFinished.connect(self._save)
        self._show_ytdlp_version()

    def _card(self, title: str, hint: str):
        card = QFrame()
        card.setObjectName("card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(label(title, "sectionTitle"))
        if hint:
            lay.addWidget(label(hint, "hint", wrap=True))
        return card, lay

    def _load(self) -> None:
        g = self.qs.value
        self.output.setText(g("output", str(APP_DIR / "karaoke_songs")))
        self.profile.setText(g("profile", ""))
        q = int(g("quality", 720))
        self.quality.setCurrentIndex(max(0, self.quality.findData(q)))
        self.remove_tilde.setChecked(g("remove_tilde", True, type=bool))
        self.retry.setChecked(g("retry", True, type=bool))
        self.headless.setChecked(g("headless", False, type=bool))
        self.yt_cookies.setChecked(g("yt_cookies", False, type=bool))
        self.detect_browsers()

    def _save(self, *_):
        v = self.values()
        for k, val in v.__dict__.items():
            self.qs.setValue(k, val)
        self.changed.emit()

    def values(self) -> Settings:
        return Settings(
            output=self.output.text().strip() or str(APP_DIR / "karaoke_songs"),
            browser=self.browser.currentData() or "auto",
            profile=self.profile.text().strip(),
            quality=self.quality.currentData() if self.quality.currentData() is not None else 720,
            remove_tilde=self.remove_tilde.isChecked(),
            retry=self.retry.isChecked(),
            headless=self.headless.isChecked(),
            yt_cookies=self.yt_cookies.isChecked(),
        )

    def detect_browsers(self) -> None:
        wanted = self.browser.currentData() or self.qs.value("browser", "auto")
        ns = argparse.Namespace(browser_binary=None, browser_data=None,
                                browser_profile=self.profile.text().strip() or None)
        found = []
        for name, kind in core.BROWSERS.items():
            setup = core.resolve_browser(name, ns)
            found.append((name, kind.label, setup, bool(setup and core.has_usdb_cookie(setup))))
        self.browser_status = found
        self.browser.blockSignals(True)
        self.browser.clear()
        logged = [f for f in found if f[3]]
        auto_label = f"Automatic  →  {logged[0][1]} (logged in)" if logged else "Automatic"
        self.browser.addItem("✨  " + auto_label, "auto")
        for name, lab, setup, ok in found:
            if setup:
                self.browser.addItem(f"{'🟢' if ok else '🟡'}  {lab}  —  "
                                     f"{'logged in to USDB' if ok else 'not logged in to USDB'}", name)
            else:
                self.browser.addItem(f"⚪  {lab}  —  not installed", name)
                item = self.browser.model().item(self.browser.count() - 1)
                item.setEnabled(False)
        idx = self.browser.findData(wanted)
        self.browser.setCurrentIndex(max(0, idx))
        self.browser.blockSignals(False)
        if logged:
            self.browser_hint.setText("🟢 means the browser is logged in to usdb.animux.de and ready to use.")
        else:
            self.browser_hint.setText("No browser is logged in to USDB yet. Open usdb.animux.de in one of them "
                                      "and log in (or the app will ask you when it starts).")
        self.changed.emit()

    def browser_summary(self) -> tuple[str, str]:
        """(text, color) for the sidebar."""
        choice = self.browser.currentData() or "auto"
        status = getattr(self, "browser_status", [])
        if choice == "auto":
            logged = [f for f in status if f[3]]
            if logged:
                return f"{logged[0][1]} · USDB login OK", C["OK"]
            return "No USDB login found", C["WARN"]
        for name, lab, setup, ok in status:
            if name == choice:
                return (f"{lab} · USDB login OK", C["OK"]) if ok else (f"{lab} · not logged in", C["WARN"])
        return "Browser not found", C["FAIL"]

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Library folder", self.output.text())
        if path:
            self.output.setText(path)
            self._save()

    def _show_ytdlp_version(self) -> None:
        try:
            import yt_dlp.version
            self.ytdlp_version.setText(f"Installed: yt-dlp {yt_dlp.version.__version__}")
        except ImportError:
            self.ytdlp_version.setText("yt-dlp is not installed")

    def _update_ytdlp(self) -> None:
        self.update_btn.setEnabled(False)
        self.ytdlp_version.setText("Updating…")
        proc = QProcess(self)
        proc.finished.connect(lambda code, _status: self._updated(code, proc))
        proc.start(sys.executable, ["-m", "pip", "install", "-q", "-U", "yt-dlp[default]"])

    def _updated(self, code: int, proc: QProcess) -> None:
        self.update_btn.setEnabled(True)
        if code == 0:
            out = subprocess.run([sys.executable, "-c", "import yt_dlp.version as v; print(v.__version__)"],
                                 capture_output=True, text=True).stdout.strip()
            self.ytdlp_version.setText(f"Up to date: yt-dlp {out}  (restart the app to use a new version)")
            self.window().toast("yt-dlp is up to date.", "ok")
        else:
            err = bytes(proc.readAllStandardError()).decode(errors="replace").strip().splitlines()
            self.ytdlp_version.setText("Update failed: " + (err[-1] if err else f"exit code {code}"))
            self.window().toast("Updating yt-dlp failed.", "fail")


# --------------------------------------------------------------------------- #
# Login dialog
# --------------------------------------------------------------------------- #
class LoginDialog(QDialog):
    def __init__(self, parent, browser_label: str, headless: bool, error: str):
        super().__init__(parent)
        self.setWindowTitle("Log in to USDB")
        self.setMinimumWidth(500)
        self.answer = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 24, 26, 22)
        lay.setSpacing(12)
        lay.addWidget(label("🔑  USDB needs you to log in", "sectionTitle"))
        if error:
            err = label(error)
            err.setStyleSheet(f"color: {C['FAIL']}; font-weight: 600;")
            lay.addWidget(err)
        if not headless:
            lay.addWidget(label(f"A {browser_label} window opened by this app shows the USDB page. Log in "
                                "there, then click “I'm logged in”.", "hint", wrap=True))
            b = button(f"✓  I'm logged in in {browser_label}", "primary")
            b.clicked.connect(lambda: self._done(("browser", None)))
            lay.addWidget(b)
            lay.addWidget(label("— or use your username and password —", "hint"), 0, Qt.AlignHCenter)
        else:
            lay.addWidget(label("The browser is hidden, so log in with your USDB username and password.",
                                "hint", wrap=True))
        self.user = QLineEdit()
        self.user.setPlaceholderText("USDB username")
        self.pw = QLineEdit()
        self.pw.setPlaceholderText("Password")
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw.returnPressed.connect(self._creds)
        lay.addWidget(self.user)
        lay.addWidget(self.pw)
        lay.addWidget(label("Your password is only used for this session and never saved.", "hint"))
        row = QHBoxLayout()
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        login = button("Log in", "primary" if headless else "secondary")
        login.clicked.connect(self._creds)
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(login)
        lay.addLayout(row)

    def _creds(self) -> None:
        if self.user.text().strip() and self.pw.text():
            self._done(("credentials", (self.user.text().strip(), self.pw.text())))

    def _done(self, answer) -> None:
        self.answer = answer
        self.accept()


# --------------------------------------------------------------------------- #
# Main window
# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Karaoke Studio")
        self.setWindowIcon(app_icon())
        self.resize(1320, 860)
        self.setMinimumSize(1080, 700)
        self.qs = QSettings("usdb_karaoke", "Karaoke Studio")
        self.job: Job | None = None
        self.job_thread: QThread | None = None
        self.overall_step = (0, 0, 0)

        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(232)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(14, 18, 14, 18)
        sl.setSpacing(6)
        sl.addWidget(Logo())
        sl.addSpacing(18)
        self.nav = QButtonGroup(self)
        self.pages = QStackedWidget()
        self.settings = SettingsPage(self.qs)
        self.download = DownloadPage()
        self.library = LibraryPage(self)
        for i, (icon, name, page) in enumerate((("⬇", "Download", self.download), ("🎵", "Library", self.library),
                                                ("⚙", "Settings", self.settings))):
            b = button(f"  {icon}    {name}", "navButton")
            b.setCheckable(True)
            self.nav.addButton(b, i)
            sl.addWidget(b)
            self.pages.addWidget(page)
        self.nav.button(0).setChecked(True)
        self.nav.idClicked.connect(self._go)
        sl.addStretch()
        self.job_label = label("", "hint", wrap=True)
        sl.addWidget(self.job_label)
        status_card = QFrame()
        status_card.setObjectName("card")
        sc = QVBoxLayout(status_card)
        sc.setContentsMargins(12, 10, 12, 10)
        sc.setSpacing(2)
        sc.addWidget(label("USDB ACCESS", "hint"))
        self.browser_label = label("", wrap=True)
        self.browser_label.setStyleSheet("font-size: 12px; font-weight: 600;")
        sc.addWidget(self.browser_label)
        sl.addWidget(status_card)
        h.addWidget(side)
        h.addWidget(self.pages, 1)

        self._toast = Toast(central)

        self.download.add_lines(self.qs.value("queue", [], type=list) or [])
        self.download.queue_changed.connect(lambda: self.qs.setValue("queue", self.download.lines()))
        self.download.start_requested.connect(self.start_download)
        self.download.stop_requested.connect(self.stop_job)
        self.library.repair_requested.connect(self.start_repair)
        self.settings.changed.connect(self._settings_changed)
        self._settings_changed()
        QTimer.singleShot(200, self.library.refresh)

    # ----- helpers
    def toast(self, text: str, kind: str = "info") -> None:
        self._toast.show_message(text, kind)

    def output_dir(self) -> Path:
        return Path(self.settings.values().output).expanduser()

    def build_args(self) -> argparse.Namespace:
        s = self.settings.values()
        return argparse.Namespace(
            songs=None, output=self.output_dir(), check=False, repair=False,
            max_height=s.quality or 720, no_video=s.quality == 0, keep_tilde=not s.remove_tilde,
            no_retry=not s.retry, headless=s.headless, browser=s.browser, browser_binary=None,
            browser_data=None, browser_profile=s.profile or None, yt_cookies=s.yt_cookies, verbose=False,
            report_dir=str(APP_DIR))

    def _go(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        if index == 1 and not self.job:
            self.library.refresh()

    def _settings_changed(self) -> None:
        text, color = self.settings.browser_summary()
        self.browser_label.setText(f'<span style="color:{color}">●</span>  {text}')

    # ----- jobs
    def start_download(self) -> None:
        pending = self.download.pending()
        if not pending:
            self.toast("Add some songs first (or they are all done already).", "warn")
            return
        for raw in pending:
            self.download.rows[raw].set_state("queued", "Waiting to start")
        songs = core.parse_song_lines(pending)
        self._start_job(Job("download", self.build_args(), songs=songs), f"Downloading {len(songs)} songs")

    def start_repair(self, folders: list) -> None:
        if self.job:
            self.toast("Wait for the current job to finish first.", "warn")
            return
        self.nav.button(0).click()
        self.download.status.setText(f"Repairing {len(folders)} song{'s' * (len(folders) != 1)}…")
        self._start_job(Job("repair", self.build_args(), folders=[Path(f) for f in folders]),
                        f"Repairing {len(folders)} songs")

    def _start_job(self, job: Job, what: str) -> None:
        self.job = job
        self.job_kind = job.kind
        self.job_thread = QThread(self)
        job.moveToThread(self.job_thread)
        self.job_thread.started.connect(job.run)
        job.event.connect(self._on_event)
        job.log_line.connect(self.download.append_log)
        job.login_request.connect(self._login)
        job.finished.connect(self._job_finished)
        job.finished.connect(self.job_thread.quit)
        self.job_thread.finished.connect(self.job_thread.deleteLater)
        self.download.set_running(True)
        self.library.set_busy(True)
        self.download.overall.setValue(0)
        self.download.status.setText(what + "…")
        self.job_label.setText(f"⏳ {what}…")
        self.download.log.clear()
        self.job_thread.start()

    def stop_job(self) -> None:
        if self.job:
            core.CANCEL.set()
            self.download.status.setText("Stopping after the current step…")
            self.download.stop_btn.setEnabled(False)

    def _on_event(self, event: str, data: dict) -> None:
        video = self.settings.values().quality != 0
        if self.job_kind == "download":
            self.download.on_event(event, data, video)
        if event == "overall":
            self.overall_step = (data["step"], data["done"], data["total"])
            self._update_overall()
        elif event == "download_progress":
            self._update_overall(data.get("fraction", 0.0))
        elif event == "song_done" and self.job_kind == "repair":
            self.download.append_log(f"Repaired {data['song']}: {data['state'].upper()}", logging.INFO)
        elif event == "hint":
            self.toast(data["text"], "warn")

    def _update_overall(self, fraction: float = 0.0) -> None:
        step, done, total = self.overall_step
        total = max(total, 1)
        names = {0: "Repairing", 1: "Finding lyrics", 2: "Downloading audio & video", 3: "Second try"}
        if step == 0:
            value = (done + fraction) / total
        elif step == 1:
            value = 0.2 * done / total
        elif step == 2:
            value = 0.2 + 0.75 * (done + fraction) / total
        else:
            value = 0.95 + 0.05 * done / total
        self.download.overall.setValue(int(min(1.0, value) * 1000))
        label_step = f"Step {step} of 3 · " if step else ""
        self.download.status.setText(f"{label_step}{names.get(step, '')}  ({min(done + 1, total)} of {total})")

    def _login(self, browser_label: str, headless: bool, error: str) -> None:
        self.raise_()
        self.activateWindow()
        dlg = LoginDialog(self, browser_label, headless, error)
        answer = dlg.answer if dlg.exec() else None
        if self.job:
            self.job.answer_login(answer)

    def _job_finished(self, code: int, error: str) -> None:
        kind = self.job_kind
        self.job = None
        self.download.set_running(False)
        self.library.set_busy(False)
        self.job_label.setText("")
        for row in self.download.rows.values():
            if row.state in ACTIVE_STATES or (code == -1 and row.state == "queued"):
                row.set_state("stopped", "Stopped before it finished")
        self.download._update_counts()
        rows = self.download.rows.values()
        if code == -1:
            self.download.status.setText("Stopped")
            self.toast("Stopped. Press Start to continue where you left off.", "warn")
        elif error:
            self.download.status.setText("Stopped with an error")
            self.toast(error, "fail")
            self.download.log.show()
            self.download.log_toggle.setText("Hide log ▴")
        else:
            self.download.overall.setValue(1000)
            if kind == "download":
                ok = sum(r.state in ("ok", "warn") for r in rows)
                failed = sum(r.state == "fail" for r in rows)
                self.download.status.setText(f"Finished · {ok} ready" + (f" · {failed} failed" if failed else ""))
                self.toast(f"🎉  Finished: {ok} song{'s' * (ok != 1)} ready"
                           + (f", {failed} failed (see the queue)" if failed else "") + ".",
                           "warn" if failed else "ok")
            else:
                self.download.status.setText("Repair finished")
                self.toast("🔧  Repair finished. The library has been checked again.", "ok")
        self.library.refresh()
        self._settings_changed()

    def closeEvent(self, event):  # noqa: N802
        if self.job:
            if QMessageBox.question(self, "Quit", "A download is running. Stop it and quit?") != QMessageBox.Yes:
                event.ignore()
                return
            core.CANCEL.set()
            if self.job_thread:
                self.job_thread.quit()
                self.job_thread.wait(15000)
        if self.library.check_job:
            self.library.check_job.stop = True
            try:
                if self.library.check_thread and self.library.check_thread.isRunning():
                    self.library.check_thread.quit()
                    self.library.check_thread.wait(5000)
            except RuntimeError:  # the thread object was already cleaned up
                pass
        self.library.pool.waitForDone(3000)
        event.accept()


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Karaoke Studio")
    app.setStyle("Fusion")
    font = QFont("Inter", 10)
    font.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(font)
    app.setStyleSheet(QSS)
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            QMessageBox.critical(None, "Karaoke Studio", f"{tool} is not installed.\n\n{core.FFMPEG_HELP}")
            return 1
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
