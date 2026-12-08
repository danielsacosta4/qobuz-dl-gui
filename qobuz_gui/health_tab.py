"""Library → Problems (the library doctor) and Library → Missing albums (complete my artists)."""

import dataclasses
import datetime
import os

from PySide6.QtCore import QThread, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
    QMessageBox, QProgressBar, QPushButton, QTableWidgetItem, QTabWidget, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from . import automation, doctor, history, matching, navidrome, prefs, qobuz_guard, rows, rules, safeio, studio, theme
from .client import run_async
from .library_tab import library_folder
from .studio_dialog import EMPTY_LIST, StudioCompare, no_list_found

IGNORED = rules.EXCEPTIONS
FIX_TEXT = {
    doctor.DUPLICATE: "Move the extra copies to the replaced bin",
    doctor.LOCATION: "Move the artist folder to the right letter",
    doctor.UPGRADE: "Download better version",
    doctor.EXPLICIT: "Download explicit version",
    doctor.MISSING_TRACKS: "Download full album",
    doctor.NO_COVER: "Add cover.jpg from Qobuz",
    doctor.SPLIT: "Write one album artist tag",
    doctor.UNOFFICIAL: "Move to replaced bin",
}


class ScanWorker(QThread):
    progressed = Signal(int, int, str)
    finishedScan = Signal(object, object, str)     # issues, completion, error

    def __init__(self, session, use_mb, choice=None, use_qobuz=False, only=None):
        super().__init__()
        self.session = session                       # a session.background(): counted against the daily budget
        self.use_mb = use_mb
        self.choice = choice or studio.Choice()      # read on the GUI thread, used on this one
        self.use_qobuz = use_qobuz
        self.only = only
        self.note = ""
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            scanner = doctor.Scanner(self.session, library_folder(), use_musicbrainz=self.use_mb,
                                     progress=lambda n, t, a: self.progressed.emit(n, t, a),
                                     should_stop=lambda: self._stop,
                                     prefer_explicit=prefs.get_bool(prefs.PREFER_EXPLICIT, True),
                                     studio=self.choice, use_qobuz=self.use_qobuz, only_artists=self.only)
            issues, completion = scanner.run()
            self.note = scanner.note
            self.finishedScan.emit(issues, completion, "")
        except Exception as e:
            self.finishedScan.emit([], [], str(e) or e.__class__.__name__)


def build_fix_plans(file_fixes, lib):
    """Builds one safeio.Plan per fix (covers are downloaded first so the preview is exact).
    Returns (plans, problems). Run from a worker thread."""
    import requests
    from . import library as L
    plans, problems = [], []
    for i in file_fixes:
        try:
            if not i.folder:
                raise ValueError("couldn't find the album folder")
            if i.kind == doctor.NO_COVER:
                if not i.cover_url:
                    raise ValueError("no cover to download: run Check on Qobuz for this artist first")
                r = requests.get(i.cover_url, timeout=30)
                r.raise_for_status()
                plan = safeio.Plan(f"Add cover — {i.artist} — {i.album}", lib)
                plan.add_file(os.path.join(i.folder, "cover.jpg"), r.content)
            elif i.kind == doctor.DUPLICATE:
                retire = [f for f in i.extra.get("retire") or [] if os.path.isdir(f)]
                if not retire:
                    raise ValueError("couldn't confirm which folders are the extra copies — "
                                     "open the folder and sort it by hand, or mark it as an exception")
                plan = safeio.Plan(f"Keep one copy — {i.artist} — {i.album}", lib)
                for f in retire:
                    plan.retire(f)
            elif i.kind == doctor.LOCATION:
                dst = i.extra.get("to") or ""
                if not dst:
                    raise ValueError("this folder needs sorting by hand")
                if os.path.lexists(dst):
                    raise ValueError(f"{dst} already exists — merge the two folders by hand")
                plan = safeio.Plan(f"Move {i.artist} to {os.path.basename(os.path.dirname(dst))}", lib)
                plan.relocate(i.folder, dst)
            elif i.kind == doctor.SPLIT:
                artist = i.extra.get("album_artist") or i.artist
                plan = safeio.Plan(f"One album artist ({artist}) — {i.album}", lib)
                for root, _, files in os.walk(i.folder):
                    for f in sorted(files):
                        if os.path.splitext(f)[1].lower() in L.AUDIO_EXT:
                            plan.set_tags(os.path.join(root, f), {"albumartist": [artist]})
            else:
                plan = safeio.Plan(f"Move unofficial release to bin — {i.artist} — {i.album}", lib)
                plan.retire(i.folder)
            plans.append((i, plan))
        except Exception as e:
            problems.append((i, str(e)))
    return plans, problems



def run_fix_plans(plans, problems=()):
    """Executes the plans into History. Returns (done issues, [(issue, error)])."""
    done, failed = [], list(problems)
    for i, plan in plans:
        try:
            plan.execute(history.journal())
            done.append(i)
        except Exception as e:
            failed.append((i, str(e)))
    return done, failed


def studio_copy(completion, missing):
    """The same artist with only some of the missing albums (for Export ticked)."""
    return dataclasses.replace(completion, missing=list(missing))


def _cell(text, tip=None, colour=None, align=None):
    c = QTableWidgetItem(str(text))
    c.setToolTip(tip or str(text))
    if colour is not None:
        c.setForeground(QBrush(colour))
    if align is not None:
        c.setTextAlignment(align)
    return c


def _bar(name):
    """A row under the strip, for filters (the bar colour of the window, a line under it)."""
    w = QWidget()
    w.setObjectName(name)
    w.setAttribute(Qt.WA_StyledBackground, True)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(16, 6, 16, 6)
    lay.setSpacing(12)
    return w, lay


def _actions(*widgets):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    for x in widgets:
        lay.addWidget(x)
    return w


def problem_label(issue):
    """The problem's name without its rule number ("R1 · More than one copy" -> "More than one copy")."""
    label = issue.extra.get("label") or doctor.LABELS[issue.kind]
    return label.split(" · ", 1)[1] if " · " in label else label


