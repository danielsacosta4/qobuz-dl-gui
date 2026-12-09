"""The Search tab's everyday behaviour: results, filters, hiding, the details panel, artist pages."""
from PySide6.QtCore import Qt

from qobuz_gui import doctor, library, prefs, rows
from qobuz_gui.jobs import Job

from .conftest import album, settle, wait_for

BAND = [album("1", "First", 1990, hires=True), album("2", "Second", 1993), album("3", "Third EP", 1997, "ep"),
        album("5", "Live in Tokyo", 1999, "live"), album("6", "Second", 1993, explicit=True)]


def shown(win):
    t = win.search.table
    return [t.item(r, 1).text() for r in range(t.rowCount())]


def search_window(make_window, safe=False):
    win, q = make_window(safe=safe)
    win.index = library.LibraryIndex.from_navidrome([{"name": "First", "artist": "Band"}], None)
    win.tabs.setCurrentWidget(win.search)
    return win, q


def test_results_columns_and_have_mark(make_window):
    win, _q = search_window(make_window)
    win.search.show(BAND, "albums", "Albums for “band”")
    t = win.search.table
    rows = {t.item(r, 1).text() + "|" + t.item(r, 6).text(): r for r in range(t.rowCount())}
    assert "Second|Clean" not in rows and "Second|E" in rows        # Prefer explicit hides the clean twin
    first = rows["First|Clean"]
    assert t.item(first, 9).text() == "✔" and t.item(first, 8).text().startswith("Hi-Res")
    assert t.item(first, 7).text() == "1990" and t.item(first, 2).text() == "Band"
    assert win.search.count_label.text().startswith("4 shown") and "1 hidden by filters" in win.search.count_label.text()

    win.search.prefer_explicit.setChecked(False)
    assert shown(win).count("Second") == 2


def test_type_filters(make_window):
    win, _q = search_window(make_window)
    win.search.show(BAND, "albums", "Albums")
    assert "Live in Tokyo" in shown(win)
    win.search.type_boxes["Live album"].setChecked(False)
    assert "Live in Tokyo" not in shown(win) and "First" in shown(win)
    win.search.type_boxes["Live album"].setChecked(True)
    assert "Live in Tokyo" in shown(win)


def test_delete_hides_and_brings_back(make_window):
    win, _q = search_window(make_window)
    s = win.search
    s.show(BAND, "albums", "Albums")
    row = shown(win).index("Live in Tokyo")
    s.table.selectRow(row)
    s.hide_selected()
    assert "Live in Tokyo" not in shown(win) and prefs.get_json(prefs.HIDDEN_RELEASES) == ["5"]
    s.show_hidden.setChecked(True)
    assert "Live in Tokyo" in shown(win)
    s.table.selectRow(shown(win).index("Live in Tokyo"))
    s.hide_selected()                                                # all selected are hidden: Delete shows them again
    assert not prefs.get_json(prefs.HIDDEN_RELEASES)


def test_details_panel_and_selection_summary(make_window):
    win, q = search_window(make_window)                             # Safe mode off: details load on selection
    s = win.search
    s.show(BAND, "albums", "Albums")
    s.table.selectRow(shown(win).index("First"))
    assert wait_for(lambda: "Track One" in s.details.toPlainText(), 5)
    assert ("album", "1", True) in q.calls and s.btn_detail_dl.isEnabled()
    n = len(q.calls)
    s.table.selectRow(shown(win).index("Live in Tokyo"))
    assert wait_for(lambda: ("album", "5", True) in q.calls, 5)
    s.table.selectRow(shown(win).index("First"))                    # seen before: no second request
    settle(0.8)
    assert len([c for c in q.calls if c == ("album", "1", True)]) == 1 and len(q.calls) == n + 1

    s.table.selectAll()
    assert wait_for(lambda: "4 selected" in s.details.toPlainText(), 5)
    text = s.details.toPlainText()
    assert "1 in Hi-Res" in text and "1 already in your library" in text and not s.btn_detail_dl.isEnabled()

    s._download_detail_album()                                       # several selected: nothing happens
    assert win.queued == []
    s.table.selectRow(shown(win).index("First"))
    settle(0.7)
    s._download_detail_album()
    assert win.queued == [(["https://play.qobuz.com/album/1"], "Band — First")]


def test_download_copy_and_double_click(make_window, qapp):
    win, _q = search_window(make_window)
    s = win.search
    s.show(BAND, "albums", "Albums")
    s.table.selectAll()
    s.copy_selected()
    assert qapp.clipboard().text().count("https://play.qobuz.com/album/") == 4
    s.download_selected()
    assert len(win.queued) == 4 and win.queued[0][0][0].startswith("https://play.qobuz.com/album/")
    win.queued.clear()
    s.table.clearSelection()
    s.download_selected()
    assert win.queued == [] and "Select one or more rows" in win.status_label.text()


