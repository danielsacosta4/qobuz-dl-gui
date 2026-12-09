"""Search tab, part: the album details panel on the right.

A mixin of SearchTab: it builds the panel and uses the tab's state (table, album_cache, covers, net …).
The panel shows only what the app already has: the search result itself, and the full album once it is
loaded (in Safe mode only when you press Load details).
"""

import html
from datetime import date

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QImage
from PySide6.QtNetwork import QNetworkRequest
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QSizePolicy, QTextBrowser, QVBoxLayout, QWidget,
)

from . import cache, classify, prefs, theme
from .client import run_async
from .rows import image_icon, letter_icon
from .search_common import ALBUM_TTL, COVER_TTL, WEB_URL, _quality

HERO = 96          # cover edge in the panel
FEW = 10           # tracks shown before "Show all"
OFFICIAL = {"Official": "Yes, on MusicBrainz", "Bootleg": "No, a bootleg (MusicBrainz)",
            "Unverified": "Not on MusicBrainz", "⚠ Likely unofficial": "Likely not (a guess)"}


def official_fact(label):
    """The Official line of the details panel for what the Official column says."""
    if label.startswith("By "):
        return f"Another artist's record ({label[3:]})"
    return OFFICIAL.get(label, "")


def _released(text):
    """'2003-02-10' -> '10 February 2003' (or the text as it is)."""
    try:
        d = date.fromisoformat(str(text)[:10])
    except ValueError:
        return str(text or "")
    return f"{d.day} {d.strftime('%B')} {d.year}"


def _length(seconds):
    """Seconds -> '1 h 14 min' or '45 min'."""
    minutes = round(int(seconds or 0) / 60)
    if not minutes:
        return ""
    h, m = divmod(minutes, 60)
    return f"{h} h {m} min" if h else f"{m} min"


def _time(seconds):
    seconds = int(seconds or 0)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _noun(kind):
    """'EP', 'single' or 'album', from a release type like 'Studio album' or 'EP'."""
    k = str(kind or "").strip().lower()
    return "EP" if k == "ep" else "single" if k == "single" else "album"


