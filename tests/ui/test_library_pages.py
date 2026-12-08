"""The Library place: Ready to send, Missing albums, Problems and History (0.15.0)."""

import os
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QInputDialog

from qobuz_gui import config, doctor, history, rows, safeio
from qobuz_gui.jobs import Job
from qobuz_gui.library_tab import C_DEST, C_NOTE

from .conftest import settle, wait_for


def stage(env, rel, tracks=2):
    folder = env.staging / rel
    folder.mkdir(parents=True)
    for n in range(1, tracks + 1):
        (folder / f"0{n}. Track.flac").write_bytes(os.urandom(2048))
    return folder


def row_of(lib, name):
    return next(r for r, a in enumerate(lib.albums) if a.name == name)


# ---- Ready to send ---------------------------------------------------------------------------------------------
def test_ready_to_send_shows_each_album_with_its_place_and_a_choice_when_the_library_has_it(make_window, env):
    stage(env, "New Band/Fresh Album")
    stage(env, "ABBA/Arrival", tracks=3)
    (env.lib / "A" / "ABBA" / "Arrival [FLAC 16]").mkdir(parents=True)       # another copy is already there
    win, q = make_window()
    lib = win.library
    assert wait_for(lambda: len(lib.albums) == 2)
    settle(0.2)
    win.go_page("library")
    fresh, arrival = row_of(lib, "Fresh Album"), row_of(lib, "Arrival")
    assert lib.table.item(fresh, C_DEST).text() == "N / New Band"
    assert lib.table.item(fresh, C_NOTE).text() == "New artist"
    buttons = lib.choice_buttons(arrival)                                  # Replace / Keep both / Don't send
    assert set(buttons) == {"replace", "keep", "skip"} and buttons["replace"].isChecked()
    assert lib.choice_buttons(fresh) is None
    assert lib.btn_send.text() == "Send 2 albums to the library…"
    assert win.strip.buttons["library"].text() == "Ready to send  2"     # the count beside the page name

    buttons["skip"].click()                                                # Don't send
    assert lib.albums[arrival].action == "skip"
    assert lib.btn_send.text() == "Send 1 album to the library…"
    seen = []
    env.monkeypatch.setattr(history, "preview", lambda parent, title, plans, footer="": seen.append((title, plans)))
    lib.send()
    assert seen and seen[0][0] == "Send 1 album to the library" and len(seen[0][1]) == 1
    assert q.calls == []


def test_change_artist_moves_the_album_to_another_folder(make_window, env):
    stage(env, "Unknown/Some Album")
    win, _q = make_window()
    lib = win.library
    assert wait_for(lambda: len(lib.albums) == 1)
    env.monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Zebra Band", True)))
    lib.table.selectRow(0)
    settle(0.1)
    assert lib.table.cellWidget(0, lib.table.columnCount() - 1) is not None   # Change artist… on the row
    lib.change_artist(0)
    assert lib.albums[0].artist == "Zebra Band"
    assert lib.table.item(0, C_DEST).text() == "Z / Zebra Band"
    assert lib.table.item(0, 1).data(rows.SUB) == "Zebra Band"


def test_ready_to_send_says_so_when_there_is_nothing_and_counts_the_bin(make_window, env):
    binned = env.lib / ".replaced-by-qobuz-dl-gui" / "B" / "Band" / "Old"
    binned.mkdir(parents=True)
    (binned / "01.flac").write_bytes(os.urandom(5000))
    win, _q = make_window()
    lib = win.library
    assert wait_for(lambda: lib.empty.isVisibleTo(lib))
    assert "Nothing to send" in lib.empty.text() and not lib.btn_send.isEnabled()
    assert lib.bin_label.text().startswith("1 replaced album is in the bin") and lib.btn_bin.isVisibleTo(lib)