def test_artist_page_counts_studio_albums_and_goes_back(make_window):
    win, q = search_window(make_window)
    s = win.search
    s.show([{"id": 7, "name": "Band", "albums_count": 5}], "artists", "Artists for “band”")
    assert not s.studio_seg.isVisible() and not s.btn_discog.isVisible()
    q.albums_by_artist[7] = BAND
    s._double_clicked(0, 0)                                          # double-click an artist: browse their releases
    assert wait_for(lambda: s.btn_discog.isVisible(), 5)
    assert ("artist_albums", 7, True) in q.calls
    assert ">Band<" in s.heading.text() and "1 of 2" in s.heading.text()   # First owned, Second not
    assert s.btn_back.isEnabled() and s.studio_seg.isVisible()
    s.back()
    assert shown(win) == ["Band"] and not s.btn_discog.isVisible()


# ---- the Covers view ----------------------------------------------------------------------------------------
def tiles(win):
    c = win.search.tiles.canvas
    return [c.entries[i] for i in c.order]


def test_album_results_show_as_covers_grouped_by_type(make_window):
    win, _q = search_window(make_window)
    s = win.search
    s.show(BAND, "albums", "Albums for “band”")
    assert s.views.currentWidget() is s.tiles                         # covers are the default for albums
    c = s.tiles.canvas
    assert [(g, [c.entries[i]["title"] for i in ids]) for g, ids in c._groups] == [
        ("Studio album", ["First", "Second"]), ("Live album", ["Live in Tokyo"]), ("EP", ["Third EP"])]
    by_title = {e["title"]: e for e in tiles(win)}
    assert by_title["First"]["owned"] is True and by_title["Second"]["owned"] is False    # greyed when not owned
    assert by_title["First"]["caption"] == "Band · 1990"                                  # quality is on the cover
    assert (by_title["First"]["badge"], by_title["First"]["hires"]) == ("24/96", True)
    assert (by_title["Second"]["badge"], by_title["Second"]["hires"]) == ("16/44.1", False)   # CD quality shows too
    assert "Hi-Res 24-bit / 96 kHz" in by_title["First"]["tip"]

    s.order_box.setCurrentIndex(s.order_box.findData("newest"))
    s._view_chosen()
    assert [e["title"] for e in tiles(win)][:2] == ["Second", "First"]

    s.show([{"id": 7, "name": "Band", "albums_count": 5}], "artists", "Artists")          # not albums: the list
    assert s.views.currentWidget() is s.table and not s.view_box.isEnabled()


def test_ticking_covers_selects_them_for_download(make_window):
    win, q = search_window(make_window)
    s = win.search
    s.show(BAND, "albums", "Albums")
    c = s.tiles.canvas
    ids = {c.entries[i]["title"]: i for i in c.order}
    assert s.btn_queue.text() == "Download selected"
    c.picked.emit(ids["Second"], True)                                # the tick box
    c.picked.emit(ids["Third EP"], True)
    assert c.selected == {ids["Second"], ids["Third EP"]} and s.btn_queue.text() == "Download 2 albums"
    c.picked.emit(ids["Third EP"], True)                              # untick
    assert s.btn_queue.text() == "Download 1 album"
    s.download_selected()
    assert [title for _srcs, title in win.queued] == ["Band — Second"]

    c.picked.emit(ids["Live in Tokyo"], False)                        # a plain click: only this one
    assert c.selected == {ids["Live in Tokyo"]}
    c.ranged.emit(ids["Third EP"])                                    # shift-click: the range in reading order
    assert {c.entries[i]["title"] for i in c.selected} == {"Live in Tokyo", "Third EP"}
    c.opened.emit(ids["First"])                                       # double-click downloads the selection
    assert len(win.queued) == 3
    assert q.calls == []                                              # none of this asks Qobuz anything


def test_view_choice_is_remembered_and_list_still_works(make_window):
    win, _q = search_window(make_window)
    s = win.search
    s.show(BAND, "albums", "Albums")
    s.view_box.setCurrentIndex(s.view_box.findData("list"))
    s._view_chosen()
    assert s.views.currentWidget() is s.table and prefs.get_str("search_view") == "list"
    s.table.selectRow(shown(win).index("First"))
    assert s.btn_queue.text() == "Download 1 album"
    s.show(BAND, "albums", "Albums again")
    assert s.views.currentWidget() is s.table