class HealthTab(QWidget):
    # previous completion, issues, completion, quiet (started by the background check)
    scanFinished = Signal(object, object, object, bool)
    scanFailed = Signal(str, bool)          # reason, quiet — a failed or stopped scan
    countsChanged = Signal(int, int)        # missing albums, problems (not counting hidden ones)
    browseArtist = Signal(str)              # Open artist: show the artist on the Search page

    def __init__(self, session, download_tab, status, parent=None):
        super().__init__(parent)
        self._quiet = False
        self._partial = None             # artists of a "Check on Qobuz" run (merged into the results), else None
        self._previous = []
        self.session = session
        self.download_tab = download_tab
        self.status = status
        self.worker = None
        self.issues = []
        self.completion = []
        self._checked_at = ""

        # while a scan runs: what it is doing, and Stop
        self.progress = QProgressBar()
        self.btn_stop = QPushButton("Stop")
        self.scanbar, sl = _bar("scanbar")
        sl.addWidget(self.progress, 1)
        sl.addWidget(self.btn_stop)
        self.scanbar.setVisible(False)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_doctor(), "Problems")
        self.tabs.addTab(self._build_artists(), "Missing albums")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.scanbar)
        lay.addWidget(self.tabs, 1)

        self._report_dir = None
        self.download_tab.runner.jobChanged.connect(self._report_job_changed)
        self.download_tab.runner.jobChanged.connect(lambda _j: self._queue_states())
        self.download_tab.runner.queueChanged.connect(self._queue_states)
        self.btn_stop.clicked.connect(self._stop)

        when, issues, completion = doctor.load_results()
        if when:
            self._show_results(issues, completion, when)
        else:
            self._set_checked("Not checked yet")
            self._fill_issues()
            self._fill_tree()

    @staticmethod
    def use_musicbrainz():
        return prefs.get_bool("doctor_use_mb", True)

    def _check_again_button(self):
        b = QPushButton("Check again")
        b.setToolTip("Read the library from Navidrome and check it again: duplicates, wrong letter, split albums, "
                     "missing covers, and your albums against the studio-album lists (Wikipedia answers are kept for "
                     "30 days). It does not contact Qobuz.")
        b.clicked.connect(lambda: self.scan())
        return b

    def _set_checked(self, text):
        self._checked_at = text
        for label in (self.checked_problems, self.checked_missing):
            label.setText(text)

    # ================= Problems ==================================================
    def _build_doctor(self):
        self.kind_filter = QComboBox()
        self.kind_filter.addItem("All kinds", "")
        self.kind_filter.addItem("Rule breaks only (R1–R5)", "rules")
        for k, label in doctor.LABELS.items():
            self.kind_filter.addItem(label, k)
        self.kind_filter.setToolTip("\n\n".join(f"{k} {n}: {t}" for k, (n, t) in rules.RULES.items()))
        self.show_ignored = QCheckBox("Show hidden")
        self.show_ignored.setToolTip("Problems you hid because they are fine as they are")
        self.rules_line = QLabel("")
        self.rules_line.setTextFormat(Qt.RichText)
        self.rules_line.setProperty("muted", True)
        self.rules_line.setToolTip("\n\n".join(f"{k} {n}: {t}" for k, (n, t) in rules.RULES.items()))
        self.checked_problems = QLabel("")
        self.checked_problems.setProperty("muted", True)
        bar, top = _bar("subbar")
        top.addWidget(self.kind_filter)
        top.addWidget(self.show_ignored)
        top.addStretch(1)
        top.addWidget(self.rules_line)
        top.addWidget(self.checked_problems)

        self.table = rows.table(["", "Problem", "Album", "What was found", ""], stretch=(3,))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(2, QHeaderView.Interactive)
        self.table.setColumnWidth(2, 300)
        rows.fixed(self.table, 4, 190)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(2, Qt.AscendingOrder)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._issue_menu)
        self.table.doubleClicked.connect(lambda _i: self._open_folder())
        self._issue_buttons = rows.SelectedRowWidget(self.table, 4, self._issue_buttons_for)
        self.issue_empty = QLabel("")
        self.issue_empty.setObjectName("empty")
        self.issue_empty.setAlignment(Qt.AlignCenter)
        self.issue_empty.setWordWrap(True)

        # on the right of the strip
        self.btn_qobuz_problems = QPushButton("Check on Qobuz…")
        self.btn_qobuz_problems.setToolTip("Hi-Res or explicit version available, missing tracks, covers to "
                                           "download: for the artists of the ticked problems, within today's Qobuz "
                                           "request limit")
        self.safe_note = QLabel("Off in Safe mode")
        self.safe_note.setProperty("muted", True)
        self.btn_report = QPushButton("Save library report…")
        self.btn_report.setToolTip("Measure the library against the rules and write a report folder "
                                   "(numbers, CSV lists, a spot-check sample). Nothing is changed.")
        self.btn_fix = QPushButton("Fix ticked")
        theme.primary(self.btn_fix)
        self.btn_scan = self._check_again_button()
        self.btn_scan.setDefault(True)
        self.problems_bar = _actions(self.btn_qobuz_problems, self.safe_note, self.btn_report, self.btn_fix,
                                     self.btn_scan)

        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(bar)
        v.addWidget(self.table, 1)
        v.addWidget(self.issue_empty, 1)

        self.kind_filter.currentIndexChanged.connect(self._fill_issues)
        self.show_ignored.toggled.connect(self._fill_issues)
        self.btn_fix.clicked.connect(self._fix)
        self.btn_report.clicked.connect(self.run_report)
        self.btn_qobuz_problems.clicked.connect(
            lambda: self._qobuz_check(sorted({i.artist for i in self._issue_rows()})))
        self.table.itemChanged.connect(lambda item: self._ticks_changed() if item.column() == 0 else None)
        return w

    def _ignored(self):
        return set(prefs.get_json(IGNORED, []) or [])

    @staticmethod
    def _is_exception(issue, stored):
        return issue.key in stored or issue.legacy_key in stored

    def _fill_issues(self):
        kind = self.kind_filter.currentData()
        stored = self._ignored()
        ignored = {i.key for i in self.issues if self._is_exception(i, stored)}

        def wanted(i):
            if kind == "rules":
                return bool(i.rule)
            return not kind or i.kind == kind
        shown = [i for i in self.issues
                 if wanted(i) and (self.show_ignored.isChecked() or i.key not in ignored)]
        self._issue_buttons.clear()
        self._filling_issues = True
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(shown))
        for r, issue in enumerate(shown):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            check.setCheckState(Qt.Unchecked)
            check.setData(Qt.UserRole, self.issues.index(issue))
            self.table.setItem(r, 0, check)
            hidden = issue.key in ignored
            name = _cell(problem_label(issue) + (" (hidden)" if hidden else ""),
                         tip=(f"Rule {issue.rule}: {rules.RULES[issue.rule][1]}" if issue.rule in rules.RULES
                              else problem_label(issue)))
            if hidden:
                name.setData(rows.TONE, "text2")
            self.table.setItem(r, 1, name)
            album = _cell(issue.album, tip=issue.folder or issue.album)
            album.setData(rows.SUB, issue.artist)
            album.setData(Qt.DecorationRole, rows.letter_icon(issue.artist or issue.album))
            album.setData(Qt.UserRole + 1, issue.folder)
            self.table.setItem(r, 2, album)
            found = _cell(issue.detail)
            found.setData(rows.SUB, "Fix: " + FIX_TEXT[issue.kind][0].lower() + FIX_TEXT[issue.kind][1:])
            self.table.setItem(r, 3, found)
            self.table.setItem(r, 4, _cell(""))
        self.table.setSortingEnabled(True)
        self._filling_issues = False
        self._load_issue_covers([i.folder for i in shown if i.folder])

        n = sum(1 for i in self.issues if i.key not in ignored)
        if not self.issues:
            text = ("No problems found." if self._checked_at and self._checked_at != "Not checked yet" else
                    "Press Check again to look for problems in your library: more than one copy, wrong letter "
                    "folder, albums split in Navidrome, missing covers.")
        elif not shown:
            text = "Nothing here with these filters."
        else:
            text = ""
        self.issue_empty.setText(text)
        self.issue_empty.setVisible(bool(text))
        self.table.setVisible(not text)
        # one short mark per rule: ✔ when kept, else how many breaks
        parts = []
        for code in rules.RULES:
            kinds = [k for k, r in doctor.RULE_OF.items() if r == code]
            breaks = sum(1 for i in self.issues if i.kind in kinds and i.key not in ignored)
            parts.append(f"{code} " + (theme.span("✔", theme.OK) if not breaks else theme.span(str(breaks), theme.WARN)))
        self.rules_line.setText("&nbsp;&nbsp;".join(parts) if self.issues else "")
        self._problem_count = n
        self._emit_counts()
        self._ticks_changed()

    def _load_issue_covers(self, folders):
        if not folders:
            return
        folders = list(dict.fromkeys(folders))[:300]

        def done(images):
            for r in range(self.table.rowCount()):
                item = self.table.item(r, 2)
                img = images.get(item.data(Qt.UserRole + 1)) if item is not None else None
                if img is not None:
                    item.setData(Qt.DecorationRole, rows.image_icon(img))
        run_async(lambda: rows.read_covers(folders), done, lambda _m: None)

    def _emit_counts(self):
        missing = sum(len(c.missing) for c in self.completion if c.total)
        self.countsChanged.emit(missing, getattr(self, "_problem_count", 0))

    def _issue_rows(self, ticked=True):
        out = []
        for r in range(self.table.rowCount()):
            c = self.table.item(r, 0)
            if c is None:
                continue
            if (ticked and c.checkState() == Qt.Checked) or (not ticked and c.isSelected()):
                out.append(self.issues[c.data(Qt.UserRole)])
        return out

    def _tick(self, on):
        for r in range(self.table.rowCount()):
            self.table.item(r, 0).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def _ticks_changed(self):
        if getattr(self, "_filling_issues", False):
            return
        n = len(self._issue_rows())
        self.btn_fix.setText(f"Fix {n} ticked" if n else "Fix ticked")
        self.btn_fix.setEnabled(bool(n))
        safe = prefs.safe_mode()
        self.btn_qobuz_problems.setEnabled(bool(n) and not safe and not self.busy())
        self.safe_note.setVisible(safe)

    def _issue_buttons_for(self, row):
        c = self.table.item(row, 0)
        if c is None:
            return None
        issue = self.issues[c.data(Qt.UserRole)]
        widgets = []
        if issue.folder:
            folder = rows.quiet_button("Open folder", issue.folder)
            folder.clicked.connect(self._open_folder)
            widgets.append(folder)
        hidden = self._is_exception(issue, self._ignored())
        hide = rows.quiet_button("Show again" if hidden else "Hide",
                                 "Bring it back into the list" if hidden else
                                 "It is fine as it is: no longer counted as a problem (Show hidden brings it back)")
        hide.clicked.connect(lambda: self._hide([issue], not hidden))
        widgets.append(hide)
        return rows.button_row(*widgets)

    def _issue_menu(self, pos):
        menu = QMenu(self)
        menu.addAction("Tick all shown", lambda: self._tick(True))
        menu.addAction("Untick all", lambda: self._tick(False))
        ticked = self._issue_rows()
        if ticked:
            menu.addSeparator()
            menu.addAction(f"Hide {len(ticked)} ticked", lambda: self._hide(ticked, True))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _open_folder(self):
        for i in self._issue_rows(ticked=False)[:5]:
            if i.folder and os.path.isdir(i.folder):
                QDesktopServices.openUrl(QUrl.fromLocalFile(i.folder))

    def _hide(self, issues, on=True):
        stored = self._ignored()
        keys = {i.key for i in issues} | {i.legacy_key for i in issues}
        stored = (stored | {i.key for i in issues}) if on else (stored - keys)
        prefs.set_json(IGNORED, sorted(stored))
        self._fill_issues()

    def _ignore(self):
        self._hide(self._issue_rows(), True)

    def _fix(self):
        ticked = self._issue_rows()
        if not ticked:
            self.status("Tick the problems you want fixed first.")
            return
        downloads = [i for i in ticked if i.kind in (doctor.UPGRADE, doctor.EXPLICIT, doctor.MISSING_TRACKS) and i.url]
        covers = [i for i in ticked if i.kind == doctor.NO_COVER]
        splits = [i for i in ticked if i.kind == doctor.SPLIT]
        bins = [i for i in ticked if i.kind == doctor.UNOFFICIAL]
        dupes = [i for i in ticked if i.kind == doctor.DUPLICATE]
        moves = [i for i in ticked if i.kind == doctor.LOCATION]
        lines = []
        if downloads:
            lines.append(f"• Queue {len(downloads)} download{'s' if len(downloads) != 1 else ''}. When they finish, "
                         "send them from Library → Ready to send, which will offer to replace the old copies.")
        if covers:
            lines.append(f"• Save cover.jpg from Qobuz into {len(covers)} album folder{'s' if len(covers) != 1 else ''}.")
        if splits:
            lines.append(f"• Rewrite the album artist tag in {len(splits)} album folder{'s' if len(splits) != 1 else ''} "
                         "so Navidrome shows each as one album. This changes the files' tags.")
        if bins:
            lines.append(f"• Move {len(bins)} album{'s' if len(bins) != 1 else ''} to the hidden replaced bin "
                         "(nothing is deleted until you empty it in Library → Ready to send).")
        if dupes:
            lines.append(f"• For {len(dupes)} album{'s' if len(dupes) != 1 else ''} in the library more than once, "
                         "keep the best copy and move the others to the hidden replaced bin.")
        if moves:
            lines.append(f"• Move {len(moves)} artist folder{'s' if len(moves) != 1 else ''} to the right letter.")
        if not lines:
            self.status("None of the ticked problems can be fixed automatically.")
            return
        if QMessageBox.question(self, "Fix problems", "\n\n".join(lines)) != QMessageBox.Yes:
            return

        # downloads go through the normal queue (explicit preference and options apply)
        for i in downloads:
            self.download_tab.enqueue([i.url], title=f"{i.artist} — {i.album} ({doctor.LABELS[i.kind].lower()})")

        file_fixes = covers + splits + bins + dupes + moves
        if not file_fixes:
            self.status(f"Queued {len(downloads)} download{'s' if len(downloads) != 1 else ''}.")
            return
        lib = library_folder()
        if not history.ensure_library(self, lib):
            return

        def built(result):
            plans, problems = result
            if not plans:
                self.status("Nothing could be fixed: " + "; ".join(f"{i.album} ({e})" for i, e in problems[:3]),
                            error=True)
                return
            if not history.preview(self, "Fix library problems", [p for _, p in plans]):
                return

            run_async(lambda: run_fix_plans(plans, problems), finished, lambda m: self.status(f"Fixing failed: {m}", error=True))

        def finished(result):
            done, failed = result
            fixed = {id(i) for i in done}
            self.issues = [i for i in self.issues if id(i) not in fixed]
            doctor.save_results(self.issues, self.completion)
            self._fill_issues()
            msg = f"Fixed {len(done)} problem{'s' if len(done) != 1 else ''} (undo from Library → History)"
            if downloads:
                msg += f", queued {len(downloads)} download{'s' if len(downloads) != 1 else ''}"
            if failed:
                msg += f". {len(failed)} couldn't be fixed: " + "; ".join(
                    f"{i.album} ({err})" for i, err in failed[:3])
            self.status(msg, error=bool(failed))
            if done:
                self._rescan()

        run_async(lambda: build_fix_plans(file_fixes, lib), built, lambda m: self.status(f"Preparing fixes failed: {m}", error=True))

    def _rescan(self):
        if navidrome.configured() and prefs.get_bool(prefs.NAVIDROME_RESCAN, True):
            run_async(lambda: navidrome.Navidrome.from_settings().start_scan(), None, None)

    # ================= Missing albums ===============================================
    def _build_artists(self):
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter artists")
        self.filter.setClearButtonEnabled(True)
        self.filter.setMaximumWidth(240)
        self.sort_mode = QComboBox()
        self.sort_mode.addItem("Closest to complete first", "close")
        self.sort_mode.addItem("Most missing first", "missing")
        self.sort_mode.addItem("Artist name", "name")
        self.hide_complete = QCheckBox("Hide complete artists")
        self.hide_complete.setChecked(True)
        self.art_summary = QLabel("")
        self.art_summary.setProperty("muted", True)
        self.checked_missing = QLabel("")
        self.checked_missing.setProperty("muted", True)
        bar, top = _bar("subbar")
        top.addWidget(self.filter)
        top.addWidget(self.sort_mode)
        top.addWidget(self.hide_complete)
        top.addStretch(1)
        top.addWidget(self.art_summary)
        top.addWidget(self.checked_missing)

        self.tree = QTreeWidget()
        self.tree.setObjectName("rows")
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Artist", "Studio albums", ""])
        self.tree.setItemDelegate(rows.Lines(self.tree, rows.ROW_ONE))
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.setMouseTracking(True)
        self.tree.setAllColumnsShowFocus(True)
        th = self.tree.header()
        th.setStretchLastSection(False)
        th.setSectionResizeMode(0, QHeaderView.Stretch)
        th.setSectionResizeMode(1, QHeaderView.Stretch)
        th.setSectionResizeMode(2, QHeaderView.Fixed)
        self.tree.setColumnWidth(2, 230)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.missing_empty = QLabel("")
        self.missing_empty.setObjectName("empty")
        self.missing_empty.setAlignment(Qt.AlignCenter)
        self.missing_empty.setWordWrap(True)

        # on the right of the strip
        self.btn_qobuz_check = QPushButton("Check on Qobuz…")
        self.btn_qobuz_check.setEnabled(not prefs.safe_mode())
        self.btn_qobuz_check.setToolTip("Hi-Res / explicit version available, missing tracks, covers to download — "
                                        "for the ticked (or selected) artists only, within today's Qobuz request "
                                        "limit (Settings → Qobuz contact). Nothing contacts Qobuz in the background.")
        self.btn_export = QPushButton("Export ticked…")
        self.btn_export.setToolTip("Save the ticked missing albums (or every one shown, when nothing is ticked) as "
                                   "a CSV or text file")
        self.btn_get_missing = QPushButton("Download ticked")
        theme.primary(self.btn_get_missing)
        self.btn_scan_missing = self._check_again_button()
        self.missing_bar = _actions(self.btn_qobuz_check, self.btn_export, self.btn_get_missing,
                                    self.btn_scan_missing)

        note = QLabel("Counts official studio albums only (from Wikipedia, or Qobuz's release types checked on "
                      "MusicBrainz). Live albums, compilations, EPs and singles aren't counted.")
        note.setWordWrap(True)
        note.setProperty("muted", True)
        foot, fl = _bar("foot")
        fl.addWidget(note, 1)

        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(bar)
        v.addWidget(self.tree, 1)
        v.addWidget(self.missing_empty, 1)
        v.addWidget(foot)

        self.sort_mode.currentIndexChanged.connect(self._fill_tree)
        self.hide_complete.toggled.connect(self._fill_tree)
        self.filter.textChanged.connect(self._fill_tree)
        self.tree.itemChanged.connect(self._tree_ticked)
        self.tree.currentItemChanged.connect(self._current_changed)
        self.tree.itemDoubleClicked.connect(lambda item, _c: self._compare_lists() if item.parent() is None else None)
        self.btn_get_missing.clicked.connect(self._download_ticked_missing)
        self.btn_export.clicked.connect(self._export_missing)
        self.btn_qobuz_check.clicked.connect(lambda: self._qobuz_check())
        return w

    @staticmethod
    def source_label(c):
        if c.source == studio.WIKI:
            return "edited by you" if studio.Choice.load().override_for(c.artist) else "Wikipedia"
        return "Qobuz's list" if c.verified else "Qobuz's list, unchecked"

    def _sorted_completion(self):
        words = self.filter.text().casefold().split() if hasattr(self, "filter") else []
        rows_ = [c for c in self.completion if c.total and not (self.hide_complete.isChecked() and not c.missing)
                 and all(w in c.artist.casefold() for w in words)]
        mode = self.sort_mode.currentData()
        if mode == "close":
            rows_.sort(key=lambda c: (-(c.owned / c.total), len(c.missing), c.artist.casefold()))
        elif mode == "missing":
            rows_.sort(key=lambda c: (-len(c.missing), c.artist.casefold()))
        else:
            rows_.sort(key=lambda c: c.artist.casefold())
        return rows_

    def _queued(self):
        """Jobs in the download queue by their title ("Artist — Album", lower case)."""
        return {j.title.casefold(): j for j in self.download_tab.runner.jobs}

    @staticmethod
    def _job_state(job):
        """(text, dot colour) of an album that is in the download queue."""
        if job is None:
            return "", None
        if job.status == "running":
            return f"Downloading {job.percent}%" if job.percent else "Downloading", "info"
        if job.status == "queued":
            return "Waiting", "text3"
        if job.status == "done":
            return "Downloaded", "ok"
        if job.status == "failed":
            return "Download failed", "bad"
        return "Stopped", "text3"

    def _fill_tree(self, *_args):
        keep = self._current_artist()
        self._filling_tree = True
        self.tree.clear()
        self._artist_items = {}
        queued = self._queued()
        for c in self._sorted_completion():
            top = QTreeWidgetItem(self.tree)
            top.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            top.setText(0, c.artist)
            top.setData(0, rows.BOLD, True)
            top.setData(0, rows.AFTER, self.source_label(c))
            top.setData(0, Qt.UserRole, self.completion.index(c))
            top.setToolTip(0, (f"Studio albums from Wikipedia ({c.note})" if c.source == studio.WIKI else
                               ("Checked against MusicBrainz's official list" if c.verified
                                else "Not checked on MusicBrainz — based on Qobuz's release types")))
            top.setCheckState(0, Qt.Unchecked)
            for n, m in enumerate(c.missing):
                child = QTreeWidgetItem(top)
                title = m["title"] + (" [E]" if m.get("explicit") else "")
                child.setText(0, title)
                bits = [str(m.get("year") or "")]
                bits.append(m.get("quality") or ("" if m.get("url") else "No Qobuz link yet"))
                child.setData(0, rows.AFTER, "   ".join(b for b in bits if b))
                child.setData(0, Qt.UserRole, n)
                job = queued.get(f"{c.artist} — {m['title']}".casefold())
                text, dot = self._job_state(job)
                child.setText(1, text)
                child.setData(1, rows.DOT, dot)
                child.setData(1, rows.TONE, "text2")
                if job is None or job.status in ("failed", "stopped"):
                    child.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                    child.setCheckState(0, Qt.Unchecked)
                else:
                    child.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self._artist_summary(top, c, queued)
            self._artist_items[c.artist] = top
            if not any(top.child(k).flags() & Qt.ItemIsUserCheckable for k in range(top.childCount())):
                top.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)      # everything is already queued
                top.setData(0, Qt.CheckStateRole, None)
        self._row_widget_item = None
        self._filling_tree = False
        shown = self.tree.topLevelItemCount()
        if not self.completion:
            text = ("Press Check again to compare your albums with each artist's studio albums."
                    if self._checked_at in ("", "Not checked yet") else "No artists to compare yet.")
        elif not shown:
            text = "Nothing here with these filters." if self.filter.text() or not self.hide_complete.isChecked() \
                else "Every artist is complete."
        else:
            text = ""
        self.missing_empty.setText(text)
        self.missing_empty.setVisible(bool(text))
        self.tree.setVisible(not text)
        done = sum(1 for c in self.completion if c.total and not c.missing)
        total = sum(1 for c in self.completion if c.total)
        self._done_text = f"{done} of {total} artists complete" if total else ""
        if keep is not None:
            self._reselect(keep)
        self._tree_ticked()
        self._emit_counts()

    def _artist_summary(self, top, c, queued=None):
        queued = self._queued() if queued is None else queued
        active = sum(1 for m in c.missing
                     if (j := queued.get(f"{c.artist} — {m['title']}".casefold())) is not None
                     and j.status in ("queued", "running"))
        running = sum(1 for m in c.missing
                      if (j := queued.get(f"{c.artist} — {m['title']}".casefold())) is not None and j.status == "running")
        top.setText(1, f"{c.owned} of {c.total}")
        top.setData(1, rows.BAR, (c.owned, active, c.total))
        after = []
        if running:
            after.append(f"{running} downloading")
        if active - running:
            after.append(f"{active - running} waiting")
        top.setData(1, rows.AFTER, ", ".join(after))

    def _queue_states(self):
        """The download queue changed: refresh the Downloading / Waiting marks without rebuilding the list."""
        if not getattr(self, "_artist_items", None):
            return
        queued = self._queued()
        self._filling_tree = True
        for artist, top in self._artist_items.items():
            c = self.completion[top.data(0, Qt.UserRole)]
            for k in range(top.childCount()):
                child = top.child(k)
                m = c.missing[child.data(0, Qt.UserRole)]
                text, dot = self._job_state(queued.get(f"{c.artist} — {m['title']}".casefold()))
                if child.text(1) != text:
                    child.setText(1, text)
                    child.setData(1, rows.DOT, dot)
            self._artist_summary(top, c, queued)
        self._filling_tree = False

    def ticked_missing(self):
        """[(completion, missing album)] of the ticked albums."""
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            c = self.completion[top.data(0, Qt.UserRole)]
            for k in range(top.childCount()):
                child = top.child(k)
                if child.flags() & Qt.ItemIsUserCheckable and child.checkState(0) == Qt.Checked:
                    out.append((c, c.missing[child.data(0, Qt.UserRole)]))
        return out

    def _tree_ticked(self, item=None, column=0):
        if getattr(self, "_filling_tree", False):
            return
        if item is not None and column == 0:
            self._filling_tree = True                    # an artist ticks all of theirs; the albums set the artist
            top = item.parent() or item
            kids = [top.child(k) for k in range(top.childCount()) if top.child(k).flags() & Qt.ItemIsUserCheckable]
            if item.parent() is None:
                state = item.checkState(0)
                if state == Qt.PartiallyChecked:
                    state = Qt.Checked
                    item.setCheckState(0, state)
                for k in kids:
                    k.setCheckState(0, state)
            elif kids:
                on = sum(1 for k in kids if k.checkState(0) == Qt.Checked)
                top.setCheckState(0, Qt.Checked if on == len(kids) else Qt.PartiallyChecked if on else Qt.Unchecked)
            self._filling_tree = False
        ticked = self.ticked_missing()
        n = len(ticked)
        lookups = sum(1 for _c, m in ticked if not m.get("url"))
        self.btn_get_missing.setText(f"Download {n} album{'s' if n != 1 else ''}" if n else "Download ticked")
        self.btn_get_missing.setEnabled(bool(n))
        if n:
            self.art_summary.setText(f"{n} ticked, {lookups} Qobuz request{'s' if lookups != 1 else ''}")
        else:
            self.art_summary.setText(getattr(self, "_done_text", ""))
        self.btn_qobuz_check.setEnabled(not prefs.safe_mode() and not self.busy())

    def _current_artist(self):
        item = self.tree.currentItem() if hasattr(self, "tree") else None
        if item is None:
            return None
        top = item.parent() or item
        try:
            return self.completion[top.data(0, Qt.UserRole)]
        except (IndexError, TypeError):
            return None

    def _current_changed(self, current, _previous):
        """Compare lists… and Open artist on the selected artist's row."""
        top = (current.parent() or current) if current is not None else None
        old = getattr(self, "_row_widget_item", None)
        if old is top:
            return
        if old is not None:
            try:
                w = self.tree.itemWidget(old, 2)
                if w is not None:
                    w.hide()                      # deleted later; don't leave it showing until then
                self.tree.removeItemWidget(old, 2)
            except RuntimeError:
                pass
        self._row_widget_item = top
        if top is None:
            return
        compare = rows.quiet_button("Compare lists…", "See Qobuz's and Wikipedia's studio albums side by side, and "
                                    "correct the list")
        compare.clicked.connect(lambda: (self.tree.setCurrentItem(top), self._compare_lists()))
        open_artist = rows.quiet_button("Open artist", "Show the artist on the Search page")
        open_artist.clicked.connect(lambda: self.browseArtist.emit(top.text(0)))
        self.tree.setItemWidget(top, 2, rows.button_row(compare, open_artist))

    def select_artist(self, name):
        item = getattr(self, "_artist_items", {}).get(name)
        if item is not None:
            self.tree.setCurrentItem(item)
        return item

    def _selected_artists(self):
        c = self._current_artist()
        return [c] if c is not None else []

    def _ticked_artists(self):
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.checkState(0) != Qt.Unchecked:
                out.append(self.completion[top.data(0, Qt.UserRole)])
        return out

    def _tree_menu(self, pos):
        item = self.tree.itemAt(pos)
        menu = QMenu(self)
        if item is not None:
            top = item.parent() or item
            self.tree.setCurrentItem(top if item.parent() is None else item)
            menu.addAction("Compare lists…", self._compare_lists)
            menu.addAction("Open artist", lambda: self.browseArtist.emit(top.text(0)))
            menu.addSeparator()
        menu.addAction("Expand all", self.tree.expandAll)
        menu.addAction("Collapse all", self.tree.collapseAll)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _compare_lists(self, load_qobuz=False):
        sel = self._selected_artists()
        if len(sel) != 1:
            return
        c = sel[0]
        choice = studio.Choice.load()
        self.status(f"Reading {c.artist}'s studio albums from Wikipedia…")

        def work():
            name = (c.names or [c.artist])[0]
            if load_qobuz:                       # you pressed "Load Qobuz data": a search and the artist's page
                qall = doctor.Scanner(self.session, library_folder()).discography_for(c.names or [c.artist])
            else:                                # otherwise only what an earlier look already saved: no request
                qall = doctor.cached_discography(c.names or [c.artist])
            qall = [q for q in qall if matching.artist_matches((q.get("artist") or {}).get("name", ""),
                                                                c.names or [c.artist])]
            return qall, choice.albums_for(c.artist, name)

        def done(result):
            qall, found = result
            self.status("")
            if found is None:
                if no_list_found(self, c.artist, choice):
                    self._compare_lists(load_qobuz)
                    return
                found = EMPTY_LIST               # nothing on Wikipedia: the window still opens, so you can add albums
            keys = set()
            for name in c.owned_titles:
                keys |= matching.library_keys(name)
            rows = studio.compare(c.qobuz_studio, found["albums"], qall, keys)
            if c.source == studio.WIKI and found["albums"]:
                # keep the table in step with the list as it is now (your corrections included)
                c.owned, c.total, c.missing = studio.counts(rows, studio.WIKI)
                c.note = found["page"]
                doctor.save_results(self.issues, self.completion)
                self._fill_tree()
                self._reselect(c)
            dlg = StudioCompare(self, c.artist, rows, c.source, found["page"], qobuz_loaded=bool(qall or c.qobuz_studio),
                                can_load=not prefs.safe_mode(), override=choice.override_for(c.artist),
                                removed=found.get("removed") or ())
            dlg.loadQobuz.connect(lambda: (dlg.accept(), self._compare_lists(load_qobuz=True)))

            def corrected(action):
                studio.edit_override(c.artist, action)
                self._compare_lists(load_qobuz)            # reads the list again and reopens this window
            dlg.overrideRequested.connect(corrected)

            def chosen(source):
                studio.set_source(c.artist, source)
                c.owned, c.total, c.missing = studio.counts(rows, source)
                c.source, c.note = source, found["page"] if source == studio.WIKI else ""
                doctor.save_results(self.issues, self.completion)
                self._fill_tree()
                self._reselect(c)
            dlg.sourceChosen.connect(chosen)
            dlg.downloadRequested.connect(lambda picked: self._queue_missing([(c.artist, {"title": t, "url": u})
                                                                              for t, u in picked]))
            dlg.exec()

        def fail(msg):
            self.status(f"Couldn't compare: {msg}", error=True)
        run_async(work, done, fail)

    def _export_missing(self):
        ticked = self.ticked_missing()
        if ticked:
            picked = {}
            for c, m in ticked:
                picked.setdefault(id(c), (c, []))[1].append(m)
            chosen = [studio_copy(c, ms) for c, ms in picked.values()]
        else:
            chosen = self._sorted_completion()
        rows = studio.missing_rows(chosen)
        if not rows:
            self.status("Nothing is missing for the artists shown.")
            return
        path, _filter = QFileDialog.getSaveFileName(
            self, "Export missing albums", os.path.expanduser("~/missing-albums.csv"),
            "Spreadsheet (*.csv);;Plain text (*.txt)")
        if not path:
            return
        text = studio.missing_text(rows) if path.lower().endswith(".txt") else studio.missing_csv(rows)
        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        except OSError as e:
            self.status(f"Couldn't save the list: {e}", error=True)
            return
        artists = len({r[0] for r in rows})
        self.status(f"Saved {len(rows)} missing album{'s' if len(rows) != 1 else ''} from {artists} "
                    f"artist{'s' if artists != 1 else ''} to {path}")

    def _reselect(self, completion):
        """Selects an artist's row again after the list was refilled."""
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if self.completion[item.data(0, Qt.UserRole)] is completion:
                self.tree.setCurrentItem(item)
                break

    def _queue_missing(self, entries):
        """Queue downloads for [(artist, {title, url})]. A missing album found through Wikipedia has no Qobuz
        link yet: it is looked up now (one search each), because you asked for it."""
        added = 0
        lookup = []
        for artist, m in entries:
            if m.get("url"):
                added += len(self.download_tab.enqueue([m["url"]], title=f"{artist} — {m['title']}"))
            else:
                lookup.append((artist, m))
        if added:
            self.status(f"Queued {added} missing album{'s' if added != 1 else ''}.")
        if not lookup:
            return
        if prefs.safe_mode() and len(lookup) > prefs.SAFE_LOOKUPS:
            self.status(f"Safe mode looks up {prefs.SAFE_LOOKUPS} albums on Qobuz per click: press Download again for "
                        f"the other {len(lookup) - prefs.SAFE_LOOKUPS}.")
            lookup = lookup[:prefs.SAFE_LOOKUPS]
        self.status(f"Looking up {len(lookup)} album{'s' if len(lookup) != 1 else ''} on Qobuz…")

        def work():
            found, missing = [], []
            for artist, m in lookup:
                album = self.session.find_album(artist, m["title"])
                (found if album else missing).append((artist, m, album))
            return found, missing

        def done(result):
            found, missing = result
            n = sum(len(self.download_tab.enqueue([f"https://play.qobuz.com/album/{al['id']}"],
                                                  title=f"{artist} — {m['title']}")) for artist, m, al in found)
            text = f"Queued {added + n} album{'s' if added + n != 1 else ''}."
            if missing:
                text += " Not found on Qobuz: " + "; ".join(f"{a} — {m['title']}" for a, m, _ in missing[:4]) + \
                    (" …" if len(missing) > 4 else "")
            self.status(text, error=bool(missing))
        run_async(work, done, lambda m: self.status(f"Couldn't look the albums up on Qobuz: {m}", error=True))

    def _download_ticked_missing(self):
        entries = [(c.artist, m) for c, m in self.ticked_missing()]
        if not entries:
            self.status("Tick the albums to download first (the box beside an artist ticks all of theirs).")
            return
        lookups = sum(1 for _a, m in entries if not m.get("url"))
        if lookups > 5 and QMessageBox.question(
                self, "Download missing albums",
                f"Queue {len(entries)} albums?\n\n{lookups} of them have no Qobuz link yet: each needs one Qobuz "
                "search first (about a second apart).") != QMessageBox.Yes:
            return
        self._queue_missing(entries)

    # ================= report ====================================================
    def run_report(self):
        import datetime
        import sys
        from .jobs import Job
        if not navidrome.configured():
            QMessageBox.information(self, "Library report", "Set up the Navidrome connection in Settings first.")
            return
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
        self._report_dir = os.path.expanduser(f"~/qobuz-dl-gui-report-{stamp}")
        self.download_tab.runner.enqueue(Job("Library report", [], program=[
            sys.executable, "-u", "-m", "qobuz_gui.report", self._report_dir]))
        self.status(f"Library report queued — it will be written to {self._report_dir}")

    def _report_job_changed(self, job):
        if job.title != "Library report" or job.status not in ("done", "failed"):
            return
        if job.status == "done" and self._report_dir and os.path.isdir(self._report_dir):
            self.status(f"Library report ready: {self._report_dir}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._report_dir))
        elif job.status == "failed":
            self.status("The library report failed — see the log.", error=True)

    # ================= scanning ==================================================
    def scan(self, quiet=False):
        """Starts a scan. quiet: started by the background check (no dialogs). True when started."""
        if self.busy():
            return False
        if not navidrome.configured():
            if not quiet:
                QMessageBox.information(self, "Library doctor", "Set up the Navidrome connection in Settings "
                                        "first — the doctor reads your library from Navidrome.")
            return False
        self._quiet = quiet
        self._previous = list(self.completion)
        self._partial = None
        return self._run(ScanWorker(self.session.background(), self.use_musicbrainz(), studio.Choice.load()),
                         "Reading the library from Navidrome…")

    def _run(self, worker, label):
        self.worker = worker
        self.worker.progressed.connect(self._progress)
        self.worker.finishedScan.connect(self._finished)
        self._scanning(True)
        self.progress.setValue(0)
        self.progress.setFormat(label)
        self.worker.start()
        return True

    def safe_mode_changed(self):
        """Check on Qobuz is off in Safe mode."""
        self._ticks_changed()
        self._tree_ticked()

    def _scanning(self, on):
        for b in (self.btn_scan, self.btn_scan_missing):
            b.setEnabled(not on)
        self.scanbar.setVisible(on)
        safe = prefs.safe_mode()
        self.btn_qobuz_check.setEnabled(not on and not safe)
        self.btn_qobuz_problems.setEnabled(not on and not safe and bool(self._issue_rows()))
        self.safe_note.setVisible(safe)

    def _qobuz_check(self, names=None):
        """Check on Qobuz: the Qobuz-based checks for the chosen artists only (the ticked or selected artists in
        Missing albums, or the artists of the ticked problems)."""
        if self.busy():
            return
        if names is not None:
            wanted = {n.casefold() for n in names}
            sel = [c for c in self.completion if c.artist.casefold() in wanted] or \
                [doctor.ArtistCompletion(n, 0, 0, [], False) for n in names]
        else:
            sel = self._ticked_artists() or self._selected_artists()
        if not sel:
            QMessageBox.information(self, "Check on Qobuz", "Tick or select the artists to check first.")
            return
        if not navidrome.configured():
            QMessageBox.information(self, "Check on Qobuz", "Set up the Navidrome connection in Settings first.")
            return
        message = qobuz_guard.guard.blocked_message()
        if message:
            QMessageBox.warning(self, "Qobuz is paused", message)
            return
        if prefs.safe_mode():
            QMessageBox.information(self, "Check on Qobuz", "Safe mode is on, so this is switched off. It keeps your "
                                    "Qobuz traffic to the minimum. Turn safe mode off in Settings → Qobuz contact "
                                    "if you want these checks.")
            return
        budget = prefs.qobuz_budget()
        used = qobuz_guard.guard.used_today()
        if budget <= 0:
            QMessageBox.information(self, "Check on Qobuz", "Background Qobuz requests are switched off. To allow a "
                                    "few per day, set a limit in Settings → Qobuz contact.")
            return
        qobuz_guard.guard.configure(budget=budget)
        if QMessageBox.question(
                self, "Check on Qobuz",
                f"This asks Qobuz about {len(sel)} artist{'s' if len(sel) != 1 else ''}: roughly 2 to 5 requests each, "
                f"spaced out, from today's limit ({used} of {budget} used). It stops by itself when the limit is "
                "reached, or at once if Qobuz refuses.\n\nContinue?") != QMessageBox.Yes:
            return
        self._quiet = False
        self._previous = list(self.completion)
        self._partial = [c.artist for c in sel]
        self._run(ScanWorker(self.session.background(), self.use_musicbrainz(), studio.Choice.load(),
                             use_qobuz=True, only=self._partial), "Asking Qobuz about the chosen artists…")

    def _progress(self, n, total, artist):
        self.progress.setMaximum(total)
        self.progress.setValue(n)
        self.progress.setFormat(f"Artist {n} of {total} — {artist}")

    def _stop(self):
        if self.worker:
            self.worker.stop()
            self.progress.setFormat("Stopping after this artist…")

    def _finished(self, issues, completion, error):
        stopped = self.worker is not None and self.worker._stop
        note = getattr(self.worker, "note", "")
        quiet, self._quiet = self._quiet, False
        self.worker = None
        self._scanning(False)
        if error:
            self.status(f"Library scan failed: {error}", error=True)
            self._set_checked(f"Check failed: {error}")
            self.scanFailed.emit(error, quiet)
            return
        if self._partial is not None:
            self._merge_partial(issues, completion, stopped, note)
            return
        doctor.save_results(issues, completion)
        self._show_results(issues, completion, None, partial=stopped)
        if note:
            self.status(f"Scan note: {note}", error=True)
        stored = self._ignored()
        n = sum(1 for i in issues if not self._is_exception(i, stored))
        self.status(f"Library scan {'stopped' if stopped else 'finished'}: {n} problem{'s' if n != 1 else ''} found.")
        if stopped:
            self.scanFailed.emit("the scan was stopped", quiet)
        else:
            self.scanFinished.emit(self._previous, self.issues, self.completion, quiet)

    def _merge_partial(self, issues, completion, stopped, note):
        """A Check on Qobuz run covers some artists: replace only their Qobuz-based results."""
        artists = set(self._partial or [])
        self._partial = None
        kinds = {doctor.UPGRADE, doctor.EXPLICIT, doctor.MISSING_TRACKS, doctor.UNOFFICIAL, doctor.NO_COVER}
        kept = [i for i in self.issues if not (i.kind in kinds and i.artist in artists)]
        done = {c.artist for c in completion}
        merged = [c for c in self.completion if c.artist not in done] + list(completion)
        doctor.save_results(kept + list(issues), merged)
        self._show_results(kept + list(issues), merged, None, partial=False)
        text = f"Checked {len(done)} artist{'s' if len(done) != 1 else ''} on Qobuz"
        if stopped:
            text += " (stopped early)"
        self.status(text + (f". {note}" if note else "."), error=bool(note))

    def apply_safe_fixes(self, kinds, on_done):
        """Background check: applies the safest fixes (see automation.SAFE_FIX_KINDS) without a
        preview. Same plans, checksums and History as Fix ticked. on_done(fixed, failed)."""
        fixes = automation.safe_fixes(self.issues, kinds, self._ignored())
        lib = library_folder()
        if not fixes or safeio.library_state(lib) != "ok":
            on_done(0, 0)
            return

        def work():
            plans, problems = build_fix_plans(fixes, lib)
            return run_fix_plans(plans, problems)

        def finished(result):
            done, failed = result
            fixed = {id(i) for i in done}
            self.issues = [i for i in self.issues if id(i) not in fixed]
            doctor.save_results(self.issues, self.completion)
            self._fill_issues()
            if done:
                self._rescan()
            on_done(len(done), len(failed))
        run_async(work, finished, lambda _m: on_done(0, len(fixes)))

    def _show_results(self, issues, completion, when, partial=False):
        self.issues = list(issues)
        self.completion = list(completion)
        now = datetime.datetime.now()
        at = datetime.datetime.fromtimestamp(when) if when else now
        stamp = at.strftime("%H:%M") if at.date() == now.date() else f"{at.day} {at.strftime('%b')} {at.strftime('%H:%M')}"
        artists = sum(1 for c in self.completion if c.total)
        self._set_checked((f"{artists:,} artist{'s' if artists != 1 else ''}, " if artists else "")
                          + f"checked {stamp}" + (" (stopped early)" if partial else ""))
        self._fill_issues()
        self._fill_tree()

    def busy(self):
        return bool(self.worker and self.worker.isRunning())
