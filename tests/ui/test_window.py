from PySide6.QtGui import QShortcut

from qobuz_gui import prefs, qobuz_guard

from .conftest import settle


def tab_names(win):
    return [win.tabs.tabText(i) for i in range(win.tabs.count()) if win.tabs.isTabVisible(i)]


def test_window_opens_in_safe_mode_by_default(make_window):
    win, q = make_window()
    assert prefs.safe_mode() is True
    assert tab_names(win) == ["Search", "Download", "Library", "Library health", "Playlist sync", "Library tools",
                              "Discover", "Settings", "History"]            # Discover stays: it never asks Qobuz
    assert win.qobuz_label.text() == ""                                     # the usual state says nothing
    assert qobuz_guard.guard.budget == 0
    assert q.calls == []                                                    # opening the app asks Qobuz nothing


def test_discover_stays_whether_safe_mode_is_on_or_off(make_window):
    win, _q = make_window(safe=False)
    assert "Discover" in tab_names(win) and "Safe mode off" in win.qobuz_label.text()
    prefs.set_value(prefs.SAFE_MODE, True)
    win._apply_safe_mode()
    settle(0.1)
    assert "Discover" in tab_names(win) and win.qobuz_label.text() == ""


def test_keyboard_shortcuts_are_registered(make_window):
    win, _q = make_window()
    keys = {s.key().toString() for s in win.findChildren(QShortcut)}
    assert {"Ctrl+F", "Ctrl+D", "Del", "F5", "Ctrl+Q", "Ctrl+V", "Esc", "Ctrl+Return", "Ctrl+1", "Ctrl+4"} <= keys


def test_pasting_links_queues_them(make_window, qapp):
    win, _q = make_window()
    qapp.clipboard().setText("try https://play.qobuz.com/album/zz9 and https://open.qobuz.com/track/7")
    win.paste_links()
    assert win.queued == [(["https://play.qobuz.com/album/zz9", "https://open.qobuz.com/track/7"], None)]


# ---- the bar at the top and the strip of pages ------------------------------------------------------------
def test_the_four_places_lead_to_their_pages(make_window):
    win, q = make_window()
    assert win.tabs.tabBar().isHidden() and win.health.tabs.tabBar().isHidden()
    assert win.current_page() == "search" and win.topbar.buttons["find"].isChecked()
    assert win.strip.labels() == ["Search", "Discover"] and not win.strip.isHidden()
    assert not win.activity.isVisible()                                     # the queue and log live in Downloads

    win.topbar.buttons["library"].click()
    settle(0.1)
    assert win.tabs.currentWidget() is win.library
    assert win.strip.labels() == ["Ready to send", "Missing albums", "Problems", "History"]
    assert win.strip.actions.currentWidget() is win.library.actions_bar        # the page's buttons, on the right
    win.strip.buttons["missing"].click()
    settle(0.1)
    assert win.tabs.currentWidget() is win.health and win.health.tabs.currentIndex() == 1
    assert win.strip.actions.currentWidget() is win.health.missing_bar
    win.strip.buttons["problems"].click()
    settle(0.1)
    assert win.health.tabs.currentIndex() == 0
    assert win.strip.actions.currentWidget() is win.health.problems_bar
    win.strip.buttons["history"].click()
    settle(0.1)
    assert win.tabs.currentWidget() is win.history and win.current_page() == "history"

    win.topbar.buttons["downloads"].click()
    settle(0.1)
    assert win.current_page() == "download" and win.activity.isVisible() and win.download.isVisible()
    win.topbar.buttons["library"].click()                                   # a place remembers its last page
    settle(0.1)
    assert win.current_page() == "history"
    win.topbar.buttons["settings"].click()
    settle(0.1)
    assert win.tabs.currentWidget() is win.settings and win.strip.labels() == ["Settings", "Tools"]
    assert q.calls == []                                                    # moving around asks Qobuz nothing


def test_discover_is_a_page_of_find_with_its_buttons_on_the_strip(make_window):
    win, q = make_window()
    win.strip.buttons["discover"].click()
    settle(0.1)
    assert win.tabs.currentWidget() is win.discover and win.topbar.buttons["find"].isChecked()
    assert win.strip.actions.currentWidget() is win.discover.actions_bar
    prefs.set_value(prefs.SAFE_MODE, False)
    win._apply_safe_mode()
    prefs.set_value(prefs.SAFE_MODE, True)
    win._apply_safe_mode()
    settle(0.1)
    assert win.current_page() == "discover" and q.calls == []


def test_search_field_sits_in_the_top_bar_and_takes_links(make_window):
    win, q = make_window()
    assert win.search.query.parent() is win.topbar
    win.go_place("library")
    win.search.query.setText("https://play.qobuz.com/album/zz9")
    win.search.query.returnPressed.emit()
    settle(0.1)
    assert win.queued == [(["https://play.qobuz.com/album/zz9"], None)]
    assert win.search.query.text() == "" and q.calls == []                  # a link is a download, not a search


def test_downloads_count_shows_in_the_top_bar(make_window):
    from qobuz_gui.jobs import Job
    win, _q = make_window()
    win.runner.set_paused(True)                                             # nothing starts
    win.runner.enqueue(Job("Album one", ["dl", "x"]))
    win.runner.enqueue(Job("Album two", ["dl", "y"]))
    settle(0.1)
    assert win.topbar.buttons["downloads"].text() == "Downloads  2"
    for job in list(win.runner.pending()):
        win.runner.remove(job)
    settle(0.1)
    assert win.topbar.buttons["downloads"].text() == "Downloads"


def test_theme_follows_the_setting(make_window, qapp):
    from qobuz_gui import theme
    win, _q = make_window()
    prefs.set_value(theme.PREF, "dark")
    win._settings_saved()
    assert theme.dark is True and theme.OK == theme.DARK["ok"]
    prefs.set_value(theme.PREF, "light")
    win._settings_saved()
    assert theme.dark is False and theme.OK == theme.LIGHT["ok"]
