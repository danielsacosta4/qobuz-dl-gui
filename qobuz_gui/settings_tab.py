"""Settings page: a list of sections on the left, the chosen section's settings on the right.

Most settings are qobuz-dl's config.ini (shared with the command line); the rest are the app's own (prefs).
Nothing changes until Save settings; Revert reads everything back.
"""

import datetime
import os

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from . import automation, config, navidrome, prefs, theme, updates, wikipedia
from .client import run_async
from .download_tab import FolderPicker, quality_combo, set_quality
from .rows import TabButton, segmented

# "What gets saved": (heading, [(config key, label, default, inverted)]). An inverted box is ticked when the
# config value is False (the config says "no_cover", the box says "Save cover.jpg").
SAVED_GROUPS = [
    ("Lyrics", [
        ("fetch_lyrics", "Download lyrics", True, False),
        ("embed_lyrics", "Embed lyrics in the audio files", True, False),
        ("no_lrc_files", "Save separate .lrc files", True, True),
    ]),
    ("Covers and extra files", [
        ("embed_art", "Embed cover art in the audio files", True, False),
        ("no_cover", "Save cover.jpg", False, True),
        ("no_credits", "Create the booklet .txt (credits and review)", False, True),
        ("no_m3u", "Create .m3u files for playlists", False, True),
    ]),
    ("What to download", [
        ("albums_only", "Skip singles, EPs and various-artists releases", False, False),
        ("smart_discography", "Skip duplicate editions in discographies", False, False),
        ("no_fallback", "Skip releases not available in the chosen quality", False, False),
        ("no_database", "Keep a list of past downloads, to skip them next time", False, True),
    ]),
    ("Folder layout", [
        ("multiple_disc_one_dir", "Put all discs of a release in one folder", False, False),
        ("multi_value_tags", "Write each artist and genre as a separate tag value", False, False),
        ("legacy_charmap", "Plain ASCII replacements in file names", False, False),
        ("playlist_as_albums", "Save playlist tracks in album folders", False, False),
    ]),
]
# (config key, label, default) — boolean options, as qobuz-dl names them
LIBRARY_OPTIONS = [(key, label, default) for _h, items in SAVED_GROUPS for key, label, default, _i in items]
INVERTED = {key for _h, items in SAVED_GROUPS for key, _l, _d, inv in items if inv}

TAG_OPTIONS = [
    ("no_album_artist_tag", "Album artist"), ("no_album_title_tag", "Album title"),
    ("no_track_artist_tag", "Track artist"), ("no_track_title_tag", "Track title"),
    ("no_release_date_tag", "Release date"), ("no_media_type_tag", "Media type"),
    ("no_genre_tag", "Genre"), ("no_track_number_tag", "Track number"),
    ("no_track_total_tag", "Track total"), ("no_disc_number_tag", "Disc number"),
    ("no_disc_total_tag", "Disc total"), ("no_composer_tag", "Composer"),
    ("no_conductor_tag", "Conductor"), ("no_ensemble_tag", "Ensemble"),
    ("no_work_tag", "Work (classical)"), ("no_explicit_tag", "Explicit flag"),
    ("no_copyright_tag", "Copyright"), ("no_label_tag", "Label"),
    ("no_upc_tag", "UPC / barcode"), ("no_isrc_tag", "ISRC"),
    ("no_replaygain_tag", "ReplayGain"), ("no_album_url_tag", "Qobuz album URL"),
]

FORMAT_FIELDS = [
    ("folder_format", "Folder", "{album_artist} - {album_title} ({year}) [{format} {bit_depth}]"),
    ("track_format", "Track", "{track_number} - {track_title_base}"),
    ("multiple_disc_track_format", "Track (multi-disc)", "{disc_number}.{track_number} - {track_title_base}"),
    ("fallback_folder_format", "Folder when details are missing", "{artist} - {album}"),
]

VARIABLES = ("{album_artist} {artist} {album_title} {album_title_base} {version_tag} {year} {release_date} "
             "{release_type} {album_genre} {label} {format} {bit_depth} {sampling_rate} {track_number} "
             "{disc_number} {track_title} {track_title_base} {track_composer} {isrc} {upc} {explicit}")

# (id, name in the list) — the order of the list on the left
SECTIONS = [
    ("safe", "Safe mode"), ("account", "Qobuz account"), ("downloads", "Downloads and tags"),
    ("library", "Library and Navidrome"), ("automation", "Automation"), ("app", "App and tray"),
    ("about", "About"),
]
SECTION_NAMES = dict(SECTIONS)

# the tabs inside Downloads and tags
DOWNLOAD_TABS = [("folders", "Folders and quality"), ("names", "File and folder names"),
                 ("saved", "What gets saved"), ("tags", "Tags to write")]

# What Safe mode changes: (what, with Safe mode on, with it off). "{workers}" is the saved number.
SAFE_CHANGES = [
    ("Qobuz requests", "3 seconds apart", "1 second apart"),
    ("Downloads", "One track at a time, 2 seconds between tracks", "Up to {workers} tracks at once"),
    ("Album details", "Loaded when you press “Load details”", "Loaded when you select an album"),
    ("Links of missing albums", "Looked up 5 at a time", "All looked up at once"),
    ("Check on Qobuz", "Off", "For the artists you pick, up to the daily limit below"),
    ("Qobuz list in Compare lists", "Off", "Available"),
]

ART_LABELS = {"max": "Largest", "org": "Original"}     # the others read "600 px"

LABEL_W = 200        # the label column
FIELD_W = 440        # the widest a field gets


