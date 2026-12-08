"""Shared UI for the safety layer: the library guard prompt, the preview dialog and the
History page with Undo."""

import datetime
import os
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QScrollArea,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import safeio
from .client import run_async

_journal = None


def journal():
    global _journal
    if _journal is None:
        _journal = safeio.Journal()
    return _journal


def ensure_library(parent, root):
    """Checks the guard; offers to confirm an unmarked library. True when writing is allowed."""
    state = safeio.library_state(root)
    if state == "ok":
        return True
    if state == "missing":
        QMessageBox.warning(parent, "Library not available",
                            f"The library folder isn't available:\n{root}\n\nIs the TrueNAS share mounted? "
                            "Nothing was changed.")
        return False
    try:
        letters = sorted(e for e in os.listdir(root) if not e.startswith("."))
    except OSError:
        letters = []
    sample = ", ".join(letters[:12]) + ("…" if len(letters) > 12 else "")
    answer = QMessageBox.question(
        parent, "Confirm your library",
        f"Is this your music library?\n\n{root}\n\nIt contains: {sample or '(nothing)'}\n\n"
        "The app will place a small hidden file here (.qobuz-dl-gui-library). From then on it only writes to "
        "this folder while that file is present — so if the share isn't mounted, nothing gets written by mistake.")
    if answer != QMessageBox.Yes:
        return False
    try:
        safeio.mark_library(root)
    except OSError as e:
        QMessageBox.warning(parent, "Confirm your library", f"Couldn't write the marker file: {e}")
        return False
    return True


def preview(parent, title, plans, footer=""):
    """Shows every step of the plans before anything happens. True to go ahead."""
    from . import theme
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.resize(760, 560)
    total = sum(p.total_bytes() for p in plans)
    roots = {p.library_root for p in plans if p.library_root}
    root = roots.pop() if len(roots) == 1 else ""
    n = len(plans)
    where = f" to {root}" if root else ""
    copy = f", {safeio._human(total)} to copy{where}" if total else (f" in {root}" if root else "")
    head = QLabel(f"{n} change{'s' if n != 1 else ''}{copy}. Nothing happens until you press Go ahead.")
    head.setWordWrap(True)

    listing = QWidget()
    listing.setObjectName("planlist")
    listing.setAttribute(Qt.WA_StyledBackground, True)
    lv = QVBoxLayout(listing)
    lv.setContentsMargins(0, 0, 0, 0)
    lv.setSpacing(0)
    for i, p in enumerate(plans):
        what, album, artist = describe_batch(p.title)
        entry = QFrame()
        entry.setObjectName("planentry")
        entry.setProperty("last", i == n - 1)
        ev = QVBoxLayout(entry)
        ev.setContentsMargins(12, 8, 12, 8)
        ev.setSpacing(2)
        name = QLabel(f"{artist}, {album}" if artist and album else p.title)
        name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ev.addWidget(name)
        for line in p.describe():
            if root:
                line = line.replace(root.rstrip(os.sep) + os.sep, "").replace("each checked with SHA-256",
                                                                            "each checked after copying")
            small = QLabel(line)
            small.setProperty("muted", True)
            small.setWordWrap(True)
            small.setTextInteractionFlags(Qt.TextSelectableByMouse)
            ev.addWidget(small)
        lv.addWidget(entry)
    lv.addStretch(1)
    scroll = QScrollArea()
    scroll.setObjectName("planscroll")
    scroll.setWidgetResizable(True)
    scroll.setWidget(listing)

    cancel = QPushButton("Cancel")
    go = QPushButton("Go ahead")
    go.setDefault(True)
    theme.primary(go)
    cancel.clicked.connect(dlg.reject)
    go.clicked.connect(dlg.accept)
    buttons = QHBoxLayout()
    buttons.addStretch(1)
    buttons.addWidget(cancel)
    buttons.addWidget(go)
    v = QVBoxLayout(dlg)
    v.setContentsMargins(16, 14, 16, 14)
    v.setSpacing(10)
    v.addWidget(head)
    v.addWidget(scroll, 1)
    f = QLabel(footer or "Everything is recorded in History and can be undone.")
    f.setWordWrap(True)
    f.setProperty("muted", True)
    v.addWidget(f)
    v.addLayout(buttons)
    dlg._go = go
    return bool(dlg.exec())


