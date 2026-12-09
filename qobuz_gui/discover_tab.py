"""Discover page: artists you don't have, related to the ones you own (or to any one artist you name).
Related artists come from your Navidrome server and from Deezer; Qobuz is contacted only by the buttons."""

import html
import time

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QAction, QImage
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QProgressBar, QPushButton, QSpinBox,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import cache, deezer, discover, matching, navidrome, prefs, rows, studio, theme, wikipedia
from .client import run_async
from .library_tab import library_folder

COLUMNS = ["", "Artist", "Similar to", "Score", ""]
ICON, NAME, WHY, SCORE, BUTTONS = range(5)


def source():
    """Where related artists come from (Settings → Navidrome)."""
    value = prefs.get_str(prefs.DISCOVER_SOURCE, discover.BOTH)
    return value if value in discover.SOURCE_LABELS else discover.BOTH


def fans_text(n):
    if not n:
        return ""
    if n >= 1_000_000:
        size = f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    elif n >= 1000:
        size = f"{n // 1000}K"
    else:
        size = str(n)
    return f"{size} fans on Deezer"


def why_text(because, like_mode=False):
    if like_mode:
        return "Like " + because[0] if because else ""
    shown = ", ".join(because[:3])
    return shown + (f" and {len(because) - 3} more" if len(because) > 3 else "")


def _wiki_list(name, choice):
    """Wikipedia's studio albums for an artist set to use them (None otherwise, or when Wikipedia fails)."""
    if choice.source_for(name) != studio.WIKI:
        return None
    try:
        found = choice.albums_for(name)
    except wikipedia.WikipediaError:
        return None
    return found["albums"] if found else None


def _bar(name):
    w = QWidget()
    w.setObjectName(name)
    w.setAttribute(Qt.WA_StyledBackground, True)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(16, 6, 16, 6)
    lay.setSpacing(12)
    return w, lay


class Worker(QThread):
    """Runs fn(progress, should_stop) -> (rows, note) off the GUI thread."""
    progressed = Signal(int, int, str)
    finishedFind = Signal(object, str, str)     # rows, note, error

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            found, note = self.fn(lambda n, t, a: self.progressed.emit(n, t, a), lambda: self._stop)
            self.finishedFind.emit(found, note, "")
        except Exception as e:
            self.finishedFind.emit([], "", str(e) or e.__class__.__name__)


