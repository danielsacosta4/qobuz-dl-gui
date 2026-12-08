"""Library tab: send finished downloads to the library as Letter/Artist/Album."""

import os

from PySide6.QtCore import QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMenu, QMessageBox, QProgressBar, QPushButton,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import automation, config, history, library, prefs, rows, rules, safeio, theme
from .client import run_async

COLS = ["", "Album", "Tracks", "Size", "Goes to", "Note", ""]
C_CHECK, C_NAME, C_TRACKS, C_SIZE, C_DEST, C_NOTE, C_EDIT = range(len(COLS))
ACTIONS = [("Replace", "replace"), ("Keep both", "keep"), ("Don't send", "skip")]
DEFAULT_LIBRARY = "/mnt/navidrome/Music"


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024


def staging_folder():
    cfg = config.load()
    return os.path.expanduser(config.get(cfg, "directory") or config.get(cfg, "default_folder") or "")


def library_folder():
    value = prefs.get_str(prefs.LIBRARY_DIR, "")
    if not value and os.path.isdir(DEFAULT_LIBRARY):
        value = DEFAULT_LIBRARY
    return os.path.expanduser(value)


class SendWorker(QThread):
    progress = Signal(int, str)            # percent of everything, current file
    albumDone = Signal(str, bool, str)     # album path, ok, message
    allDone = Signal(int, int)             # sent, failed

    def __init__(self, jobs, staging, delete_after, library_root):
        super().__init__()
        self.jobs = jobs                   # [(AlbumFolder, safeio.Plan)]
        self.library_root = library_root
        self.staging = staging
        self.delete_after = delete_after
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        # bytes are counted twice: written, then read back from the share and checked
        total = 2 * sum(plan.total_bytes() for _, plan in self.jobs) or 1
        before = 0
        sent = failed = 0
        journal = history.journal()
        for album, plan in self.jobs:
            if self._stop:
                break
            try:
                def cb(done, _tot, name, base=before):
                    self.progress.emit(int((base + done) * 100 / total), name)
                plan.execute(journal, progress=cb, should_stop=lambda: self._stop)
                retired = sum(1 for s in plan.steps if s["kind"] == "move" and s["extra"].get("why") == "replaced")
                msg = "Sent (checksums verified)"
                if retired:
                    msg += f", replaced {retired} old cop{'y' if retired == 1 else 'ies'}"
                if any(s["kind"] == "trash" for s in plan.steps):
                    msg += ", download moved to Trash"
                    library.remove_empty_parents(album.path, self.staging)
                sent += 1
                self.albumDone.emit(album.path, True, msg)
            except Exception as e:
                failed += 1
                self.albumDone.emit(album.path, False, str(e))
            before += 2 * plan.total_bytes()
        self.allDone.emit(sent, failed)