def test_the_library_folder_moved_to_settings(make_window, env):
    win, _q = make_window()
    assert win.settings.library_dir.text() == str(env.lib)
    other = env.lib.parent / "Other"
    other.mkdir()
    win.settings.library_dir.setText(str(other))
    env.monkeypatch.setattr(config, "validate_formats", lambda formats: "")    # needs qobuz-dl itself
    win.settings.save()
    assert win.library.library_path() == str(other)


# ---- History -----------------------------------------------------------------------------------------------------
def test_history_lists_changes_by_day_and_undoes_one(make_window, env):
    safeio.mark_library(str(env.lib))
    src = stage(env, "Band/Album")
    plan = safeio.Plan("Send Band — Album", str(env.lib))
    plan.copy_tree(str(src), str(env.lib / "B" / "Band" / "Album"))
    plan.execute(history.journal())
    win, _q = make_window()
    win.go_page("history")
    page = win.history
    settle(0.1)
    assert page.table.item(0, 0).text() == "Today"                         # the day heading
    assert [page.table.item(1, c).text() for c in range(1, 4)] == ["Sent to the library", "Album", "Band"]
    page.table.selectRow(1)
    settle(0.1)
    box = page.table.cellWidget(1, 5)
    undo = next(b for b in box.findChildren(type(win.library.btn_send)) if b.text() == "Undo")
    undo.click()
    assert wait_for(lambda: page.table.item(1, 4) is not None and page.table.item(1, 4).text() == "Undone", 10)
    assert not (env.lib / "B" / "Band" / "Album").exists()


def test_history_describes_each_kind_of_change():
    d = history.describe_batch
    assert d("Send ABBA — Voyage") == ("Sent to the library", "Voyage", "ABBA")
    assert d("Keep one copy — Zero 7 — The Garden") == ("Moved the extra copies to the bin", "The Garden", "Zero 7")
    assert d("Move Thievery Corporation to T") == ("Moved to letter folder T", "The whole artist folder",
                                                    "Thievery Corporation")
    assert d("One album artist (Massive Attack) — Protection") == ("Wrote one album artist tag", "Protection",
                                                                   "Massive Attack")
    assert d("Empty replaced bin (3 albums)") == ("Emptied the bin", "3 albums", "")
    assert d("Something new") == ("Something new", "", "")
    import datetime
    today = datetime.date(2026, 12, 8)
    at = lambda days: datetime.datetime(2026, 12, 8 - days, 10, 0)              # noqa: E731
    assert [history.day_label(at(n), today) for n in (0, 1, 3)] == ["Today", "Yesterday", "5 December"]


# ---- Problems ----------------------------------------------------------------------------------------------------
ISSUES = [doctor.Issue(doctor.DUPLICATE, "Portishead", "Dummy", "2 copies"),
          doctor.Issue(doctor.LOCATION, "Boards of Canada", "Geogaddi", "Under G, belongs under B"),
          doctor.Issue(doctor.SPLIT, "Massive Attack", "Protection", "Shows as 2 albums")]


def test_problems_hide_and_show_again(make_window, env):
    win, q = make_window()
    h = win.health
    h._show_results(list(ISSUES), [], time.time())
    win.go_page("problems")
    assert h.table.rowCount() == 3 and win.strip.buttons["problems"].text() == "Problems  3"
    names = {h.table.item(r, 2).text(): r for r in range(3)}
    assert h.table.item(names["Dummy"], 1).text() == "More than one copy"            # no rule number
    assert h.table.item(names["Dummy"], 3).data(rows.SUB).startswith("Fix: move the extra copies")
    h.table.item(names["Dummy"], 0).setCheckState(Qt.Checked)
    h.table.item(names["Geogaddi"], 0).setCheckState(Qt.Checked)
    assert h.btn_fix.text() == "Fix 2 ticked"
    assert not h.btn_qobuz_problems.isEnabled() and h.safe_note.isVisibleTo(h.problems_bar)   # Safe mode

    h._hide([ISSUES[0]])
    assert h.table.rowCount() == 2 and win.strip.buttons["problems"].text() == "Problems  2"
    h.show_ignored.setChecked(True)
    assert h.table.rowCount() == 3
    hidden = next(r for r in range(3) if h.table.item(r, 2).text() == "Dummy")
    assert h.table.item(hidden, 1).text() == "More than one copy (hidden)"
    h._hide([ISSUES[0]], False)
    assert all("(hidden)" not in h.table.item(r, 1).text() for r in range(3))
    assert q.calls == []


