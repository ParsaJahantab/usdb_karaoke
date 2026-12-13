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
import configparser
import difflib
import json
import logging
import os
import re
import shutil
import subprocess
import sqlite3
import sys
import tempfile
import threading
import time
from collections.abc import Callable
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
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


# --------------------------------------------------------------------------- #
# Hooks for a GUI (all optional; the command line works without them)
# --------------------------------------------------------------------------- #
class Cancelled(BaseException):
    """Raised when the user pressed Stop (BaseException so nothing swallows it)."""


CANCEL = threading.Event()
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
    duplicate_of: "SongResult | None" = None


class UsdbSessionExpired(RuntimeError):
    pass


def check_usdb_session(driver: WebDriver) -> None:
    if "not logged in" in driver.page_source.lower():
        raise UsdbSessionExpired("USDB session expired")


def parse_song_list(path: Path) -> list[SongRequest]:
    return parse_song_lines(path.read_text(encoding="utf-8").splitlines())


def parse_song_lines(lines) -> list[SongRequest]:
    songs = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        req = SongRequest(raw=line)
        if "|" in line:
            line, yt = (part.strip() for part in line.split("|", 1))
            req.youtube_url = yt or None
        id_match = re.fullmatch(r"(?:usdb:\s*(\d+))|(?:https?://usdb\.animux\.de/\S*[?&]id=(\d+)\S*)", line)
        if id_match:
            req.usdb_id = int(id_match.group(1) or id_match.group(2))
        elif " - " in line:
            req.artist, req.title = (p.strip() for p in line.split(" - ", 1))
        else:
            req.title = line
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
        if path and Path(path).exists():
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
        except (OSError, sqlite3.Error):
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


def prepare_profile(setup: BrowserSetup) -> None:
    """Give Selenium its own copy of your cookies, so it is logged in too.

    Chromium refuses to be automated on its default user-data folder, and a
    running browser locks its profile, so Selenium never touches the real one.
    """
    target = setup.selenium_dir
    if target.resolve() in (setup.data_dir.resolve(), setup.profile_dir.resolve()) \
            or setup.data_dir.resolve() in target.resolve().parents:
        sys.exit("Refusing to use the real browser profile as the Selenium profile.")
    if target.exists():
        shutil.rmtree(target)

    if setup.kind.family == "firefox":
        target.mkdir(parents=True)
        for name in ("cookies.sqlite", "cookies.sqlite-wal"):
            if (setup.profile_dir / name).exists():
                shutil.copy2(setup.profile_dir / name, target / name)
    else:
        src, dst = setup.profile_dir, target / setup.profile_dir.name
        dst.mkdir(parents=True)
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


def start_browser(setup: BrowserSetup, headless: bool) -> WebDriver:
    snap_driver = SNAP_DRIVERS.get(setup.name) if setup.snap else None
    service_args = {"executable_path": snap_driver} if snap_driver and Path(snap_driver).exists() else {}

    if setup.kind.family == "firefox":
        opts = webdriver.FirefoxOptions()
        opts.binary_location = setup.binary
        opts.add_argument("-profile")
        opts.add_argument(str(setup.selenium_dir))
        if headless:
            opts.add_argument("-headless")
        driver = webdriver.Firefox(options=opts, service=webdriver.FirefoxService(**service_args))
        driver.set_window_size(1400, 1000)
    else:
        opts = webdriver.EdgeOptions() if setup.name == "edge" else webdriver.ChromeOptions()
        opts.binary_location = setup.binary
        opts.add_argument(f"--user-data-dir={setup.selenium_dir}")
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


def post_form(driver: WebDriver, action: str, fields: dict[str, str]) -> None:
    """Submit a POST form from inside the current USDB page (keeps the session)."""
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


# --------------------------------------------------------------------------- #
# USDB
# --------------------------------------------------------------------------- #
@dataclass
class UsdbHit:
    song_id: int
    text: str
    score: float = 0.0


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"\(.*?\)|\[.*?\]", " ", text.lower())
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def usdb_logged_in(driver: WebDriver) -> bool:
    driver.get(f"{USDB_BASE}?link=list")
    return "not logged in" not in driver.page_source.lower()