# ---- the new look of the Search page ------------------------------------------------------------------------
def test_before_the_first_search_the_page_says_what_to_do(make_window):
    win, q = search_window(make_window)
    s = win.search
    assert s.views.currentWidget() is s.empty and "Find music" in s.empty.text()
    assert s.head.isHidden() and not s.details_panel.isVisible() and not s.btn_queue.isEnabled()
    assert s.kind_tabs["artists"].isChecked() and q.calls == []          # artists first: how you search


def test_the_result_tabs_choose_what_to_search_for(make_window):
    win, q = search_window(make_window)
    s = win.search
    s.kind_tabs["albums"].click()                                     # nothing typed yet: no request
    assert s.kind.currentData() == "albums" and q.calls == []
    s.query.setText("band")
    s.kind_tabs["tracks"].click()                                     # something typed: search again as tracks
    assert wait_for(lambda: any(c[:2] == ("search", "tracks") for c in q.calls), 5)
    assert s.kind_tabs["tracks"].isChecked() and not s.kind_tabs["albums"].isChecked()


def test_type_buttons_show_counts_and_filter(make_window):
    win, _q = search_window(make_window)
    s = win.search
    s.show(BAND, "albums", "Albums")
    live = s.type_boxes["Live album"]
    assert live.isVisible() and live.text().endswith("1") and s.type_boxes["Studio album"].text().endswith("2")
    assert not s.type_boxes["Soundtrack"].isVisible()                 # nothing of that type: no button
    live.click()
    assert "Live in Tokyo" not in shown(win) and live.isVisible()      # switched off: still there to switch on
    live.click()
    assert "Live in Tokyo" in shown(win)


def test_view_menu_holds_the_rarely_changed_filters(make_window):
    win, _q = search_window(make_window)
    s = win.search
    s.show(BAND, "albums", "Albums")
    explicit = s.filter_actions[s.prefer_explicit]
    assert explicit.isChecked() and shown(win).count("Second") == 1
    explicit.trigger()                                                # untick in the menu
    assert not s.prefer_explicit.isChecked() and shown(win).count("Second") == 2
    s.view_actions["list"].trigger()
    assert s.views.currentWidget() is s.table and not s.order_seg.isVisible()
    s.view_actions["covers"].trigger()
    assert s.views.currentWidget() is s.tiles and s.order_seg.isVisible()
    s.order_buttons["newest"].click()
    assert s.order_box.currentData() == "newest" and prefs.get_str("search_order") == "newest"


def test_details_open_with_a_selection_and_can_be_closed(make_window):
    win, _q = search_window(make_window)
    s = win.search
    s.show(BAND, "albums", "Albums")
    s.view_actions["list"].trigger()
    assert not s.details_panel.isVisible()
    s.table.selectRow(0)
    assert s.details_panel.isVisible() and s.btn_queue.isEnabled()
    s.btn_close_details.click()
    assert not s.details_panel.isVisible()
    s.table.clearSelection()
    s.table.selectRow(1)                                              # a new pick opens them again
    assert s.details_panel.isVisible()


def test_when_filters_hide_everything_the_page_says_so(make_window):
    win, _q = search_window(make_window)
    s = win.search
    s.show(BAND, "albums", "Albums")
    for cb in s.type_boxes.values():
        cb.setChecked(False)
    assert s.views.currentWidget() is s.empty and "filtered out" in s.empty.text()
    s.show([], "albums", "Albums for “zzz”")
    assert "Nothing found" in s.empty.text()


# ---- the download queue on the covers, and the artist list ---------------------------------------------------
def test_covers_show_what_is_waiting_downloading_and_downloaded(make_window):
    win, q = search_window(make_window)
    s = win.search
    s.show(BAND, "albums", "Albums")
    runner = win.runner
    waiting = Job("Band — Second", ["dl", "https://play.qobuz.com/album/6"])
    running = Job("Band — Third EP", ["dl", "https://play.qobuz.com/album/3"], status="running", percent=40)
    done = Job("Band — Live in Tokyo", ["dl", "somewhere else"], status="done")   # found by its title
    runner.jobs.extend([waiting, running, done])
    runner.queueChanged.emit()
    by_title = {e["title"]: e for e in tiles(win)}
    assert by_title["Second"]["job"] == "queued" and by_title["Second"]["caption"] == "Band · 1993 · Waiting"
    assert by_title["Third EP"]["job"] == "running" and by_title["Third EP"]["percent"] == 40
    assert by_title["Third EP"]["caption"].endswith("Downloading 40%")
    assert by_title["Live in Tokyo"]["caption"].endswith("Downloaded") and by_title["First"]["job"] == ""

    running.percent = 75                                              # progress: the caption follows
    runner.progress.emit(75, "track 3")
    assert by_title["Third EP"]["caption"].endswith("Downloading 75%") and by_title["Third EP"]["percent"] == 75
    waiting.status = "stopped"                                        # taken off the queue: no mark
    runner.jobChanged.emit(waiting)
    assert by_title["Second"]["job"] == "" and by_title["Second"]["caption"] == "Band · 1993"

    s.show(BAND, "albums", "Albums again")                            # a new list picks the queue up at once
    assert {e["title"]: e["job"] for e in tiles(win)}["Third EP"] == "running"
    assert q.calls == []                                              # nothing here asks Qobuz
    runner.jobs.clear()