class _Text(QTextBrowser):
    """The text part of the panel: as tall as its text (the whole panel scrolls), drawn again when the theme
    changes so its colours follow."""

    def __init__(self, redraw):
        super().__init__()
        self._redraw = redraw
        self._queued = False
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(lambda _s: self._fit())

    def _fit(self):
        m = self.contentsMargins()
        self.setFixedHeight(max(1, int(self.document().size().height() + 0.99) + m.top() + m.bottom()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.PaletteChange, QEvent.StyleChange) and not self._queued:
            self._queued = True
            QTimer.singleShot(0, self._theme_changed)

    def _theme_changed(self):
        self._queued = False
        self._redraw()


class DetailsMixin:
    # ---- building the panel ----------------------------------------------------------------------------------
    def _build_details_panel(self):
        """The panel on the right: header, cover with title, facts, actions, then the tracks."""
        self._detail_row = None           # the result row the panel shows
        self._detail_meta = None          # its full album, once loaded
        self._detail_note = ""            # "safe", "loading" or an error, while there are no tracks
        self._detail_all = False          # every track shown (not only the first ones)
        self._detail_covers = {}          # url -> QPixmap at panel size
        self._detail_fetched = set()      # cover urls asked for already (not again on every redraw)
        self._detail_redraw = lambda: None

        self.details_title = QLabel("Details")
        self.details_title.setObjectName("detailstitle")
        self.btn_close_details = QPushButton("✕")
        self.btn_close_details.setProperty("quiet", True)
        self.btn_close_details.setToolTip("Close details (they open again when you pick something else)")
        self.btn_close_details.setAccessibleName("Close details")
        self.btn_close_details.setFixedSize(28, 28)
        head = QHBoxLayout()
        head.setContentsMargins(16, 10, 10, 2)
        head.setSpacing(4)
        head.addWidget(self.details_title, 1)
        head.addWidget(self.btn_close_details)

        # cover, title, artist
        self.detail_cover = QLabel()
        self.detail_cover.setFixedSize(HERO, HERO)
        self.detail_name = QLabel()
        self.detail_name.setObjectName("detailsname")
        self.detail_name.setWordWrap(True)
        self.detail_name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.detail_artist = QLabel()
        self.detail_artist.setObjectName("detailsartist")
        self.detail_artist.setWordWrap(True)
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addStretch(1)
        names.addWidget(self.detail_name)
        names.addWidget(self.detail_artist)
        self.detail_hero = QWidget()
        hero = QHBoxLayout(self.detail_hero)
        hero.setContentsMargins(0, 0, 0, 0)
        hero.setSpacing(12)
        hero.addWidget(self.detail_cover, 0, Qt.AlignBottom)
        hero.addLayout(names, 1)

        self.detail_facts = QLabel()
        self.detail_facts.setTextFormat(Qt.RichText)
        self.detail_facts.setWordWrap(True)
        self.detail_facts.setTextInteractionFlags(Qt.TextSelectableByMouse)

        # the main action and what it costs, then the smaller ones
        self.btn_detail_dl = QPushButton("Download this album")
        self.btn_detail_dl.setEnabled(False)
        self.btn_detail_dl.setVisible(False)
        self.detail_cost = QLabel("")
        self.detail_cost.setProperty("note", True)
        self.detail_cost.setVisible(False)
        act = QHBoxLayout()
        act.setSpacing(10)
        act.addWidget(self.btn_detail_dl)
        act.addWidget(self.detail_cost)
        act.addStretch(1)
        self.btn_open = QPushButton("Open on Qobuz")
        self.btn_copy = QPushButton("Copy link")
        self.btn_detail_hide = QPushButton("Hide")
        self.btn_detail_hide.setProperty("menu", True)
        self.detail_hide_menu = QMenu(self.btn_detail_hide)
        self.detail_hide_menu.aboutToShow.connect(self._fill_hide_menu)
        self.btn_detail_hide.setMenu(self.detail_hide_menu)
        self.btn_detail_hide.setVisible(False)
        self.btn_detail_unhide = QPushButton("Show again")
        self.btn_detail_unhide.setVisible(False)
        self.btn_detail_unhide.clicked.connect(self._detail_unhide)
        self.detail_links = QWidget()             # below the main action; below the text when there is no album
        more = QHBoxLayout(self.detail_links)
        more.setContentsMargins(0, 0, 0, 0)
        more.setSpacing(6)
        for b in (self.btn_open, self.btn_copy, self.btn_detail_hide, self.btn_detail_unhide):
            b.setProperty("small", True)
            b.setAutoDefault(False)
            more.addWidget(b)
        more.addStretch(1)

        self.detail_line = QFrame()
        self.detail_line.setObjectName("detailsline")
        self.detail_line.setFixedHeight(1)

        # the tracks (or a note while there are none), then Show all / Load details
        self.details = _Text(lambda: self._detail_redraw())
        self.details.setObjectName("details")
        self.details.setOpenExternalLinks(True)
        self.details.setHtml(self._empty_details())
        self.btn_detail_more = QPushButton("")
        self.btn_detail_more.setProperty("quiet", True)
        self.btn_detail_more.setVisible(False)
        self.btn_detail_more.clicked.connect(self._toggle_all_tracks)
        self.btn_detail_load = QPushButton("Load details")
        self.btn_detail_load.setToolTip("Asks Qobuz for the track list of this album (1 request)")
        self.btn_detail_load.setVisible(False)
        self.detail_load_cost = QLabel("1 Qobuz request")
        self.detail_load_cost.setProperty("note", True)
        self.detail_load_cost.setVisible(False)
        load = QHBoxLayout()
        load.setSpacing(10)
        load.addWidget(self.btn_detail_load)
        load.addWidget(self.detail_load_cost)
        load.addStretch(1)
        more_row = QHBoxLayout()
        more_row.addWidget(self.btn_detail_more)
        more_row.addStretch(1)

        body = QWidget()
        body.setObjectName("detailsbody")
        b_lay = QVBoxLayout(body)
        b_lay.setContentsMargins(16, 8, 16, 16)
        b_lay.setSpacing(10)
        b_lay.addWidget(self.detail_hero)
        b_lay.addWidget(self.detail_facts)
        b_lay.addLayout(act)
        b_lay.addWidget(self.detail_links)
        b_lay.addWidget(self.detail_line)
        b_lay.addWidget(self.details)
        b_lay.addLayout(more_row)
        b_lay.addLayout(load)
        b_lay.addStretch(1)
        self._details_body = b_lay
        scroll = QScrollArea()
        scroll.setObjectName("detailsscroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        scroll.viewport().setAutoFillBackground(False)
        body.setAutoFillBackground(False)
        self.details_scroll = scroll

        box = QVBoxLayout()
        box.setContentsMargins(1, 0, 0, 0)
        box.setSpacing(0)
        box.addLayout(head)
        box.addWidget(scroll, 1)
        self.details_panel = QWidget()
        self.details_panel.setObjectName("side")
        self.details_panel.setAttribute(Qt.WA_StyledBackground, True)
        self.details_panel.setLayout(box)
        self.details_panel.setMinimumWidth(280)
        self.details_panel.setVisible(False)
        self._details_closed = False
        self._detail_parts(False)
        return self.details_panel

    def _detail_parts(self, album, links=True):
        """Shows the album parts (cover, facts, actions, line) or only the text."""
        for w in (self.detail_hero, self.detail_facts, self.detail_line):
            w.setVisible(album)
        for b in (self.btn_open, self.btn_copy):
            b.setVisible(links)
        lay = self._details_body
        lay.removeWidget(self.detail_links)
        lay.insertWidget(lay.indexOf(self.detail_line) if album else lay.indexOf(self.details) + 1, self.detail_links)
        if not album:
            for w in (self.btn_detail_hide, self.btn_detail_unhide, self.btn_detail_more, self.btn_detail_load,
                      self.detail_load_cost, self.detail_cost):
                w.setVisible(False)

    def _show_message(self, title, body_html):
        """Something other than one album: a short text, no cover or facts."""
        self._detail_row = None
        self.details_title.setText(title)
        rows = self._selected_rows()
        self._detail_parts(False, links=bool(rows))
        self.btn_copy.setText("Copy links" if len(rows) > 1 else "Copy link")
        self.details.setHtml(body_html)
        self._details_html = ""
        self.details_scroll.verticalScrollBar().setValue(0)

    # ---- what the panel shows --------------------------------------------------------------------------------
    @staticmethod
    def _empty_details():
        return f"<p style='color:{theme.T['text2']}'>Select an album or track to see its details.</p>"

    def _load_details(self):
        rows = self._selected_rows()
        t = theme.T
        e = html.escape
        if len(rows) != 1:
            self._detail_redraw = self._redraw_message
            self._show_message("Details", self._empty_details() if not rows else self._selection_summary(rows))
            self._detail_download_on(False)
            self._details_for = None
            return
        row = self._row(rows[0])
        if not row:
            return
        if row["kind"] in ("artists", "playlists"):
            self._detail_redraw = self._redraw_message
            hint = "Double-click to see their releases." if row["kind"] == "artists" else ""
            sub = row["release"] if row["kind"] == "artists" else f"{row['artist']} · {row['release']}"
            self._show_message("Artist" if row["kind"] == "artists" else "Playlist",
                               f"<div style='font-size:14px; font-weight:600'>{e(row['title'])}</div>"
                               f"<p style='color:{t['text2']}; margin-top:2px'>{e(sub)}</p>"
                               + (f"<p style='color:{t['text2']}'>{e(hint)}</p>" if hint else ""))
            self._detail_download_on(False)
            return
        album_id = row.get("album_id")
        if not album_id:
            return
        if album_id != self._details_for:
            self._detail_all = False
            self.details_scroll.verticalScrollBar().setValue(0)
        self._details_for = album_id
        self._detail_download_on(True)
        self.btn_detail_load.setVisible(False)
        self.detail_load_cost.setVisible(False)
        if prefs.safe_mode() and album_id not in self.album_cache and self._forced_details != album_id \
                and cache.get("qobuz_album", album_id, ALBUM_TTL) is None:
            # safe mode: no request just because a row was selected
            self._show_album(row, None, "safe")
            return
        if album_id in self.album_cache:
            self._show_album(row, self.album_cache[album_id])
            return
        self._show_album(row, None, "loading")

        def fetch(aid=album_id):
            meta = cache.get("qobuz_album", aid, ALBUM_TTL)
            if meta is None:
                meta = self.session.album(aid)
                cache.put("qobuz_album", aid, meta)
            return meta

        def done(meta, aid=album_id):
            self.album_cache[aid] = meta
            if self._details_for == aid:
                self._render_details(meta)

        def fail(msg, aid=album_id):
            if self._details_for == aid and self._detail_row is not None:
                self._show_album(self._detail_row, None, "Could not load the album: " + msg)
        run_async(fetch, done, fail)

    def _load_details_now(self):
        self._forced_details = self._details_for
        self._load_details()

    def _redraw_message(self):
        """New theme colours for a text-only panel; a new pick that is still waiting draws itself."""
        if not self._detail_timer.isActive():
            self._load_details()

    def _selection_summary(self, rows):
        """Several rows selected: how many, how long, how many you already have."""
        t = theme.T
        rows = [r for r in (self._row(n) for n in rows) if r]
        index = self.index_provider()
        seconds = sum(int((r["item"].get("duration") or 0)) for r in rows)
        have = hist = 0
        if index is not None:
            for r in rows:
                if r["kind"] in ("albums", "tracks"):
                    state = index.status(r["album_id"], r.get("have_artist", r["artist"]), r["have_title"])
                    have += state == "library"
                    hist += state == "history"
        hires = sum(1 for r in rows if str(r.get("quality", "")).startswith("Hi-Res"))
        lines = [f"<div style='font-size:14px; font-weight:600'>{len(rows)} selected</div>"]
        if seconds:
            lines.append(f"<p style='margin-top:6px'>{_length(seconds) or _time(seconds)} in total</p>")
        if hires:
            lines.append(f"<p>{hires} in Hi-Res</p>")
        if have:
            lines.append(f"<p style='color:{t['ok']}'>✔ {have} already in your library</p>")
        if hist:
            lines.append(f"<p style='color:{t['text2']}'>↓ {hist} downloaded before</p>")
        lines.append(f"<p style='color:{t['text2']}'>Ctrl+D downloads them all · Delete hides them</p>")
        return "".join(lines)

    def _render_details(self, meta):
        """The album is loaded: show it with its tracks."""
        row = self._detail_row
        if row is None or str(row.get("album_id")) != str(self._details_for):
            rows = self._selected_rows()
            row = self._row(rows[0]) if len(rows) == 1 else None
        if row is not None:
            self._show_album(row, meta)

    def _album_of(self, row, meta):
        """What is known about the album: the search result, with the loaded album on top."""
        item = row.get("item") or {}
        a = dict(item.get("album") or {}) if row["kind"] == "tracks" else dict(item)
        for k, v in (meta or {}).items():
            if v not in (None, "", {}, []):
                a[k] = v
        return a

    def _show_album(self, row, meta, note=""):
        self._detail_row, self._detail_meta, self._detail_note = row, meta, note
        self._detail_redraw = lambda: self._show_album(self._detail_row, self._detail_meta, self._detail_note) \
            if self._detail_row is not None else None
        a = self._album_of(row, meta)
        t = theme.T
        e = html.escape
        title = a.get("title") or row.get("album_title") or row["title"]
        if a.get("version") and a["version"] not in title:
            title += f" ({a['version']})"
        artist = (a.get("artist") or {}).get("name", "") or row.get("have_artist", row["artist"])
        kind = row["release"] if row["kind"] == "albums" else self._kind(a)
        noun = _noun(kind)
        item = row.get("item") or {}
        hidden = row["kind"] == "albums" and bool(self._hidden(item))

        self.details_title.setText(("EP" if noun == "EP" else noun.capitalize()) + " details")
        self.detail_name.setText(title)
        self.detail_artist.setText(artist)
        self._detail_parts(True)
        self.btn_copy.setText("Copy link")
        self.btn_detail_dl.setText(f"Download this {noun}")
        self.detail_cost.setVisible(False)            # the link is known: no lookup before the download
        self.btn_detail_hide.setVisible(row["kind"] == "albums" and not hidden)
        self.btn_detail_unhide.setVisible(hidden)

        # facts
        facts = []
        index = self.index_provider()
        if hidden:
            facts.append(("Status", "Hidden"))
        elif index is not None:
            state = index.status(row["album_id"], row.get("have_artist", row["artist"]), row["have_title"])
            facts.append(("Status", {"library": "In your library", "history": "Downloaded before"}.get(
                state, "Not in your library")))
        facts.append(("Type", kind))
        if a.get("release_date_original"):
            facts.append(("Released", _released(a["release_date_original"])))
        facts.append(("Label", (a.get("label") or {}).get("name", "")))
        facts.append(("Genre", (a.get("genre") or {}).get("name", "")))
        count = a.get("tracks_count")
        length = _length(a.get("duration"))
        facts.append(("Length", ", ".join(x for x in (f"{count} tracks" if count else "", length) if x)))
        facts.append(("Quality", _quality(a)))
        if classify.is_explicit(a):
            facts.append(("Explicit", "Yes"))
        elif self._clean_twin(a):
            facts.append(("Explicit", "No, clean version"))
        facts.append(("Official", official_fact(row.get("official", ""))))
        self.detail_facts.setText(
            "<table cellspacing='0' cellpadding='0'>" + "".join(
                f"<tr><td style='color:{t['text2']}; padding:2px 14px 2px 0'>{e(k)}</td>"
                f"<td style='color:{t['text']}; padding:2px 0'>{e(str(v))}</td></tr>" for k, v in facts if v)
            + "</table>")

        # tracks, or why there are none yet
        tracks = (a.get("tracks") or {}).get("items", []) if meta else []
        self.btn_detail_more.setVisible(False)
        if tracks:
            self._details_html = self._tracks_html(tracks)
        elif note == "safe":
            self._details_html = (f"<p style='color:{t['text2']}'>Safe mode: the tracks load only when you ask.</p>")
        elif note == "loading":
            self._details_html = f"<p style='color:{t['text2']}'>Loading the tracks…</p>"
        elif note:
            self._details_html = f"<p style='color:{t['bad']}'>{e(note)}</p>"
        else:
            self._details_html = f"<p style='color:{t['text2']}'>No track list.</p>"
        self.details.setHtml(self._details_html)
        self.btn_detail_load.setVisible(note == "safe")
        self.detail_load_cost.setVisible(note == "safe")

        # the cover: what is already here; fetched only once the album is loaded (as before)
        urls = [u for u in ((a.get("image") or {}).get("small"), (a.get("image") or {}).get("large"),
                            row.get("cover")) if u]
        found = [p for p in (self._detail_cover_pix(u) for u in urls) if p is not None]
        self.detail_cover.setPixmap(found[0] if found else letter_icon(title, HERO // 2).pixmap(HERO, HERO))
        if meta and urls and urls[0] not in self._detail_fetched and self._detail_cover_pix(urls[0]) is None:
            self._detail_fetched.add(urls[0])
            self._load_detail_image(urls[0])          # the sharp one (a track's row has only a thumbnail)

    def _tracks_html(self, tracks):
        t = theme.T
        e = html.escape
        cut = len(tracks) > FEW + 2 and not self._detail_all
        shown = tracks[:FEW] if cut else tracks
        discs = sorted({tr.get("media_number", 1) for tr in tracks})
        multi_disc = len(discs) > 1
        lines, disc = [], None
        num = 16 if len(tracks) < 100 else 24         # the track number column
        for tr in shown:
            if multi_disc and tr.get("media_number", 1) != disc:
                disc = tr.get("media_number", 1)
                lines.append(f"<tr><td colspan='3' style='color:{t['text2']}; padding:{8 if lines else 2}px 0 2px 0'>"
                             f"Disc {e(str(disc))}</td></tr>")
            name = tr.get("title", "")
            if tr.get("version"):
                name += f" ({tr['version']})"
            mark = f" <span style='color:{t['warn']}; font-weight:600'>E</span>" if tr.get("parental_warning") else ""
            lines.append(f"<tr><td align='right' width='{num}' style='color:{t['text2']}; padding:3px 10px 3px 0; "
                         f"white-space:nowrap'>{e(str(tr.get('track_number', '')))}</td>"
                         f"<td width='100%' style='color:{t['text']}; padding:3px 0'>{e(name)}{mark}</td>"
                         f"<td align='right' style='color:{t['text2']}; padding:3px 0 3px 10px; white-space:nowrap'>"
                         f"{_time(tr.get('duration'))}</td></tr>")
        if len(tracks) > FEW + 2:
            self.btn_detail_more.setText("Show fewer tracks" if self._detail_all else f"Show all {len(tracks)} tracks")
            self.btn_detail_more.setVisible(True)
        return (f"<div style='font-size:13px; font-weight:600; color:{t['text']}'>Tracks "
                f"<span style='font-weight:400; color:{t['text2']}'>{len(tracks)}</span></div>"
                f"<table width='100%' cellspacing='0' cellpadding='0' style='margin-top:4px'>{''.join(lines)}</table>")

    def _toggle_all_tracks(self):
        self._detail_all = not self._detail_all
        if self._detail_row is not None:
            self._show_album(self._detail_row, self._detail_meta, self._detail_note)

    def _clean_twin(self, a):
        """A clean version of a release that is also in the results with explicit lyrics."""
        key = classify.release_key(a)
        items = self.current[0] if self.current else []
        return any(i.get("id") != a.get("id") and classify.is_explicit(i) and classify.release_key(i) == key
                   for i in items if isinstance(i, dict))

    # ---- the cover -------------------------------------------------------------------------------------------
    def _detail_cover_pix(self, url):
        """The cover at panel size, from memory or the disk cache (no request)."""
        if url in self._detail_covers:
            return self._detail_covers[url]
        img = QImage()
        data = cache.read_file("covers", url, COVER_TTL)
        if not (data and img.loadFromData(data)):
            tile = self.cover_pix.get(url)
            if tile is None:
                return None
            img = tile.toImage()
        return self._keep_detail_cover(url, img)

    def _keep_detail_cover(self, url, img):
        side = HERO * 2
        img = img.scaled(side, side, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        pix = image_icon(img, HERO).pixmap(HERO, HERO)
        if len(self._detail_covers) > 200:
            self._detail_covers.clear()
        self._detail_covers[url] = pix
        return pix

    def _load_detail_image(self, url):
        for_album = self._details_for
        reply = self.net.get(QNetworkRequest(QUrl(url)))

        def loaded(r=reply, u=url):
            img = QImage()
            data = bytes(r.readAll())
            if img.loadFromData(data):
                cache.write_file("covers", u, data)
                pix = self._keep_detail_cover(u, img)
                if self._details_for == for_album and self._detail_row is not None:
                    self.detail_cover.setPixmap(pix)
            r.deleteLater()
        reply.finished.connect(loaded)

    # ---- actions ---------------------------------------------------------------------------------------------
    def _fill_hide_menu(self):
        menu = self.detail_hide_menu
        menu.clear()
        row = self._detail_row
        if not row or row["kind"] != "albums":
            return
        item = row["item"]
        menu.addAction("Hide this release", lambda: self._hide_release(item))
        label = str((item.get("label") or {}).get("name", "")).strip()
        if label:
            menu.addAction(f"Hide everything from {label}", lambda: self._hide_label(label))

    def _detail_unhide(self):
        row = self._detail_row
        if row and row["kind"] == "albums":
            self._unhide(row["item"])
            self.status(f"Showing {row['title']} again.")
            self._load_details()

    def _download_detail_album(self):
        rows = self._selected_rows()
        if len(rows) != 1:
            return
        row = self._row(rows[0])
        if row and row.get("album_id"):
            name = row.get("album_title") or row["title"]
            artist = row.get("have_artist", row["artist"])
            self._queue([dict(src=f"{WEB_URL}album/{row['album_id']}", title=f"{artist} — {name}",
                              artist=artist, album=name, album_id=row["album_id"])])