def usdb_ensure_login(driver: WebDriver, headless: bool, label: str = "your browser") -> None:
    """Use the browser's session; if USDB expired it, log in again."""
    if usdb_logged_in(driver):
        log.info("USDB session OK (logged in via %s cookies)", label)
        return

    user, password = os.environ.get("USDB_USER"), os.environ.get("USDB_PASSWORD")
    if user and password:
        log.info("%s's USDB session expired; logging in as %s", label, user)
        if usdb_login_with(driver, user, password):
            return
        raise SystemExit("USDB login with USDB_USER / USDB_PASSWORD failed.")

    if login_prompt:
        driver.get(f"{USDB_BASE}?link=home")
        error = ""
        while True:
            emit("login_needed", label=label)
            answer = login_prompt(label, headless, error)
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
    WebDriverWait(driver, 30).until(lambda d: d.execute_script("return document.readyState") == "complete")
    return usdb_logged_in(driver)


def usdb_search(driver: WebDriver, artist: str, title: str) -> list[UsdbHit]:
    driver.get(f"{USDB_BASE}?link=home")
    post_form(
        driver,
        "index.php?link=list",
        {"interpret": artist, "title": title, "details": "1",
         "order": "rating", "ud": "desc", "limit": "100"},
    )
    WebDriverWait(driver, 30).until(lambda d: "link=list" in d.current_url
                                    and d.execute_script("return document.readyState") == "complete")
    check_usdb_session(driver)
    hits: dict[int, UsdbHit] = {}
    for row in driver.find_elements(By.CSS_SELECTOR, "tr[class^='list_tr']"):
        outer = row.get_attribute("outerHTML") or ""
        m = (re.search(r'data-songid="(\d+)"', outer)
             or re.search(r"show_detail\((\d+)\)", outer)
             or re.search(r"link=detail&(?:amp;)?id=(\d+)", outer))
        if m and int(m.group(1)) not in hits:
            hits[int(m.group(1))] = UsdbHit(int(m.group(1)), row.text.strip())
    return list(hits.values())


VARIANT_WORDS = ("live", "unplugged", "acoustic", "parody", "literal", "remix", "cover", "duet",
                 "high notes", "karaoke", "instrumental", "medley", "demo", "radio edit", "extended",
                 "short version", "tv size", "voice")


def usdb_views(row_text: str) -> int:
    """USDB search rows end with the view count."""
    m = re.search(r"(\d+)\s*$", row_text)
    return int(m.group(1)) if m else 0


def plain_fragment(text: str) -> str:
    """Longest piece of text without punctuation: "Don't Stop Me Now" -> "t Stop Me Now"."""
    parts = [p.strip() for p in re.split(r"[^\w\s]", text) if p.strip()]
    if not parts:
        return text
    best = max(parts, key=len)
    # drop a dangling single letter left over from an apostrophe ("t Stop Me Now")
    return re.sub(r"^\w\s+", "", best) if len(best.split()) > 1 else best


def usdb_find_song(driver: WebDriver, req: SongRequest) -> list[int]:
    """USDB ids matching the request, best first."""
    wanted = normalize(f"{req.artist} {req.title}")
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
    asked = req.raw.lower()
    top_views = max((usdb_views(h.text) for h in hits), default=0) or 1
    for hit in hits:
        hit.score = difflib.SequenceMatcher(None, wanted, normalize(hit.text)).ratio()
        # Reward rows that contain every word of the artist and the title.
        if all(w in normalize(hit.text).split() for w in wanted.split()):
            hit.score += 1
        # Prefer the normal studio version unless the song list asked for a variant.
        variants = {v for v in VARIANT_WORDS if re.search(rf"\b{v}\b", hit.text, re.I) and v not in asked}
        hit.score -= 0.6 * bool(variants)
        # Popular uploads are usually the better-timed ones.
        hit.score += 0.3 * usdb_views(hit.text) / top_views
    ranked = sorted(hits, key=lambda h: -h.score)  # stable: keeps USDB's rating order on ties
    best = ranked[0]
    log.info("  USDB match #%d: %s", best.song_id, " | ".join(best.text.split("\n")[:3]))
    return [h.song_id for h in ranked]