def test_artist_list_shows_pictures_releases_and_what_you_have(make_window):
    win, q = search_window(make_window)
    s = win.search
    win.health.completion = [doctor.ArtistCompletion(
        artist="Band", owned=1, total=3, verified=True,
        missing=[{"title": "Second", "url": "https://play.qobuz.com/album/2"}, {"title": "Third", "url": ""}])]
    win.index.artists["solo"] = ["album"]                             # in the library, not counted by a check
    s.show([{"id": 7, "name": "Band", "albums_count": 5}, {"id": 8, "name": "Solo", "albums_count": 1},
            {"id": 9, "name": "Stranger"}], "artists", "Artists for “band”")
    t = s.table
    assert not t.horizontalHeader().isVisible()
    assert [c for c in range(t.columnCount()) if not t.isColumnHidden(c)] == [1, 3, 9]
    by_name = {t.item(r, 1).text(): r for r in range(t.rowCount())}
    band, solo, stranger = by_name["Band"], by_name["Solo"], by_name["Stranger"]
    assert t.item(band, 1).data(rows.BOLD) and t.item(band, 1).data(Qt.DecorationRole) is not None   # letter tile
    assert [t.item(r, 3).text() for r in (band, solo, stranger)] == ["5 releases", "1 release", ""]
    have = t.item(band, 9)
    assert have.data(rows.BAR) == (1, 0, 3) and have.data(rows.AFTER) == "1 of 3 studio albums in your library"
    assert t.item(solo, 9).text() == "In your library" and t.item(solo, 9).data(rows.DOT) == "ok"
    assert t.item(stranger, 9).text() == "" and not t.item(stranger, 9).data(rows.BAR)
    assert s.count_label.text() == "3 artists"

    win.runner.jobs.append(Job("Band — Second", ["dl", "https://play.qobuz.com/album/2"]))
    win.runner.queueChanged.emit()                                    # a missing album queued: a blue segment
    assert t.item(band, 9).data(rows.BAR) == (1, 1, 3)
    win.runner.jobs.clear()

    s.show(BAND, "albums", "Albums")                                  # other results keep every column
    s.view_actions["list"].trigger()
    assert t.horizontalHeader().isVisible() and not any(t.isColumnHidden(c) for c in range(t.columnCount()))
    assert q.calls == []


def test_likely_unofficial_stands_out_and_other_artists_records_say_whose(make_window):
    win, q = search_window(make_window)
    s = win.search
    s.official_only.setChecked(False)                                 # show everything on the artist page
    q.albums_by_artist[7] = [album("1", "First", 1990), album("8", "BBC Radio Sessions", 1994),
                             album("9", "Sign Your Name", 2001, artist="Twisted Society", artist_id=9)]
    s.show([{"id": 7, "name": "Band", "albums_count": 3}], "artists", "Artists")
    s._double_clicked(0, 0)
    assert wait_for(lambda: s.btn_discog.isVisible(), 5)
    by_title = {e["title"]: e for e in tiles(win)}
    radio, other = by_title["BBC Radio Sessions"], by_title["Sign Your Name"]
    assert radio["flag"] == "Unofficial?" and "Unofficial" not in radio["caption"]   # a mark on the cover
    assert "guess" in radio["tip"]
    assert other["flag"] == "" and "By Twisted Society" in other["caption"]              # not a bootleg, just not theirs
    assert by_title["First"]["flag"] == ""


def test_selected_tabs_have_room_for_their_bold_text(make_window):
    from PySide6.QtGui import QFont, QFontMetrics
    win, _q = make_window()
    top = win.topbar
    top.set_downloads(13)
    b = top.buttons["downloads"]
    bold = QFont(b.font())
    bold.setWeight(QFont.DemiBold)
    assert b.sizeHint().width() >= QFontMetrics(bold).horizontalAdvance(b.text()) + 20
