# Karaoke Studio

Build your own karaoke library from a list of song names.

For each song, Karaoke Studio gets the lyrics and timing from [USDB](https://usdb.animux.de), downloads the
matching audio and video from YouTube, adds a cover, checks that everything fits together, and saves it in its
own folder. The folders work in UltraStar-format karaoke games such as [UltraStar Deluxe](https://usdx.eu/),
[Vocaluxe](https://www.vocaluxe.org/) and [Performous](https://performous.org/).

It comes as a desktop app and a command-line tool, for Linux, Windows and macOS.

## What you need

- [Python](https://www.python.org/downloads/) 3.10 or newer
- [ffmpeg](https://ffmpeg.org/download.html): `sudo apt install ffmpeg`, `brew install ffmpeg` or
  `winget install ffmpeg`
- [Deno](https://deno.com/) or [Node.js](https://nodejs.org/) (recommended, makes YouTube downloads reliable)
- A free [USDB account](https://usdb.animux.de/index.php?link=lizenz), logged in on Brave, Chrome, Chromium,
  Edge, Vivaldi or Firefox. The app uses that login.

## Install

```bash
git clone https://github.com/ParsaJahantab/usdb_karaoke.git
cd usdb_karaoke
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

On Windows, use `py` instead of `python3`.

## Run

**Desktop app**

```bash
python karaoke_gui.py
```

Add songs as `Artist - Title`, click **Start**, and find them on the Library page when they're done.

**Command line**

```bash
python karaoke_downloader.py songs.txt    # download every song in a list
python karaoke_downloader.py --repair     # fix songs that have a problem
python karaoke_downloader.py --doctor     # check that everything is set up correctly
python karaoke_downloader.py --help       # all options
```

A song list is a text file with one song per line; see [`songs.txt`](songs.txt) for an example. To choose the
YouTube video or the USDB version yourself, add it after the name:

```text
Queen - Bohemian Rhapsody
Artist - Title | https://www.youtube.com/watch?v=...
Artist - Title | usdb:12345
```

For personal use only. Please respect copyright and the terms of USDB and YouTube.
