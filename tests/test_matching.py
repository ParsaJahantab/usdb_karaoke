"""Finding the right USDB song: page parsing and ranking."""
import karaoke_downloader as k

PAGE = """<html><body>There are  3  results on  1 page(s)
<table><tr class="list_head"><td>Sample</td><td>Cover</td><td>Artist</td><td>Title</td><td>Genre</td>
<td>Year</td><td>Edition</td><td>Golden Notes</td><td>Language</td><td>Creator</td><td>Rating</td><td>Views</td>
<td>&nbsp;</td></tr>
<tr class="list_tr1" data-songid="11"><td><audio><source src="https://example.com/s.m4a"></audio></td>
<td onclick="show_detail(11)"><img src="data/cover/11.jpg"></td><td>Band</td><td>Song (Live)</td><td>Pop</td>
<td>2001</td><td>Live Album</td><td>Yes</td><td>English</td><td>me</td>
<td><img src="images/star.png"><img src="images/star.png"><img src="images/star2.png"></td><td>900</td><td></td></tr>
<tr class="list_tr2" data-songid="12"><td></td><td onclick="show_detail(12)"><img src="data/cover/12.jpg"></td>
<td>Band</td><td>Song</td><td>Pop</td><td>2001</td><td>[SC]-Songs</td><td>Yes</td><td>English</td><td>you</td>
<td><img src="images/star.png"></td><td>100</td><td></td></tr>
<tr class="list_tr1" data-songid="13"><td></td><td></td><td>Other &amp; Co</td><td>Song</td><td></td><td></td>
<td>[DUET]-Songs</td><td></td><td>German</td><td></td><td></td><td>5000</td><td></td></tr>
</table></body></html>"""


def test_parse_usdb_results():
    hits = {h.song_id: h for h in k.parse_usdb_results(PAGE)}
    assert set(hits) == {11, 12, 13}
    live = hits[11]
    assert (live.artist, live.title, live.edition, live.language, live.rating, live.views) == \
        ("Band", "Song (Live)", "Live Album", "English", 2, 900)
    assert live.cover_url.endswith("/data/cover/11.jpg") and live.sample_url == "https://example.com/s.m4a"
    assert hits[13].artist == "Other & Co" and hits[13].label == "Other & Co - Song"


def test_rank_prefers_studio_version_and_exact_artist():
    req = k.SongRequest(raw="Band - Song", artist="Band", title="Song")
    ranked = k.rank_hits(k.parse_usdb_results(PAGE), req)
    assert ranked[0].song_id == 12            # live version and other artist's duet lose


def test_rank_respects_a_requested_variant():
    req = k.SongRequest(raw="Band - Song (Live)", artist="Band", title="Song (Live)")
    assert k.rank_hits(k.parse_usdb_results(PAGE), req)[0].song_id == 11


def test_normalize_and_plain_fragment():
    assert k.normalize("Beyoncé – Halo (Album Version) [HD]") == "beyonce halo"
    assert k.plain_fragment("Don't Stop Me Now") == "Stop Me Now"
    assert k.plain_fragment("Livin' On A Prayer") == "On A Prayer"
    assert k.plain_fragment("Toxic") == "Toxic"
    assert k.plain_fragment("I Will Always Love You") == "I Will Always Love You"


def test_rank_artist_only_and_title_only():
    hits = [k.UsdbHit(1, "", artist="Queensryche", title="Silent Lucidity", views=900),
            k.UsdbHit(2, "", artist="Queen", title="Innuendo", views=100),
            k.UsdbHit(3, "", artist="Queen", title="Bohemian Rhapsody", views=7000),
            k.UsdbHit(4, "", artist="The Good, The Bad & The Queen", title="Drifters", views=375)]
    by_artist = k.rank_hits(hits, k.SongRequest(raw="Queen", artist="Queen"))
    assert [h.song_id for h in by_artist][:2] == [3, 2]
    by_title = k.rank_hits(hits, k.SongRequest(raw="Innuendo", title="Innuendo"))
    assert by_title[0].song_id == 2


def test_rank_word_boundary_and_requested_variant_boost():
    # "Alive" contains "live" as a substring — must NOT disable Live penalty
    hits = [
        k.UsdbHit(1, "", artist="Pearl Jam", title="Alive (Live)", edition="Live", views=5000),
        k.UsdbHit(2, "", artist="Pearl Jam", title="Alive", edition="", views=200),
    ]
    req = k.SongRequest(raw="Pearl Jam - Alive", artist="Pearl Jam", title="Alive")
    assert k.rank_hits(hits, req)[0].song_id == 2

    # Explicitly asking for "(Live)" wins even when studio has far more views
    hits2 = [
        k.UsdbHit(10, "", artist="Band", title="Song", edition="", views=10000),
        k.UsdbHit(11, "", artist="Band", title="Song (Live)", edition="Live", views=50),
    ]
    req_live = k.SongRequest(raw="Band - Song (Live)", artist="Band", title="Song (Live)")
    assert k.rank_hits(hits2, req_live)[0].song_id == 11

    # Title-only query also penalizes variant uploads
    title_hits = [
        k.UsdbHit(20, "", artist="Band", title="Halo (Live)", edition="Live", views=9000),
        k.UsdbHit(21, "", artist="Band", title="Halo", edition="", views=200),
    ]
    assert k.rank_hits(title_hits, k.SongRequest(raw="Halo", title="Halo"))[0].song_id == 21
