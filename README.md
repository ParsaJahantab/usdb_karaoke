# 🎤 Karaoke Studio

Build your own karaoke library from a list of song names.

For every song, Karaoke Studio:

1. finds it on **[USDB](https://usdb.animux.de)** (the UltraStar song database) and saves the karaoke
   lyrics file (`.txt`, with lyrics, notes and timing) plus a **cover image**,
2. finds the matching video on **YouTube** and downloads it as **MP3** (audio) and **MP4** (video),
3. puts everything in its own folder and links the `.txt` to the MP3, MP4 and cover,
4. **checks** the result and **fixes** problems automatically (wrong or blocked videos, broken lyrics, …).

The folders work directly with UltraStar-format karaoke games such as
[UltraStar Deluxe](https://usdx.eu/), [Vocaluxe](https://www.vocaluxe.org/) and
[Performous](https://performous.org/).

It comes as a **desktop app** (`karaoke_gui.py`) and as a **command-line tool** (`karaoke_downloader.py`).
Both use the same engine and run on **Linux, Windows and macOS**.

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
- [Reporting a problem](#reporting-a-problem)
- [Development](#development)
- [Privacy and fair use](#privacy-and-fair-use)

---

## Features

- **Lyrics from USDB.** It finds the right song even with small typos and prefers the normal studio
  version over live, duet, parody or "high notes" versions. If a song isn't found it suggests the
  closest matches ("Did you mean…?").
- **Search USDB inside the app.** See every version of a song (edition, language, rating, views, a
  30-second sample) and pick exactly the one you want.
- **Audio and video from YouTube** through [yt-dlp](https://github.com/yt-dlp/yt-dlp). It uses the video
  that USDB links for the song first (that's the one the lyrics are timed to), then YouTube search.
  You can **choose a different video** at any time.
- **Cover images** for the karaoke game's song list: from USDB, otherwise from the YouTube video.
- **Fix the timing.** If the words appear too early or too late, shift the start of the lyrics and
  check it by ear with "play from the first line". Your change is kept when lyrics are refreshed.
- **Lyrics view and song details:** language, year, edition, file sizes, links to USDB and YouTube.
- **Even out the volume** (optional) so every song plays about equally loud.
- **Import a YouTube playlist** as a song list.
- **Fast:** downloads start while the next songs are still being looked up, two (or more) at a time,
  and the library opens instantly because check results are remembered.
- **Verifies every song** (lyrics, MP3, MP4, cover and the links between them) and **repairs** what's
  broken: one click in the app, or `--repair`.
- **Removes `~` markers** from the lyrics (optional), for karaoke apps that show them on screen.
- **Works with your browser's login.** It uses the USDB login from Brave, Chrome, Chromium, Edge,
  Vivaldi or Firefox, and picks the one you're logged in with automatically.
- **Easy to troubleshoot:** clear "what to do" hints for every failure, a built-in **Diagnostics**
  check, log files, and a crash dialog instead of silent failures.
- **Desktop app** with dark and light themes, keyboard shortcuts and drag & drop.

---

## Requirements

| What | Why | Notes |
|---|---|---|
| **Python 3.10 or newer** | runs the app | [python.org](https://www.python.org/downloads/) |
| **ffmpeg** (includes `ffprobe`) | converts audio, merges video, checks files, makes covers | see [Installation](#installation) |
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

### 3. Install the Python packages

**Option A: virtual environment (run from the project folder)**

Linux / macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> If PowerShell refuses to run `Activate.ps1`, run
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or skip activation and call
> `.venv\Scripts\python.exe` directly.

**Option B: install it as a program (adds the `karaoke-studio` and `karaoke-dl` commands)**

```bash
pipx install ".[gui]"          # or: pip install ".[gui]"
karaoke-studio                 # the desktop app
karaoke-dl --help              # the command-line tool
```

When installed this way, songs go to `~/Music/Karaoke` by default (change it in Settings or with `-o`).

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

The first time, a short **setup** checks ffmpeg, shows which browsers are logged in to USDB, and asks
where to keep the songs (you can run it again from Settings).

### Download page

1. Add songs: type `Artist - Title` and press **Enter**, or use **Search USDB** (pick the exact version),
   **Paste list**, **Playlist**, **File → Import**, or drop a `.txt` file on the window.
2. Drag rows to reorder the queue, filter by status (*All / Queued / Done / Failed*) or search inside
   the queue, and multi-select rows to remove them (with **Undo**).
3. Click **Start** (or press **Ctrl+Enter**).

Every song shows what it's doing (Lyrics → Downloading → Checking → Done), with speed and time left.
Downloads start while the next songs are still being looked up. **Stop** (or **Esc**) stops cleanly:
nothing half-finished is kept, and **Start** continues where it left off. Open the **Log** drawer at
any time to watch live output, toggle `Debug` lines, copy logs, or open the daily log file.

When a song fails, its row says why and offers a fix: **Did you mean…** (USDB suggestions),
**Search USDB…**, **Choose video…**, **Retry** or **Update yt-dlp**. Use **Retry failed** or
**File → Export failed songs…** for batch recovery. Right-click a song (or click **⋯**) for more:
download now, edit, move, open details, remove. The queue is remembered between sessions.

### Library page

Browse your library in **Cover Grid** or **Compact List** view. Healthy songs show clean cover art;
actionable states display a corner badge:

| Badge | Meaning |
|---|---|
| *(none / Done)* | lyrics, MP3 and MP4 all verified OK |
| Amber warning | OK, but the video came from a YouTube search: check that the lyrics are in time |
| Red error | something is wrong: hover to see what, then click the repair icon |

Search, filter (*All / Problems / Check timing*), filter by language, and sort (artist, title,
recently added, problems first). **Check all** re-checks every file, **Repair problems** fixes everything
that's broken, and **⋯** has *Add missing covers*, *Even out volume of every song* and the download
report.

Click a song (or press **Enter** / **Space**) for its **details**:

- **Lyrics:** the words of the song.
- **Timing:** move the start of the lyrics in steps of 100 or 500 ms, **play 3 s before the first
  line** to check by ear, then **Save** (and **Reset** to go back to USDB's timing).
- **Files:** sizes, lengths, cover, whether the volume was levelled.
- **Choose video…:** the videos USDB links plus YouTube search results, with a "Fits lyrics" check
  against the lyrics, or paste any YouTube link. Existing files stay until the new video passes the checks.
- **Re-fetch lyrics**, **Repair** / **Add cover**, **Delete song**, **USDB / YouTube** links.

### Settings & Appearance

Switch between **Light**, **Dark**, or **Auto** (follow system) at any time from the sidebar footer
or in **Settings → Appearance**.

- **USDB Browser:** *Automatic* or a specific browser (a green indicator means it's logged in to USDB),
  plus optional custom profile, binary path, and user-data directory when a specific browser is selected.
- **Library:** where the songs go.
- **Downloads:** video quality (audio only, 480p, 720p, 1080p), parallel downloads (1–4), and switches
  for covers, volume levelling, removing `~`, automatic retry, hiding the browser, always using your
  browser's YouTube login, and forcing re-downloads.
- **Diagnostics & Debugging:** *Update yt-dlp*, *Diagnostics…*, *Open log folder*, *Run setup again*,
  plus toggles for saving USDB debug snapshots (`--debug`) and showing verbose debug logs in the console.

### Keyboard shortcuts

| Keys | Action |
|---|---|
| Ctrl+Enter | Start downloading (on the Download page) |
| Esc | Stop the running job |
| Ctrl+V | Paste songs from the clipboard into the queue (on the Download page) |
| Delete | Remove selected songs from the queue |
| Ctrl+F | Filter the queue (Download page) or search the library |
| Ctrl+1 / 2 / 3 | Download / Library / Settings |

---

## Using the command line

```bash
python karaoke_downloader.py songs.txt
```

This downloads every song in `songs.txt` into your library folder (`karaoke_songs` next to the program,
or `~/Music/Karaoke`). Songs that are already complete are not downloaded again (their lyrics are just
refreshed), so you can run the same list again at any time.

### Common commands

```bash
# Download a list into a specific folder, 3 downloads at a time
python karaoke_downloader.py songs.txt -o ~/Music/Karaoke --jobs 3

# Find the exact song on USDB (prints ready-to-use song list lines)
python karaoke_downloader.py --search "Queen - Bohemian Rhapsody"

# Turn a YouTube playlist into a song list
python karaoke_downloader.py --import-playlist "https://www.youtube.com/playlist?list=..." > party.txt

# Check every song (fast: uses saved results; --full re-checks every file)
python karaoke_downloader.py --check

# Fix every song that has a problem (also adds missing covers)
python karaoke_downloader.py --repair

# Even out the volume of every song in the library
python karaoke_downloader.py --repair --normalize

# Check that everything the app needs works
python karaoke_downloader.py --doctor --test-login
```

### All options

| Option | What it does |
|---|---|
| `songs` | text file with one song per line (see [format](#the-song-list-format)) |
| `-o`, `--output FOLDER` | library folder |
| `--check` | check every song in the library, change nothing (`--full`: ignore saved results) |
| `--repair` | check every song and fix what is broken, add missing covers |
| `--max-height N` | maximum video height: `480`, `720` (default), `1080`, … |
| `--no-video` | only download the MP3 |
| `--no-covers` | don't add cover images |
| `--normalize` | even out the volume of the MP3s (with `--repair`: also of existing songs) |
| `--keep-tilde` | keep UltraStar `~` held-note markers in the lyrics |
| `--force` | download audio/video again even if they're fine |
| `--jobs N` | downloads at the same time, 1–4 (default 2) |
| `--no-retry` | skip the automatic second try for failed songs |
| `--browser NAME` | `auto` (default), `brave`, `chrome`, `chromium`, `edge`, `vivaldi` or `firefox` |
| `--browser-profile NAME` | profile to take the login from (`Default`, `Profile 1`, or a Firefox profile name) |
| `--browser-binary PATH` | path to the browser program, if it's installed somewhere unusual |
| `--browser-data PATH` | path to the browser's user-data folder, if it's somewhere unusual |
| `--headless` | run the browser without a window |
| `--yt-cookies` | always give yt-dlp your browser's YouTube login (normally turned on automatically when YouTube asks) |
| `--search TEXT` | search USDB (`Artist - Title`, a title or an artist) |
| `--import-playlist URL` | print a YouTube playlist as a song list |
| `--doctor` | check everything the app needs (`--test-login` also opens USDB to test the login) |
| `--debug` | save every USDB page to the debug folder (for reporting problems) |
| `-v`, `--verbose` | more detail on screen |
| `--version` | show the version |

`--browser-profile`, `--browser-binary` and `--browser-data` need `--browser` as well.

### After a run

- The **summary** lists every song as `OK`, `WARN` (usable, but worth a look) or `FAIL`. Failed songs get
  a "→ what to do" line, and songs that weren't found get "did you mean" suggestions.
- `failed_songs.txt` lists the songs that still failed, in song-list format, with the suggestions as
  `# try: …` lines. Fix the names (or add a YouTube link or USDB id) and run it again.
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
Queen - Bohemian Rhapsody | usdb:3715
usdb:3715

# Both at once
ABBA - Waterloo | usdb:4990 | https://youtu.be/Sj_9CiNkkn4
```

Lines the app can't understand are skipped with a message naming the line number.
[`songs.txt`](songs.txt) and [`songs_more.txt`](songs_more.txt) are example lists with about 120 karaoke
favourites, including Christmas and German songs.

---

## What you get

```text
karaoke_songs/
├── Queen - Bohemian Rhapsody/
│   ├── Queen - Bohemian Rhapsody.txt        ← lyrics, notes and timing (UltraStar format)
│   ├── Queen - Bohemian Rhapsody.mp3        ← audio
│   ├── Queen - Bohemian Rhapsody.mp4        ← video (up to 720p by default)
│   ├── Queen - Bohemian Rhapsody [CO].jpg   ← cover
│   ├── youtube.url                          ← the YouTube video that was used
│   └── .karaoke.json                        ← the app's own notes (hidden)
└── ABBA - Dancing Queen/
    └── …
```

Inside the `.txt` the media lines point at the files next to it:

```text
#ARTIST:Queen
#TITLE:Bohemian Rhapsody
#MP3:Queen - Bohemian Rhapsody.mp3
#COVER:Queen - Bohemian Rhapsody [CO].jpg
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
- **Links:** `#MP3:`, `#VIDEO:` and `#COVER:` point at those files. (A missing cover is only a note.)

When something goes wrong, the app fixes it by itself:

| Problem | What the app does |
|---|---|
| Song not found because of punctuation (`Don't Stop Me Now`) | searches again without it |
| Song not found at all | suggests the closest songs on USDB ("did you mean") |
| Wrong version on USDB (live, duet, parody…) | prefers the normal studio version |
| Broken lyrics file on USDB | tries the next-best USDB match |
| Video blocked in your country, removed, or the wrong length | tries the next video: other USDB links, then YouTube search (up to 6) |
| YouTube asks you to sign in ("confirm you're not a bot") | retries with your browser's YouTube login |
| Your browser's YouTube login can't be read | carries on without it instead of failing everything |
| Network hiccup | retries with increasing waits |
| Browser crash or USDB logout | restarts the browser and logs in again |
| Song still failing at the end | gives it a second try |
| Same song listed twice | downloads it once |
| Less than 2 GB disk space left | stops cleanly instead of filling the disk |

A new download only replaces a song's files **after** it passed the checks, so a working song is never
replaced by a broken one. Files are written so they're never left half-written, even if the app is
closed in the middle.

---

## Troubleshooting

**Start with Diagnostics.** In the app: **Settings → Diagnostics…**; on the command line:
`python karaoke_downloader.py --doctor --test-login`. It checks Python, the packages, ffmpeg, the
JavaScript runtime, every browser's USDB login, your internet connection to USDB and YouTube, yt-dlp,
and the library folder, and says what to do about anything that's wrong.

**"Not logged in to USDB"**
Log in on usdb.animux.de in your browser, then try again. Or log in in the window the app opens, or
use your username and password in the app's login dialog.

**Chrome (and other Chromium-based browsers) on Windows: still asked to log in**
Newer versions of Chrome on Windows lock their cookies to the original browser profile
("app-bound encryption"), and other Chromium-based browsers may do the same, so the app can't reuse
the login. Just log in once in the browser window the app opens (or use the username/password option),
or use **Firefox**, which works on every system.

**Downloads fail with "Sign in to confirm you're not a bot"**
YouTube is rate-limiting you. The app switches to your browser's YouTube login automatically; make sure
you're logged in to YouTube in that browser. Using fewer downloads at the same time and waiting a while
also help.

**Many YouTube errors / "Requested format is not available"**
yt-dlp is out of date. Update it with **Settings → Update yt-dlp**, or
`pip install -U "yt-dlp[default]"`. Also make sure Deno or Node.js is installed.

**"ffmpeg is not installed"**
Install it (see [Installation](#installation)) and open a new terminal so it's on your `PATH`.

**The lyrics are a bit early or late**
Open the song in the Library → **Timing**, nudge the start, check it with "play from the first line" and
save. If the video itself is the wrong one, use **Choose video…**.

**A song isn't on USDB**
Not every song exists there. Use the "Did you mean…?" suggestions or **Search USDB**, or try just the title.

**"Another download is already running in this folder"**
Only one run at a time can write into a library folder. Wait for the other one, or use a different folder.

**Linux: the desktop app won't start ("xcb" plugin error)**
`sudo apt install libxcb-cursor0`.

**Snap Firefox / Chromium on Ubuntu**
Supported. The app uses the snap's own driver and keeps its private profile where the snap is allowed
to read it.

---

## Reporting a problem

Please include:

1. the **Diagnostics report** (Settings → Diagnostics… → *Copy report*, or `--doctor`), and
2. the **log file** of that day (Settings → *Open log folder*, or the "Log file" line of `--doctor`).

Log files are kept for 14 days in `~/.cache/usdb_karaoke/logs` (Linux), `~/Library/Caches/usdb_karaoke/logs`
(macOS) or `%LOCALAPPDATA%\usdb_karaoke\logs` (Windows). If USDB pages can't be read (USDB changed its
layout), the app saves a copy of the page in the `debug` folder next to `logs`; run with `--debug` to save
every page.

---

## Development

```bash
pip install -r requirements-dev.txt    # pytest and ruff
ruff check .                           # lint
pytest                                 # tests (no internet needed)
pytest -m network                      # also the live YouTube/USDB tests
```

The tests create small audio/video files with ffmpeg and use made-up UltraStar songs, so they run
offline in a few seconds. GitHub Actions runs lint and tests on Linux, Windows and macOS with Python 3.10
and 3.13 on every push ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)). Pushing a tag like
`v1.1.0` builds standalone apps for all three systems and attaches them to a GitHub release
([`.github/workflows/release.yml`](.github/workflows/release.yml)); those still need ffmpeg installed.

```text
karaoke_downloader.py   the engine and command-line tool
karaoke_gui.py          the desktop app (PySide6 / Qt)
pyproject.toml          package metadata, commands, ruff and pytest settings
requirements.txt        Python packages (requirements-dev.txt adds the test tools)
tests/                  automated tests
songs.txt               example song list (50 songs)
songs_more.txt          more examples (Christmas, German, …)
```

Files the app creates while running (all ignored by git): the `karaoke_songs/` library,
`report.log`, `failed_songs.txt`, and per-user cache and data folders with the private browser profile,
thumbnails, logs and the desktop app's report (`~/.cache/usdb_karaoke` and `~/.local/share/usdb_karaoke`
on Linux, `~/Library/Caches|Application Support/usdb_karaoke` on macOS, `%LOCALAPPDATA%` / `%APPDATA%`
`\usdb_karaoke` on Windows).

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
