"""Search tab: catalogue search, favourites, artist discographies and an album details panel."""

import html

from PySide6.QtCore import QItemSelectionModel, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QActionGroup, QBrush, QColor, QDesktopServices, QIcon, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
    QPushButton, QSpinBox, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout,
    QWidget,
)

from . import cache, classify, jobs, matching, musicbrainz, prefs, rows, shortcuts, studio, theme
from .client import run_async
from .rows import segmented as _segmented
from .search_common import COVER_TTL, THUMB, WEB_URL, _image, _quality, quality_badge
from .search_details import DetailsMixin
from .search_studio import StudioListMixin
from .tiles import PLURAL, TILE, TileView

SEARCH_VIEW = "search_view"       # prefs: "covers" (default) or "list", for album results
SEARCH_ORDER = "search_order"     # prefs: "oldest" (default) or "newest", in the Covers view

KINDS = [("albums", "Albums"), ("tracks", "Tracks"), ("artists", "Artists"), ("playlists", "Playlists")]
HINTS = {
    "covers": "Tick covers to pick albums, then Download. A double-click downloads; right-click for more.",
    "albums": "Ctrl- and Shift-click pick several. A double-click downloads; right-click for more.",
    "tracks": "Ctrl- and Shift-click pick several. A double-click downloads; right-click for more.",
    "artists": "Double-click an artist to see their releases.",
    "playlists": "A double-click downloads the playlist.",
}
TAB_ORDER = [("artists", "Artists"), ("albums", "Albums"), ("tracks", "Tracks"), ("playlists", "Playlists")]
COLUMNS = ["", "Title", "Artist", "Release", "Official", "Edition", "Explicit", "Year", "Quality", "Have"]
(C_ICON, C_TITLE, C_ARTIST, C_RELEASE, C_OFFICIAL, C_EDITION, C_EXPLICIT, C_YEAR, C_QUALITY,
 C_HAVE) = range(len(COLUMNS))
ARTIST_COLUMNS = (C_TITLE, C_RELEASE, C_HAVE)     # artist results: the name, "24 releases", what you have


def row_for(item, kind):
    """Returns a dict describing one result row."""
    if kind == "albums":
        artist = (item.get("artist") or {}).get("name", "")
        return dict(
            url=f"{WEB_URL}album/{item.get('id')}", id=item.get("id"), album_id=item.get("id"),
            cover=_image(item, kind, "small"), title=item.get("title", ""), artist=artist,
            release=classify.release_kind(item), edition=classify.edition(item),
            explicit="E" if classify.is_explicit(item) else "Clean",
            year=str(item.get("release_date_original") or item.get("released_at") or "")[:4],
            quality=_quality(item), browse_artist=None, have_title=item.get("title", ""),
        )
    if kind == "tracks":
        album = item.get("album") or {}
        artist = (item.get("performer") or {}).get("name") or (album.get("artist") or {}).get("name", "")
        return dict(
            url=f"{WEB_URL}track/{item.get('id')}", id=item.get("id"), album_id=album.get("id"),
            cover=_image(item, kind), title=item.get("title", ""), artist=artist,
            release="Track", edition=classify.edition(item),
            explicit="E" if classify.is_explicit(item) else "Clean",
            year=str(album.get("release_date_original") or item.get("release_date_original") or "")[:4],
            quality=_quality(item), browse_artist=None, have_title=album.get("title", ""),
            have_artist=(album.get("artist") or {}).get("name", artist), album_title=album.get("title", ""),
        )
    if kind == "artists":
        n = item.get("albums_count")
        return dict(
            url=f"{WEB_URL}artist/{item.get('id')}", id=item.get("id"), album_id=None,
            cover=_image(item, kind), title=item.get("name", ""), artist="",
            release=f"{n} release{'s' if n != 1 else ''}" if isinstance(n, int) else "", edition="", explicit="",
            year="",
            quality="", browse_artist=(item.get("id"), item.get("name", "")), have_title="",
        )
    owner = (item.get("owner") or {}).get("name", "")
    return dict(
        url=f"{WEB_URL}playlist/{item.get('id')}", id=item.get("id"), album_id=None,
        cover=_image(item, kind), title=item.get("name", ""), artist=owner,
        release=f"Playlist · {item.get('tracks_count', '?')} tracks", edition="", explicit="", year="",
        quality="", browse_artist=None, have_title="",
    )