KIND_TEXT = {"copy": "Copied", "move": "Moved to bin", "trash": "Moved to Trash", "tags": "Tags rewritten",
             "add_file": "Added", "mkdir": "Created folder", "purge": "Deleted permanently",
             "rename": "Moved"}


STATUS_TEXT = {"done": ("", None), "undone": ("Undone", "text2"), "partly undone": ("Partly undone", "text2"),
               "failed": ("Failed", "bad"), "running": ("Not finished", "warn")}
_TITLES = [
    (re.compile(r"^Send (?P<artist>.+?) — (?P<album>.+)$"), "Sent to the library"),
    (re.compile(r"^Keep one copy — (?P<artist>.+?) — (?P<album>.+)$"), "Moved the extra copies to the bin"),
    (re.compile(r"^Move unofficial release to bin — (?P<artist>.+?) — (?P<album>.+)$"), "Moved to the bin"),
    (re.compile(r"^Add cover — (?P<artist>.+?) — (?P<album>.+)$"), "Added a cover"),
    (re.compile(r"^One album artist \((?P<artist>.+)\) — (?P<album>.+)$"), "Wrote one album artist tag"),
    (re.compile(r"^Empty replaced bin \((?P<album>\d+ albums?)\)$"), "Emptied the bin"),
    (re.compile(r"^Playlist sync — (?P<album>.+)$"), "Playlist sync"),
]
_MOVE = re.compile(r"^Move (?P<artist>.+) to (?P<letter>[^ ]+)$")


def describe_batch(title):
    """A recorded change's title as (what happened, album, artist) for the History list."""
    for pattern, what in _TITLES:
        m = pattern.match(title)
        if m:
            return what, m.groupdict().get("album", ""), m.groupdict().get("artist", "")
    m = _MOVE.match(title)
    if m:
        return f"Moved to letter folder {m['letter']}", "The whole artist folder", m["artist"]
    return title, "", ""


def day_label(when, today=None):
    today = today or datetime.date.today()
    day = when.date()
    if day == today:
        return "Today"
    if day == today - datetime.timedelta(days=1):
        return "Yesterday"
    return f"{day.day} {day.strftime('%B')}" + ("" if day.year == today.year else f" {day.year}")


def steps_text(batch):
    lines = []
    for o in journal().ops(batch["id"]):
        what = KIND_TEXT.get(o["kind"], o["kind"])
        path = o["dst"] if o["kind"] in ("copy", "add_file", "mkdir") else o["src"]
        extra = f" → {o['dst']}" if o["kind"] in ("move", "trash", "rename") else ""
        state = "" if o["status"] == "done" else f" ({o['status']})"
        lines.append(f"{what}: {path}{extra}{state}")
    if batch["note"]:
        lines += ["", f"Note: {batch['note']}"]
    return "\n".join(lines) or "No steps were recorded."


