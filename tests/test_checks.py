"""Song checks with real (generated) audio/video files."""
import json
import os

import karaoke_downloader as k
from conftest import args, make_song, make_txt


def test_probe_and_media_problems(media):
    assert k.media_seconds(media / "long.mp3") > 39
    txt = k.remove_tildes(make_txt())[0]
    end = k.lyrics_end_seconds(txt)
    assert k.audio_problem(media / "long.mp3", end) is None
    assert k.audio_problem(media / "nope.mp3", end) == ("missing", "MP3 missing")
    assert k.audio_problem(media / "short.mp3", end)[0] == "damaged"         # under 30 s
    assert k.audio_problem(media / "long.mp3", 60)[0] == "wrong"              # lyrics longer than audio
    assert k.audio_problem(media / "long.mp3", 0.0) is None
    assert k.video_problem(media / "video.mp4", 40) is None
    assert "don't match" in k.video_problem(media / "video.mp4", 90)
    assert k.video_problem(media / "long.mp3", 40) == "MP4 is damaged or has no picture"


def test_complete_song_passes(media, tmp_path):
    song = make_song(tmp_path, media)
    assert k.check_song_folder(song, args()) == []


def test_missing_cover_is_only_a_warning(media, tmp_path):
    song = make_song(tmp_path, media, cover=False)
    problems = k.check_song_folder(song, args())
    assert [(p.kind, p.severity) for p in problems] == [("cover", "warning")]
    assert k.errors_only(problems) == []
    assert k.check_song_folder(song, args(covers=False)) == []


def test_broken_parts_are_errors(media, tmp_path):
    song = make_song(tmp_path, media, txt=make_txt(gap=60000))          # lyrics run past the audio
    (song / "Test Artist - Test Song.mp4").unlink()
    kinds = {p.kind for p in k.errors_only(k.check_song_folder(song, args()))}
    assert {"audio-wrong", "video", "lyrics-local"} <= kinds               # '~' still in that txt
    assert k.check_song_folder(song, args(no_video=True, keep_tilde=True)) != []


def test_headers_must_point_at_files(media, tmp_path):
    song = make_song(tmp_path, media)
    txt_path = song / "Test Artist - Test Song.txt"
    txt_path.write_text(k.set_header(txt_path.read_text(), "MP3", "other.mp3"))
    assert [p.kind for p in k.check_song_folder(song, args())] == ["headers"]


def test_cached_check_reuses_result_until_files_change(media, tmp_path, monkeypatch):
    song = make_song(tmp_path, media)
    calls = []
    real = k.check_song_folder
    monkeypatch.setattr(k, "check_song_folder", lambda f, a: calls.append(f) or real(f, a))
    assert k.check_song_folder_cached(song, args()) == []
    assert k.check_song_folder_cached(song, args()) == []
    assert len(calls) == 1                                                 # second time from the cache
    k.check_song_folder_cached(song, args(), force=True)
    assert len(calls) == 2
    mp3 = song / "Test Artist - Test Song.mp3"
    os.utime(mp3, (mp3.stat().st_atime, mp3.stat().st_mtime + 10))
    k.check_song_folder_cached(song, args())
    assert len(calls) == 3                                                 # a file changed
    meta = json.loads((song / k.META_FILE).read_text())
    assert meta["info"]["title"] == "Test Song" and "added" in meta


def test_gap_save_and_reset(media, tmp_path):
    song = make_song(tmp_path, media)
    txt_path = song / "Test Artist - Test Song.txt"
    k.save_gap(song, 1500)
    k.save_gap(song, 1700)
    assert k.gap_ms(txt_path.read_text()) == 1700
    meta = k.load_meta(song)
    assert meta["gap_ms"] == 1700 and meta["original_gap"] == 1000
    assert k.reset_gap(song) == 1000 and k.gap_ms(txt_path.read_text()) == 1000
    assert k.load_meta(song)["gap_ms"] is None


def test_images_and_volume(media, tmp_path):
    dest = tmp_path / "cover.jpg"
    assert k.square_image(media / "video.mp4", dest, size=200, seek=5)
    assert k.image_size(dest) == (200, 200)
    data = (media / "square.jpg").read_bytes()
    assert k.save_image(data, tmp_path / "c2.jpg") and k.image_size(tmp_path / "c2.jpg") == (300, 300)
    assert not k.save_image(b"not an image" * 400, tmp_path / "c3.jpg")
    mp3 = tmp_path / "x.mp3"
    mp3.write_bytes((media / "long.mp3").read_bytes())
    assert k.normalize_loudness(mp3) and abs(k.media_seconds(mp3) - 40) < 1.5
    assert not list(tmp_path.glob(".norm-*"))


def test_write_text_atomic_and_lock(tmp_path):
    f = tmp_path / "a.txt"
    k.write_text_atomic(f, "one")
    k.write_text_atomic(f, "two")
    assert f.read_text() == "two" and not list(tmp_path.glob(".*.tmp"))
    first = k.acquire_lock(tmp_path)
    assert first is not None and k.acquire_lock(tmp_path) is None
    first.close()
    again = k.acquire_lock(tmp_path)
    assert again is not None
    again.close()


def test_probe_returns_none_for_corrupt_large_file(media, tmp_path):
    corrupt = tmp_path / "broken.mp3"
    corrupt.write_bytes(b"\x00not an mp3" * 8000)  # > 50 kB
    assert k.probe(corrupt) is None


def test_check_song_folder_handles_zero_bpm(media, tmp_path):
    song = make_song(tmp_path, media, txt=make_txt(bpm=0, tildes=False))
    assert k.lyrics_end_seconds((song / "Test Artist - Test Song.txt").read_text()) == 0.0
    problems = k.check_song_folder(song, args())
    assert any("BPM" in p.text for p in problems)


def test_find_cover_blocks_path_traversal(tmp_path):
    secret = tmp_path / "outside.jpg"
    secret.write_bytes(b"abc")
    song = tmp_path / "Artist - Song"
    song.mkdir()
    txt = "#TITLE:Song\n#ARTIST:Artist\n#COVER:../outside.jpg\nE\n"
    assert k.find_cover(song, "Artist - Song", txt) is None


def test_save_image_transcodes_png_to_jpeg(media, tmp_path):
    from conftest import ffmpeg
    png = tmp_path / "square.png"
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=200x200", "-frames:v", "1", str(png))
    dest = tmp_path / "cover.jpg"
    assert k.save_image(png.read_bytes(), dest)
    assert dest.read_bytes().startswith(b"\xff\xd8\xff")
    assert k.image_size(dest) == (200, 200)


def test_cached_check_invalidates_on_same_second_gap_edit_and_keeps_meta(media, tmp_path):
    song = make_song(tmp_path, media)
    k.update_meta(song, {"usdb_id": 777})
    k.check_song_folder_cached(song, args())
    assert k.load_meta(song)["usdb_id"] == 777
    txt_path = song / "Test Artist - Test Song.txt"
    old_sig = k._check_signature(song, args())
    # Same byte length change within the same second
    txt_path.write_text(k.set_header(txt_path.read_text(), "GAP", "2000"), encoding="utf-8")
    os.utime(txt_path, ns=(txt_path.stat().st_atime_ns, txt_path.stat().st_mtime_ns + 500_000))
    assert k._check_signature(song, args()) != old_sig