class DiscoverTab(QWidget):
    browseArtist = Signal(str)                  # artist name: searched on Qobuz when you press Search on Qobuz
    countChanged = Signal(int)

    def __init__(self, session, download_tab, status, parent=None):
        super().__init__(parent)
        self.session = session
        self.download_tab = download_tab
        self.status = status
        self.worker = None
        self.rows = []
        self.mine = []                          # your suggestions, kept while you look at "Artists like …"
        self.mine_text = ""
        self.like_name = None                   # the artist of "Artists like …", None for your suggestions
        self._library = None                    # (norm names you have, {norm name: Navidrome id}), read once
        self._pictures = {}                     # picture url -> QIcon

        # --- the filter row: look up any artist, or tune your own suggestions
        self.like_box = QLineEdit()
        self.like_box.setPlaceholderText("Artists like…")
        self.like_box.setClearButtonEnabled(True)
        self.like_box.setMinimumWidth(220)
        self.like_box.setToolTip("Type any artist and press Enter: artists like them that you don't have yet")
        self.btn_back = rows.quiet_button("← My suggestions", "Back to the artists related to your library")
        self.btn_back.setVisible(False)
        self.top_n = QSpinBox()
        self.top_n.setRange(5, 300)
        self.top_n.setValue(40)
        self.top_n.setPrefix("From your top ")
        self.top_n.setSuffix(" artists")
        rows.fit_spin(self.top_n)
        self.weigh = QCheckBox("Favour what you play most")
        self.weigh.setChecked(True)
        self.weigh.setToolTip("Artists you play or star in Navidrome count more. Your players must send plays to "
                              "Navidrome (scrobble) for the counts to mean anything.")
        self.show_dismissed = QCheckBox("Show hidden")
        self.show_dismissed.setToolTip("Artists you hid because you don't want them suggested")
        self.info = QLabel("")
        self.info.setProperty("muted", True)
        self.info.setTextFormat(Qt.RichText)
        self.info.setWordWrap(True)
        bar, top = _bar("subbar")
        top.addWidget(self.like_box)
        top.addWidget(self.btn_back)
        top.addWidget(self.top_n)
        top.addWidget(self.weigh)
        top.addWidget(self.show_dismissed)
        top.addWidget(self.info, 1)

        # --- the list
        self.table = rows.table(COLUMNS, stretch=(WHY,))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(NAME, QHeaderView.Interactive)
        self.table.setColumnWidth(NAME, 260)
        rows.fixed(self.table, BUTTONS, 430)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.cellDoubleClicked.connect(lambda *_: self._browse())
        self._buttons = rows.SelectedRowWidget(self.table, BUTTONS, self._buttons_for)
        self.empty = QLabel("")
        self.empty.setObjectName("empty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setTextFormat(Qt.RichText)

        # --- on the right of the strip
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setFixedWidth(260)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setVisible(False)
        self.btn_find = QPushButton("Refresh")
        self.btn_find.setToolTip("Look again for artists related to the ones in your library (Navidrome and "
                                 "Deezer; Qobuz isn't asked)")
        self.btn_find.setDefault(True)
        self.actions_bar = QWidget()
        al = QHBoxLayout(self.actions_bar)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(8)
        al.addStretch(1)
        for w in (self.progress, self.btn_stop, self.btn_find):
            al.addWidget(w)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(bar)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.empty, 1)

        self.btn_find.clicked.connect(self.find)
        self.btn_stop.clicked.connect(self._stop)
        self.btn_back.clicked.connect(self.back)
        self.like_box.returnPressed.connect(lambda: self.like(self.like_box.text()))
        self.show_dismissed.toggled.connect(self._fill)

        saved = cache.get("discover", "last")
        if saved and saved.get("rows"):
            self.rows = self.mine = saved["rows"]
            self.mine_text = self._found_text(len(self._visible()), saved.get("time", 0), saved.get("where", ""))
            self.info.setText(self.mine_text)
        self._fill()
        self._sync_filters()

    # ---- helpers -------------------------------------------------------------
    def _dismissed(self):
        return set(prefs.get_json(prefs.DISCOVER_DISMISSED, []) or [])

    def busy(self):
        return bool(self.worker and self.worker.isRunning())

    def _visible(self):
        dismissed = self._dismissed()
        return [(i, r) for i, r in enumerate(self.rows)
                if self.show_dismissed.isChecked() or r.get("key") not in dismissed]

    def _row(self):
        sel = sorted({i.row() for i in self.table.selectedIndexes()})
        if len(sel) != 1:
            return None
        item = self.table.item(sel[0], NAME)
        return self.rows[item.data(Qt.UserRole)] if item is not None else None

    @staticmethod
    def _found_text(n, when, where):
        stamp = time.strftime("%d %b %H:%M", time.localtime(when)) if when else ""
        text = f"{n} artist{'s' if n != 1 else ''} you don't have"
        if where:
            text += f", from {where}"
        return text + (f" at {stamp}" if stamp else "")

    # ---- finding -------------------------------------------------------------
    def _start(self, fn, waiting):
        self.worker = Worker(fn)
        self.worker.progressed.connect(self._progressed)
        self.worker.finishedFind.connect(self._finished)
        self.btn_find.setEnabled(False)
        self.like_box.setEnabled(False)
        self.btn_stop.setVisible(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.progress.setFormat("")
        self.info.setText(waiting)
        self.worker.start()

    def find(self):
        """Artists related to the ones in your library."""
        if self.busy():
            return
        nd_ok = navidrome.configured()
        folder = "" if nd_ok else library_folder()
        if not nd_ok and not folder:
            self._show_problem("Set up the Navidrome connection (or the library folder) in Settings first: "
                               "Discover starts from the artists you already have.")
            return
        where = source() if nd_ok else discover.DEEZER
        weigh, top_n, dismissed = self.weigh.isChecked(), self.top_n.value(), self._dismissed()
        self.like_name = None
        self._pending = ("mine", discover.SOURCE_LABELS[where])

        def work(progress, should_stop):
            nd = navidrome.Navidrome.from_settings() if nd_ok else None
            return discover.find_suggestions(nd, weigh, top_n, dismissed, progress=progress, should_stop=should_stop,
                                             source=where, folder=folder)
        self._start(work, "Reading your library…")

    def like(self, name):
        """Artists related to any one artist, without the ones you have."""
        name = (name or "").strip()
        if not name or self.busy():
            return
        nd_ok = navidrome.configured()
        where = source() if nd_ok else discover.DEEZER
        dismissed = self._dismissed()
        self.like_box.setText(name)
        self._pending = ("like", name)

        def work(progress, should_stop):
            progress(0, 1, name)
            nd = navidrome.Navidrome.from_settings() if nd_ok else None
            if self._library is None:
                self._library = self._read_library(nd)
            return discover.like(name, nd, where, self._library, dismissed)
        self._start(work, f"Looking for artists like {html.escape(name)}…")

    @staticmethod
    def _read_library(nd):
        if nd is not None:
            try:
                albums = nd.all_albums()
                names, _counts = discover.library_artists(albums)
                return set(names), discover.artist_ids(albums)
            except Exception:
                pass
        folder = library_folder()
        names, _counts = discover.folder_artists(folder) if folder else ({}, None)
        return set(names), {}

    def _progressed(self, n, total, artist):
        if total <= 1:
            return
        self.progress.setRange(0, total)
        self.progress.setValue(n)
        self.progress.setFormat(f"{n} of {total} — {artist}")

    def _stop(self):
        if self.worker:
            self.worker.stop()
            self.progress.setFormat("Stopping…")

    def _finished(self, found, note, error):
        stopped = bool(self.worker and self.worker._stop)
        self.worker = None
        self.btn_find.setEnabled(True)
        self.like_box.setEnabled(True)
        self.btn_stop.setVisible(False)
        self.progress.setVisible(False)
        mode, what = self._pending
        if error:
            self.info.setText(self.mine_text if self.like_name is None else self.info.text())
            self._show_problem(error)
            self.status(f"Discover: {error}", error=True)
            return
        if mode == "mine":
            self.like_name = None
            self.rows = self.mine = found
            cache.put("discover", "last", {"time": time.time(), "rows": found, "where": what})
            self._fill()
            text = self._found_text(len(self._visible()), time.time(), what)
            self.mine_text = text + (" (stopped early)" if stopped else "")
            self.info.setText(html.escape(self.mine_text) + (f". {html.escape(note)}" if note else ""))
        else:
            self.like_name = what
            self.rows = found
            self._fill()
            n = len(self._visible())
            text = f"{n} artist{'s' if n != 1 else ''} like {what} that you don't have"
            self.info.setText(html.escape(text) + (f". {html.escape(note)}" if note else ""))
        self._sync_filters()
        self._load_pictures()

    def _sync_filters(self):
        mine = self.like_name is None
        self.btn_back.setVisible(not mine)
        self.top_n.setVisible(mine)
        self.weigh.setVisible(mine and navidrome.configured())   # plays come from Navidrome

    def back(self):
        self.like_name = None
        self.like_box.clear()
        self.rows = self.mine
        self._sync_filters()
        self.info.setText(html.escape(self.mine_text))
        self._fill()

    def _show_problem(self, text):
        self._buttons.clear()
        self.table.setRowCount(0)
        self.table.setVisible(False)
        self.empty.setText(f"<span style='color:{theme.T['bad']}'>{html.escape(text)}</span>")
        self.empty.setVisible(True)

    # ---- the list ------------------------------------------------------------
    def _fill(self):
        dismissed = self._dismissed()
        shown = self._visible()
        like_mode = self.like_name is not None
        self._buttons.clear()
        self.table.setRowCount(len(shown))
        self.table.setColumnHidden(SCORE, like_mode)
        self.table.setColumnHidden(WHY, like_mode)              # every row would say "Like …"
        self.table.horizontalHeader().setSectionResizeMode(
            NAME, QHeaderView.Stretch if like_mode else QHeaderView.Interactive)
        for r, (i, s) in enumerate(shown):
            hidden = s.get("key") in dismissed
            icon = QTableWidgetItem()
            icon.setIcon(self._pictures.get(s.get("image")) or rows.letter_icon(s["name"]))
            icon.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(r, ICON, icon)
            name = QTableWidgetItem(s["name"])
            name.setData(Qt.UserRole, i)
            name.setData(rows.BOLD, True)
            sub = fans_text(s.get("fans", 0))
            if sub:
                name.setData(rows.SUB, sub)
            if hidden:
                name.setData(rows.AFTER, "hidden")
                name.setData(rows.TONE, "text3")
            name.setToolTip(s["name"])
            self.table.setItem(r, NAME, name)
            because = s.get("because", [])
            why = QTableWidgetItem(why_text(because, like_mode))
            why.setToolTip(", ".join(because))
            if hidden:
                why.setData(rows.TONE, "text3")
            self.table.setItem(r, WHY, why)
            score = QTableWidgetItem(f"{s.get('score', 0):.1f}")
            score.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            score.setData(rows.TONE, "text2")
            self.table.setItem(r, SCORE, score)
            self.table.setItem(r, BUTTONS, QTableWidgetItem(""))
        have = bool(shown)
        self.table.setVisible(have)
        self.empty.setVisible(not have)
        if not have:
            self.empty.setText(self._empty_text())
        self.countChanged.emit(len(shown))

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_filters()                    # Navidrome may have been set up since

    def _empty_text(self):
        if self.like_name is not None:
            return f"No artists like {html.escape(self.like_name)} that you don't have already."
        if self.rows:
            return "You hid every suggestion. Tick Show hidden to see them again."
        return ("Press <b>Refresh</b> to find artists related to the ones in your library, or type any artist in the "
                "<b>Artists like</b> box.<br>Related artists come from your Navidrome server and from Deezer. "
                "Qobuz isn't asked until you press a button on an artist.")

    def _buttons_for(self, row):
        item = self.table.item(row, NAME)
        if item is None:
            return None
        s = self.rows[item.data(Qt.UserRole)]
        more = rows.quiet_button("More like this", f"Artists like {s['name']} (Navidrome and Deezer, not Qobuz)")
        more.clicked.connect(lambda: self.like(s["name"]))
        search = rows.quiet_button("Search on Qobuz", "One Qobuz search for this artist")
        search.clicked.connect(self._browse)
        get = QPushButton("Download latest album")
        get.setAutoDefault(False)
        get.setToolTip("Finds the artist on Qobuz and queues their newest studio album (a few Qobuz requests)")
        get.clicked.connect(self._download)
        return rows.button_row(more, search, get)

    def _menu(self, pos):
        s = self._row()
        if s is None:
            return
        menu = QMenu(self)
        for label, fn in (("More like this", lambda: self.like(s["name"])), ("Search on Qobuz", self._browse),
                          ("Download latest album", self._download)):
            act = QAction(label, menu)
            act.triggered.connect(fn)
            menu.addAction(act)
        menu.addSeparator()
        hide = QAction("Show again" if s.get("key") in self._dismissed() else "Hide", menu)
        hide.triggered.connect(self._dismiss)
        menu.addAction(hide)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _load_pictures(self):
        urls = [s["image"] for s in self.rows if s.get("image") and s["image"] not in self._pictures][:200]
        if not urls:
            return

        def work():
            out = {}
            for url in urls:
                data = deezer.picture(url)
                if data:
                    img = QImage.fromData(data)
                    if not img.isNull():
                        out[url] = img.scaled(rows.COVER * 2, rows.COVER * 2, Qt.KeepAspectRatioByExpanding,
                                              Qt.SmoothTransformation)
            return out

        def done(images):
            for url, img in images.items():
                self._pictures[url] = rows.image_icon(img)
            if not images:
                return
            for r in range(self.table.rowCount()):
                item = self.table.item(r, NAME)
                icon = self.table.item(r, ICON)
                if item is None or icon is None:
                    continue
                url = self.rows[item.data(Qt.UserRole)].get("image")
                if url in images:
                    icon.setIcon(self._pictures[url])
        run_async(work, done, lambda _m: None)

    # ---- actions ---------------------------------------------------------------
    def _browse(self):
        s = self._row()
        if s:
            self.browseArtist.emit(s["name"])

    def _dismiss(self):
        s = self._row()
        if not s or s.get("key") is None:
            return
        dismissed = self._dismissed()
        if s["key"] in dismissed:
            dismissed.discard(s["key"])
            self.status(f"{s['name']} is back in the list.")
        else:
            dismissed.add(s["key"])
            self.status(f"Hid {s['name']}. Tick Show hidden to bring them back.")
        prefs.set_json(prefs.DISCOVER_DISMISSED, sorted(dismissed))
        self._fill()

    def _download(self):
        s = self._row()
        if not s:
            return
        name = s["name"]
        self.status(f"Looking for the latest studio album by {name} on Qobuz…")
        choice = studio.Choice.load()

        def work():
            key = matching.norm_artist(name)
            hit = next((a for a in self.session.search("artists", name, 10)
                        if matching.norm_artist(a.get("name")) == key), None)
            if hit is None:
                return None
            _n, items = self.session.artist_albums(hit["id"])
            return discover.latest_studio(items, _wiki_list(name, choice))

        def done(album):
            if album is None:
                self.status(f"Couldn't find a studio album by {name} on Qobuz — use Search on Qobuz.", error=True)
            else:
                self._queue_album(album)
        run_async(work, done, lambda m: self.status(f"Couldn't load {name} from Qobuz: {m}", error=True))

    def _queue_album(self, album):
        artist = (album.get("artist") or {}).get("name", "")
        title = album.get("title", "")
        entry = dict(src=f"https://play.qobuz.com/album/{album.get('id')}", title=f"{artist} — {title}",
                     artist=artist, album=title, album_id=album.get("id"))
        entries = self.download_tab.filter_owned([entry])
        if not entries:
            return
        added = sum(len(self.download_tab.enqueue([e["src"]], title=e["title"])) for e in entries)
        if added:
            self.status(f"Queued {artist} — {title}.")