def usdb_get_txt(driver: WebDriver, song_id: int) -> str:
    driver.get(f"{USDB_BASE}?link=gettxt&id={song_id}")
    post_form(driver, f"index.php?link=gettxt&id={song_id}", {"wd": "1"})
    try:
        area = WebDriverWait(driver, 30).until(EC.presence_of_element_located((By.TAG_NAME, "textarea")))
    except WebDriverException:
        check_usdb_session(driver)
        raise
    txt = area.get_attribute("value") or ""
    if "#TITLE" not in txt.upper():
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
    ids += YT_ID_RE.findall(driver.page_source)
    return list(dict.fromkeys(ids))


# --------------------------------------------------------------------------- #
# YouTube (yt-dlp)
# --------------------------------------------------------------------------- #
def youtube_id_from_url(url: str) -> str | None:
    m = YT_ID_RE.search(url)
    if m:
        return m.group(1)
    q = parse_qs(urlparse(url).query).get("v")
    return q[0] if q else None


class _YtdlpLogger:
    def debug(self, msg): log.debug("yt-dlp: %s", msg)
    info = warning = error = debug


def _ytdlp_progress(d: dict) -> None:
    check_cancel()  # lets Stop interrupt a running download
    if d.get("status") == "downloading":
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        if total:
            emit("download_progress", fraction=min(1.0, d.get("downloaded_bytes", 0) / total))


def ytdlp_base_options(args) -> dict:
    opts: dict = {"logger": _YtdlpLogger(), "progress_hooks": [_ytdlp_progress], "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
                  "retries": 5, "fragment_retries": 5, "overwrites": True}
    # YouTube needs a JavaScript runtime to unlock most formats.
    runtimes = {name: {"path": path} for name in ("deno", "node", "bun")
                if (path := shutil.which(name))}
    if runtimes:
        opts["js_runtimes"] = runtimes
    if args.yt_cookies:
        # Only needed if YouTube asks to "sign in to confirm you're not a bot".
        setup = args.browser_setup
        opts["cookiesfrombrowser"] = (setup.name, str(setup.profile_dir), None, None)
    return opts


def youtube_search(query: str, args, min_seconds: float = 0) -> list[str]:
    """YouTube ids for query, best first.

    Prefers the shortest upload that is still long enough for the whole lyric
    (min_seconds): longer uploads usually add an intro or skit, which would
    put the lyrics out of sync.
    """
    info = None
    for _ in range(2):
        opts = ytdlp_base_options(args) | {"extract_flat": True, "skip_download": True}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"ytsearch10:{query}", download=False)
            break
        except yt_dlp.utils.DownloadError as exc:
            msg = (str(exc).splitlines() or ["error"])[0].removeprefix("ERROR: ")
            if cookies_failed(msg, args):
                continue
            log.warning("  YouTube search failed: %s", msg)
            return []
    if not info:
        return []
    entries = [e for e in info.get("entries") or [] if e.get("id")]
    # Skip shorts and very long uploads (full albums, live streams, ...)
    sane = [e for e in entries if 60 <= (e.get("duration") or 0) <= 900]
    covering = sorted((e for e in sane if e["duration"] >= min_seconds), key=lambda e: e["duration"])
    rest = [e for e in sane if e not in covering]
    return [e["id"] for e in covering + rest] or [e["id"] for e in entries]


def lyrics_end_seconds(txt: str) -> float:
    """When the last sung note ends, in seconds (0 if it can't be worked out)."""
    try:
        bpm = float(header_value(txt, "BPM").replace(",", "."))
        gap = float((header_value(txt, "GAP") or "0").replace(",", "."))
        last = max(int(b) + int(l) for b, l in re.findall(r"^[:*FRG] (-?\d+) (\d+) ", txt, re.M))
        return gap / 1000 + last * 60 / (bpm * 4)
    except ValueError:
        return 0.0


# --------------------------------------------------------------------------- #
# UltraStar txt handling
# --------------------------------------------------------------------------- #
def header_value(txt: str, key: str) -> str:
    m = re.search(rf"^#{key}:(.*)$", txt, re.M | re.I)
    return m.group(1).strip() if m else ""


