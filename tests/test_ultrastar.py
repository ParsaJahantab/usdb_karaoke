"""UltraStar .txt handling: cleanup, '~' removal, headers, lyrics text, timing."""
import karaoke_downloader as k
from conftest import make_txt


def notes_of(txt):
    return [m for line in txt.split("\n") if (m := k.NOTE_RE.match(line))]


def test_clean_txt_repairs_mojibake_and_adds_end_marker():
    broken = "#ARTIST:Die Ã„rzte\n#TITLE:SchÃ¶n\n: 0 1 0 Ã¼ber\n"
    txt, fixes = k.clean_txt("﻿" + broken.replace("\n", "\r\n"))
    assert "Die Ärzte" in txt and "Schön" in txt and "über" in txt
    assert txt.rstrip().endswith("E")
    assert any("accents" in f for f in fixes) and any("'E'" in f for f in fixes)


def test_clean_txt_removes_nul_and_keeps_good_text():
    txt, fixes = k.clean_txt("#TITLE:A\x00B\n: 0 1 0 x\nE\n")
    assert "\x00" not in txt and "AB" in txt and fixes == ["removed NUL characters"]


def test_remove_tildes_merges_held_notes_and_keeps_words():
    txt = "#TITLE:x\n: 0 4 0 Hel\n: 4 4 2 lo~\n: 8 4 4 ~\n: 12 2 0 ~s,\n- 16\n: 18 2 0 ~\n: 20 2 0 a\nE\n"
    out, changed = k.remove_tildes(txt)
    assert changed == 4 and "~" not in out
    lines = out.split("\n")
    assert ": 4 8 2 lo" in lines            # "lo~" + "~" merged: 4..12
    assert ": 12 2 0 s," in lines           # '~' stuck to letters is dropped
    assert ": 18 2 0 " in lines             # first note of a phrase: nothing to merge into
    assert k.lyrics_text(out) == k.lyrics_text(txt)


def test_remove_tildes_does_not_merge_across_duet_parts():
    txt = "#TITLE:x\nP1\n: 0 2 0 a\nP2\n: 2 2 0 ~\nE\n"
    out, _ = k.remove_tildes(txt)
    assert ": 0 2 0 a" in out.split("\n")  # not stretched into singer 2's note


def test_rewrite_media_headers_replaces_and_orders():
    txt = make_txt(extra_headers="#VERSION:1.1.0\n#AUDIO:x.mp3\n#BACKGROUND:nothing.jpg")
    out = k.rewrite_media_headers(txt, "s.mp3", "s.mp4", "s [CO].jpg", None)
    h = k.read_headers(out)
    assert h["MP3"] == "s.mp3" and h["AUDIO"] == "s.mp3" and h["VIDEO"] == "s.mp4"
    assert h["COVER"] == "s [CO].jpg" and "BACKGROUND" not in h
    assert out.count("#MP3:") == 1 and "v=abcdefghijk" not in out


def test_rewrite_media_headers_without_files_drops_dangling_links():
    h = k.read_headers(k.rewrite_media_headers(make_txt(), None, None))
    assert not {"MP3", "VIDEO", "COVER", "AUDIO"} & set(h)


def test_set_header_and_gap():
    txt = make_txt(gap=1234)
    assert k.gap_ms(txt) == 1234
    assert k.gap_ms(k.set_header(txt, "GAP", "2500")) == 2500
    added = k.set_header("#ARTIST:a\n#TITLE:b\n: 0 1 0 x\nE\n", "LANGUAGE", "German")
    assert added.split("\n")[2] == "#LANGUAGE:German"


def test_lyrics_end_seconds():
    txt = make_txt(gap=1000, bpm=300, notes=10, tildes=False)
    assert abs(k.lyrics_end_seconds(txt) - (1.0 + 51 * 60 / 1200)) < 1e-6  # last note: beat 47 + 4
    assert k.lyrics_end_seconds("#TITLE:x\nE\n") == 0.0


def test_lyrics_problems():
    good = k.remove_tildes(make_txt())[0]
    assert k.lyrics_problems(good, keep_tilde=False) == []
    assert "'~' markers" in k.lyrics_problems(make_txt(), keep_tilde=False)
    assert k.lyrics_problems(make_txt(), keep_tilde=True) == []
    bad = "#ARTIST:a\n#BPM:0\n: 0 1 0 x\n"
    problems = k.lyrics_problems(bad, keep_tilde=False)
    assert {"missing #TITLE or #ARTIST", "missing or invalid #BPM", "only 1 notes",
            "missing end marker 'E'"} <= set(problems)


def test_lyrics_text_lines_and_duets():
    txt = "#TITLE:x\nP1\n: 0 1 0 Hel\n: 1 1 0 lo \n: 2 1 0 you\n- 4\n: 5 1 0 there\nP2\n: 6 1 0 me\nE\n"
    assert k.lyrics_text(txt) == "[Singer 1]\nHello you\nthere\n\n[Singer 2]\nme"


def test_prepare_lyrics_and_safe_name():
    txt, fixes = k.prepare_lyrics(make_txt(), keep_tilde=False)
    assert "~" not in txt and any("removed '~'" in f for f in fixes)
    assert k.safe_name('AC/DC: "Back" <In> Black?.') == "ACDC Back In Black"
    assert k.safe_name("CON") == "_CON"
    assert k.safe_name("nul.txt") == "_nul.txt"
    long_dot = "A" * 149 + ".B"
    assert not k.safe_name(long_dot).endswith(".")


def test_clean_txt_repairs_uppercase_cp1252_and_mixed_lines():
    # Uppercase umlaut & Eszett without any lowercase trigger
    upper_only = "#ARTIST:Ã„RZTE\n#TITLE:GROÃŸ\n: 0 1 0 ÃœBER\nE\n"
    repaired, fixes = k.clean_txt(upper_only)
    assert "ÄRZTE" in repaired and "GROß" in repaired and "ÜBER" in repaired
    assert any("accents" in f for f in fixes)

    # Mixed file: line 1 already valid UTF-8 with non-cp1252 emoji/char, line 2 has mojibake
    mixed = "#ARTIST:♫ Band\n#TITLE:SchÃ¶n\n: 0 1 0 hi\nE\n"
    repaired_m, fixes_m = k.clean_txt(mixed)
    assert "♫ Band" in repaired_m and "Schön" in repaired_m
    assert any("accents" in f for f in fixes_m)


def test_remove_tildes_overlapping_notes_stay_positive():
    txt = "#TITLE:x\n: 10 8 0 hey\n: 8 2 0 ~\nE\n"
    out, changed = k.remove_tildes(txt)
    assert changed == 1 and ": 10 8 0 hey" in out.split("\n")
    assert all(int(m.group(3)) > 0 for m in notes_of(out))
