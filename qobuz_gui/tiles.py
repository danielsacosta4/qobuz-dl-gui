"""Album covers as a grid of tiles, grouped by release type (the Covers view of Search).

The canvas draws everything itself and keeps no selection of its own: Search tells it which tiles are
selected (they mirror the rows selected in the results table) and it reports clicks back.
"""

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QScrollArea, QWidget

from . import theme

TILE = 160          # cover edge
GAP = 16            # between tiles
PAD = 16            # around the grid
HEAD = 36           # a group heading
CAPTION = 44        # title + second line under a cover (and room for a download bar above them)
BOX = 18            # the tick box on a cover
PLURAL = {"Studio album": "Studio albums", "Live album": "Live albums", "Compilation": "Compilations", "EP": "EPs",
          "Single": "Singles", "Soundtrack": "Soundtracks", "Other": "Other"}


class TileCanvas(QWidget):
    picked = Signal(int, bool)        # entry index; True = add to or take out of the selection, False = only this
    ranged = Signal(int)              # shift-click: everything from the last picked tile to this one
    opened = Signal(int)              # double-click or Enter
    menuAsked = Signal(int, QPoint)   # right-click: entry index, global position

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries = {}             # i -> dict(i, title, caption, group, cover, owned, muted, tip, badge, hires,
        #                                         job: "", "queued", "running", "done" …, percent)
        self._groups = []             # (group name, [entry indexes])
        self.order = []               # entry indexes in reading order
        self.selected = set()
        self.current = None           # the tile the keyboard is on
        self.pix = {}                 # cover url -> QPixmap (TILE px)
        self._grey = {}               # cover url -> greyed QPixmap
        self._rects = {}              # entry index -> QRect of the whole tile
        self._heads = []              # (QRect, text, count)
        self._hover = None
        self._cols = 1
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Album covers")

    # ---- content -------------------------------------------------------------
    def set_entries(self, entries, groups):
        """entries: dicts with i (any hashable id), title, caption, group, cover, owned, muted.
        groups: the group names in the order they should appear."""
        self.entries = {e["i"]: e for e in entries}
        self.order = []
        self._groups = []
        for g in groups:
            members = [e["i"] for e in entries if e["group"] == g]
            if members:
                self._groups.append((g, members))
                self.order.extend(members)
        self.selected &= set(self.entries)
        if self.current not in self.entries:
            self.current = None
        self._relayout()

    def update_entries(self, changes):
        """{i: {field: value}}: changes a few fields of some tiles (e.g. the download state) without laying the
        grid out again."""
        changed = False
        for i, fields in changes.items():
            e = self.entries.get(i)
            if e is not None and any(e.get(k) != v for k, v in fields.items()):
                e.update(fields)
                changed = True
        if changed:
            self.update()
        return changed

    def set_selected(self, ids):
        ids = set(ids) & set(self.entries)
        if ids != self.selected:
            self.selected = ids
            self.update()

    def set_pixmap(self, url, pixmap):
        self.pix[url] = pixmap
        self._grey.pop(url, None)
        self.update()

    def clear_pixmaps(self):
        self.pix.clear()
        self._grey.clear()

    # ---- geometry ------------------------------------------------------------
    def _relayout(self):
        width = max(self.width(), TILE + 2 * PAD)
        self._cols = max(1, (width - 2 * PAD + GAP) // (TILE + GAP))
        self._rects, self._heads = {}, []
        y = 4
        for group, members in self._groups:
            self._heads.append((QRect(PAD, y, width - 2 * PAD, HEAD), PLURAL.get(group, group), len(members)))
            y += HEAD
            for n, i in enumerate(members):
                col, row = n % self._cols, n // self._cols
                self._rects[i] = QRect(PAD + col * (TILE + GAP), y + row * (TILE + CAPTION + GAP), TILE, TILE + CAPTION)
            rows = (len(members) + self._cols - 1) // self._cols
            y += rows * (TILE + CAPTION + GAP)
        self.setMinimumHeight(y + PAD)
        self.resize(self.width(), max(y + PAD, self.height()))
        self.update()

    def resizeEvent(self, event):
        cols = max(1, (max(self.width(), TILE + 2 * PAD) - 2 * PAD + GAP) // (TILE + GAP))
        if cols != self._cols or event.oldSize().width() != event.size().width():
            self._relayout()
        super().resizeEvent(event)

    def sizeHint(self):
        return QSize(4 * (TILE + GAP) + 2 * PAD, self.minimumHeight())

    def _at(self, pos):
        for i, rect in self._rects.items():
            if rect.contains(pos):
                return i
        return None

    @staticmethod
    def _box_rect(tile):
        return QRect(tile.x() + 8, tile.y() + 8, BOX, BOX)

    # ---- painting ------------------------------------------------------------
    def _greyed(self, url):
        g = self._grey.get(url)
        if g is None and url in self.pix:
            image = self.pix[url].toImage().convertToFormat(QImage.Format_Grayscale8)
            g = self._grey[url] = QPixmap.fromImage(image)
        return g

    def paintEvent(self, event):
        t = theme.T
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        clip = event.rect()
        base = self.font()
        bold = QFont(base)
        bold.setWeight(QFont.DemiBold)
        small = QFont(base)
        if base.pixelSize() > 0:
            small.setPixelSize(max(10, base.pixelSize() - 1))
        else:
            small.setPointSizeF(max(7.0, base.pointSizeF() - 1))
        for rect, text, count in self._heads:
            if not rect.intersects(clip):
                continue
            p.setFont(bold)
            p.setPen(QColor(t["text"]))
            p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, text)
            used = QFontMetrics(bold).horizontalAdvance(text)
            p.setFont(base)
            p.setPen(QColor(t["text2"]))
            p.drawText(rect.adjusted(used + 8, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, str(count))
        fm, fms = QFontMetrics(base), QFontMetrics(small)
        for i, rect in self._rects.items():
            if not rect.intersects(clip):
                continue
            e = self.entries[i]
            cover = QRect(rect.x(), rect.y(), TILE, TILE)
            path = QPainterPath()
            path.addRoundedRect(QRectF(cover), 4, 4)
            p.save()
            p.setClipPath(path)
            p.fillRect(cover, QColor(t["bg2"]))
            job = e.get("job") or ""
            coloured = e["owned"] or job == "running"         # a download under way shows its colours
            pix = self.pix.get(e["cover"]) if coloured else self._greyed(e["cover"])
            if pix is not None:
                if not coloured:
                    p.setOpacity(0.42)
                p.drawPixmap(cover, pix)
                p.setOpacity(1.0)
            else:                                           # no cover (yet): a plain disc mark
                p.setPen(QPen(QColor(t["line3"]), 1.5))
                p.drawEllipse(cover.center(), 9, 9)
                p.drawEllipse(cover.center(), 2, 2)
            p.restore()
            if job == "running":
                self._progress(p, cover, e.get("percent") or 0, t)
            on = i in self.selected
            if on or (self.hasFocus() and i == self.current):
                p.setPen(QPen(QColor(t["focus"] if on else t["line3"]), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(cover).adjusted(-2, -2, 2, 2), 6, 6)
            elif i == self._hover:
                p.setPen(QPen(QColor(t["line3"]), 1))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(cover).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
            if on or (not e["owned"] and job not in ("queued", "running")) or i == self._hover:    # the tick box
                box = QRectF(self._box_rect(rect))
                p.setPen(QPen(QColor(t["text"] if on else t["line3"]), 1))
                p.setBrush(QColor(t["text"] if on else t["field"]))
                p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
                if on:
                    p.setPen(QPen(QColor(t["bg0"]), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    x, y = box.x(), box.y()
                    p.drawPolyline([QPoint(int(x + 4), int(y + 9)), QPoint(int(x + 8), int(y + 13)),
                                    QPoint(int(x + 14), int(y + 5))])
            if e.get("badge"):
                self._badge(p, cover, e["badge"], e.get("hires"), small)
            if e.get("flag"):
                self._flag(p, cover, e["flag"], small)
            p.setFont(base)
            p.setPen(QColor(t["text3"] if e["muted"] else t["text"]))
            line = QRect(rect.x(), rect.y() + TILE + 8, TILE, fm.height())
            p.drawText(line, Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(e["title"], Qt.ElideRight, TILE))
            p.setFont(small)
            p.setPen(QColor(t["text3"] if e["muted"] else t["text2"]))
            line2 = QRect(rect.x(), line.bottom() + 1, TILE, fms.height())
            p.drawText(line2, Qt.AlignLeft | Qt.AlignVCenter, fms.elidedText(e["caption"], Qt.ElideRight, TILE))
        p.end()

    @staticmethod
    def _progress(p, cover, percent, t):
        """A thin bar just under a cover while it downloads."""
        track = QRectF(cover.x(), cover.bottom() + 3, cover.width(), 3)
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t["line2"]))
        p.drawRoundedRect(track, 1, 1)
        if percent > 0:
            p.setBrush(QColor(t["info"]))
            p.drawRoundedRect(QRectF(track.x(), track.y(), track.width() * min(100, percent) / 100, 3), 1, 1)
        p.restore()

    @staticmethod
    def _badge(p, cover, text, hires, font):
        """The quality in the bottom-left corner of a cover ("24/96" in gold for Hi-Res), dark under it so it reads
        on any picture and in either theme."""
        f = QFont(font)
        f.setWeight(QFont.DemiBold)
        fm = QFontMetrics(f)
        w, h = fm.horizontalAdvance(text) + 10, fm.height() + 2
        r = QRectF(cover.x() + 6, cover.bottom() - 6 - h, w, h)
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(12, 10, 8, 200))
        p.drawRoundedRect(r, 3, 3)
        p.setFont(f)
        p.setPen(QColor("#F2C46B") if hires else QColor("#E8E2DA"))
        p.drawText(r, Qt.AlignCenter, text)
        p.restore()

    @staticmethod
    def _flag(p, cover, text, font):
        """A warning in the top-right corner of a cover: "Unofficial?" in amber, "Bootleg" in red."""
        f = QFont(font)
        f.setWeight(QFont.DemiBold)
        fm = QFontMetrics(f)
        colour = QColor("#FF8A7A") if text == "Bootleg" else QColor("#F2B24B")
        w, h = fm.horizontalAdvance(text) + 12, fm.height() + 2
        r = QRectF(cover.right() + 1 - 6 - w, cover.y() + 6, w, h)
        p.save()
        p.setPen(QPen(colour, 1))
        p.setBrush(QColor(12, 10, 8, 215))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
        p.setFont(f)
        p.setPen(colour)
        p.drawText(r, Qt.AlignCenter, text)
        p.restore()

    # ---- mouse and keyboard --------------------------------------------------
    def mouseMoveEvent(self, event):
        hover = self._at(event.position().toPoint())
        if hover != self._hover:
            self._hover = hover
            e = self.entries.get(hover) if hover is not None else None
            self.setToolTip(e.get("tip", "") if e else "")
            self.update()

    def leaveEvent(self, _event):
        if self._hover is not None:
            self._hover = None
            self.update()

    def mousePressEvent(self, event):
        self.setFocus()
        pos = event.position().toPoint()
        i = self._at(pos)
        if i is None or event.button() != Qt.LeftButton:
            return
        self.current = i
        if event.modifiers() & Qt.ShiftModifier:
            self.ranged.emit(i)
        else:
            toggle = bool(event.modifiers() & Qt.ControlModifier) or self._box_rect(self._rects[i]).contains(pos)
            self.picked.emit(i, toggle)
        self.update()

    def mouseDoubleClickEvent(self, event):
        i = self._at(event.position().toPoint())
        if i is not None and event.button() == Qt.LeftButton \
                and not self._box_rect(self._rects[i]).contains(event.position().toPoint()):
            self.opened.emit(i)

    def contextMenuEvent(self, event):
        i = self._at(event.pos())
        if i is not None:
            self.current = i
            self.menuAsked.emit(i, event.globalPos())

    def keyPressEvent(self, event):
        if not self.order:
            return super().keyPressEvent(event)
        key = event.key()
        at = self.order.index(self.current) if self.current in self.order else -1
        step = {Qt.Key_Right: 1, Qt.Key_Left: -1, Qt.Key_Down: self._cols, Qt.Key_Up: -self._cols}.get(key)
        if step is not None:
            new = min(len(self.order) - 1, max(0, at + step)) if at >= 0 else 0
            self.current = self.order[new]
            if event.modifiers() & Qt.ShiftModifier:
                self.ranged.emit(self.current)
            elif not event.modifiers() & Qt.ControlModifier:
                self.picked.emit(self.current, False)
            self._reveal(self.current)
            self.update()
        elif key == Qt.Key_Space and at >= 0:
            self.picked.emit(self.current, True)
        elif key in (Qt.Key_Return, Qt.Key_Enter) and at >= 0:
            self.opened.emit(self.current)
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event):
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.update()
        super().focusOutEvent(event)

    def _reveal(self, i):
        area = self.parent().parent() if self.parent() is not None else None
        if isinstance(area, QScrollArea) and i in self._rects:
            r = self._rects[i]
            area.ensureVisible(r.center().x(), r.center().y(), TILE // 2 + GAP, (TILE + CAPTION) // 2 + GAP)


class TileView(QScrollArea):
    """The scrolling frame around the canvas."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.canvas = TileCanvas()
        self.setWidget(self.canvas)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusProxy(self.canvas)
