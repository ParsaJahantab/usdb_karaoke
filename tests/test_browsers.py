"""Browser discovery on every OS, Firefox profiles, cookie detection."""
import argparse
import sqlite3
from pathlib import Path

import karaoke_downloader as k


def ns(**over):
    return argparse.Namespace(**{"browser_binary": None, "browser_data": None, "browser_profile": None, **over})


def test_browser_table_for_each_os(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "/win/Local")
    monkeypatch.setenv("APPDATA", "/win/Roaming")
    monkeypatch.setenv("PROGRAMFILES", "/win/Program Files")
    for platform, chrome_bin, firefox_data in (
            ("win32", "Google", "Mozilla"),
            ("darwin", "Google Chrome.app", "Library/Application Support/Firefox"),
            ("linux", "google-chrome", "firefox")):
        monkeypatch.setattr(k.sys, "platform", platform)
        table = k._browser_table()
        assert set(table) == {"brave", "chrome", "chromium", "edge", "vivaldi", "firefox"}
        assert any(chrome_bin in b for b in table["chrome"].binaries)
        assert any(firefox_data in str(d) for d in table["firefox"].data_dirs)
        assert table["firefox"].family == "firefox" and table["edge"].family == "chromium"


def _profiles(data: Path, with_installs: bool):
    for name in ("abc.default", "xyz.default-release"):
        (data / name).mkdir(parents=True)
    (data / "profiles.ini").write_text(
        "[Profile1]\nName=default\nIsRelative=1\nPath=abc.default\n\n"
        "[Profile0]\nName=default-release\nIsRelative=1\nPath=xyz.default-release\nDefault=1\n")
    if with_installs:
        (data / "installs.ini").write_text("[308046B0AF4A39CB]\nDefault=abc.default\nLocked=1\n")


def test_firefox_profile_choice(tmp_path):
    _profiles(tmp_path / "a", with_installs=False)
    assert k.firefox_profile(tmp_path / "a", None).name == "xyz.default-release"
    _profiles(tmp_path / "b", with_installs=True)
    assert k.firefox_profile(tmp_path / "b", None).name == "abc.default"      # installs.ini wins
    assert k.firefox_profile(tmp_path / "b", "default-release").name == "xyz.default-release"
    assert k.firefox_profile(tmp_path / "b", "nope") is None


def _cookie_db(path: Path, firefox: bool, host: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    table, col = ("moz_cookies", "host") if firefox else ("cookies", "host_key")
    con.execute(f"CREATE TABLE {table} ({col} TEXT, name TEXT)")
    con.execute(f"INSERT INTO {table} VALUES (?, 'PHPSESSID')", (host,))
    con.commit()
    con.close()


def test_resolve_browser_and_cookie_detection(tmp_path, monkeypatch):
    data = tmp_path / "chrome-data"
    _cookie_db(data / "Default" / "Network" / "Cookies", firefox=False, host="usdb.animux.de")
    binary = tmp_path / "chrome"
    binary.write_text("")
    setup = k.resolve_browser("chrome", ns(browser_binary=str(binary), browser_data=data))
    assert setup.cookie_db.name == "Cookies" and k.has_usdb_cookie(setup)
    assert setup.selenium_dir != setup.data_dir

    ff = tmp_path / "ff"
    _profiles(ff, with_installs=False)
    _cookie_db(ff / "xyz.default-release" / "cookies.sqlite", firefox=True, host="example.com")
    ffbin = tmp_path / "firefox"
    ffbin.write_text("")
    fsetup = k.resolve_browser("firefox", ns(browser_binary=str(ffbin), browser_data=ff))
    assert fsetup.profile_dir.name == "xyz.default-release" and not k.has_usdb_cookie(fsetup)

    assert k.resolve_browser("chrome", ns(browser_binary=str(tmp_path / "missing"), browser_data=data)) is None


def test_prepare_profile_copies_only_cookies(tmp_path, monkeypatch):
    monkeypatch.setattr(k, "cache_root", lambda: tmp_path / "cache")
    data = tmp_path / "data"
    _cookie_db(data / "Default" / "Cookies", firefox=False, host="usdb.animux.de")
    (data / "Default" / "History").write_text("private")
    (data / "Local State").write_text("{}")
    binary = tmp_path / "brave"
    binary.write_text("")
    setup = k.resolve_browser("brave", ns(browser_binary=str(binary), browser_data=data))
    k.prepare_profile(setup)
    copy = setup.selenium_dir
    assert (copy / "Default" / "Cookies").exists() and (copy / "Local State").exists()
    assert not (copy / "Default" / "History").exists()