class LibraryTab(QWidget):
    """Library → Ready to send: the finished downloads, where each one goes, and what is already there."""
    librarySent = Signal()
    autoSendDone = Signal(int, int, int)    # sent, failed, left for a decision
    countChanged = Signal(int)              # albums ready to send, for the number beside the page name

    def __init__(self, status, parent=None):
        super().__init__(parent)
        self.status = status
        self.albums = []
        self.worker = None
        self._filling = False
        self._scanning = False
        self._rescan = False
        self._after_scan = []
        self._last_scan = None            # (tree signature, library) of the albums shown
        self._auto = False
        self._auto_left = 0
        self._bin = (0, 0)                # replaced albums waiting in the bin, bytes

        self.note = QLabel("")
        self.note.setObjectName("notebar")
        self.note.setWordWrap(True)
        self.note.setVisible(False)

        self.table = rows.table(COLS, stretch=(C_NAME, C_NOTE))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(C_DEST, QHeaderView.Interactive)
        self.table.setColumnWidth(C_DEST, 190)
        rows.fixed(self.table, C_EDIT, 140)
        for c in (C_TRACKS, C_SIZE):
            self.table.horizontalHeaderItem(c).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.horizontalHeaderItem(C_NOTE).setToolTip(
            "When the same album is already in the library in another quality or edition, choose here. "
            "Replaced copies go to a hidden bin in the library, not straight to deletion.")
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.doubleClicked.connect(lambda i: self.change_artist(i.row()))
        self._row_buttons = rows.SelectedRowWidget(self.table, C_EDIT, self._buttons_for)

        self.empty = QLabel("")
        self.empty.setObjectName("empty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setVisible(False)

        # under the list: what happens to the download afterwards, and the bin of replaced copies
        self.delete_after = QCheckBox("Remove from the download folder after the copy is checked")
        self.delete_after.setChecked(prefs.get_bool(prefs.DELETE_AFTER_SEND, True))
        self.bin_label = QLabel("")
        self.bin_label.setProperty("muted", True)
        self.btn_bin = rows.quiet_button("Empty the bin", "Old copies replaced by better ones wait in a hidden folder "
                                         "in the library until you empty it")
        foot = QWidget()
        foot.setObjectName("foot")
        foot.setAttribute(Qt.WA_StyledBackground, True)
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(16, 6, 12, 6)
        fl.addWidget(self.delete_after)
        fl.addStretch(1)
        fl.addWidget(self.bin_label)
        fl.addWidget(self.btn_bin)

        # on the right of the strip, while this page shows
        self.size_label = QLabel("")
        self.size_label.setProperty("muted", True)
        self.btn_open = QPushButton("Open download folder")
        self.btn_send = QPushButton("Send to the library")
        self.btn_send.setDefault(True)
        theme.primary(self.btn_send)
        self.btn_refresh = QPushButton("Check again")
        self.btn_refresh.setToolTip("Read the download folder again")
        self.progress = QProgressBar()
        self.progress.setMinimumWidth(260)
        self.progress.setVisible(False)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setVisible(False)
        self.actions_bar = QWidget()
        al = QHBoxLayout(self.actions_bar)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(8)
        for w in (self.size_label, self.btn_open, self.progress, self.btn_stop, self.btn_send, self.btn_refresh):
            al.addWidget(w)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.note)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.empty, 1)
        lay.addWidget(foot)

        self.btn_refresh.clicked.connect(lambda: self.refresh(force=True))
        self.btn_open.clicked.connect(self._open_staging)
        self.btn_bin.clicked.connect(self._empty_bin)
        self.btn_send.clicked.connect(self.send)
        self.btn_stop.clicked.connect(self._stop)
        self.table.itemChanged.connect(self._item_changed)
        self.delete_after.toggled.connect(lambda on: prefs.set_value(prefs.DELETE_AFTER_SEND, on))

        self.reload_settings()

    # ---- settings ------------------------------------------------------------
    def reload_settings(self):
        self.refresh(force=True)

    def library_path(self):
        return library_folder()

    # ---- scanning ------------------------------------------------------------
    def refresh(self, then=None, force=False):
        """Re-reads the download folder in the background. Unless forced, nothing is re-read when
        the folder tree hasn't changed since the last scan. `then` runs once the table is up to date."""
        if then is not None:
            self._after_scan.append(then)
        if self.worker and self.worker.isRunning():
            self._after_scan.clear()
            return
        if self._scanning:
            self._rescan = self._rescan or force
            return
        staging = staging_folder()
        if not staging or not os.path.isdir(staging):
            self.albums = []
            self._last_scan = None
            self._fill()
            self._show_empty("The download folder doesn't exist yet. Choose one in Settings → Downloads; finished "
                             "downloads show up here.")
            self._run_after_scan()
            return
        self._scanning = True
        self.btn_refresh.setEnabled(False)
        lib = self.library_path()
        disc_prefix = config.get(config.load(), "multiple_disc_prefix", "CD") or "CD"
        last = None if force else self._last_scan

        def work():
            bin_size = library.trash_size(lib) if lib and os.path.isdir(lib) else (0, 0)
            sig = library.tree_signature(staging)
            if last is not None and last == (sig, lib):
                return None, bin_size
            albums = library.scan_staging(staging, lib, disc_prefix)
            return (sig, library.resolve_all(lib, albums)), bin_size

        def done(result):
            self._scanning = False
            self.btn_refresh.setEnabled(True)
            if self._rescan or lib != self.library_path():
                self._rescan = False      # asked again while this scan ran: scan once more
                self.refresh(force=True)
                return
            found, self._bin = result
            if found is not None:
                sig, albums = found
                self._last_scan = (sig, lib)
                self.albums = albums
                self._fill()
            self._show_bin()
            self._run_after_scan()

        def fail(msg):
            self._scanning = False
            self.btn_refresh.setEnabled(True)
            self._last_scan = None
            self.status(f"Reading the download folder failed: {msg}", error=True)
            self._after_scan.clear()
        run_async(work, done, fail)

    def _run_after_scan(self):
        pending, self._after_scan = self._after_scan, []
        for fn in pending:
            fn()

    @staticmethod
    def sendable(album):
        return album.kind == "album" and album.state != "in_progress"

    def _fill(self):
        self._row_buttons.clear()
        self._filling = True
        self.table.setRowCount(len(self.albums))
        for r, album in enumerate(self.albums):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            ok = self.sendable(album)
            check.setCheckState(Qt.Checked if ok and album.state == "ready" else Qt.Unchecked)
            if not ok:
                check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(r, C_CHECK, check)
            name = QTableWidgetItem(library.clean_album_name(album.name))
            name.setData(rows.SUB, album.artist)
            name.setData(Qt.DecorationRole, rows.album_icon(album.path, album.artist or album.name))
            name.setToolTip(album.path)
            self.table.setItem(r, C_NAME, name)
            for c, text in ((C_TRACKS, str(album.tracks)), (C_SIZE, human_size(album.size))):
                cell = QTableWidgetItem(text)
                cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(r, c, cell)
            for c in (C_DEST, C_NOTE, C_EDIT):
                self.table.setItem(r, c, QTableWidgetItem(""))
        self._filling = False
        self._update_destinations()

    def _show_empty(self, text):
        self.empty.setText(text)
        self.empty.setVisible(bool(text))
        self.table.setVisible(not text)

    def note_for(self, album, lib_ok):
        """(text, colour key, dot) of the Note column."""
        if album.kind == "playlist":
            return "A playlist with mixed artists: not sorted into the library", "text2", None
        if album.state == "in_progress":
            return "Still downloading", "warn", "warn"
        if not lib_ok:
            return "The library folder isn't available", "text2", None
        status = album.dest_status or ""
        if album.state == "incomplete":
            return f"Incomplete download: {album.tracks} track{'s' if album.tracks != 1 else ''}", "warn", "warn"
        if album.others:
            old = album.others[0][1]
            if "explicit version" in status:
                return "The library already has the explicit version", "text", "warn"
            if not old or not album.quality:
                return "Already in the library", "text", "warn"
            return f"Yours {library.describe_quality(old)}, new {library.describe_quality(album.quality)}", "text", \
                "warn"
        if "merge" in status:
            return "Already in the library: the new files are added to it", "text", "warn"
        if status == "New artist":
            return "New artist", "text2", None
        return "", None, None

    def _update_destinations(self):
        lib = self.library_path()
        lib_ok = bool(lib) and os.path.isdir(lib)
        self._filling = True
        ready = 0
        for r, album in enumerate(self.albums):
            dest_cell, note_cell = self.table.item(r, C_DEST), self.table.item(r, C_NOTE)
            if dest_cell is None:
                continue
            dest = ""
            if self.sendable(album):
                if lib_ok:
                    if album.dest_status is None or album.dest_lib != lib:
                        library.resolve(lib, album)   # one album (artist edited) or a library change
                    dest = " / ".join(os.path.relpath(os.path.dirname(album.dest), lib).split(os.sep))
                    if album.state == "ready":
                        ready += 1
                else:
                    album.dest = None
            dest_cell.setText(dest)
            dest_cell.setToolTip(getattr(album, "dest", None) or "")
            text, tone, dot = self.note_for(album, lib_ok)
            chooser = bool(album.others and self.sendable(album) and album.dest)
            note_cell.setText("" if chooser else text)          # the buttons below carry the text themselves
            note_cell.setToolTip(album.dest_status or text)
            note_cell.setData(rows.TONE, tone)
            note_cell.setData(rows.DOT, None if chooser else dot)
            self._set_choice(r, album, text)
        self._filling = False
        n = len(self.albums)
        if not n and staging_folder() and os.path.isdir(staging_folder()):
            self._show_empty("Nothing to send. Albums you download show up here when they finish.")
        elif n:
            self._show_empty("")
        self.note.setVisible(not lib_ok)
        self.note.setText("The library folder isn't available. Is the share mounted? Check the folder in "
                          "Settings → Navidrome." if lib else
                          "Choose your library folder in Settings → Navidrome to send albums to it.")
        self._ready = ready
        self.countChanged.emit(ready)
        self._ticked_changed()

    def _set_choice(self, row, album, text):
        """Replace / Keep both / Don't send, in the Note column, when the library already has the album."""
        old = self.table.cellWidget(row, C_NOTE)
        if not album.others or not self.sendable(album) or not album.dest:
            if old is not None:
                self.table.removeCellWidget(row, C_NOTE)
            return
        if old is not None and old.property("album_path") == album.path:
            return
        if old is not None:
            old.hide()
        box = QWidget()
        box.setProperty("album_path", album.path)
        lay = QHBoxLayout(box)
        lay.setContentsMargins(8, 0, 8, 0)
        lay.setSpacing(10)
        label = QLabel(f"<span style='color:{theme.T['warn']}'>●</span>&nbsp; {text}")
        label.setToolTip(album.dest_status or "")
        label.setMinimumWidth(40)
        label.setWordWrap(True)
        lay.addWidget(label, 1)

        def chosen(value, a=album):
            a.action = value
            self._ticked_changed()
        seg, buttons = rows.segmented(ACTIONS, chosen)
        buttons[album.action].setChecked(True)
        names = "\n".join(f"• {os.path.basename(p)} ({library.describe_quality(q)})" for p, q in album.others)
        seg.setToolTip(f"Already in the library:\n{names}")
        lay.addWidget(seg)
        box._buttons = buttons
        self.table.setCellWidget(row, C_NOTE, box)

    def choice_buttons(self, row):
        w = self.table.cellWidget(row, C_NOTE)
        return getattr(w, "_buttons", None)

    def _show_bin(self):
        count, size = self._bin
        self.bin_label.setText(f"{count} replaced album{'s are' if count != 1 else ' is'} in the bin "
                               f"({human_size(size)})." if count else "")
        self.btn_bin.setVisible(bool(count))

    def _buttons_for(self, row):
        if not (0 <= row < len(self.albums)) or not self.sendable(self.albums[row]):
            return None
        b = rows.quiet_button("Change artist…", "The album goes into this artist's folder")
        b.clicked.connect(lambda: self.change_artist(row))
        return rows.button_row(b)

    def _menu(self, pos):
        row = self.table.rowAt(pos.y())
        menu = QMenu(self)
        if 0 <= row < len(self.albums) and self.sendable(self.albums[row]):
            menu.addAction("Change artist…", lambda: self.change_artist(row))
            menu.addAction("Open the album folder", lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(self.albums[row].path)))
            menu.addSeparator()
        menu.addAction("Tick all ready", lambda: self._tick_all(True))
        menu.addAction("Untick all", lambda: self._tick_all(False))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def change_artist(self, row):
        if not (0 <= row < len(self.albums)) or self.busy():
            return
        album = self.albums[row]
        if not self.sendable(album):
            return
        name, ok = QInputDialog.getText(self, "Change artist", f"Artist folder for “{library.clean_album_name(album.name)}”:",
                                        text=album.artist)
        if not ok or not name.strip() or name.strip() == album.artist:
            return
        album.artist = name.strip()
        album.dest_status = None
        item = self.table.item(row, C_NAME)
        if item is not None:
            item.setData(rows.SUB, album.artist)
        self._update_destinations()

    def _empty_bin(self):
        lib = self.library_path()
        if safeio.library_state(lib) != "ok":
            history.ensure_library(self, lib)
            return
        count, size = library.trash_size(lib)
        if not count:
            QMessageBox.information(self, "Replaced bin", "The bin is empty.")
            return
        if QMessageBox.question(
                self, "Empty the bin",
                f"Permanently delete {count} replaced album{'s' if count != 1 else ''} "
                f"({human_size(size)}) from {os.path.join(lib, library.TRASH_DIR)}?\n\n"
                "This is the one step that can't be undone.") != QMessageBox.Yes:
            return
        j = history.journal()
        batch = j.begin(f"Empty replaced bin ({count} albums)")
        try:
            j.record(batch, 0, "purge", os.path.join(lib, library.TRASH_DIR), None,
                     {"albums": count, "bytes": size})
            library.empty_trash(lib)
            j.finish(batch, "done", "permanent — can't be undone")
        except OSError as e:
            j.finish(batch, "failed", str(e))
            QMessageBox.warning(self, "Replaced bin", str(e))
            return
        self._bin = (0, 0)
        self._show_bin()
        self.status(f"Deleted {count} replaced album{'s' if count != 1 else ''}.")

    def _item_changed(self, item):
        if not self._filling and item.column() == C_CHECK:
            self._ticked_changed()

    def _tick_all(self, on):
        for r, album in enumerate(self.albums):
            cell = self.table.item(r, C_CHECK)
            if cell and cell.flags() & Qt.ItemIsUserCheckable:
                cell.setCheckState(Qt.Checked if on and album.state == "ready" else Qt.Unchecked)

    def ticked(self):
        """The albums that Send would send: ticked, with a place in the library, and not set to Don't send."""
        out = []
        for r, album in enumerate(self.albums):
            cell = self.table.item(r, C_CHECK)
            if not (cell and cell.checkState() == Qt.Checked and getattr(album, "dest", None)):
                continue
            if album.others and album.action == "skip":
                continue
            out.append(album)
        return out

    def _ticked_changed(self):
        albums = self.ticked()
        n = len(albums)
        self.btn_send.setText(f"Send {n} album{'s' if n != 1 else ''} to the library…" if n else "Send to the library")
        self.btn_send.setEnabled(bool(n) and not self.busy())
        size = sum(a.size for a in albums)
        self.size_label.setText(human_size(size) if n else "")

    def _open_staging(self):
        path = staging_folder()
        if path and os.path.isdir(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    # ---- sending -------------------------------------------------------------
    def send(self):
        lib = self.library_path()
        if not history.ensure_library(self, lib):
            return
        jobs = [(a, a.dest, [p for p, _ in a.others] if a.others and a.action == "replace" else [])
                for a in self.ticked()]
        if not jobs:
            self.status("Tick at least one album to send (rows set to \"Don't send\" are left out).")
            return
        # "Keep both" is a deliberate choice: remember it so R1 doesn't report the pair later
        kept = [rules.exception_key("duplicate", a.artist, library.clean_album_name(a.name))
                for a, _, _ in jobs if a.others and a.action == "keep"]
        if kept:
            prefs.set_json(rules.EXCEPTIONS, sorted(set(prefs.get_json(rules.EXCEPTIONS, []) or []) | set(kept)))
        plans = self._plans(jobs, lib)
        n = len(plans)
        after = ("After each copy is checked, its download folder is moved to your desktop's bin. "
                 if self.delete_after.isChecked() else "")
        if not history.preview(self, f"Send {n} album{'s' if n != 1 else ''} to the library", [p for _, p in plans],
                               footer=after + "Replaced copies go to a hidden bin in the library. Everything is "
                                              "recorded in History and can be undone."):
            return
        self._start(plans, lib)

    def _plans(self, jobs, lib):
        plans = []
        for album, dest, retire in jobs:
            plan = safeio.Plan(f"Send {album.artist} — {library.clean_album_name(album.name)}", lib)
            plan.copy_tree(album.path, dest)
            for old in retire:
                plan.retire(old)
            if self.delete_after.isChecked():
                plan.trash(album.path)
            plans.append((album, plan))
        return plans

    def _start(self, plans, lib, auto=False):
        self._auto = auto
        self.worker = SendWorker(plans, staging_folder(), self.delete_after.isChecked(), lib)
        self.worker.progress.connect(self._progress)
        self.worker.albumDone.connect(self._album_done)
        self.worker.allDone.connect(self._all_done)
        self._sending(True)
        self.worker.start()

    def auto_send(self):
        """Sends the finished downloads that need no decision (new to the library, nothing to merge
        or replace), without the preview. Same checksums and History as a manual send."""
        if self.busy():
            return
        lib = self.library_path()
        if safeio.library_state(lib) != "ok":
            self.status("Auto-send skipped: the library isn't available or hasn't been confirmed yet "
                        "(send once by hand to confirm it).", error=True)
            return

        def go():
            if self.busy():
                return
            ready = [a for a in self.albums if a.kind == "album" and a.state == "ready"]
            albums = automation.auto_sendable(self.albums)
            if not albums:
                return
            self._auto_left = len(ready) - len(albums)
            self._start(self._plans([(a, a.dest, []) for a in albums], lib), lib, auto=True)
        self.refresh(then=go, force=True)

    def _sending(self, on):
        for w in (self.btn_refresh, self.delete_after, self.btn_bin, self.table):
            w.setEnabled(not on)
        for w in (self.btn_send, self.btn_open, self.size_label):
            w.setVisible(not on)
        self.btn_stop.setVisible(on)
        self.progress.setVisible(on)
        self.progress.setValue(0)
        if not on:
            self._ticked_changed()

    def _progress(self, percent, name):
        self.progress.setValue(percent)
        self.progress.setFormat(f"{name} — %p%")

    def _album_done(self, path, ok, message):
        for r, album in enumerate(self.albums):
            if album.path == path:
                self.table.removeCellWidget(r, C_NOTE)
                cell = self.table.item(r, C_NOTE)
                cell.setText(message)
                cell.setToolTip(message)
                cell.setData(rows.TONE, "ok" if ok else "bad")
                cell.setData(rows.DOT, "ok" if ok else "bad")

    def _stop(self):
        if self.worker:
            self.worker.stop()

    def _all_done(self, sent, failed):
        self._sending(False)
        self.worker = None
        auto, self._auto = self._auto, False
        msg = f"Sent {sent} album{'s' if sent != 1 else ''} to the library."
        if failed:
            msg += f" {failed} failed — see the Note column."
        self.status(msg, error=bool(failed))
        if sent:
            self._rescan_navidrome(msg, bool(failed))
            self.librarySent.emit()
        if not failed:
            self.refresh(force=True)
        if auto:
            self.autoSendDone.emit(sent, failed, self._auto_left)

    def _rescan_navidrome(self, msg, error):
        from . import navidrome
        if not (navidrome.configured() and prefs.get_bool(prefs.NAVIDROME_RESCAN, True)):
            return

        def ok(_r):
            self.status(msg + " Navidrome is rescanning.", error=error)

        def fail(err):
            self.status(msg + f" Navidrome rescan didn't start: {err}", error=True)
        run_async(lambda: navidrome.Navidrome.from_settings().start_scan(), ok, fail)

    def busy(self):
        return bool(self.worker and self.worker.isRunning())
