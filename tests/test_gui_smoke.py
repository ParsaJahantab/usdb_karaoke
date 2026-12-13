"""Offscreen GUI tests: Warm Audio Studio themes, QPalette, queue, library, dialogs & safety."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402

import karaoke_downloader as k  # noqa: E402
from conftest import make_song  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def window(app, tmp_path):
    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    qs = QSettings("usdb_karaoke", "Karaoke Studio")
    qs.setValue("setup_done", True)
    qs.setValue("output", str(tmp_path / "library"))
    qs.sync()
    import karaoke_gui as g
    win = g.MainWindow()
    yield g, win
    win.close()


def test_queue_and_events(window):
    g, win = window
    d = win.download
    assert d.add_lines(["Queen - Bohemian Rhapsody", "usdb:abc", "Toto - Africa | usdb:2181"]) == 2
    assert d.add_lines(["Queen - Bohemian Rhapsody"]) == 0          # no duplicates
    row = d.rows["Queen - Bohemian Rhapsody"]
    d.on_event("song_state", {"song": row.raw, "state": "downloading", "detail": "x", "kind": "mp4"}, True)
    d.on_event("download_progress", {"song": row.raw, "fraction": 0.5, "speed": 2e6, "eta": 4}, True)
    assert row.state == "downloading" and 700 <= row.bar.value() <= 800
    d.on_event("song_done", {"song": row.raw, "state": "fail", "notes": ["not found on USDB"], "folder": "",
                             "action": "search_usdb", "hint": "x", "suggestions": [(1, "Queen - X")]}, True)
    assert row.state == "fail" and not row.action_btn.isHidden() and not row.suggest_btn.isHidden()

    # Moving a failed row preserves its failure state, action button, and suggestions
    d.move(row.raw, "bottom")
    moved = d.rows["Queen - Bohemian Rhapsody"]
    assert moved.state == "fail" and not moved.action_btn.isHidden() and not moved.suggest_btn.isHidden()

    d.replace(row.raw, "Queen - X | usdb:1")
    assert "Queen - X | usdb:1" in d.rows and "Queen - Bohemian Rhapsody" not in d.rows
    d.move("Toto - Africa | usdb:2181", "top")
    assert d.lines()[0] == "Toto - Africa | usdb:2181"
    assert d.pending() == ["Toto - Africa | usdb:2181", "Queen - X | usdb:1"]

    # Queue filtering & undo removal
    d.q_search.setText("Toto")
    assert not d.items["Toto - Africa | usdb:2181"].isHidden()
    assert d.items["Queen - X | usdb:1"].isHidden()
    d.q_search.clear()
    d.remove("Queen - X | usdb:1", allow_undo=True)
    assert "Queen - X | usdb:1" not in d.rows
    d._undo_remove()
    assert "Queen - X | usdb:1" in d.rows


def test_theme_switch_palette_and_args(window, app):
    g, win = window
    win.set_theme("light")
    assert g.C["BG"] == g.LIGHT["BG"]
    assert app.palette().color(QPalette.ColorRole.Window).name().lower() == g.LIGHT["BG"].lower()
    # Ensure legacy neon violet/pink hexes are completely gone from the stylesheet
    for legacy in ("#8b5cf6", "#ec4899", "139,92,246", "236,72,153"):
        assert legacy not in g.QSS.lower()

    # Repeated set_icon calls on the same widget deduplicate instead of leaking _THEMED
    before = len(g._THEMED)
    for _ in range(10):
        g.set_icon(win.download.start_btn, "play", "white")
    assert len(g._THEMED) <= before + 1

    win.set_theme("dark")
    assert app.palette().color(QPalette.ColorRole.Window).name().lower() == g.DARK["BG"].lower()

    # Settings -> build_args parity, including debug/verbose/force and auto browser profile guard
    win.settings.debug_snapshots.setChecked(True)
    win.settings.verbose_logs.setChecked(True)
    win.settings.force.setChecked(True)
    win.settings.profile.setText("Profile 1")
    args = win.build_args()
    assert args.jobs == 2 and args.covers and args.output.name == "library"
    assert args.debug is True and args.verbose is True and args.force is True
    assert args.browser == "auto" and args.browser_profile is None


def test_startup_respects_saved_light_theme(app, tmp_path):
    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(tmp_path / "light_settings"))
    qs = QSettings("usdb_karaoke", "Karaoke Studio")
    qs.setValue("setup_done", True)
    qs.setValue("theme", "light")
    qs.setValue("output", str(tmp_path / "library"))
    qs.sync()
    import karaoke_gui as g
    win = g.MainWindow()
    try:
        assert g.C["BG"] == g.LIGHT["BG"]
        assert app.palette().color(QPalette.ColorRole.Window).name().lower() == g.LIGHT["BG"].lower()
        assert win.quick_theme.checkedId() == 0
    finally:
        win.close()


def test_details_dialog_library_views_and_missing_txt_timing(window, media, tmp_path):
    g, win = window
    song = make_song(tmp_path / "library", media)
    win.library.refresh()
    # Toggle Grid <-> List views cleanly
    win.library.view_group.button(1).click()
    assert win.library._view_mode == "list" and str(song) in win.library._list_rows
    win.library.view_group.button(0).click()
    assert win.library._view_mode == "grid"

    dlg = g.SongDetailsDialog(win, song)
    assert "la di da" in dlg.findChild(QtWidgets.QPlainTextEdit).toPlainText()
    dlg.timing.spin.setValue(1500)
    dlg.timing._save()
    assert k.gap_ms((song / f"{song.name}.txt").read_text()) == 1500
    dlg.done(0)

    # TimingPanel handles a folder with no .txt without crashing
    empty_song = tmp_path / "library" / "Broken - Song"
    empty_song.mkdir()
    panel = g.TimingPanel(win, empty_song)
    assert not panel.has_txt and not panel.save_btn.isEnabled()


def test_check_job_recovers_from_unexpected_exception(tmp_path, monkeypatch):
    import karaoke_gui as g
    finished = []
    results = []
    def _boom(f, a, force=False):
        raise ValueError("bad")

    monkeypatch.setattr(k, "check_song_folder_cached", _boom)
    job = g.CheckJob([tmp_path], object(), force=True)
    job.result.connect(lambda fld, probs, meta: results.append((fld, probs)))
    job.finished.connect(lambda: finished.append(True))
    job.run()
    assert finished == [True]
    assert len(results) == 1 and results[0][1][0]["severity"] == "error"


def test_login_broker_isolation_and_toast_rapid_fire(window):
    g, win = window
    # UsdbWorker's LoginBroker is unaffected by global core.CANCEL from a stopped download
    k.CANCEL.set()
    try:
        search_broker = g.LoginBroker(respect_global_cancel=False)
        search_broker.login_request.connect(lambda *_: search_broker.answer_login(("browser", None)))
        assert search_broker.prompt("Brave", False, "") == ("browser", None)

        job_broker = g.LoginBroker(respect_global_cancel=True)
        assert job_broker.prompt("Brave", False, "") is None
    finally:
        k.CANCEL.clear()

    # Rapid-fire Toast messages during fade-out do not immediately hide the new message
    win._toast.show_message("First", "info", ms=50)
    win._toast._fade_out()
    win._toast.show_message("Second", "ok", ms=5000)
    win._toast._on_anim_finished()
    assert not win._toast.isHidden() and win._toast._msg.text() == "Second"
    assert not win._toast._fading_out


def test_all_dialogs_instantiate_cleanly(window, media, tmp_path, monkeypatch):
    g, win = window
    song = make_song(tmp_path / "library", media)
    monkeypatch.setattr(g, "run_async", lambda *a, **kw: None)
    dialogs = [
        g.ErrorDialog(win, "Boom", "Traceback..."),
        g.ErrorDialog(win, "Short error", ""),
        g.LoginDialog(win, "Brave", False, ""),
        g.LoginDialog(win, "Brave", True, "Invalid password"),
        g.PasteDialog(win),
        g.PlaylistDialog(win),
        g.UsdbSearchDialog(win),
        g.UsdbSearchDialog(win, pick_one=True),
        g.VideoPickerDialog(win, song),
        g.DiagnosticsDialog(win),
        g.SetupWizard(win),
        g.SongDetailsDialog(win, song),
    ]
    for dlg in dialogs:
        dlg.show()
        dlg.done(0)
