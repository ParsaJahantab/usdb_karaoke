"""YouTube helpers that don't need the network."""
import pytest

import karaoke_downloader as k


@pytest.mark.parametrize("title, channel, expected", [
    ("Queen – Bohemian Rhapsody (Official Video Remastered)", "Queen Official", "Queen - Bohemian Rhapsody"),
    ("Toxic", "Britney Spears - Topic", "Britney Spears - Toxic"),
    ("Mark Ronson - Uptown Funk (Official Video) ft. Bruno Mars", "", "Mark Ronson - Uptown Funk"),
    ("Adele - Hello [HD] | Lyrics", "", "Adele - Hello"),
    ("Bad Guy", "BillieEilishVEVO", "BillieEilish - Bad Guy"),
])
def test_clean_video_title(title, channel, expected):
    assert k.clean_video_title(title, channel) == expected


def test_youtube_ids():
    for url in ("https://www.youtube.com/watch?v=Sj_9CiNkkn4", "https://youtu.be/Sj_9CiNkkn4",
                "https://www.youtube.com/embed/Sj_9CiNkkn4", "https://www.youtube.com/watch?list=x&v=Sj_9CiNkkn4"):
        assert k.youtube_id_from_url(url) == "Sj_9CiNkkn4"
    assert k.youtube_id_from_url("not a link") is None
    assert k.youtube_id_from_url("https://example.com/?v=12345678901") is None
    assert k.youtube_id_from_url("https://www.youtube.com/watch?v=short") is None


def test_playlist_skips_deleted_and_private(monkeypatch):
    monkeypatch.setattr(k, "_ytdlp_info", lambda url, a: {
        "entries": [
            {"title": "[Deleted video]"},
            {"title": "[Private video]"},
            {"artist": "Queen", "track": "Don't Stop Me Now"},
        ]
    })
    assert k.playlist_to_song_lines("https://www.youtube.com/playlist?list=x", object()) == [
        "Queen - Don't Stop Me Now"
    ]


def test_cookies_failed_handles_concurrent_disable():
    import argparse
    a = argparse.Namespace(yt_cookies=True, cookies_broken=False)
    assert k.cookies_failed("failed to load cookies from browser", a, used_cookies=True) is True
    assert a.yt_cookies is False and a.cookies_broken is True
    # Second thread whose call used cookies before Thread 1 flipped the flag still gets True to retry
    assert k.cookies_failed("failed to load cookies from browser", a, used_cookies=True) is True
    # A call that never used cookies gets False
    assert k.cookies_failed("failed to load cookies from browser", a, used_cookies=False) is False


def test_ytdlp_run_cookie_fallback_and_permanent_error(monkeypatch):
    import argparse
    import yt_dlp

    calls = []

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def download(self, urls):
            calls.append("cookiesfrombrowser" in self.opts)
            if "cookiesfrombrowser" in self.opts:
                raise PermissionError("could not copy cookies database")
            return 0

    setup = k.BrowserSetup("brave", k.BROWSERS["brave"], "/bin/brave", k.HOME, k.HOME, k.HOME)
    a = argparse.Namespace(yt_cookies=True, cookies_broken=False, browser_setup=setup)
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    assert k.ytdlp_run("https://www.youtube.com/watch?v=Sj_9CiNkkn4", {}, a) is None
    assert calls == [True, False] and a.yt_cookies is False and a.cookies_broken is True

    # Permanent error returns immediately without sleeping/retrying
    perm_calls = []

    class PermYDL(FakeYDL):
        def download(self, urls):
            perm_calls.append(1)
            raise yt_dlp.utils.DownloadError("ERROR: Video unavailable in your country")

    monkeypatch.setattr(yt_dlp, "YoutubeDL", PermYDL)
    err = k.ytdlp_run("https://www.youtube.com/watch?v=Sj_9CiNkkn4", {}, a)
    assert "unavailable" in err.lower() and len(perm_calls) == 1


def test_candidate_shape():
    c = k._candidate({"id": "abcdefghijk", "title": "T", "duration": 200, "channel": "C"}, min_seconds=180)
    assert c["fits"] and c["sane"] and c["url"].endswith("abcdefghijk")
    assert c["thumbnail"].endswith("/abcdefghijk/hqdefault.jpg")
    assert not k._candidate({"id": "x", "duration": 100}, 180)["fits"]


@pytest.mark.network
def test_youtube_search_live():
    import argparse
    found = k.youtube_candidates("ABBA Waterloo", argparse.Namespace(yt_cookies=False, browser_setup=None), 150)
    assert found and found[0]["sane"]
