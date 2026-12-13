"""Shared test helpers. Tests never touch the network unless marked @pytest.mark.network."""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import karaoke_downloader as k  # noqa: E402


def make_txt(gap: int = 1000, bpm: int = 300, notes: int = 30, tildes: bool = True, extra_headers: str = "") -> str:
    """A small, made-up UltraStar song (no real lyrics)."""
    lines = ["#ARTIST:Test Artist", "#TITLE:Test Song", "#MP3:old name.mp3", "#COVER:missing cover.jpg",
             "#VIDEO:v=abcdefghijk,co=foo.jpg", f"#BPM:{bpm}", f"#GAP:{gap}"]
    if extra_headers:
        lines += extra_headers.splitlines()
    beat = 0
    words = ["la", "di", "da", "sing", "a", "long"]
    for i in range(notes):
        text = f"{words[i % len(words)]} "
        if tildes and i % 7 == 3:
            text = "~"
        lines.append(f": {beat} 4 {i % 5} {text}")
        beat += 5
        if i % 8 == 7:
            lines.append(f"- {beat}")
            beat += 2
    lines.append("E")
    return "\n".join(lines) + "\n"


def args(**over) -> argparse.Namespace:
    base = dict(keep_tilde=False, no_video=False, covers=True, normalize=False, max_height=720,
                yt_cookies=False, browser_setup=None, jobs=1, force=False, no_retry=True)
    base.update(over)
    return argparse.Namespace(**base)


needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                  reason="ffmpeg/ffprobe not installed")


def ffmpeg(*cmd: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *cmd], check=True, capture_output=True, timeout=120)


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    """A 40 s MP3, a matching 40 s MP4, a 20 s MP3 and a square JPEG, made with ffmpeg."""
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("ffmpeg/ffprobe not installed")
    d = tmp_path_factory.mktemp("media")
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=40", "-b:a", "96k", str(d / "long.mp3"))
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=330:duration=20", "-b:a", "96k", str(d / "short.mp3"))
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=320x180:rate=10:duration=40", "-f", "lavfi", "-i",
           "sine=frequency=220:duration=40", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-b:v", "60k",
           "-c:a", "aac", "-shortest", str(d / "video.mp4"))
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=300x300", "-frames:v", "1", str(d / "square.jpg"))
    return d


def make_song(folder: Path, media_dir: Path, base: str = "Test Artist - Test Song", txt: str | None = None,
              mp3: str = "long.mp3", video: bool = True, cover: bool = True) -> Path:
    """A complete song folder like the app creates."""
    song = folder / base
    song.mkdir(parents=True)
    shutil.copy(media_dir / mp3, song / f"{base}.mp3")
    if video:
        shutil.copy(media_dir / "video.mp4", song / f"{base}.mp4")
    if cover:
        shutil.copy(media_dir / "square.jpg", song / f"{base} [CO].jpg")
    body = k.rewrite_media_headers(txt or k.remove_tildes(make_txt())[0], f"{base}.mp3",
                                   f"{base}.mp4" if video else None, f"{base} [CO].jpg" if cover else None)
    (song / f"{base}.txt").write_text(body, encoding="utf-8")
    return song
