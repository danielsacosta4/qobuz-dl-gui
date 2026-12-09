from PySide6.QtWidgets import QPushButton

from qobuz_gui import deezer, navidrome, prefs, rows

from .conftest import album, settle, wait_for

ALBUMS = [{"name": "Arrival", "artist": "ABBA", "artistId": "n1"},
          {"name": "Harvest", "artist": "Neil Young", "artistId": "n2"},
          {"name": "Kid A", "artist": "Radiohead", "artistId": "n3"}]
SIMILAR = {"n1": ["Roxette", "Ace of Base"], "n2": ["Crosby, Stills & Nash", "Roxette"],
           "n3": ["Thom Yorke", "Atoms for Peace", "Roxette"]}


class FakeNavidrome:
    asked = []

    def all_albums(self):
        return ALBUMS

    def album_list(self, kind, limit=200):
        return [{"artist": "Radiohead", "playCount": 90}, {"artist": "ABBA", "playCount": 5}] if kind == "frequent" else []

    def artist_info(self, aid, count=20):
        FakeNavidrome.asked.append(aid)
        return {"artistInfo2": {"similarArtist": [{"name": n} for n in SIMILAR[aid]]}}


def discover_window(make_window, env):
    FakeNavidrome.asked = []
    env.monkeypatch.setattr(navidrome, "configured", lambda: True)
    env.monkeypatch.setattr(navidrome.Navidrome, "from_settings", classmethod(lambda cls: FakeNavidrome()))
    win, q = make_window(safe=False)
    q.calls.clear()
    win.tabs.setCurrentWidget(win.discover)
    win.discover.find()
    assert wait_for(lambda: not win.discover.busy() and win.discover.rows, 10), win.discover.info.text()
    return win, q


def test_finding_suggestions_uses_navidrome_only(make_window, env):
    win, q = discover_window(make_window, env)
    rows = win.discover.rows
    assert q.calls == []                                               # zero Qobuz contact
    assert rows[0]["name"] == "Roxette" and rows[0]["because"][0] == "Radiohead"
    assert {r["name"] for r in rows} == {"Roxette", "Ace of Base", "Crosby, Stills & Nash", "Thom Yorke", "Atoms for Peace"}
    assert FakeNavidrome.asked[0] == "n3"                              # your most played artist is asked first


def test_only_the_buttons_contact_qobuz(make_window, env):
    win, q = discover_window(make_window, env)
    d = win.discover
    q.albums_by_artist[7] = [album("alb1", "Latest", 2025), album("old1", "Old", 1990)]
    d.table.selectRow(0)
    settle(0.1)
    searched = []
    win.search.search = lambda: searched.append(win.search.query.text())
    d._browse()
    settle(0.1)
    assert searched == ["Roxette"] and q.calls == []                   # the search itself is one request you started
    d._download()
    assert wait_for(lambda: win.queued, 5)
    assert win.queued == [(["https://play.qobuz.com/album/alb1"], "Band — Latest")]
    assert [c[0] for c in q.calls] == ["search", "artist_albums"] and all(c[-1] is True for c in q.calls)


def test_dismiss_and_restore(make_window, env):
    win, _q = discover_window(make_window, env)
    d = win.discover
    d.table.selectRow(0)
    d._dismiss()
    assert prefs.get_json(prefs.DISCOVER_DISMISSED) == ["roxette"] and d.table.rowCount() == 4
    assert win.strip.labels() == ["Search", "Discover"] and win.strip._counts["discover"] == 4
    d.show_dismissed.setChecked(True)
    d.table.selectRow(0)
    d._dismiss()
    assert not prefs.get_json(prefs.DISCOVER_DISMISSED)


def fake_related(table):
    asked = []

    def related(name, limit=25):
        asked.append(name)
        return [{"id": f"dz{n}", "name": n, "image": "", "fans": 1500, "albums_count": 2} for n in table.get(name, [])]
    related.asked = asked
    return related