def safe_name(text: str) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text).strip().rstrip(".")
    return re.sub(r"\s+", " ", text)[:150] or "Unknown"


MOJIBAKE_RE = re.compile(r"Ã[\x80-\xbf]|â€|Â[\xa0-\xbf]")


def clean_txt(txt: str) -> tuple[str, list[str]]:
    """Fix encoding damage in a USDB txt. Returns (text, list of fixes made).

    Note: '~' in the lyrics is NOT damage. In UltraStar it means "keep singing
    the previous syllable on this note"; the game hides it on screen.
    """
    fixes = []
    txt = txt.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if MOJIBAKE_RE.search(txt):
        try:
            repaired = txt.encode("cp1252").decode("utf-8")
            if len(MOJIBAKE_RE.findall(repaired)) < len(MOJIBAKE_RE.findall(txt)):
                txt = repaired
                fixes.append("repaired broken accents (UTF-8 read as Windows-1252)")
        except (UnicodeEncodeError, UnicodeDecodeError):
            fixes.append("WARNING: text looks garbled and could not be repaired")
    if "\x00" in txt:
        txt = txt.replace("\x00", "")
        fixes.append("removed NUL characters")
    lines = [l.rstrip("\n") for l in txt.split("\n")]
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
            new_len = int(start) + int(length) - int(ps)
            out[prev] = f"{pk} {ps} {new_len} {pp} {pt}{stripped}"
            continue
        out.append(f"{kind} {start} {length} {pitch} {stripped}")
        prev = len(out) - 1
    return "\n".join(out), changed


def rewrite_media_headers(txt: str, mp3_name: str | None, mp4_name: str | None) -> str:
    """Point #MP3 / #AUDIO / #VIDEO at our files; leave the notes untouched."""
    lines = txt.split("\n")
    body_start = next((i for i, l in enumerate(lines) if l.strip() and not l.startswith("#")), len(lines))
    header, body = lines[:body_start], lines[body_start:]

    out: list[str] = []
    for line in header:
        key = line[1:].split(":", 1)[0].strip().upper() if line.startswith("#") else ""
        if key in ("MP3", "AUDIO", "VIDEO"):
            continue  # re-added below with our filenames
        out.append(line)

    new = []
    if mp3_name:
        new.append(f"#MP3:{mp3_name}")
        if header_value(txt, "AUDIO") or header_value(txt, "VERSION"):
            new.append(f"#AUDIO:{mp3_name}")  # UltraStar format >= 1.1 uses #AUDIO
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


@dataclass
class Problem:
    kind: str   # lyrics-local | lyrics-usdb | lyrics-extra | headers | audio | audio-wrong | video
    text: str

    def __str__(self) -> str:
        return self.text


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
        data = json.loads(out.stdout or "{}") if out.returncode == 0 else {}
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None
    streams = data.get("streams") or []
    try:
        duration = float((data.get("format") or {}).get("duration") or 0)
    except ValueError:
        duration = 0.0
    return {
        "duration": duration,
        "audio": any(st.get("codec_type") == "audio" for st in streams),
        "video": any(st.get("codec_type") == "video"
                     and not (st.get("disposition") or {}).get("attached_pic") for st in streams),
    }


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
        "bad_videos": sorted(set(meta.get("bad_videos", [])) | set(result.bad_videos)),
        "checked": datetime.now().isoformat(timespec="seconds"),
        "problems": result.notes,
    })
    (result.folder / META_FILE).write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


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


def cookies_failed(msg: str, args) -> bool:
    """If the browser's cookies can't be read, stop using them (instead of failing everything)."""
    if getattr(args, "yt_cookies", False) and any(e in msg.lower() for e in COOKIE_ERRORS):
        log.warning("    couldn't read the browser's YouTube cookies (%s); continuing without them", msg[:120])
        args.yt_cookies = False
        args.cookies_broken = True
        return True
    return False


