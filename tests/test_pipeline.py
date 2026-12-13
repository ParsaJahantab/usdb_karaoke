"""Offline mocked tests for engine pipeline, repair, replace_video, logging and diagnostics."""
import logging
import shutil
from pathlib import Path

import karaoke_downloader as k
from conftest import args, make_song, make_txt


def test_replace_video_failure_preserves_meta_and_files(media, tmp_path, monkeypatch):
    song = make_song(tmp_path, media)
    k.update_meta(song, {
        "usdb_id": 42,
        "usdb_videos": ["origVid00001", "origVid00002"],
        "video_used": "origVid00001",
        "video_chosen_by_user": False,
        "bad_videos": [],
    })
    orig_mp3 = (song / f"{song.name}.mp3").read_bytes()

    def fake_dl(vid, folder, kind, a):
        p = folder / f".try-{vid}-{'a' if kind == 'mp3' else 'v'}.{kind}"
        return p, "HTTP Error 403: Forbidden"

    monkeypatch.setattr(k, "download_candidate", fake_dl)
    res = k.replace_video(song, "badChoice123", args())
    assert not res.ok and res.error_code == "chosen_rejected"
    assert (song / f"{song.name}.mp3").read_bytes() == orig_mp3
    meta = k.load_meta(song)
    assert meta["usdb_videos"] == ["origVid00001", "origVid00002"]
    assert meta["video_chosen_by_user"] is False
    assert meta["video_used"] == "origVid00001"
    assert "badChoice123" in meta["bad_videos"]


def test_media_stage_records_rejected_mp4_as_bad_and_outdated(media, tmp_path, monkeypatch):
    song = make_song(tmp_path, media, video=False)
    res = k._folder_result(song)
    res.video_ids = ["vid11111111"]

    def fake_dl(vid, folder, kind, a):
        if kind == "mp3":
            target = folder / f".try-{vid}-a.mp3"
            shutil.copy(media / "long.mp3", target)
            return target, None
        return folder / f".try-{vid}-v.mp4", "Requested format is not available"

    monkeypatch.setattr(k, "download_candidate", fake_dl)
    k.media_stage(res, args(), force=True, fallback_search=False)
    assert not res.ok
    assert "vid11111111" in res.bad_videos
    assert res.error_code == "ytdlp_outdated"


def test_report_update_failed_false_preserves_failed_songs_file(tmp_path):
    fail_file = tmp_path / "failed_songs.txt"
    fail_file.write_text("Old Failed - Song\n", encoding="utf-8")
    r_ok = k.SongResult(k.SongRequest(raw="Good - Song"), ok=True)
    a = args(report_dir=str(tmp_path))
    assert k.report([r_ok], a, update_failed=False) == 0
    assert fail_file.exists() and "Old Failed - Song" in fail_file.read_text(encoding="utf-8")

    # With update_failed=True and no failures, failed_songs.txt is cleaned up
    assert k.report([r_ok], a, update_failed=True) == 0
    assert not fail_file.exists()


def test_run_songs_resets_outdated_stats_and_deduplicates_folders(media, tmp_path, monkeypatch):
    k.STATS["outdated"] = 99
    lib = tmp_path / "lib"
    lib.mkdir()
    txt = k.remove_tildes(make_txt())[0]
    usdb_writes = []

    def fake_usdb_stage_safe(browser, req, out_root, a, target_folder=None, seen_folders=None):
        folder = out_root / "Test Artist - Test Song"
        r = k.SongResult(req, folder=folder, base="Test Artist - Test Song", txt=txt, usdb_id=55,
                         video_ids=["goodVid00001"])
        if seen_folders is not None and folder in seen_folders:
            return r
        usdb_writes.append(req.raw)
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy(media / "long.mp3", folder / f"{r.base}.mp3")
        shutil.copy(media / "video.mp4", folder / f"{r.base}.mp4")
        shutil.copy(media / "square.jpg", folder / f"{r.base} [CO].jpg")
        (folder / f"{r.base}.txt").write_text(
            k.rewrite_media_headers(txt, f"{r.base}.mp3", f"{r.base}.mp4", f"{r.base} [CO].jpg"), encoding="utf-8")
        return r

    monkeypatch.setattr(k, "usdb_stage_safe", fake_usdb_stage_safe)
    monkeypatch.setattr(k.Browser, "quit", lambda self: None)
    songs = [
        k.SongRequest(raw="Test Artist - Test Song", artist="Test Artist", title="Test Song"),
        k.SongRequest(raw="Test Song", artist="", title="Test Song"),
    ]
    a = args(output=lib, report_dir=str(tmp_path), jobs=2, no_retry=True)
    assert k.run_songs(a, songs=songs) == 0
    assert k.STATS["outdated"] == 0
    assert usdb_writes == ["Test Artist - Test Song"]  # second duplicate did not touch the active folder


def test_setup_logging_closes_old_handlers(tmp_path, monkeypatch):
    monkeypatch.setattr(k, "log_dir", lambda: tmp_path / "logs")
    p1 = k.setup_logging(verbose=False, console=False)
    assert p1 and p1.exists()
    root = logging.getLogger()
    fh1 = next(h for h in root.handlers if getattr(h, "_karaoke", False))
    p2 = k.setup_logging(verbose=True, console=False)
    assert p2 == p1
    assert fh1 not in root.handlers and fh1.stream is None


def test_doctor_login_uses_isolated_profile(tmp_path, monkeypatch):
    seen_targets: list[Path] = []
    setup = k.BrowserSetup("brave", k.BROWSERS["brave"], "/bin/brave", tmp_path / "data",
                           tmp_path / "data/Default", tmp_path / "data/Default/Cookies")
    monkeypatch.setattr(k, "choose_browser", lambda a: setup)
    monkeypatch.setattr(k, "prepare_profile", lambda s, target=None: seen_targets.append(target))

    class FakeDriver:
        page_source = '<html><a href="?link=logout">Logout</a><input name="interpret"></html>'

        def get(self, url):
            pass

        def quit(self):
            pass

    monkeypatch.setattr(k, "start_browser", lambda s, headless, profile_dir=None: FakeDriver())
    chk = k.test_usdb_login(args(browser="brave"))
    assert chk.status == "ok"
    assert len(seen_targets) == 1 and seen_targets[0].name.endswith("-doctor")
    assert seen_targets[0] != setup.selenium_dir