class HistoryPage(QWidget):
    """Library → History: every change the app made, newest first and grouped by day, with Undo."""
    changed = Signal()                   # something was undone: the other pages read the folders again

    COLS = ["Time", "What happened", "Album", "Artist", "Status", ""]

    def __init__(self, parent=None):
        super().__init__(parent)
        from . import rows
        self.table = rows.table(self.COLS, stretch=(2,), height=rows.ROW_ONE, name="history")
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.Interactive)
        hh.setSectionResizeMode(3, QHeaderView.Interactive)
        hh.setSectionResizeMode(4, QHeaderView.Interactive)
        self.table.setColumnWidth(1, 240)
        self.table.setColumnWidth(3, 260)
        self.table.setColumnWidth(4, 150)
        rows.fixed(self.table, 5, 150)
        self.empty = QLabel("Nothing has been changed yet. Albums you send and problems you fix are listed here, "
                            "and each can be undone.")
        self.empty.setObjectName("empty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.empty, 1)
        self.rows = []                    # per table row: the batch, or None for a day heading
        self._row_buttons = rows.SelectedRowWidget(self.table, 5, self._buttons_for)
        self.table.doubleClicked.connect(lambda i: self.show_steps(i.row()))
        self.reload()

    def reload(self):
        from . import rows
        self._row_buttons.clear()
        batches = sorted(journal().batches(500), key=lambda b: (b["started"], b["id"]), reverse=True)
        self.rows = []
        self.table.clearSpans()
        self.table.setRowCount(0)
        day = None
        for b in batches:
            when = datetime.datetime.fromtimestamp(b["started"])
            label = day_label(when)
            if label != day:
                day = label
                self._add_heading(label)
            self._add_batch(b, when, rows)
        self.table.setVisible(bool(batches))
        self.empty.setVisible(not batches)

    def _add_heading(self, label):
        from . import rows
        r = self.table.rowCount()
        self.table.insertRow(r)
        item = QTableWidgetItem(label)
        item.setData(rows.HEADING, True)
        item.setFlags(Qt.ItemIsEnabled)
        self.table.setItem(r, 0, item)
        self.table.setSpan(r, 0, 1, len(self.COLS))
        self.table.setRowHeight(r, 28)
        self.rows.append(None)

    def _add_batch(self, b, when, rows):
        r = self.table.rowCount()
        self.table.insertRow(r)
        what, album, artist = describe_batch(b["title"])
        status, tone = STATUS_TEXT.get(b["status"], (b["status"].capitalize(), None))
        cells = [when.strftime("%H:%M"), what, album, artist, status, ""]
        for c, text in enumerate(cells):
            item = QTableWidgetItem(text)
            item.setToolTip(b["title"] if c in (1, 2) else (b["note"] or text))
            if c == 0:
                item.setData(rows.TONE, "text2")
            if c == 4 and tone:
                item.setData(rows.TONE, tone)
                if tone == "bad":
                    item.setData(rows.DOT, "bad")
            self.table.setItem(r, c, item)
        self.rows.append(b)

    def batch_at(self, row):
        return self.rows[row] if 0 <= row < len(self.rows) else None

    @staticmethod
    def can_undo(batch):
        return bool(batch) and batch["status"] in ("done", "failed", "partly undone")

    def _buttons_for(self, row):
        from . import rows
        b = self.batch_at(row)
        if b is None:
            return None
        details = rows.quiet_button("Steps…", "Every step of this change")
        details.clicked.connect(lambda: self.show_steps(row))
        widgets = [details]
        if self.can_undo(b) and b["title"] and not b["title"].startswith("Empty replaced bin"):
            undo = rows.quiet_button("Undo")
            undo.clicked.connect(lambda: self.undo(b))
            widgets.append(undo)
        return rows.button_row(*widgets)

    def show_steps(self, row):
        b = self.batch_at(row)
        if b is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Steps")
        box.setText(b["title"])
        box.setInformativeText(datetime.datetime.fromtimestamp(b["started"]).strftime("%d %B %Y, %H:%M"))
        box.setDetailedText(steps_text(b))
        box.exec()

    def undo(self, b):
        if QMessageBox.question(self, "Undo", f"Undo “{b['title']}”?\n\nA file that was changed since is left "
                                "alone and reported.") != QMessageBox.Yes:
            return

        def done(result):
            n, skipped = result
            self.reload()
            msg = f"Undid {n} step{'s' if n != 1 else ''}."
            if skipped:
                msg += "\n\nLeft alone:\n" + "\n".join(f"• {s}" for s in skipped[:10])
            QMessageBox.information(self, "Undo", msg)
            self.changed.emit()

        def fail(msg):
            self.reload()
            QMessageBox.warning(self, "Undo", f"Undo stopped: {msg}")
        run_async(lambda: journal().undo(b["id"]), done, fail)
