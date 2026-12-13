#!/usr/bin/env python3
"""
Karaoke song downloader.

For every song in a plain-text list it:
  1. Finds the song on USDB (https://usdb.animux.de) using the session of a
     browser you are logged in with (Brave, Chrome, Chromium, Edge, Vivaldi or
     Firefox; picked automatically, or choose with --browser) and saves the
     UltraStar karaoke .txt (lyrics + notes).
  2. Finds the matching YouTube video (the one linked on USDB if there is one,
     otherwise a YouTube search).
  3. Downloads the MP3 and MP4 with yt-dlp (needs ffmpeg).
  4. Puts everything in its own folder and rewrites the #MP3/#AUDIO/#VIDEO
     headers of the .txt so they point at the saved files.

Every song is verified after it downloads (lyrics, MP3, MP4 and the links
between them). Bad videos are rejected and the next candidate is tried, and
songs that still fail get a second pass at the end. Run with --check to scan
the whole library, or --repair to fix whatever is broken in it.

Song list format (one per line, '#' starts a comment):
    Artist - Title
    Artist - Title | https://www.youtube.com/watch?v=XXXXXXXXXXX   (force a video)
    usdb:12345                                                     (exact USDB id)
"""

from __future__ import annotations

import argparse
import base64
import binascii
import configparser
import difflib
import html as htmllib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sqlite3
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yt_dlp
from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

__version__ = "1.1.0"

USDB_BASE = "https://usdb.animux.de/index.php"
HOME = Path.home()


@dataclass(frozen=True)
class BrowserKind:
    label: str
    family: str                  # "chromium" or "firefox"
    binaries: tuple[str, ...]    # names on PATH or full paths; Linux snap builds first
    data_dirs: tuple[Path, ...]


def _env_path(var: str, default: Path) -> Path:
    value = os.environ.get(var)
    return Path(value) if value else default