def ytdlp_run(url: str, extra_opts: dict, args) -> str | None:
    """Run yt-dlp; returns None on success or a short error message."""
    msg = "unknown error"
    for attempt in range(1, 4):
        try:
            with yt_dlp.YoutubeDL(ytdlp_base_options(args) | extra_opts) as ydl:
                ydl.download([url])
            return None
        except yt_dlp.utils.DownloadError as exc:
            msg = (str(exc).splitlines() or ["download error"])[0].removeprefix("ERROR: ")
            low = msg.lower()
            if cookies_failed(msg, args):
                continue
            if any(e in low for e in LOGIN_ERRORS) and not args.yt_cookies \
                    and not getattr(args, "cookies_broken", False):
                log.warning("    YouTube wants a login; retrying with your %s YouTube cookies",
                            args.browser_setup.kind.label)
                args.yt_cookies = True  # keep using them for the rest of the run
                continue
            if any(e in low for e in PERMANENT_ERRORS):
                return msg
            if any(e in low for e in OUTDATED_ERRORS):
                STATS["outdated"] += 1
            if attempt < 3:
                log.info("    temporary error (%s), retrying...", msg[:80])
                time.sleep(5 * attempt)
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


def finalize(result: SongResult, args) -> None:
    """Point the txt at the media we have, run the full check, save notes."""
    emit("song_state", state="checking", detail="Checking lyrics, audio and video")
    folder, base = result.folder, result.base
    mp3, mp4 = folder / f"{base}.mp3", folder / f"{base}.mp4"
    has_mp3 = probe(mp3) is not None
    has_mp4 = not args.no_video and probe(mp4) is not None
    (folder / f"{base}.txt").write_text(
        rewrite_media_headers(result.txt, mp3.name if has_mp3 else None, mp4.name if has_mp4 else None),
        encoding="utf-8")
    if result.video_used:
        (folder / "youtube.url").write_text(
            f"[InternetShortcut]\nURL=https://www.youtube.com/watch?v={result.video_used}\n", encoding="utf-8")
    problems = check_song_folder(folder, args)
    result.notes = list(dict.fromkeys(result.notes + [str(p) for p in problems]))
    result.ok = not problems
    save_meta(result)


def media_stage(result: SongResult, args) -> None:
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
    if not a_err and not v_err:
        log.info("  already downloaded and verified")
        finalize(result, args)
        return
    if shutil.disk_usage(folder).free < MIN_FREE_BYTES:
        result.notes.append("stopped: less than 2 GB of disk space left")
        finalize(result, args)
        return

    bad = set(result.bad_videos)
    queue = [v for v in dict.fromkeys(result.video_ids) if v not in bad]
    searched, tried = False, 0
    chosen: tuple[str, bool] | None = None
    audio_only: tuple[str, Path, bool] | None = None
    try:
        while tried < MAX_VIDEO_CANDIDATES:
            if not queue and not searched:
                searched = True
                found = youtube_search(result.search_query, args, lyr_end)
                queue = [v for v in found if v not in bad and v not in result.video_ids]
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
                bad.add(vid)
                a_path.unlink(missing_ok=True)
                continue
            if want_video:
                emit("song_state", state="downloading", detail=f"Video from {vid} (try {tried})", kind="mp4")
                v_path, vwhy = download_candidate(vid, folder, "mp4", args)
                if vwhy is None:
                    vwhy = video_problem(v_path, media_seconds(a_path))
                if vwhy:
                    log.warning("  video %s: MP4 rejected (%s)", vid, vwhy)
                    v_path.unlink(missing_ok=True)
                    if audio_only is None:
                        audio_only = (vid, a_path, searched)
                    else:
                        a_path.unlink(missing_ok=True)
                    continue
                os.replace(v_path, mp4)
            os.replace(a_path, mp3)
            chosen = (vid, searched)
            log.info("    saved %s%s from video %s", mp3.name, " + MP4" if want_video else "", vid)
            break

        if not chosen and audio_only and a_err:
            vid, path, from_search = audio_only
            os.replace(path, mp3)
            chosen = (vid, from_search)
            if mp4.exists() and video_problem(mp4, media_seconds(mp3)):
                mp4.unlink()  # an old MP4 that doesn't match the new MP3
            result.warnings.append("no working video found, MP3 only")
            log.warning("  no working video found; kept the MP3 from %s", vid)
    finally:
        for leftover in folder.glob(".try-*"):
            leftover.unlink(missing_ok=True)

    result.bad_videos = sorted(bad)
    if chosen:
        result.video_used, result.video_from_search = chosen
        if result.video_from_search:
            result.warnings.append("video from YouTube search: check the timing (#GAP)")
    elif tried == 0:
        result.notes.append("no YouTube video found")
    else:
        result.notes.append(f"all {tried} videos tried were rejected")
    finalize(result, args)