class SearchTab(StudioListMixin, DetailsMixin, QWidget):
    showSimilar = Signal(str)                    # artist name: list artists like them on Discover

    def __init__(self, session, download_tab, status, index_provider, parent=None):
        super().__init__(parent)
        self.session = session
        self.download_tab = download_tab
        self.status = status
        self.index_provider = index_provider
        self.net = QNetworkAccessManager(self)
        self.covers = {}
        self.cover_pix = {}           # cover url -> the cover at tile size (album results only)
        self._tile_anchor = None      # where a shift-click range starts in the Covers view
        self.pending = {}
        self.history = []
        self.current = None          # (items, kind, heading, artist)
        self.rows = []
        self.album_cache = {}
        self._details_for = None
        self.mb_check = None          # musicbrainz.ArtistCheck for the artist being browsed
        self.mb_for = None
        self.wikis = {}               # norm artist -> {"found": {...} | None, "keys": [...], "error": str}
        self._wiki_kind = {}          # (norm artist, album id) -> True when the album is on Wikipedia's list
        self._wiki_batch = None       # the WikiBatch thread that is loading lists right now
        self._wiki_pending = set()
        self._box_for = None          # the result list the Studio box was last set up for
        self._forced_details = None   # an album whose details you asked for in safe mode
        self._choice = studio.Choice()
        self._hidden_sets = None      # (release ids, labels), read once from prefs
        self._completion_cache = (None, (0, 0))
        self._details_html = ""
        self.link_handler = None      # set by the window: what to do with Qobuz links typed into the search field
        self.completion_provider = None   # set by the window: the last library check (studio albums per artist)
        self._artist_pics = {}        # picture url -> QIcon for the artist list
        self._artist_rows = None      # whether the table is set up for artists (one look) or for the rest

        # --- what to look for: the result types as tabs, how many, and your favourites
        self.query = QLineEdit()
        self.query.setPlaceholderText("Search Qobuz…")
        self.query.setClearButtonEnabled(True)
        self.kind = QComboBox()                      # holds the choice; the tabs below show it
        for key, label in KINDS:
            self.kind.addItem(label, key)
        self.kind.hide()
        self.limit = QSpinBox()
        self.limit.setRange(5, 500)
        self.limit.setValue(50)
        self.limit.setPrefix("Show ")
        self.limit.setToolTip("How many results to ask Qobuz for")
        self.btn_search = QPushButton("Search")
        self.btn_search.hide()                       # Enter in the search field at the top does this
        self.btn_favs = QPushButton("Favourites")
        self.btn_favs.setToolTip("Show your Qobuz favourites of this type")
        self.kind_tabs = {}
        self._kind_group = QButtonGroup(self)
        tabs_bar = QWidget()
        tabs_bar.setObjectName("subbar")
        tabs_bar.setAttribute(Qt.WA_StyledBackground, True)
        tabs_bar.setFixedHeight(44)
        bar = QHBoxLayout(tabs_bar)
        bar.setContentsMargins(16, 0, 16, 0)
        bar.setSpacing(0)
        for n, (key, label) in enumerate(TAB_ORDER):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setProperty("strip", True)
            b.setFocusPolicy(Qt.TabFocus)
            b.setAutoDefault(False)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=key: self._kind_tab_clicked(k))
            self._kind_group.addButton(b)
            self.kind_tabs[key] = b
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.limit)
        bar.addSpacing(8)
        bar.addWidget(self.btn_favs)
        self.kind.currentIndexChanged.connect(lambda _i: self._sync_kind_tabs())
        self.kind.setCurrentIndex(self.kind.findData("artists"))
        self._sync_kind_tabs()

        # --- the heading: where you are, the name large, the facts under it, and the main actions
        self.btn_back = QPushButton("← Back")
        self.btn_back.setProperty("quiet", True)
        self.btn_back.setEnabled(False)
        self.crumb = QLabel("")
        self.crumb.setProperty("muted", True)
        self.heading = QLabel("")
        self.heading.setTextFormat(Qt.RichText)
        self.heading.setWordWrap(True)
        self.btn_similar = QPushButton("Similar artists")
        self.btn_similar.setToolTip("Artists like this one that you don't have yet (from Navidrome and Deezer; "
                                    "Qobuz isn't asked)")
        self.btn_similar.setAutoDefault(False)
        self.btn_similar.setVisible(False)
        self.btn_discog = QPushButton("Download discography")
        self.btn_discog.setToolTip("Queue every release shown below (the type filters and explicit preference apply)")
        self.btn_discog.setVisible(False)
        self.btn_queue = QPushButton("Download selected")
        self.btn_queue.setDefault(True)
        self.btn_queue.setEnabled(False)
        crumb_row = QHBoxLayout()
        crumb_row.setSpacing(6)
        crumb_row.addWidget(self.btn_back)
        crumb_row.addWidget(self.crumb, 1)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(self.heading, 1)
        title_row.addWidget(self.btn_similar, 0, Qt.AlignBottom)
        title_row.addWidget(self.btn_discog, 0, Qt.AlignBottom)
        title_row.addWidget(self.btn_queue, 0, Qt.AlignBottom)

        # --- the release types as buttons with counts; the list, the order and the view beside them
        self.type_boxes = {}
        chips = QHBoxLayout()
        chips.setSpacing(6)
        for kind in classify.KINDS:
            cb = QPushButton(PLURAL.get(kind, kind))
            cb.setCheckable(True)
            cb.setChecked(True)
            cb.setProperty("chip", True)
            cb.setAutoDefault(False)
            cb.setCursor(Qt.PointingHandCursor)
            cb.setToolTip(f"Show or hide {PLURAL.get(kind, kind).lower()}")
            cb.toggled.connect(self._refilter)
            self.type_boxes[kind] = cb
            chips.addWidget(cb)
        chips.addStretch(1)

        # the studio-album list: Wikipedia's or Qobuz's (the combo box holds the choice, the two buttons show it)
        self.studio_box = QComboBox()
        self.studio_box.addItem("Studio albums: Qobuz", studio.QOBUZ)
        self.studio_box.addItem("Studio albums: Wikipedia", studio.WIKI)
        self.studio_box.hide()
        self.studio_seg, self.studio_buttons = _segmented([("Wikipedia", studio.WIKI), ("Qobuz", studio.QOBUZ)],
                                                          self._studio_seg_clicked)
        self.studio_seg.setToolTip("Which list decides what counts as a studio album for this artist "
                                   "(remembered per artist)")
        self.studio_seg.setVisible(False)
        self.btn_compare = QPushButton("Compare lists…")
        self.btn_compare.setProperty("quiet", True)
        self.btn_compare.setToolTip("Qobuz's and Wikipedia's studio albums side by side; correct the list there")
        self.btn_compare.setVisible(False)
        chips.addWidget(self.studio_seg)
        chips.addWidget(self.btn_compare)
        chips.addSpacing(8)

        self.order_box = QComboBox()
        self.order_box.addItem("Oldest first", "oldest")
        self.order_box.addItem("Newest first", "newest")
        self.order_box.setCurrentIndex(max(0, self.order_box.findData(prefs.get_str(SEARCH_ORDER, "oldest"))))
        self.order_box.hide()
        self.order_seg, self.order_buttons = _segmented([("Oldest", "oldest"), ("Newest", "newest")],
                                                        self._order_seg_clicked)
        self.order_seg.setToolTip("The order of the covers inside each group")
        self.view_box = QComboBox()
        self.view_box.addItem("Covers", "covers")
        self.view_box.addItem("List", "list")
        self.view_box.setCurrentIndex(max(0, self.view_box.findData(prefs.get_str(SEARCH_VIEW, "covers"))))
        self.view_box.hide()

        # filters that are set once and left alone: in the View menu
        self.prefer_explicit = QCheckBox("Prefer explicit versions")
        self.prefer_explicit.setChecked(prefs.get_bool(prefs.PREFER_EXPLICIT, True))
        self.official_only = QCheckBox("Official releases only")
        self.official_only.setChecked(prefs.get_bool(prefs.MB_OFFICIAL_ONLY, True))
        self.show_hidden = QCheckBox("Show releases I've hidden")
        for cb in (self.prefer_explicit, self.official_only, self.show_hidden):
            cb.hide()
            cb.toggled.connect(self._refilter)
        self.btn_view = QPushButton("View")
        self.btn_view.setProperty("menu", True)
        self.btn_view.setToolTip("Covers or list, and the filters you rarely change")
        self.view_menu = QMenu(self)
        group = QActionGroup(self)
        self.view_actions = {}
        for key, label in (("covers", "Covers"), ("list", "List with every column")):
            a = self.view_menu.addAction(label)
            a.setCheckable(True)
            a.setData(key)
            group.addAction(a)
            a.triggered.connect(lambda _c=False, k=key: self._view_menu_chosen(k))
            self.view_actions[key] = a
        self.view_menu.addSeparator()
        self.filter_actions = {}
        tips = {self.prefer_explicit: "Hide a clean release when its explicit version is listed. Releases that only "
                                      "exist clean stay.",
                self.official_only: "On artist pages: hide releases MusicBrainz lists as bootlegs or doesn't know at "
                                    "all (radio broadcasts, unofficial compilations…)",
                self.show_hidden: "Show releases and labels you've hidden (right-click to unhide them)"}
        for cb, tip in tips.items():
            a = self.view_menu.addAction(cb.text())
            a.setCheckable(True)
            a.setChecked(cb.isChecked())
            a.setToolTip(tip)
            a.toggled.connect(cb.setChecked)
            cb.toggled.connect(a.setChecked)
            self.filter_actions[cb] = a
        self.view_menu.setToolTipsVisible(True)
        self.btn_view.setMenu(self.view_menu)
        chips.addWidget(self.order_seg)
        chips.addWidget(self.btn_view)
        self._sync_view_controls()

        self.mb_label = QLabel(musicbrainz.LIMITATION)
        self.mb_label.setProperty("muted", True)
        self.mb_label.setWordWrap(True)
        self.mb_label.setVisible(False)

        head = QWidget()
        h_lay = QVBoxLayout(head)
        h_lay.setContentsMargins(16, 10, 16, 12)
        h_lay.setSpacing(6)
        h_lay.addLayout(crumb_row)
        h_lay.addLayout(title_row)
        h_lay.addSpacing(4)
        h_lay.addLayout(chips)
        h_lay.addWidget(self.mb_label)
        self.head = head
        self.chips_row = chips

        # --- results: the list, the covers, or a message when there is nothing to show
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("results")
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setIconSize(QSize(THUMB, THUMB))
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(THUMB + 8)
        self.table.setSortingEnabled(True)
        self.table.setWordWrap(False)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(C_ICON, QHeaderView.Fixed)
        self.table.setColumnWidth(C_ICON, THUMB + 16)
        hh.setSectionResizeMode(C_TITLE, QHeaderView.Stretch)
        for c in range(C_ARTIST, len(COLUMNS)):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.horizontalHeaderItem(C_HAVE).setToolTip(
            "✔ = found in your library folder · ↓ = in qobuz-dl's download history")

        self.tiles = TileView()
        self.tiles.setObjectName("results")
        self.empty = QLabel()
        self.empty.setObjectName("empty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setTextFormat(Qt.RichText)
        self.views = QStackedWidget()
        self.views.addWidget(self.table)
        self.views.addWidget(self.tiles)
        self.views.addWidget(self.empty)

        # --- details: a panel on the right while something is selected
        self.details = QTextBrowser()
        self.details.setObjectName("details")
        self.details.setOpenExternalLinks(True)
        self.details.setHtml(self._empty_details())
        self.btn_detail_dl = QPushButton("Download this album")
        self.btn_detail_dl.setEnabled(False)
        self.btn_detail_dl.setVisible(False)
        self.btn_detail_load = QPushButton("Load details (1 Qobuz request)")
        self.btn_detail_load.setVisible(False)
        self.btn_open = QPushButton("Open on Qobuz")
        self.btn_copy = QPushButton("Copy links")
        det_title = QLabel("Details")
        det_title.setProperty("heading", True)
        self.btn_close_details = QPushButton("✕")
        self.btn_close_details.setProperty("quiet", True)
        self.btn_close_details.setToolTip("Close the details (they open again when you pick something else)")
        self.btn_close_details.setFixedWidth(30)
        det_head = QHBoxLayout()
        det_head.setContentsMargins(16, 10, 8, 0)
        det_head.addWidget(det_title)
        det_head.addStretch(1)
        det_head.addWidget(self.btn_close_details)
        det_buttons = QHBoxLayout()
        det_buttons.setSpacing(6)
        det_buttons.addWidget(self.btn_open)
        det_buttons.addWidget(self.btn_copy)
        det_buttons.addStretch(1)
        det_foot = QVBoxLayout()
        det_foot.setContentsMargins(16, 6, 16, 14)
        det_foot.setSpacing(6)
        det_foot.addWidget(self.btn_detail_load)
        det_foot.addWidget(self.btn_detail_dl)
        det_foot.addLayout(det_buttons)
        det_box = QVBoxLayout()
        det_box.setContentsMargins(1, 0, 0, 0)
        det_box.setSpacing(0)
        det_box.addLayout(det_head)
        det_box.addWidget(self.details, 1)
        det_box.addLayout(det_foot)
        self.details_panel = QWidget()
        self.details_panel.setObjectName("side")
        self.details_panel.setAttribute(Qt.WA_StyledBackground, True)
        self.details_panel.setLayout(det_box)
        self.details_panel.setMinimumWidth(280)
        self.details_panel.setVisible(False)
        self._details_closed = False

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(1)
        split.setChildrenCollapsible(False)
        split.addWidget(self.views)
        split.addWidget(self.details_panel)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setSizes([900, 320])

        # --- the line under the results
        self.hint = QLabel("")
        self.hint.setProperty("muted", True)
        self.count_label = QLabel("")
        self.count_label.setProperty("muted", True)
        foot = QWidget()
        foot.setObjectName("foot")
        foot.setAttribute(Qt.WA_StyledBackground, True)
        foot.setFixedHeight(30)
        f_lay = QHBoxLayout(foot)
        f_lay.setContentsMargins(16, 0, 16, 0)
        f_lay.addWidget(self.count_label)
        f_lay.addStretch(1)
        f_lay.addWidget(self.hint)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(tabs_bar)
        lay.addWidget(head)
        lay.addWidget(split, 1)
        lay.addWidget(foot)
        for cb in self.type_boxes.values():
            cb.hide()
        self.btn_view.hide()
        self.head.hide()
        self._show_empty()

        self._detail_timer = QTimer(self)
        self._detail_timer.setSingleShot(True)
        self._detail_timer.setInterval(500)     # a pause before asking Qobuz about the selected album
        self._detail_timer.timeout.connect(self._load_details)

        self.query.returnPressed.connect(self.search)
        self.btn_search.clicked.connect(self.search)
        self.btn_favs.clicked.connect(self.favorites)
        self.btn_queue.clicked.connect(self.download_selected)
        self.btn_open.clicked.connect(self.open_selected)
        self.btn_copy.clicked.connect(self.copy_selected)
        self.btn_back.clicked.connect(self.back)
        self.btn_discog.clicked.connect(self.download_discography)
        self.studio_box.activated.connect(self._studio_chosen)
        self.btn_close_details.clicked.connect(self._close_details)
        self.btn_compare.clicked.connect(self._compare)
        self.btn_similar.clicked.connect(lambda: self.current and self.current[3] and
                                         self.showSimilar.emit(self.current[3]))
        self.btn_detail_dl.clicked.connect(self._download_detail_album)
        self.btn_detail_load.clicked.connect(self._load_details_now)
        self.table.cellDoubleClicked.connect(self._double_clicked)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.itemSelectionChanged.connect(lambda: self._detail_timer.start())
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.view_box.activated.connect(self._view_chosen)
        self.order_box.activated.connect(self._view_chosen)
        self.view_box.currentIndexChanged.connect(lambda _i: self._sync_view_controls())
        self.order_box.currentIndexChanged.connect(lambda _i: self._sync_view_controls())
        canvas = self.tiles.canvas
        canvas.picked.connect(self._tile_picked)
        canvas.ranged.connect(self._tile_ranged)
        canvas.opened.connect(lambda i: self._double_clicked(self._table_row(i), 0))
        canvas.menuAsked.connect(self._tile_menu)
        runner = getattr(download_tab, "runner", None)   # the download queue: its state shows on the covers
        if runner is not None:
            runner.jobAdded.connect(self._queue_changed)
            runner.jobChanged.connect(self._queue_changed)
            runner.queueChanged.connect(self._queue_changed)
            runner.progress.connect(self._queue_changed)
            runner.progressIdle.connect(self._queue_changed)

    # ---- the controls that stand for a hidden combo box ---------------------------------
    def _sync_kind_tabs(self):
        key = self.kind.currentData()
        for k, b in self.kind_tabs.items():
            b.setChecked(k == key)

    def _kind_tab_clicked(self, key):
        self.kind.setCurrentIndex(self.kind.findData(key))
        if len(self.query.text().strip()) >= 2 and not shortcuts.links_in(self.query.text()):
            self.search()

    def _studio_seg_clicked(self, source):
        self.studio_box.setCurrentIndex(self.studio_box.findData(source))
        self._studio_chosen(self.studio_box.currentIndex())

    def _sync_studio_seg(self):
        source = self.studio_box.currentData()
        for value, b in self.studio_buttons.items():
            b.setChecked(value == source)

    def _order_seg_clicked(self, value):
        self.order_box.setCurrentIndex(self.order_box.findData(value))
        self._view_chosen()

    def _view_menu_chosen(self, key):
        self.view_box.setCurrentIndex(self.view_box.findData(key))
        self._view_chosen()

    def _sync_view_controls(self):
        for key, a in self.view_actions.items():
            a.setChecked(self.view_box.currentData() == key)
        for value, b in self.order_buttons.items():
            b.setChecked(self.order_box.currentData() == value)
        covers = self._covers_on()
        self.order_seg.setEnabled(covers)
        self.order_seg.setVisible(covers)
        self.view_actions["covers"].setEnabled(self.view_box.isEnabled())
        self.view_actions["list"].setEnabled(self.view_box.isEnabled())
        for cb, a in self.filter_actions.items():
            a.setEnabled(cb.isEnabled())

    def _show_empty(self, title="", text=""):
        """The results area as a message: before the first search, or when nothing matches."""
        if not title:
            title = "Find music"
            text = ("Search for an artist, an album or a track in the field at the top, or paste a Qobuz link "
                    "there to download it.")
        t = theme.T
        self.empty.setText(f"<div style='font-size:17px; font-weight:600; color:{t['text']}'>{html.escape(title)}</div>"
                           f"<p style='color:{t['text2']}'>{html.escape(text)}</p>")
        self.views.setCurrentWidget(self.empty)

    def _detail_download_on(self, on):
        """"Download this album" is there only when the details show one album you can download."""
        self.btn_detail_dl.setEnabled(on)
        self.btn_detail_dl.setVisible(on)

    def _close_details(self):
        self._details_closed = True
        self.details_panel.setVisible(False)

    # ---- loading -------------------------------------------------------------
    def _busy(self, text):
        self.head.show()
        self.heading.setText(f"<span style='color:{theme.T['text2']}'>{html.escape(text)}</span>")
        for b in (self.btn_search, self.btn_favs):
            b.setEnabled(False)

    def _ready(self):
        for b in (self.btn_search, self.btn_favs):
            b.setEnabled(True)

    def _fail(self, message):
        self._ready()
        self.heading.setText("")
        self.head.setVisible(self.current is not None)
        self.status(f"Search failed: {message}", error=True)

    def search(self):
        q = self.query.text().strip()
        links = shortcuts.links_in(q)
        if links and self.link_handler is not None:        # a pasted Qobuz link is a download, not a search
            self.link_handler(links)
            self.query.clear()
            return
        if len(q) < 2:
            self.status("Type at least two characters to search.")
            return
        kind, limit, label = self.kind.currentData(), self.limit.value(), self.kind.currentText().lower()
        self._busy(f"Searching {label} for “{q}”…")
        run_async(lambda: self.session.search(kind, q, limit),
                  lambda items: self.show(items, kind, f"{label.capitalize()} for “{q}”"),
                  self._fail)

    def favorites(self):
        kind = self.kind.currentData()
        label = self.kind.currentText().lower()
        self._busy(f"Loading your favourite {label}…")
        run_async(lambda: self.session.favorites(kind),
                  lambda items: self.show(items, kind, f"Your favourite {label}"),
                  self._fail)

    def search_artist(self, name):
        """Used by Discover: one Qobuz artist search for this name, started by your click."""
        self.kind.setCurrentIndex(self.kind.findData("artists"))
        self.query.setText(name)
        self.search()

    def browse_artist(self, artist_id, name):
        self._busy(f"Loading releases by {name}…")

        def done(result):
            artist_name, items = result
            self.show(items, "albums", f"Releases by {artist_name or name}", push=True, artist=artist_name or name)
        run_async(lambda: self.session.artist_albums(artist_id), done, self._fail)

    def show(self, items, kind, heading, push=False, artist=None):
        self._ready()
        self._forget_wiki_errors()
        if self._wiki_batch is not None:
            self._wiki_batch.stop()               # a new list: stop loading for the old one
            self._wiki_batch, self._wiki_pending = None, set()
        if push and self.current:
            self.history.append(self.current)
        elif not push:
            self.history.clear()
        self.current = (items, kind, heading, artist)
        self._render_current()
        if self.session.label:
            self.status(f"Logged in to Qobuz ({self.session.label})")

    def back(self):
        if self.history:
            self.current = self.history.pop()
            self._render_current()

    def refresh_marks(self):
        """Called when the library index changes."""
        if self.current:
            self._render_current(keep_scroll=True)

    def _start_mb(self, artist, items):
        self.mb_check = None
        self.mb_for = artist
        self.mb_label.setText(f"Checking {artist}'s releases on MusicBrainz…")
        self.mb_label.setToolTip(musicbrainz.LIMITATION)
        self.mb_label.setVisible(True)

        def done(check, a=artist):
            if self.mb_for != a:
                return
            self.mb_check = check
            if check.artist is None:
                self.mb_label.setText(f"{a} isn't on MusicBrainz, so releases can't be checked; "
                                      "the backup rules are used instead.")
            else:
                self.mb_label.setText("")
            self.mb_label.setVisible(bool(self.mb_label.text()))
            if self.current and self.current[3] == a:
                self._render_current(keep_scroll=True)

        def fail(msg, a=artist):
            if self.mb_for == a:
                self.mb_label.setText(f"The MusicBrainz check failed ({msg}), so releases are shown unverified.")
                self.mb_label.setVisible(True)
        run_async(lambda: musicbrainz.ArtistCheck(artist).prepare(items), done, fail)

    def _kind_qobuz(self, item):
        """Release type: MusicBrainz's when it confirmed the release, otherwise the guess."""
        if self.mb_check is not None:
            status, kind = self.mb_check.verdict(item)
            if status == musicbrainz.OFFICIAL and kind:
                return kind
        return classify.release_kind(item)

    def _official(self, item, artist):
        """(label, tooltip, colour) for the Official column."""
        reason = musicbrainz.suspicion(item, artist)
        if self.mb_check is not None and self.mb_check.artist is not None:
            status, _ = self.mb_check.verdict(item)
            if status == musicbrainz.OFFICIAL:
                return "Official", "Listed as an official release on MusicBrainz", QColor(theme.OK)
            if status == musicbrainz.BOOTLEG:
                return "Bootleg", "MusicBrainz lists this as a bootleg", QColor(theme.ERROR)
            tip = "MusicBrainz doesn't know this release" + (f"; {reason}" if reason else "")
            return "Unverified", tip, QColor(theme.WARN)
        if reason:
            return "⚠ Likely unofficial", reason[:1].upper() + reason[1:], QColor(theme.WARN)
        return "", "", None

    def _hidden(self, item):
        if self._hidden_sets is None:
            self._hidden_sets = (set(prefs.get_json(prefs.HIDDEN_RELEASES, []) or []),
                                 set(prefs.get_json(prefs.HIDDEN_LABELS, []) or []))
        hidden_ids, hidden_labels = self._hidden_sets
        label = str((item.get("label") or {}).get("name", "")).strip().lower()
        return str(item.get("id")) in hidden_ids or (label and label in hidden_labels)

    def _render_current(self, keep_scroll=False):
        items, kind, heading, artist = self.current
        self.btn_back.setEnabled(bool(self.history))
        self.btn_back.setVisible(bool(self.history))
        self.crumb.setText(html.escape(self.history[-1][2]) if self.history else "")
        self.btn_discog.setVisible(artist is not None)
        self.btn_similar.setVisible(artist is not None)
        self._kind_shown = kind
        self.head.show()
        self._choice = studio.Choice.load()
        main = self._list_artist()                   # the artist the Studio box is about (None: not albums)
        self.studio_seg.setVisible(main is not None)
        self.btn_compare.setVisible(main is not None)
        if main is not None:
            self.studio_box.blockSignals(True)
            self.studio_box.setCurrentIndex(self.studio_box.findData(self._choice.source_for(main)))
            self.studio_box.blockSignals(False)
            self._sync_studio_seg()
            self.studio_seg.setToolTip(f"Which list decides what counts as a studio album for {main} "
                                       "(remembered for this artist)")
        self._ensure_wikis()
        self.mb_label.setVisible(artist is not None and bool(self.mb_label.text()))
        self.official_only.setEnabled(artist is not None)
        if artist is not None and self.mb_for != artist:
            self._start_mb(artist, items)
        elif artist is None:
            self.mb_for, self.mb_check = None, None
        t = theme.T
        heading_html = f"<span style='font-size:16px; font-weight:600'>{html.escape(heading)}</span>"
        if artist is not None:                      # an artist's page: the name, then the facts under it
            heading_html = f"<span style='font-size:24px; font-weight:600'>{html.escape(artist)}</span>"
        counted = artist if artist is not None else (main if main is not None and self._wiki_entry(main) else None)
        if counted is not None:
            done, total = self._completion(items, counted)
            wiki_on = self._wiki_entry(counted) is not None
            if total:
                heading_html += ("<br>" if artist is not None else " &nbsp;·&nbsp; ")
                heading_html += (f"<span style='color:{t['text2']}'><span style='color:{theme.OK}'>{done} of "
                                 f"{total}</span> {'official ' if self._mb_ready() and not wiki_on else ''}"
                                 f"studio albums in your library"
                                 + (" (Wikipedia's list)" if wiki_on else "") + "</span>")
        self.heading.setText(heading_html)
        counts = self._type_counts(items, kind) if kind == "albums" else {}
        for k, cb in self.type_boxes.items():
            cb.setEnabled(kind == "albums")
            n = counts.get(k, 0)
            cb.setText(f"{PLURAL.get(k, k)}  {n}" if kind == "albums" else PLURAL.get(k, k))
            cb.setVisible(kind == "albums" and (n > 0 or not cb.isChecked()))
        self.prefer_explicit.setEnabled(kind in ("albums", "tracks"))
        self.btn_view.setVisible(kind in ("albums", "tracks"))
        self.hint.setText(HINTS.get(kind if kind != "albums" or not self._covers_on(kind) else "covers", ""))
        scroll = self.table.verticalScrollBar().value()
        self._fill(self._filtered(items, kind), kind, len(items))
        if keep_scroll:
            self.table.verticalScrollBar().setValue(scroll)

    def _mb_ready(self):
        return self.mb_check is not None and self.mb_check.artist is not None

    def _completion(self, items, artist):
        """(owned, total) studio albums for the browsed artist (cached until something it uses changes)."""
        index = self.index_provider()
        if index is None:
            return 0, 0
        key = (id(items), artist, id(self.mb_check), id(index), len(index.artists),
               id(self.wikis.get(matching.norm_artist(artist))), self._choice.source_for(artist))
        if self._completion_cache[0] == key:
            return self._completion_cache[1]
        result = self._count_completion(items, artist, index)
        self._completion_cache = (key, result)
        return result

    def _count_completion(self, items, artist, index):
        entry = self._wiki_entry(artist)
        if entry is not None:
            albums = entry["found"]["albums"]
            return sum(1 for w in albums if index.status(None, artist, w["title"]) == "library"), len(albums)
        seen, total, owned = set(), 0, 0
        for i in classify.dedupe(items):
            if self._kind(i) != "Studio album":
                continue
            if self._mb_ready() and self.mb_check.verdict(i)[0] != musicbrainz.OFFICIAL:
                continue
            if not self._mb_ready() and musicbrainz.suspicion(i, artist):
                continue
            key = musicbrainz.norm_title(i.get("title"))
            if key in seen:
                continue
            seen.add(key)
            total += 1
            if index.status(i.get("id"), (i.get("artist") or {}).get("name", artist), i.get("title", "")) == "library":
                owned += 1
        return owned, total

    def _type_counts(self, items, kind):
        """How many releases of each type the other filters leave: the numbers on the type buttons."""
        counts = {}
        for i in self._filtered(items, kind, types=False):
            k = classify.filter_kind(self._kind(i))
            counts[k] = counts.get(k, 0) + 1
        return counts

    def _filtered(self, items, kind, types=True):
        artist = self.current[3] if self.current else None
        if not self.show_hidden.isChecked():
            items = [i for i in items if not self._hidden(i)]
        if kind == "albums":
            items = classify.dedupe(items)
        if kind in ("albums", "tracks") and self.prefer_explicit.isChecked():
            items = classify.prefer_explicit(items)
        if kind == "albums" and types:
            allowed = {k for k, cb in self.type_boxes.items() if cb.isChecked()}
            items = [i for i in items if classify.filter_kind(self._kind(i)) in allowed]
        if kind == "albums" and artist is not None and self.official_only.isChecked() \
                and not self._wiki_entry(artist):
            if self._mb_ready():
                items = [i for i in items if self.mb_check.verdict(i)[0] == musicbrainz.OFFICIAL]
            elif self.mb_check is not None:   # artist not on MusicBrainz: use the backup rules
                items = [i for i in items if not musicbrainz.suspicion(i, artist)]
        return items

    def _refilter(self):
        prefs.set_value(prefs.PREFER_EXPLICIT, self.prefer_explicit.isChecked())
        prefs.set_value(prefs.MB_OFFICIAL_ONLY, self.official_only.isChecked())
        if self.current:
            self._render_current()

    def _fill(self, items, kind, total):
        index = self.index_provider()
        self._artist_look(kind == "artists")
        queue = self._queue_maps()
        studios = self._studio_counts() if kind == "artists" else {}
        self.table.setSortingEnabled(False)
        self.table.clearContents()
        self.table.setRowCount(len(items))
        self.rows = []
        for r, item in enumerate(items):
            row = row_for(item, kind)
            row["kind"] = kind
            row["item"] = item
            if kind == "albums":
                row["release"] = self._kind(item)
            self.rows.append(row)
            icon_item = QTableWidgetItem()
            icon_item.setData(Qt.UserRole, len(self.rows) - 1)
            self.table.setItem(r, C_ICON, icon_item)
            have = ""
            if index is not None and kind in ("albums", "tracks"):
                state = index.status(row["album_id"], row.get("have_artist", row["artist"]), row["have_title"])
                have = {"library": "✔", "history": "↓"}.get(state, "")
                row["state"] = state
            official, official_tip, official_colour = ("", "", None)
            if kind == "albums":
                official, official_tip, official_colour = self._official(item, self.current[3] if self.current else None)
                row["official"] = official
            values = {C_TITLE: row["title"], C_ARTIST: row["artist"], C_RELEASE: row["release"],
                      C_OFFICIAL: official, C_EDITION: row["edition"], C_EXPLICIT: row["explicit"],
                      C_YEAR: row["year"], C_QUALITY: row["quality"], C_HAVE: have}
            for c, text in values.items():
                cell = QTableWidgetItem(str(text))
                cell.setToolTip(str(text))
                if c in (C_EXPLICIT, C_HAVE, C_YEAR):
                    cell.setTextAlignment(Qt.AlignCenter)
                if c == C_HAVE and have:
                    cell.setForeground(QBrush(QColor(theme.OK)))
                    cell.setToolTip("In your library" if have == "✔" else "In the download history")
                if c == C_OFFICIAL and official:
                    cell.setToolTip(official_tip)
                    if official_colour is not None:
                        cell.setForeground(QBrush(official_colour))
                if self._hidden(item):
                    cell.setForeground(QBrush(QColor(theme.MUTED)))
                self.table.setItem(r, c, cell)
            if kind == "artists":
                self._artist_cells(r, row, studios.get(matching.norm_artist(row["title"])), queue, index)
            elif row["cover"]:
                self._cover(row["cover"], icon_item)
        self.table.setSortingEnabled(True)
        hidden = total - len(items)
        if kind == "artists":
            self.count_label.setText(f"{len(items)} artist{'s' if len(items) != 1 else ''}")
        else:
            self.count_label.setText(f"{len(items)} shown" + (f" · {hidden} hidden by filters" if hidden else ""))
        self._fill_tiles(kind)

    # ---- the Covers view: the same rows as tiles ---------------------------------
    def _covers_on(self, kind=None):
        kind = kind if kind is not None else (self.current[1] if self.current else None)
        return kind == "albums" and self.view_box.currentData() == "covers"

    def _view_chosen(self, _index=None):
        prefs.set_value(SEARCH_VIEW, self.view_box.currentData())
        prefs.set_value(SEARCH_ORDER, self.order_box.currentData())
        if self.current:
            self._fill_tiles(self.current[1])
            kind = self.current[1]
            self.hint.setText(HINTS.get(kind if kind != "albums" or not self._covers_on(kind) else "covers", ""))

    def _fill_tiles(self, kind):
        self.view_box.setEnabled(kind == "albums")
        self.order_box.setEnabled(self._covers_on(kind))
        self._sync_view_controls()
        if not self.rows:
            self.tiles.canvas.set_entries([], [])
            total = len(self.current[0]) if self.current else 0
            if total:
                self._show_empty("Everything here is filtered out",
                                 f"All {total} results are hidden by the filters above. Switch a type back on, "
                                 "or look in the View menu.")
            else:
                self._show_empty("Nothing found", "Qobuz has nothing under that name. Check the spelling, or try "
                                 "another tab: Artists, Albums, Tracks or Playlists.")
            self._selection_changed()
            return
        if not self._covers_on(kind):
            self.views.setCurrentWidget(self.table)
            self.tiles.canvas.set_entries([], [])
            self._selection_changed()
            return
        newest = self.order_box.currentData() == "newest"
        queue = self._queue_maps()
        entries = []
        for i, row in enumerate(self.rows):
            state = row.get("state", "")
            badge, hires = quality_badge(row["item"])
            entries.append(dict(i=i, title=row["title"], group=classify.filter_kind(row["release"]),
                                cover=row["cover"], owned=state == "library", muted=self._hidden(row["item"]),
                                badge=badge, hires=hires, year=row["year"] or ("0000" if not newest else "9999"),
                                **self._tile_state(row, queue)))
        entries.sort(key=lambda e: (e["year"], e["title"].lower()), reverse=newest)
        canvas = self.tiles.canvas
        for e in entries:
            if e["cover"] in self.cover_pix and e["cover"] not in canvas.pix:
                canvas.pix[e["cover"]] = self.cover_pix[e["cover"]]
        canvas.set_entries(entries, classify.KINDS)
        self.views.setCurrentWidget(self.tiles)
        self._selection_changed()

    # ---- the download queue on the covers ------------------------------------------
    def _queue_maps(self):
        runner = getattr(self.download_tab, "runner", None)
        return jobs.album_jobs(runner.jobs) if runner is not None else ({}, {})

    @staticmethod
    def _job_of(queue, album_id, *titles):
        """The newest download job for an album (by its Qobuz id, else by "Artist — Title"), or None. A stopped
        one counts as not queued."""
        by_id, by_title = queue
        job = by_id.get(str(album_id)) if album_id else None
        for t in titles:
            if job is None and t:
                job = by_title.get(t.casefold())
        return job if job is not None and job.status != "stopped" else None

    def _tile_state(self, row, queue):
        """The parts of a cover that follow the download queue: job, percent, caption and tooltip."""
        artist = self.current[3] if self.current else None
        who = artist or row["artist"]
        job = self._job_of(queue, row.get("album_id"), f"{who} — {row['title']}",
                           f"{who} — {row['title']} ({row['edition']})" if row["edition"] else "")
        state = row.get("state", "")
        doing, _dot = jobs.job_state(job)
        if not doing and state == "history":
            doing = "Downloaded"
        official = row.get("official", "").replace("⚠ ", "")
        parts = [row["year"], row["edition"], official if official not in ("", "Official") else "", doing]
        if artist is None:
            parts.insert(0, row["artist"])
        where = ("In your library" if state == "library" else
                 "Downloaded, not in your library yet" if state == "history" else "Not in your library")
        tip = row["title"] + (f" ({row['edition']})" if row["edition"] else "") + "\n" + \
            (row["quality"] + "\n" if row["quality"] else "") + where + (f"\n{doing}" if job is not None else "")
        return dict(caption=" · ".join(x for x in parts if x), tip=tip,
                    job=job.status if job is not None else "", percent=job.percent if job is not None else 0)

    def _queue_changed(self, *_args):
        """Something was queued, started, moved on or finished: refresh the marks without rebuilding the list."""
        if not self.current or not self.rows:
            return
        queue = self._queue_maps()
        kind = self.current[1]
        canvas = self.tiles.canvas
        if kind == "albums" and canvas.entries:
            canvas.update_entries({i: self._tile_state(self.rows[i], queue) for i in canvas.entries})
        elif kind == "artists":
            studios = self._studio_counts()
            index = self.index_provider()
            for r in range(self.table.rowCount()):
                row = self._row(r)
                if row is not None:
                    self._artist_have(r, studios.get(matching.norm_artist(row["title"])), queue, index)

    # ---- the artist list --------------------------------------------------------------
    def _artist_look(self, on):
        """Artist results as the design has them: a picture and the name, "24 releases", and how many of their
        studio albums you have. The other result types keep every column."""
        if self._artist_rows == on:
            return
        self._artist_rows = on
        t = self.table
        hh = t.horizontalHeader()
        if not hasattr(self, "_lines"):
            self._lines = rows.Lines(t, rows.ROW)
        for c in range(len(COLUMNS)):
            t.setColumnHidden(c, on and c not in ARTIST_COLUMNS)
        for c in ARTIST_COLUMNS:
            t.setItemDelegateForColumn(c, self._lines if on else None)
        hh.setVisible(not on)
        t.verticalHeader().setDefaultSectionSize(rows.ROW if on else THUMB + 8)
        hh.setSectionResizeMode(C_TITLE, QHeaderView.ResizeToContents if on else QHeaderView.Stretch)
        hh.setMaximumSectionSize(360 if on else -1)          # a very long name doesn't push the rest away
        hh.setSectionResizeMode(C_RELEASE, QHeaderView.Fixed if on else QHeaderView.ResizeToContents)
        if on:
            t.setColumnWidth(C_RELEASE, 100)
        hh.setSectionResizeMode(C_HAVE, QHeaderView.Stretch if on else QHeaderView.ResizeToContents)

    def _studio_counts(self):
        """{artist name: ArtistCompletion} from the last library check (kept on this computer; nothing is asked
        online)."""
        found = {}
        for c in (self.completion_provider() if self.completion_provider else None) or []:
            if c.total:
                for name in [c.artist, *(c.names or [])]:
                    found.setdefault(matching.norm_artist(name), c)
        return found

    def _artist_cells(self, r, row, studio_count, queue, index):
        name = self.table.item(r, C_TITLE)
        name.setData(rows.BOLD, True)
        url = row["cover"]
        name.setData(Qt.DecorationRole, self._artist_pics.get(url) or rows.letter_icon(row["title"]))
        if url and url not in self._artist_pics:
            self._cover(url, name, artist=True)
        releases = self.table.item(r, C_RELEASE)
        releases.setData(rows.TONE, "text2")
        releases.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._artist_have(r, studio_count, queue, index)

    def _artist_have(self, r, c, queue, index):
        """"1 of 6 studio albums in your library" with a bar, from the last library check; "In your library" when
        the library has the artist but no check has counted them yet; else nothing."""
        cell = self.table.item(r, C_HAVE)
        row = self._row(r)
        if cell is None or row is None:
            return
        text, bar, after, dot, tip = "", None, "", None, ""
        if c is not None:
            active = [j for m in c.missing
                      if (j := self._job_of(queue, jobs.album_id(m.get("url")), f"{c.artist} — {m['title']}"))
                      is not None and j.status in ("queued", "running")]
            running = sum(1 for j in active if j.status == "running")
            bar = (c.owned, len(active), c.total)
            after = f"{c.owned} of {c.total} studio albums in your library"
            more = [f"{running} downloading" if running else "",
                    f"{len(active) - running} waiting" if len(active) > running else ""]
            tip = after + (" (" + ", ".join(m for m in more if m) + ")" if any(more) else "") + \
                "\nCounted by the last library check (Library, Missing albums)"
        elif index is not None and index.has_artist(row["title"]):
            text, dot, tip = "In your library", "ok", "Albums under this name are in your library"
        cell.setText(text)
        cell.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        cell.setData(rows.BAR, bar)
        cell.setData(rows.AFTER, after)
        cell.setData(rows.DOT, dot)
        cell.setData(rows.TONE, "text2")
        cell.setToolTip(tip)

    def _table_row(self, rows_index):
        for r in range(self.table.rowCount()):
            item = self.table.item(r, C_ICON)
            if item is not None and item.data(Qt.UserRole) == rows_index:
                return r
        return -1

    def _selection_changed(self):
        picked = set()
        for r in self._selected_rows():
            item = self.table.item(r, C_ICON)
            if item is not None:
                picked.add(item.data(Qt.UserRole))
        self.tiles.canvas.set_selected(picked)
        n = len(picked)
        albums = bool(self.current) and self.current[1] == "albums"
        self.btn_queue.setText(f"Download {n} album{'s' if n != 1 else ''}" if albums and n else "Download selected")
        self.btn_queue.setEnabled(bool(n))
        if not n:
            self._details_closed = False
        self.details_panel.setVisible(bool(n) and not self._details_closed)

    def _tile_picked(self, rows_index, toggle):
        r = self._table_row(rows_index)
        if r < 0:
            return
        self._tile_anchor = rows_index
        if toggle:
            self.table.selectionModel().select(self.table.model().index(r, 0),
                                               QItemSelectionModel.Toggle | QItemSelectionModel.Rows)
        else:
            self.table.selectRow(r)

    def _tile_ranged(self, rows_index):
        order = self.tiles.canvas.order
        if self._tile_anchor not in order or rows_index not in order:
            return self._tile_picked(rows_index, False)
        a, b = sorted((order.index(self._tile_anchor), order.index(rows_index)))
        model, sel = self.table.model(), self.table.selectionModel()
        sel.clearSelection()
        for i in order[a:b + 1]:
            r = self._table_row(i)
            if r >= 0:
                sel.select(model.index(r, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)

    def _tile_menu(self, rows_index, global_pos):
        r = self._table_row(rows_index)
        if r < 0:
            return
        if r not in self._selected_rows():
            self.table.selectRow(r)
        self._menu_for(r, global_pos)

    def _cover(self, url, cell, artist=False):
        """Puts the picture at url on a cell: a square thumbnail, or for an artist a small rounded picture."""
        known = self._artist_pics.get(url) if artist else self.covers.get(url)
        if known is not None:
            self._set_picture(cell, known, artist)
            return
        data = cache.read_file("covers", url, COVER_TTL)
        if data:
            pix = QPixmap()
            if pix.loadFromData(data):
                self._set_picture(cell, self._picture_loaded(url, pix, artist), artist)
                return
        waiting = self.pending.get(url)
        if waiting is not None:
            waiting.append((cell, artist))
            return
        self.pending[url] = [(cell, artist)]
        reply = self.net.get(QNetworkRequest(QUrl(url)))
        reply.finished.connect(lambda r=reply, u=url: self._cover_loaded(r, u))

    def _picture_loaded(self, url, pix, artist):
        """Keeps a loaded picture in the forms the list and the covers use; returns the one asked for."""
        if artist:
            img = pix.toImage().scaled(2 * rows.COVER, 2 * rows.COVER, Qt.KeepAspectRatioByExpanding,
                                       Qt.SmoothTransformation)
            icon = self._artist_pics[url] = rows.image_icon(img)
            return icon
        icon = QIcon(pix.scaled(THUMB, THUMB, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
        self.covers[url] = icon
        self._keep_tile_cover(url, pix)
        return icon

    @staticmethod
    def _set_picture(cell, icon, artist):
        if artist:
            cell.setData(Qt.DecorationRole, icon)
        else:
            cell.setIcon(icon)

    def _cover_loaded(self, reply, url):
        waiting = self.pending.pop(url, [])
        pix = QPixmap()
        data = bytes(reply.readAll())
        if pix.loadFromData(data):
            cache.write_file("covers", url, data)
            made = {}
            for cell, artist in waiting:
                if artist not in made:
                    made[artist] = self._picture_loaded(url, pix, artist)
                try:
                    self._set_picture(cell, made[artist], artist)
                except RuntimeError:
                    pass  # the row was replaced by a newer search
        reply.deleteLater()

    def _keep_tile_cover(self, url, pix):
        if pix.width() < 120:                 # a small thumbnail (tracks, artists): the tiles don't use it
            return
        tile = pix.scaled(TILE, TILE, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        self.cover_pix[url] = tile
        self.tiles.canvas.set_pixmap(url, tile)

    def _row(self, table_row):
        item = self.table.item(table_row, C_ICON)
        return self.rows[item.data(Qt.UserRole)] if item is not None else None

    # ---- actions -------------------------------------------------------------
    def _selected_rows(self):
        return sorted({i.row() for i in self.table.selectedIndexes()})

    @staticmethod
    def _entry(row, title=None):
        if title is None:
            title = f"{row['artist']} — {row['title']}" if row["artist"] else row["title"]
        album = row.get("have_title", "") if row["kind"] in ("albums", "tracks") else ""
        return dict(src=row["url"], title=title, artist=row.get("have_artist", row["artist"]),
                    album=album, album_id=row.get("album_id"))

    def _queue(self, entries):
        entries = self.download_tab.filter_owned(entries)
        if entries is None:
            return 0
        added = 0
        for e in entries:
            added += len(self.download_tab.enqueue([e["src"]], title=e["title"]))
        if added:
            self.status(f"Added {added} item{'s' if added != 1 else ''} to the queue.")
        return added

    def download_selected(self):
        rows = [self._row(r) for r in self._selected_rows()]
        rows = [r for r in rows if r]
        if not rows:
            self.status("Select one or more rows first.")
            return
        self._queue([self._entry(r) for r in rows])

    def download_discography(self):
        if not self.current or self.current[3] is None:
            return
        items, kind, _heading, artist = self.current
        shown = self._filtered(items, kind)
        if not shown:
            self.status("Nothing to download with the current filters.")
            return
        from PySide6.QtWidgets import QMessageBox
        counts = {}
        for i in shown:
            k = classify.release_kind(i)
            counts[k] = counts.get(k, 0) + 1
        names = {"Studio album": ("studio album", "studio albums"), "Live album": ("live album", "live albums"),
                 "Compilation": ("compilation", "compilations"), "EP": ("EP", "EPs"), "Single": ("single", "singles")}
        summary = ", ".join(f"{n} {names[k][n != 1]}" for k, n in counts.items())
        if QMessageBox.question(self, "Download discography",
                                f"Queue {len(shown)} releases by {artist}?\n\n{summary}") != QMessageBox.Yes:
            return
        entries = []
        for i in shown:
            r = row_for(i, "albums")
            r["kind"] = "albums"
            title = r["title"] + (f" ({r['edition']})" if r["edition"] else "")
            entries.append(self._entry(r, f"{artist} — {title}"))
        self._queue(entries)

    def open_selected(self):
        for r in self._selected_rows()[:10]:
            row = self._row(r)
            if row:
                QDesktopServices.openUrl(QUrl(row["url"]))

    def copy_selected(self):
        from PySide6.QtWidgets import QApplication
        urls = [self._row(r)["url"] for r in self._selected_rows() if self._row(r)]
        if urls:
            QApplication.clipboard().setText("\n".join(urls))
            self.status(f"Copied {len(urls)} link{'s' if len(urls) != 1 else ''}.")

    def _double_clicked(self, table_row, _col):
        row = self._row(table_row)
        if not row:
            return
        if row["browse_artist"]:
            self.browse_artist(*row["browse_artist"])
        else:
            self.download_selected()

    def _menu(self, pos):
        table_row = self.table.rowAt(pos.y())
        if table_row >= 0:
            self._menu_for(table_row, self.table.viewport().mapToGlobal(pos))

    def _menu_for(self, table_row, global_pos):
        row = self._row(table_row)
        menu = QMenu(self)
        menu.addAction("Download", self.download_selected)
        if row and row["browse_artist"]:
            menu.addAction("Browse releases", lambda: self.browse_artist(*row["browse_artist"]))
        if row and row["kind"] == "albums" and row["artist"]:
            artist_id = None
            for item in (self.current[0] if self.current else []):
                if item.get("id") == row["id"]:
                    artist_id = (item.get("artist") or {}).get("id")
                    break
            if artist_id:
                menu.addAction(f"All releases by {row['artist']}",
                               lambda: self.browse_artist(artist_id, row["artist"]))
        if row and row["kind"] == "albums":
            item = row["item"]
            label = str((item.get("label") or {}).get("name", "")).strip()
            menu.addSeparator()
            if self._hidden(item):
                menu.addAction("Unhide", lambda: self._unhide(item))
            else:
                menu.addAction("Hide this release", lambda: self._hide_release(item))
                if label:
                    menu.addAction(f"Hide everything from the label “{label}”", lambda: self._hide_label(label))
        menu.addSeparator()
        menu.addAction("Open on Qobuz", self.open_selected)
        menu.addAction("Copy link", self.copy_selected)
        menu.exec(global_pos)

    def _hide_release(self, item):
        ids = list(prefs.get_json(prefs.HIDDEN_RELEASES, []) or [])
        ids.append(str(item.get("id")))
        prefs.set_json(prefs.HIDDEN_RELEASES, sorted(set(ids)))
        self._hidden_sets = None
        self.status("Hidden. Tick “Show hidden” to see it again.")
        self._refilter()

    def _hide_label(self, label):
        labels = list(prefs.get_json(prefs.HIDDEN_LABELS, []) or [])
        labels.append(label.lower())
        prefs.set_json(prefs.HIDDEN_LABELS, sorted(set(labels)))
        self._hidden_sets = None
        self.status(f"Releases from {label} are now hidden everywhere. Tick “Show hidden” to see them.")
        self._refilter()

    def _unhide(self, item):
        ids = set(prefs.get_json(prefs.HIDDEN_RELEASES, []) or [])
        ids.discard(str(item.get("id")))
        prefs.set_json(prefs.HIDDEN_RELEASES, sorted(ids))
        label = str((item.get("label") or {}).get("name", "")).strip().lower()
        labels = set(prefs.get_json(prefs.HIDDEN_LABELS, []) or [])
        if label in labels:
            labels.discard(label)
            prefs.set_json(prefs.HIDDEN_LABELS, sorted(labels))
        self._hidden_sets = None
        self._refilter()

    def hide_selected(self):
        """Delete key: hides the selected releases, or shows them again when they're all hidden."""
        rows = [r for r in (self._row(t) for t in self._selected_rows()) if r and r["kind"] == "albums"]
        if not rows:
            return
        items = [r["item"] for r in rows]
        if all(self._hidden(i) for i in items):
            for i in items:
                self._unhide(i)
            self.status(f"Showing {len(items)} release{'s' if len(items) != 1 else ''} again.")
            return
        ids = set(prefs.get_json(prefs.HIDDEN_RELEASES, []) or [])
        ids |= {str(i.get("id")) for i in items}
        prefs.set_json(prefs.HIDDEN_RELEASES, sorted(ids))
        self._hidden_sets = None
        self.status(f"Hid {len(items)} release{'s' if len(items) != 1 else ''}. Tick “Show hidden” to see "
                    "them, then Delete again to bring them back.")
        self._refilter()

    def focus_search(self):
        self.query.setFocus()
        self.query.selectAll()

    def rerun(self):
        """F5: run the search in the box again."""
        if self.query.text().strip():
            self.search()
