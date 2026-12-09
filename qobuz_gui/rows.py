"""Pieces the list pages share: two-line rows, album covers, paired buttons and buttons on the selected row."""

import os

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QHBoxLayout, QHeaderView, QPushButton, QStyle, QStyledItemDelegate,
    QTableWidget, QWidget,
)

from . import theme

SUB = Qt.UserRole + 20          # the second, quieter line of a cell
TONE = Qt.UserRole + 21         # colour of the first line: a theme key ("bad", "warn", "text2" …)
DOT = Qt.UserRole + 22          # a small dot before the first line, in this theme colour
HEADING = Qt.UserRole + 23      # the row is a group heading (e.g. "Today"): the text is drawn small and muted
AFTER = Qt.UserRole + 24        # quieter text on the same line, after the first
BAR = Qt.UserRole + 25          # (have, coming, total): a small bar after the text, e.g. for "2 of 5" studio albums
BOLD = Qt.UserRole + 26         # the first line in bold

ROW = 44                        # a row with two lines
ROW_ONE = 32                    # a row with one line
COVER = 32
PAD = 8


class TabButton(QPushButton):
    """A button whose checked state is drawn in bold. Style sheets don't widen a button when its font gets
    bolder, so the bold text was cut off ("Downloads 1", "Settings" with no S). This one asks for room for
    the bold text from the start, so selecting it never moves or clips anything."""

    def _extra(self):
        text = self.text()
        if not text:
            return 0
        bold = QFont(self.font())
        bold.setWeight(QFont.DemiBold)
        return max(0, QFontMetrics(bold).horizontalAdvance(text) - self.fontMetrics().horizontalAdvance(text)) + 2

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(s.width() + self._extra(), s.height())

    def minimumSizeHint(self):
        s = super().minimumSizeHint()
        return QSize(max(s.width(), self.sizeHint().width()), s.height())


def fit_spin(spin):
    """Gives a spin box with words in it ("From your top 40 artists") room for its longest text."""
    fm = spin.fontMetrics()
    text = f"{spin.prefix()}{spin.maximum()}{spin.suffix()}"
    spin.setMinimumWidth(fm.horizontalAdvance(text) + 48)


def segmented(choices, on_click):
    """Two or three buttons side by side, one of them down: [(label, value)] -> (widget, {value: button})."""
    box = QWidget()
    box.setObjectName("segmented")
    box.setAttribute(Qt.WA_StyledBackground, True)
    lay = QHBoxLayout(box)
    lay.setContentsMargins(2, 2, 2, 2)
    lay.setSpacing(2)
    group = QButtonGroup(box)
    buttons = {}
    for label, value in choices:
        b = TabButton(label)
        b.setCheckable(True)
        b.setProperty("seg", True)
        b.setAutoDefault(False)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda _c=False, v=value: on_click(v))
        group.addButton(b)
        buttons[value] = b
        lay.addWidget(b)
    box._group = group
    return box, buttons


def quiet_button(text, tip=""):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setCursor(Qt.PointingHandCursor)
    if tip:
        b.setToolTip(tip)
    theme.quiet(b)
    return b


def button_row(*widgets, margins=(0, 0, 8, 0)):
    """Widgets side by side, aligned right, for a cell of the selected row."""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(*margins)
    lay.setSpacing(4)
    lay.addStretch(1)
    for w in widgets:
        lay.addWidget(w)
    return box