# ---- Missing albums --------------------------------------------------------------------------------------------
def completions():
    C = doctor.ArtistCompletion
    return [C("Band", 1, 4, [{"title": "Second", "year": 1993, "url": "https://play.qobuz.com/album/2"},
                             {"title": "Third", "year": 1997, "url": ""},
                             {"title": "Fourth", "year": 2001, "url": "https://play.qobuz.com/album/4"}], True),
            C("Other", 2, 3, [{"title": "Last", "year": 2010, "url": "https://play.qobuz.com/album/9"}], True)]


def test_missing_albums_ticks_downloads_and_queue_state(make_window, env):
    win, q = make_window()
    h = win.health
    win.runner.jobs.append(Job("Band — Fourth", []))                       # already waiting in the queue
    h._show_results([], completions(), time.time())
    win.go_page("missing")
    assert win.strip.buttons["missing"].text() == "Missing albums  4"
    band = h.select_artist("Band")
    assert band.text(1) == "1 of 4"
    assert band.data(1, rows.BAR) == (1, 1, 4) and band.data(1, rows.AFTER) == "1 waiting"
    fourth = band.child(2)
    assert fourth.text(1) == "Waiting" and not fourth.flags() & Qt.ItemIsUserCheckable

    band.setCheckState(0, Qt.Checked)                                      # the artist ticks all of theirs
    assert [band.child(k).checkState(0) for k in range(2)] == [Qt.Checked, Qt.Checked]
    band.child(0).setCheckState(0, Qt.Unchecked)                           # one album: the artist is partly ticked
    assert band.checkState(0) == Qt.PartiallyChecked
    assert h.btn_get_missing.text() == "Download 1 album"
    assert h.art_summary.text() == "1 ticked, 1 Qobuz request"            # Third has no Qobuz link yet

    band.child(0).setCheckState(0, Qt.Checked)
    lookups = []
    env.monkeypatch.setattr(h, "_queue_missing", lambda entries: lookups.append(entries))
    h.btn_get_missing.click()
    assert [(a, m["title"]) for a, m in lookups[0]] == [("Band", "Second"), ("Band", "Third")]

    h.filter.setText("oth")                                                # filter by artist
    assert h.tree.topLevelItemCount() == 1 and h.tree.topLevelItem(0).text(0) == "Other"
    assert q.calls == []


def test_export_ticked_writes_only_the_ticked_albums(make_window, env, tmp_path):
    win, _q = make_window()
    h = win.health
    h._show_results([], completions(), time.time())
    band = h.select_artist("Band")
    band.child(1).setCheckState(0, Qt.Checked)
    out = tmp_path / "missing.csv"
    env.monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out), "")))
    h._export_missing()
    lines = out.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2 and lines[1].startswith("Band,Third,1997")


def test_open_artist_shows_the_artist_on_the_search_page(make_window, env):
    win, _q = make_window()
    h = win.health
    h._show_results([], completions(), time.time())
    asked = []
    env.monkeypatch.setattr(win.search, "search_artist", lambda name: asked.append(name))
    h.select_artist("Other")
    settle(0.1)
    box = h.tree.itemWidget(h.select_artist("Other"), 2)
    next(b for b in box.findChildren(type(win.library.btn_send)) if b.text() == "Open artist").click()
    assert asked == ["Other"] and win.current_page() == "search"