class PasswordField(QWidget):
    def __init__(self, placeholder="", parent=None):
        super().__init__(parent)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.Password)
        self.edit.setPlaceholderText(placeholder)
        self.show_btn = QPushButton("Show")
        self.show_btn.setCheckable(True)
        self.show_btn.setAutoDefault(False)
        self.show_btn.toggled.connect(
            lambda on: (self.edit.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password),
                        self.show_btn.setText("Hide" if on else "Show")))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.show_btn)

    def text(self):
        return self.edit.text().strip()

    def setText(self, value):
        self.edit.setText(value)


# ---- small building blocks ----------------------------------------------------------------------------------------
def _flag(widget, name, value=True):
    """Sets a style-sheet property and repaints with it."""
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _hint(text=""):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setProperty("hint", True)
    label.setTextFormat(Qt.PlainText)
    return label


class _State(QLabel):
    """The answer of a test button: a short line that is hidden while empty."""

    def __init__(self):
        super().__init__("")
        self.setWordWrap(True)
        self.setTextFormat(Qt.RichText)
        self.setProperty("hint", True)
        self.setVisible(False)

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))


def _styled(name):
    w = QWidget()
    w.setObjectName(name)
    w.setAttribute(Qt.WA_StyledBackground, True)
    return w


def _button(text):
    b = QPushButton(text)
    b.setAutoDefault(False)
    return b


def _hbox(*items, stretch=True):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    for item in items:
        if isinstance(item, QLayout):
            row.addLayout(item)
        elif isinstance(item, int):
            row.addWidget(QWidget(), item)
        else:
            row.addWidget(item)
    if stretch:
        row.addStretch(1)
    return row