def _browser_table() -> dict[str, BrowserKind]:
    """Where each browser keeps its program and profiles, per operating system."""
    if sys.platform == "win32":
        local = _env_path("LOCALAPPDATA", HOME / "AppData/Local")
        roaming = _env_path("APPDATA", HOME / "AppData/Roaming")
        roots = [Path(v) for v in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")) if v]
        roots.append(local)  # per-user installs

        def exe(rel: str) -> tuple[str, ...]:
            return tuple(str(r / rel) for r in roots)
        return {
            "brave": BrowserKind("Brave", "chromium", exe(r"BraveSoftware\Brave-Browser\Application\brave.exe"),
                                 (local / "BraveSoftware/Brave-Browser/User Data",)),
            "chrome": BrowserKind("Google Chrome", "chromium", exe(r"Google\Chrome\Application\chrome.exe"),
                                  (local / "Google/Chrome/User Data",)),
            "chromium": BrowserKind("Chromium", "chromium", exe(r"Chromium\Application\chrome.exe"),
                                    (local / "Chromium/User Data",)),
            "edge": BrowserKind("Microsoft Edge", "chromium", exe(r"Microsoft\Edge\Application\msedge.exe"),
                                (local / "Microsoft/Edge/User Data",)),
            "vivaldi": BrowserKind("Vivaldi", "chromium", exe(r"Vivaldi\Application\vivaldi.exe"),
                                   (local / "Vivaldi/User Data",)),
            "firefox": BrowserKind("Firefox", "firefox", exe(r"Mozilla Firefox\firefox.exe"),
                                   (roaming / "Mozilla/Firefox",)),
        }
    if sys.platform == "darwin":
        apps = [Path("/Applications"), HOME / "Applications"]
        support = HOME / "Library/Application Support"

        def app(rel: str) -> tuple[str, ...]:
            return tuple(str(a / rel) for a in apps)
        return {
            "brave": BrowserKind("Brave", "chromium", app("Brave Browser.app/Contents/MacOS/Brave Browser"),
                                 (support / "BraveSoftware/Brave-Browser",)),
            "chrome": BrowserKind("Google Chrome", "chromium", app("Google Chrome.app/Contents/MacOS/Google Chrome"),
                                  (support / "Google/Chrome",)),
            "chromium": BrowserKind("Chromium", "chromium", app("Chromium.app/Contents/MacOS/Chromium"),
                                    (support / "Chromium",)),
            "edge": BrowserKind("Microsoft Edge", "chromium", app("Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                                (support / "Microsoft Edge",)),
            "vivaldi": BrowserKind("Vivaldi", "chromium", app("Vivaldi.app/Contents/MacOS/Vivaldi"),
                                   (support / "Vivaldi",)),
            "firefox": BrowserKind("Firefox", "firefox", app("Firefox.app/Contents/MacOS/firefox"),
                                   (support / "Firefox",)),
        }
    config = _env_path("XDG_CONFIG_HOME", HOME / ".config")
    return {  # Linux and other Unix systems
        "brave": BrowserKind("Brave", "chromium",
                             ("brave-browser", "brave-browser-stable", "brave", "/opt/brave.com/brave/brave"),
                             (config / "BraveSoftware/Brave-Browser",)),
        "chrome": BrowserKind("Google Chrome", "chromium",
                              ("google-chrome", "google-chrome-stable", "/opt/google/chrome/chrome"),
                              (config / "google-chrome",)),
        "chromium": BrowserKind("Chromium", "chromium",
                                ("/snap/chromium/current/usr/lib/chromium-browser/chrome", "chromium",
                                 "chromium-browser"),
                                (HOME / "snap/chromium/common/chromium", config / "chromium")),
        "edge": BrowserKind("Microsoft Edge", "chromium",
                            ("microsoft-edge", "microsoft-edge-stable", "/opt/microsoft/msedge/msedge"),
                            (config / "microsoft-edge",)),
        "vivaldi": BrowserKind("Vivaldi", "chromium",
                               ("vivaldi", "vivaldi-stable", "/opt/vivaldi/vivaldi"),
                               (config / "vivaldi",)),
        "firefox": BrowserKind("Firefox", "firefox",
                               ("/snap/firefox/current/usr/lib/firefox/firefox", "firefox", "/usr/lib/firefox/firefox"),
                               (HOME / "snap/firefox/common/.mozilla/firefox", HOME / ".mozilla/firefox",
                                HOME / ".var/app/org.mozilla.firefox/.mozilla/firefox")),
    }


BROWSERS: dict[str, BrowserKind] = _browser_table()


def cache_root() -> Path:
    """Per-user cache folder for this app (browser profile copies, thumbnails)."""
    if sys.platform == "win32":
        base = _env_path("LOCALAPPDATA", HOME / "AppData/Local")
    elif sys.platform == "darwin":
        base = HOME / "Library/Caches"
    else:
        base = _env_path("XDG_CACHE_HOME", HOME / ".cache")
    return base / "usdb_karaoke"


def data_root() -> Path:
    """Per-user folder for files the user may want to open (reports)."""
    if sys.platform == "win32":
        base = _env_path("APPDATA", HOME / "AppData/Roaming")
    elif sys.platform == "darwin":
        base = HOME / "Library/Application Support"
    else:
        base = _env_path("XDG_DATA_HOME", HOME / ".local/share")
    return base / "usdb_karaoke"


def default_library_dir() -> Path:
    """`karaoke_songs` next to the program if it's already there, otherwise ~/Music/Karaoke."""
    here = Path(__file__).resolve().parent / "karaoke_songs"
    if here.is_dir():
        return here
    music = HOME / "Music"
    return (music if music.is_dir() else HOME) / "Karaoke"


FFMPEG_HELP = ("Install it from https://ffmpeg.org/download.html "
               "(Ubuntu/Debian: sudo apt install ffmpeg · macOS: brew install ffmpeg · "
               "Windows: winget install ffmpeg), then open a new terminal.")


def acquire_lock(folder: Path):
    """Make sure only one run writes into a library folder. Returns a handle, or None if busy."""
    handle = open(folder / ".karaoke.lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


SNAP_DRIVERS = {"firefox": "/snap/bin/geckodriver", "chromium": "/snap/bin/chromium.chromedriver"}
YT_ID_RE = re.compile(
    r"(?:youtube(?:-nocookie)?\.com/(?:embed/|watch\?(?:[^\"'<>\s]*&)?v=|v/|shorts/)"
    r"|youtu\.be/)([A-Za-z0-9_-]{11})"
)

log = logging.getLogger("karaoke")
LOG_KEEP_DAYS = 14
LOG_FILE: Path | None = None


def log_dir() -> Path:
    return cache_root() / "logs"


def _chmod_private(path: Path) -> None:
    """Restrict private cache folders (cookies, debug snapshots) to the current user on POSIX."""
    if os.name != "nt":
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass


def setup_logging(verbose: bool = False, console: bool = True) -> Path | None:
    """Console: INFO (DEBUG with -v). Log file: everything, one file per day, kept 14 days."""
    global LOG_FILE
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for h in list(root.handlers):
        if getattr(h, "_karaoke", False):
            root.removeHandler(h)
            try:
                h.close()
            except OSError:
                pass
    if console:
        ch = logging.StreamHandler()
        ch.setLevel(logging.DEBUG if verbose else logging.INFO)
        ch.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
        ch._karaoke = True
        root.addHandler(ch)
    LOG_FILE = None
    try:
        folder = log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        cutoff = datetime.now() - timedelta(days=LOG_KEEP_DAYS)
        for old in folder.glob("karaoke-*.log"):
            try:
                if datetime.fromtimestamp(old.stat().st_mtime) < cutoff:
                    old.unlink(missing_ok=True)
            except OSError:
                continue
        path = folder / f"karaoke-{datetime.now():%Y-%m-%d}.log"
        fh = logging.FileHandler(path, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s [%(threadName)s] %(name)s: %(message)s"))
        fh._karaoke = True
        root.addHandler(fh)
        LOG_FILE = path
    except OSError as exc:
        log.warning("Could not open a log file (%s); logging to the screen only", exc)
    for noisy in ("selenium", "urllib3", "websocket", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    log.setLevel(logging.DEBUG)
    return LOG_FILE


def write_text_atomic(path: Path, text: str) -> None:
    """Write a file so it's never left half-written (unique temp file + atomic rename)."""
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
        ) as fh:
            tmp_path = Path(fh.name)
            fh.write(text)
            fh.flush()
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Hooks for a GUI (all optional; the command line works without them)
# --------------------------------------------------------------------------- #
class Cancelled(BaseException):
    """Raised when the user pressed Stop (BaseException so nothing swallows it)."""


CANCEL = threading.Event()
_STATE_LOCK = threading.Lock()   # guards args.yt_cookies/cookies_broken and STATS across download threads
DEBUG_SNAPSHOTS = False          # --debug: save every USDB page for troubleshooting
_event_handler: Callable[..., None] | None = None
# login_prompt(label, headless, error) -> ("browser", None) | ("credentials", (user, pw)) | None
login_prompt: Callable[[str, bool, str], tuple | None] | None = None
_current_song = threading.local()


def set_event_handler(handler: Callable[..., None] | None) -> None:
    global _event_handler
    _event_handler = handler


def emit(event: str, **data) -> None:
    """Tell the GUI what's happening. `song` defaults to the song being worked on."""
    if _event_handler:
        data.setdefault("song", getattr(_current_song, "key", None))
        try:
            _event_handler(event, data)
        except Exception:  # a GUI bug must never break a download
            log.debug("event handler failed", exc_info=True)


def set_current_song(key: str | None) -> None:
    _current_song.key = key


def check_cancel() -> None:
    if CANCEL.is_set():
        raise Cancelled()


# --------------------------------------------------------------------------- #
# Song list
# --------------------------------------------------------------------------- #
@dataclass
class SongRequest:
    raw: str
    artist: str = ""
    title: str = ""
    usdb_id: int | None = None
    youtube_url: str | None = None
    line_no: int = 0

    @property
    def label(self) -> str:
        if self.title:
            return f"{self.artist} - {self.title}" if self.artist else self.title
        return f"USDB song #{self.usdb_id}" if self.usdb_id else self.raw


@dataclass
class SongResult:
    request: SongRequest
    folder: Path | None = None
    base: str = ""
    txt: str = ""
    usdb_id: int | None = None
    video_ids: list[str] = field(default_factory=list)   # forced or USDB-linked videos
    search_query: str = ""
    video_used: str | None = None
    video_from_search: bool = False
    bad_videos: list[str] = field(default_factory=list)  # rejected by the checks
    ok: bool = False
    notes: list[str] = field(default_factory=list)       # problems (make the song FAIL)
    warnings: list[str] = field(default_factory=list)    # worth a look, but usable
    usdb_error: bool = False                              # failed for a retryable reason
    normalized: bool | None = None                        # MP3 volume levelled (None = unchanged)
    duplicate_of: "SongResult | None" = None
    error_code: str | None = None                         # see ERROR_HELP
    suggestions: list[tuple[int, str]] = field(default_factory=list)  # "did you mean" (usdb id, label)
    video_chosen: bool = False                            # the user picked this video


# What went wrong -> (what to do, GUI action)
ERROR_HELP: dict[str, tuple[str, str | None]] = {
    "not_found": ("Check the spelling, try only the title, or search USDB and add the song as "
                  "'Artist - Title | usdb:<id>'.", "search_usdb"),
    "lyrics_broken": ("The lyrics on USDB look broken. Pick another version of the song on USDB "
                      "('Artist - Title | usdb:<id>').", "search_usdb"),
    "usdb_error": ("Couldn't load the song from USDB (connection or login problem). Check your internet "
                   "and your USDB login, then try again.", "retry"),
    "no_video": ("No YouTube video found. Add one yourself: 'Artist - Title | <YouTube link>'.", "choose_video"),
    "all_rejected": ("Every video tried was blocked, removed or the wrong length. Choose a video yourself.",
                     "choose_video"),
    "chosen_rejected": ("The video you chose didn't work (see the reason). Choose another one.", "choose_video"),
    "ytdlp_outdated": ("YouTube downloads fail in a way that usually means yt-dlp is out of date. "
                       "Update it, then try again.", "update_ytdlp"),
    "disk_full": ("Less than 2 GB of disk space is left. Free some space, then try again.", None),
    "check_failed": ("The song downloaded but didn't pass the checks. Run Repair.", "repair"),
    "error": ("Something unexpected went wrong; the details are in the log file.", "open_log"),
}


def set_error(result: "SongResult", code: str, note: str) -> None:
    """Record a problem; the first code wins (it's usually the root cause)."""
    result.error_code = result.error_code or code
    result.notes.append(note)


class UsdbSessionExpired(RuntimeError):
    pass


def check_usdb_session(driver: WebDriver) -> None:
    if "not logged in" in driver.page_source.lower():
        raise UsdbSessionExpired("USDB session expired")


USDB_ID_RE = re.compile(r"^(?:usdb:\s*(\d+)|https?://usdb\.animux\.de/\S*?[?&]id=(\d+)\S*)$", re.I)


def usdb_id_from(text: str) -> int | None:
    m = USDB_ID_RE.match(text.strip())
    return int(m.group(1) or m.group(2)) if m else None


def parse_song_list(path: Path, problems: list[str] | None = None) -> list[SongRequest]:
    return parse_song_lines(path.read_text(encoding="utf-8-sig").splitlines(), problems)


def parse_song_lines(lines, problems: list[str] | None = None) -> list[SongRequest]:
    """Parse a song list. Bad lines are skipped and described in `problems`.

    Formats:  Artist - Title          Artist - Title | <YouTube link>
              Artist - Title | usdb:<id> [| <YouTube link>]          usdb:<id>
    """
    problems = problems if problems is not None else []
    songs = []
    for no, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, *extras = [p.strip() for p in line.split("|")]
        req = SongRequest(raw=line, line_no=no)
        for part in extras:
            if not part:
                continue
            if (sid := usdb_id_from(part)) is not None:
                req.usdb_id = sid
            elif youtube_id_from_url(part):
                req.youtube_url = part
            else:
                problems.append(f"line {no}: ignored '{part}' (not a YouTube link or usdb:<id>)")
        if (sid := usdb_id_from(name)) is not None:
            req.usdb_id = sid
        elif name.lower().startswith("usdb:"):
            problems.append(f"line {no}: '{name}' is not a valid USDB id (write it like usdb:12345)")
            continue
        elif youtube_id_from_url(name):
            problems.append(f"line {no}: a YouTube link alone isn't enough, write 'Artist - Title | <link>'")
            continue
        elif " - " in name:
            artist, title = (p.strip() for p in name.split(" - ", 1))
            req.artist, req.title = (artist, title) if title else ("", artist)
        else:
            req.title = name.rstrip(" -")
        if not req.title and not req.usdb_id:
            problems.append(f"line {no}: no song name")
            continue
        songs.append(req)
    return songs


# --------------------------------------------------------------------------- #
# Browser
# --------------------------------------------------------------------------- #
@dataclass
class BrowserSetup:
    name: str            # key in BROWSERS
    kind: BrowserKind
    binary: str
    data_dir: Path       # the browser's own user-data folder
    profile_dir: Path    # the profile inside it that holds your cookies
    cookie_db: Path

    @property
    def snap(self) -> bool:
        return self.binary.startswith("/snap/")

    @property
    def selenium_dir(self) -> Path:
        """Where Selenium's copy of the profile lives (snap apps can't read ~/.cache)."""
        if self.snap:
            return HOME / "snap" / self.binary.split("/")[2] / "common" / "usdb_karaoke-profile"
        return cache_root() / f"{self.name}-profile"


def find_binary(kind: BrowserKind, explicit: str | None = None) -> str | None:
    for candidate in ([explicit] if explicit else list(kind.binaries)):
        path = candidate if os.path.isabs(candidate) else shutil.which(candidate)
        if path and Path(path).is_file():
            return path
    return None


def firefox_profile(data_dir: Path, wanted: str | None) -> Path | None:
    """The profile to use: --browser-profile (name, folder or path) or Firefox's default."""
    if wanted and Path(wanted).is_absolute():
        return Path(wanted)
    entries = []  # (name, path, is_default)
    for ini_name in ("installs.ini", "profiles.ini"):
        ini = configparser.ConfigParser(strict=False)
        try:
            ini.read(data_dir / ini_name, encoding="utf-8")
        except configparser.Error:
            continue
        for section in ini.sections():
            sec = ini[section]
            raw = sec.get("Default") if ini_name == "installs.ini" else sec.get("Path")
            if not raw:
                continue
            path = data_dir / raw if sec.get("IsRelative", "1") == "1" or ini_name == "installs.ini" else Path(raw)
            is_default = ini_name == "installs.ini" or sec.get("Default") == "1"
            entries.append((sec.get("Name", path.name), path, is_default))
    if wanted:
        return next((p for n, p, _ in entries if wanted in (n, p.name)), None)
    for _, path, is_default in entries:
        if is_default and path.is_dir():
            return path
    return next((p for _, p, _ in entries if p.is_dir()), None)


def resolve_browser(name: str, args) -> BrowserSetup | None:
    """Find the browser's program, profile and cookie store (None if not set up)."""
    kind = BROWSERS[name]
    binary = find_binary(kind, args.browser_binary)
    if not binary:
        return None
    data_dirs = [args.browser_data] if args.browser_data else list(kind.data_dirs)
    if not args.browser_data:  # snap builds keep their profile inside ~/snap
        data_dirs.sort(key=lambda d: ("/snap/" in str(d)) != binary.startswith("/snap/"))
    for data_dir in data_dirs:
        if not data_dir.is_dir():
            continue
        if kind.family == "firefox":
            profile = firefox_profile(data_dir, args.browser_profile)
            cookies = [profile / "cookies.sqlite"] if profile else []
        else:
            profile = data_dir / (args.browser_profile or "Default")
            cookies = [profile / "Network" / "Cookies", profile / "Cookies"]
        cookie_db = next((c for c in cookies if c.exists()), None)
        if profile and cookie_db:
            return BrowserSetup(name, kind, binary, data_dir, profile, cookie_db)
    return None


def has_usdb_cookie(setup: BrowserSetup) -> bool:
    """Does this browser profile hold a USDB cookie? (only looks at host names)"""
    table, column = ("moz_cookies", "host") if setup.kind.family == "firefox" else ("cookies", "host_key")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "cookies.db"
        try:
            shutil.copy2(setup.cookie_db, copy)  # the live file is locked by the browser
            wal = Path(str(setup.cookie_db) + "-wal")
            if wal.exists():
                shutil.copy2(wal, Path(str(copy) + "-wal"))
            con = sqlite3.connect(copy)
            try:
                n = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} LIKE '%usdb.animux.de'").fetchone()[0]
            finally:
                con.close()
        except (OSError, sqlite3.Error) as exc:
            log.debug("could not inspect cookies for %s (%s): %s", setup.kind.label, setup.cookie_db, exc)
            return False
    return n > 0


def choose_browser(args) -> BrowserSetup:
    if args.browser != "auto":
        setup = resolve_browser(args.browser, args)
        if not setup:
            sys.exit(f"{BROWSERS[args.browser].label} was not found, or it has no profile with cookies. "
                     "Open it once, log in to USDB, or pass --browser-binary / --browser-data / --browser-profile.")
        if not has_usdb_cookie(setup):
            log.warning("%s has no USDB login cookie; you'll be asked to log in.", setup.kind.label)
        return setup
    found = [s for name in BROWSERS if (s := resolve_browser(name, args))]
    if not found:
        sys.exit("No supported browser found (Brave, Chrome, Chromium, Edge, Vivaldi, Firefox).")
    logged_in = [s for s in found if has_usdb_cookie(s)]
    setup = (logged_in or found)[0]
    log.info("Browser: %s (%s)", setup.kind.label,
             "logged in to USDB" if logged_in else "no USDB login found in any browser; you'll be asked to log in")
    return setup


def prepare_profile(setup: BrowserSetup, target: Path | None = None) -> None:
    """Give Selenium its own copy of your cookies, so it is logged in too.

    Chromium refuses to be automated on its default user-data folder, and a
    running browser locks its profile, so Selenium never touches the real one.
    """
    target = target or setup.selenium_dir
    if target.resolve() in (setup.data_dir.resolve(), setup.profile_dir.resolve()) \
            or setup.data_dir.resolve() in target.resolve().parents:
        sys.exit("Refusing to use the real browser profile as the Selenium profile.")
    if target.exists():
        shutil.rmtree(target)

    if setup.kind.family == "firefox":
        target.mkdir(parents=True)
        _chmod_private(target)
        for name in ("cookies.sqlite", "cookies.sqlite-wal"):
            if (setup.profile_dir / name).exists():
                shutil.copy2(setup.profile_dir / name, target / name)
    else:
        src, dst = setup.profile_dir, target / setup.profile_dir.name
        dst.mkdir(parents=True)
        _chmod_private(target)
        if (setup.data_dir / "Local State").exists():
            shutil.copy2(setup.data_dir / "Local State", target / "Local State")
        for name in ("Cookies", "Cookies-journal", "Preferences"):
            if (src / name).exists():
                shutil.copy2(src / name, dst / name)
        if (src / "Network").is_dir():
            (dst / "Network").mkdir()
            for name in ("Cookies", "Cookies-journal"):
                if (src / "Network" / name).exists():
                    shutil.copy2(src / "Network" / name, dst / "Network" / name)
    log.info("Copied %s cookies into %s", setup.kind.label, target)


class BrowserStartError(RuntimeError):
    pass


def start_browser(setup: BrowserSetup, headless: bool, profile_dir: Path | None = None) -> WebDriver:
    """Start the browser for Selenium, with a clear message if that's impossible."""
    try:
        return _start_browser(setup, headless, profile_dir or setup.selenium_dir)
    except (WebDriverException, OSError) as exc:
        first = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
        log.debug("browser start failed", exc_info=True)
        hint = ("On the first run Selenium downloads a matching driver, which needs internet. "
                "Close any window this app opened earlier, or try another browser (--browser firefox, "
                "or Settings → Browser in the app).")
        raise BrowserStartError(f"Could not start {setup.kind.label}: {first}. {hint}") from exc


def _start_browser(setup: BrowserSetup, headless: bool, profile_dir: Path) -> WebDriver:
    snap_driver = SNAP_DRIVERS.get(setup.name) if setup.snap else None
    service_args = {"executable_path": snap_driver} if snap_driver and Path(snap_driver).exists() else {}

    driver: WebDriver | None = None
    try:
        if setup.kind.family == "firefox":
            opts = webdriver.FirefoxOptions()
            opts.binary_location = setup.binary
            opts.add_argument("-profile")
            opts.add_argument(str(profile_dir))
            if headless:
                opts.add_argument("-headless")
            driver = webdriver.Firefox(options=opts, service=webdriver.FirefoxService(**service_args))
            driver.set_window_size(1400, 1000)
        else:
            opts = webdriver.EdgeOptions() if setup.name == "edge" else webdriver.ChromeOptions()
            opts.binary_location = setup.binary
            opts.add_argument(f"--user-data-dir={profile_dir}")
            opts.add_argument(f"--profile-directory={setup.profile_dir.name}")
            opts.add_argument("--window-size=1400,1000")
            opts.add_argument("--no-first-run")
            # chromedriver normally forces "--password-store=basic", which hides the
            # GNOME/KDE keyring key the cookies are encrypted with -> we'd be logged out.
            opts.add_experimental_option(
                "excludeSwitches", ["enable-automation", "password-store", "use-mock-keychain"])
            if headless:
                opts.add_argument("--headless=new")
            if setup.name == "edge":
                driver = webdriver.Edge(options=opts, service=webdriver.EdgeService(**service_args))
            else:
                driver = webdriver.Chrome(options=opts, service=webdriver.ChromeService(**service_args))
        driver.set_page_load_timeout(90)
        return driver
    except Exception:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
        raise


def on_usdb(driver: WebDriver) -> bool:
    try:
        return (driver.current_url or "").startswith("https://usdb.animux.de")
    except WebDriverException:
        return False


def post_form(driver: WebDriver, action: str, fields: dict[str, str], wait: bool = True) -> None:
    """Submit a POST form from inside the current USDB page (keeps the session).

    With wait=True it waits until the *new* page has loaded, so nothing can
    read the old page by mistake.
    """
    if not on_usdb(driver):
        driver.get(f"{USDB_BASE}?link=home")
    old_page = driver.find_element(By.TAG_NAME, "html")
    driver.execute_script(
        """
        const [action, fields] = arguments;
        const form = document.createElement('form');
        form.method = 'post';
        form.action = action;
        for (const [k, v] of Object.entries(fields)) {
            const input = document.createElement('input');
            input.type = 'hidden'; input.name = k; input.value = v;
            form.appendChild(input);
        }
        document.body.appendChild(form);
        form.submit();
        """,
        action,
        fields,
    )
    if wait:
        WebDriverWait(driver, 45).until(EC.staleness_of(old_page))
        WebDriverWait(driver, 45).until(lambda d: d.execute_script("return document.readyState") == "complete")


def save_debug_snapshot(driver: WebDriver, what: str) -> Path | None:
    """Save the current page (HTML + screenshot) to help debug USDB layout changes."""
    try:
        folder = cache_root() / "debug"
        folder.mkdir(parents=True, exist_ok=True)
        _chmod_private(folder)
        base = folder / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{safe_name(what)[:60]}"
        (base.with_suffix(".html")).write_text(driver.page_source, encoding="utf-8")
        driver.save_screenshot(str(base.with_suffix(".png")))
        for old in sorted(folder.glob("*"), key=lambda f: f.stat().st_mtime)[:-60]:
            old.unlink(missing_ok=True)  # keep the newest 30 snapshots
        log.info("  saved a debug snapshot of the USDB page: %s", base.with_suffix(".html"))
        return base.with_suffix(".html")
    except (WebDriverException, OSError):
        log.debug("could not save a debug snapshot", exc_info=True)
        return None


# --------------------------------------------------------------------------- #
# USDB
# --------------------------------------------------------------------------- #
@dataclass
class UsdbHit:
    song_id: int
    text: str
    score: float = 0.0
    artist: str = ""
    title: str = ""
    genre: str = ""
    year: str = ""
    edition: str = ""
    golden: str = ""
    language: str = ""
    creator: str = ""
    rating: int = 0       # 0-5 stars
    views: int = 0
    cover_url: str = ""
    sample_url: str = ""

    @property
    def label(self) -> str:
        return f"{self.artist} - {self.title}" if self.artist else (self.title or f"USDB song #{self.song_id}")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"\(.*?\)|\[.*?\]", " ", text.lower())
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def usdb_logged_in(driver: WebDriver) -> bool:
    driver.get(f"{USDB_BASE}?link=list")
    low = (driver.page_source or "").lower()
    if "not logged in" in low:
        return False
    return any(marker in low for marker in ("logout", "list_head", 'name="interpret"', "there are"))


def usdb_ensure_login(driver: WebDriver, headless: bool, label: str = "your browser",
                      prompt: Callable[[str, bool, str], tuple | None] | None = None) -> None:
    """Use the browser's session; if USDB expired it, log in again."""
    prompt = prompt or login_prompt
    if usdb_logged_in(driver):
        log.info("USDB session OK (logged in via %s cookies)", label)
        return

    user, password = os.environ.get("USDB_USER"), os.environ.get("USDB_PASSWORD")
    if user and password:
        log.info("%s's USDB session expired; logging in as %s", label, user)
        if usdb_login_with(driver, user, password):
            return
        raise SystemExit("USDB login with USDB_USER / USDB_PASSWORD failed.")

    if prompt:
        driver.get(f"{USDB_BASE}?link=home")
        error = ""
        while True:
            emit("login_needed", label=label)
            answer = prompt(label, headless, error)
            check_cancel()
            if not answer:
                raise SystemExit("Not logged in to USDB (login cancelled).")
            how, creds = answer
            if how == "credentials" and creds and usdb_login_with(driver, *creds):
                log.info("USDB login OK")
                return
            if how == "browser" and usdb_logged_in(driver):
                log.info("USDB login OK")
                return
            error = "Wrong username or password." if how == "credentials" else "Still not logged in."
            driver.get(f"{USDB_BASE}?link=home")

    if headless or not sys.stdin.isatty():
        raise SystemExit(f"Not logged in to USDB. Log in to USDB in {label} (or set USDB_USER and USDB_PASSWORD) "
                         "and run again; finished songs are skipped.")
    driver.get(f"{USDB_BASE}?link=home")
    while True:
        input(f"\nNot logged in to USDB. Log in to USDB in the {label} window this script opened, "
              "then press Enter here... ")
        if usdb_logged_in(driver):
            log.info("USDB login OK")
            return
        driver.get(f"{USDB_BASE}?link=home")
        print("Still not logged in, try again.")


def usdb_login_with(driver: WebDriver, user: str, password: str) -> bool:
    driver.get(f"{USDB_BASE}?link=home")
    post_form(driver, "index.php", {"user": user, "pass": password, "login": "Login"})
    return usdb_logged_in(driver)


def _cell_text(cell_html: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", cell_html))).strip()


def parse_usdb_results(page: str) -> list[UsdbHit]:
    """Read every row of a USDB search results page (columns found by their headings)."""
    head = re.search(r'<tr class="list_head">(.*?)</tr>', page, re.S)
    columns = [_cell_text(c).lower() for c in re.findall(r"<td[^>]*>(.*?)</td>", head.group(1), re.S)] if head else []
    col = {name: i for i, name in enumerate(columns)}
    hits: dict[int, UsdbHit] = {}
    for m in re.finditer(r'<tr class="list_tr\d"(.*?)</tr>', page, re.S):
        row = m.group(0)
        idm = (re.search(r'data-songid="(\d+)"', row) or re.search(r"show_detail\((\d+)\)", row)
               or re.search(r"link=detail&(?:amp;)?id=(\d+)", row))
        if not idm or int(idm.group(1)) in hits:
            continue
        raw_cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        cells = [_cell_text(c) for c in raw_cells]

        def get(name: str, cells=cells) -> str:
            i = col.get(name)
            return cells[i] if i is not None and i < len(cells) else ""
        rating_i = col.get("rating")
        rating = (raw_cells[rating_i].count("images/star.png")
                  if rating_i is not None and rating_i < len(raw_cells) else 0)
        views = get("views")
        cover = re.search(r'src="(data/cover/[^"]+)"', row)
        sample = re.search(r'<source src="([^"]+)"', row)
        song_id = int(idm.group(1))
        hits[song_id] = UsdbHit(
            song_id, " ".join(c for c in cells if c), artist=get("artist"), title=get("title"),
            genre=get("genre"), year=get("year"), edition=get("edition"), golden=get("golden notes"),
            language=get("language"), creator=get("creator"), rating=rating,
            views=int(views) if views.isdigit() else 0,
            cover_url=f"https://usdb.animux.de/{cover.group(1)}" if cover else "",
            sample_url=htmllib.unescape(sample.group(1)) if sample else "")
    return list(hits.values())


def usdb_search(driver: WebDriver, artist: str, title: str, order: str = "rating") -> list[UsdbHit]:
    post_form(driver, "index.php?link=list",
              {"interpret": artist, "title": title, "details": "1", "order": order, "ud": "desc", "limit": "100"})
    check_usdb_session(driver)
    page = driver.page_source
    hits = parse_usdb_results(page)
    shown = re.search(r"There are\s+(\d+)\s+results", page)
    unexpected_empty = not hits and (not shown or int(shown.group(1)) > 0)
    if DEBUG_SNAPSHOTS or unexpected_empty:
        if unexpected_empty:
            log.warning("  USDB answered, but no results could be read (USDB may have changed its layout)")
        save_debug_snapshot(driver, f"search {artist} - {title}")
    return hits


VARIANT_WORDS = ("live", "unplugged", "acoustic", "parody", "literal", "remix", "cover", "duet",
                 "high notes", "karaoke", "instrumental", "medley", "demo", "radio edit", "extended",
                 "short version", "tv size", "voice")


def _variant_adjustment(label: str, asked: str) -> float:
    """Penalize unwanted variant uploads, and reward a variant that was explicitly asked for."""
    asked_variants = [v for v in VARIANT_WORDS if re.search(rf"\b{re.escape(v)}\b", asked, re.I)]
    hit_variants = [v for v in VARIANT_WORDS if re.search(rf"\b{re.escape(v)}\b", label, re.I)]
    delta = 0.0
    if any(v not in asked_variants for v in hit_variants):
        delta -= 0.6
    if asked_variants and any(v in hit_variants for v in asked_variants):
        delta += 0.5
    return delta


def rank_hits(hits: list[UsdbHit], req: SongRequest) -> list[UsdbHit]:
    """Best match first: same artist + title, normal version, popular upload."""
    wanted = normalize(f"{req.artist} {req.title}")
    asked = req.raw.lower()
    top_views = max((h.views for h in hits), default=0) or 1
    if bool(req.artist) != bool(req.title):  # only an artist or only a title: exact name, then popularity
        field_ = "artist" if req.artist else "title"
        for hit in hits:
            name = normalize(getattr(hit, field_))
            label = f"{hit.title} {hit.edition}" if hit.title else hit.text
            hit.score = (2 * (name == wanted) + (wanted in name.split() or name.startswith(wanted))
                         + _variant_adjustment(label, asked) + 0.6 * hit.views / top_views)
        return sorted(hits, key=lambda h: -h.score)
    for hit in hits:
        name = normalize(f"{hit.artist} {hit.title}") if (hit.artist or hit.title) else normalize(hit.text)
        hit.score = difflib.SequenceMatcher(None, wanted, name).ratio()
        # Reward rows that contain every word of the artist and the title.
        if wanted and all(w in name.split() for w in wanted.split()):
            hit.score += 1
        # Prefer the normal studio version unless the song list asked for a variant.
        label = f"{hit.title} {hit.edition}" if hit.title else hit.text
        hit.score += _variant_adjustment(label, asked)
        # Popular uploads are usually the better-timed ones.
        hit.score += 0.3 * hit.views / top_views
    return sorted(hits, key=lambda h: -h.score)  # stable: keeps USDB's rating order on ties


def plain_fragment(text: str) -> str:
    """Longest piece of text without punctuation: "Don't Stop Me Now" -> "Stop Me Now"."""
    parts = [p.strip() for p in re.split(r"[^\w\s]", text) if p.strip()]
    if not parts:
        return text
    idx, best = max(enumerate(parts), key=lambda pair: len(pair[1]))
    # Only drop a dangling single letter left over from an apostrophe ("t Stop Me Now"),
    # never a real opening word like "I Will Always Love You".
    if idx > 0 and len(best.split()) > 1:
        return re.sub(r"^\w\s+", "", best)
    return best


def usdb_find_song(driver: WebDriver, req: SongRequest) -> list[UsdbHit]:
    """USDB songs matching the request, best first."""
    attempts = [(req.artist, req.title),
                (plain_fragment(req.artist), plain_fragment(req.title)),
                ("", req.title),
                ("", plain_fragment(req.title))]
    hits: list[UsdbHit] = []
    tried = set()
    for artist, title in attempts:
        if (artist, title) in tried or not (artist or title):
            continue
        if tried:
            log.info("  no USDB hit yet, retrying with artist=%r title=%r", artist, title)
        tried.add((artist, title))
        hits = usdb_search(driver, artist, title)
        if hits:
            break
    if not hits:
        return []
    ranked = rank_hits(hits, req)
    best = ranked[0]
    log.info("  USDB match #%d: %s (%s, %s views)", best.song_id, best.label, best.edition or "no edition",
             best.views)
    return ranked


def usdb_suggestions(driver: WebDriver, req: SongRequest, limit: int = 5) -> list[UsdbHit]:
    """'Did you mean...?' for a song that wasn't found: broader searches, closest names first."""
    wanted = normalize(f"{req.artist} {req.title}")
    words = sorted({w for w in normalize(req.title).split() if len(w) >= 4}, key=len, reverse=True)
    queries = [("", w) for w in words[:2]] + ([(plain_fragment(req.artist), "")] if req.artist else [])
    found: dict[int, UsdbHit] = {}
    for artist, title in queries:
        for hit in usdb_search(driver, artist, title):
            found.setdefault(hit.song_id, hit)
    for hit in found.values():
        hit.score = difflib.SequenceMatcher(None, wanted, normalize(f"{hit.artist} {hit.title}")).ratio()
    good = sorted((h for h in found.values() if h.score >= 0.5), key=lambda h: (-h.score, -h.views))
    return good[:limit]


def usdb_get_txt(driver: WebDriver, song_id: int) -> str:
    post_form(driver, f"index.php?link=gettxt&id={song_id}", {"wd": "1"})
    try:
        area = WebDriverWait(driver, 30).until(EC.presence_of_element_located((By.TAG_NAME, "textarea")))
    except WebDriverException:
        check_usdb_session(driver)
        save_debug_snapshot(driver, f"gettxt {song_id} no textarea")
        raise
    txt = area.get_attribute("value") or ""
    if DEBUG_SNAPSHOTS:
        save_debug_snapshot(driver, f"gettxt {song_id}")
    if "#TITLE" not in txt.upper():
        save_debug_snapshot(driver, f"gettxt {song_id} no title")
        raise RuntimeError(f"USDB returned no UltraStar text for song {song_id}")
    return txt.replace("\r\n", "\n")


def usdb_youtube_ids(driver: WebDriver, song_id: int, txt: str) -> list[str]:
    """YouTube ids the USDB uploader/commenters linked (they match the timing)."""
    ids: list[str] = []
    # Many USDB files carry resource tags in #VIDEO, e.g. "#VIDEO:v=abc123def45,co=..."
    video_header = re.search(r"^#VIDEO:(.*)$", txt, re.M | re.I)
    if video_header:
        for key, value in re.findall(r"(?:^|,)\s*(\w+)=([^,]+)", video_header.group(1)):
            if key in ("v", "a"):
                found = YT_ID_RE.search(value)
                vid = found.group(1) if found else value.strip()
                if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
                    ids.append(vid)
    driver.get(f"{USDB_BASE}?link=detail&id={song_id}")
    check_usdb_session(driver)
    if DEBUG_SNAPSHOTS:
        save_debug_snapshot(driver, f"detail {song_id}")
    ids += YT_ID_RE.findall(driver.page_source)
    return list(dict.fromkeys(ids))


def usdb_fetch_cover(driver: WebDriver, song_id: int) -> bytes | None:
    """The song's cover from USDB, downloaded by the logged-in browser itself."""
    try:
        if not on_usdb(driver):
            driver.get(f"{USDB_BASE}?link=home")
        data = driver.execute_async_script(
            """
            const [url, done] = arguments;
            fetch(url, {credentials: 'include'})
              .then(r => r.ok ? r.blob() : null)
              .then(b => {
                  if (!b || !b.type.startsWith('image/')) return done(null);
                  const fr = new FileReader();
                  fr.onload = () => done(fr.result);
                  fr.onerror = () => done(null);
                  fr.readAsDataURL(b);
              })
              .catch(() => done(null));
            """,
            f"https://usdb.animux.de/data/cover/{song_id}.jpg")
    except WebDriverException:
        log.debug("cover fetch failed", exc_info=True)
        return None
    if not data or "," not in data:
        return None
    try:
        raw = base64.b64decode(data.split(",", 1)[1])
    except (ValueError, binascii.Error):
        return None
    return raw if len(raw) > 2000 else None  # tiny files are placeholders


# --------------------------------------------------------------------------- #
# YouTube (yt-dlp)
# --------------------------------------------------------------------------- #
_YOUTUBE_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")


def youtube_id_from_url(url: str) -> str | None:
    m = YT_ID_RE.search(url)
    if m:
        return m.group(1)
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in _YOUTUBE_HOSTS):
        q = parse_qs(parsed.query).get("v")
        if q and re.fullmatch(r"[A-Za-z0-9_-]{11}", q[0]):
            return q[0]
    return None


class _YtdlpLogger:
    def debug(self, msg): log.debug("yt-dlp: %s", msg)
    info = warning = error = debug


def _ytdlp_progress(d: dict) -> None:
    check_cancel()  # lets Stop interrupt a running download
    if d.get("status") == "downloading":
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        if total:
            emit("download_progress", fraction=min(1.0, d.get("downloaded_bytes", 0) / total),
                 speed=d.get("speed") or 0, eta=d.get("eta"))


def ytdlp_base_options(args) -> dict:
    opts: dict = {"logger": _YtdlpLogger(), "progress_hooks": [_ytdlp_progress], "quiet": True,
                  "noprogress": True, "noplaylist": True,
                  "retries": 5, "fragment_retries": 5, "overwrites": True}
    # YouTube needs a JavaScript runtime to unlock most formats.
    runtimes = {name: {"path": path} for name in ("deno", "node", "bun")
                if (path := shutil.which(name))}
    if runtimes:
        opts["js_runtimes"] = runtimes
    if getattr(args, "yt_cookies", False) and getattr(args, "browser_setup", None) is not None:
        # Only needed if YouTube asks to "sign in to confirm you're not a bot".
        setup = args.browser_setup
        opts["cookiesfrombrowser"] = (setup.name, str(setup.profile_dir), None, None)
    return opts


def _ytdlp_info(target: str, args, flat: bool = True) -> dict | None:
    """yt-dlp metadata (no download), retrying once without broken browser cookies."""
    for _ in range(2):
        used_cookies = bool(getattr(args, "yt_cookies", False))
        opts = ytdlp_base_options(args) | {"skip_download": True}
        if flat:
            opts["extract_flat"] = "in_playlist"
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(target, download=False)
        except (yt_dlp.utils.YoutubeDLError, PermissionError, RuntimeError) as exc:
            full = str(exc)
            msg = (full.splitlines() or [type(exc).__name__])[0].removeprefix("ERROR: ")
            log.debug("yt-dlp lookup detail for %s: %s", target, full)
            if cookies_failed(msg, args, used_cookies=used_cookies):
                continue
            log.warning("  YouTube lookup failed: %s", msg)
            return None
    return None


def _candidate(entry: dict, min_seconds: float) -> dict:
    vid = entry["id"]
    duration = entry.get("duration") or 0
    thumbs = [t.get("url") for t in entry.get("thumbnails") or [] if t.get("url")]
    return {"id": vid, "title": entry.get("title") or vid,
            "channel": entry.get("channel") or entry.get("uploader") or "",
            "duration": duration, "thumbnail": thumbs[-1] if thumbs else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            "url": f"https://www.youtube.com/watch?v={vid}",
            "fits": bool(duration) and duration + 1 >= min_seconds,
            "sane": 60 <= duration <= 900}


def youtube_candidates(query: str, args, min_seconds: float = 0, limit: int = 10) -> list[dict]:
    """YouTube search results with title/channel/duration/thumbnail, best first.

    Prefers the shortest upload that is still long enough for the whole lyric
    (min_seconds): longer uploads usually add an intro or skit, which would
    put the lyrics out of sync. Shorts and very long uploads go last.
    """
    info = _ytdlp_info(f"ytsearch{limit}:{query}", args)
    entries = [_candidate(e, min_seconds) for e in (info or {}).get("entries") or [] if e.get("id")]
    covering = sorted((c for c in entries if c["sane"] and c["fits"]), key=lambda c: c["duration"])
    rest = [c for c in entries if c["sane"] and not c["fits"]]
    odd = [c for c in entries if not c["sane"]]
    return covering + rest + odd


def youtube_video_info(vid: str, args, min_seconds: float = 0) -> dict | None:
    info = _ytdlp_info(f"https://www.youtube.com/watch?v={vid}", args, flat=False)
    return _candidate(info, min_seconds) if info and info.get("id") else None


def youtube_search(query: str, args, min_seconds: float = 0) -> list[str]:
    """YouTube ids for query, best first (see youtube_candidates)."""
    found = youtube_candidates(query, args, min_seconds)
    sane = [c["id"] for c in found if c["sane"]]
    return sane or [c["id"] for c in found]


NOISE_RE = re.compile(
    r"[\(\[][^\)\]]*(official|video|audio|lyrics?|visuali[sz]er|hd|hq|4k|remaster|mv|clip|explicit)"
    r"[^\)\]]*[\)\]]", re.I)


def clean_video_title(title: str, channel: str = "") -> str:
    """'Queen – Bohemian Rhapsody (Official Video Remastered)' -> 'Queen - Bohemian Rhapsody'."""
    title = NOISE_RE.sub("", title)
    title = re.sub(r"\s+(ft\.?|feat\.?|featuring)\s+[^-|]+$", "", title, flags=re.I)
    title = re.sub(r"\s*[|•].*$", "", title)
    title = re.sub(r"\s+[–—]\s+", " - ", title)
    title = re.sub(r"\s+", " ", title).strip(" -\"'")
    if " - " not in title:
        artist = re.sub(r"\s*-\s*Topic$|VEVO$|\s*Official$", "", channel or "", flags=re.I).strip()
        if artist:
            title = f"{artist} - {title}"
    return title


_SKIP_PLAYLIST_TITLES = {"[deleted video]", "[private video]", "deleted video", "private video"}


def playlist_to_song_lines(url: str, args) -> list[str]:
    """Turn a YouTube playlist (or a single video) into 'Artist - Title' lines."""
    info = _ytdlp_info(url, args)
    if not info:
        return []
    lines = []
    for e in info.get("entries") or [info]:
        if not e:
            continue
        raw_title = (e.get("title") or "").strip()
        if raw_title.lower() in _SKIP_PLAYLIST_TITLES:
            continue
        artist, track = e.get("artist") or e.get("creator"), e.get("track")
        if artist and track:
            line = f"{artist.split(',')[0].strip()} - {track.strip()}"
        else:
            line = clean_video_title(raw_title, e.get("channel") or e.get("uploader") or "")
        if line and line not in lines:
            lines.append(line)
    return lines


def lyrics_end_seconds(txt: str) -> float:
    """When the last sung note ends, in seconds (0 if it can't be worked out)."""
    try:
        bpm = float(header_value(txt, "BPM").replace(",", "."))
        if bpm <= 0 or not math.isfinite(bpm):
            return 0.0
        gap = float((header_value(txt, "GAP") or "0").replace(",", "."))
        last = max(int(b) + int(n) for b, n in re.findall(r"^[:*FRG] (-?\d+) (\d+) ", txt, re.M))
        return gap / 1000 + last * 60 / (bpm * 4)
    except ValueError:
        return 0.0


# --------------------------------------------------------------------------- #
# UltraStar txt handling
# --------------------------------------------------------------------------- #
def header_value(txt: str, key: str) -> str:
    m = re.search(rf"^#{key}:(.*)$", txt, re.M | re.I)
    return m.group(1).strip() if m else ""


def read_headers(txt: str) -> dict[str, str]:
    """All '#KEY:value' lines before the notes."""
    headers: dict[str, str] = {}
    for line in txt.split("\n"):
        if not line.startswith("#"):
            if line.strip():
                break
            continue
        key, _, value = line[1:].partition(":")
        headers.setdefault(key.strip().upper(), value.strip())
    return headers


def set_header(txt: str, key: str, value: str) -> str:
    """Change (or add, after #TITLE) a header line."""
    lines = txt.split("\n")
    pattern = re.compile(rf"^#{re.escape(key)}:", re.I)
    for i, line in enumerate(lines):
        if pattern.match(line):
            lines[i] = f"#{key}:{value}"
            return "\n".join(lines)
        if line.strip() and not line.startswith("#"):
            break
    at = next((i + 1 for i, ln in enumerate(lines) if re.match(r"#TITLE:", ln, re.I)), 0)
    lines.insert(at, f"#{key}:{value}")
    return "\n".join(lines)


def lyrics_text(txt: str) -> str:
    """Readable lyrics rebuilt from the notes (one line per phrase, duet parts marked)."""
    out, cur = [], ""
    for line in txt.split("\n"):
        if line.startswith("#"):
            continue
        m = NOTE_RE.match(line)
        if m:
            cur += m.group(5).replace("~", "")
            continue
        s = line.strip()
        if cur.strip() and (s.startswith("-") or s.upper().startswith("P") or s == "E"):
            out.append(re.sub(r"\s+", " ", cur).strip())
            cur = ""
        if re.fullmatch(r"P\s*[123]", s, re.I):
            out.append(f"\n[Singer {s[-1]}]" if s[-1] != "3" else "\n[Both singers]")
        if s == "E":
            break
    if cur.strip():
        out.append(re.sub(r"\s+", " ", cur).strip())
    return "\n".join(out).strip()


def gap_ms(txt: str) -> float:
    try:
        return float((header_value(txt, "GAP") or "0").replace(",", "."))
    except ValueError:
        return 0.0


_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def safe_name(text: str) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text)
    text = re.sub(r"\s+", " ", text)[:150].strip().rstrip(".")
    if not text:
        return "Unknown"
    if text.split(".", 1)[0].upper() in _WINDOWS_RESERVED:
        text = f"_{text}"
    return text


# Detects UTF-8 bytes misdecoded as Latin-1 (\x80-\xbf) or Windows-1252 (e.g. Ã„/Ã–/Ãœ/ÃŸ/Ã‰)
MOJIBAKE_RE = re.compile(
    r"Ã[\x80-\xbf\u20ac\u201a\u0192\u201e\u2026\u2020\u2021\u02c6\u2030\u0160\u2039\u0152"
    r"\u017d\u2018\u2019\u201c\u201d\u2022\u2013\u2014\u02dc\u2122\u0161\u203a\u0153\u017e\u0178]"
    r"|â€|Â[\xa0-\xbf]"
)


def _repair_cp1252_text(text: str) -> str | None:
    try:
        repaired = text.encode("cp1252").decode("utf-8")
        if len(MOJIBAKE_RE.findall(repaired)) < len(MOJIBAKE_RE.findall(text)):
            return repaired
    except (UnicodeEncodeError, UnicodeDecodeError):
        return None
    return None


def clean_txt(txt: str) -> tuple[str, list[str]]:
    """Fix encoding damage in a USDB txt. Returns (text, list of fixes made).

    Note: '~' in the lyrics is NOT damage. In UltraStar it means "keep singing
    the previous syllable on this note"; the game hides it on screen.
    """
    fixes = []
    txt = txt.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if MOJIBAKE_RE.search(txt):
        repaired = _repair_cp1252_text(txt)
        if repaired is not None:
            txt = repaired
            fixes.append("repaired broken accents (UTF-8 read as Windows-1252)")
        else:
            # Mixed-encoding file: repair line by line where possible.
            fixed_any = False
            repaired_lines = []
            for line in txt.split("\n"):
                if MOJIBAKE_RE.search(line) and (fixed_line := _repair_cp1252_text(line)) is not None:
                    repaired_lines.append(fixed_line)
                    fixed_any = True
                else:
                    repaired_lines.append(line)
            if fixed_any:
                txt = "\n".join(repaired_lines)
                fixes.append("repaired broken accents (UTF-8 read as Windows-1252)")
            if MOJIBAKE_RE.search(txt):
                fixes.append("WARNING: text looks garbled and could not be repaired")
    if "\x00" in txt:
        txt = txt.replace("\x00", "")
        fixes.append("removed NUL characters")
    lines = [ln.rstrip("\n") for ln in txt.split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines or lines[-1].strip() != "E":
        lines.append("E")
        fixes.append("added missing end marker 'E'")
    return "\n".join(lines) + "\n", fixes


NOTE_RE = re.compile(r"^([:*FRG]) (-?\d+) (\d+) (-?\d+) ?(.*)$")


def remove_tildes(txt: str) -> tuple[str, int]:
    """Remove UltraStar's '~' (held-syllable) markers, for apps that display them.

    A note that is only '~' is merged into the note before it (that syllable is
    simply held longer); a '~' stuck to letters, like '~s,', is just dropped.
    The sung words stay exactly the same. Returns (text, notes changed).
    """
    out: list[str] = []
    prev: int | None = None  # index in out of the previous note in this phrase
    changed = 0
    for line in txt.split("\n"):
        m = NOTE_RE.match(line)
        if not m:
            out.append(line)
            prev = None  # line break ("- ..."), player switch ("P1"/"P2") or end
            continue
        kind, start, length, pitch, text = m.groups()
        if "~" not in text:
            out.append(line)
            prev = len(out) - 1
            continue
        changed += 1
        stripped = text.replace("~", "")
        if stripped.strip() == "" and prev is not None:
            pk, ps, pl, pp, pt = NOTE_RE.match(out[prev]).groups()
            new_len = max(int(pl), int(start) + int(length) - int(ps))
            out[prev] = f"{pk} {ps} {new_len} {pp} {pt}{stripped}"
            continue
        out.append(f"{kind} {start} {length} {pitch} {stripped}")
        prev = len(out) - 1
    return "\n".join(out), changed


def rewrite_media_headers(txt: str, mp3_name: str | None, mp4_name: str | None,
                          cover_name: str | None = None, background_name: str | None = None) -> str:
    """Point #MP3 / #AUDIO / #VIDEO / #COVER / #BACKGROUND at our files; leave the notes untouched.

    Lines for files we don't have are removed (USDB files often name covers that don't exist).
    """
    lines = txt.split("\n")
    body_start = next((i for i, ln in enumerate(lines) if ln.strip() and not ln.startswith("#")), len(lines))
    header, body = lines[:body_start], lines[body_start:]

    out: list[str] = []
    for line in header:
        key = line[1:].split(":", 1)[0].strip().upper() if line.startswith("#") else ""
        if key in ("MP3", "AUDIO", "VIDEO", "COVER", "BACKGROUND"):
            continue  # re-added below with our filenames
        out.append(line)

    new = []
    if mp3_name:
        new.append(f"#MP3:{mp3_name}")
        if header_value(txt, "AUDIO") or header_value(txt, "VERSION"):
            new.append(f"#AUDIO:{mp3_name}")  # UltraStar format >= 1.1 uses #AUDIO
    if cover_name:
        new.append(f"#COVER:{cover_name}")
    if background_name:
        new.append(f"#BACKGROUND:{background_name}")
    if mp4_name:
        new.append(f"#VIDEO:{mp4_name}")

    # Put them right after #TITLE/#ARTIST (or #VERSION) like UltraStar does.
    insert_at = 0
    for i, line in enumerate(out):
        if re.match(r"#(VERSION|TITLE|ARTIST):", line, re.I):
            insert_at = i + 1
    out[insert_at:insert_at] = new
    return "\n".join(out + body)


def prepare_lyrics(txt: str, keep_tilde: bool) -> tuple[str, list[str]]:
    """All automatic lyric clean-ups in one place."""
    txt, fixes = clean_txt(txt)
    if not keep_tilde:
        txt, n = remove_tildes(txt)
        if n:
            fixes.append(f"removed '~' from {n} notes")
    return txt, fixes


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #
MIN_FREE_BYTES = 2 * 1024**3       # stop downloading below 2 GB free
MAX_VIDEO_CANDIDATES = 6           # videos to try per song before giving up
AUDIO_TOO_LONG_SECONDS = 300       # this much longer than the lyrics = wrong upload
AV_MISMATCH_SECONDS = 15           # MP3 and MP4 lengths must agree this closely
LOCAL_LYRIC_FIXES = ("garbled characters", "'~' markers", "missing end marker 'E'")
META_FILE = ".karaoke.json"        # per-song notes for --repair (UltraStar ignores it)
COVER_SUFFIX = " [CO].jpg"         # the naming UltraStar Deluxe uses
CHECK_VERSION = 3                  # bump when the checks change, to refresh cached results


@dataclass
class Problem:
    kind: str   # lyrics-local | lyrics-usdb | lyrics-extra | headers | audio | audio-wrong | video | cover
    text: str
    severity: str = "error"   # "error" makes the song FAIL; "warning" is worth a look

    def __str__(self) -> str:
        return self.text


def errors_only(problems: list[Problem]) -> list[Problem]:
    return [p for p in problems if p.severity == "error"]


def lyrics_problems(txt: str, keep_tilde: bool) -> list[str]:
    problems = []
    notes = [m for line in txt.split("\n") if (m := NOTE_RE.match(line))]
    if not header_value(txt, "TITLE") or not header_value(txt, "ARTIST"):
        problems.append("missing #TITLE or #ARTIST")
    try:
        if float(header_value(txt, "BPM").replace(",", ".")) <= 0:
            raise ValueError
    except ValueError:
        problems.append("missing or invalid #BPM")
    if len(notes) < 20:
        problems.append(f"only {len(notes)} notes")
    if MOJIBAKE_RE.search(txt):
        problems.append("garbled characters")
    if not keep_tilde and any("~" in m.group(5) for m in notes):
        problems.append("'~' markers")
    if txt.rstrip().split("\n")[-1].strip() != "E":
        problems.append("missing end marker 'E'")
    return problems


def probe(path: Path) -> dict | None:
    """Length and streams of a media file via ffprobe (None if unreadable)."""
    if not path.exists() or path.stat().st_size < 50_000:
        return None
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=60)
        if out.returncode != 0:
            log.debug("ffprobe failed for %s (rc=%d): %s", path.name, out.returncode, (out.stderr or "").strip()[:200])
            return None
        data = json.loads(out.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        log.debug("ffprobe error for %s: %s", path.name, exc)
        return None
    streams = data.get("streams") or []
    try:
        duration = float((data.get("format") or {}).get("duration") or 0)
    except ValueError:
        duration = 0.0
    has_audio = any(st.get("codec_type") == "audio" for st in streams)
    has_video = any(st.get("codec_type") == "video"
                    and not (st.get("disposition") or {}).get("attached_pic") for st in streams)
    if duration <= 0 or not (has_audio or has_video):
        return None
    return {"duration": duration, "audio": has_audio, "video": has_video}


def media_seconds(path: Path) -> float:
    info = probe(path)
    return info["duration"] if info else 0.0


def audio_problem(mp3: Path, lyrics_end: float) -> tuple[str, str] | None:
    """(code, text) if the MP3 is unusable; code 'wrong' means a wrong version."""
    if not mp3.exists():
        return ("missing", "MP3 missing")
    info = probe(mp3)
    if not info or not info["audio"] or info["duration"] < 30:
        return ("damaged", "MP3 is damaged or empty")
    d = info["duration"]
    if lyrics_end and d + 1 < lyrics_end:
        return ("wrong", f"MP3 is {d:.0f}s but the lyrics run to {lyrics_end:.0f}s (wrong version?)")
    if lyrics_end and d > lyrics_end + AUDIO_TOO_LONG_SECONDS:
        return ("wrong", f"MP3 is {d:.0f}s but the lyrics end at {lyrics_end:.0f}s (wrong version?)")
    return None


def video_problem(mp4: Path, audio_seconds: float) -> str | None:
    if not mp4.exists():
        return "MP4 missing"
    info = probe(mp4)
    if not info or not info["video"] or info["duration"] < 30:
        return "MP4 is damaged or has no picture"
    if audio_seconds and abs(info["duration"] - audio_seconds) > AV_MISMATCH_SECONDS:
        return f"MP4 ({info['duration']:.0f}s) and MP3 ({audio_seconds:.0f}s) lengths don't match"
    return None


def main_txt(folder: Path) -> Path | None:
    preferred = folder / f"{folder.name}.txt"
    if preferred.exists():
        return preferred
    txts = sorted(folder.glob("*.txt"))
    return txts[0] if txts else None


def cover_path(folder: Path, base: str) -> Path:
    return folder / f"{base}{COVER_SUFFIX}"


def find_cover(folder: Path, base: str, txt: str = "") -> Path | None:
    """Our cover, or the file the #COVER line names if it exists inside this folder."""
    ours = cover_path(folder, base)
    if ours.exists():
        return ours
    named = header_value(txt, "COVER") if txt else ""
    if named:
        try:
            candidate = (folder / named).resolve()
            folder_resolved = folder.resolve()
            if candidate.parent == folder_resolved and candidate.is_file():
                return folder / candidate.name
        except OSError:
            return None
    return None


def check_song_folder(folder: Path, args) -> list[Problem]:
    """Everything that has to be right for the song to play in the karaoke app."""
    txt_path = main_txt(folder)
    if not txt_path:
        return [Problem("lyrics-usdb", "lyrics .txt missing")]
    problems: list[Problem] = []
    extra = len(list(folder.glob("*.txt"))) - 1
    if extra:
        problems.append(Problem("lyrics-extra", f"{extra + 1} .txt files in the folder (song may show twice)"))
    txt = txt_path.read_text(encoding="utf-8", errors="replace")
    for p in lyrics_problems(txt, args.keep_tilde):
        problems.append(Problem("lyrics-local" if p in LOCAL_LYRIC_FIXES else "lyrics-usdb", f"lyrics: {p}"))

    base = txt_path.stem
    mp3, mp4 = folder / f"{base}.mp3", folder / f"{base}.mp4"
    a = audio_problem(mp3, lyrics_end_seconds(txt))
    if a:
        problems.append(Problem("audio-wrong" if a[0] == "wrong" else "audio", a[1]))
    elif header_value(txt, "MP3") != mp3.name:
        problems.append(Problem("headers", "#MP3 doesn't point at the MP3"))
    if not args.no_video:
        v = video_problem(mp4, media_seconds(mp3))
        if v:
            problems.append(Problem("video", v))
        elif header_value(txt, "VIDEO") != mp4.name:
            problems.append(Problem("headers", "#VIDEO doesn't point at the MP4"))
    if getattr(args, "covers", True):
        cover = find_cover(folder, base, txt)
        if not cover:
            problems.append(Problem("cover", "no cover image", "warning"))
        elif header_value(txt, "COVER") != cover.name:
            problems.append(Problem("headers", "#COVER doesn't point at the cover", "warning"))
    return problems


def _check_signature(folder: Path, args) -> list:
    files = sorted((f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in folder.iterdir()
                   if f.is_file() and f.suffix.lower() in (".txt", ".mp3", ".mp4", ".jpg", ".png"))
    return [CHECK_VERSION, bool(args.keep_tilde), bool(args.no_video), bool(getattr(args, "covers", True)), files]


def check_song_folder_cached(folder: Path, args, force: bool = False) -> list[Problem]:
    """check_song_folder, remembered in .karaoke.json until a file or setting changes."""
    try:
        sig = json.loads(json.dumps(_check_signature(folder, args)))
    except OSError:
        return check_song_folder(folder, args)
    meta = load_meta(folder)
    cached = meta.get("check") or {}
    if not force and cached.get("sig") == sig:
        return [Problem(**p) for p in cached.get("problems", [])]
    problems = check_song_folder(folder, args)
    txt_path = main_txt(folder)
    headers = read_headers(txt_path.read_text(encoding="utf-8", errors="replace")) if txt_path else {}
    changes: dict = {
        "check": {"sig": sig, "problems": [asdict(p) for p in problems],
                  "time": datetime.now().isoformat(timespec="seconds")},
        "info": {k.lower(): headers.get(k, "") for k in ("ARTIST", "TITLE", "LANGUAGE", "GENRE", "YEAR", "EDITION")},
    }
    if not meta.get("added"):
        try:
            changes["added"] = datetime.fromtimestamp(folder.stat().st_mtime).isoformat(timespec="seconds")
        except OSError:
            pass
    try:
        update_meta(folder, changes)
    except OSError as exc:
        log.debug("could not cache check result for %s: %s", folder.name, exc)
    return problems


def load_meta(folder: Path) -> dict:
    try:
        return json.loads((folder / META_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_meta(result: SongResult) -> None:
    meta = load_meta(result.folder)
    meta.update({
        "request": result.request.raw,
        "usdb_id": result.usdb_id or meta.get("usdb_id"),
        "usdb_videos": result.video_ids or meta.get("usdb_videos", []),
        "video_used": result.video_used or meta.get("video_used"),
        "video_from_search": result.video_from_search,
        "video_chosen_by_user": result.video_chosen or (meta.get("video_chosen_by_user", False)
                                                         and result.video_used in (None, meta.get("video_used"))),
        "bad_videos": sorted(set(meta.get("bad_videos", [])) | set(result.bad_videos)),
        "checked": datetime.now().isoformat(timespec="seconds"),
        "problems": result.notes,
        "error_code": result.error_code,
    })
    if result.normalized is not None:
        meta["normalized"] = result.normalized
    meta.setdefault("added", datetime.now().isoformat(timespec="seconds"))
    update_meta(result.folder, meta)


def update_meta(folder: Path, changes: dict) -> dict:
    meta = load_meta(folder)
    meta.update(changes)
    write_text_atomic(folder / META_FILE, json.dumps(meta, indent=2, ensure_ascii=False))
    return meta


# --------------------------------------------------------------------------- #
# Downloading (with verification)
# --------------------------------------------------------------------------- #
PERMANENT_ERRORS = ("available in your country", "video unavailable", "private video",
                    "has been removed", "blocked", "copyright", "members-only", "live event",
                    "premieres in", "does not exist")
LOGIN_ERRORS = ("sign in to confirm", "not a bot", "confirm your age", "inappropriate for some users")
OUTDATED_ERRORS = ("nsig", "signature", "requested format is not available", "unable to extract",
                   "http error 403")
COOKIE_ERRORS = ("secretstorage", "cookies database", "decrypt", "keyring", "could not copy",
                 "cookies from browser", "failed to load cookies")
STATS = {"outdated": 0}


def cookies_failed(msg: str, args, used_cookies: bool | None = None) -> bool:
    """If the browser's cookies can't be read, stop using them (instead of failing everything)."""
    if not any(e in msg.lower() for e in COOKIE_ERRORS):
        return False
    with _STATE_LOCK:
        active = getattr(args, "yt_cookies", False)
        if not active and not used_cookies:
            return False
        if not active:
            return True  # another download thread already switched them off
        args.yt_cookies = False
        args.cookies_broken = True
    log.warning("    couldn't read the browser's YouTube cookies (%s); continuing without them", msg[:120])
    return True


def ytdlp_run(url: str, extra_opts: dict, args) -> str | None:
    """Run yt-dlp; returns None on success or a short error message."""
    msg = "unknown error"
    attempt = 0
    cookie_switches = 0
    while attempt < 3:
        check_cancel()
        used_cookies = bool(getattr(args, "yt_cookies", False) and getattr(args, "browser_setup", None) is not None)
        try:
            with yt_dlp.YoutubeDL(ytdlp_base_options(args) | extra_opts) as ydl:
                ydl.download([url])
            return None
        except (yt_dlp.utils.YoutubeDLError, PermissionError, RuntimeError) as exc:
            full = str(exc)
            msg = (full.splitlines() or [type(exc).__name__])[0].removeprefix("ERROR: ")
            log.debug("yt-dlp error detail for %s: %s", url, full)
            low = msg.lower()
            if cookies_failed(msg, args, used_cookies=used_cookies) and cookie_switches < 2:
                cookie_switches += 1
                continue
            if (not used_cookies and any(e in low for e in LOGIN_ERRORS)
                    and not getattr(args, "cookies_broken", False)
                    and getattr(args, "browser_setup", None) is not None
                    and cookie_switches < 2):
                with _STATE_LOCK:
                    switched = not args.yt_cookies
                    args.yt_cookies = True  # keep using them for the rest of the run
                if switched:
                    log.warning("    YouTube wants a login; retrying with your %s YouTube cookies",
                                args.browser_setup.kind.label)
                cookie_switches += 1
                continue
            if any(e in low for e in PERMANENT_ERRORS):
                return msg
            if any(e in low for e in OUTDATED_ERRORS):
                with _STATE_LOCK:
                    STATS["outdated"] += 1
            attempt += 1
            if attempt < 3:
                log.info("    temporary error (%s), retrying...", msg[:80])
                CANCEL.wait(5 * attempt)
                check_cancel()
    return msg


def download_candidate(vid: str, folder: Path, kind: str, args) -> tuple[Path, str | None]:
    """Download one video's mp3 or mp4 into a hidden temp file in folder."""
    tag = "a" if kind == "mp3" else "v"
    target = folder / f".try-{vid}-{tag}.{kind}"
    opts: dict = {"outtmpl": str(folder / f".try-{vid}-{tag}.%(ext)s")}
    if kind == "mp3":
        opts |= {"format": "bestaudio/best",
                 "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                     "preferredquality": "320"}]}
    else:
        h = args.max_height
        opts |= {
            # Prefer H.264 + AAC in MP4: it plays in every UltraStar build.
            "format": (f"bv*[height<={h}][vcodec^=avc1]+ba[ext=m4a]/"
                       f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/"
                       f"b[height<={h}][ext=mp4]/bv*[height<={h}]+ba/b"),
            "merge_output_format": "mp4",
            "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
        }
    err = ytdlp_run(f"https://www.youtube.com/watch?v={vid}", opts, args)
    if err is None and not target.exists():
        err = f"yt-dlp finished but {target.name} is missing"
    return target, err


# --------------------------------------------------------------------------- #
# Covers and volume
# --------------------------------------------------------------------------- #
def image_size(path: Path) -> tuple[int, int] | None:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height", "-of", "csv=p=0", str(path)],
                             capture_output=True, text=True, timeout=30)
        w, h = (int(x) for x in out.stdout.strip().split(",")[:2])
        return w, h
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def square_image(src: Path, dest: Path, size: int = 600, seek: float | None = None) -> bool:
    """Centre-crop src (an image, or a video frame at `seek` seconds) to a square JPEG."""
    tmp = dest.with_name(f".{dest.stem}.{os.getpid()}.tmp.jpg")
    cmd = ["ffmpeg", "-v", "error", "-y"] + (["-ss", f"{seek:.1f}"] if seek is not None else []) + [
        "-i", str(src), "-frames:v", "1", "-vf", f"crop='min(iw,ih)':'min(iw,ih)',scale={size}:{size}",
        "-q:v", "3", str(tmp)]
    try:
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        ok = run.returncode == 0 and tmp.exists()
        if ok and (image_size(tmp) or (0, 0))[0] >= 100:
            os.replace(tmp, dest)
            return True
        if not ok:
            log.debug("square_image ffmpeg failed for %s: %s", src.name, (run.stderr or "").strip()[:200])
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.debug("square_image error for %s: %s", src.name, exc)
    tmp.unlink(missing_ok=True)
    return False


def save_image(data: bytes, dest: Path) -> bool:
    tmp = dest.with_name(f".{dest.stem}.{os.getpid()}.dl")
    try:
        tmp.write_bytes(data)
        size = image_size(tmp)
        if size and min(size) >= 100:
            is_jpeg = data.startswith(b"\xff\xd8\xff")
            if abs(size[0] - size[1]) > 2 or (dest.suffix.lower() in (".jpg", ".jpeg") and not is_jpeg):
                return square_image(tmp, dest, size=min(600, min(size)))
            os.replace(tmp, dest)
            return True
    except OSError as exc:
        log.debug("save_image failed for %s: %s", dest.name, exc)
    finally:
        tmp.unlink(missing_ok=True)
    return False


def youtube_cover(vid: str, dest: Path) -> bool:
    for name in ("maxresdefault", "sddefault", "hqdefault"):
        try:
            req = urllib.request.Request(f"https://i.ytimg.com/vi/{vid}/{name}.jpg",
                                         headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read()
        except (OSError, ValueError) as exc:
            log.debug("youtube_cover %s/%s failed: %s", vid, name, exc)
            continue
        if len(data) > 5000 and save_image(data, dest):  # tiny = YouTube's grey placeholder
            return True
    return False


def ensure_cover(result: SongResult, args, driver_getter: Callable[[], WebDriver] | None = None,
                 usdb_only: bool = False) -> bool:
    """Give the song a square cover: USDB's, else the YouTube thumbnail, else a video frame."""
    if not getattr(args, "covers", True) or not result.folder:
        return False
    if find_cover(result.folder, result.base, result.txt):
        return True
    dest = cover_path(result.folder, result.base)
    if driver_getter and result.usdb_id:
        data = usdb_fetch_cover(driver_getter(), result.usdb_id)
        if data and save_image(data, dest):
            log.info("  cover: from USDB")
            return True
    if usdb_only:
        return False
    if result.video_used and youtube_cover(result.video_used, dest):
        log.info("  cover: YouTube thumbnail")
        return True
    mp4 = result.folder / f"{result.base}.mp4"
    if mp4.exists() and square_image(mp4, dest, seek=max(1.0, media_seconds(mp4) * 0.3)):
        log.info("  cover: a frame from the video")
        return True
    return False


def normalize_loudness(path: Path) -> bool:
    """Even out the volume (EBU R128, -16 LUFS) so every song plays about as loud."""
    tmp = path.with_name(f".norm-{os.getpid()}-{path.name}")
    try:
        before = media_seconds(path)
        if before <= 0:
            log.warning("    volume levelling skipped: unreadable audio")
            return False
        run = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-vn", "-af",
                              "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "44100", "-c:a", "libmp3lame",
                              "-b:a", "320k", str(tmp)], capture_output=True, text=True, timeout=900)
        after = media_seconds(tmp) if run.returncode == 0 else 0.0
        if run.returncode != 0 or after <= 0 or abs(after - before) > 2:
            log.warning("    volume levelling failed: %s", (run.stderr.strip().splitlines() or ["?"])[-1][:200])
            return False
        os.replace(tmp, path)
        return True
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("    volume levelling failed: %s", exc)
        return False
    finally:
        tmp.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Song stages
# --------------------------------------------------------------------------- #
def finalize(result: SongResult, args) -> None:
    """Point the txt at the files we have, run the full check, save notes."""
    emit("song_state", state="checking", detail="Checking lyrics, audio and video")
    folder, base = result.folder, result.base
    mp3, mp4 = folder / f"{base}.mp3", folder / f"{base}.mp4"
    ensure_cover(result, args)
    has_mp3 = probe(mp3) is not None
    has_mp4 = not args.no_video and probe(mp4) is not None
    cover = find_cover(folder, base, result.txt) if getattr(args, "covers", True) else None
    write_text_atomic(folder / f"{base}.txt", rewrite_media_headers(
        result.txt, mp3.name if has_mp3 else None, mp4.name if has_mp4 else None,
        cover.name if cover else None, cover.name if (cover and not has_mp4) else None))
    if result.video_used:
        write_text_atomic(folder / "youtube.url",
                          f"[InternetShortcut]\nURL=https://www.youtube.com/watch?v={result.video_used}\n")
    problems = check_song_folder_cached(folder, args, force=True)
    errors = errors_only(problems)
    result.notes = list(dict.fromkeys(result.notes + [str(p) for p in errors]))
    result.warnings = list(dict.fromkeys(result.warnings + [str(p) for p in problems if p.severity != "error"]))
    if errors and not result.error_code:
        result.error_code = "check_failed"
    result.ok = not errors and not result.error_code
    save_meta(result)


def media_stage(result: SongResult, args, force: bool = False, fallback_search: bool = True,
                candidate_ids: list[str] | None = None, force_chosen: bool = False) -> None:
    """Get a verified MP3 (+ MP4) for the song.

    Candidates, in order: forced/USDB-linked videos (they match the lyric
    timing), then YouTube search results. A candidate only replaces the files
    in the song folder after it passed the checks.
    """
    folder, base = result.folder, result.base
    mp3, mp4 = folder / f"{base}.mp3", folder / f"{base}.mp4"
    want_video = not args.no_video
    lyr_end = lyrics_end_seconds(result.txt)
    log.info("=== downloading %s", base)
    check_cancel()

    a_err = audio_problem(mp3, lyr_end)
    v_err = video_problem(mp4, media_seconds(mp3)) if want_video else None
    if not force and not a_err and not v_err:
        if getattr(args, "normalize", False) and not load_meta(folder).get("normalized"):
            emit("song_state", state="checking", detail="Evening out the volume")
            result.normalized = normalize_loudness(mp3)
        log.info("  already downloaded and verified")
        finalize(result, args)
        return
    if shutil.disk_usage(folder).free < MIN_FREE_BYTES:
        set_error(result, "disk_full", "stopped: less than 2 GB of disk space left")
        finalize(result, args)
        return

    sources = list(result.video_ids if candidate_ids is None else candidate_ids)
    is_chosen = force_chosen or result.video_chosen
    chosen_ids = set(sources) if is_chosen else set()
    bad = set(result.bad_videos) - chosen_ids
    queue = [v for v in dict.fromkeys(sources) if v not in bad]
    searched, tried, outdated, last_why = False, 0, 0, ""
    chosen: tuple[str, bool] | None = None
    audio_only: tuple[str, Path, bool] | None = None
    try:
        while tried < MAX_VIDEO_CANDIDATES:
            check_cancel()
            if not queue and not searched and fallback_search:
                searched = True
                found = youtube_search(result.search_query, args, lyr_end)
                queue = [v for v in found if v not in bad and v not in sources]
                queue = queue[:MAX_VIDEO_CANDIDATES - tried]
                if queue:
                    log.info("  trying YouTube search results: %s", ", ".join(queue))
            if not queue:
                break
            vid = queue.pop(0)
            tried += 1
            emit("song_state", state="downloading", detail=f"Audio from video {vid} (try {tried})", kind="mp3")
            a_path, why = download_candidate(vid, folder, "mp3", args)
            if why is None and (problem := audio_problem(a_path, lyr_end)):
                why = problem[1]
            if why:
                log.warning("  video %s rejected: %s", vid, why)
                last_why = why
                outdated += any(e in why.lower() for e in OUTDATED_ERRORS)
                bad.add(vid)
                a_path.unlink(missing_ok=True)
                continue
            if want_video:
                check_cancel()
                emit("song_state", state="downloading", detail=f"Video from {vid} (try {tried})", kind="mp4")
                v_path, vwhy = download_candidate(vid, folder, "mp4", args)
                if vwhy is None:
                    vwhy = video_problem(v_path, media_seconds(a_path))
                if vwhy:
                    log.warning("  video %s: MP4 rejected (%s)", vid, vwhy)
                    last_why = vwhy
                    outdated += any(e in vwhy.lower() for e in OUTDATED_ERRORS)
                    bad.add(vid)
                    v_path.unlink(missing_ok=True)
                    if audio_only is None:
                        audio_only = (vid, a_path, searched)
                    else:
                        a_path.unlink(missing_ok=True)
                    continue
            if getattr(args, "normalize", False):
                emit("song_state", state="checking", detail="Evening out the volume")
                result.normalized = normalize_loudness(a_path)
            else:
                result.normalized = False
            # Replace MP3 first (on Windows, an open player typically locks the MP3).
            os.replace(a_path, mp3)
            if want_video:
                os.replace(v_path, mp4)
            chosen = (vid, searched)
            log.info("    saved %s%s from video %s", mp3.name, " + MP4" if want_video else "", vid)
            break

        if not chosen and audio_only and a_err:
            vid, path, from_search = audio_only
            os.replace(path, mp3)
            chosen = (vid, from_search)
            result.normalized = False
            if mp4.exists() and video_problem(mp4, media_seconds(mp3)):
                mp4.unlink()  # an old MP4 that doesn't match the new MP3
            result.warnings.append("no working video found, MP3 only")
            log.warning("  no working video found; kept the MP3 from %s", vid)
    finally:
        for leftover in folder.glob(".try-*"):
            leftover.unlink(missing_ok=True)

    result.bad_videos = sorted(bad)
    if chosen:
        result.video_used, from_search = chosen
        if force_chosen:
            result.video_chosen = True
        result.video_from_search = from_search and not result.video_chosen
        if result.video_from_search:
            result.warnings.append("video from YouTube search: check the timing (#GAP)")
    elif tried == 0:
        set_error(result, "no_video", "no YouTube video found")
    elif is_chosen and not fallback_search:
        set_error(result, "chosen_rejected", f"the chosen video was rejected: {last_why}")
    elif outdated and outdated >= tried:
        set_error(result, "ytdlp_outdated", f"all {tried} videos failed to download (yt-dlp out of date?)")
    else:
        set_error(result, "all_rejected", f"all {tried} videos tried were rejected")
    finalize(result, args)


def usdb_stage(driver: WebDriver, req: SongRequest, out_root: Path, args,
               target_folder: Path | None = None,
               seen_folders: set[Path] | None = None) -> SongResult:
    """Find the song on USDB, save verified lyrics, collect its YouTube videos."""
    result = SongResult(req)
    log.info("=== %s", req.raw)
    check_cancel()
    emit("song_state", state="lyrics", detail="Finding the song on USDB")

    ids = [req.usdb_id] if req.usdb_id else [h.song_id for h in usdb_find_song(driver, req)]
    if not ids:
        set_error(result, "not_found", "not found on USDB")
        log.error("  not found on USDB")
        try:
            result.suggestions = [(h.song_id, h.label) for h in usdb_suggestions(driver, req)]
        except UsdbSessionExpired:
            raise
        except (WebDriverException, RuntimeError):
            log.debug("suggestions failed", exc_info=True)
        if result.suggestions:
            log.info("  did you mean: %s", "; ".join(f"{label} (usdb:{sid})" for sid, label in result.suggestions))
        return result

    txt = None
    emit("song_state", state="lyrics", detail="Getting the lyrics")
    for song_id in ids[:3]:
        candidate, fixes = prepare_lyrics(usdb_get_txt(driver, song_id), args.keep_tilde)
        problems = lyrics_problems(candidate, args.keep_tilde)
        if not problems:
            txt, result.usdb_id = candidate, song_id
            for fix in fixes:
                log.info("  lyrics: %s", fix)
            break
        log.warning("  USDB #%d lyrics look broken (%s); trying the next match", song_id, "; ".join(problems))
    if txt is None:
        set_error(result, "lyrics_broken", "lyrics on USDB are broken")
        return result

    artist = header_value(txt, "ARTIST") or req.artist or "Unknown"
    title = header_value(txt, "TITLE") or req.title or f"usdb {result.usdb_id}"
    if target_folder is not None:
        result.folder = target_folder
        existing_txt = main_txt(target_folder)
        result.base = existing_txt.stem if existing_txt else target_folder.name
    else:
        result.base = safe_name(f"{artist} - {title}")
        result.folder = out_root / result.base
    if seen_folders is not None and result.folder in seen_folders:
        # Don't touch a folder an earlier song in this run is already downloading into.
        return result
    result.folder.mkdir(parents=True, exist_ok=True)
    meta = load_meta(result.folder)
    if meta.get("gap_ms") is not None:  # keep the user's timing fix when lyrics are refreshed
        txt = set_header(txt, "GAP", str(round(meta["gap_ms"])))
        log.info("  kept your timing change (#GAP %s)", round(meta["gap_ms"]))
    result.txt = txt
    result.bad_videos = meta.get("bad_videos", [])
    result.video_chosen = bool(meta.get("video_chosen_by_user"))

    forced = youtube_id_from_url(req.youtube_url) if req.youtube_url else None
    if forced:
        result.video_ids = [forced]
        result.video_chosen = True
        result.bad_videos = [v for v in result.bad_videos if v != forced]
    else:
        result.video_ids = usdb_youtube_ids(driver, result.usdb_id, txt)
        if result.video_chosen and meta.get("video_used"):
            result.video_ids = [meta["video_used"], *[v for v in result.video_ids if v != meta["video_used"]]]
        if result.video_ids:
            log.info("  YouTube videos linked on USDB: %s", ", ".join(result.video_ids))
    result.search_query = f"{artist} {title}"
    ensure_cover(result, args, driver_getter=lambda: driver, usdb_only=True)

    # Save the lyrics now, keeping links to any files that are already there.
    mp3, mp4 = result.folder / f"{result.base}.mp3", result.folder / f"{result.base}.mp4"
    cover = find_cover(result.folder, result.base, txt)
    write_text_atomic(result.folder / f"{result.base}.txt", rewrite_media_headers(
        txt, mp3.name if mp3.exists() else None, mp4.name if mp4.exists() else None,
        cover.name if cover else None))
    if not meta.get("added"):
        update_meta(result.folder, {"added": datetime.now().isoformat(timespec="seconds"),
                                    "usdb_id": result.usdb_id})
    emit("song_state", state="waiting", detail=f"Lyrics saved (USDB #{result.usdb_id}); waiting for audio/video")
    return result


class Browser:
    """Selenium + the chosen browser, restarted automatically if it crashes.

    `name` gives this instance its own profile copy, so two can run at once
    (e.g. a download and the app's USDB search window).
    """

    def __init__(self, args, name: str = "", prompt: Callable[[str, bool, str], tuple | None] | None = None):
        self.args = args
        self.name = name
        self.prompt = prompt
        self.driver: WebDriver | None = None

    def profile_dir(self) -> Path:
        base = self.args.browser_setup.selenium_dir
        return base.with_name(f"{base.name}-{self.name}") if self.name else base

    def get(self) -> WebDriver:
        if self.driver is not None:
            try:
                _ = self.driver.title  # still alive?
                return self.driver
            except Exception:
                log.warning("Browser stopped responding; restarting it")
                self.quit()
        setup = self.args.browser_setup
        try:
            prepare_profile(setup, self.profile_dir())
            self.driver = start_browser(setup, self.args.headless, self.profile_dir())
        except (BrowserStartError, OSError) as exc:
            hint = "" if isinstance(exc, BrowserStartError) else (
                f" Could not copy {setup.kind.label}'s cookies (close {setup.kind.label} and try again, "
                "or switch browser in Settings).")
            raise SystemExit(f"{exc}{hint}") from exc  # nothing can work without the browser
        usdb_ensure_login(self.driver, self.args.headless, setup.kind.label, self.prompt)
        return self.driver

    def quit(self) -> None:
        if self.driver is not None:
            try:
                self.driver.quit()
            except Exception:
                log.debug("browser quit failed", exc_info=True)
            self.driver = None


def usdb_stage_safe(browser: Browser, req: SongRequest, out_root: Path, args,
                    target_folder: Path | None = None,
                    seen_folders: set[Path] | None = None) -> SongResult:
    """usdb_stage with re-login and browser-restart retries."""
    last_error = ""
    for attempt in range(1, 4):
        check_cancel()
        try:
            return usdb_stage(browser.get(), req, out_root, args,
                              target_folder=target_folder, seen_folders=seen_folders)
        except UsdbSessionExpired:
            log.warning("  USDB logged us out; logging in again")
            usdb_ensure_login(browser.get(), args.headless, args.browser_setup.kind.label, browser.prompt)
        except (WebDriverException, RuntimeError, OSError) as exc:
            last_error = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            log.warning("  attempt %d failed: %s", attempt, last_error)
            log.debug("details", exc_info=True)
            browser.quit()
            CANCEL.wait(3 * attempt)
            check_cancel()
        except Exception as exc:  # a bug or something unexpected: report it, keep going
            log.exception("  unexpected error while looking up %s", req.raw)
            result = SongResult(req)
            set_error(result, "error", f"unexpected error: {exc}")
            return result
    result = SongResult(req)
    set_error(result, "usdb_error", f"USDB error: {last_error or 'session kept expiring'}")
    result.usdb_error = True
    return result


# --------------------------------------------------------------------------- #
# Library check / repair / timing
# --------------------------------------------------------------------------- #
def song_folders(out_root: Path) -> list[Path]:
    if not out_root.is_dir():
        return []
    return sorted(p for p in out_root.iterdir() if p.is_dir() and not p.name.startswith("."))


def check_library(args) -> int:
    folders = song_folders(args.output)
    bad, warned = 0, {}
    for folder in folders:
        problems = check_song_folder_cached(folder, args, force=getattr(args, "full", False))
        errors = errors_only(problems)
        if errors:
            bad += 1
            print(f"[FAIL] {folder.name}\n         " + "\n         ".join(map(str, errors)))
        for p in problems:
            if p.severity != "error":
                warned[p.text] = warned.get(p.text, 0) + 1
    print(f"\n{len(folders) - bad} of {len(folders)} songs OK." + (" Run with --repair to fix." if bad else ""))
    for text, n in warned.items():
        print(f"  note: {n} song{'s' * (n != 1)}: {text}" + ("  (--repair adds them)" if "cover" in text else ""))
    return 1 if bad else 0


def find_usdb_id(browser: Browser, txt: str) -> int | None:
    """Look up the USDB id of an older song folder (exact artist + title only)."""
    artist, title = header_value(txt, "ARTIST"), header_value(txt, "TITLE")
    if not title:
        return None
    req = SongRequest(raw=f"{artist} - {title}", artist=artist, title=title)
    for hit in usdb_find_song(browser.get(), req):
        if normalize(f"{hit.artist} {hit.title}") == normalize(f"{artist} {title}"):
            return hit.song_id
    return None


def repair_folder(folder: Path, browser: Browser, args) -> SongResult:
    problems = check_song_folder(folder, args)
    meta = load_meta(folder)
    txt_path = main_txt(folder)
    artist, _, title = folder.name.partition(" - ")
    req = SongRequest(raw=meta.get("request") or folder.name, artist=artist, title=title,
                      usdb_id=meta.get("usdb_id"))
    log.info("=== repairing %s: %s", folder.name, "; ".join(map(str, problems)) or "volume levelling")
    check_cancel()

    if not txt_path or any(p.kind == "lyrics-usdb" for p in problems):
        # The lyrics themselves are bad: fetch them again from USDB into this folder.
        result = usdb_stage_safe(browser, req, args.output, args, target_folder=folder)
        if result.folder:
            media_stage(result, args)
        return result

    txt, fixes = prepare_lyrics(txt_path.read_text(encoding="utf-8", errors="replace"), args.keep_tilde)
    for fix in fixes:
        log.info("  lyrics: %s", fix)
    result = SongResult(req, folder=folder, base=txt_path.stem, txt=txt, usdb_id=meta.get("usdb_id"),
                        search_query=f"{header_value(txt, 'ARTIST')} {header_value(txt, 'TITLE')}".strip())
    previous = meta.get("video_used")
    if not previous and (folder / "youtube.url").exists():
        previous = youtube_id_from_url((folder / "youtube.url").read_text(encoding="utf-8"))
    audio_wrong = any(p.kind == "audio-wrong" for p in problems)
    bad = set(meta.get("bad_videos", []))
    if previous and audio_wrong:
        bad.add(previous)  # that video is the wrong version
    result.bad_videos = sorted(bad)
    result.video_ids = [v for v in [previous, *meta.get("usdb_videos", [])] if v]
    result.video_used = previous
    result.video_from_search = bool(meta.get("video_from_search"))
    result.video_chosen = False if audio_wrong else bool(meta.get("video_chosen_by_user"))
    if any(p.kind == "lyrics-extra" for p in problems):
        result.warnings.append("several .txt files in the folder: delete the extra ones by hand")

    if any(p.kind == "cover" for p in problems):
        if not result.usdb_id:
            try:
                result.usdb_id = find_usdb_id(browser, txt)
            except (WebDriverException, RuntimeError):
                log.debug("usdb id lookup failed", exc_info=True)
        try:
            ensure_cover(result, args, driver_getter=browser.get if result.usdb_id else None)
        except (WebDriverException, RuntimeError, SystemExit):
            log.debug("USDB cover fetch failed during repair; trying fallback covers", exc_info=True)
            ensure_cover(result, args)
    if any(p.kind in ("audio", "audio-wrong", "video") for p in problems):
        media_stage(result, args)
    else:
        if getattr(args, "normalize", False) and not meta.get("normalized"):
            mp3 = folder / f"{result.base}.mp3"
            result.normalized = normalize_loudness(mp3)
        finalize(result, args)
    return result


def _folder_result(folder: Path) -> SongResult:
    """A SongResult for an existing song folder (used by the per-song actions)."""
    meta = load_meta(folder)
    txt_path = main_txt(folder)
    if not txt_path:
        raise RuntimeError(f"{folder.name} has no lyrics file")
    txt = txt_path.read_text(encoding="utf-8", errors="replace")
    artist, title = header_value(txt, "ARTIST"), header_value(txt, "TITLE")
    req = SongRequest(raw=meta.get("request") or folder.name, artist=artist, title=title,
                      usdb_id=meta.get("usdb_id"))
    result = SongResult(req, folder=folder, base=txt_path.stem, txt=txt, usdb_id=meta.get("usdb_id"),
                        search_query=f"{artist} {title}".strip(), video_used=meta.get("video_used"),
                        bad_videos=list(meta.get("bad_videos", [])), video_ids=list(meta.get("usdb_videos", [])))
    result.video_from_search = bool(meta.get("video_from_search"))
    result.video_chosen = bool(meta.get("video_chosen_by_user"))
    return result


def replace_video(folder: Path, vid: str, args) -> SongResult:
    """Use this YouTube video for the song (files only change if the new ones pass the checks)."""
    result = _folder_result(folder)
    result.request.raw = folder.name
    result.bad_videos = [v for v in result.bad_videos if v != vid]
    set_current_song(folder.name)
    try:
        media_stage(result, args, force=True, fallback_search=False, candidate_ids=[vid], force_chosen=True)
    finally:
        set_current_song(None)
    return result


def refetch_lyrics(folder: Path, args, browser: "Browser") -> SongResult:
    """Download the song's lyrics from USDB again (keeps audio, video and your timing change)."""
    old = _folder_result(folder)
    req = old.request
    req.raw = folder.name
    set_current_song(folder.name)
    try:
        result = usdb_stage_safe(browser, req, folder.parent, args, target_folder=folder)
        if result.folder:
            result.video_used, result.video_chosen = old.video_used, old.video_chosen
            result.video_from_search = old.video_from_search
            finalize(result, args)
        return result
    finally:
        set_current_song(None)


def save_gap(folder: Path, new_gap_ms: float) -> None:
    """Change when the lyrics start (#GAP, in ms); the original is kept for reset_gap()."""
    txt_path = main_txt(folder)
    if not txt_path:
        raise FileNotFoundError(f"{folder.name} has no lyrics file")
    txt = txt_path.read_text(encoding="utf-8", errors="replace")
    meta = load_meta(folder)
    changes = {"gap_ms": round(new_gap_ms)}
    if meta.get("original_gap") is None:
        changes["original_gap"] = gap_ms(txt)
    write_text_atomic(txt_path, set_header(txt, "GAP", str(round(new_gap_ms))))
    update_meta(folder, changes)


def reset_gap(folder: Path) -> float | None:
    meta = load_meta(folder)
    original = meta.get("original_gap")
    if original is None:
        return None
    txt_path = main_txt(folder)
    if not txt_path:
        raise FileNotFoundError(f"{folder.name} has no lyrics file")
    write_text_atomic(txt_path, set_header(txt_path.read_text(encoding="utf-8", errors="replace"),
                                           "GAP", str(round(original))))
    update_meta(folder, {"gap_ms": None, "original_gap": None})
    return original


# --------------------------------------------------------------------------- #
# Diagnostics (--doctor)
# --------------------------------------------------------------------------- #
@dataclass
class Check:
    name: str
    status: str        # ok | warn | fail | info
    detail: str = ""
    hint: str = ""


def _version_of(package: str) -> str | None:
    try:
        from importlib.metadata import version
        return version(package)
    except Exception:
        return None


def _reachable(url: str) -> str | None:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10):
            return None
    except urllib.error.HTTPError:
        return None  # the site answered
    except (OSError, ValueError) as exc:
        return str(getattr(exc, "reason", exc))


def run_diagnostics(args, test_login: bool = False) -> list[Check]:
    """Check everything the app depends on. Each failed check says what to do."""
    import platform
    checks: list[Check] = []
    add = checks.append
    py = sys.version_info
    add(Check("Python", "ok" if py >= (3, 10) else "fail", platform.python_version(),
              "" if py >= (3, 10) else "Install Python 3.10 or newer."))
    for pkg, needed in (("selenium", True), ("yt-dlp", True), ("PySide6", False),
                        ("secretstorage", sys.platform.startswith("linux"))):
        v = _version_of(pkg)
        if v:
            add(Check(pkg, "ok", v))
        elif needed:
            add(Check(pkg, "fail", "not installed", "Run: pip install -r requirements.txt"))
        elif pkg == "PySide6":
            add(Check(pkg, "info", "not installed (only needed for the desktop app)"))
    yv = _version_of("yt-dlp") or ""
    if m := re.match(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", yv):
        try:
            age = (datetime.now() - datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))).days
            if age > 90:
                add(Check("yt-dlp age", "warn", f"{age} days old",
                          'YouTube changes often. Update: pip install -U "yt-dlp[default]"'))
        except ValueError:
            pass
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        if not path:
            add(Check(tool, "fail", "not found", FFMPEG_HELP))
            continue
        try:
            run = subprocess.run([path, "-version"], capture_output=True, text=True, timeout=15)
            if run.returncode != 0:
                err_line = ((run.stderr or run.stdout).strip().splitlines() or [f"exit code {run.returncode}"])[0]
                add(Check(tool, "fail", f"failed to run ({err_line[:80]})", FFMPEG_HELP))
            else:
                add(Check(tool, "ok", (run.stdout.splitlines() or ["?"])[0][:70]))
        except (OSError, subprocess.TimeoutExpired):
            add(Check(tool, "warn", f"found at {path} but it didn't run"))
    runtimes = [n for n in ("deno", "node", "bun") if shutil.which(n)]
    add(Check("JavaScript runtime", "ok" if runtimes else "warn", ", ".join(runtimes) or "none found",
              "" if runtimes else "Install Deno (deno.com) or Node.js so YouTube downloads work reliably."))

    selected = getattr(args, "browser", "auto")
    logged_in = []
    for name, kind in BROWSERS.items():
        use_custom = name == selected
        ns = argparse.Namespace(
            browser_binary=getattr(args, "browser_binary", None) if use_custom else None,
            browser_data=getattr(args, "browser_data", None) if use_custom else None,
            browser_profile=getattr(args, "browser_profile", None) if (use_custom or selected == "auto") else None)
        setup = resolve_browser(name, ns)
        if not setup:
            continue
        ok = has_usdb_cookie(setup)
        if ok:
            logged_in.append(kind.label)
        add(Check(f"Browser: {kind.label}", "ok" if ok else "info",
                  "logged in to USDB" if ok else "installed, not logged in to USDB"))
    add(Check("USDB login", "ok" if logged_in else "warn", ", ".join(logged_in) or "no browser is logged in",
              "" if logged_in else "Log in on usdb.animux.de in your browser (or the app will ask you)."))

    for name, url in (("usdb.animux.de", "https://usdb.animux.de/"), ("youtube.com", "https://www.youtube.com/")):
        err = _reachable(url)
        add(Check(f"Internet: {name}", "ok" if not err else "fail", "reachable" if not err else err,
                  "" if not err else "Check your internet connection, VPN or firewall."))

    probe_args = argparse.Namespace(yt_cookies=False, browser_setup=None)
    try:
        with yt_dlp.YoutubeDL(ytdlp_base_options(probe_args) | {"skip_download": True}) as ydl:
            info = ydl.extract_info("https://www.youtube.com/watch?v=jNQXAC9IVRw", download=False)
        formats = len(info.get("formats") or [])
        add(Check("YouTube via yt-dlp", "ok" if formats else "warn", f"{formats} formats available",
                  "" if formats else 'Update yt-dlp: pip install -U "yt-dlp[default]"'))
    except Exception as exc:  # noqa: BLE001 - any failure here is diagnostic information
        msg = (str(exc).splitlines() or [type(exc).__name__])[0].removeprefix("ERROR: ")
        low = msg.lower()
        if any(e in low for e in LOGIN_ERRORS):
            add(Check("YouTube via yt-dlp", "warn", "YouTube asks to sign in",
                      "Normal now and then; the app then uses your browser's YouTube login automatically."))
        else:
            add(Check("YouTube via yt-dlp", "fail", msg[:160],
                      'Update yt-dlp: pip install -U "yt-dlp[default]"; check your internet connection.'))

    out = Path(getattr(args, "output", None) or default_library_dir())
    try:
        out.mkdir(parents=True, exist_ok=True)
        probe_file = out / ".write-test"
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink()
        free = shutil.disk_usage(out).free / 1e9
        add(Check("Library folder", "ok" if free >= 5 else ("warn" if free >= 2 else "fail"),
                  f"{out} ({free:.1f} GB free)", "" if free >= 5 else "Free some disk space (each song is ~40 MB)."))
    except OSError as exc:
        add(Check("Library folder", "fail", f"{out}: {exc}", "Choose a folder you can write to (-o / Settings)."))
    try:
        cache_root().mkdir(parents=True, exist_ok=True)
        add(Check("Cache folder", "ok", str(cache_root())))
    except OSError as exc:
        add(Check("Cache folder", "fail", str(exc)))
    if LOG_FILE:
        add(Check("Log file", "info", str(LOG_FILE)))
    if test_login:
        checks.append(test_usdb_login(args))
    return checks


def test_usdb_login(args) -> Check:
    """Really open USDB in the browser (hidden) and see whether we're logged in."""
    try:
        setup = choose_browser(args)
        doctor_dir = setup.selenium_dir.with_name(f"{setup.selenium_dir.name}-doctor")
        prepare_profile(setup, doctor_dir)
        driver = start_browser(setup, headless=True, profile_dir=doctor_dir)
    except (BrowserStartError, OSError, SystemExit) as exc:
        return Check("USDB login test", "fail", str(exc)[:200], "Try another browser.")
    try:
        ok = usdb_logged_in(driver)
        return Check("USDB login test", "ok" if ok else "warn",
                     f"{setup.kind.label}: {'logged in' if ok else 'not logged in'}",
                     "" if ok else f"Open usdb.animux.de in {setup.kind.label} and log in.")
    except WebDriverException as exc:
        return Check("USDB login test", "fail", (str(exc).splitlines() or ["?"])[0][:200])
    finally:
        try:
            driver.quit()
        except Exception:
            pass


def format_diagnostics(checks: list[Check]) -> str:
    import platform
    marks = {"ok": "✓", "warn": "!", "fail": "✗", "info": "·"}
    lines = [f"Karaoke Studio {__version__} · {platform.platform()} · Python {platform.python_version()}", ""]
    for c in checks:
        lines.append(f" {marks.get(c.status, '?')} {c.name:<28} {c.detail}")
        if c.hint and c.status in ("warn", "fail"):
            lines.append(f"   {'':<28} → {c.hint}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def song_done(r: SongResult) -> None:
    state = "fail" if not r.ok else ("warn" if r.warnings else "ok")
    hint, action = ERROR_HELP.get(r.error_code or "", ("", None)) if not r.ok else ("", None)
    emit("song_done", song=r.request.raw, state=state,
         notes=list(dict.fromkeys(r.notes if not r.ok else r.warnings)),
         folder=str(r.folder or (r.duplicate_of.folder if r.duplicate_of else "") or ""),
         code=r.error_code, hint=hint, action=action, suggestions=r.suggestions)


def report(results: list[SongResult], args, update_failed: bool = True) -> int:
    for r in results:
        song_done(r)
    print("\nSummary")
    failed = []
    for r in results:
        mark = "OK  " if r.ok and not r.warnings else ("WARN" if r.ok else "FAIL")
        details = list(dict.fromkeys(r.notes if not r.ok else r.warnings))
        print(f"  [{mark}] {r.request.raw}" + (f"  ({'; '.join(details)})" if details else ""))
        if not r.ok:
            failed.append(r)
            hint = ERROR_HELP.get(r.error_code or "check_failed", ("",))[0]
            if hint:
                print(f"         → {hint}")
            for sid, label in r.suggestions:
                print(f"           did you mean: {label} | usdb:{sid}")
    ok = sum(r.ok for r in results)
    print(f"\n{ok} of {len(results)} songs OK.")

    report_dir = Path(getattr(args, "report_dir", None) or ".")
    try:
        report_dir.mkdir(parents=True, exist_ok=True)
        with (report_dir / "report.log").open("a", encoding="utf-8") as fh:
            fh.write(f"\n# {datetime.now():%Y-%m-%d %H:%M} - {ok}/{len(results)} OK\n")
            for r in results:
                fh.write(f"{'OK' if r.ok else 'FAIL'}\t{r.request.raw}\t{'; '.join(r.notes + r.warnings)}\n")
        if update_failed:
            fail_path = report_dir / "failed_songs.txt"
            if failed:
                body = []
                for r in failed:
                    body.append(r.request.raw)
                    body += [f"# try: {label} | usdb:{sid}" for sid, label in r.suggestions]
                write_text_atomic(
                    fail_path,
                    "# Songs that still failed. Fix the name, or add '| <youtube link>' / '| usdb:<id>',\n"
                    "# then run:  python karaoke_downloader.py failed_songs.txt\n" + "\n".join(body) + "\n")
                print(f"Still failing: {len(failed)} (listed in {fail_path.resolve()})")
            elif fail_path.exists():
                fail_path.unlink()
    except OSError as exc:
        log.warning("Could not write the report files in %s: %s", report_dir, exc)
    with _STATE_LOCK:
        outdated_count = STATS["outdated"]
    if outdated_count >= 3:
        print("\nYouTube errors suggest yt-dlp is out of date. Update it with:\n"
              '  pip install -U "yt-dlp[default]"')
        emit("hint", text='YouTube errors suggest yt-dlp is out of date. Update it in Settings → Diagnostics.')
    return 0 if not failed else 1


def _wants_force(r: SongResult, args) -> bool:
    if getattr(args, "force", False):
        return True
    # A newly forced/chosen video should replace the files even if they're fine.
    return bool(r.video_chosen and r.video_ids and r.folder
                and load_meta(r.folder).get("video_used") not in (None, r.video_ids[0]))


def run_songs(args, songs: list[SongRequest] | None = None) -> int:
    problems: list[str] = []
    songs = songs if songs is not None else parse_song_list(args.songs, problems)
    for p in problems:
        log.warning("Song list: %s", p)
    if not songs:
        source = getattr(args, "songs", None)
        sys.exit(f"No songs found in {source}" if source else "No songs to download.")
    with _STATE_LOCK:
        STATS["outdated"] = 0
    jobs = max(1, min(4, int(getattr(args, "jobs", 2) or 1)))
    total = len(songs)
    counts = {"lyrics": 0, "finished": 0}
    browser = Browser(args)
    results: list[SongResult] = []
    pool = ThreadPoolExecutor(max_workers=jobs, thread_name_prefix="download")
    futures = []

    def progress() -> None:
        emit("progress", lyrics_done=counts["lyrics"], finished=counts["finished"], total=total)

    def finished_one(r: SongResult, emit_done: bool = True) -> None:
        with _STATE_LOCK:
            counts["finished"] += 1
        if emit_done:
            song_done(r)
        progress()

    def media_task(r: SongResult) -> None:
        set_current_song(r.request.raw)
        cancelled = False
        try:
            media_stage(r, args, force=_wants_force(r, args))
        except Cancelled:
            cancelled = True
            raise
        except Exception as exc:  # report and keep the other downloads going
            log.exception("  unexpected error while downloading %s", r.request.raw)
            set_error(r, "error", f"unexpected error: {exc}")
        finally:
            if not cancelled:
                finished_one(r)
            set_current_song(None)

    try:
        log.info("Looking up %d songs on USDB; downloads start as soon as a song's lyrics are ready "
                 "(%d at a time)", total, jobs)
        seen: dict[Path, SongResult] = {}
        seen_folders: set[Path] = set()
        for i, req in enumerate(songs, 1):
            check_cancel()
            set_current_song(req.raw)
            emit("overall", step=1, done=i - 1, total=total)
            r = usdb_stage_safe(browser, req, args.output, args, seen_folders=seen_folders)
            with _STATE_LOCK:
                counts["lyrics"] += 1
            if r.folder and r.folder in seen:
                r.duplicate_of = seen[r.folder]
                r.warnings.append(f"same song as '{r.duplicate_of.request.raw}'")
                r.folder = None
                finished_one(r, emit_done=False)  # final status emitted after primary finishes
            elif r.folder:
                seen[r.folder] = r
                seen_folders.add(r.folder)
                futures.append(pool.submit(media_task, r))
            else:
                finished_one(r)
            results.append(r)
        browser.quit()  # downloads don't need it; it restarts by itself if the second try needs USDB
        set_current_song(None)
        log.info("All lyrics looked up; finishing %d downloads", sum(not f.done() for f in futures))
        for f in futures:
            f.result()  # re-raises Stop

        retry = [r for r in results if not r.ok and not r.duplicate_of and (r.folder or r.usdb_error)]
        if retry and not args.no_retry:
            log.info("Second try for %d songs that failed", len(retry))
            for i, r in enumerate(retry, 1):
                check_cancel()
                set_current_song(r.request.raw)
                emit("overall", step=3, done=i - 1, total=len(retry))
                if r.folder is None:
                    new = usdb_stage_safe(browser, r.request, args.output, args)
                    results[results.index(r)] = new
                    r = new
                    if not r.folder:
                        song_done(r)
                        continue
                r.notes, r.warnings, r.error_code = [], [], None
                try:
                    media_stage(r, args, force=_wants_force(r, args))
                except Exception as exc:
                    log.exception("  unexpected error while downloading %s", r.request.raw)
                    set_error(r, "error", f"unexpected error: {exc}")
                song_done(r)
    finally:
        if sys.exc_info()[0] is not None:
            CANCEL.set()  # stop the running downloads too (Ctrl+C / Stop / error)
        pool.shutdown(wait=True, cancel_futures=True)
        browser.quit()
        set_current_song(None)
    for r in results:
        if r.duplicate_of:
            r.ok = r.duplicate_of.ok
            if not r.ok and not r.notes:
                r.notes = list(r.duplicate_of.notes)
                r.error_code = r.duplicate_of.error_code
    return report(results, args)


def repair_library(args, folders: list[Path] | None = None) -> int:
    with _STATE_LOCK:
        STATS["outdated"] = 0
    candidates = folders if folders is not None else song_folders(args.output)
    broken = []
    for f in candidates:
        check_cancel()
        if check_song_folder_cached(f, args, force=True) or (
                getattr(args, "normalize", False) and not load_meta(f).get("normalized")):
            broken.append(f)
    if not broken:
        print("All songs OK, nothing to repair.")
        return 0
    log.info("%d songs need repair", len(broken))
    browser = Browser(args)  # only started if a song needs USDB
    results = []
    try:
        for i, f in enumerate(broken, 1):
            check_cancel()
            set_current_song(f.name)
            emit("overall", step=0, done=i - 1, total=len(broken))
            try:
                r = repair_folder(f, browser, args)
            except Exception as exc:
                log.exception("  unexpected error while repairing %s", f.name)
                r = SongResult(SongRequest(raw=f.name), folder=f)
                set_error(r, "error", f"unexpected error: {exc}")
            r.request.raw = f.name  # report under the folder name
            results.append(r)
    finally:
        browser.quit()
        set_current_song(None)
    return report(results, args, update_failed=(folders is None))


def search_cli(args) -> int:
    """--search: show USDB results with ready-to-use song list lines."""
    query = args.search.strip()
    artist, _, title = query.partition(" - ") if " - " in query else ("", "", query)
    browser = Browser(args)
    try:
        driver = browser.get()
        hits = usdb_search(driver, artist, title)
        if not artist:  # also try it as an artist
            known = {h.song_id for h in hits}
            hits += [h for h in usdb_search(driver, title, "") if h.song_id not in known]
    finally:
        browser.quit()
    if not hits:
        print("No songs found on USDB.")
        return 1
    if artist:
        hits = rank_hits(hits, SongRequest(raw=query, artist=artist, title=title))
    else:
        wanted = normalize(query)
        top_views = max((h.views for h in hits), default=0) or 1
        for h in hits:
            a_norm, t_norm = normalize(h.artist), normalize(h.title)
            exact = 2 * (wanted in (a_norm, t_norm))
            word = int(wanted in a_norm.split() or wanted in t_norm.split()
                       or a_norm.startswith(wanted) or t_norm.startswith(wanted))
            h.score = exact + word + _variant_adjustment(f"{h.title} {h.edition}", query.lower()) \
                + 0.6 * h.views / top_views
        hits = sorted(hits, key=lambda h: -h.score)
    hits = hits[:40]
    print(f"{'id':>6}  {'artist - title':<55} {'language':<10} {'rating':<6} views  edition")
    for h in hits:
        print(f"{h.song_id:>6}  {h.label[:55]:<55} {h.language[:10]:<10} {'★' * h.rating:<6} "
              f"{h.views:>5}  {h.edition[:40]}")
    print("\nTo download one, put this line in your song list:  <artist> - <title> | usdb:<id>")
    return 0


def main() -> int:
    global DEBUG_SNAPSHOTS
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("songs", type=Path, nargs="?", help="text file with one song per line")
    parser.add_argument("--version", action="version", version=f"Karaoke Studio {__version__}")
    parser.add_argument("-o", "--output", type=Path, default=default_library_dir(),
                        help="library folder (default: karaoke_songs next to this program if it exists, "
                             "otherwise ~/Music/Karaoke)")
    parser.add_argument("--check", action="store_true", help="check every song in the library, change nothing")
    parser.add_argument("--full", action="store_true", help="with --check: re-check every file, ignore saved results")
    parser.add_argument("--repair", action="store_true", help="check every song and fix what is broken")
    parser.add_argument("--max-height", type=int, default=720, help="max MP4 resolution (default 720)")
    parser.add_argument("--no-video", action="store_true", help="only download the MP3")
    parser.add_argument("--no-covers", dest="covers", action="store_false", help="don't add cover images")
    parser.add_argument("--normalize", action="store_true",
                        help="even out the volume of the MP3s (with --repair: also of existing songs)")
    parser.add_argument("--keep-tilde", action="store_true",
                        help="keep UltraStar '~' held-note markers in the lyrics")
    parser.add_argument("--force", action="store_true", help="download audio/video again even if they're fine")
    parser.add_argument("--jobs", type=int, default=2, help="downloads at the same time (1-4, default 2)")
    parser.add_argument("--no-retry", action="store_true", help="skip the automatic second try")
    parser.add_argument("--browser", choices=["auto", *BROWSERS], default="auto",
                        help="browser to use for USDB (default: auto = the one you're logged in with)")
    parser.add_argument("--headless", action="store_true", help="run the browser without a window")
    parser.add_argument("--browser-binary", help="path to the browser program")
    parser.add_argument("--browser-data", type=Path, help="the browser's user-data folder")
    parser.add_argument("--browser-profile",
                        help="profile to take cookies from (Chromium-type: 'Default', 'Profile 1', ...; "
                             "Firefox: profile name or folder)")
    parser.add_argument("--yt-cookies", action="store_true",
                        help="give yt-dlp your browser's YouTube cookies (turned on automatically if YouTube asks)")
    parser.add_argument("--search", metavar="TEXT", help="search USDB ('Artist - Title', a title or an artist)")
    parser.add_argument("--import-playlist", metavar="URL", help="print a YouTube playlist as a song list")
    parser.add_argument("--doctor", action="store_true", help="check that everything the app needs works")
    parser.add_argument("--test-login", action="store_true", help="with --doctor: also open USDB to test the login")
    parser.add_argument("--debug", action="store_true",
                        help="save every USDB page to the debug folder (for reporting problems)")
    parser.add_argument("-v", "--verbose", action="store_true", help="show more details on screen")
    args = parser.parse_args()
    if args.browser == "auto" and (args.browser_binary or args.browser_data or args.browser_profile):
        parser.error("--browser-binary/--browser-data/--browser-profile need --browser too")
    if not (args.songs or args.check or args.repair or args.search or args.import_playlist or args.doctor):
        parser.error("give a song list file, or one of --check / --repair / --search / --import-playlist / --doctor")

    setup_logging(args.verbose)
    DEBUG_SNAPSHOTS = args.debug
    args.report_dir = "."
    try:
        if args.doctor:
            checks = run_diagnostics(args, test_login=args.test_login)
            print(format_diagnostics(checks))
            return 1 if any(c.status == "fail" for c in checks) else 0
        if args.import_playlist:
            args.browser_setup = choose_browser(args) if args.yt_cookies else None
            lines = playlist_to_song_lines(args.import_playlist, args)
            print("\n".join(lines) if lines else "No videos found in that playlist.")
            return 0 if lines else 1
        for tool in ("ffmpeg", "ffprobe"):
            if not shutil.which(tool):
                sys.exit(f"{tool} is not installed. {FFMPEG_HELP}")
        args.output.mkdir(parents=True, exist_ok=True)
        if args.check:
            return check_library(args)
        args.browser_setup = choose_browser(args)
        if args.search:
            return search_cli(args)

        # Only one run at a time may write into the library folder.
        lock = acquire_lock(args.output)
        if lock is None:
            sys.exit("Another download is already running in this folder.")
        try:
            return repair_library(args) if args.repair else run_songs(args)
        finally:
            try:
                lock.close()
            except OSError:
                pass
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    except Exception as exc:
        log.exception("Unexpected error")
        where = f"\nThe details are in the log file: {LOG_FILE}" if LOG_FILE else ""
        print(f"\nUnexpected error: {exc}{where}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