# --------------------------------------------------------------------------- #
# USDB stage
# --------------------------------------------------------------------------- #
def usdb_stage(driver: WebDriver, req: SongRequest, out_root: Path, args) -> SongResult:
    """Find the song on USDB, save verified lyrics, collect its YouTube videos."""
    result = SongResult(req)
    log.info("=== %s", req.raw)
    check_cancel()
    emit("song_state", state="lyrics", detail="Finding the song on USDB")

    ids = [req.usdb_id] if req.usdb_id else usdb_find_song(driver, req)
    if not ids:
        result.notes.append("not found on USDB")
        log.error("  not found on USDB")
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
        result.notes.append("lyrics on USDB are broken")
        return result

    artist = header_value(txt, "ARTIST") or req.artist or "Unknown"
    title = header_value(txt, "TITLE") or req.title or f"usdb {result.usdb_id}"
    result.base = safe_name(f"{artist} - {title}")
    result.folder = out_root / result.base
    result.folder.mkdir(parents=True, exist_ok=True)
    result.txt = txt
    meta = load_meta(result.folder)
    result.bad_videos = meta.get("bad_videos", [])

    forced = youtube_id_from_url(req.youtube_url) if req.youtube_url else None
    if forced:
        result.video_ids = [forced]
        result.bad_videos = [v for v in result.bad_videos if v != forced]
    else:
        result.video_ids = usdb_youtube_ids(driver, result.usdb_id, txt)
        if result.video_ids:
            log.info("  YouTube videos linked on USDB: %s", ", ".join(result.video_ids))
    result.search_query = f"{artist} {title}"

    # Save the lyrics now, keeping links to any media that is already there.
    mp3, mp4 = result.folder / f"{result.base}.mp3", result.folder / f"{result.base}.mp4"
    (result.folder / f"{result.base}.txt").write_text(
        rewrite_media_headers(txt, mp3.name if mp3.exists() else None, mp4.name if mp4.exists() else None),
        encoding="utf-8")
    emit("song_state", state="waiting", detail=f"Lyrics saved (USDB #{result.usdb_id}); waiting for audio/video")
    return result


class Browser:
    """Selenium + the chosen browser, restarted automatically if it crashes."""

    def __init__(self, args):
        self.args = args
        self.driver: WebDriver | None = None

    def get(self) -> WebDriver:
        if self.driver is not None:
            try:
                _ = self.driver.title  # still alive?
                return self.driver
            except WebDriverException:
                log.warning("Browser stopped responding; restarting it")
                self.quit()
        setup = self.args.browser_setup
        prepare_profile(setup)
        self.driver = start_browser(setup, self.args.headless)
        usdb_ensure_login(self.driver, self.args.headless, setup.kind.label)
        return self.driver

    def quit(self) -> None:
        if self.driver is not None:
            try:
                self.driver.quit()
            except WebDriverException:
                pass
            self.driver = None


def usdb_stage_safe(browser: Browser, req: SongRequest, out_root: Path, args) -> SongResult:
    """usdb_stage with re-login and browser-restart retries."""
    last_error = ""
    for attempt in range(1, 4):
        try:
            return usdb_stage(browser.get(), req, out_root, args)
        except UsdbSessionExpired:
            log.warning("  USDB logged us out; logging in again")
            usdb_ensure_login(browser.get(), args.headless, args.browser_setup.kind.label)
        except (WebDriverException, RuntimeError, OSError) as exc:
            last_error = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            log.warning("  attempt %d failed: %s", attempt, last_error)
            browser.quit()
            time.sleep(3 * attempt)
    result = SongResult(req, notes=[f"USDB error: {last_error or 'session kept expiring'}"])
    result.usdb_error = True
    return result


