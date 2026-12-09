from qobuz_gui import config, prefs
from qobuz_gui.settings_tab import SECTIONS


def test_sections_are_listed_on_the_left(make_window):
    win, _q = make_window()
    s = win.settings
    assert [b.text() for b in (s.nav_buttons[k] for k, _n in SECTIONS)] == [name for _k, name in SECTIONS]
    for key, _name in SECTIONS:
        s.nav_buttons[key].click()
        assert s.section() == key and s.nav_buttons[key].isChecked()
    s.go_section("downloads")
    s.dl_tabs["tags"].click()
    assert s.dl_stack.currentWidget() is s._dl_pages["tags"]


def test_save_and_revert_wait_for_a_change(make_window, env):
    win, _q = make_window()
    s = win.settings
    assert not s.btn_save.isEnabled() and not s.btn_revert.isEnabled()
    s.nd_user.setText("someone")
    s.app_tray.setChecked(not s.app_tray.isChecked())
    assert s.btn_save.isEnabled() and s.btn_revert.isEnabled()
    assert s.save_note.text() == "2 unsaved changes: Library and Navidrome; App and tray"
    s.btn_revert.click()
    assert s.nd_user.text() == "" and not s.btn_save.isEnabled()
    assert s.save_note.text() == "Changes reverted."


def test_what_gets_saved_reads_the_opposite_of_no_options(make_window, env):
    win, _q = make_window()
    s = win.settings
    env.monkeypatch.setattr(config, "validate_formats", lambda formats: "")    # needs qobuz-dl itself
    assert s.bools["no_cover"].text() == "Save cover.jpg" and s.bools["no_cover"].isChecked()
    s.bools["no_cover"].setChecked(False)
    s.bools["albums_only"].setChecked(True)
    s.embedded_size.setCurrentIndex(s.embedded_size.findData("max"))
    s.save()
    cfg = config.load()
    assert config.get_bool(cfg, "no_cover", False) is True
    assert config.get_bool(cfg, "albums_only", False) is True
    assert config.get(cfg, "embedded_art_size") == "max"
    assert not s.btn_save.isEnabled() and s.save_note.text() == "Settings saved."
    s.load()
    assert not s.bools["no_cover"].isChecked() and s.embedded_size.currentText() == "Largest"


def test_a_wrong_name_format_is_not_saved(make_window, env):
    win, _q = make_window()
    s = win.settings
    env.monkeypatch.setattr(config, "validate_formats", lambda formats: "Unknown name {nope}.")
    s.formats["track_format"].setText("{nope}")
    s.go_section("safe")
    s.save()
    assert s.section() == "downloads" and s.dl_stack.currentWidget() is s._dl_pages["names"]
    assert "Unknown name {nope}." in s.save_note.text() and s.btn_save.isEnabled()
    assert config.get(config.load(), "track_format") != "{nope}"


def test_safe_mode_says_what_changes_when_saved(make_window, env):
    win, _q = make_window(safe=True)
    s = win.settings
    assert "(now)" in s._safe_head[1].text()
    s.safe_mode.setChecked(False)
    assert "Switches off when you save." in s.safe_note.text()
    assert "(after you save)" in s._safe_head[2].text() and s.qobuz_budget.isEnabled()
    assert prefs.safe_mode()
