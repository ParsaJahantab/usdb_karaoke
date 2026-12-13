"""Song list parsing and validation."""
import karaoke_downloader as k


def test_all_formats():
    problems = []
    songs = k.parse_song_lines([
        "# comment", "", "Queen - Bohemian Rhapsody",
        "Toto - Africa | https://www.youtube.com/watch?v=FTQbiNvZqaY",
        "Bohemian Rhapsody | usdb:3715",
        "ABBA - Waterloo | usdb:4990 | https://youtu.be/Sj_9CiNkkn4",
        "usdb:1234", "https://usdb.animux.de/index.php?link=detail&id=55",
        "Just A Title",
    ], problems)
    assert problems == []
    q, toto, br, abba, u, url, title = songs
    assert (q.artist, q.title, q.usdb_id) == ("Queen", "Bohemian Rhapsody", None)
    assert toto.youtube_url.endswith("FTQbiNvZqaY")
    assert (br.title, br.usdb_id) == ("Bohemian Rhapsody", 3715)
    assert abba.usdb_id == 4990 and k.youtube_id_from_url(abba.youtube_url) == "Sj_9CiNkkn4"
    assert u.usdb_id == 1234 and u.label == "USDB song #1234"
    assert url.usdb_id == 55
    assert (title.artist, title.title) == ("", "Just A Title")
    assert q.line_no == 3 and q.label == "Queen - Bohemian Rhapsody"


def test_bad_lines_are_reported_with_line_numbers():
    problems = []
    songs = k.parse_song_lines(["usdb:abc", "Song | not-a-link", "https://youtu.be/Sj_9CiNkkn4", "Artist -"],
                               problems)
    assert [s.title for s in songs] == ["Song", "Artist"]
    assert any(p.startswith("line 1:") and "not a valid USDB id" in p for p in problems)
    assert any(p.startswith("line 2:") and "not-a-link" in p for p in problems)
    assert any(p.startswith("line 3:") and "YouTube link alone" in p for p in problems)


def test_parse_song_list_reads_utf8_bom(tmp_path):
    f = tmp_path / "songs.txt"
    f.write_text("﻿Die Ärzte - Schrei nach Liebe\n", encoding="utf-8")
    [song] = k.parse_song_list(f)
    assert song.artist == "Die Ärzte"