# --------------------------------------------------------------------------- #
# Library check / repair
# --------------------------------------------------------------------------- #
def song_folders(out_root: Path) -> list[Path]:
    return sorted(p for p in out_root.iterdir() if p.is_dir() and not p.name.startswith("."))


def check_library(args) -> int:
    folders = song_folders(args.output)
    bad = 0
    for folder in folders:
        problems = check_song_folder(folder, args)
        if problems:
            bad += 1
            print(f"[FAIL] {folder.name}\n         " + "\n         ".join(map(str, problems)))
    print(f"\n{len(folders) - bad} of {len(folders)} songs OK." + (" Run with --repair to fix." if bad else ""))
    return 1 if bad else 0


def repair_folder(folder: Path, browser: Browser, args) -> SongResult:
    problems = check_song_folder(folder, args)
    meta = load_meta(folder)
    txt_path = main_txt(folder)
    artist, _, title = folder.name.partition(" - ")
    req = SongRequest(raw=meta.get("request") or folder.name, artist=artist, title=title,
                      usdb_id=meta.get("usdb_id"))
    log.info("=== repairing %s: %s", folder.name, "; ".join(map(str, problems)))
    check_cancel()

    if not txt_path or any(p.kind == "lyrics-usdb" for p in problems):
        # The lyrics themselves are bad: fetch them again from USDB.
        result = usdb_stage_safe(browser, req, args.output, args)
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
    bad = set(meta.get("bad_videos", []))
    if previous and any(p.kind == "audio-wrong" for p in problems):
        bad.add(previous)  # that video is the wrong version
    result.bad_videos = sorted(bad)
    result.video_ids = [v for v in [previous, *meta.get("usdb_videos", [])] if v]
    result.video_from_search = bool(meta.get("video_from_search"))
    media_stage(result, args)
    if any(p.kind == "lyrics-extra" for p in problems):
        result.warnings.append("several .txt files in the folder: delete the extra ones by hand")
    return result


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def song_done(r: SongResult) -> None:
    state = "fail" if not r.ok else ("warn" if r.warnings else "ok")
    emit("song_done", song=r.request.raw, state=state,
         notes=list(dict.fromkeys(r.notes if not r.ok else r.warnings)),
         folder=str(r.folder or (r.duplicate_of.folder if r.duplicate_of else "") or ""))


def report(results: list[SongResult], args) -> int:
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
    ok = sum(r.ok for r in results)
    print(f"\n{ok} of {len(results)} songs OK.")

    report_dir = Path(getattr(args, "report_dir", None) or ".")
    log_path = report_dir / "report.log"
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(f"\n# {datetime.now():%Y-%m-%d %H:%M} - {ok}/{len(results)} OK\n")
        for r in results:
            state = "OK" if r.ok else "FAIL"
            fh.write(f"{state}\t{r.request.raw}\t{'; '.join(r.notes + r.warnings)}\n")
    fail_path = report_dir / "failed_songs.txt"
    if failed:
        fail_path.write_text(
            "# Songs that still failed. Fix the name, or add '| <youtube link>' / 'usdb:<id>',\n"
            "# then run:  .venv/bin/python karaoke_downloader.py failed_songs.txt\n"
            + "".join(f"{r.request.raw}\n" for r in failed), encoding="utf-8")
        print(f"Still failing: {len(failed)} (listed in {fail_path.resolve()})")
    elif fail_path.exists():
        fail_path.unlink()
    if STATS["outdated"] >= 3:
        print("\nYouTube errors suggest yt-dlp is out of date. Update it with:\n"
              '  .venv/bin/pip install -U "yt-dlp[default]"')
        emit("hint", text='YouTube errors suggest yt-dlp is out of date. Update it with: '
                          '.venv/bin/pip install -U "yt-dlp[default]"')
    return 0 if not failed else 1