class Lines(QStyledItemDelegate):
    """Draws a cell as one or two lines: the text, then SUB below it in the quieter colour.
    A HEADING row is drawn as a small muted label on the bar colour."""

    def __init__(self, parent=None, height=ROW):
        super().__init__(parent)
        self.height = height

    def sizeHint(self, option, index):
        if index.data(HEADING):
            return QSize(0, 28)
        return QSize(super().sizeHint(option, index).width(), self.height)

    def paint(self, p, option, index):
        t = theme.T
        r = QRect(option.rect)
        p.save()
        p.setClipRect(r)
        if index.data(HEADING):
            p.fillRect(r, QColor(t["bg1"]))
            f = QFont(option.font)
            f.setPointSizeF(max(7.0, f.pointSizeF() - 1))
            p.setFont(f)
            p.setPen(QColor(t["text2"]))
            p.drawText(r.adjusted(PAD + 8, 0, -PAD, 0), Qt.AlignVCenter | Qt.AlignLeft, index.data(Qt.DisplayRole) or "")
            p.setPen(QColor(t["line"]))
            p.drawLine(r.bottomLeft(), r.bottomRight())
            p.restore()
            return
        # background, hover and selection as the style sheet says
        opt = option.__class__(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        opt.icon = QIcon()
        widget = option.widget
        style = widget.style() if widget is not None else None
        if style is not None:
            style.drawControl(QStyle.CE_ItemViewItem, opt, p, widget)
        text = index.data(Qt.DisplayRole) or ""
        sub = index.data(SUB) or ""
        tone = index.data(TONE)
        dot = index.data(DOT)
        box = r.adjusted(PAD, 0, -PAD, 0)
        if style is not None and opt.features & opt.ViewItemFeature.HasCheckIndicator:
            check = style.subElementRect(QStyle.SE_ItemViewItemCheckIndicator, opt, widget)
            box.setLeft(check.right() + 8)
        icon = index.data(Qt.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            size = COVER if self.height >= ROW else 20
            target = QRect(box.left(), r.top() + (r.height() - size) // 2, size, size)
            icon.paint(p, target)
            box.setLeft(target.right() + 12)
        fm = QFontMetrics(option.font)
        small = QFont(option.font)
        small.setPointSizeF(max(7.0, small.pointSizeF() - 1))
        sfm = QFontMetrics(small)
        top = r.top() + (r.height() - fm.height() - (sfm.height() if sub else 0)) // 2
        if dot:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t.get(dot, dot)))
            p.drawEllipse(box.left(), top + fm.height() // 2 - 3, 6, 6)
            box.setLeft(box.left() + 12)
        font = QFont(option.font)
        if index.data(BOLD):
            font.setWeight(QFont.DemiBold)
        fm = QFontMetrics(font)
        p.setFont(font)
        p.setPen(QColor(t.get(tone or "text", t["text"])))
        align = index.data(Qt.TextAlignmentRole)
        horizontal = Qt.AlignmentFlag(int(align)) & Qt.AlignHorizontal_Mask if align is not None else Qt.AlignLeft
        line = QRect(box.left(), top, box.width(), fm.height())
        shown = fm.elidedText(text, Qt.ElideRight, box.width())
        p.drawText(line, Qt.AlignVCenter | horizontal, shown)
        x = box.left() + fm.horizontalAdvance(shown) + 10
        bar = index.data(BAR)
        if bar and x < box.right() - 40:
            x = self._bar(p, x, line.center().y(), bar, t) + 10
        after = index.data(AFTER)
        if after and x < box.right() - 20:
            p.setFont(option.font)
            p.setPen(QColor(t["text2"]))
            ofm = QFontMetrics(option.font)
            p.drawText(QRect(x, top, box.right() - x, fm.height()), Qt.AlignVCenter | Qt.AlignLeft,
                       ofm.elidedText(after, Qt.ElideRight, box.right() - x))
        if sub:
            p.setFont(small)
            p.setPen(QColor(t["text2"]))
            p.drawText(QRect(box.left(), top + fm.height(), box.width(), sfm.height()), Qt.AlignVCenter | horizontal,
                       sfm.elidedText(sub, Qt.ElideRight, box.width()))
        p.restore()


    @staticmethod
    def _bar(p, x, y, bar, t, width=96):
        """have (green), coming (blue: downloading or waiting) and the rest (grey), as short segments when they
        are few, else as one bar. Returns the right edge."""
        have, coming, total = bar
        if not total:
            return x
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        colours = [t["ok"]] * have + [t["info"]] * coming + [t["line3"] if theme.dark else t["line2"]] * \
            max(0, total - have - coming)
        if total <= 12:
            gap = 3
            seg = max(6, (width - gap * (total - 1)) // total)
            for i, c in enumerate(colours):
                p.setBrush(QColor(c))
                p.drawRoundedRect(x + i * (seg + gap), y - 1, seg, 3, 1.5, 1.5)
            right = x + total * seg + (total - 1) * gap
        else:
            done = 0
            for colour, n in ((t["ok"], have), (t["info"], coming),
                              (t["line3"] if theme.dark else t["line2"], total - have - coming)):
                if n <= 0:
                    continue
                w = round(width * n / total)
                p.setBrush(QColor(colour))
                p.drawRect(x + done, y - 1, w, 3)
                done += w
            right = x + width
        p.restore()
        return right


def fixed(view, column, width):
    """A column of a set width (for the buttons of the selected row)."""
    header = view.horizontalHeader() if hasattr(view, "horizontalHeader") else view.header()
    header.setSectionResizeMode(column, QHeaderView.Fixed)
    view.setColumnWidth(column, width)


def table(headers, stretch=(), height=ROW, name="rows"):
    """A plain list table: whole rows selected, no grid, no row numbers, every text column drawn by Lines."""
    t = QTableWidget(0, len(headers))
    t.setObjectName(name)
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.ExtendedSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(height)
    t.verticalHeader().setMinimumSectionSize(24)
    t.setWordWrap(False)
    t.setMouseTracking(True)
    t.setItemDelegate(Lines(t, height))
    hh = t.horizontalHeader()
    hh.setHighlightSections(False)
    hh.setMinimumSectionSize(24)
    for c in range(len(headers)):
        hh.setSectionResizeMode(c, QHeaderView.Stretch if c in stretch else QHeaderView.ResizeToContents)
    return t


# ---- covers ---------------------------------------------------------------------------------------------------
COVER_NAMES = ("cover", "folder", "front", "album", "artwork")
_covers = {}


def cover_file(folder):
    """The picture of an album folder (cover.jpg, folder.png …), or ""."""
    try:
        names = os.listdir(folder)
    except OSError:
        return ""
    pictures = [n for n in names if os.path.splitext(n)[1].lower() in (".jpg", ".jpeg", ".png", ".webp")]
    for wanted in COVER_NAMES:
        for n in pictures:
            if os.path.splitext(n)[0].lower() == wanted:
                return os.path.join(folder, n)
    return os.path.join(folder, sorted(pictures)[0]) if pictures else ""


def letter_icon(text, size=COVER):
    """A plain square with the first letter, for an album without a picture."""
    t = theme.T
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(t["bg3"]))
    p.drawRoundedRect(0, 0, size * 2, size * 2, 6, 6)
    f = QFont()
    f.setPixelSize(size)
    f.setWeight(QFont.DemiBold)
    p.setFont(f)
    p.setPen(QColor(t["text2"]))
    p.drawText(QRect(0, 0, size * 2, size * 2), Qt.AlignCenter, (text.strip()[:1] or "?").upper())
    p.end()
    return QIcon(pix)


def picture_icon(path, size=COVER):
    """A square, slightly rounded copy of a picture file (kept in memory), or None."""
    if not path:
        return None
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return None
    key = (path, stamp, size)
    if key in _covers:
        return _covers[key]
    src = QPixmap(path)
    if src.isNull():
        return None
    side = size * 2
    src = src.scaled(side, side, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    pix = QPixmap(side, side)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    from PySide6.QtGui import QPainterPath
    clip = QPainterPath()
    clip.addRoundedRect(0, 0, side, side, 4, 4)
    p.setClipPath(clip)
    p.drawPixmap((side - src.width()) // 2, (side - src.height()) // 2, src)
    p.end()
    icon = QIcon(pix)
    if len(_covers) > 400:
        _covers.clear()
    _covers[key] = icon
    return icon


def album_icon(folder, name="", size=COVER):
    icon = picture_icon(cover_file(folder), size) if folder else None
    return icon or letter_icon(name, size)


def read_covers(folders, size=COVER):
    """{folder: QImage} of the album pictures found (run off the GUI thread: the folders may be on a share)."""
    from PySide6.QtGui import QImage
    out = {}
    for folder in folders:
        path = cover_file(folder) if folder else ""
        if not path:
            continue
        img = QImage(path)
        if not img.isNull():
            out[folder] = img.scaled(size * 2, size * 2, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    return out


def image_icon(img, size=COVER):
    side = size * 2
    pix = QPixmap(side, side)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    from PySide6.QtGui import QPainterPath
    clip = QPainterPath()
    clip.addRoundedRect(0, 0, side, side, 4, 4)
    p.setClipPath(clip)
    p.drawImage((side - img.width()) // 2, (side - img.height()) // 2, img)
    p.end()
    return QIcon(pix)


class SelectedRowWidget:
    """Puts a few buttons into one cell of the selected row only (like the buttons that appear on a hovered row).
    factory(row) returns the widget for that row, or None."""

    def __init__(self, view, column, factory):
        self.view = view
        self.column = column
        self.factory = factory
        self.row = None
        view.itemSelectionChanged.connect(self.update)

    def update(self):
        rows = sorted({i.row() for i in self.view.selectedIndexes()})
        row = rows[0] if len(rows) == 1 else None
        if row == self.row and (row is None or self.view.cellWidget(row, self.column) is not None):
            return
        self.clear()
        if row is None:
            return
        widget = self.factory(row)
        if widget is not None:
            self.view.setCellWidget(row, self.column, widget)
            self.row = row

    def clear(self):
        if self.row is not None and self.row < self.view.rowCount():
            w = self.view.cellWidget(self.row, self.column)
            if w is not None:
                w.hide()                          # deleted later; don't leave it showing until then
            self.view.removeCellWidget(self.row, self.column)
        self.row = None
