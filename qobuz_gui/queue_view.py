"""The download queue as a grouped list: Failed, Downloading, Waiting, Stopped, Finished.

One view fills the Downloads page (three columns); a compact one sits beside Search. Both read the runner's own
list of jobs, so they always agree with each other and with what is saved between launches.
"""

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem

from . import theme

# status -> heading, in the order the groups are shown
GROUPS = [("failed", "Failed"), ("running", "Downloading"), ("queued", "Waiting"), ("stopped", "Stopped"),
          ("done", "Finished")]
QUALITY = {"5": "MP3 320", "6": "16-bit CD", "7": "24-bit, up to 96 kHz", "27": "24-bit, highest"}
JOB = Qt.UserRole
GROUP = Qt.UserRole + 1
PAD = 16
ROW = 46
HEAD = 30
BAR = 110            # the progress line in the Status column


def grouped(jobs):
    """[(status, heading, [jobs])] for the groups that have something in them."""
    out = []
    for key, label in GROUPS:
        members = [j for j in jobs if j.status == key]
        if members:
            out.append((key, label, members))
    return out


def split_title(title):
    """"Artist — Album" -> ("Album", "Artist"); anything else -> (title, "")."""
    if " — " in title:
        artist, album = title.split(" — ", 1)
        if artist.strip() and album.strip():
            return album.strip(), artist.strip()
    return title, ""


def quality_of(job):
    """The quality a download asked for, in a few words ("" for jobs that aren't downloads)."""
    args = list(job.args)
    if job.program or "-q" not in args[:-1]:
        return ""
    return QUALITY.get(str(args[args.index("-q") + 1]), "")


def clock(seconds):
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _smaller(font, by=1.0):
    f = QFont(font)
    if f.pointSizeF() > 0:
        f.setPointSizeF(max(f.pointSizeF() - by, 7.0))
    elif f.pixelSize() > 0:
        f.setPixelSize(max(f.pixelSize() - int(round(by)), 9))
    return f


