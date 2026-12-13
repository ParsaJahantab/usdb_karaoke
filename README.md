# 🎤 Karaoke Studio

Build your own karaoke library from a list of song names.

For every song, Karaoke Studio:

1. finds it on **[USDB](https://usdb.animux.de)** (the UltraStar song database) and saves the karaoke
   lyrics file (`.txt`, with lyrics, notes and timing),
2. finds the matching video on **YouTube** and downloads it as **MP3** (audio) and **MP4** (video),
3. puts everything in its own folder and links the `.txt` to the MP3 and MP4,
4. **checks** the result and **fixes** problems automatically (wrong or blocked videos, broken lyrics, …).

The folders work directly with UltraStar-format karaoke games such as
[UltraStar Deluxe](https://usdx.eu/), [Vocaluxe](https://www.vocaluxe.org/) and
[Performous](https://performous.org/).

It comes as a **desktop app** (`karaoke_gui.py`) and as a **command-line tool** (`karaoke_downloader.py`).
Both use the same engine.

---

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Log in to USDB](#log-in-to-usdb)
- [Using the desktop app](#using-the-desktop-app)
- [Using the command line](#using-the-command-line)
- [The song list format](#the-song-list-format)
- [What you get](#what-you-get)
- [Checks and automatic fixes](#checks-and-automatic-fixes)
- [Troubleshooting](#troubleshooting)
- [Project structure](#project-structure)
- [Privacy and fair use](#privacy-and-fair-use)

---

## Features

- **Lyrics from USDB.** It searches by artist and title and prefers the normal studio version over
  live, duet, parody or "high notes" versions, and popular uploads over rarely used ones.
- **Audio and video from YouTube** through [yt-dlp](https://github.com/yt-dlp/yt-dlp). It uses the video
  that USDB links for the song first (that is the one the lyrics are timed to), then YouTube search.
- **One folder per song**, with `#MP3:` / `#VIDEO:` in the `.txt` pointing at the saved files.
- **Verifies every song** (lyrics, MP3, MP4 and the links between them) and **repairs** what's broken.
- **Removes `~` markers** from the lyrics (optional), for karaoke apps that show them on screen.
- **Works with your browser's login.** It uses the USDB login from Brave, Chrome, Chromium, Edge,
  Vivaldi or Firefox, and picks the browser you're logged in with automatically.
- **Desktop app** with a download queue, live progress, a library with thumbnails, search and one-click
  repair.
- **Runs on Linux, Windows and macOS.**

---

## Requirements

| What | Why | Notes |
|---|---|---|
| **Python 3.10 or newer** | runs the app | [python.org](https://www.python.org/downloads/) |
| **ffmpeg** (includes `ffprobe`) | converts audio, merges video, checks files | see [Installation](#installation) |
| **A browser** | to log in to USDB | Brave, Chrome, Chromium, Edge, Vivaldi or Firefox |
| **A free USDB account** | USDB only lets logged-in users download lyrics | [register here](https://usdb.animux.de/index.php?link=lizenz) |
| **Deno or Node.js** (recommended) | YouTube needs a JavaScript runtime to unlock most formats | [deno.com](https://deno.com/) or [nodejs.org](https://nodejs.org/) |

The Python packages are in [`requirements.txt`](requirements.txt): `selenium`, `yt-dlp`, `PySide6`
(for the desktop app) and, on Linux, `secretstorage`. Selenium downloads the right browser driver
(chromedriver/geckodriver) by itself, so you don't need to install one.

---

## Installation

### 1. Get the code

```bash
git clone <repository-url> karaoke-studio
cd karaoke-studio
```

(Or download the ZIP from GitHub and unpack it.)

### 2. Install ffmpeg

| System | Command |
|---|---|
| Ubuntu / Debian | `sudo apt install ffmpeg` |
| Fedora | `sudo dnf install ffmpeg` (from [RPM Fusion](https://rpmfusion.org/)) |
| Arch | `sudo pacman -S ffmpeg` |
| macOS ([Homebrew](https://brew.sh/)) | `brew install ffmpeg` |
| Windows | `winget install ffmpeg` (then open a **new** terminal) |

Check it worked: `ffmpeg -version`.

Recommended: install **Deno** (`curl -fsSL https://deno.land/install.sh | sh`, `brew install deno` or
`winget install DenoLand.Deno`) or **Node.js**, so YouTube downloads work reliably.

### 3. Create a virtual environment and install the Python packages

**Linux / macOS**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

**Windows (PowerShell)**

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> If PowerShell refuses to run `Activate.ps1`, run
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or skip activation and call
> `.venv\Scripts\python.exe` directly.

> **Linux:** if the desktop app fails with *"Could not load the Qt platform plugin xcb"*, install
> `sudo apt install libxcb-cursor0` (Ubuntu/Debian).

---

## Log in to USDB

1. Create a free account on [usdb.animux.de](https://usdb.animux.de/index.php?link=lizenz)
   (the *Register* link: accept the rules, then fill in the form).
2. Open **usdb.animux.de** in your normal browser (Brave, Chrome, Firefox, …) and log in.

That's it. The app borrows that login: it copies the browser's cookies into its own private
browser profile, so your browser can stay open and is never changed.

If the login has expired, or no browser is logged in, the app asks you to log in. In the desktop
app a dialog lets you log in in the browser window it opened, or with your username and password
(used for that session only, never saved). On the command line you can log in in the opened
browser window, or set `USDB_USER` and `USDB_PASSWORD` as environment variables.

---

## Using the desktop app

Start it (with the virtual environment active):

```bash
python karaoke_gui.py
```

Without activating the environment:

```bash
.venv/bin/python karaoke_gui.py          # Linux / macOS
.venv\Scripts\python.exe karaoke_gui.py  # Windows
```

### Download page

1. Type a song as `Artist - Title` and press **Enter**, or use **Paste list** or **Import .txt**.
2. Click **▶ Start**.

Each song shows its progress (Lyrics → Downloading → Checking → Done) and a progress bar.
**■ Stop** halts after the current step: nothing half-finished is kept, and **Start** continues
where it left off. **Show log** opens the detailed log. Your queue is remembered between sessions.

### Library page

Every song in your library, with a thumbnail and a status badge:

| Badge | Meaning |
|---|---|
| ✓ green | lyrics, MP3 and MP4 all OK |
| ! orange | OK, but the video came from a YouTube search: check that the lyrics are in time |
| ✕ red | something is wrong: hover to see what, then click 🔧 to repair |

You can search, filter (*All / Problems / Check timing*), play a song (▶ or double-click), open its
folder, repair it, or delete it. **Check all** re-checks the whole library and **Repair problems**
fixes everything that's broken.

### Settings page

- **Browser for USDB:** *Automatic* or a specific browser. 🟢 means that browser is logged in to USDB.
  You can also choose a browser profile.
- **Library folder:** where the songs go (default: `karaoke_songs` next to the app).
- **Video quality:** audio only, 480p, 720p (default) or 1080p.
- **Switches:** remove `~` markers, automatic second try, hide the browser window, always use your
  browser's YouTube login.
- **Update yt-dlp:** YouTube changes often. If downloads start failing, click this.

Settings are saved automatically.

---

## Using the command line

```bash
python karaoke_downloader.py songs.txt
```

This downloads every song in `songs.txt` into `karaoke_songs/`. Songs that are already complete are
not downloaded again (their lyrics are just refreshed), so you can run the same list again at any time.

### Common commands

```bash
# Download a list into a specific folder
python karaoke_downloader.py songs.txt -o ~/Music/Karaoke

# Check every song in the library (changes nothing)
python karaoke_downloader.py --check

# Fix every song that has a problem
python karaoke_downloader.py --repair

# Audio only, no video
python karaoke_downloader.py songs.txt --no-video

# 1080p video, use Firefox, don't show the browser window
python karaoke_downloader.py songs.txt --max-height 1080 --browser firefox --headless
```

### All options

| Option | What it does |
|---|---|
| `songs` | text file with one song per line (see [format](#the-song-list-format)) |
| `-o`, `--output FOLDER` | library folder (default `karaoke_songs`) |
| `--check` | check every song in the library, change nothing |
| `--repair` | check every song and fix what is broken |
| `--max-height N` | maximum video height: `480`, `720` (default), `1080`, … |
| `--no-video` | only download the MP3 |
| `--keep-tilde` | keep UltraStar `~` held-note markers in the lyrics |
| `--no-retry` | skip the automatic second try for failed songs |
| `--browser NAME` | `auto` (default), `brave`, `chrome`, `chromium`, `edge`, `vivaldi` or `firefox` |
| `--browser-profile NAME` | profile to take the login from (`Default`, `Profile 1`, or a Firefox profile name) |
| `--browser-binary PATH` | path to the browser program, if it's installed somewhere unusual |
| `--browser-data PATH` | path to the browser's user-data folder, if it's somewhere unusual |
| `--headless` | run the browser without a window |
| `--yt-cookies` | always give yt-dlp your browser's YouTube login (normally turned on automatically when YouTube asks) |
| `-v`, `--verbose` | more detailed log |

`--browser-profile`, `--browser-binary` and `--browser-data` need `--browser` as well.

### After a run

- The **summary** lists every song as `OK`, `WARN` (usable, but worth a look) or `FAIL`.
- `failed_songs.txt` lists the songs that still failed, in song-list format. Fix the names (or add a
  YouTube link or USDB id) and run it again: `python karaoke_downloader.py failed_songs.txt`.
- `report.log` keeps a history of every run.

---

## The song list format

A plain text file, one song per line. Lines starting with `#` are comments.

```text
# Artist - Title
Queen - Bohemian Rhapsody
ABBA - Dancing Queen

# Use a specific YouTube video (e.g. when the automatic choice is out of sync)
Britney Spears - Toxic | https://www.youtube.com/watch?v=LOZuxwVk7TU

# Use an exact USDB song (the number from the song's USDB page address: ...&id=3715)
usdb:3715
```

[`songs.txt`](songs.txt) and [`songs_more.txt`](songs_more.txt) are example lists with about 120 karaoke
favourites, including Christmas and German songs.

---

## What you get

```text
karaoke_songs/
├── Queen - Bohemian Rhapsody/
│   ├── Queen - Bohemian Rhapsody.txt   ← lyrics, notes and timing (UltraStar format)
│   ├── Queen - Bohemian Rhapsody.mp3   ← audio
│   ├── Queen - Bohemian Rhapsody.mp4   ← video (up to 720p by default)
│   ├── youtube.url                     ← the YouTube video that was used
│   └── .karaoke.json                   ← the app's own notes, used by --repair (hidden)
└── ABBA - Dancing Queen/
    └── …
```

Inside the `.txt` the media lines point at the files next to it:

```text
#ARTIST:Queen
#TITLE:Bohemian Rhapsody
#MP3:Queen - Bohemian Rhapsody.mp3
#VIDEO:Queen - Bohemian Rhapsody.mp4
…
```

To sing, add the `karaoke_songs` folder to your karaoke game's song folders (in UltraStar Deluxe:
`config.ini` → `[Directories]` → `SongDir1=…`, or copy the song folders into its `songs` folder).

---

## Checks and automatic fixes

Every song is checked after it downloads. A song only counts as **done** when:

- **Lyrics:** title, artist and BPM present, real notes, no garbled characters, no `~` (unless kept),
  proper end marker.
- **MP3:** readable, and its length fits the lyrics. Too short or far too long means a wrong version,
  which is rejected.
- **MP4:** readable, has a picture, and its length matches the MP3.
- **Links:** `#MP3:` and `#VIDEO:` point at those files.

When something goes wrong, the app fixes it by itself:

| Problem | What the app does |
|---|---|
| Song not found because of punctuation (`Don't Stop Me Now`) | searches again without it |
| Wrong version on USDB (live, duet, parody…) | prefers the normal studio version |
| Broken lyrics file on USDB | tries the next-best USDB match |
| Video blocked in your country, removed, or the wrong length | tries the next video: other USDB links, then YouTube search (up to 6) |
| YouTube asks you to sign in ("confirm you're not a bot") | retries with your browser's YouTube login |
| Network hiccup | retries with increasing waits |
| Browser crash or USDB logout | restarts the browser and logs in again |
| Song still failing at the end | gives it a second try |
| Same song listed twice | downloads it once |
| Less than 2 GB disk space left | stops cleanly instead of filling the disk |

A new download only replaces a song's files **after** it passed the checks, so a working song is never
replaced by a broken one. Run `--check` / `--repair` (or the Library page) at any time to check and fix
the whole library.

---

## Troubleshooting

**"Not logged in to USDB"**
Log in on usdb.animux.de in your browser, then try again. Or log in in the window the app opens, or
use your username and password in the desktop app's login dialog.

**Chrome (and other Chromium-based browsers) on Windows: still asked to log in**
Newer versions of Chrome on Windows lock their cookies to the original browser profile
("app-bound encryption"), and other Chromium-based browsers may do the same, so the app can't reuse
the login. Just log in once in the browser window
the app opens (or use the username/password option), or use **Firefox**, which works on every system.

**Downloads fail with "Sign in to confirm you're not a bot"**
YouTube is rate-limiting you. The app switches to your browser's YouTube login automatically; make sure
you're logged in to YouTube in that browser. Waiting a while also helps.

**Many YouTube errors / "Requested format is not available"**
yt-dlp is out of date. Update it with **Settings → Update yt-dlp**, or
`pip install -U "yt-dlp[default]"`. Also make sure Deno or Node.js is installed.

**"ffmpeg is not installed"**
Install it (see [Installation](#installation)) and open a new terminal so it's on your `PATH`.

**The lyrics are a bit early or late**
This can happen when the video came from a YouTube search (shown as ! in the library and as `WARN`
in the summary). Put a better video after the song (`Artist - Title | <YouTube link>`), delete the song's
folder and run it again. Or adjust `#GAP` in your karaoke game's editor.

**A song isn't on USDB**
Not every song exists there. Check the spelling on usdb.animux.de, try just the title, or search there
and use `usdb:<id>`.

**"Another download is already running in this folder"**
Only one run at a time can write into a library folder. Wait for the other one, or use a different `-o`
folder.

**Linux: the desktop app won't start ("xcb" plugin error)**
`sudo apt install libxcb-cursor0`.

**Snap Firefox / Chromium on Ubuntu**
Supported. The app uses the snap's own driver and keeps its private profile where the snap is
allowed to read it.

---

## Project structure

```text
karaoke_downloader.py   the engine and command-line tool
karaoke_gui.py          the desktop app (PySide6 / Qt)
requirements.txt        Python packages
songs.txt               example song list (50 songs)
songs_more.txt          more examples (Christmas, German, …)
```

Files the app creates while running (all ignored by git): the `karaoke_songs/` library,
`report.log`, `failed_songs.txt`, and a per-user cache with the private browser profile and thumbnails
(`~/.cache/usdb_karaoke` on Linux, `~/Library/Caches/usdb_karaoke` on macOS,
`%LOCALAPPDATA%\usdb_karaoke` on Windows).

---

## Privacy and fair use

- Your browser cookies are copied **only on your computer**, into the app's private cache folder,
  and used only for usdb.animux.de and (when needed) YouTube. Nothing is sent anywhere else.
- A USDB password typed into the login dialog is used for that session only and is **never saved**.
- Lyrics files belong to USDB and their creators, and music and videos belong to their copyright
  holders. Use this tool for **personal, private karaoke** only, and respect the terms of USDB and
  YouTube and the laws of your country.

---

## Author

Made by [@ParsaJahantab](https://github.com/ParsaJahantab).