def _table(headers, rows, first=180):
    """A plain table of labels: a header row, then one line per row. -> (widget, [[label per cell]])."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    cells = []
    for n, values in enumerate([headers] + list(rows)):
        line = _styled("tablehead" if n == 0 else "tablerow")
        h = QHBoxLayout(line)
        h.setContentsMargins(8, 0, 8, 0)
        h.setSpacing(12)
        labels = []
        for i, value in enumerate(values):
            cell = QLabel(value)
            cell.setWordWrap(True)
            cell.setMinimumHeight(27 if n == 0 else 31)
            if n == 0:
                cell.setProperty("colhead", True)
            if i == 0:
                cell.setFixedWidth(first)
                h.addWidget(cell)
            else:
                h.addWidget(cell, 1)
            labels.append(cell)
        lay.addWidget(line)
        cells.append(labels)
    return box, cells


class _Page:
    """One section: a heading, then rows of label | field (with a short note under the field)."""

    def __init__(self, title=None):
        self.widget = QWidget()
        self.lay = QVBoxLayout(self.widget)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(4)
        if title:
            h1 = QLabel(title)
            h1.setProperty("h1", True)
            self.lay.addWidget(h1)
            self.lay.addSpacing(10)

    def heading(self, text, first=False):
        if not first:
            self.lay.addSpacing(14)
        h2 = QLabel(text)
        h2.setProperty("h2", True)
        self.lay.addWidget(h2)
        return h2

    def row(self, label, field, hint=None, width=FIELD_W):
        """label: text ("" for none); field: a widget or a layout; hint: text or a QLabel shown under it."""
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        lab = QLabel(label)
        lab.setFixedWidth(LABEL_W)
        lab.setWordWrap(True)                  # a long label in a wide font wraps instead of being cut
        lab.setMinimumHeight(28)
        lab.setProperty("rowlabel", True)
        if isinstance(field, QWidget):
            lab.setBuddy(field.edit if hasattr(field, "edit") else field)
        line.addWidget(lab, 0, Qt.AlignTop)
        col_w = QWidget()
        col_w.setMaximumWidth(width)
        col = QVBoxLayout(col_w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        if isinstance(field, QLayout):
            col.addLayout(field)
        else:
            col.addWidget(field)
        if hint is not None:
            hint = hint if isinstance(hint, QLabel) else _hint(hint)
            col.addWidget(hint)
        line.addWidget(col_w, 1)
        line.addStretch(0)
        self.lay.addLayout(line)
        return hint

    def check(self, box, hint=None, width=FIELD_W + 80, full=False):
        """A checkbox in the field column (or at the left with full=True), with its note indented under it."""
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        box.setMinimumHeight(24)
        col.addWidget(box)
        if hint is not None:
            hint = hint if isinstance(hint, QLabel) else _hint(hint)
            hint.setContentsMargins(22, 0, 0, 2)
            col.addWidget(hint)
        if full:
            self.lay.addLayout(col)
        else:
            self.row("", col, width=width)
        return hint

    def add(self, item):
        if isinstance(item, QLayout):
            self.lay.addLayout(item)
        else:
            self.lay.addWidget(item)

    def space(self, px):
        self.lay.addSpacing(px)

    def scroll(self):
        """The page in a scroll area, as wide as the design's column at most."""
        self.lay.addStretch(1)
        self.widget.setMaximumWidth(800)
        page = _styled("setpage")
        outer = QHBoxLayout(page)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.addWidget(self.widget, 1)
        outer.addStretch(0)
        scroll = QScrollArea()
        scroll.setObjectName("setscroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        return scroll


class SettingsTab(QWidget):
    saved = Signal()
    runAutomationNow = Signal()

    def __init__(self, session, status, parent=None):
        super().__init__(parent)
        self.session = session
        self.status = status
        self._loaded_token = ""
        self._loaded_genius = ""
        self._loaded_nd_password = ""
        self._fields = []            # (section, name, read the value now)
        self._baseline = {}          # name -> value when last loaded or saved
        self._loading = True         # no "unsaved changes" while the page is built and filled

        pages = {
            "safe": self._build_safe(), "account": self._build_account(), "downloads": self._build_downloads(),
            "library": self._build_library(), "automation": self._build_automation(), "app": self._build_app(),
            "about": self._build_about(),
        }

        # the list of sections
        nav = _styled("setnav")
        nav.setFixedWidth(200)
        nl = QVBoxLayout(nav)
        nl.setContentsMargins(8, 12, 8, 12)
        nl.setSpacing(1)
        self.nav_group = QButtonGroup(self)
        self.nav_buttons = {}
        self.stack = QStackedWidget()
        self.pages = {}
        for key, name in SECTIONS:
            if key == "about":
                line = _styled("navline")
                line.setFixedHeight(1)
                nl.addSpacing(6)
                nl.addWidget(line)
                nl.addSpacing(6)
            b = TabButton(name)
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.setProperty("nav", True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=key: self.go_section(k))
            self.nav_group.addButton(b)
            self.nav_buttons[key] = b
            nl.addWidget(b)
            self.pages[key] = pages[key].scroll()
            self.stack.addWidget(self.pages[key])
        nl.addStretch(1)
        # wide enough for the longest section name in bold, whatever font the desktop uses
        nav.setFixedWidth(max(200, max(b.sizeHint().width() for b in self.nav_buttons.values()) + 24))

        # Save / Revert
        self.btn_save = QPushButton("Save settings")
        self.btn_save.setDefault(True)
        self.btn_revert = _button("Revert")
        self.save_note = QLabel("")
        self.save_note.setObjectName("savenote")
        self.save_note.setWordWrap(True)
        bar = _styled("savebar")
        bar.setMinimumHeight(44)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(20, 7, 20, 7)
        bl.setSpacing(8)
        bl.addWidget(self.save_note, 1)
        bl.addWidget(self.btn_revert)
        bl.addWidget(self.btn_save)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self.stack, 1)
        right.addWidget(bar)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(nav)
        lay.addLayout(right, 1)

        self.btn_save.clicked.connect(self.save)
        self.btn_revert.clicked.connect(self.revert)
        self.btn_test.clicked.connect(self.test_login)
        self.btn_appid.clicked.connect(self.refresh_app_id)
        self.btn_nd_test.clicked.connect(self.test_navidrome)
        self.btn_auto_now.clicked.connect(self._run_auto_now)
        self.go_section("safe")
        self.load()

    # ---- sections --------------------------------------------------------------------------------------------------
    def _build_safe(self):
        p = _Page("Safe mode")
        self.safe_mode = QCheckBox("Safe mode (recommended)")
        self.safe_note = _hint()
        p.check(self.safe_mode, self.safe_note, full=True)
        self.btn_what = _button("What changes…")
        self.btn_what.setCheckable(True)
        p.space(6)
        p.add(_hbox(self.btn_what))
        self.safe_table, cells = _table(["What the app does", "Safe mode on", "Safe mode off"], SAFE_CHANGES)
        self._safe_head = cells[0]
        self._safe_cells = cells[1:]
        self.safe_table.setVisible(False)
        self.btn_what.toggled.connect(self.safe_table.setVisible)
        p.add(self.safe_table)
        p.space(8)

        self.qobuz_budget = QSpinBox()
        self.qobuz_budget.setRange(0, 1000)
        self.qobuz_budget.setFixedWidth(80)
        self.budget_note = _hint()
        self.budget_note.setWordWrap(False)
        p.row("Background Qobuz requests", _hbox(self.qobuz_budget, self.budget_note))
        p.heading("When this app asks Qobuz")
        p.add(_hint(
            "Only when you act: searching, opening an artist, selecting an album, downloading, and the Qobuz "
            "buttons in Discover, Missing albums and Compare lists. Scans, Discover, Missing albums and the "
            "background check never ask Qobuz.\n"
            "The one exception is Check on Qobuz in Library → Missing albums: it asks about the artists you pick, "
            "up to the number of background requests above. If Qobuz says the account is blocked, the app stops "
            "every Qobuz request until you press “I’ve been unblocked”."))
        self.safe_mode.toggled.connect(self._safe_changed)
        self._watch("safe", "safe_mode", self.safe_mode)
        self._watch("safe", "qobuz_budget", self.qobuz_budget)
        return p

    def _build_account(self):
        p = _Page("Qobuz account")
        self.email = QLineEdit()
        self.token = PasswordField("Auth token from play.qobuz.com")
        self.genius = PasswordField("Optional")
        self.no_keyring = QCheckBox("Keep the tokens in config.ini instead of the system password store")
        p.row("Email", self.email)
        p.row("Auth token", self.token, "Log in at play.qobuz.com, press F12, open Local Storage → "
                                         "https://play.qobuz.com → “localuser” and copy the “token” value.")
        p.row("Genius token", self.genius, "Optional. Lyrics come from LRCLIB without it.")
        p.check(self.no_keyring)
        self.btn_test = _button("Test login")
        self.btn_appid = _button("Refresh app ID")
        self.btn_appid.setToolTip("Fetch the current app ID and secrets from the Qobuz web player")
        self.login_hint = _hint("Test login saves your settings first.")
        self.login_hint.setWordWrap(False)
        self.login_state = _State()
        p.space(6)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addLayout(_hbox(self.btn_test, self.btn_appid, self.login_hint))
        col.addWidget(self.login_state)
        p.row("", col)
        for name, w in (("email", self.email), ("token", self.token), ("genius", self.genius),
                        ("no_keyring", self.no_keyring)):
            self._watch("account", name, w)
        return p

    def _build_downloads(self):
        p = _Page("Downloads and tags")
        seg, self.dl_tabs = segmented([(label, key) for key, label in DOWNLOAD_TABS], self.go_downloads_tab)
        p.add(_hbox(seg))
        p.space(10)
        self.dl_stack = QStackedWidget()
        self._dl_pages = {}
        p.add(self.dl_stack)

        # Folders and quality
        f = _Page()
        self.directory = FolderPicker("e.g. ~/Music/Qobuz")
        self.quality = quality_combo()
        self.workers = QSpinBox()
        self.workers.setRange(1, 16)
        self.workers.setFixedWidth(80)
        self.workers_note = _hint()
        self.workers_note.setWordWrap(False)
        self.blacklist = FolderPicker("blacklist.txt", file_mode=True, file_filter="Text files (*.txt);;All files (*)")
        self.embedded_size = QComboBox()
        self.saved_size = QComboBox()
        for c in (self.embedded_size, self.saved_size):
            for size in config.ART_SIZES:
                c.addItem(ART_LABELS.get(size, f"{size} px"), size)
        self.disc_prefix = QLineEdit()
        self.disc_prefix.setMaximumWidth(120)
        f.row("Download folder", self.directory)
        f.row("Default quality", self.quality)
        f.row("Parallel downloads", _hbox(self.workers, self.workers_note))
        f.row("Blacklist file", self.blacklist, "A text file of releases never to download.")
        f.row("Embedded cover size", _hbox(self.embedded_size))
        f.row("Saved cover size", _hbox(self.saved_size))
        f.row("Multi-disc folder prefix", _hbox(self.disc_prefix), "“CD” gives CD1, CD2 …")
        f.lay.addStretch(1)

        # File and folder names
        n = _Page()
        self.formats = {}
        self.previews = {}
        for key, label, _ in FORMAT_FIELDS:
            edit = QLineEdit()
            prev = _hint()
            prev.setTextInteractionFlags(Qt.TextSelectableByMouse)
            edit.textChanged.connect(lambda text, pv=prev: self._preview(pv, text))
            self.formats[key] = edit
            self.previews[key] = prev
            n.row(label, edit, prev, width=FIELD_W + 80)
        n.space(8)
        n.row("", _hint("Under each format: the result for a sample album. Use / in the folder format to make "
                        "subfolders. The names you can use:"), width=FIELD_W + 80)
        names = _hint(VARIABLES)
        names.setTextInteractionFlags(Qt.TextSelectableByMouse)
        names.setProperty("mono", True)
        n.row("", names, width=FIELD_W + 80)
        n.lay.addStretch(1)

        # What gets saved
        s = QWidget()
        sg = QGridLayout(s)
        sg.setContentsMargins(0, 0, 0, 0)
        sg.setHorizontalSpacing(32)
        sg.setVerticalSpacing(16)
        self.bools = {}
        for i, (heading, items) in enumerate(SAVED_GROUPS):
            col = QVBoxLayout()
            col.setSpacing(0)
            h2 = QLabel(heading)
            h2.setProperty("h2", True)
            col.addWidget(h2)
            col.addSpacing(4)
            for key, label, _d, _inv in items:
                cb = QCheckBox(label)
                cb.setMinimumHeight(24)
                self.bools[key] = cb
                col.addWidget(cb)
                self._watch("downloads", key, cb)
            col.addStretch(1)
            sg.addLayout(col, i // 2, i % 2)
        sg.setRowStretch(2, 1)

        # Tags to write (ticked = written)
        t = QWidget()
        tl = QVBoxLayout(t)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(6)
        tl.addWidget(_hint("Ticked tags are written to the audio files."))
        tgrid = QGridLayout()
        tgrid.setHorizontalSpacing(20)
        tgrid.setVerticalSpacing(0)
        self.tags = {}
        for i, (key, label) in enumerate(TAG_OPTIONS):
            cb = QCheckBox(label)
            cb.setMinimumHeight(24)
            self.tags[key] = cb
            tgrid.addWidget(cb, i // 4, i % 4)
            self._watch("downloads", key, cb)
        tl.addLayout(tgrid)
        tl.addStretch(1)

        for key, widget in (("folders", f.widget), ("names", n.widget), ("saved", s), ("tags", t)):
            self._dl_pages[key] = widget
            self.dl_stack.addWidget(widget)
        self.dl_stack.currentChanged.connect(self._fit_dl_stack)
        for name, w in (("directory", self.directory), ("quality", self.quality), ("workers", self.workers),
                        ("blacklist", self.blacklist), ("embedded_size", self.embedded_size),
                        ("saved_size", self.saved_size), ("disc_prefix", self.disc_prefix)):
            self._watch("downloads", name, w)
        for key, edit in self.formats.items():
            self._watch("downloads", key, edit)
        self.go_downloads_tab("folders")
        return p

    def _build_library(self):
        p = _Page("Library and Navidrome")
        p.heading("Library folder", first=True)
        self.library_dir = FolderPicker("e.g. /mnt/navidrome/Music")
        self.library_dir.setToolTip("The music folder Navidrome reads. Albums are sent here as Letter / Artist / "
                                    "Album, using the album artist tag; an artist folder that already exists is "
                                    "reused, whatever its capitalisation.")
        self.library_note = _hint()
        p.row("Music library", self.library_dir, self.library_note)
        self.library_dir.changed.connect(self._check_library_dir)

        p.heading("Navidrome")
        self.nd_url = QLineEdit()
        self.nd_url.setPlaceholderText("https://navidrome.example.com")
        self.nd_user = QLineEdit()
        self.nd_password = PasswordField("Navidrome password")
        self.nd_rescan = QCheckBox("Ask Navidrome to rescan after albums are sent to the library")
        p.row("Address", self.nd_url, "Shows exactly which albums you have (the ✔ marks, duplicate checks, "
                                      "Library doctor). Leave empty to read the library from its folder names.")
        p.row("Username", self.nd_user)
        p.row("Password", self.nd_password)
        p.check(self.nd_rescan, "Rescanning needs an admin account.")
        self.btn_nd_test = _button("Test connection")
        self.nd_state = _State()
        p.space(4)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addLayout(_hbox(self.btn_nd_test))
        col.addWidget(self.nd_state)
        p.row("", col)
        self.discover_source = QComboBox()
        self.discover_source.addItem("Navidrome and Deezer", "both")
        self.discover_source.addItem("Navidrome only (needs Last.fm on the server)", "navidrome")
        self.discover_source.addItem("Deezer only", "deezer")
        p.space(6)
        p.row("Related artists from", self.discover_source,
              "Where Discover finds artists like yours. Deezer needs no account; it is sent the artist names you "
              "look up. Qobuz is never asked.")

        p.heading("Studio album list")
        self.studio_default = QComboBox()
        self.studio_default.addItem("Qobuz (release types and MusicBrainz)", "qobuz")
        self.studio_default.addItem("Wikipedia (the artist’s discography page)", "wikipedia")
        self.wiki_lang = QComboBox()
        for code, label in wikipedia.LANGUAGES:
            self.wiki_lang.addItem(label, code)
        p.row("Comes from", self.studio_default,
              "Decides what counts as a studio album in Missing albums, in Find and for Discover’s latest album. "
              "You can choose differently for one artist with “Compare lists”. An album that only Wikipedia "
              "lists is shown but cannot be downloaded.")
        p.row("Wikipedia language", _hbox(self.wiki_lang))
        self.use_mb = QCheckBox("Check Qobuz’s releases on MusicBrainz in library checks")
        p.check(self.use_mb, "Used by Check again in Library when the Qobuz list counts. It does not ask Qobuz.")
        for name, w in (("library_dir", self.library_dir), ("nd_url", self.nd_url), ("nd_user", self.nd_user),
                        ("nd_password", self.nd_password), ("nd_rescan", self.nd_rescan),
                        ("discover_source", self.discover_source), ("studio_default", self.studio_default),
                        ("wiki_lang", self.wiki_lang), ("use_mb", self.use_mb)):
            self._watch("library", name, w)
        return p

    def _build_automation(self):
        p = _Page("Automation")
        self.auto_hours = QComboBox()
        for hours, label in automation.INTERVALS:
            self.auto_hours.addItem(label, hours)
        p.row("Background check", _hbox(self.auto_hours),
              "Looks through your library for problems it can fix safely, while the app is open or in the tray. "
              "It never asks Qobuz and never downloads anything.")
        p.space(4)
        self.auto_send = QCheckBox("Send finished downloads to the library by themselves")
        p.check(self.auto_send, "Only albums new to the library. Anything that would replace or merge with another "
                                "copy waits in Library → Ready to send.")
        self.auto_location = QCheckBox("Move artist folders to the right letter folder")
        p.check(self.auto_location, "Not when a folder with that name is already there.")
        self.btn_auto_now = _button("Run the check now")
        self.auto_hint = _hint("Saves these three settings first.")
        self.auto_hint.setWordWrap(False)
        self.auto_line = _hint()
        p.space(6)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addLayout(_hbox(self.btn_auto_now, self.auto_hint))
        col.addWidget(self.auto_line)
        p.row("", col)
        p.space(8)
        p.row("", _hint("Everything it changes is listed in Library → History and can be undone. Duplicates and "
                        "split albums are always left for you."))
        for name, w in (("auto_hours", self.auto_hours), ("auto_send", self.auto_send),
                        ("auto_location", self.auto_location)):
            self._watch("automation", name, w)
        return p

    def _build_app(self):
        p = _Page("App and tray")
        self.app_explicit = QCheckBox("Prefer explicit releases")
        p.check(self.app_explicit, "Leaves out a clean version when an explicit one exists.")
        self.app_tray = QCheckBox("Keep downloading in the system tray when the window is closed")
        p.check(self.app_tray, "Quit from the tray icon’s menu or with Ctrl+Q.")
        self.app_theme = QComboBox()
        self.app_theme.addItem("Light or dark, following your system", "system")
        self.app_theme.addItem("Light", "light")
        self.app_theme.addItem("Dark", "dark")
        p.space(6)
        p.row("Appearance", _hbox(self.app_theme))
        p.heading("Keyboard shortcuts")
        p.space(2)
        from .shortcuts import SHORTCUTS
        keys, _cells = _table(["Keys", "What it does"], SHORTCUTS)
        p.add(keys)
        for name, w in (("app_explicit", self.app_explicit), ("app_tray", self.app_tray),
                        ("app_theme", self.app_theme)):
            self._watch("app", name, w)
        return p

    def _build_about(self):
        p = _Page("About")

        def info(label, value, button=None):
            line = QHBoxLayout()
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(8)
            lab = QLabel(label)
            lab.setFixedWidth(LABEL_W - 8)
            lab.setProperty("rowlabel", True)
            lab.setProperty("dim", True)
            text = QLabel(value)
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            line.addWidget(lab)
            line.addWidget(text, 1)
            if button:
                line.addWidget(button)
            holder = QWidget()
            holder.setMinimumHeight(32)
            holder.setMaximumWidth(800)
            holder.setLayout(line)
            p.add(holder)
            return text

        p.heading("Versions", first=True)
        info("This app", f"Qobuz-DL GUI {updates.gui_installed_version()}")
        info("The downloader", f"qobuz-dl {updates.installed_version()}")
        p.heading("Where things are kept")
        btn_cfg = _button("Open settings folder")
        btn_dl = _button("Open download folder")
        info("Settings file", config.CONFIG_FILE, btn_cfg)
        info("List of past downloads", config.QOBUZ_DB)
        self.about_downloads = info("Download folder", "", btn_dl)
        self.about_secrets = info("Tokens and passwords", "")
        p.space(10)
        p.add(_hint("The qobuz-dl command line uses the same settings file. Without a password store, the tokens "
                    "are kept in the settings file and the Navidrome password in the app’s own settings."))
        btn_cfg.clicked.connect(lambda: self._open_folder(config.CONFIG_PATH))
        btn_dl.clicked.connect(lambda: self._open_folder(os.path.expanduser(self.directory.text() or "~")))
        return p

    # ---- navigation ------------------------------------------------------------------------------------------------
    def go_section(self, key):
        """Shows one section ("safe", "account", "downloads", "library", "automation", "app" or "about")."""
        self.nav_buttons[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])

    def section(self):
        return next(k for k, page in self.pages.items() if page is self.stack.currentWidget())

    def go_downloads_tab(self, key):
        """Shows one tab of Downloads and tags ("folders", "names", "saved" or "tags")."""
        self.dl_tabs[key].setChecked(True)
        self.dl_stack.setCurrentWidget(self._dl_pages[key])

    def _fit_dl_stack(self, _index=None):
        # the stack is as tall as the tab on show, so the page does not scroll for a hidden tab
        for widget in self._dl_pages.values():
            on = widget is self.dl_stack.currentWidget()
            widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred if on else QSizePolicy.Ignored)
        self.dl_stack.updateGeometry()

    def _open_folder(self, path):
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    # ---- unsaved changes -------------------------------------------------------------------------------------------
    def _watch(self, section, name, widget):
        if isinstance(widget, QCheckBox):
            read, signal = widget.isChecked, widget.toggled
        elif isinstance(widget, QComboBox):
            read, signal = widget.currentIndex, widget.currentIndexChanged
        elif isinstance(widget, QSpinBox):
            read, signal = widget.value, widget.valueChanged
        elif isinstance(widget, (PasswordField, FolderPicker)):
            read, signal = widget.text, widget.edit.textChanged
        else:
            read, signal = widget.text, widget.textChanged
        self._fields.append((section, name, read))
        signal.connect(self._changed)

    def _values(self):
        return {name: read() for _s, name, read in self._fields}

    def _reference(self):
        ref = dict(self._baseline)
        # the Find page changes this one too, and saves it at once
        ref["app_explicit"] = prefs.get_bool(prefs.PREFER_EXPLICIT, True)
        return ref

    def unsaved(self):
        """Names of the settings changed since they were loaded or saved."""
        ref, now = self._reference(), self._values()
        return [name for _s, name, _r in self._fields if name in ref and now[name] != ref[name]]

    def _changed(self, *_args):
        if self._loading:
            return
        changed = set(self.unsaved())
        sections = [SECTION_NAMES[s] for s, _n in SECTIONS if any(sec == s and name in changed
                                                                   for sec, name, _r in self._fields)]
        dirty = bool(changed)
        self.btn_save.setEnabled(dirty)
        self.btn_revert.setEnabled(dirty)
        if dirty:
            n = len(changed)
            self._note(f"{n} unsaved change{'s' if n != 1 else ''}: " + "; ".join(sections))
        elif not self._note_sticky:
            self._note("")
        self.login_hint.setVisible(bool(changed & {"email", "token"}))
        self.auto_hint.setVisible(bool(changed & {"auto_hours", "auto_send", "auto_location"}))

    def _note(self, text, bad=False, sticky=False):
        self._note_sticky = sticky
        self.save_note.setText(text)
        _flag(self.save_note, "bad", bad)

    _note_sticky = False

    def _rebase(self, names=None):
        now = self._values()
        if names is None:
            self._baseline = now
        else:
            self._baseline.update({n: now[n] for n in names})
        self._changed()

    # ---- live notes ----------------------------------------------------------------------------------------------
    def _safe_changed(self, on):
        self.qobuz_budget.setEnabled(not on)
        self.budget_note.setText("a day. Not used while Safe mode is on." if on else "a day. 0 switches it off.")
        self._update_safe_notes()

    def _update_safe_notes(self):
        saved_on = self._baseline.get("safe_mode", prefs.safe_mode())
        on = self.safe_mode.isChecked()
        text = "One track at a time and slower Qobuz requests, so Qobuz does not block the account."
        if on != saved_on:
            text += " Switches on when you save." if on else " Switches off when you save."
        self.safe_note.setText(text)
        workers = self._baseline.get("workers", self.workers.value())
        for row, (_what, _on, off) in zip(self._safe_cells, SAFE_CHANGES):
            row[2].setText(off.replace("{workers}", str(workers)))
        for col, label, state in ((1, "Safe mode on", True), (2, "Safe mode off", False)):
            mark = " (now)" if saved_on == state else (" (after you save)" if on == state else "")
            self._safe_head[col].setText(label + mark)
            for row in self._safe_cells:
                _flag(row[col], "cur", saved_on == state)
        self.workers_note.setText("tracks at once. Safe mode downloads one at a time." if saved_on
                                  else "tracks at once")

    @staticmethod
    def _preview(label, pattern):
        text = config.preview_format(pattern)
        label.setText(text)
        _flag(label, "bad", text.startswith("(invalid"))

    def _check_library_dir(self, *_args):
        path = os.path.expanduser(self.library_dir.text())
        if not path:
            self.library_note.setText("Albums are sent here as Letter / Artist / Album.")
            bad = False
        elif os.path.isdir(path):
            self.library_note.setText("Found. Albums are sent here as Letter / Artist / Album.")
            bad = False
        else:
            self.library_note.setText("This folder cannot be found. Albums cannot be sent until it can.")
            bad = True
        _flag(self.library_note, "bad", bad)

    def _update_auto_line(self):
        last = prefs.get_str(prefs.AUTO_LAST_RUN, "")
        result = prefs.get_str(prefs.AUTO_LAST_RESULT, "")
        try:
            when = datetime.datetime.fromtimestamp(float(last)).strftime("%d %b at %H:%M") if last else ""
        except (ValueError, OverflowError, OSError):
            when = ""
        if when:
            self.auto_line.setText(f"Last check {when}" + (f": {result}." if result else "."))
        else:
            self.auto_line.setText("No check has run yet.")

    def _update_about(self):
        self.about_downloads.setText(self.directory.text() or "Not set")
        self.about_secrets.setText("The settings file (config.ini)" if self.no_keyring.isChecked()
                                   else "The system password store (KWallet or Secret Service)")

    def showEvent(self, event):
        super().showEvent(event)
        self._update_auto_line()
        self._changed()

    # ---- load / save ---------------------------------------------------------
    def load(self):
        self._loading = True
        try:
            self._load()
        finally:
            self._loading = False
        self._baseline = self._values()
        self._update_safe_notes()
        self._check_library_dir()
        self._update_auto_line()
        self._update_about()
        self._changed()

    def revert(self):
        self.load()
        self._note("Changes reverted.", sticky=True)

    def _load(self):
        cfg = config.load()
        self.email.setText(config.get(cfg, "email"))
        self._loaded_token = config.load_secret(cfg, "auth_token")
        self._loaded_genius = config.load_secret(cfg, "genius_token")
        self.token.setText(self._loaded_token)
        self.genius.setText(self._loaded_genius)
        self.no_keyring.setChecked(config.keyring_disabled(cfg))
        self.directory.setText(config.get(cfg, "directory") or config.get(cfg, "default_folder"))
        set_quality(self.quality, config.get(cfg, "default_quality", "27"))
        try:
            self.workers.setValue(int(config.get(cfg, "max_workers", "3") or 3))
        except ValueError:
            self.workers.setValue(3)
        self.blacklist.setText(config.get(cfg, "blacklist", "blacklist.txt"))
        for combo, key, default in ((self.embedded_size, "embedded_art_size", "600"),
                                    (self.saved_size, "saved_art_size", "org")):
            index = combo.findData(config.get(cfg, key, default) or default)
            combo.setCurrentIndex(index if index >= 0 else combo.findData(default))
        self.disc_prefix.setText(config.get(cfg, "multiple_disc_prefix", "CD"))
        from .library_tab import library_folder
        self.library_dir.setText(library_folder())
        for key, _, default in FORMAT_FIELDS:
            self.formats[key].setText(config.get(cfg, key, default) or default)
        for key, _, default in LIBRARY_OPTIONS:
            self.bools[key].setChecked(config.get_bool(cfg, key, default) != (key in INVERTED))
        for key, _ in TAG_OPTIONS:
            self.tags[key].setChecked(not config.get_bool(cfg, key, False))
        self.app_explicit.setChecked(prefs.get_bool(prefs.PREFER_EXPLICIT, True))
        self.app_tray.setChecked(prefs.get_bool(prefs.MINIMIZE_TO_TRAY, True))
        self.app_theme.setCurrentIndex(max(0, self.app_theme.findData(prefs.get_str(theme.PREF, "system"))))
        nd = navidrome.settings()
        self.nd_url.setText(nd["url"])
        self.nd_user.setText(nd["user"])
        self._loaded_nd_password = navidrome.load_password()
        self.nd_password.setText(self._loaded_nd_password)
        self.nd_rescan.setChecked(prefs.get_bool(prefs.NAVIDROME_RESCAN, True))
        self.discover_source.setCurrentIndex(max(0, self.discover_source.findData(
            prefs.get_str(prefs.DISCOVER_SOURCE, "both"))))
        self.studio_default.setCurrentIndex(max(0, self.studio_default.findData(
            prefs.get_str(prefs.STUDIO_DEFAULT, "qobuz"))))
        self.wiki_lang.setCurrentIndex(max(0, self.wiki_lang.findData(prefs.get_str(prefs.WIKI_LANG, "en"))))
        self.use_mb.setChecked(prefs.get_bool("doctor_use_mb", True))
        hours = prefs.get_int(prefs.AUTO_HOURS, 0)
        self.auto_hours.setCurrentIndex(max(0, self.auto_hours.findData(hours)))
        for cb, key in self._auto_boxes():
            cb.setChecked(prefs.get_bool(key, False))
        self.qobuz_budget.setValue(prefs.get_int(prefs.QOBUZ_BUDGET, 0))
        self.safe_mode.setChecked(prefs.safe_mode())
        self._safe_changed(self.safe_mode.isChecked())

    def _auto_boxes(self):
        return [(self.auto_send, prefs.AUTO_SEND), (self.auto_location, prefs.AUTO_FIX_LOCATION)]

    def _save_automation(self):
        prefs.set_value(prefs.AUTO_HOURS, int(self.auto_hours.currentData() or 0))
        for cb, key in self._auto_boxes():
            prefs.set_value(key, cb.isChecked())
        self._rebase(["auto_hours", "auto_send", "auto_location"])

    def _run_auto_now(self):
        self._save_automation()     # run with what is ticked now
        self.runAutomationNow.emit()
        self._update_auto_line()

    def save(self):
        formats = {key: self.formats[key].text().strip() for key, _, _ in FORMAT_FIELDS}
        problem = config.validate_formats(formats)
        if problem:
            self.go_section("downloads")
            self.go_downloads_tab("names")
            self._note("Not saved. Check the name formats: " + problem, bad=True, sticky=True)
            return

        cfg = config.load()
        config.set_value(cfg, "email", self.email.text().strip())
        keyring_was_disabled = config.keyring_disabled(cfg)
        config.set_value(cfg, "disable_keyring", self.no_keyring.isChecked())
        notes = []
        token, genius = self.token.text(), self.genius.text()
        storage_changed = keyring_was_disabled != self.no_keyring.isChecked()
        if token != self._loaded_token or storage_changed:
            notes.append(config.store_secret(cfg, "auth_token", token))
            if not self.no_keyring.isChecked():
                config.set_value(cfg, "password", "")
        if genius != self._loaded_genius or storage_changed:
            notes.append(config.store_secret(cfg, "genius_token", genius))

        config.set_value(cfg, "directory", self.directory.text())
        if cfg.has_option(config.SECTION, "default_folder"):
            cfg.remove_option(config.SECTION, "default_folder")
        config.set_value(cfg, "default_quality", self.quality.currentData())
        config.set_value(cfg, "max_workers", self.workers.value())
        config.set_value(cfg, "blacklist", self.blacklist.text())
        config.set_value(cfg, "embedded_art_size", self.embedded_size.currentData())
        config.set_value(cfg, "saved_art_size", self.saved_size.currentData())
        config.set_value(cfg, "multiple_disc_prefix", self.disc_prefix.text())
        for key, value in formats.items():
            config.set_value(cfg, key, value)
        for key, cb in self.bools.items():
            config.set_value(cfg, key, cb.isChecked() != (key in INVERTED))
        for key, cb in self.tags.items():
            config.set_value(cfg, key, not cb.isChecked())

        prefs.set_value(prefs.PREFER_EXPLICIT, self.app_explicit.isChecked())
        prefs.set_value(prefs.MINIMIZE_TO_TRAY, self.app_tray.isChecked())
        prefs.set_value(theme.PREF, self.app_theme.currentData())
        prefs.set_value(prefs.NAVIDROME_URL, self.nd_url.text().strip().rstrip("/"))
        prefs.set_value(prefs.NAVIDROME_USER, self.nd_user.text().strip())
        prefs.set_value(prefs.NAVIDROME_RESCAN, self.nd_rescan.isChecked())
        prefs.set_value(prefs.DISCOVER_SOURCE, self.discover_source.currentData())
        prefs.set_value(prefs.LIBRARY_DIR, self.library_dir.text().strip())
        self._save_automation()
        prefs.set_value(prefs.QOBUZ_BUDGET, self.qobuz_budget.value())
        prefs.set_value(prefs.SAFE_MODE, self.safe_mode.isChecked())
        prefs.set_value(prefs.STUDIO_DEFAULT, self.studio_default.currentData())
        prefs.set_value(prefs.WIKI_LANG, self.wiki_lang.currentData())
        prefs.set_value("doctor_use_mb", self.use_mb.isChecked())
        if self.nd_password.text() != getattr(self, "_loaded_nd_password", ""):
            notes.append(navidrome.store_password(self.nd_password.text()))
            self._loaded_nd_password = self.nd_password.text()
        try:
            config.save(cfg)
        except OSError as e:
            self._note(f"Not saved. Could not write config.ini: {e}", bad=True, sticky=True)
            return
        self._loaded_token, self._loaded_genius = token, genius
        self.session.reset()
        self.login_state.setText("")
        self._rebase()
        self._update_safe_notes()
        self._update_about()
        self._note("Settings saved.", sticky=True)
        self.status("Settings saved.")
        for note in filter(None, notes):
            QMessageBox.information(self, "Settings", note)
        self.saved.emit()

    # ---- account checks ------------------------------------------------------
    def _unsaved(self):
        cfg = config.load()
        return (self.token.text() != config.load_secret(cfg, "auth_token")
                or self.email.text().strip() != config.get(cfg, "email"))

    def test_navidrome(self):
        url = self.nd_url.text().strip()
        if not url:
            self.nd_state.setText(f"<span style='color:{theme.ERROR}'>Enter the Navidrome address first.</span>")
            return
        self.nd_url.setText(url)
        user, password = self.nd_user.text().strip(), self.nd_password.text()
        if not user:
            self.nd_state.setText(f"<span style='color:{theme.ERROR}'>Enter the Navidrome username first.</span>")
            return
        self.btn_nd_test.setEnabled(False)
        self.nd_state.setText("Connecting…")

        def work():
            nd = navidrome.Navidrome(url, user, password)
            version = nd.ping()
            albums = len(nd.all_albums())
            admin = True
            try:
                nd.scan_status()
            except navidrome.NavidromeError:
                admin = False
            return version, albums, admin

        def ok(result):
            version, albums, admin = result
            self.btn_nd_test.setEnabled(True)
            note = "" if admin else " This is not an admin account, so rescans will not work."
            self.nd_state.setText(f"<span style='color:{theme.OK}'>✔ Connected to Navidrome {version}. "
                                  f"{albums:,} albums.</span>{note}")

        def fail(msg):
            self.btn_nd_test.setEnabled(True)
            self.nd_state.setText(f"<span style='color:{theme.ERROR}'>✖ {msg}</span>")
        run_async(work, ok, fail)

    def test_login(self):
        if self._unsaved():
            self.save()
        self.session.reset()
        self.btn_test.setEnabled(False)
        self.login_state.setText("Testing…")

        def ok(_client):
            self.btn_test.setEnabled(True)
            self.login_state.setText(f"<span style='color:{theme.OK}'>✔ Logged in: {self.session.label or 'OK'}</span>")
            self.status(f"Logged in to Qobuz ({self.session.label})")

        def fail(msg):
            self.btn_test.setEnabled(True)
            self.login_state.setText(f"<span style='color:{theme.ERROR}'>✖ {msg}</span>")

        run_async(self.session.client, ok, fail)

    def refresh_app_id(self):
        self.btn_appid.setEnabled(False)
        self.login_state.setText("Fetching the app ID from play.qobuz.com…")

        def work():
            cfg = config.load()
            config.refresh_app_credentials(cfg)
            config.save(cfg)
            return config.get(cfg, "app_id")

        def ok(app_id):
            self.btn_appid.setEnabled(True)
            self.session.reset()
            self.login_state.setText(f"App ID updated ({app_id}).")

        def fail(msg):
            self.btn_appid.setEnabled(True)
            self.login_state.setText(f"<span style='color:{theme.ERROR}'>✖ Could not fetch the app ID: {msg}</span>")

        run_async(work, ok, fail)