class _Rows(QStyledItemDelegate):
    """Paints the group headings and the job rows."""

    def sizeHint(self, option, index):
        view = self.parent()
        first = index.siblingAtColumn(0)
        if first.data(GROUP) is not None:
            return QSize(0, HEAD)
        job = first.data(JOB)
        if view.compact and job is not None and job.status == "running":
            return QSize(0, ROW + 16)
        return QSize(0, ROW)

    def paint(self, p, option, index):
        view = self.parent()
        t = theme.T
        r = QRect(option.rect)
        first = index.siblingAtColumn(0)
        group = first.data(GROUP)
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setClipRect(r)
        if group is not None:
            p.fillRect(r, QColor(t[view.base]))
            if index.column() == 0:
                label, count = group
                f = _smaller(option.font)
                f.setWeight(QFont.DemiBold)
                p.setFont(f)
                p.setPen(QColor(t["text2"]))
                box = r.adjusted(PAD, 0, -PAD, 0)
                p.drawText(box, Qt.AlignVCenter | Qt.AlignLeft, label)
                if count > 1 or label != "Downloading":
                    x = box.left() + QFontMetrics(f).horizontalAdvance(label) + 8
                    p.setFont(_smaller(option.font))
                    p.setPen(QColor(t["text3"]))
                    p.drawText(QRect(x, r.top(), 60, r.height()), Qt.AlignVCenter | Qt.AlignLeft, str(count))
            self._line(p, r, t)
            p.restore()
            return

        job = first.data(JOB)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        if selected:
            background = t["bg3"]
        elif hover:
            background = t["bg2" if view.base == "bg1" else "bg1"]
        else:
            background = t[view.base]
        p.fillRect(r, QColor(background))
        if job is None:
            p.restore()
            return
        col = index.column()
        if col == 0:
            self._title(p, option, r, job, view, t)
        elif col == 1:
            p.setFont(option.font)
            p.setPen(QColor(t["text2"]))
            box = r.adjusted(8, 0, -8, 0)
            p.drawText(box, Qt.AlignVCenter | Qt.AlignLeft,
                       QFontMetrics(option.font).elidedText(quality_of(job), Qt.ElideRight, box.width()))
        else:
            self._status(p, option, r.adjusted(8, 0, -PAD, 0), job, t)
        self._line(p, r, t)
        p.restore()

    @staticmethod
    def _line(p, r, t):
        p.setPen(QPen(QColor(t["line"]), 1))
        p.drawLine(r.left(), r.bottom(), r.right(), r.bottom())

    @staticmethod
    def _title(p, option, r, job, view, t):
        title, sub = split_title(job.title)
        box = r.adjusted(PAD, 0, -PAD if view.compact else -8, 0)
        running = view.compact and job.status == "running"
        text_h = ROW if running else r.height()
        fm = QFontMetrics(option.font)
        small = _smaller(option.font)
        p.setFont(option.font)
        p.setPen(QColor(t["text"] if job.status != "stopped" else t["text2"]))
        if sub:
            top = r.top() + (text_h - fm.height() - QFontMetrics(small).height() - 1) // 2
            p.drawText(QRect(box.left(), top, box.width(), fm.height()), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(title, Qt.ElideRight, box.width()))
            p.setFont(small)
            p.setPen(QColor(t["text3"]))
            p.drawText(QRect(box.left(), top + fm.height() + 1, box.width(), QFontMetrics(small).height()),
                       Qt.AlignVCenter | Qt.AlignLeft,
                       QFontMetrics(small).elidedText(sub, Qt.ElideRight, box.width()))
        else:
            p.drawText(QRect(box.left(), r.top(), box.width(), text_h), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(title, Qt.ElideRight, box.width()))
        if view.compact and job.status == "failed":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t["bad"]))
            p.drawEllipse(QRectF(r.right() - PAD - 6, r.top() + text_h / 2 - 3, 6, 6))
        if running:
            pct = f"{job.percent}%"
            w = QFontMetrics(small).horizontalAdvance("100%") + 6
            y = r.top() + ROW + 1
            _Rows._bar(p, QRectF(box.left(), y, box.width() - w - 6, 3), job.percent, t)
            p.setFont(small)
            p.setPen(QColor(t["text2"]))
            p.drawText(QRect(box.right() - w, y - 8, w, 18), Qt.AlignVCenter | Qt.AlignRight, pct)

    @staticmethod
    def _bar(p, rect, percent, t):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t["line2"]))
        p.drawRoundedRect(rect, 1.5, 1.5)
        if percent > 0:
            p.setBrush(QColor(t["info"]))
            p.drawRoundedRect(QRectF(rect.left(), rect.top(), rect.width() * min(percent, 100) / 100, rect.height()),
                              1.5, 1.5)

    @staticmethod
    def _status(p, option, box, job, t):
        fm = QFontMetrics(option.font)
        p.setFont(option.font)
        cy = box.center().y()
        if job.status == "running":
            _Rows._bar(p, QRectF(box.left(), cy - 1, BAR, 3), job.percent, t)
            text = f"{job.percent}%" + (f" · {job.label}" if job.label else "")
            rest = box.adjusted(BAR + 12, 0, 0, 0)
            p.setPen(QColor(t["text2"]))
            p.drawText(rest, Qt.AlignVCenter | Qt.AlignLeft, fm.elidedText(text, Qt.ElideRight, rest.width()))
        elif job.status == "failed":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t["bad"]))
            p.drawEllipse(QRectF(box.left(), cy - 2.5, 6, 6))
            p.setPen(QColor(t["bad"]))
            p.drawText(box.adjusted(13, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, "Failed")
        elif job.status == "stopped":
            p.setPen(QColor(t["text2"]))
            p.drawText(box, Qt.AlignVCenter | Qt.AlignLeft, "Stopped")
        elif job.status == "done" and job.seconds:
            p.setPen(QColor(t["text3"]))
            p.drawText(box, Qt.AlignVCenter | Qt.AlignLeft, f"Took {clock(job.seconds)}")


class QueueView(QTreeWidget):
    selectionMoved = Signal()          # another row is current, or the list was rebuilt

    def __init__(self, runner, compact=False, parent=None):
        super().__init__(parent)
        self.runner = runner
        self.compact = compact
        self.base = "bg1" if compact else "bg0"        # theme key of the row background
        self.empty_text = "" if compact else ("Nothing here yet. Add links on the right, or pick albums in Find "
                                              "and press Download.")
        self.setObjectName("miniqueue" if compact else "queue")
        self.setAccessibleName("Downloads")
        self.setColumnCount(1 if compact else 3)
        self.setHeaderLabels(["Download"] if compact else ["Download", "Quality", "Status"])
        self.setHeaderHidden(compact)
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setItemsExpandable(False)
        self.setExpandsOnDoubleClick(False)
        self.setUniformRowHeights(False)
        self.setAllColumnsShowFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setSelectionMode(QAbstractItemView.NoSelection if compact else QAbstractItemView.SingleSelection)
        self.setFocusPolicy(Qt.NoFocus if compact else Qt.StrongFocus)
        self.setMouseTracking(not compact)
        self.viewport().setAttribute(Qt.WA_Hover, not compact)
        self.setItemDelegate(_Rows(self))
        header = self.header()
        header.setStretchLastSection(False)
        header.setSectionsMovable(False)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        if not compact:
            header.setSectionResizeMode(1, QHeaderView.Fixed)
            header.setSectionResizeMode(2, QHeaderView.Fixed)
            header.resizeSection(1, 170)
            header.resizeSection(2, 300)
        self._items = {}                # job id -> row
        self.currentItemChanged.connect(lambda *_: self.selectionMoved.emit())
        runner.jobAdded.connect(lambda _j: self.refresh())
        runner.jobChanged.connect(lambda _j: self.refresh())
        runner.queueChanged.connect(self.refresh)
        runner.progress.connect(lambda *_: self.viewport().update())
        self.refresh()

    # ---- content -------------------------------------------------------------
    def refresh(self):
        """Rebuilds the rows from the runner's jobs, keeping the same job selected."""
        keep = self.current_job()
        self.blockSignals(True)
        self.clear()
        self._items = {}
        for _key, label, jobs in grouped(self.runner.jobs):
            if label == "Waiting" and self.runner.paused:
                label = "Waiting, paused"
            head = QTreeWidgetItem([label])
            head.setData(0, GROUP, (label, len(jobs)))
            head.setFlags(Qt.ItemIsEnabled)
            self.addTopLevelItem(head)
            for job in jobs:
                row = QTreeWidgetItem(head)
                row.setData(0, JOB, job)
                row.setData(0, Qt.AccessibleTextRole, job.title)
                row.setToolTip(0, job.title if job.program else "qobuz-dl " + " ".join(str(a) for a in job.args))
                self._items[job.id] = row
        self.expandAll()
        if keep is not None and keep.id in self._items:
            self.setCurrentItem(self._items[keep.id])
        self.blockSignals(False)
        self.viewport().update()
        self.selectionMoved.emit()

    def current_job(self):
        item = self.currentItem()
        return item.data(0, JOB) if item is not None else None

    def select(self, job):
        row = self._items.get(job.id) if job is not None else None
        self.setCurrentItem(row)
        if row is not None:
            self.scrollToItem(row)

    def job_at(self, pos):
        item = self.itemAt(pos)
        return item.data(0, JOB) if item is not None else None

    def titles(self, status=None):
        """Job titles in the order shown (all of them, or one group's)."""
        out = []
        for i in range(self.topLevelItemCount()):
            head = self.topLevelItem(i)
            for k in range(head.childCount()):
                job = head.child(k).data(0, JOB)
                if status is None or job.status == status:
                    out.append(job.title)
        return out

    def headings(self):
        return [self.topLevelItem(i).data(0, GROUP) for i in range(self.topLevelItemCount())]

    # ---- behaviour -----------------------------------------------------------
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.topLevelItemCount() or not self.empty_text:
            return
        p = QPainter(self.viewport())
        p.setPen(QColor(theme.T["text3"]))
        p.drawText(self.viewport().rect().adjusted(24, 0, -24, 0), Qt.AlignCenter | Qt.TextWordWrap, self.empty_text)
        p.end()

    def sizeHint(self):
        return QSize(260 if self.compact else 560, 200)