def run_songs(args, songs: list[SongRequest] | None = None) -> int:
    songs = songs if songs is not None else parse_song_list(args.songs)
    if not songs:
        sys.exit(f"No songs found in {args.songs}")
    browser = Browser(args)
    results: list[SongResult] = []
    try:
        log.info("Step 1/3: lyrics from USDB for %d songs", len(songs))
        seen: dict[Path, SongResult] = {}
        for i, req in enumerate(songs, 1):
            check_cancel()
            set_current_song(req.raw)
            emit("overall", step=1, done=i - 1, total=len(songs))
            r = usdb_stage_safe(browser, req, args.output, args)
            if not r.folder:
                song_done(r)
            if r.folder and r.folder in seen:
                r.duplicate_of = seen[r.folder]
                r.warnings.append(f"same song as '{r.duplicate_of.request.raw}'")
                r.folder = None
            elif r.folder:
                seen[r.folder] = r
            results.append(r)

        todo = [r for r in results if r.folder]
        log.info("Step 2/3: downloading and checking audio/video for %d songs", len(todo))
        for i, r in enumerate(todo, 1):
            log.info("(%d/%d)", i, len(todo))
            set_current_song(r.request.raw)
            emit("overall", step=2, done=i - 1, total=len(todo))
            media_stage(r, args)
            song_done(r)

        retry = [r for r in results if not r.ok and not r.duplicate_of and (r.folder or r.usdb_error)]
        if retry and not args.no_retry:
            log.info("Step 3/3: second try for %d songs that failed", len(retry))
            for i, r in enumerate(retry, 1):
                check_cancel()
                set_current_song(r.request.raw)
                emit("overall", step=3, done=i - 1, total=len(retry))
                if r.folder is None:
                    new = usdb_stage_safe(browser, r.request, args.output, args)
                    results[results.index(r)] = new
                    r = new
                    if not r.folder:
                        continue
                r.notes, r.warnings = [], []
                media_stage(r, args)
                song_done(r)
    finally:
        browser.quit()
        set_current_song(None)
    for r in results:
        if r.duplicate_of:
            r.ok = r.duplicate_of.ok
    return report(results, args)


def repair_library(args, folders: list[Path] | None = None) -> int:
    candidates = folders if folders is not None else song_folders(args.output)
    broken = [f for f in candidates if check_song_folder(f, args)]
    if not broken:
        print("All songs OK, nothing to repair.")
        return 0
    log.info("%d songs need repair", len(broken))
    browser = Browser(args)  # only started if a song needs USDB
    try:
        results = []
        for i, f in enumerate(broken, 1):
            set_current_song(f.name)
            emit("overall", step=0, done=i - 1, total=len(broken))
            r = repair_folder(f, browser, args)
            r.request.raw = f.name  # report under the folder name
            results.append(r)
    finally:
        browser.quit()
        set_current_song(None)
    return report(results, args)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("songs", type=Path, nargs="?", help="text file with one song per line")
    parser.add_argument("--version", action="version", version=f"Karaoke Studio {__version__}")
    parser.add_argument("-o", "--output", type=Path, default=Path("karaoke_songs"), help="output folder")
    parser.add_argument("--check", action="store_true", help="check every song in the output folder, change nothing")
    parser.add_argument("--repair", action="store_true", help="check every song and fix what is broken")
    parser.add_argument("--max-height", type=int, default=720, help="max MP4 resolution (default 720)")
    parser.add_argument("--no-video", action="store_true", help="only download the MP3")
    parser.add_argument("--keep-tilde", action="store_true",
                        help="keep UltraStar '~' held-note markers in the lyrics")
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
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    if not (args.songs or args.check or args.repair):
        parser.error("give a song list file, or --check / --repair")
    if args.browser == "auto" and (args.browser_binary or args.browser_data or args.browser_profile):
        parser.error("--browser-binary/--browser-data/--browser-profile need --browser too")

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("selenium", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit(f"{tool} is not installed. {FFMPEG_HELP}")

    args.output.mkdir(parents=True, exist_ok=True)
    if args.check:
        return check_library(args)
    args.browser_setup = choose_browser(args)

    # Only one run at a time may write into the output folder.
    lock = acquire_lock(args.output)
    if lock is None:
        sys.exit("Another download is already running in this folder.")
    return repair_library(args) if args.repair else run_songs(args)


if __name__ == "__main__":
    sys.exit(main())