def test_discover_works_in_safe_mode_and_asks_qobuz_nothing(make_window, env):
    related = fake_related({"Radiohead": ["Portishead"], "ABBA": ["Roxette"]})
    env.monkeypatch.setattr(deezer, "related", related)
    env.monkeypatch.setattr(navidrome, "configured", lambda: True)
    env.monkeypatch.setattr(navidrome.Navidrome, "from_settings", classmethod(lambda cls: FakeNavidrome()))
    win, q = make_window()                                                   # Safe mode on
    win.go_page("discover")
    win.discover.btn_find.click()
    assert wait_for(lambda: not win.discover.busy() and win.discover.rows, 10), win.discover.info.text()
    names = [r["name"] for r in win.discover.rows]
    assert names[0] == "Roxette" and "Portishead" in names and related.asked  # Navidrome and Deezer together
    assert "Navidrome and Deezer" in win.discover.info.text()
    assert q.calls == []


def test_artists_like_anyone_then_back(make_window, env):
    related = fake_related({"Portishead": ["Massive Attack", "ABBA", "Tricky"], "Tricky": ["Martina Topley-Bird"]})
    env.monkeypatch.setattr(deezer, "related", related)
    win, q = discover_window(make_window, env)
    d = win.discover
    mine = len(d.rows)
    d.like_box.setText("Portishead")
    d.like_box.returnPressed.emit()
    assert wait_for(lambda: not d.busy() and d.like_name == "Portishead", 10), d.info.text()
    assert [r["name"] for r in d.rows] == ["Massive Attack", "Tricky"]       # ABBA is yours: left out
    assert d.btn_back.isVisible() and d.table.isColumnHidden(3) and "like Portishead" in d.info.text()
    assert d.table.item(0, 1).data(rows.SUB) == "1K fans on Deezer"
    d.table.selectRow(1)
    settle(0.1)
    buttons = d.table.cellWidget(1, 4).findChildren(QPushButton)
    assert [b.text() for b in buttons] == ["More like this", "Search on Qobuz", "Download latest album"]
    buttons[0].click()                                                      # hop on to the next artist
    assert wait_for(lambda: not d.busy() and d.like_name == "Tricky", 10)
    assert [r["name"] for r in d.rows] == ["Martina Topley-Bird"]
    d.btn_back.click()
    assert d.like_name is None and len(d.rows) == mine and not d.btn_back.isVisible()
    assert q.calls == []


def test_similar_artists_button_on_an_artist_page(make_window, env):
    related = fake_related({"Band": ["Other Band"]})
    env.monkeypatch.setattr(deezer, "related", related)
    win, q = make_window()
    q.albums_by_artist[7] = [album("a1", "First", 2001)]
    win.search.browse_artist(7, "Band")
    assert wait_for(lambda: win.search.btn_similar.isVisible(), 5)
    win.search.btn_similar.click()
    assert wait_for(lambda: win.current_page() == "discover" and not win.discover.busy()
                    and win.discover.like_name == "Band", 10)
    assert [r["name"] for r in win.discover.rows] == ["Other Band"]
    assert [c[0] for c in q.calls] == ["artist_albums"]                      # only the artist page you opened


def test_without_navidrome_the_library_folder_is_the_start(make_window, env):
    for artist in ("A/Air", "P/Portishead"):
        (env.lib / artist / "Album").mkdir(parents=True)
    related = fake_related({"Air": ["Phoenix"], "Portishead": ["Air", "Tricky"]})
    env.monkeypatch.setattr(deezer, "related", related)
    win, q = make_window()
    win.discover.find()
    assert wait_for(lambda: not win.discover.busy() and win.discover.rows, 10), win.discover.empty.text()
    assert {r["name"] for r in win.discover.rows} == {"Phoenix", "Tricky"} and "from Deezer" in win.discover.info.text()
    assert q.calls == []


def test_nothing_set_up_says_what_to_do(make_window, env):
    prefs.set_value(prefs.LIBRARY_DIR, "")
    win, _q = make_window()
    win.discover.find()
    assert "Settings" in win.discover.empty.text() and not win.discover.busy() and not win.discover.rows
